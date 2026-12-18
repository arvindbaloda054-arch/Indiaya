"""Keyboard and mouse event handling for Chikki Studio."""
from __future__ import annotations

from pathlib import Path

import pygame


class EventsMixin:
    def handle_event(self, event):
        if event.type == pygame.QUIT:
            self.running = False
            return
        if event.type == pygame.VIDEORESIZE:
            self._apply_resize(event.w, event.h)
            return
        self.layout = self._compute_layout()
        if event.type == pygame.MOUSEMOTION:
            self._handle_mouse_motion(event)
        elif event.type == pygame.MOUSEBUTTONDOWN:
            self.mouse_pos = event.pos
            if event.button in (4, 5):
                self._handle_wheel(1 if event.button == 4 else -1, event.pos)
            else:
                self._handle_click(event.pos, event.button)
        elif event.type == pygame.MOUSEBUTTONUP:
            if event.button == 1:
                self._dragging_editor = False
                buf = self._active_buffer()
                if buf is not None and buf.anchor == (buf.line, buf.col):
                    buf.anchor = None
        elif event.type == pygame.MOUSEWHEEL:
            pos = getattr(event, "pos", None) or pygame.mouse.get_pos()
            self._handle_wheel(event.y, pos)
        elif event.type == pygame.KEYDOWN:
            self._handle_keydown(event)
        elif event.type == pygame.TEXTINPUT:
            self.handle_text(event.text)

    def _handle_mouse_motion(self, event):
        self.mouse_pos = event.pos
        if self.modal:
            return
        if self.menu_open:
            for label, r in self._menu_hits().items():
                if r.collidepoint(event.pos) and label != self.menu_open:
                    self.menu_open = label
                    return
        if self._dragging_editor:
            buf, view = self._active_buffer(), self._active_view()
            editor = self.layout.get("editor")
            if buf is not None and view is not None and editor and editor.collidepoint(event.pos):
                line, col = view.pos_to_cursor(buf, editor, event.pos, self.fonts["mono"])
                buf.set_cursor(line, col, extend=True)
                view.follow_cursor = True

    def _handle_wheel(self, y, pos=None):
        if self.modal or not y:
            return
        pos = pos or self.mouse_pos
        lay = self._compute_layout()
        self.layout = lay
        if self.menu_open:
            return
        exp = lay.get("explorer")
        if exp and exp.collidepoint(pos):
            self.tree_scroll = max(0, self.tree_scroll - int(y) * 3)
            return
        right = lay.get("right")
        if right and right.collidepoint(pos):
            if self.right_tab == "ai":
                self.chat_follow = False
                self.chat_scroll = max(0, self.chat_scroll - int(y) * 42)
            else:
                self.outline_scroll = max(0, self.outline_scroll - int(y) * 3)
            return
        bottom = lay.get("bottom")
        if bottom and bottom.collidepoint(pos):
            tab = self.bottom_tab
            max_s = self._bottom_max_scroll(tab, lay)
            cur = self.log_scroll.get(tab, 0)
            self.log_scroll[tab] = max(0, min(cur + int(y) * 3, max_s))
            return
        editor = lay.get("editor")
        if editor and editor.collidepoint(pos):
            buf, view = self._active_buffer(), self._active_view()
            if buf is not None and view is not None and self.tabs:
                visible = max(1, (editor.height - 16) // view.line_height)
                view.scroll(buf, -int(y) * 3, visible)

    def _handle_click(self, pos, button):
        lay = self.layout
        if self.modal:
            self._handle_modal_click(pos)
            return
        if self.menu_open:
            for label, r in self._menu_hits(lay).items():
                if r.collidepoint(pos):
                    self.menu_open = None if label == self.menu_open else label
                    return
            ml = self._open_menu_layout(lay)
            if ml:
                for item in ml["items"]:
                    if item is None:
                        continue
                    label, action, shortcut, r = item
                    if r.collidepoint(pos):
                        self.menu_open = None
                        self.trigger(action)
                        return
            self.menu_open = None
            return
        for label, r in self._menu_hits(lay).items():
            if r.collidepoint(pos):
                self.menu_open = None if self.menu_open == label else label
                return
        for kind, label, color, action, r in self._toolbar_hits(lay):
            if kind != "sep" and r.collidepoint(pos):
                self.trigger(action)
                return
        exp = lay.get("explorer")
        if exp and exp.collidepoint(pos):
            for action, r in self._explorer_header_hits(lay).items():
                if r.collidepoint(pos):
                    self.trigger(action)
                    return
            for row in self._tree_hits(lay):
                if row["rect"].collidepoint(pos):
                    entry = row["entry"]
                    self.selected_path = entry["path"]
                    if entry["is_dir"]:
                        if entry["path"] == self.project_dir:
                            return
                        if entry["path"] in self.expanded:
                            self.expanded.discard(entry["path"])
                        else:
                            self.expanded.add(entry["path"])
                    else:
                        self.open_file(entry["path"])
                    return
            return
        right = lay.get("right")
        if right and right.collidepoint(pos):
            for key, r in self._right_tab_hits(lay).items():
                if r.collidepoint(pos):
                    self.right_tab = key
                    self.focus = "ai_input" if key == "ai" else "editor"
                    return
            if self.right_tab == "ai":
                rects = self._ai_rects(lay)
                if rects and rects["send"].collidepoint(pos):
                    self.focus = "ai_input"
                    self.send_ai()
                elif rects and rects["input"].collidepoint(pos):
                    self.focus = "ai_input"
            else:
                ol = self._outline_layout(lay)
                if ol:
                    for r, item in ol["rows"]:
                        if r.collidepoint(pos):
                            buf = self._active_buffer()
                            if buf is not None:
                                line_text = buf.lines[item["line"]]
                                indent = len(line_text) - len(line_text.lstrip())
                                buf.set_cursor(item["line"], indent)
                                view = self._active_view()
                                if view is not None:
                                    view.follow_cursor = True
                                self.focus = "editor"
                                self.set_status(f"Jumped to {item['name']} (line {item['line'] + 1})")
                            return
            return
        bottom = lay.get("bottom")
        if bottom and bottom.collidepoint(pos):
            hits = self._bottom_header_hits(lay)
            for key, r in hits["tabs"].items():
                if r.collidepoint(pos):
                    self.bottom_tab = key
                    self.focus = "term_input" if key == "terminal" else "editor"
                    return
            if hits["close"].collidepoint(pos):
                self.bottom_visible = False
                if self.focus == "term_input":
                    self.focus = "editor" if self.tabs else None
                return
            if hits["clear"].collidepoint(pos):
                self._clear_active_bottom()
                return
            content = self._bottom_content(lay)
            if content and content.collidepoint(pos):
                if self.bottom_tab == "terminal":
                    self.focus = "term_input"
                elif self.bottom_tab == "problems":
                    for r, prob in self._problem_rows(lay):
                        if r.collidepoint(pos):
                            self._open_problem(prob)
                            return
                    self.focus = "editor"
            return
        header = lay.get("editor_header")
        if header and header.collidepoint(pos):
            if self.tabs:
                for idx, r, close in self._tab_layout(header):
                    if close.collidepoint(pos) and button == 1:
                        self.close_tab(idx)
                        return
                    if r.collidepoint(pos):
                        if button == 2:
                            self.close_tab(idx)
                        else:
                            self.activate_tab(idx)
                        return
            return
        editor = lay.get("editor")
        if editor and editor.collidepoint(pos):
            if not self.tabs:
                wl = self._welcome_layout(editor)
                for b in wl["buttons"]:
                    if b["rect"].collidepoint(pos):
                        self.trigger(b["key"])
                        return
                return
            buf, view = self._active_buffer(), self._active_view()
            if buf is None or view is None:
                return
            line, col = view.pos_to_cursor(buf, editor, pos, self.fonts["mono"])
            buf.set_cursor(line, col)
            buf.anchor = (line, col)
            self._dragging_editor = True
            view.follow_cursor = True
            self.focus = "editor"
            return
        self.focus = None

    def _handle_modal_click(self, pos):
        ml = self._modal_layout(self.layout)
        if not ml:
            self.modal = None
            return
        for b in ml["buttons"]:
            if b["rect"].collidepoint(pos):
                self._modal_button(b["action"])
                return
        if ml["kind"] == "input" and ml["input_rect"].collidepoint(pos):
            self.focus = "modal"

    def _handle_keydown(self, event):
        key = event.key
        mod = getattr(event, "mod", 0) or 0
        ctrl = bool(mod & pygame.KMOD_CTRL)
        shift = bool(mod & pygame.KMOD_SHIFT)
        if self.modal:
            self._handle_modal_key(event, key, mod, ctrl, shift)
            return
        if ctrl:
            if key == pygame.K_s:
                self.trigger("save_all" if shift else "save")
                return
            if key == pygame.K_o:
                self.trigger("open_file" if shift else "open_folder")
                return
            if key == pygame.K_n:
                self.trigger("new_project" if shift else "new_file")
                return
            if key == pygame.K_w:
                self.trigger("close_tab")
                return
            if key == pygame.K_q:
                self.trigger("quit")
                return
            if key == pygame.K_BACKQUOTE:
                self.trigger("toggle_terminal")
                return
            if key == pygame.K_a and shift:
                self.trigger("focus_ai")
                return
            if key == pygame.K_F2:
                self.trigger("stop")
                return
            if key == pygame.K_F9:
                self.trigger("build")
                return
            if key in (pygame.K_z, pygame.K_y, pygame.K_c, pygame.K_x, pygame.K_v, pygame.K_a):
                action = {
                    pygame.K_z: "redo" if shift else "undo",
                    pygame.K_y: "redo", pygame.K_c: "copy", pygame.K_x: "cut",
                    pygame.K_v: "paste", pygame.K_a: "select_all",
                }[key]
                self.trigger(action)
                return
        if key == pygame.K_F1:
            self.trigger("shortcuts")
            return
        if key == pygame.K_F5:
            self.trigger("run_active" if shift else "run")
            return
        if self.focus == "ai_input":
            if key == pygame.K_RETURN:
                self.send_ai()
            elif key == pygame.K_BACKSPACE:
                self._input_backspace("ai_input")
            elif key == pygame.K_DELETE:
                self._input_delete("ai_input")
            elif key == pygame.K_ESCAPE:
                self.focus = "editor" if self.tabs else None
            return
        if self.focus == "term_input":
            if key == pygame.K_RETURN:
                cmd = self.term_input.strip()
                if cmd:
                    self._run_terminal_command(cmd)
            elif key == pygame.K_BACKSPACE:
                self._input_backspace("term_input")
            elif key == pygame.K_DELETE:
                self._input_delete("term_input")
            elif key == pygame.K_ESCAPE:
                self.focus = "editor" if self.tabs else None
            return
        if self.focus != "editor":
            return
        buf, view = self._active_buffer(), self._active_view()
        if buf is None or view is None:
            return
        visible = max(1, (self.layout["editor"].height - 16) // view.line_height)
        if key == pygame.K_RETURN:
            buf.newline()
        elif key == pygame.K_BACKSPACE:
            if ctrl or (mod & pygame.KMOD_ALT):
                buf.delete_word()
            else:
                buf.backspace()
        elif key == pygame.K_DELETE:
            buf.delete()
        elif key == pygame.K_TAB:
            buf.tab()
        elif key == pygame.K_LEFT:
            buf.move(dx=-1, ctrl=ctrl, extend=shift)
        elif key == pygame.K_RIGHT:
            buf.move(dx=1, ctrl=ctrl, extend=shift)
        elif key == pygame.K_UP:
            buf.move(dy=-1, extend=shift)
        elif key == pygame.K_DOWN:
            buf.move(dy=1, extend=shift)
        elif key == pygame.K_HOME:
            if ctrl:
                buf.set_cursor(0, 0, extend=shift)
            else:
                buf.move(end_home="home", extend=shift)
        elif key == pygame.K_END:
            if ctrl:
                buf.set_cursor(len(buf.lines) - 1, len(buf.lines[-1]), extend=shift)
            else:
                buf.move(end_home="end", extend=shift)
        elif key == pygame.K_PAGEUP:
            buf.move(dy=-max(1, visible - 1), extend=shift)
        elif key == pygame.K_PAGEDOWN:
            buf.move(dy=max(1, visible - 1), extend=shift)
        elif key == pygame.K_ESCAPE:
            buf.anchor = None
        else:
            return
        view.follow_cursor = True

    def _handle_modal_key(self, event, key, mod, ctrl, shift):
        m = self.modal
        kind = m.get("kind", "message")
        if key == pygame.K_ESCAPE:
            self._close_modal()
            return
        if key == pygame.K_RETURN:
            if kind == "input":
                self.submit_modal()
            else:
                buttons = m.get("buttons") or [("OK", "ok", True)]
                primary = next((b for b in buttons if len(b) > 2 and b[2]), buttons[0])
                self._modal_button(primary[1])
            return
        if kind != "input":
            return
        if ctrl and key == pygame.K_a:
            m["select_all"] = True
            m["error"] = ""
        elif ctrl and key == pygame.K_v:
            if self.clipboard:
                if m.get("select_all"):
                    m["value"] = ""
                    m["select_all"] = False
                m["value"] = str(m.get("value", "")) + self.clipboard
                m["error"] = ""
        elif ctrl and key == pygame.K_c:
            self.clipboard = str(m.get("value", ""))
            self.set_status("Copied to clipboard")
        elif ctrl and key == pygame.K_x:
            self.clipboard = str(m.get("value", ""))
            m["value"] = ""
            m["select_all"] = False
            m["error"] = ""
        elif key == pygame.K_BACKSPACE:
            if m.get("select_all"):
                m["value"] = ""
                m["select_all"] = False
            else:
                m["value"] = str(m.get("value", ""))[:-1]
            m["error"] = ""
        elif key == pygame.K_DELETE:
            if m.get("select_all"):
                m["value"] = ""
                m["select_all"] = False
                m["error"] = ""
        elif key == pygame.K_TAB:
            self.submit_modal()
