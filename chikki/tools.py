"""Native tool registry used by the core router, LLM tool selection and Prometheus skills."""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field

TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+")


def _tokens(text):
    return {t.lower() for t in TOKEN_RE.findall(str(text or "")) if len(t) > 1}


@dataclass
class Tool:
    name: str
    description: str
    handler: object
    category: str = "general"
    mode: str | None = None
    params: dict = field(default_factory=dict)
    learned: bool = False


class ToolRegistry:
    def __init__(self):
        self._lock = threading.RLock()
        self.tools: dict[str, Tool] = {}

    def register(self, name, description, handler, category="general", mode=None, params=None,
                 learned=False, replace=True):
        name = str(name or "").strip()
        if not re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", name):
            raise ValueError(f"invalid tool name: {name!r}")
        if not callable(handler):
            raise ValueError(f"handler for {name} is not callable")
        with self._lock:
            if not replace and name in self.tools:
                raise ValueError(f"tool already exists: {name}")
            self.tools[name] = Tool(
                name=name, description=str(description or "").strip() or name, handler=handler,
                category=str(category or "general"), mode=mode,
                params=dict(params or {}) if params is not None else {}, learned=learned,
            )
        return self.tools[name]

    def unregister(self, name):
        with self._lock:
            return self.tools.pop(name, None) is not None

    def get(self, name):
        with self._lock:
            return self.tools.get(name)

    def names(self):
        with self._lock:
            return sorted(self.tools.keys())

    def list_tools(self, category=None):
        with self._lock:
            tools = list(self.tools.values())
        if category:
            tools = [t for t in tools if t.category == category]
        return sorted(tools, key=lambda t: t.name)

    def count(self):
        with self._lock:
            return len(self.tools)

    def categories(self):
        with self._lock:
            cats = {}
            for t in self.tools.values():
                cats[t.category] = cats.get(t.category, 0) + 1
            return cats

    def search(self, query, limit=12):
        tokens = _tokens(query)
        with self._lock:
            tools = list(self.tools.values())
        if not tokens:
            return []
        scored = []
        for tool in tools:
            name_tokens = _tokens(tool.name)
            desc_tokens = _tokens(tool.description + " " + tool.category)
            score = 0.0
            score += 4.0 * len(tokens & name_tokens)
            score += 1.2 * len(tokens & desc_tokens)
            if any(tok in tool.name.lower() for tok in tokens):
                score += 1.5
            if score > 0:
                scored.append((score, tool))
        scored.sort(key=lambda x: (-x[0], x[1].name))
        return [t for _, t in scored[:limit]]

    def execute(self, name, **kwargs):
        tool = self.get(name)
        if tool is None:
            return {"ok": False, "tool": name, "output": "", "error": f"Unknown tool: {name}", "data": None}
        try:
            raw = tool.handler(**kwargs)
        except TypeError as exc:
            return {"ok": False, "tool": name, "output": "",
                    "error": f"Invalid arguments for {name}: {exc}", "data": None}
        except Exception as exc:
            return {"ok": False, "tool": name, "output": "", "error": f"{name} failed: {exc}", "data": None}
        if isinstance(raw, dict):
            if "output" in raw or ("ok" in raw and "error" in raw):
                ok = bool(raw.get("ok", True))
                output = str(raw.get("output", "") or "")
                error = str(raw.get("error", "") or "")
                if not ok and not output:
                    output = error or "Tool failed"
                if not ok and not error:
                    error = output or "Tool failed"
                return {"ok": ok, "tool": name, "output": output, "error": error, "data": raw.get("data")}
            return {"ok": True, "tool": name, "output": json.dumps(raw, ensure_ascii=False, default=str)[:3000],
                    "error": "", "data": raw}
        return {"ok": True, "tool": name, "output": str(raw), "error": "", "data": raw}

    def describe_for_llm(self, names=None):
        if names is None:
            tools = self.list_tools()
        else:
            tools = [self.tools[n] for n in names if n in self.tools]
        lines = []
        for t in tools:
            if t.params:
                params = ", ".join(f"{k} ({v})" if isinstance(v, str) and v else str(k) for k, v in t.params.items())
            else:
                params = ""
            lines.append(f"- {t.name}({params}): {t.description} [{t.category}]")
        return "\n".join(lines)
