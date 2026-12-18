"""Chrome rendering: menu bar, toolbar, explorer, status bar, menus and modals."""
from __future__ import annotations

from pathlib import Path

import pygame

from . import theme as T
from .constants import APP_NAME


class ChromeRenderMixin:
    def _render(self):
        lay = self._compute_layout()
        self.layout = lay
        self.screen.fill(T.BG)
        self._render_menubar(lay)
        self._render_toolbar(lay)
        if lay["explorer"]:
            self._render_explorer(lay)
        self._render_center(lay)
        if lay["right"]:
            self._render_right(lay)
        if lay["bottom"]:
            self._render_bottom(lay)
        self._render_status(lay)
        if self.menu_open:
            self._render_menu_dropdown(lay)
        if self.modal:
            self._render_modal(lay)

    def render(self):
        self._render()

    def _render_menubar(self, lay):
        r = lay["menubar"]
        pygame.draw.rect(self.screen, T.PANEL_DARK, r)
        pygame.draw.line(self.screen, T.BORDER, (r.left, r.bottom - 1), (r.right, r.bottom - 1))
        logo_rect = pygame.Rect(10, r.top + 5, 22, 22)
        pygame.draw.rect(self.screen, T.ACCENT_DARK, logo_rect, border_radius=5)
        pygame.draw.rect(self.screen, T.ACCENT, logo_rect, 1, border_radius=5)
        self._text(self.screen, "C", "ui_bold", T.WHITE, logo_rect.centerx - 4, logo_rect.top + 2)
        self._text(self.screen, APP_NAME, "ui_bold", T.TEXT_BRIGHT, 40, r.top + 7)
        for label, rect in self._menu_hits(lay).items():
            hovered = rect.collidepoint(self.mouse_pos) or self.menu_open == label
            if hovered:
                pygame.draw.rect(self.screen, T.HOVER if self.menu_open == label else T.PANEL_LIGHT, rect)
            color = T.WHITE if self.menu_open == label else T.TEXT
            self._text(self.screen, label, "ui", color, rect.left + 12, rect.top + 7)

    def _draw_icon(self, surface, kind, x, y, color, enabled=True):
        c = color if enabled else T.TEXT_MUTED
        if kind == "open":
            pygame.draw.polygon(surface, c, [(1, 5), (6, 5), (8, 7), (15, 7), (15, 14), (1, 14)])
            pygame.draw.line(surface, T.TOOLBAR, (1, 8), (15, 8), 1)
        elif kind == "new":
            pygame.draw.rect(surface, c, (3, 1, 10, 14), 2, border_radius=2)
            pygame.draw.line(surface, c, (8, 5), (8, 11), 2)
            pygame.draw.line(surface, c, (5, 8), (11, 8), 2)
        elif kind == "save":
            pygame.draw.rect(surface, c, (2, 2, 12, 12), 2, border_radius=2)
            pygame.draw.rect(surface, c, (5, 2, 6, 4))
            pygame.draw.rect(surface, c, (4, 9, 8, 5))
        elif kind in ("run", "run_active"):
            pygame.draw.polygon(surface, c, [(4, 2), (13, 8), (4, 14)])
            if kind == "run_active":
                pygame.draw.rect(surface, c, (11, 10, 4, 5))
        elif kind == "stop":
            pygame.draw.rect(surface, c, (3, 3, 10, 10), border_radius=2)
        elif kind == "build":
            pygame.draw.line(surface, c, (2, 13), (11, 4), 3)
            pygame.draw.polygon(surface, c, [(8, 2), (14, 1), (15, 7), (12, 7), (12, 4), (10, 4)])
        elif kind == "terminal":
            pygame.draw.rect(surface, c, (1, 2, 14, 12), 2, border_radius=2)
            pygame.draw.lines(surface, c, False, [(4, 5), (7, 8), (4, 11)], 2)
            pygame.draw.line(surface, c, (9, 11), (12, 11), 2)
        elif kind == "ai":
            pygame.draw.polygon(surface, c, [(8, 1), (10, 6), (15, 8), (10, 10), (8, 15), (6, 10), (1, 8), (6, 6)])
        elif kind == "folder":
            pygame.draw.polygon(surface, c, [(1, 3), (6, 3), (8, 5), (15, 5), (15, 14), (1, 14)])
        elif kind == "folder_open":
            pygame.draw.polygon(surface, c, [(1, 4), (6, 4), (8, 6), (14, 6), (14, 8), (15, 14), (3, 14)])

    def _render_toolbar(self, lay):
        r = lay["toolbar"]
        pygame.draw.rect(self.screen, T.TOOLBAR, r)
        pygame.draw.line(self.screen, T.BORDER, (r.left, r.bottom - 1), (r.right, r.bottom - 1))
        prev_clip = self.screen.get_clip()
        self.screen.set_clip(r)
        running = self.runner.running
        for kind, label, color, action, rect in self._toolbar_hits(lay):
            if kind == "sep":
                pygame.draw.line(self.screen, T.BORDER, (rect.centerx, rect.top), (rect.centerx, rect.bottom))
                continue
            hovered = rect.collidepoint(self.mouse_pos)
            if hovered:
                pygame.draw.rect(self.screen, T.HOVER, rect, border_radius=5)
            enabled = running if kind == "stop" else True
            self._draw_icon(self.screen, kind, rect.left + 10, rect.top + 7, color, enabled)
            self._text(self.screen, label, "ui", T.TEXT_BRIGHT if enabled else T.TEXT_MUTED,
                       rect.left + 33, rect.top + 7)
        self.screen.set_clip(prev_clip)

    def _render_explorer(self, lay):
        r = lay["explorer"]
        pygame.draw.rect(self.screen, T.PANEL_DARK, r)
        pygame.draw.line(self.screen, T.BORDER, (r.right - 1, r.top), (r.right - 1, r.bottom))
        header = pygame.Rect(r.left, r.top, r.width, 34)
        pygame.draw.rect(self.screen, T.PANEL_DARK, header)
        pygame.draw.line(self.screen, T.BORDER, (header.left, header.bottom - 1), (header.right, header.bottom - 1))
        self._text(self.screen, "PROJECT", "tiny", T.TEXT_DIM, r.left + 12, r.top + 11)
        for action, rect in self._explorer_header_hits(lay).items():
            if rect.collidepoint(self.mouse_pos):
                pygame.draw.rect(self.screen, T.HOVER, rect, border_radius=4)
            if action == "new_file":
                self._draw_icon(self.screen, "new", rect.left + 4, rect.top + 3, T.TEXT, True)
            else:
                self._draw_icon(self.screen, "folder", rect.left + 3, rect.top + 3, T.TEXT_DIM, True)
                pygame.draw.line(self.screen, T.TEXT_BRIGHT, (rect.left + 17, rect.top + 10),
                                 (rect.left + 17, rect.top + 17), 2)
                pygame.draw.line(self.screen, T.TEXT_BRIGHT, (rect.left + 13, rect.top + 13),
                                 (rect.left + 21, rect.top + 13), 2)
        view = pygame.Rect(r.left, r.top + 34, r.width, max(0, r.height - 34))
        prev_clip = self.screen.get_clip()
        self.screen.set_clip(view)
        entries = self._tree_entries()
        for row in self._tree_hits(lay):
            entry, rr = row["entry"], row["rect"]
            path, is_dir = entry["path"], entry["is_dir"]
            selected = self.selected_path is not None and str(path) == str(self.selected_path)
            if selected:
                pygame.draw.rect(self.screen, T.SELECTION, rr)
            elif rr.collidepoint(self.mouse_pos):
                pygame.draw.rect(self.screen, T.HOVER, rr)
            depth = entry["depth"]
            x, cy = rr.left + 8 + depth * 14, rr.centery
            if is_dir:
                is_open = path == self.project_dir or path in self.expanded
                if is_open:
                    pygame.draw.polygon(self.screen, T.TEXT_DIM, [(x, cy - 2), (x + 8, cy - 2), (x + 4, cy + 3)])
                else:
                    pygame.draw.polygon(self.screen, T.TEXT_DIM, [(x + 1, cy - 4), (x + 1, cy + 4), (x + 6, cy)])
                self._draw_icon(self.screen, "folder_open" if is_open else "folder", x + 11, cy - 8, T.ACCENT, True)
            else:
                pygame.draw.rect(self.screen, T.file_color(path.name), (x + 13, cy - 6, 9, 12), border_radius=2)
            name = path.name or str(path)
            label_x = x + 28
            label_w = rr.right - 8 - label_x
            if is_dir and path == self.project_dir:
                self._text(self.screen, self._clip_text(name, "ui_bold", label_w), "ui_bold",
                           T.TEXT_BRIGHT if selected else T.TEXT, label_x, cy - 8)
            else:
                self._text(self.screen, self._clip_text(name, "ui", label_w), "ui",
                           T.TEXT_BRIGHT if selected else T.TEXT, label_x, cy - 8)
        self.screen.set_clip(prev_clip)
        if len(entries) <= 1:
            self._text(self.screen, "No files yet", "ui", T.TEXT_DIM, r.left + 22, r.top + 64)

    def _render_status(self, lay):
        r = lay["status"]
        pygame.draw.rect(self.screen, T.PANEL_DARK, r)
        pygame.draw.line(self.screen, T.BORDER, (r.left, r.top), (r.right, r.top))
        pygame.draw.rect(self.screen, T.ACCENT_DARK, (r.left, r.top + 1, 26, r.height - 1))
        self._text(self.screen, "C", "ui_bold", T.WHITE, r.left + 9, r.top + 4)
        now = pygame.time.get_ticks()
        if self.status_msg and now < self.status_until:
            msg, msg_col = self.status_msg, T.TEXT_BRIGHT
        else:
            msg, msg_col = "Ready", T.TEXT_DIM
        left_x = r.left + 36
        left_w = 420 if r.width >= 1000 else 220
        shown_msg = self._clip_text(msg, "small", left_w)
        self._text(self.screen, shown_msg, "small", msg_col, left_x, r.top + 6)
        left_limit = left_x + self._text_size(shown_msg, "small")[0] + 24
        buf = self._active_buffer()
        if not self.enable_ai:
            ai_text, ai_col = "AI off", T.TEXT_DIM
        elif self.core_error:
            ai_text, ai_col = "AI error", T.RED
        elif self.ai_busy:
            ai_text, ai_col = "AI thinking", T.ACCENT
        else:
            ai_text, ai_col = "AI ready", T.TERM_GREEN
        n_prob = len(self.problems)
        prob_text = "1 problem" if n_prob == 1 else f"{n_prob} problems"
        prob_col = T.TERM_GREEN if n_prob == 0 else T.TERM_RED
        cursor_text = f"Ln {buf.line + 1}, Col {buf.col + 1}" if buf else "Ln --, Col --"
        lang_text = (buf.language if buf else "text") or "text"
        proj_name = self.project_dir.name or str(self.project_dir)
        items = [(proj_name, T.TEXT_DIM), (prob_text, prob_col), (cursor_text, T.TEXT_DIM),
                 (lang_text, T.TEXT_DIM), (ai_text, ai_col)]
        x = r.right - 10
        for text, col in reversed(items):
            w = self._text_size(text, "small")[0]
            if x - w < left_limit:
                break
            x -= w
            self._text(self.screen, text, "small", col, x, r.top + 6)
            if x - 10 > left_limit:
                self._text(self.screen, "·", "small", T.TEXT_MUTED, x - 9, r.top + 6)
            x -= 24

    def _render_menu_dropdown(self, lay):
        ml = self._open_menu_layout(lay)
        if not ml:
            return
        rect = ml["rect"]
        pygame.draw.rect(self.screen, T.BLACK, pygame.Rect(rect.left + 3, rect.top + 3, rect.width, rect.height))
        pygame.draw.rect(self.screen, T.PANEL_DARK, rect)
        pygame.draw.rect(self.screen, T.BORDER_LIGHT, rect, 1)
        yy = rect.top + 4
        in_sep = False
        for item in ml["items"]:
            if item is None:
                if not in_sep:
                    in_sep = True
                yy += 4
                pygame.draw.line(self.screen, T.BORDER, (rect.left + 8, yy), (rect.right - 8, yy))
                yy += 4
                continue
            label, action, shortcut, r = item
            if r.collidepoint(self.mouse_pos):
                pygame.draw.rect(self.screen, T.HOVER, r, border_radius=3)
            self._text(self.screen, label, "ui", T.TEXT_BRIGHT, r.left + 10, r.top + 4)
            if shortcut:
                sw = self._text_size(shortcut, "small")[0]
                self._text(self.screen, shortcut, "small", T.TEXT_MUTED, r.right - 10 - sw, r.top + 6)
            yy += 26

    def _render_modal(self, lay):
        W, H = lay["full"].width, lay["full"].height
        overlay = pygame.Surface((W, H), pygame.SRCALPHA)
        overlay.fill((0, 0, 0, 145))
        self.screen.blit(overlay, (0, 0))
        ml = self._modal_layout(lay)
        if not ml:
            return
        rect = ml["rect"]
        pygame.draw.rect(self.screen, T.BLACK, pygame.Rect(rect.left + 4, rect.top + 5, rect.width, rect.height),
                         border_radius=9)
        pygame.draw.rect(self.screen, T.DIALOG_BG, rect, border_radius=9)
        pygame.draw.rect(self.screen, T.BORDER_LIGHT, rect, 1, border_radius=9)
        self._text(self.screen, ml["title"], "med_bold", T.TEXT_BRIGHT, ml["title_pos"][0], ml["title_pos"][1])
        if ml["kind"] == "input":
            for line, x, y in ml["label_positions"]:
                self._text(self.screen, line, "ui", T.TEXT, x, y)
            ir = ml["input_rect"]
            focused = self.focus == "modal"
            pygame.draw.rect(self.screen, T.INPUT_BG, ir, border_radius=5)
            pygame.draw.rect(self.screen, T.ACCENT if focused else T.BORDER_LIGHT, ir, 1, border_radius=5)
            val = str(ml["value"])
            tx, ty = ir.left + 10, ir.top + 9
            if val:
                if self._text_size(val, "ui")[0] > ir.width - 20:
                    while len(val) > 1 and self._text_size("…" + val, "ui")[0] > ir.width - 20:
                        val = val[1:]
                    val = "…" + val
                if ml["select_all"]:
                    sel_r = pygame.Rect(tx - 2, ir.top + 4,
                                        min(ir.width - 16, self._text_size(val, "ui")[0] + 4), ir.height - 8)
                    pygame.draw.rect(self.screen, T.SELECTION, sel_r)
                img_rect = self._text(self.screen, val, "ui", T.TEXT_BRIGHT, tx, ty)
            else:
                img_rect = pygame.Rect(tx, ty, 0, 0)
            if focused and not ml["select_all"] and (self.smoke or (pygame.time.get_ticks() // 500) % 2 == 0):
                cx = min(ir.right - 5, img_rect.right + 1)
                pygame.draw.line(self.screen, T.TEXT_BRIGHT, (cx, ir.top + 8), (cx, ir.bottom - 8), 1)
            for line, x, y in ml["hint_positions"]:
                self._text(self.screen, line, "small", T.TEXT_DIM, x, y)
            for line, x, y in ml["error_positions"]:
                self._text(self.screen, line, "small", T.RED, x, y)
        else:
            for line, x, y in ml["msg_positions"]:
                self._text(self.screen, line, "ui", T.TEXT, x, y)
            for line, x, y in ml["error_positions"]:
                self._text(self.screen, line, "small", T.RED, x, y)
        for b in ml["buttons"]:
            r = b["rect"]
            hovered = r.collidepoint(self.mouse_pos)
            if b["primary"]:
                bg, border, fg = (T.ACCENT if hovered else T.ACCENT_DARK), T.ACCENT, T.WHITE
            else:
                bg, border, fg = (T.HOVER if hovered else T.PANEL_LIGHT), T.BORDER_LIGHT, T.TEXT_BRIGHT
            pygame.draw.rect(self.screen, bg, r, border_radius=5)
            pygame.draw.rect(self.screen, border, r, 1, border_radius=5)
            lw = self._text_size(b["label"], "ui")[0]
            self._text(self.screen, b["label"], "ui", fg, r.centerx - lw // 2, r.top + 9)
