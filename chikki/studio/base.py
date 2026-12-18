"""Core state, layout and text helpers for Chikki Studio."""
from __future__ import annotations

import os
import queue
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame

from . import theme as T
from .constants import APP_NAME, MENUS, TOOLBAR_ITEMS, VERSION
from .runner import ProcessRunner


def clamp(value, lo, hi):
    return max(lo, min(hi, value))


class StudioBase:
    def __init__(self, project_dir=None, enable_ai=True, size=(1400, 860), smoke=False):
        self.smoke = bool(smoke)
        self.enable_ai = bool(enable_ai)
        self.width, self.height = int(size[0]), int(size[1])
        self._init_display()
        self.screen = pygame.display.get_surface()
        self.width, self.height = self.screen.get_size()
        self._load_fonts()
        self._text_cache = {}
        self._wrap_cache = {}
        try:
            pygame.key.set_repeat(350, 30)
        except Exception:
            pass

        cwd = Path(project_dir).expanduser() if project_dir else Path.cwd()
        try:
            cwd = cwd.resolve()
        except Exception:
            pass
        if not cwd.is_dir():
            cwd = Path.cwd().resolve()
        self.project_dir = cwd
        self.selected_path = self.project_dir
        self.expanded = {self.project_dir}
        self.tree_scroll = 0
        self.show_explorer = True
        self.explorer_width = 252
        self.show_right = self.enable_ai
        self.right_width = 336
        self.right_tab = "ai" if self.enable_ai else "outline"
        self.bottom_visible = True
        self.bottom_height = 196
        self.bottom_tab = "terminal"
        self.log_scroll = {"terminal": 0, "run": 0, "problems": 0}
        self.outline_scroll = 0
        self.tab_scroll_x = 0

        self.tabs = []
        self.active_tab = -1
        self.focus = None
        self.menu_open = None
        self.mouse_pos = (0, 0)
        self._dragging_editor = False
        self.clipboard = ""
        self.status_msg = ""
        self.status_until = 0
        self._pending_status = None

        self.term_cwd = str(self.project_dir)
        self.terminal_lines = [("Chikki Studio terminal ready. Type a command and press Enter.", "info")]
        self.run_lines = []
        self.term_input = ""
        self.term_select_all = False
        self.problems = []
        self._proc_channel = "run"
        self.last_run_target = None
        self.runner = ProcessRunner(on_line=self._on_proc_line, on_done=self._on_proc_done)

        self.ai_messages = []
        self.ai_input = ""
        self.ai_select_all = False
        self.ai_busy = False
        self.chat_scroll = 0
        self.chat_follow = True
        self.core = None
        self.core_error = None
        self.ai_async = True
        self._ai_queue = queue.Queue()
        self._add_ai_message(
            "assistant",
            f"Hi Boss! I'm Chikki, your coding partner here in {APP_NAME}. "
            "Open a file, ask me to explain code, find bugs, or build something. What are we working on?",
        )

        self.modal = None
        self.clock = pygame.time.Clock()
        self.running = True
        self.layout = self._compute_layout()
        self._load_extras()

    def _load_extras(self):
        """Hook for subclasses; overridden in StudioApp when needed."""

    # ------------------------------------------------------------------ startup
    def _init_display(self):
        if not pygame.display.get_init():
            pygame.display.init()
        if not pygame.font.get_init():
            pygame.font.init()
        pygame.display.set_caption(f"{APP_NAME} {VERSION}")
        try:
            pygame.display.set_mode((self.width, self.height), pygame.RESIZABLE)
        except pygame.error:
            if not self.smoke:
                raise RuntimeError(
                    "Could not open a display for Chikki Studio. Run with --smoke-frames for headless mode."
                )
            try:
                pygame.display.quit()
            except Exception:
                pass
            os.environ["SDL_VIDEODRIVER"] = "dummy"
            os.environ["SDL_AUDIODRIVER"] = "dummy"
            pygame.display.init()
            pygame.display.set_mode((self.width, self.height))

    def _load_fonts(self):
        def font(names, size, bold=False):
            return pygame.font.SysFont(names, size, bold=bold)

        self.fonts = {
            "tiny": font("dejavusans,segoeui,arial", 10),
            "small": font("dejavusans,segoeui,arial", 11),
            "ui": font("dejavusans,segoeui,arial", 13),
            "ui_bold": font("dejavusans,segoeui,arial", 13, bold=True),
            "med_bold": font("dejavusans,segoeui,arial", 16, bold=True),
            "large": font("dejavusans,segoeui,arial", 22, bold=True),
            "title": font("dejavusans,segoeui,arial", 32, bold=True),
            "logo": font("dejavusans,segoeui,arial", 26, bold=True),
            "mono": font("dejavusansmono,consolas,couriernew,monospace", 15),
            "mono_small": font("dejavusansmono,consolas,couriernew,monospace", 12),
            "mono_bold": font("dejavusansmono,consolas,couriernew,monospace", 14, bold=True),
        }

    def _apply_resize(self, w, h):
        w, h = max(900, int(w)), max(600, int(h))
        try:
            self.screen = pygame.display.set_mode((w, h), pygame.RESIZABLE)
        except pygame.error:
            return
        self.width, self.height = self.screen.get_size()
        self._render()

    # ------------------------------------------------------------ text helpers
    def _text(self, surface, text, font_key, color, x, y):
        text = str(text)
        key = (font_key, text, color)
        img = self._text_cache.get(key)
        if img is None:
            if len(self._text_cache) > 1600:
                self._text_cache.clear()
            img = self.fonts[font_key].render(text, True, color)
            self._text_cache[key] = img
        surface.blit(img, (int(x), int(y)))
        return img.get_rect(topleft=(int(x), int(y)))

    def _text_size(self, text, font_key):
        return self.fonts[font_key].size(str(text))

    def _clip_text(self, text, font_key, max_w):
        text = str(text)
        if max_w <= 6:
            return ""
        key = ("clip", font_key, int(max_w), text)
        cached = self._wrap_cache.get(key)
        if cached is not None:
            return cached
        font = self.fonts[font_key]
        if font.size(text)[0] <= max_w:
            out = text
        else:
            ell = "..."
            lo, hi = 0, len(text)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if font.size(text[:mid] + ell)[0] <= max_w:
                    lo = mid
                else:
                    hi = mid - 1
            out = text[:lo].rstrip() + ell
        self._wrap_cache[key] = out
        return out

    def _wrap_text(self, text, font_key, max_w):
        text = str(text if text is not None else "")
        max_w = max(40, int(max_w))
        key = ("wrap", font_key, max_w, text)
        cached = self._wrap_cache.get(key)
        if cached is not None:
            return cached
        if len(self._wrap_cache) > 1000:
            self._wrap_cache.clear()
        font = self.fonts[font_key]
        out = []
        for raw in text.split("\n"):
            if not raw.strip():
                out.append("")
                continue
            cur = ""
            for word in raw.split(" "):
                cand = word if not cur else cur + " " + word
                if font.size(cand)[0] <= max_w:
                    cur = cand
                    continue
                if cur:
                    out.append(cur)
                    cur = ""
                if font.size(word)[0] > max_w:
                    chunk = ""
                    for ch in word:
                        if chunk and font.size(chunk + ch)[0] > max_w:
                            out.append(chunk)
                            chunk = ch
                        else:
                            chunk += ch
                    cur = chunk
                else:
                    cur = word
            out.append(cur)
        self._wrap_cache[key] = out
        return out

    def set_status(self, text, seconds=4.0):
        self.status_msg = str(text)
        self.status_until = pygame.time.get_ticks() + int(seconds * 1000)

    def _add_ai_message(self, role, text):
        self.ai_messages.append({"role": str(role), "text": str(text)})
        self.chat_follow = True

    # ------------------------------------------------------------------ layout
    def _compute_layout(self):
        W, H = self.width, self.height
        menubar = pygame.Rect(0, 0, W, 32)
        toolbar = pygame.Rect(0, 32, W, 44)
        status = pygame.Rect(0, H - 26, W, 26)
        main = pygame.Rect(0, 76, W, max(0, H - 76 - 26))
        explorer = None
        right = None
        x = main.left
        if self.show_explorer and main.width >= 640:
            ew = max(170, min(int(self.explorer_width), max(170, main.width // 4)))
            explorer = pygame.Rect(main.left, main.top, ew, main.height)
            x += ew
        if self.show_right and main.width >= 760:
            rw = max(240, min(int(self.right_width), max(240, main.width // 3)))
            right = pygame.Rect(main.right - rw, main.top, rw, main.height)
        center = pygame.Rect(x, main.top, max(120, (right.left if right else main.right) - x), main.height)
        bottom = None
        center_main = center
        if self.bottom_visible and center.height > 170:
            bh = max(110, min(int(self.bottom_height), center.height - 130))
            bottom = pygame.Rect(center.left, center.bottom - bh, center.width, bh)
            center_main = pygame.Rect(center.left, center.top, center.width, center.height - bh)
        editor_header = pygame.Rect(center_main.left, center_main.top, center_main.width, 34)
        editor = pygame.Rect(center_main.left, editor_header.bottom, center_main.width,
                             max(0, center_main.height - 34))
        return {
            "full": pygame.Rect(0, 0, W, H),
            "menubar": menubar, "toolbar": toolbar, "status": status, "main": main,
            "explorer": explorer, "right": right, "center": center,
            "center_main": center_main, "bottom": bottom,
            "editor_header": editor_header, "editor": editor,
        }

    def _menu_hits(self, lay=None):
        lay = lay or self.layout
        r = lay["menubar"]
        brand_w = self._text_size(APP_NAME, "ui_bold")[0]
        x = 10 + 24 + 8 + brand_w + 18
        out = {}
        for label, _items in MENUS:
            w = self._text_size(label, "ui")[0] + 24
            out[label] = pygame.Rect(x, r.top, w, r.height)
            x += w
        return out

    def _open_menu_layout(self, lay=None):
        lay = lay or self.layout
        if not self.menu_open:
            return None
        hits = self._menu_hits(lay)
        label = self.menu_open
        if label not in hits:
            return None
        items = dict(MENUS)[label]
        width = 200
        for item in items:
            if item is None:
                continue
            ilabel, _action, shortcut = item
            width = max(width, self._text_size(ilabel, "ui")[0] + self._text_size(shortcut, "small")[0] + 58)
        item_h, sep_h = 26, 8
        height = 8 + sum(sep_h if it is None else item_h for it in items)
        W = lay["full"].width
        x = max(4, min(hits[label].left, W - width - 6))
        y = lay["menubar"].bottom + 2
        rect = pygame.Rect(x, y, width, height)
        yy = y + 4
        out = []
        for item in items:
            if item is None:
                out.append(None)
                yy += sep_h
            else:
                ilabel, action, shortcut = item
                out.append((ilabel, action, shortcut, pygame.Rect(x + 4, yy, width - 8, item_h)))
                yy += item_h
        return {"rect": rect, "items": out}

    def _toolbar_hits(self, lay=None):
        lay = lay or self.layout
        r = lay["toolbar"]
        out = []
        x = r.left + 8
        for item in TOOLBAR_ITEMS:
            if item[0] == "sep":
                out.append(("sep", None, None, None, pygame.Rect(x, r.top + 9, 12, r.height - 18)))
                x += 12
                continue
            kind, label, color, action = item
            w = 12 + 16 + 6 + self._text_size(label, "ui")[0] + 12
            rect = pygame.Rect(x, r.top + 7, w, 30)
            out.append((kind, label, color, action, rect))
            x += w + 2
        return out

    def _explorer_header_hits(self, lay=None):
        rect = (lay or self.layout).get("explorer")
        if not rect:
            return {}
        y = rect.top + 6
        return {
            "new_file": pygame.Rect(rect.right - 58, y, 24, 22),
            "new_folder": pygame.Rect(rect.right - 30, y, 24, 22),
        }

    def _tab_widths(self):
        widths = []
        for tab in self.tabs:
            name = tab["buffer"].path.name if tab["buffer"].path else "Untitled"
            w = self._text_size(name, "ui")[0] + 52
            widths.append(clamp(w, 112, 220))
        return widths

    def _tab_layout(self, header=None):
        header = header or self.layout["editor_header"]
        if not self.tabs:
            return []
        widths = self._tab_widths()
        total = sum(widths)
        avail = max(40, header.width - 4)
        if total <= avail:
            offset = 0
        else:
            prefix = [0]
            for w in widths:
                prefix.append(prefix[-1] + w)
            active = clamp(self.active_tab, 0, len(widths) - 1)
            offset = clamp(self.tab_scroll_x, 0, max(0, total - avail))
            a_start, a_end = prefix[active], prefix[active + 1]
            if a_start < offset:
                offset = a_start
            elif a_end > offset + avail:
                offset = a_end - avail
            offset = clamp(offset, 0, max(0, total - avail))
            self.tab_scroll_x = offset
        x = header.left + 4 - offset
        out = []
        for idx, w in enumerate(widths):
            r = pygame.Rect(x, header.top, w, header.height)
            if r.right > header.left and r.left < header.right:
                close = pygame.Rect(r.right - 24, r.top + (r.height - 18) // 2, 18, 18)
                out.append((idx, r, close))
            x += w
        return out

    def _welcome_layout(self, rect):
        rect = pygame.Rect(rect)
        cx = rect.centerx
        logo_y = rect.top + max(22, min(84, int(rect.height * 0.15)))
        logo = pygame.Rect(cx - 36, logo_y, 72, 72)
        title_y = logo.bottom + 16
        subtitle_y = title_y + self._text_size("Chikki Studio", "title")[1] + 6
        buttons_y = subtitle_y + self._text_size("Ag", "ui")[1] + 28
        gap = 12
        btn_w = clamp((rect.width - 60 - gap * 2) // 3, 116, 176)
        total_w = btn_w * 3 + gap * 2
        start_x = cx - total_w // 2
        buttons = []
        specs = [("open_folder", "Open Folder", True), ("new_file", "New File", False),
                 ("new_project", "New Project", False)]
        for i, (key, label, primary) in enumerate(specs):
            buttons.append({"key": key, "label": label, "primary": primary,
                            "rect": pygame.Rect(start_x + i * (btn_w + gap), buttons_y, btn_w, 38)})
        return {"logo": logo, "title_y": title_y, "subtitle_y": subtitle_y,
                "buttons": buttons, "hint_y": buttons_y + 38 + 26}
