"""Text buffer and editor widget for Chikki Studio."""
from __future__ import annotations

import os
import re
from pathlib import Path

from . import theme as T

MAX_UNDO = 120

PY_KEYWORDS = {
    "False", "None", "True", "and", "as", "assert", "async", "await", "break", "class",
    "continue", "def", "del", "elif", "else", "except", "finally", "for", "from", "global",
    "if", "import", "in", "is", "lambda", "nonlocal", "not", "or", "pass", "raise", "return",
    "try", "while", "with", "yield", "match", "case",
}
PY_BUILTINS = {
    "print", "len", "range", "str", "int", "float", "bool", "list", "dict", "set", "tuple",
    "open", "enumerate", "zip", "map", "filter", "sum", "min", "max", "abs", "sorted", "type",
    "isinstance", "super", "self", "cls", "Exception", "ValueError", "RuntimeError", "Path",
}
JS_KEYWORDS = {
    "async", "await", "break", "case", "catch", "class", "const", "continue", "debugger",
    "default", "delete", "do", "else", "export", "extends", "finally", "for", "from",
    "function", "get", "if", "import", "in", "instanceof", "let", "new", "of", "return", "set",
    "static", "super", "switch", "this", "throw", "try", "typeof", "var", "void", "while",
    "with", "yield", "true", "false", "null", "undefined", "import", "as",
}
CLIKE_KEYWORDS = {
    "auto", "bool", "break", "case", "catch", "char", "class", "const", "continue", "default",
    "delete", "do", "double", "else", "enum", "extends", "extern", "final", "finally", "float",
    "for", "fn", "func", "function", "go", "if", "implements", "import", "in", "inline", "int",
    "interface", "let", "long", "loop", "match", "mod", "mutable", "namespace", "new", "nil",
    "not", "null", "or", "package", "private", "protected", "pub", "public", "range", "return",
    "short", "static", "struct", "super", "switch", "throws", "trait", "true", "false", "try",
    "type", "typedef", "union", "unsigned", "use", "using", "var", "virtual", "void",
    "volatile", "where", "while", "async", "await", "yield", "var", "char", "str", "String",
    "None", "True", "False", "self",
}

_PY_RE = re.compile(
    r"(?P<comment>#.*$)"
    r"|(?P<string>\"\"\"(?:\\.|[^\\])*?(?:\"\"\"|$)|'''(?:\\.|[^\\])*?(?:'''|$)"
    r"|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*')"
    r"|(?P<decorator>@[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)"
    r"|(?P<number>\b(?:0[xX][0-9a-fA-F]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\b)"
    r"|(?P<word>[A-Za-z_]\w*)"
    r"|(?P<space>\s+)"
    r"|(?P<other>.)"
)
_CLIKE_RE = re.compile(
    r"(?P<comment>//.*$)"
    r"|(?P<block>/\*.*?(?:\*/|$))"
    r"|(?P<string>\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)"
    r"|(?P<number>\b(?:0[xX][0-9a-fA-F]+|\d+(?:\.\d+)?)\b)"
    r"|(?P<word>[A-Za-z_$][\w$]*)"
    r"|(?P<space>\s+)"
    r"|(?P<other>.)"
)
_JSON_RE = re.compile(
    r"(?P<string>\"(?:\\.|[^\"\\])*\")"
    r"|(?P<number>-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)"
    r"|(?P<lit>\b(?:true|false|null)\b)"
    r"|(?P<punct>[{}\[\]:,])"
    r"|(?P<space>\s+)"
    r"|(?P<other>.)"
)
_HTML_RE = re.compile(r"(?P<comment><!--.*?(?:-->|$))|(?P<tag></?[^>]*>?)|(?P<other>[^<]+|<)", re.S)
_HTML_TAG_RE = re.compile(
    r"(?P<string>\"[^\"]*\"|'[^']*')|(?P<word>[A-Za-z_][\w:-]*)|(?P<space>\s+)|(?P<other>.)"
)
_CSS_RE = re.compile(
    r"(?P<comment>/\*.*?(?:\*/|$))"
    r"|(?P<string>\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*')"
    r"|(?P<hex>#[0-9a-fA-F]{3,8}\b)"
    r"|(?P<number>-?\b\d+(?:\.\d+)?(?:px|em|rem|%|vh|vw|s|ms|deg)?\b)"
    r"|(?P<word>[A-Za-z_-][\w-]*)"
    r"|(?P<space>\s+)"
    r"|(?P<other>.)"
)
_MD_INLINE = re.compile(r"(?P<code>`[^`]+`)|(?P<bold>\*\*[^*]+\*\*)|(?P<link>\[[^\]]*\]\([^)]*\))|(?P<other>[^`*\[]+|\*\*|.)")


def language_for(path_or_name) -> str:
    suffix = Path(str(path_or_name or "")).suffix.lower()
    if suffix == ".py":
        return "python"
    if suffix in (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"):
        return "javascript"
    if suffix == ".json":
        return "json"
    if suffix in (".html", ".htm", ".xml", ".svg"):
        return "html"
    if suffix == ".css":
        return "css"
    if suffix in (".md", ".markdown"):
        return "markdown"
    if suffix == ".java":
        return "java"
    if suffix in (".c", ".h", ".cpp", ".hpp", ".cc", ".cs"):
        return "cpp"
    if suffix == ".go":
        return "go"
    if suffix == ".rs":
        return "rust"
    if suffix in (".sh", ".bash"):
        return "shell"
    return "text"


def _word_color(word: str, lang: str, next_nonspace: str, keywords: set) -> tuple:
    if word in keywords:
        return T.KEYWORD
    if lang == "python":
        if word in ("True", "False", "None"):
            return T.KEYWORD
        if word in PY_BUILTINS:
            return T.CYAN
    if next_nonspace == "(":
        return T.FUNCTION
    if word[:1].isupper():
        return T.CLASS
    return T.TEXT


def highlight_line(line: str, language: str = "text"):
    """Return a list of (text, colour) spans covering the whole line."""
    line = str(line or "").expandtabs(4)
    if not line:
        return []
    lang = (language or "text").lower()
    if lang == "json":
        return _highlight_json(line)
    if lang == "python":
        return _highlight_regex(line, _PY_RE, PY_KEYWORDS, lang)
    if lang == "javascript":
        return _highlight_regex(line, _CLIKE_RE, JS_KEYWORDS, lang)
    if lang in ("java", "cpp", "go", "rust", "shell"):
        return _highlight_regex(line, _CLIKE_RE, CLIKE_KEYWORDS, lang)
    if lang == "html":
        return _highlight_html(line)
    if lang == "css":
        return _highlight_css(line)
    if lang == "markdown":
        return _highlight_markdown(line)
    return [(line, T.TEXT)]


def _highlight_regex(line, pattern, keywords, lang):
    out = []
    for m in pattern.finditer(line):
        kind = m.lastgroup
        text = m.group(0)
        if kind == "comment":
            color = T.COMMENT
        elif kind == "block":
            color = T.COMMENT
        elif kind == "string":
            color = T.STRING
        elif kind == "decorator":
            color = T.DECORATOR
        elif kind == "number":
            color = T.NUMBER
        elif kind == "word":
            rest = line[m.end():]
            nxt = rest.lstrip()[:1]
            color = _word_color(text, lang, nxt, keywords)
        else:
            color = T.TEXT
        if out and out[-1][1] == color and kind not in ("comment", "block", "string"):
            out[-1] = (out[-1][0] + text, color)
        else:
            out.append((text, color))
    return out


def _highlight_json(line):
    out = []
    for m in _JSON_RE.finditer(line):
        kind = m.lastgroup
        text = m.group(0)
        if kind == "string":
            rest = line[m.end():]
            color = T.CYAN if rest.lstrip().startswith(":") else T.STRING
        elif kind == "number":
            color = T.NUMBER
        elif kind == "lit":
            color = T.KEYWORD
        elif kind == "punct":
            color = T.PURPLE
        else:
            color = T.TEXT
        if out and out[-1][1] == color and kind not in ("string",):
            out[-1] = (out[-1][0] + text, color)
        else:
            out.append((text, color))
    return out


def _highlight_html(line):
    out = []
    for m in _HTML_RE.finditer(line):
        kind = m.lastgroup
        text = m.group(0)
        if kind == "comment":
            out.append((text, T.COMMENT))
            continue
        if kind == "tag":
            first_word = True
            for tm in _HTML_TAG_RE.finditer(text):
                tk = tm.lastgroup
                tt = tm.group(0)
                if tk == "string":
                    col = T.STRING
                elif tk == "word":
                    if first_word and tt.lower() not in ("doctype",):
                        col = T.ACCENT if not text.lstrip().startswith("<") else T.KEYWORD
                        first_word = False
                    elif first_word:
                        col = T.ACCENT
                        first_word = False
                    else:
                        col = T.YELLOW
                else:
                    col = T.TEXT_DIM
                out.append((tt, col))
            continue
        rest = text.split("<", 1)
        if rest[0]:
            out.append((rest[0], T.TEXT))
        if len(rest) > 1:
            out.append(("<", T.TEXT_DIM))
    return out


def _highlight_css(line):
    out = []
    in_block = False
    for m in _CSS_RE.finditer(line):
        kind = m.lastgroup
        text = m.group(0)
        if kind == "comment":
            col = T.COMMENT
        elif kind == "string":
            col = T.STRING
        elif kind == "hex":
            col = T.NUMBER
        elif kind == "number":
            col = T.NUMBER
        elif kind == "word":
            rest = line[m.end():]
            nxt = rest.lstrip()[:1]
            if in_block and nxt == ":":
                col = T.KEYWORD
            elif nxt == "(":
                col = T.FUNCTION
            else:
                col = T.CLASS if not in_block else T.YELLOW
        else:
            col = T.TEXT
            if "{" in text:
                in_block = True
            elif "}" in text:
                in_block = False
        if out and out[-1][1] == col and kind not in ("word", "string", "comment"):
            out[-1] = (out[-1][0] + text, col)
        else:
            out.append((text, col))
    return out


def _highlight_markdown(line):
    stripped = line.lstrip()
    if stripped.startswith("```"):
        return [(line, T.COMMENT)]
    if stripped.startswith("#"):
        return [(line, T.ACCENT)]
    lead = line[: len(line) - len(stripped)]
    out = []
    if lead:
        out.append((lead, T.TEXT))
    if re.match(r"^[-*+]\s|^\d+\.\s|^>\s", stripped):
        m = re.match(r"^([-*+>]|\d+\.)(\s+)", stripped)
        if m:
            out.append((m.group(0), T.KEYWORD))
            stripped = stripped[m.end():]
    for m in _MD_INLINE.finditer(stripped):
        kind = m.lastgroup
        text = m.group(0)
        if kind == "code":
            col = T.STRING
        elif kind == "bold":
            col = T.YELLOW
        elif kind == "link":
            col = T.BLUE
        else:
            col = T.TEXT
        out.append((text, col))
    return out


class TextBuffer:
    """Editable multi-line text buffer with cursor, undo/redo and file persistence."""

    def __init__(self, path=None, text: str = "", smart_indent: bool = True):
        self.path = Path(path) if path else None
        self.smart_indent = smart_indent
        normalized = str(text if text is not None else "").replace("\r\n", "\n").replace("\r", "\n")
        self.lines = normalized.split("\n") if normalized != "" else [""]
        self.line = 0
        self.col = 0
        self.anchor = None
        self.dirty = False
        self.language = language_for(self.path.name) if self.path else "text"
        self._undo = []
        self._redo = []
        self._saved_state = (list(self.lines), 0, 0)

    # ------------------------------------------------------------- persistence
    @classmethod
    def from_file(cls, path):
        path = Path(path)
        raw = path.read_text(encoding="utf-8", errors="replace")
        buf = cls(path=path, text=raw)
        buf.dirty = False
        return buf

    def text(self) -> str:
        return "\n".join(self.lines)

    def set_path(self, path):
        self.path = Path(path) if path else None
        self.language = language_for(self.path.name) if self.path else "text"

    def save(self, path=None):
        if path is not None:
            self.set_path(path)
        if self.path is None:
            raise ValueError("no file path set")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(self.text(), encoding="utf-8")
        self.dirty = False
        self._saved_state = (list(self.lines), self.line, self.col)
        return self.path

    # ------------------------------------------------------------- cursor / edits
    def _snapshot(self):
        return (list(self.lines), self.line, self.col, self.anchor)

    def _restore(self, state):
        self.lines = state[0]
        self.line, self.col = state[1], state[2]
        self.anchor = state[3] if len(state) > 3 else None

    def _push_undo(self):
        self._undo.append(self._snapshot())
        if len(self._undo) > MAX_UNDO:
            self._undo = self._undo[-MAX_UNDO:]
        self._redo.clear()

    def _clamp(self):
        if not self.lines:
            self.lines = [""]
        self.line = max(0, min(int(self.line), len(self.lines) - 1))
        self.col = max(0, min(int(self.col), len(self.lines[self.line])))

    def set_cursor(self, line, col=0, extend=False):
        if extend:
            if self.anchor is None:
                self.anchor = (self.line, self.col)
        else:
            self.anchor = None
        self.line = max(0, min(int(line), len(self.lines) - 1))
        self.col = max(0, min(int(col), len(self.lines[self.line])))

    # ------------------------------------------------------------- selection
    def selection_bounds(self):
        if self.anchor is None:
            return None
        a, b = self.anchor, (self.line, self.col)
        if a == b:
            return None
        return (a, b) if a < b else (b, a)

    def has_selection(self) -> bool:
        return self.selection_bounds() is not None

    def selected_text(self) -> str:
        sel = self.selection_bounds()
        if not sel:
            return ""
        (sl, sc), (el, ec) = sel
        if sl == el:
            return self.lines[sl][sc:ec]
        parts = [self.lines[sl][sc:]] + self.lines[sl + 1:el] + [self.lines[el][:ec]]
        return "\n".join(parts)

    def _delete_selection_raw(self) -> bool:
        sel = self.selection_bounds()
        if not sel:
            self.anchor = None
            return False
        (sl, sc), (el, ec) = sel
        if sl == el:
            self.lines[sl] = self.lines[sl][:sc] + self.lines[sl][ec:]
        else:
            self.lines[sl] = self.lines[sl][:sc] + self.lines[el][ec:]
            del self.lines[sl + 1: el + 1]
        self.line, self.col = sl, sc
        self.anchor = None
        self.dirty = True
        self._clamp()
        return True

    def delete_selection(self) -> bool:
        if not self.has_selection():
            return False
        self._push_undo()
        return self._delete_selection_raw()

    def select_all(self):
        self.anchor = (0, 0)
        self.line = len(self.lines) - 1
        self.col = len(self.lines[self.line])

    def cursor_pos(self):
        return self.line, self.col

    def insert(self, text: str):
        text = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
        if not text:
            return
        self._push_undo()
        self._delete_selection_raw()
        parts = text.split("\n")
        line = self.lines[self.line]
        before, after = line[: self.col], line[self.col:]
        if len(parts) == 1:
            self.lines[self.line] = before + parts[0] + after
            self.col += len(parts[0])
        else:
            self.lines[self.line] = before + parts[0]
            last = parts[-1]
            middle = parts[1:-1]
            self.lines[self.line + 1: self.line + 1] = middle + [last + after]
            self.line += len(parts) - 1
            self.col = len(last)
        self.anchor = None
        self.dirty = True
        self._clamp()

    def newline(self):
        self._push_undo()
        self._delete_selection_raw()
        current = self.lines[self.line]
        before = current[: self.col]
        lead_match = re.match(r"[ \t]*", current)
        indent = lead_match.group(0) if lead_match else ""
        if self.smart_indent:
            lang = self.language
            if lang == "python" and before.rstrip().endswith(":"):
                indent += "    "
            elif lang == "javascript" and before.rstrip().endswith("{"):
                indent += "    "
        parts = ["", indent]
        line = self.lines[self.line]
        after = line[self.col:]
        self.lines[self.line] = before
        self.lines.insert(self.line + 1, indent + after)
        self.line += 1
        self.col = len(indent)
        self.anchor = None
        self.dirty = True
        self._clamp()

    def backspace(self):
        if self.has_selection():
            self.delete_selection()
            return
        if self.col == 0 and self.line == 0:
            return
        self._push_undo()
        if self.col > 0:
            line = self.lines[self.line]
            self.lines[self.line] = line[: self.col - 1] + line[self.col:]
            self.col -= 1
        else:
            prev = self.lines[self.line - 1]
            self.lines[self.line - 1] = prev + self.lines[self.line]
            del self.lines[self.line]
            self.line -= 1
            self.col = len(prev)
        self.anchor = None
        self.dirty = True
        self._clamp()

    def delete(self):
        if self.has_selection():
            self.delete_selection()
            return
        line = self.lines[self.line]
        if self.col < len(line):
            self._push_undo()
            self.lines[self.line] = line[: self.col] + line[self.col + 1:]
            self.dirty = True
        elif self.line + 1 < len(self.lines):
            self._push_undo()
            self.lines[self.line] = line + self.lines[self.line + 1]
            del self.lines[self.line + 1]
            self.dirty = True
        self.anchor = None
        self._clamp()

    def tab(self):
        self.insert("    ")

    def undo(self):
        if not self._undo:
            return False
        self._redo.append(self._snapshot())
        self._restore(self._undo.pop())
        self.dirty = True
        self._clamp()
        return True

    def redo(self):
        if not self._redo:
            return False
        self._undo.append(self._snapshot())
        self._restore(self._redo.pop())
        self.dirty = True
        self._clamp()
        return True

    def move(self, dx=0, dy=0, ctrl=False, end_home=None, extend=False):
        old = (self.line, self.col)
        if extend:
            if self.anchor is None:
                self.anchor = old
        else:
            self.anchor = None
        if end_home == "home":
            line = self.lines[self.line]
            first_nonspace = len(line) - len(line.lstrip())
            self.col = first_nonspace if self.col != first_nonspace else 0
            return
        if end_home == "end":
            self.col = len(self.lines[self.line])
            return
        if dx:
            if ctrl:
                line = self.lines[self.line]
                if dx < 0:
                    col = self.col
                    while col > 0 and line[col - 1].isspace():
                        col -= 1
                    while col > 0 and not line[col - 1].isspace():
                        col -= 1
                    self.col = col
                else:
                    col = self.col
                    n = len(line)
                    while col < n and not line[col].isspace():
                        col += 1
                    while col < n and line[col].isspace():
                        col += 1
                    self.col = col
            else:
                self.col += dx
                if self.col < 0:
                    if self.line > 0:
                        self.line -= 1
                        self.col = len(self.lines[self.line])
                    else:
                        self.col = 0
                elif self.col > len(self.lines[self.line]):
                    if self.line + 1 < len(self.lines):
                        self.line += 1
                        self.col = 0
                    else:
                        self.col = len(self.lines[self.line])
        if dy:
            self.line += dy
        self._clamp()

    def delete_word(self):
        if self.has_selection():
            self.delete_selection()
            return
        if self.col == 0:
            self.backspace()
            return
        line = self.lines[self.line]
        col = self.col
        while col > 0 and line[col - 1].isspace():
            col -= 1
        while col > 0 and not line[col - 1].isspace():
            col -= 1
        if col < self.col:
            self._push_undo()
            self.lines[self.line] = line[:col] + line[self.col:]
            self.col = col
            self.dirty = True
            self._clamp()


class EditorView:
    """Renders and hit-tests a TextBuffer; editing logic lives in TextBuffer."""

    def __init__(self, font_size: int = 15, line_height: int = 21, pad_x: int = 10, pad_y: int = 8):
        self.font_size = font_size
        self.line_height = line_height
        self.pad_x = pad_x
        self.pad_y = pad_y
        self.scroll_line = 0
        self.scroll_x = 0
        self.follow_cursor = True
        self._char_w = 9
        self._gutter_digits = 2

    def ensure_visible(self, buf: TextBuffer, view_lines: int):
        view_lines = max(1, int(view_lines))
        if buf.line < self.scroll_line:
            self.scroll_line = buf.line
        elif buf.line >= self.scroll_line + view_lines:
            self.scroll_line = buf.line - view_lines + 1
        self.scroll_line = max(0, min(self.scroll_line, max(0, len(buf.lines) - 1)))

    def scroll(self, buf: TextBuffer, delta_lines: int, view_lines: int):
        max_scroll = max(0, len(buf.lines) - view_lines)
        self.scroll_line = max(0, min(self.scroll_line + int(delta_lines), max_scroll))
        self.follow_cursor = False

    def scroll_horizontal(self, delta_chars: int, max_chars: int = 0):
        self.scroll_x = max(0, self.scroll_x + int(delta_chars))

    def char_width(self, font):
        return max(1, font.size("M")[0])

    def col_to_x(self, line: str, col: int, char_w: int) -> int:
        display_col = len(line[:col].expandtabs(4))
        return display_col * char_w

    def pos_to_cursor(self, buf: TextBuffer, rect, pos, font):
        inner_x = pos[0] - rect.left - self.gutter_width(buf, font) - self.pad_x
        inner_y = pos[1] - rect.top - self.pad_y
        line_idx = self.scroll_line + max(0, int(inner_y // self.line_height))
        line_idx = max(0, min(line_idx, len(buf.lines) - 1))
        char_w = self.char_width(font)
        target_disp = max(0, int((inner_x + self.scroll_x * char_w) // char_w))
        line_text = buf.lines[line_idx].expandtabs(4)
        # map display column back to raw column
        disp = 0
        col = 0
        for i, ch in enumerate(buf.lines[line_idx]):
            w = 4 if ch == "\t" else 1
            if disp + w > target_disp:
                break
            disp += w
            col = i + 1
        if target_disp >= len(line_text):
            col = len(buf.lines[line_idx])
        return line_idx, col

    def gutter_width(self, buf: TextBuffer, font) -> int:
        digits = max(3, len(str(len(buf.lines))))
        self._gutter_digits = digits
        return digits * self.char_width(font) + 22

    def render(self, surface, rect, buf: TextBuffer, fonts, focused: bool = True, blink_on: bool = True):
        import pygame
        fps_rect = pygame.Rect(rect)
        pygame.draw.rect(surface, T.EDITOR_BG, fps_rect)
        font = fonts["mono"]
        char_w = self.char_width(font)
        self._char_w = char_w
        gutter_w = self.gutter_width(buf, font)
        # gutter background
        gutter_rect = pygame.Rect(fps_rect.left, fps_rect.top, gutter_w, fps_rect.height)
        pygame.draw.rect(surface, T.GUTTER, gutter_rect)
        pygame.draw.line(surface, T.BORDER, (gutter_rect.right, fps_rect.top),
                         (gutter_rect.right, fps_rect.bottom))
        visible = max(1, (fps_rect.height - self.pad_y * 2) // self.line_height)
        if self.follow_cursor:
            self.ensure_visible(buf, visible)
        else:
            max_scroll = max(0, len(buf.lines) - visible)
            self.scroll_line = max(0, min(self.scroll_line, max_scroll))
        top_line = self.scroll_line
        left_clip = fps_rect.left + gutter_w
        text_rect = pygame.Rect(left_clip, fps_rect.top, fps_rect.width - gutter_w, fps_rect.height)
        prev_clip = surface.get_clip()
        surface.set_clip(text_rect)
        for row in range(visible + 1):
            idx = top_line + row
            if idx >= len(buf.lines):
                break
            y = fps_rect.top + self.pad_y + row * self.line_height
            if idx == buf.line and focused:
                pygame.draw.rect(surface, T.CURRENT_LINE,
                                 pygame.Rect(left_clip, y, text_rect.width, self.line_height))
            line = buf.lines[idx]
            sel = buf.selection_bounds() if focused else None
            if sel:
                (sel_sl, sel_sc), (sel_el, sel_ec) = sel
                if sel_sl <= idx <= sel_el:
                    start_col = sel_sc if idx == sel_sl else 0
                    end_col = sel_ec if idx == sel_el else len(line)
                    if end_col > start_col:
                        sx = left_clip + self.pad_x + self.col_to_x(line, min(start_col, len(line)), char_w) - self.scroll_x * char_w
                        ex = left_clip + self.pad_x + self.col_to_x(line, min(end_col, len(line)), char_w) - self.scroll_x * char_w
                        sel_rect = pygame.Rect(int(sx), y, max(1, int(ex - sx)), self.line_height)
                        pygame.draw.rect(surface, T.SELECTION, sel_rect)
            x = left_clip + self.pad_x - self.scroll_x * char_w
            for span, color in highlight_line(line, buf.language):
                rendered = font.render(span, True, color)
                surface.blit(rendered, (int(x), int(y + (self.line_height - rendered.get_height()) // 2)))
                x += len(span) * char_w
            if idx == buf.line and focused and blink_on:
                cursor_x = left_clip + self.pad_x + self.col_to_x(line, buf.col, char_w) - self.scroll_x * char_w
                if cursor_x < left_clip:
                    cursor_x = left_clip
                if cursor_x > text_rect.right - 2:
                    cursor_x = text_rect.right - 2
                pygame.draw.line(surface, T.TEXT_BRIGHT, (int(cursor_x), y + 2),
                                 (int(cursor_x), y + self.line_height - 2), 2)
        surface.set_clip(prev_clip)
        # line numbers on top
        num_font = fonts["small"]
        for row in range(visible + 1):
            idx = top_line + row
            if idx >= len(buf.lines):
                break
            y = fps_rect.top + self.pad_y + row * self.line_height
            num_color = T.TEXT if idx == buf.line else T.TEXT_MUTED
            if idx == buf.line and focused:
                pygame.draw.rect(surface, T.PANEL_DARK,
                                 pygame.Rect(fps_rect.left, y, gutter_w, self.line_height))
            label = num_font.render(str(idx + 1), True, num_color)
            surface.blit(label, (gutter_rect.right - 10 - label.get_width(), y + 2))
        # horizontal scrollbar
        total_cols = max((len(l.expandtabs(4)) for l in buf.lines), default=0) + 2
        if total_cols * char_w > text_rect.width:
            max_scroll = max(1, total_cols - max(1, text_rect.width // char_w))
            self.scroll_x = max(0, min(self.scroll_x, max_scroll))
            track = pygame.Rect(text_rect.left, text_rect.bottom - 8, text_rect.width, 8)
            pygame.draw.rect(surface, T.PANEL, track)
            thumb_w = max(30, int(track.width * min(1.0, (text_rect.width // char_w) / max(1, total_cols))))
            max_x = max(1, track.width - thumb_w)
            thumb = pygame.Rect(track.left + int(max_x * (self.scroll_x / max_scroll)), track.top, thumb_w, 8)
            pygame.draw.rect(surface, T.SCROLLBAR_THUMB, thumb)
        # vertical scrollbar
        total_lines = len(buf.lines)
        if total_lines > visible:
            track = pygame.Rect(fps_rect.right - 8, fps_rect.top, 8, fps_rect.height)
            pygame.draw.rect(surface, T.PANEL, track)
            thumb_h = max(28, int(track.height * visible / total_lines))
            max_y = max(1, track.height - thumb_h)
            max_scroll = max(1, total_lines - visible)
            thumb = pygame.Rect(track.left, track.top + int(max_y * (self.scroll_line / max_scroll)), 8, thumb_h)
            pygame.draw.rect(surface, T.SCROLLBAR_THUMB, thumb)
        return visible
