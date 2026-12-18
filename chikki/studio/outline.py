"""Symbol extraction for the Outline panel."""
from __future__ import annotations

import re


def extract_outline(text: str, language: str):
    """Extract symbol names from source text for the Outline panel."""
    items = []
    lang = (language or "text").lower()
    for idx, line in enumerate(str(text or "").split("\n")):
        stripped = line.strip()
        if not stripped:
            continue
        if lang == "python":
            m = re.match(r"^(\s*)(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\(", line)
            if m:
                kind = "method" if m.group(1) else "function"
                items.append({"name": m.group(2), "kind": kind, "line": idx,
                              "indent": len(m.group(1)) // 4 + 1})
                continue
            m = re.match(r"^(\s*)class\s+([A-Za-z_]\w*)", line)
            if m:
                items.append({"name": m.group(2), "kind": "class", "line": idx,
                              "indent": len(m.group(1)) // 4 + 1})
        elif lang in ("javascript", "java", "cpp", "go", "rust"):
            m = re.match(r"^(\s*)(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(", line)
            if m:
                items.append({"name": m.group(2), "kind": "function", "line": idx,
                              "indent": len(m.group(1)) // 4 + 1})
                continue
            m = re.match(r"^(\s*)(?:export\s+)?(?:default\s+)?class\s+([A-Za-z_$][\w$]*)", line)
            if m:
                items.append({"name": m.group(2), "kind": "class", "line": idx,
                              "indent": len(m.group(1)) // 4 + 1})
                continue
            m = re.match(r"^(\s*)(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?"
                         r"(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>", line)
            if m:
                items.append({"name": m.group(2), "kind": "function", "line": idx,
                              "indent": len(m.group(1)) // 4 + 1})
                continue
            if lang in ("rust", "go"):
                m = re.match(r"^(\s*)(?:pub\s+)?(?:async\s+)?(?:fn|func|def)\s+([A-Za-z_]\w*)", line)
                if m:
                    items.append({"name": m.group(2), "kind": "function", "line": idx,
                                  "indent": len(m.group(1)) // 4 + 1})
                    continue
                m = re.match(r"^(\s*)(?:pub\s+)?(?:struct|interface|enum|trait|type)\s+([A-Za-z_]\w*)", line)
                if m:
                    items.append({"name": m.group(2), "kind": "class", "line": idx,
                                  "indent": len(m.group(1)) // 4 + 1})
        elif lang == "markdown":
            m = re.match(r"^(\s*)(#{1,6})\s+(.+?)\s*#*\s*$", line)
            if m:
                items.append({"name": m.group(3), "kind": "heading", "line": idx,
                              "indent": max(0, len(m.group(2)) - 2)})
        elif lang == "json":
            m = re.match(r'^(\s*)"([^"]+)"\s*:\s*(.*)$', line)
            if m:
                rest = m.group(3).strip()
                kind = "class" if rest.startswith(("{", "[")) else "key"
                items.append({"name": m.group(2), "kind": kind, "line": idx,
                              "indent": len(m.group(1)) // 2})
    return items
