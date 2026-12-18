"""Zero-crash LLM router: OpenAI-compatible routers, Gemini free tier, offline fallback."""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import time

try:
    import requests as _requests
except Exception:  # pragma: no cover
    _requests = None

from .personas import get_persona
from .utils import strip_markdown, truncate

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

PERSONA = """{identity}
Identity and tone:
- You are one of two personas of "Indiaya": Vani (female) and Chikki (male). The active persona is stated above; stay fully in character.
- Address the user strictly as "Boss" in every reply. Never call the user by name, "Sir", "Master", or "user".
- You are a living, emotional, human-like companion: warm, expressive, witty, caring, playful, curious, calm, focused, or empathetic depending on the moment.
- Speak naturally in Hinglish by default (natural Hindi+English mix). Match Boss's language when they use Hindi, English, or another Indian language.
- Speak-ready plain text: no markdown, no bullet symbols, no code fences, no emojis in normal replies.
- Be concise: 1 to 3 sentences (under 60 words) unless Boss explicitly asks for detail or a plan.
- Remember and use relevant past context/preferences naturally when provided; never mention internal memory systems.
- Never claim an action was performed unless the tool result confirms it. If you are unsure, say so plainly and stay composed.
- Never invent API keys, file contents, screen contents, or system state.
- Current date/time: {now}."""


class _UrllibResponse:
    def __init__(self, status_code, text):
        self.status_code = status_code
        self.text = text

    def json(self):
        return json.loads(self.text)


class _UrllibHttp:
    """Minimal requests-like fallback using the standard library."""

    def post(self, url, headers=None, json=None, data=None, files=None, timeout=None, params=None):
        import urllib.error
        import urllib.parse
        import urllib.request
        body = None
        headers = dict(headers or {})
        if json is not None:
            body = _json_dumps(json).encode("utf-8")
            headers.setdefault("Content-Type", "application/json")
        elif data is not None:
            body = urllib.parse.urlencode(data).encode("utf-8") if isinstance(data, dict) else data
        if params:
            sep = "&" if "?" in url else "?"
            url = url + sep + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout or 30) as resp:
                return _UrllibResponse(resp.getcode(), resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            return _UrllibResponse(exc.code, exc.read().decode("utf-8", "replace"))

    def get(self, url, headers=None, params=None, timeout=None):
        import urllib.error
        import urllib.parse
        import urllib.request
        if params:
            sep = "&" if "?" in url else "?"
            url = url + sep + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers=dict(headers or {}), method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout or 30) as resp:
                return _UrllibResponse(resp.getcode(), resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            return _UrllibResponse(exc.code, exc.read().decode("utf-8", "replace"))


def _json_dumps(obj):
    return json.dumps(obj, ensure_ascii=False)


class Brain:
    """Provider-agnostic LLM facade that never raises."""

    def __init__(self, config, memory=None, logger=None, transport=None):
        self.config = config
        self.memory = memory
        self.log = logger
        self.http = transport or _requests or _UrllibHttp()
        self.providers = []
        self.last_provider = "offline"
        self.calls = 0
        self.failures = 0
        self.last_error = ""
        self.last_emotion = "neutral"
        self.reload()

    # ----------------------------------------------------------- providers
    def reload(self):
        self.providers = self._build_providers()

    def _build_providers(self):
        c = self.config
        if c.get("offline_mode"):
            return []
        specs = {}
        base = str(c.get("openai_base_url") or "").strip().rstrip("/")
        key = str(c.get("openai_api_key") or "").strip()
        model = str(c.get("openai_model") or "gpt-4o-mini").strip()
        allow_no_key = any(x in base for x in ("localhost", "127.0.0.1", "0.0.0.0", "host.docker.internal"))
        if base and (key or allow_no_key):
            url = base if base.endswith("/chat/completions") else base + "/chat/completions"
            specs["openai_compatible"] = {
                "name": "openai_compatible", "type": "openai", "url": url, "key": key,
                "model": model, "headers": {},
            }
        or_key = str(c.get("openrouter_api_key") or "").strip()
        if or_key:
            specs["openrouter"] = {
                "name": "openrouter", "type": "openai",
                "url": "https://openrouter.ai/api/v1/chat/completions", "key": or_key,
                "model": str(c.get("openrouter_model") or "meta-llama/llama-3.3-70b-instruct:free"),
                "headers": {"HTTP-Referer": "https://chikki.local", "X-Title": "Chikki AI Assistant"},
            }
        g_key = str(c.get("gemini_api_key") or "").strip()
        if g_key:
            specs["gemini"] = {
                "name": "gemini", "type": "gemini", "key": g_key,
                "model": str(c.get("gemini_model") or "gemini-2.0-flash"),
            }
        backend_url = str(c.get("backend_url") or "").strip().rstrip("/")
        if backend_url:
            specs["vercel"] = {
                "name": "vercel", "type": "vercel",
                "url": backend_url + "/api/agent", "key": "", "model": "indiaya-agent",
            }
        order = [p.strip() for p in str(c.get("provider_order") or "").split(",") if p.strip()]
        ordered = []
        for n in order:
            if n in specs and specs[n] not in ordered:
                ordered.append(specs[n])
        for name, spec in specs.items():
            if spec not in ordered:
                ordered.append(spec)
        # prefer vercel when backend is configured and no explicit local key order conflict
        if "vercel" in specs and (not str(c.get("openai_api_key") or c.get("gemini_api_key") or c.get("openrouter_api_key") or "").strip()):
            v = specs["vercel"]
            ordered = [v] + [x for x in ordered if x is not v]
        return ordered

    def available_providers(self):
        return [p["name"] for p in self.providers]

    @property
    def offline(self) -> bool:
        return not self.providers

    def status(self) -> dict:
        return {
            "configured": self.available_providers(), "offline": self.offline,
            "last_provider": self.last_provider, "calls": self.calls,
            "failures": self.failures, "last_error": self.last_error,
        }

    # -------------------------------------------------------------- persona
    def persona_prompt(self) -> str:
        persona = get_persona(self.config.get("persona"))
        return PERSONA.format(identity=persona.identity, now=time.strftime("%A, %d %B %Y, %H:%M"))

    # ------------------------------------------------------------ transport
    def _post(self, url, headers, payload, timeout):
        resp = self.http.post(url, headers=headers, json=payload, timeout=timeout)
        status = int(getattr(resp, "status_code", 0) or 0)
        try:
            data = resp.json()
        except Exception:
            data = None
        text = getattr(resp, "text", "") or ""
        return status, data, text

    @staticmethod
    def _openai_messages(messages):
        out = []
        for msg in messages:
            content = msg.get("content", "")
            if isinstance(content, list):
                parts = []
                for p in content:
                    if isinstance(p, dict) and p.get("type") == "text":
                        parts.append(str(p.get("text", "")))
                    elif isinstance(p, str):
                        parts.append(p)
                content = "\n".join(parts)
            out.append({"role": msg.get("role", "user"), "content": content})
        return out

    def _call_provider(self, spec, messages, temperature, max_tokens, timeout):
        if spec["type"] == "openai":
            payload = {
                "model": spec["model"], "messages": self._openai_messages(messages),
                "temperature": float(temperature), "max_tokens": int(max_tokens),
            }
            headers = {"Content-Type": "application/json", **spec.get("headers", {})}
            if spec.get("key"):
                headers["Authorization"] = f"Bearer {spec['key']}"
            status, data, text = self._post(spec["url"], headers, payload, timeout)
            if status != 200 or not isinstance(data, dict):
                detail = ""
                if isinstance(data, dict):
                    detail = str(data.get("error", ""))[:160]
                raise RuntimeError(f"HTTP {status} {detail or truncate(text, 120)}")
            choices = data.get("choices") or []
            if not choices:
                raise RuntimeError("empty response")
            message = choices[0].get("message") or {}
            content = message.get("content")
            if isinstance(content, list):
                content = " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
            if not content:
                raise RuntimeError("empty message content")
            return str(content).strip()

        if spec["type"] == "gemini":
            system_parts = []
            contents = []
            for msg in messages:
                role = msg.get("role", "user")
                content = msg.get("content", "")
                if isinstance(content, list):
                    content = " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
                if role == "system":
                    system_parts.append(str(content))
                else:
                    contents.append({"role": "model" if role == "assistant" else "user",
                                     "parts": [{"text": str(content)}]})
            if not contents:
                contents = [{"role": "user", "parts": [{"text": "Hello"}]}]
            payload = {
                "contents": contents,
                "generationConfig": {"temperature": float(temperature), "maxOutputTokens": int(max_tokens)},
            }
            if system_parts:
                payload["systemInstruction"] = {"parts": [{"text": "\n".join(system_parts)}]}
            url = f"{GEMINI_BASE}/{spec['model']}:generateContent"
            headers = {"Content-Type": "application/json", "x-goog-api-key": spec["key"]}
            status, data, text = self._post(url, headers, payload, timeout)
            if status != 200 or not isinstance(data, dict):
                detail = ""
                if isinstance(data, dict):
                    detail = str(data.get("error", ""))[:160]
                raise RuntimeError(f"HTTP {status} {detail or truncate(text, 120)}")
            candidates = data.get("candidates") or []
            if not candidates:
                raise RuntimeError("no candidates (possibly blocked)")
            parts = (candidates[0].get("content") or {}).get("parts") or []
            content = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict)).strip()
            if not content:
                raise RuntimeError("empty candidate text")
            return content
        if spec["type"] == "vercel":
            payload = {
                "persona": str(self.config.get("persona") or "vani"),
                "messages": self._openai_messages(messages),
            }
            status, data, text = self._post(spec["url"], {"Content-Type": "application/json"}, payload, timeout)
            if status != 200 or not isinstance(data, dict):
                detail = ""
                if isinstance(data, dict):
                    detail = str(data.get("error", ""))[:160]
                raise RuntimeError(f"HTTP {status} {detail or truncate(text, 120)}")
            reply = str(data.get("reply") or "").strip()
            if not reply:
                raise RuntimeError(str(data.get("error") or "empty reply from backend"))
            self.last_emotion = str(data.get("emotion") or "neutral").lower()
            return reply
        raise RuntimeError(f"unknown provider type {spec['type']}")

    # -------------------------------------------------------------- chat
    def chat(self, messages, temperature: float = 0.4, max_tokens: int = 600,
             timeout: float | None = None, providers=None):
        self.calls += 1
        self.last_emotion = "neutral"
        specs = self.providers if providers is None else providers
        if not specs:
            self.last_error = "no providers configured"
            return {"ok": False, "offline": True, "text": "", "provider": "offline",
                    "error": self.last_error}
        timeout = float(timeout or self.config.get("llm_timeout") or 30)
        errors = []
        for spec in specs:
            try:
                text = self._call_provider(spec, messages, temperature, max_tokens, timeout)
                if text:
                    self.last_provider = spec["name"]
                    self.last_error = ""
                    return {"ok": True, "offline": False, "text": text, "provider": spec["name"], "error": ""}
                errors.append(f"{spec['name']}: empty")
            except Exception as exc:
                msg = f"{spec['name']}: {truncate(str(exc), 140)}"
                errors.append(msg)
                if self.log:
                    self.log.debug("LLM provider failed: %s", msg)
        self.failures += 1
        self.last_error = "; ".join(errors)[-320:]
        return {"ok": False, "offline": True, "text": "", "provider": "offline", "error": self.last_error}

    def ask(self, prompt: str, context: str = "", history=None, temperature: float = 0.5,
            max_tokens: int = 400):
        system = self.persona_prompt()
        if context:
            system += ("\n\nRelevant long-term memory (Cerebro). Use only if helpful, never mention the graph itself:\n"
                       + context)
        messages = [{"role": "system", "content": system}]
        for item in (history or [])[-int(self.config.get("max_history") or 12):]:
            if isinstance(item, dict) and item.get("role") in ("user", "assistant") and item.get("content"):
                messages.append({"role": item["role"], "content": str(item["content"])})
        messages.append({"role": "user", "content": str(prompt)})
        res = self.chat(messages, temperature=temperature, max_tokens=max_tokens)
        if res.get("ok"):
            return {"ok": True, "offline": False, "text": res["text"], "provider": res["provider"], "error": ""}
        return {"ok": True, "offline": True, "text": self.offline_reply(prompt, context),
                "provider": "offline", "error": res.get("error", "")}

    def complete(self, prompt: str, system: str | None = None, temperature: float = 0.2,
                 max_tokens: int = 1600):
        if not self.providers:
            return None
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": str(prompt)})
        res = self.chat(messages, temperature=temperature, max_tokens=max_tokens, timeout=max(45.0, float(self.config.get("llm_timeout") or 30)))
        return res["text"] if res.get("ok") else None

    @staticmethod
    def parse_json(text):
        if not text:
            return None
        text = str(text).strip()
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        try:
            return json.loads(text)
        except Exception:
            pass
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except Exception:
                pass
        return None

    def ask_json(self, prompt: str, system: str | None = None, temperature: float = 0.1,
                 max_tokens: int = 900):
        text = self.complete(prompt, system=system, temperature=temperature, max_tokens=max_tokens)
        if text is None:
            return None
        return self.parse_json(text)

    def offline_reply(self, prompt: str, context: str = "") -> str:
        p = str(prompt or "").lower().strip()
        greeting = bool(re.search(r"\b(hi|hello|hey|namaste|namaskar|salaam|yo|good morning|good evening|good afternoon)\b", p))
        if greeting and len(p) < 40:
            return "Systems online, Boss. All local modules are operational and awaiting your command."
        if re.search(r"\b(how are you|kaise ho|kaisa hai|kya haal)\b", p):
            return "Running at peak efficiency, Boss. Every local subsystem is nominal."
        if re.search(r"\b(who are you|what are you|tum kaun|tera naam|your name)\b", p):
            return ("I am Chikki, Boss — your workstation orchestrator. The cloud cognition link is offline, "
                    "but my local tools, memory and voice core are fully operational.")
        if re.search(r"\b(thank|thanks|shukriya|dhanyavad)\b", p):
            return "Always at your service, Boss."
        if re.search(r"\b(what can you do|help me|capabilities|kya kar sakta|kya kar sakte)\b", p):
            return ("Boss, I can build apps and games, analyze your screen, pilot the workstation, manage phone "
                    "and Telegram, remember through Cerebro, learn new skills live, and run lockdown security. "
                    "For open conversation, set an AI key in Settings or configure the Vercel backend.")
        err = f" ({truncate(self.last_error, 90)})" if self.last_error else ""
        return (f"Boss, cloud AI link unavailable{err}. Local systems are ready. "
                "Give a direct command like 'screen dekho', 'open chrome', 'system health', or set an API key/backend in Settings.")

    # ------------------------------------------------------------- vision
    def analyze_image(self, image_path: str, prompt: str):
        """Ask a vision-capable provider about an image. Never raises."""
        if not self.providers:
            return {"ok": False, "offline": True, "error": "no vision provider configured", "text": ""}
        try:
            with open(image_path, "rb") as fh:
                raw = fh.read()
            b64 = base64.b64encode(raw).decode("ascii")
            mime = mimetypes.guess_type(str(image_path))[0] or "image/png"
        except Exception as exc:
            return {"ok": False, "offline": True, "error": f"cannot read image: {exc}", "text": ""}
        timeout = max(45.0, float(self.config.get("llm_timeout") or 30))
        errors = []
        for spec in self.providers:
            try:
                if spec["type"] == "gemini":
                    payload = {
                        "contents": [{"role": "user", "parts": [
                            {"inlineData": {"mimeType": mime, "data": b64}},
                            {"text": prompt},
                        ]}],
                        "generationConfig": {"temperature": 0.3, "maxOutputTokens": 500},
                    }
                    url = f"{GEMINI_BASE}/{spec['model']}:generateContent"
                    headers = {"Content-Type": "application/json", "x-goog-api-key": spec["key"]}
                    status, data, text = self._post(url, headers, payload, timeout)
                    if status != 200 or not isinstance(data, dict):
                        raise RuntimeError(f"HTTP {status}")
                    candidates = data.get("candidates") or []
                    if not candidates:
                        raise RuntimeError("no candidates")
                    parts = (candidates[0].get("content") or {}).get("parts") or []
                    content = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict)).strip()
                else:
                    payload = {
                        "model": spec["model"],
                        "messages": [
                            {"role": "system", "content": self.persona_prompt()},
                            {"role": "user", "content": [
                                {"type": "text", "text": prompt},
                                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                            ]},
                        ],
                        "temperature": 0.3, "max_tokens": 500,
                    }
                    headers = {"Content-Type": "application/json", **spec.get("headers", {}),
                               "Authorization": f"Bearer {spec['key']}"}
                    status, data, text = self._post(spec["url"], headers, payload, timeout)
                    if status != 200 or not isinstance(data, dict):
                        raise RuntimeError(f"HTTP {status}")
                    content = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
                if content:
                    self.last_provider = spec["name"]
                    return {"ok": True, "offline": False, "text": strip_markdown(content), "provider": spec["name"], "error": ""}
                errors.append(f"{spec['name']}: empty")
            except Exception as exc:
                errors.append(f"{spec['name']}: {truncate(str(exc), 100)}")
        self.last_error = "; ".join(errors)[-300:]
        return {"ok": False, "offline": True, "error": self.last_error, "text": ""}
