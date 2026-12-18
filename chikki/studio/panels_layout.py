"""Layout and hit-region helpers for the tree, side panels, bottom panel and dialogs."""
from __future__ import annotations

from pathlib import Path

import pygame

from . import theme as T
from .outline import extract_outline
from .runner import IGNORED_DIRS


class PanelLayoutMixin:
    # ------------------------------------------------------------- explorer
    def _tree_entries(self, limit=1500):
        root = self.project_dir
        if not root.is_dir():
            return []
        entries = [{"path": root, "is_dir": True, "depth": 0}]
        visited = set()
        try:
            visited.add(str(root.resolve()))
        except Exception:
            pass

        def walk(path, depth):
            if len(entries) >= limit:
                return
            try:
                items = sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
            except Exception:
                return
            for item in items:
                if len(entries) >= limit:
                    return
                if item.name in IGNORED_DIRS:
                    continue
                if item.name.startswith(".") and item.is_dir():
                    continue
                if item.is_dir():
                    try:
                        resolved = str(item.resolve())
                    except Exception:
                        resolved = str(item)
                    if resolved in visited:
                        continue
                    visited.add(resolved)
                    entries.append({"path": item, "is_dir": True, "depth": depth})
                    if item in self.expanded:
                        walk(item, depth + 1)
                else:
                    entries.append({"path": item, "is_dir": False, "depth": depth})

        walk(root, 1)
        return entries

    def _tree_hits(self, lay=None):
        rect = (lay or self.layout).get("explorer")
        if not rect:
            return []
        view = pygame.Rect(rect.left, rect.top + 34, rect.width, max(0, rect.height - 34))
        row_h = 23
        visible = max(1, view.height // row_h)
        entries = self._tree_entries()
        max_scroll = max(0, len(entries) - visible)
        self.tree_scroll = max(0, min(self.tree_scroll, max_scroll))
        out = []
        y = view.top - self.tree_scroll * row_h
        for idx in range(self.tree_scroll, min(len(entries), self.tree_scroll + visible + 1)):
            row = pygame.Rect(view.left, y, view.width, row_h)
            if row.bottom > view.top and row.top < view.bottom:
                out.append({"entry": entries[idx], "rect": row, "index": idx})
            y += row_h
        return out

    # ------------------------------------------------------------- right panel
    def _right_tab_hits(self, lay=None):
        rect = (lay or self.layout).get("right")
        if not rect:
            return {}
        x = rect.left + 6
        out = {}
        for key, label in (("ai", "Chikki AI"), ("outline", "Outline")):
            w = self._text_size(label, "ui")[0] + 30
            out[key] = pygame.Rect(x, rect.top, w, 34)
            x += w + 2
        return out

    def _right_content(self, lay=None):
        rect = (lay or self.layout).get("right")
        if not rect:
            return None
        return pygame.Rect(rect.left + 1, rect.top + 34, rect.width - 1, max(0, rect.height - 34))

    def _ai_rects(self, lay=None):
        content = self._right_content(lay)
        if not content:
            return None
        margin, input_h, send_w = 10, 34, 54
        input_rect = pygame.Rect(content.left + margin, content.bottom - margin - input_h,
                                 max(60, content.width - margin * 2 - send_w - 6), input_h)
        send_rect = pygame.Rect(input_rect.right + 6, input_rect.top, send_w, input_h)
        log = pygame.Rect(content.left + 8, content.top + 6, content.width - 16,
                          max(20, input_rect.top - 8 - (content.top + 6)))
        return {"content": content, "log": log, "input": input_rect, "send": send_rect}

    def _ai_bubble_layout(self, log_w):
        max_bubble = max(130, int(log_w * 0.84))
        inner = max(80, max_bubble - 18)
        items, y = [], 0
        for msg in self.ai_messages:
            role = msg.get("role", "assistant")
            if role == "system":
                lines = self._wrap_text(msg.get("text", ""), "ui", max(80, log_w - 28))
            else:
                lines = self._wrap_text(msg.get("text", ""), "ui", inner)
            h = 24 + len(lines) * 18
            items.append({"msg": msg, "role": role, "lines": lines, "h": h, "y": y})
            y += h + 8
        if self.ai_busy:
            items.append({"msg": {"role": "assistant", "text": ""}, "role": "thinking",
                          "lines": ["Chikki is thinking..."], "h": 42, "y": y})
            y += 42 + 8
        return items, y

    # ---------------------------------------------------------------- outline
    def _outline_content(self, lay=None):
        content = self._right_content(lay)
        if not content:
            return None
        header = pygame.Rect(content.left, content.top, content.width, 28)
        body = pygame.Rect(content.left, content.top + 28, content.width, max(0, content.height - 28))
        return header, body

    def _outline_items(self):
        buf = self._active_buffer()
        if buf is None:
            return [], None
        return extract_outline(buf.text(), buf.language), buf.path

    def _outline_layout(self, lay=None):
        oc = self._outline_content(lay)
        if not oc:
            return None
        header, body = oc
        items, path = self._outline_items()
        row_h = 25
        visible = max(1, body.height // row_h)
        max_scroll = max(0, len(items) - visible)
        self.outline_scroll = max(0, min(self.outline_scroll, max_scroll))
        rows = []
        y = body.top - self.outline_scroll * row_h
        for idx in range(self.outline_scroll, min(len(items), self.outline_scroll + visible + 1)):
            r = pygame.Rect(body.left, y, body.width, row_h)
            if r.bottom > body.top and r.top < body.bottom:
                rows.append((r, items[idx]))
            y += row_h
        return {"header": header, "body": body, "items": items, "rows": rows, "path": path,
                "visible": visible, "max_scroll": max_scroll, "row_h": row_h}

    # ------------------------------------------------------------ bottom panel
    def _bottom_tab_label(self, key):
        if key == "problems":
            n = len(self.problems)
            return f"Problems ({n})" if n else "Problems"
        return "Terminal" if key == "terminal" else "Run"

    def _bottom_header_hits(self, lay=None):
        rect = (lay or self.layout).get("bottom")
        if not rect:
            return {}
        header = pygame.Rect(rect.left, rect.top, rect.width, 30)
        x = header.left + 6
        tabs = {}
        for key in ("terminal", "run", "problems"):
            label = self._bottom_tab_label(key)
            w = self._text_size(label, "ui")[0] + 24
            tabs[key] = pygame.Rect(x, header.top, w, header.height)
            x += w + 2
        close_rect = pygame.Rect(header.right - 28, header.top + 4, 22, 22)
        clear_rect = pygame.Rect(close_rect.left - 52, header.top + 5, 46, 20)
        return {"header": header, "tabs": tabs, "close": close_rect, "clear": clear_rect}

    def _bottom_content(self, lay=None):
        rect = (lay or self.layout).get("bottom")
        if not rect:
            return None
        return pygame.Rect(rect.left, rect.top + 30, rect.width, max(0, rect.height - 30))

    def _bottom_log_rect(self, lay=None):
        content = self._bottom_content(lay)
        if not content:
            return None
        if self.bottom_tab == "terminal":
            return pygame.Rect(content.left, content.top, content.width, max(0, content.height - 24))
        return content

    def _term_input_rect(self, lay=None):
        content = self._bottom_content(lay)
        if not content:
            return None
        return pygame.Rect(content.left, content.bottom - 24, content.width, 24)

    def _problem_rows(self, lay=None):
        content = self._bottom_content(lay)
        if not content:
            return []
        row_h = 26
        visible = max(1, content.height // row_h)
        max_scroll = max(0, len(self.problems) - visible)
        self.log_scroll["problems"] = max(0, min(self.log_scroll["problems"], max_scroll))
        rows = []
        y = content.top - self.log_scroll["problems"] * row_h
        start = self.log_scroll["problems"]
        for idx in range(start, min(len(self.problems), start + visible + 1)):
            r = pygame.Rect(content.left, y, content.width, row_h)
            if r.bottom > content.top and r.top < content.bottom:
                rows.append((r, self.problems[idx]))
            y += row_h
        return rows

    def _channel_lines(self, tab):
        if tab == "terminal":
            return self.terminal_lines
        if tab == "run":
            return self.run_lines
        return []

    def _log_metrics(self, tab, lay=None):
        rect = self._bottom_log_rect(lay)
        if not rect:
            return None, 0, 1
        if tab == "problems":
            visible = max(1, rect.height // 26)
            return rect, visible, len(self.problems)
        visible = max(1, (rect.height - 6) // 17)
        return rect, visible, len(self._channel_lines(tab))

    def _bottom_max_scroll(self, tab, lay=None):
        _rect, visible, total = self._log_metrics(tab, lay)
        return max(0, total - visible)

    # ------------------------------------------------------------------ modal
    def _modal_layout(self, lay=None):
        lay = lay or self.layout
        m = self.modal
        if not m:
            return None
        W, H = lay["full"].width, lay["full"].height
        w = min(560, max(360, W - 80))
        inner_w = w - 40
        kind = m.get("kind", "message")
        title_h = self._text_size(m.get("title", ""), "med_bold")[1]
        error_lines = self._wrap_text(m.get("error", ""), "small", inner_w) if m.get("error") else []
        out = {"kind": kind, "buttons": []}
        if kind == "input":
            label_lines = self._wrap_text(m.get("label", ""), "ui", inner_w)
            hint_lines = self._wrap_text(m.get("hint", ""), "small", inner_w) if m.get("hint") else []
            h = 18 + title_h + 14 + len(label_lines) * 19 + 10 + 36
            if hint_lines:
                h += 8 + len(hint_lines) * 16
            if error_lines:
                h += 8 + len(error_lines) * 16
            h += 20 + 34 + 18
            rect = pygame.Rect((W - w) // 2, max(30, (H - h) // 2), w, h)
            y = rect.top + 16
            title_pos = (rect.left + 20, y)
            y += title_h + 14
            label_positions = []
            for line in label_lines:
                label_positions.append((line, rect.left + 20, y))
                y += 19
            y += 10
            input_rect = pygame.Rect(rect.left + 20, y, inner_w, 36)
            y += 36 + 8
            hint_positions = []
            for line in hint_lines:
                hint_positions.append((line, rect.left + 20, y))
                y += 16
            if hint_lines:
                y += 8
            error_positions = []
            for line in error_lines:
                error_positions.append((line, rect.left + 20, y))
                y += 16
            buttons = [("Cancel", "cancel", False), (m.get("submit", "OK"), "submit", True)]
            hits = self._modal_button_hits(rect, buttons)
            out.update({
                "rect": rect, "title": m.get("title", ""), "title_pos": title_pos,
                "label_positions": label_positions, "input_rect": input_rect,
                "hint_positions": hint_positions, "error_positions": error_positions,
                "buttons": hits, "value": m.get("value", ""), "select_all": m.get("select_all", False),
            })
        else:
            msg_lines = self._wrap_text(m.get("message", ""), "ui", inner_w)
            h = 18 + title_h + 14 + len(msg_lines) * 19
            if error_lines:
                h += 8 + len(error_lines) * 16
            h += 22 + 34 + 18
            rect = pygame.Rect((W - w) // 2, max(30, (H - h) // 2), w, h)
            y = rect.top + 16
            title_pos = (rect.left + 20, y)
            y += title_h + 14
            msg_positions = []
            for line in msg_lines:
                msg_positions.append((line, rect.left + 20, y))
                y += 19
            if error_lines:
                y += 8
            error_positions = []
            for line in error_lines:
                error_positions.append((line, rect.left + 20, y))
                y += 16
            buttons = m.get("buttons") or [("OK", "ok", True)]
            hits = self._modal_button_hits(rect, buttons)
            out.update({"rect": rect, "title": m.get("title", ""), "title_pos": title_pos,
                        "msg_positions": msg_positions, "error_positions": error_positions, "buttons": hits})
        return out

    def _modal_button_hits(self, rect, buttons):
        by = rect.bottom - 18 - 34
        bx = rect.right - 20
        hits = []
        for btn in reversed(buttons):
            label, action = btn[0], btn[1]
            primary = bool(btn[2]) if len(btn) > 2 else False
            bw = max(80, self._text_size(label, "ui")[0] + 30)
            br = pygame.Rect(bx - bw, by, bw, 34)
            hits.append({"label": label, "action": action, "primary": primary, "rect": br})
            bx -= bw + 8
        hits.reverse()
        return hits
