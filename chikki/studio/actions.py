"""Editor tabs, file operations, clipboard, text input and action dispatch."""
from __future__ import annotations

import json
from pathlib import Path

from .constants import APP_NAME, SHORTCUTS_TEXT, VERSION
from .editor import EditorView, TextBuffer


class ActionsMixin:
    # ------------------------------------------------------------------ tabs
    def _active_tab(self):
        if 0 <= self.active_tab < len(self.tabs):
            return self.tabs[self.active_tab]
        return None

    def _active_buffer(self):
        tab = self._active_tab()
        return tab["buffer"] if tab else None

    def _active_view(self):
        tab = self._active_tab()
        return tab["view"] if tab else None

    def activate_tab(self, idx):
        if 0 <= idx < len(self.tabs):
            self.active_tab = idx
            self.selected_path = self.tabs[idx]["buffer"].path
            self.focus = "editor"
            self.tabs[idx]["view"].follow_cursor = True
            self.outline_scroll = 0

    def open_file(self, path, line=None, col=None):
        path = Path(path)
        if not path.is_absolute():
            path = self.project_dir / path
        try:
            path = path.resolve()
        except Exception:
            pass
        if not path.is_file():
            self.set_status(f"File not found: {path.name}", 5.0)
            return False
        for idx, tab in enumerate(self.tabs):
            if tab["buffer"].path is not None and str(tab["buffer"].path) == str(path):
                self.activate_tab(idx)
                if line is not None:
                    self._jump_to(line, col or 0)
                return True
        binary_ext = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".pdf", ".zip", ".tar", ".gz",
                      ".exe", ".dll", ".so", ".pyc", ".whl", ".jar", ".mp3", ".mp4", ".wav", ".ogg")
        try:
            if path.stat().st_size > 2_000_000:
                self.set_status(f"File too large to open: {path.name}", 5.0)
                return False
            with open(path, "rb") as fh:
                head = fh.read(4096)
        except Exception as exc:
            self.set_status(f"Could not open {path.name}: {exc}", 5.0)
            return False
        if b"\x00" in head or path.suffix.lower() in binary_ext:
            self.set_status(f"Cannot edit binary file: {path.name}", 5.0)
            return False
        try:
            buf = TextBuffer.from_file(path)
        except Exception as exc:
            self.set_status(f"Could not open {path.name}: {exc}", 5.0)
            return False
        self.tabs.append({"buffer": buf, "view": EditorView()})
        self.active_tab = len(self.tabs) - 1
        self.selected_path = path
        self.focus = "editor"
        self.outline_scroll = 0
        self._check_buffer(buf)
        self._expand_ancestors(path)
        if line is not None:
            self._jump_to(line, col or 0)
        self.set_status(f"Opened {path.name}")
        return True

    def _expand_ancestors(self, path):
        try:
            p = Path(path).resolve().parent
            root = self.project_dir.resolve()
        except Exception:
            return
        while True:
            if p == root:
                self.expanded.add(root)
                break
            try:
                p.relative_to(root)
            except Exception:
                break
            self.expanded.add(p)
            if p.parent == p:
                break
            p = p.parent

    def _jump_to(self, line, col=0):
        buf, view = self._active_buffer(), self._active_view()
        if buf is None or view is None:
            return
        line = max(0, min(int(line), len(buf.lines) - 1))
        col = max(0, min(int(col), len(buf.lines[line])))
        buf.set_cursor(line, col)
        view.follow_cursor = True
        self.focus = "editor"

    # ------------------------------------------------------------------ saving
    def _save_buffer(self, buf):
        if buf is None:
            return "No file is open, Boss."
        if buf.path is None:
            return "This buffer has no file path, Boss."
        try:
            buf.save()
        except Exception as exc:
            return f"Could not save {buf.path.name}: {exc}"
        self._check_buffer(buf)
        return None

    def save_active(self):
        buf = self._active_buffer()
        if buf is None:
            self.set_status("No file open, Boss.")
            return False
        err = self._save_buffer(buf)
        if err:
            self.open_message_dialog("Save failed", err)
            return False
        self.set_status(f"Saved {buf.path.name}")
        return True

    def save_all(self):
        saved = 0
        for tb in list(self.tabs):
            buf = tb["buffer"]
            if buf.path is None or not buf.dirty:
                continue
            err = self._save_buffer(buf)
            if err:
                self.open_message_dialog("Save failed", err)
                return False
            saved += 1
        self.set_status(f"Saved {saved} file{'s' if saved != 1 else ''}" if saved else "All files saved")
        return True

    def _save_dirty_silently(self):
        failures = []
        for tb in self.tabs:
            buf = tb["buffer"]
            if not buf.dirty:
                continue
            if buf.path is None:
                failures.append("An untitled buffer has no file path.")
                continue
            try:
                buf.save()
                self._check_buffer(buf)
            except Exception as exc:
                failures.append(f"{buf.path.name}: {exc}")
        return failures

    def close_tab(self, idx=None):
        if not self.tabs:
            return
        if idx is None:
            idx = self.active_tab
        if idx < 0 or idx >= len(self.tabs):
            return
        tab = self.tabs[idx]
        if tab["buffer"].dirty:
            def callback(action, index=idx):
                if action == "discard":
                    self._close_tab_force(index)
                    return None
                if action == "save":
                    buf = self.tabs[index]["buffer"] if index < len(self.tabs) else None
                    err = self._save_buffer(buf)
                    if err:
                        return err
                    self._close_tab_force(index)
                return None

            name = tab["buffer"].path.name if tab["buffer"].path else "Untitled"
            self.modal = {
                "kind": "message", "title": "Unsaved Changes",
                "message": f"{name} has unsaved changes, Boss. Save before closing?",
                "buttons": [("Cancel", "cancel", False), ("Discard", "discard", False), ("Save", "save", True)],
                "callback": callback, "error": "",
            }
            self.focus = "modal"
            return
        self._close_tab_force(idx)

    def _close_tab_force(self, idx):
        if idx < 0 or idx >= len(self.tabs):
            return
        self.tabs.pop(idx)
        if not self.tabs:
            self.active_tab = -1
            self.focus = None
        elif idx < self.active_tab:
            self.active_tab -= 1
        elif idx == self.active_tab:
            self.active_tab = min(idx, len(self.tabs) - 1)

    # ---------------------------------------------------------------- problems
    def _check_buffer(self, buf):
        if buf is None or buf.path is None:
            return
        path_s = str(buf.path)
        self.problems = [p for p in self.problems if p.get("path") != path_s]
        text = buf.text()
        lang = buf.language
        if lang == "python":
            try:
                compile(text, path_s, "exec")
            except SyntaxError as exc:
                self.problems.append({
                    "path": path_s, "line": int(exc.lineno or 1), "col": int(exc.offset or 0),
                    "msg": exc.msg or "Syntax error", "severity": "error",
                })
            except Exception as exc:
                self.problems.append({"path": path_s, "line": 1, "col": 0, "msg": str(exc),
                                      "severity": "error"})
        elif lang == "json":
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                self.problems.append({
                    "path": path_s, "line": int(exc.lineno or 1), "col": int(exc.colno or 0),
                    "msg": exc.msg or "Invalid JSON", "severity": "error",
                })

    def _open_problem(self, prob):
        if self.open_file(Path(prob["path"]), line=prob["line"] - 1, col=max(0, prob.get("col", 1) - 1)):
            self.focus = "editor"

    # ---------------------------------------------------------------- clipboard
    def _editor_copy(self, cut=False):
        buf, view = self._active_buffer(), self._active_view()
        if buf is None or view is None:
            self.set_status("No file open, Boss.")
            return
        if buf.has_selection():
            text = buf.selected_text()
            if not text:
                return
            self.clipboard = text
            if cut:
                buf.delete_selection()
            self.set_status("Cut selection to clipboard" if cut else "Copied selection to clipboard")
        else:
            line_text = buf.lines[buf.line]
            self.clipboard = line_text + "\n"
            if cut:
                buf._push_undo()
                if len(buf.lines) == 1:
                    buf.lines = [""]
                    buf.set_cursor(0, 0)
                else:
                    del buf.lines[buf.line]
                    buf._clamp()
                    buf.col = min(buf.col, len(buf.lines[buf.line]))
                buf.anchor = None
                buf.dirty = True
                self.set_status("Cut line to clipboard")
            else:
                self.set_status("Copied line to clipboard")
        view.follow_cursor = True

    def _editor_paste(self):
        buf, view = self._active_buffer(), self._active_view()
        if buf is None or view is None:
            self.set_status("No file open, Boss.")
            return
        if not self.clipboard:
            self.set_status("Clipboard is empty, Boss.")
            return
        buf.insert(self.clipboard)
        view.follow_cursor = True
        self.set_status("Pasted from clipboard")

    def _editor_select_all(self):
        buf, view = self._active_buffer(), self._active_view()
        if buf is None or view is None:
            return
        buf.select_all()
        view.follow_cursor = True

    def _editor_undo_redo(self, redo=False):
        buf, view = self._active_buffer(), self._active_view()
        if buf is None or view is None:
            self.set_status("No file open, Boss.")
            return
        ok = buf.redo() if redo else buf.undo()
        view.follow_cursor = True
        if not ok:
            self.set_status("Nothing to redo, Boss." if redo else "Nothing to undo, Boss.")

    # ------------------------------------------------------------- text inputs
    def _input_field(self, name):
        return ("ai_input", "ai_select_all") if name == "ai_input" else ("term_input", "term_select_all")

    def _input_backspace(self, name):
        attr, sel_attr = self._input_field(name)
        if getattr(self, sel_attr):
            setattr(self, attr, "")
            setattr(self, sel_attr, False)
        else:
            setattr(self, attr, getattr(self, attr)[:-1])

    def _input_delete(self, name):
        attr, sel_attr = self._input_field(name)
        if getattr(self, sel_attr):
            setattr(self, attr, "")
            setattr(self, sel_attr, False)

    def _input_copy(self, name, cut=False):
        attr, sel_attr = self._input_field(name)
        value = getattr(self, attr)
        if value:
            self.clipboard = value
        if cut:
            setattr(self, attr, "")
            setattr(self, sel_attr, False)
            self.set_status("Cut to clipboard")
        else:
            self.set_status("Copied to clipboard")

    def _input_paste(self, name):
        if not self.clipboard:
            self.set_status("Clipboard is empty, Boss.")
            return
        attr, sel_attr = self._input_field(name)
        if getattr(self, sel_attr):
            setattr(self, attr, "")
            setattr(self, sel_attr, False)
        setattr(self, attr, getattr(self, attr) + self.clipboard)

    def handle_text(self, text):
        raw = str(text or "")
        if self.focus == "editor" and not self.modal:
            text = "".join(ch for ch in raw if ch >= " " or ch == "\n")
        else:
            text = "".join(ch for ch in raw if ch >= " " and ch != "\x7f")
        if not text:
            return
        if self.modal:
            if self.modal.get("kind") == "input":
                if self.modal.get("select_all"):
                    self.modal["value"] = ""
                    self.modal["select_all"] = False
                self.modal["value"] = str(self.modal.get("value", "")) + text
                self.modal["error"] = ""
            return
        if self.focus == "ai_input":
            if self.ai_select_all:
                self.ai_input = ""
                self.ai_select_all = False
            self.ai_input += text
            return
        if self.focus == "term_input":
            if self.term_select_all:
                self.term_input = ""
                self.term_select_all = False
            self.term_input += text
            return
        if self.focus == "editor":
            buf, view = self._active_buffer(), self._active_view()
            if buf is None or view is None:
                return
            buf.insert(text)
            view.follow_cursor = True

    # ------------------------------------------------------------------ actions
    def trigger(self, action):
        if action == "new_file":
            self._dialog_new_file()
        elif action == "new_folder":
            self._dialog_new_folder()
        elif action == "new_project":
            self._dialog_new_project()
        elif action == "open_folder":
            self._dialog_open_folder()
        elif action == "open_file":
            self._dialog_open_file()
        elif action == "save":
            self.save_active()
        elif action == "save_all":
            self.save_all()
        elif action == "close_tab":
            self.close_tab()
        elif action == "quit":
            self.running = False
        elif action == "undo":
            if self.focus in ("ai_input", "term_input"):
                self.set_status("Undo is only available in the editor, Boss.")
            else:
                self._editor_undo_redo(redo=False)
        elif action == "redo":
            if self.focus in ("ai_input", "term_input"):
                self.set_status("Redo is only available in the editor, Boss.")
            else:
                self._editor_undo_redo(redo=True)
        elif action in ("copy", "cut"):
            cut = action == "cut"
            if self.focus == "ai_input":
                self._input_copy("ai_input", cut)
            elif self.focus == "term_input":
                self._input_copy("term_input", cut)
            else:
                self._editor_copy(cut)
        elif action == "paste":
            if self.focus == "ai_input":
                self._input_paste("ai_input")
            elif self.focus == "term_input":
                self._input_paste("term_input")
            else:
                self._editor_paste()
        elif action == "select_all":
            if self.focus == "ai_input":
                self.ai_select_all = True
            elif self.focus == "term_input":
                self.term_select_all = True
            else:
                self._editor_select_all()
        elif action == "toggle_terminal":
            self.bottom_visible = not self.bottom_visible
            if self.bottom_visible:
                self.bottom_tab = "terminal"
                self.focus = "term_input"
                self.set_status("Terminal opened, Boss.")
            else:
                if self.focus == "term_input":
                    self.focus = "editor" if self.tabs else None
                self.set_status("Terminal hidden, Boss.")
        elif action == "toggle_ai":
            if not self.enable_ai:
                self.set_status("AI panel is disabled (--no-ai), Boss.")
                return
            self.show_right = not self.show_right
            if self.show_right:
                self.right_tab = "ai"
                self.focus = "ai_input"
                self.set_status("Chikki AI opened, Boss.")
            else:
                if self.focus == "ai_input":
                    self.focus = "editor" if self.tabs else None
                self.set_status("AI panel hidden, Boss.")
        elif action == "toggle_explorer":
            self.show_explorer = not self.show_explorer
            self.set_status("Explorer shown" if self.show_explorer else "Explorer hidden")
        elif action == "terminal_here":
            self.bottom_visible = True
            self.bottom_tab = "terminal"
            self.focus = "term_input"
            buf = self._active_buffer()
            if buf is not None and buf.path is not None:
                parent = Path(buf.path).parent
                try:
                    parent.relative_to(self.project_dir)
                    self.term_cwd = str(parent)
                except Exception:
                    self.term_cwd = str(self.project_dir)
            else:
                self.term_cwd = str(self.project_dir)
            self.set_status(f"Terminal working directory: {self.term_cwd}")
        elif action == "focus_ai":
            if not self.enable_ai:
                self.set_status("AI panel is disabled (--no-ai), Boss.")
                return
            self.show_right = True
            self.right_tab = "ai"
            self.focus = "ai_input"
            self.set_status("Chikki AI ready — ask away, Boss.")
        elif action == "run":
            self.run_project(active=False)
        elif action == "run_active":
            self.run_project(active=True)
        elif action == "stop":
            self.stop_process()
        elif action == "build":
            self.build_project()
        elif action == "shortcuts":
            self.open_message_dialog("Keyboard Shortcuts", SHORTCUTS_TEXT)
        elif action == "about":
            self.open_message_dialog(
                f"About {APP_NAME}",
                f"{APP_NAME} {VERSION}\nAndroid Studio style desktop IDE built with pygame-ce.\n"
                "Features: project explorer, tabbed syntax-highlighted editor, Chikki AI chat, "
                "outline view, integrated terminal, run/build runner and problems panel.\n"
                "Boss, your AI coding partner is built in.",
            )
        else:
            self.set_status(f"Unknown action: {action}")
