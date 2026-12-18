"""Rendering for the Chikki AI chat panel and the bottom panel."""
from __future__ import annotations

from pathlib import Path

import pygame

from . import theme as T
from .constants import LOG_COLORS


class PanelRenderMixin:
    def _render_ai(self, lay):
        rects = self._ai_rects(lay)
        if not rects:
            return
        log, input_rect, send_rect = rects["log"], rects["input"], rects["send"]
        items, total_h = self._ai_bubble_layout(log.width)
        view_h = log.height
        if self.chat_follow:
            self.chat_scroll = max(0, total_h - view_h + 6)
        else:
            self.chat_scroll = max(0, min(self.chat_scroll, max(0, total_h - view_h + 6)))
        prev_clip = self.screen.get_clip()
        self.screen.set_clip(log)
        y0 = log.top + 4 - self.chat_scroll
        for item in items:
            role, lines, h = item["role"], item["lines"], item["h"]
            y = y0 + item["y"]
            if y + h < log.top or y > log.bottom:
                continue
            if role == "system":
                r = pygame.Rect(log.left + 10, y, max(40, log.width - 20), h)
                pygame.draw.rect(self.screen, T.PANEL, r, border_radius=6)
                for i, line in enumerate(lines):
                    self._text(self.screen, line, "ui", T.TEXT_DIM, r.left + 10, r.top + 6 + i * 18)
            elif role == "user":
                max_line_w = max((self._text_size(line, "ui")[0] for line in lines), default=0)
                bw = min(max(80, log.width - 10), max_line_w + 20)
                r = pygame.Rect(log.right - bw, y, bw, h)
                pygame.draw.rect(self.screen, T.ACCENT_DARK, r, border_radius=8)
                for i, line in enumerate(lines):
                    self._text(self.screen, line, "ui", T.WHITE, r.left + 10, r.top + 6 + i * 18)
            else:
                max_line_w = max((self._text_size(line, "ui")[0] for line in lines), default=0)
                bw = min(max(80, log.width - 10), max_line_w + 22)
                r = pygame.Rect(log.left, y, bw, h)
                pygame.draw.rect(self.screen, T.PANEL_LIGHT, r, border_radius=8)
                pygame.draw.rect(self.screen, T.ACCENT, (r.left, r.top + 4, 3, r.height - 8), border_radius=1)
                color = T.TEXT_DIM if role == "thinking" else T.TEXT
                for i, line in enumerate(lines):
                    self._text(self.screen, line, "ui", color, r.left + 11, r.top + 6 + i * 18)
        self.screen.set_clip(prev_clip)

        focused = self.focus == "ai_input"
        pygame.draw.rect(self.screen, T.INPUT_BG, input_rect, border_radius=6)
        pygame.draw.rect(self.screen, T.ACCENT if focused else T.BORDER_LIGHT, input_rect, 1, border_radius=6)
        placeholder = "Ask Chikki about your code..."
        shown = self.ai_input
        max_text_w = input_rect.width - 20
        if shown:
            if self._text_size(shown, "ui")[0] > max_text_w:
                while len(shown) > 1 and self._text_size("…" + shown, "ui")[0] > max_text_w:
                    shown = shown[1:]
                shown = "…" + shown
            tx, ty = input_rect.left + 10, input_rect.top + 9
            if self.ai_select_all:
                sw = min(input_rect.width - 16, self._text_size(shown, "ui")[0] + 4)
                pygame.draw.rect(self.screen, T.SELECTION, (tx - 2, input_rect.top + 4, sw, input_rect.height - 8))
            img_rect = self._text(self.screen, shown, "ui", T.TEXT_BRIGHT, tx, ty)
            if focused and not self.ai_select_all and (self.smoke or (pygame.time.get_ticks() // 500) % 2 == 0):
                cx = min(input_rect.right - 4, img_rect.right + 1)
                pygame.draw.line(self.screen, T.TEXT_BRIGHT, (cx, input_rect.top + 8), (cx, input_rect.bottom - 8), 1)
        else:
            self._text(self.screen, placeholder, "ui", T.TEXT_MUTED, input_rect.left + 10, input_rect.top + 9)
            if focused and (self.smoke or (pygame.time.get_ticks() // 500) % 2 == 0):
                pygame.draw.line(self.screen, T.TEXT_BRIGHT, (input_rect.left + 10, input_rect.top + 8),
                                 (input_rect.left + 10, input_rect.bottom - 8), 1)
        hovered = send_rect.collidepoint(self.mouse_pos)
        if self.ai_busy:
            send_bg, fg = T.PANEL_LIGHT, T.TEXT_DIM
        else:
            send_bg, fg = (T.ACCENT if hovered else T.ACCENT_DARK), T.WHITE
        pygame.draw.rect(self.screen, send_bg, send_rect, border_radius=6)
        sw = self._text_size("Send", "ui")[0]
        self._text(self.screen, "Send", "ui", fg, send_rect.centerx - sw // 2, send_rect.top + 9)
        if self.core_error:
            err = self._clip_text("AI error: " + self.core_error, "small", rects["content"].width - 20)
            self._text(self.screen, err, "small", T.RED, rects["content"].left + 10, input_rect.top - 16)

    def _render_bottom(self, lay):
        rect = lay["bottom"]
        pygame.draw.rect(self.screen, T.TERM_BG, rect)
        pygame.draw.line(self.screen, T.BORDER, (rect.left, rect.top), (rect.right, rect.top))
        hits = self._bottom_header_hits(lay)
        if not hits:
            return
        header = hits["header"]
        pygame.draw.rect(self.screen, T.PANEL_DARK, header)
        pygame.draw.line(self.screen, T.BORDER, (header.left, header.bottom - 1), (header.right, header.bottom - 1))
        for key, r in hits["tabs"].items():
            active = self.bottom_tab == key
            hovered = r.collidepoint(self.mouse_pos)
            if active:
                pygame.draw.rect(self.screen, T.PANEL_LIGHT, r, border_radius=4)
                pygame.draw.rect(self.screen, T.ACCENT, (r.left + 4, r.bottom - 2, r.width - 8, 2))
            elif hovered:
                pygame.draw.rect(self.screen, T.HOVER, r, border_radius=4)
            color = T.TEXT_BRIGHT if active else T.TEXT_DIM
            if key == "problems" and self.problems and not active:
                color = T.TERM_RED
            label = self._bottom_tab_label(key)
            self._text(self.screen, label, "ui", color, r.left + 12, r.top + 7)
            if key == "run" and self.runner.running and self._proc_channel == "run":
                pygame.draw.circle(self.screen, T.GREEN, (r.right - 9, r.centery), 3)
        cr = hits["clear"]
        if cr.collidepoint(self.mouse_pos):
            pygame.draw.rect(self.screen, T.HOVER, cr, border_radius=4)
        self._text(self.screen, "Clear", "small", T.TEXT_DIM, cr.left + 9, cr.top + 3)
        xr = hits["close"]
        if xr.collidepoint(self.mouse_pos):
            pygame.draw.rect(self.screen, T.HOVER, xr, border_radius=4)
        xcol = T.TEXT_BRIGHT if xr.collidepoint(self.mouse_pos) else T.TEXT_DIM
        cx, cy = xr.center
        pygame.draw.line(self.screen, xcol, (cx - 4, cy - 4), (cx + 4, cy + 4), 1)
        pygame.draw.line(self.screen, xcol, (cx + 4, cy - 4), (cx - 4, cy + 4), 1)

        content = self._bottom_content(lay)
        if not content:
            return
        prev_clip = self.screen.get_clip()
        self.screen.set_clip(content)
        if self.bottom_tab == "problems":
            if not self.problems:
                self._text(self.screen, "No problems detected, Boss.", "ui", T.TERM_GREEN,
                           content.left + 12, content.top + 10)
            for r, prob in self._problem_rows(lay):
                if r.collidepoint(self.mouse_pos):
                    pygame.draw.rect(self.screen, T.HOVER, r)
                dot_col = T.TERM_RED if prob.get("severity") == "error" else T.TERM_YELLOW
                pygame.draw.circle(self.screen, dot_col, (r.left + 14, r.centery), 4)
                try:
                    rel = str(Path(prob["path"]).relative_to(self.project_dir))
                except Exception:
                    rel = Path(prob["path"]).name
                loc = f"{rel}:{prob['line']}"
                loc_img = self._text(self.screen, loc, "ui", T.BLUE, r.left + 26, r.top + 4)
                msg = self._clip_text(prob["msg"], "ui", max(20, r.right - 12 - (loc_img.right + 12)))
                self._text(self.screen, msg, "ui", T.TEXT, loc_img.right + 12, r.top + 4)
            self.screen.set_clip(prev_clip)
            return
        log_rect, visible, total = self._log_metrics(self.bottom_tab, lay)
        lines = self._channel_lines(self.bottom_tab)
        if not lines:
            hint = ("No output yet. Press F5 or the Run button to start the project, Boss."
                    if self.bottom_tab == "run" else "Type a command below and press Enter, Boss.")
            self._text(self.screen, hint, "ui", T.TEXT_DIM, log_rect.left + 12, log_rect.top + 10)
        scroll = max(0, min(self.log_scroll.get(self.bottom_tab, 0), max(0, total - visible)))
        self.log_scroll[self.bottom_tab] = scroll
        start = max(0, total - visible - scroll)
        y = log_rect.top + 4
        self.screen.set_clip(log_rect)
        for i in range(start, min(total, start + visible)):
            text, kind = lines[i]
            self._text(self.screen, text, "mono_small", LOG_COLORS.get(kind, T.TEXT), log_rect.left + 12, y)
            y += 17
        self.screen.set_clip(content)
        if self.bottom_tab == "terminal":
            ir = self._term_input_rect(lay)
            pygame.draw.rect(self.screen, T.TERM_BG, ir)
            pygame.draw.line(self.screen, T.BORDER, (ir.left, ir.top), (ir.right, ir.top))
            self._text(self.screen, "$", "mono_small", T.TERM_GREEN, ir.left + 8, ir.top + 4)
            tx, max_w, shown = ir.left + 22, ir.width - 34, self.term_input
            if shown and self._text_size(shown, "mono_small")[0] > max_w:
                while len(shown) > 1 and self._text_size("…" + shown, "mono_small")[0] > max_w:
                    shown = shown[1:]
                shown = "…" + shown
            blink = self.smoke or (pygame.time.get_ticks() // 500) % 2 == 0
            if shown:
                if self.term_select_all:
                    sw = min(ir.width - 28, self._text_size(shown, "mono_small")[0] + 4)
                    pygame.draw.rect(self.screen, T.SELECTION, (tx - 2, ir.top + 2, sw, ir.height - 4))
                img_rect = self._text(self.screen, shown, "mono_small", T.TEXT_BRIGHT, tx, ir.top + 4)
                if self.focus == "term_input" and not self.term_select_all and blink:
                    cx = min(ir.right - 4, img_rect.right + 1)
                    pygame.draw.line(self.screen, T.TEXT_BRIGHT, (cx, ir.top + 3), (cx, ir.bottom - 3), 1)
            else:
                self._text(self.screen, "Type a command...", "mono_small", T.TEXT_MUTED, tx, ir.top + 4)
                if self.focus == "term_input" and blink:
                    pygame.draw.line(self.screen, T.TEXT_BRIGHT, (tx, ir.top + 3), (tx, ir.bottom - 3), 1)
        self.screen.set_clip(prev_clip)
