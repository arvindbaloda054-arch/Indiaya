"""Editor area, tabs, welcome screen, right-panel tabs and outline rendering."""
from __future__ import annotations

from pathlib import Path

import pygame

from . import theme as T


class EditorRenderMixin:
    def _render_center(self, lay):
        center = lay["center"]
        pygame.draw.rect(self.screen, T.EDITOR_BG, center)
        self._render_tabs(lay)
        editor = lay["editor"]
        if not self.tabs:
            self._render_welcome(editor)
            return
        buf, view = self._active_buffer(), self._active_view()
        if buf is None or view is None:
            return
        blink_on = True if self.smoke else ((pygame.time.get_ticks() // 500) % 2 == 0)
        view.render(self.screen, editor, buf, self.fonts, focused=(self.focus == "editor"), blink_on=blink_on)

    def _render_tabs(self, lay):
        header = lay["editor_header"]
        pygame.draw.rect(self.screen, T.PANEL_DARK, header)
        pygame.draw.line(self.screen, T.BORDER, (header.left, header.bottom - 1), (header.right, header.bottom - 1))
        if not self.tabs:
            return
        prev_clip = self.screen.get_clip()
        self.screen.set_clip(header)
        for idx, r, close in self._tab_layout(header):
            tab = self.tabs[idx]
            active = idx == self.active_tab
            bg = T.TAB_ACTIVE if active else T.TAB_INACTIVE
            if active:
                pygame.draw.rect(self.screen, bg, r)
                pygame.draw.rect(self.screen, T.ACCENT, (r.left, r.top, r.width, 2))
            else:
                hovered = r.collidepoint(self.mouse_pos)
                pygame.draw.rect(self.screen, T.HOVER if hovered else bg, r)
                pygame.draw.line(self.screen, T.BORDER, (r.right - 1, r.top + 5), (r.right - 1, r.bottom - 5))
            name = tab["buffer"].path.name if tab["buffer"].path else "Untitled"
            dirty = tab["buffer"].dirty
            label_w = r.width - 48 - (10 if dirty else 0)
            self._text(self.screen, self._clip_text(name, "ui", max(20, label_w)), "ui",
                       T.TEXT_BRIGHT if active else T.TEXT, r.left + 12, r.top + 8)
            if dirty:
                pygame.draw.circle(self.screen, T.ACCENT, (close.left - 8, r.centery), 3)
            hovered_x = close.collidepoint(self.mouse_pos)
            if hovered_x:
                pygame.draw.rect(self.screen, T.HOVER, close, border_radius=3)
            xcol = T.TEXT_BRIGHT if hovered_x else (T.TEXT if active else T.TEXT_DIM)
            cx, cy = close.center
            pygame.draw.line(self.screen, xcol, (cx - 4, cy - 4), (cx + 4, cy + 4), 1)
            pygame.draw.line(self.screen, xcol, (cx + 4, cy - 4), (cx - 4, cy + 4), 1)
        self.screen.set_clip(prev_clip)

    def _render_welcome(self, rect):
        pygame.draw.rect(self.screen, T.EDITOR_BG, rect)
        prev_clip = self.screen.get_clip()
        self.screen.set_clip(rect)
        wl = self._welcome_layout(rect)
        if rect.width >= 820:
            for i, line in enumerate(["class ChikkiStudio:", "    def build(self):", "        return 'ship it'"]):
                self._text(self.screen, line, "mono", T.PANEL_LIGHT, rect.right - 250, rect.top + 28 + i * 20)
        logo = wl["logo"]
        pygame.draw.rect(self.screen, T.ACCENT_DARK, logo, border_radius=14)
        pygame.draw.rect(self.screen, T.ACCENT, logo, 2, border_radius=14)
        lw = self._text_size("CS", "logo")[0]
        self._text(self.screen, "CS", "logo", T.WHITE, logo.centerx - lw // 2, logo.top + 17)
        title = "Chikki Studio"
        tw = self._text_size(title, "title")[0]
        self._text(self.screen, title, "title", T.TEXT_BRIGHT, rect.centerx - tw // 2, wl["title_y"])
        subtitle = "Android Studio style IDE  |  powered by Chikki AI"
        sw = self._text_size(subtitle, "ui")[0]
        self._text(self.screen, subtitle, "ui", T.TEXT_DIM, rect.centerx - sw // 2, wl["subtitle_y"])
        for b in wl["buttons"]:
            r = b["rect"]
            hovered = r.collidepoint(self.mouse_pos)
            if b["primary"]:
                bg, border, fg = (T.ACCENT if hovered else T.ACCENT_DARK), T.ACCENT, T.WHITE
            else:
                bg, border, fg = (T.HOVER if hovered else T.PANEL_LIGHT), T.BORDER_LIGHT, T.TEXT_BRIGHT
            pygame.draw.rect(self.screen, bg, r, border_radius=6)
            pygame.draw.rect(self.screen, border, r, 1, border_radius=6)
            lw2 = self._text_size(b["label"], "ui")[0]
            self._text(self.screen, b["label"], "ui", fg, r.centerx - lw2 // 2, r.top + 10)
        hints = [
            "F5 Run   ·   Ctrl+S Save   ·   Ctrl+O Open Folder   ·   Ctrl+` Terminal",
            "Ctrl+Shift+A to ask Chikki AI   ·   F1 for all shortcuts",
        ]
        for i, line in enumerate(hints):
            hw = self._text_size(line, "small")[0]
            if hw > rect.width - 20:
                continue
            self._text(self.screen, line, "small", T.TEXT_MUTED, rect.centerx - hw // 2, wl["hint_y"] + i * 20)
        self.screen.set_clip(prev_clip)

    def _render_right(self, lay):
        rect = lay["right"]
        pygame.draw.rect(self.screen, T.PANEL_DARK, rect)
        pygame.draw.line(self.screen, T.BORDER, (rect.left, rect.top), (rect.left, rect.bottom))
        header = pygame.Rect(rect.left, rect.top, rect.width, 34)
        pygame.draw.rect(self.screen, T.PANEL_DARK, header)
        pygame.draw.line(self.screen, T.BORDER, (header.left, header.bottom - 1), (header.right, header.bottom - 1))
        for key, r in self._right_tab_hits(lay).items():
            active = self.right_tab == key
            hovered = r.collidepoint(self.mouse_pos)
            if active:
                pygame.draw.rect(self.screen, T.PANEL_LIGHT, (r.left, r.top + 4, r.width, r.height - 4), border_radius=4)
                pygame.draw.rect(self.screen, T.ACCENT, (r.left + 4, r.bottom - 2, r.width - 8, 2))
            elif hovered:
                pygame.draw.rect(self.screen, T.HOVER, (r.left, r.top + 4, r.width, r.height - 4), border_radius=4)
            label, x = ("Chikki AI" if key == "ai" else "Outline"), r.left + 14
            if key == "ai":
                dot_color = T.RED if self.core_error else (T.ACCENT if self.ai_busy else T.GREEN)
                pygame.draw.circle(self.screen, dot_color, (r.left + 9, r.centery), 3)
                x = r.left + 18
            self._text(self.screen, label, "ui", T.TEXT_BRIGHT if active else T.TEXT_DIM, x, r.top + 8)
        if self.right_tab == "ai":
            self._render_ai(lay)
        else:
            self._render_outline(lay)

    def _render_outline(self, lay):
        ol = self._outline_layout(lay)
        if not ol:
            return
        header, body = ol["header"], ol["body"]
        pygame.draw.rect(self.screen, T.PANEL_DARK, header)
        if ol["path"] is not None:
            label = f"Outline: {Path(ol['path']).name}"
            self._text(self.screen, self._clip_text(label, "small", header.width - 20), "small", T.TEXT_DIM,
                       header.left + 12, header.top + 7)
        else:
            self._text(self.screen, "Outline", "small", T.TEXT_DIM, header.left + 12, header.top + 7)
        pygame.draw.line(self.screen, T.BORDER, (header.left + 8, header.bottom - 1),
                         (header.right - 8, header.bottom - 1))
        if not ol["items"]:
            msg = ("No symbols found in this file, Boss." if ol["path"] is not None
                   else "Open a file to see its outline, Boss.")
            lines = self._wrap_text(msg, "ui", body.width - 28)
            y = body.top + 16
            for line in lines:
                self._text(self.screen, line, "ui", T.TEXT_DIM, body.left + 14, y)
                y += 19
            return
        prev_clip = self.screen.get_clip()
        self.screen.set_clip(body)
        kind_colors = {"function": T.FUNCTION, "method": T.PURPLE, "class": T.CYAN, "heading": T.ACCENT,
                       "key": T.YELLOW}
        kind_letters = {"function": "f", "method": "m", "class": "c", "heading": "#", "key": "k"}
        for r, item in ol["rows"]:
            if r.collidepoint(self.mouse_pos):
                pygame.draw.rect(self.screen, T.HOVER, r)
            col = kind_colors.get(item["kind"], T.TEXT)
            bx = r.left + 10 + min(item.get("indent", 0), 4) * 10
            badge = pygame.Rect(bx, r.top + 5, 16, 16)
            pygame.draw.rect(self.screen, T.PANEL_LIGHT, badge, border_radius=3)
            letter = kind_letters.get(item["kind"], "s")
            lw = self._text_size(letter, "small")[0]
            self._text(self.screen, letter, "small", col, badge.centerx - lw // 2, badge.top + 1)
            num = str(item["line"] + 1)
            num_w = self._text_size(num, "small")[0]
            show_num = r.width > 200
            if show_num:
                self._text(self.screen, num, "small", T.TEXT_MUTED, r.right - 10 - num_w, r.top + 6)
            name_x = badge.right + 7
            name_w = r.right - 10 - (num_w + 8 if show_num else 0) - name_x
            self._text(self.screen, self._clip_text(item["name"], "ui", max(20, name_w)), "ui", T.TEXT,
                       name_x, r.top + 4)
        self.screen.set_clip(prev_clip)
