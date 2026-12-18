"""Modal dialogs, project switching and file-creation callbacks for Chikki Studio."""
from __future__ import annotations

from pathlib import Path


class ActionsDialogMixin:
    # ------------------------------------------------------------------ dialog UI
    def open_input_dialog(self, title, label, initial, callback, hint="", submit="OK"):
        self.menu_open = None
        self.modal = {
            "kind": "input", "title": title, "label": label, "value": str(initial),
            "hint": hint, "submit": submit, "callback": callback, "error": "", "select_all": True,
        }
        self.focus = "modal"

    def open_message_dialog(self, title, message, buttons=None, callback=None):
        self.menu_open = None
        self.modal = {
            "kind": "message", "title": title, "message": message,
            "buttons": buttons or [("OK", "ok", True)], "callback": callback, "error": "",
        }
        self.focus = "modal"

    def _close_modal(self):
        self.modal = None
        self.focus = "editor" if self.tabs else None

    def submit_modal(self, value=None):
        if not self.modal or self.modal.get("kind") != "input":
            return False
        if value is not None:
            self.modal["value"] = str(value)
        callback = self.modal.get("callback")
        result = None
        try:
            result = callback(self.modal.get("value", "")) if callback else None
        except Exception as exc:
            result = f"Error: {exc}"
        if isinstance(result, str) and result:
            self.modal["error"] = result
            self.modal["select_all"] = False
            return False
        self.modal = None
        self.focus = "editor" if self.tabs else None
        return True

    def _modal_button(self, action):
        if not self.modal:
            return
        if self.modal.get("kind") == "input" and action == "submit":
            self.submit_modal()
            return
        if action == "cancel":
            self._close_modal()
            return
        callback = self.modal.get("callback")
        result = None
        if callback:
            try:
                result = callback(action)
            except Exception as exc:
                result = f"Error: {exc}"
        if isinstance(result, str) and result:
            self.modal["error"] = result
            self.focus = "modal"
            return
        self.modal = None
        self.focus = "editor" if self.tabs else None

    # ------------------------------------------------------------------ file dialogs
    def _dialog_new_file(self, initial=""):
        if not initial and self.selected_path is not None and Path(self.selected_path).is_dir():
            if Path(self.selected_path) != self.project_dir:
                try:
                    rel = Path(self.selected_path).relative_to(self.project_dir)
                    initial = (rel / "untitled.py").as_posix()
                except Exception:
                    initial = "untitled.py"
        self.open_input_dialog("New File", "File path (relative to project):", initial or "untitled.py",
                               self._create_file_from_dialog, hint="Example: src/app.py", submit="Create")

    def _create_file_from_dialog(self, value):
        value = str(value or "").strip()
        if not value:
            return "File name cannot be empty, Boss."
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = self.project_dir / path
        try:
            path = path.resolve()
            path.relative_to(self.project_dir.resolve())
        except Exception:
            return "Keep new files inside the project folder, Boss."
        if path.exists():
            return f"'{path.name}' already exists, Boss."
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")
        except Exception as exc:
            return f"Could not create file: {exc}"
        self._expand_ancestors(path)
        self.selected_path = path
        self.open_file(path)
        self.set_status(f"Created {path.name}")
        return None

    def _dialog_new_folder(self, initial=""):
        self.open_input_dialog("New Folder", "Folder path (relative to project):", initial or "new_folder",
                               self._create_folder_from_dialog, hint="Example: src/components", submit="Create")

    def _create_folder_from_dialog(self, value):
        value = str(value or "").strip()
        if not value:
            return "Folder name cannot be empty, Boss."
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = self.project_dir / path
        try:
            path = path.resolve()
            path.relative_to(self.project_dir.resolve())
        except Exception:
            return "Keep new folders inside the project folder, Boss."
        if path.exists():
            return f"'{path.name}' already exists, Boss."
        try:
            path.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            return f"Could not create folder: {exc}"
        self._expand_ancestors(path)
        self.expanded.add(path)
        self.selected_path = path
        self.set_status(f"Created folder {path.name}")
        return None

    def _dialog_new_project(self, initial=""):
        initial = initial or str(self.project_dir.parent / "new_project")
        self.open_input_dialog("New Project", "New project folder:", initial,
                               self._create_project_from_dialog,
                               hint="Chikki Studio creates the folder with a starter main.py.",
                               submit="Create")

    def _create_project_from_dialog(self, value):
        value = str(value or "").strip()
        if not value:
            return "Project path cannot be empty, Boss."
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = Path.cwd() / path
        try:
            path = path.resolve()
        except Exception:
            pass
        if path.exists() and (not path.is_dir() or any(path.iterdir())):
            return "That path already exists and is not empty, Boss."
        try:
            path.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            return f"Could not create project folder: {exc}"
        try:
            (path / "main.py").write_text('print("Hello from Chikki Studio!")\n', encoding="utf-8")
            (path / "README.md").write_text(f"# {path.name}\n\nCreated with Chikki Studio.\n", encoding="utf-8")
        except Exception as exc:
            return f"Project folder created but starter files failed: {exc}"
        if not self.set_project(path):
            return "Project created, but could not switch to it; some open files could not be saved, Boss."
        self.open_file(path / "main.py")
        self.set_status(f"Created project {path.name}")
        return None

    def _dialog_open_folder(self, initial=""):
        self.open_input_dialog("Open Folder", "Project folder path:", initial or str(self.project_dir),
                               self._open_folder_from_dialog,
                               hint="Enter an absolute or relative path.", submit="Open")

    def _open_folder_from_dialog(self, value):
        value = str(value or "").strip()
        if not value:
            return "Folder path cannot be empty, Boss."
        path = Path(value).expanduser()
        if not path.is_dir():
            return f"Folder not found: {value}"
        if not self.set_project(path.resolve()):
            return "Could not switch project; some open files could not be saved, Boss."
        return None

    def _dialog_open_file(self, initial=""):
        self.open_input_dialog("Open File", "File path:", initial or str(self.project_dir),
                               self._open_file_from_dialog,
                               hint="Absolute path or path relative to the project.", submit="Open")

    def _open_file_from_dialog(self, value):
        value = str(value or "").strip()
        if not value:
            return "File path cannot be empty, Boss."
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = self.project_dir / path
        if not path.is_file():
            return f"File not found: {value}"
        if not self.open_file(path):
            return f"Could not open {path.name}, Boss."
        return None

    # ------------------------------------------------------------------ project
    def set_project(self, path):
        path = Path(path).expanduser()
        try:
            path = path.resolve()
        except Exception:
            pass
        if not path.is_dir():
            self.set_status(f"Not a folder: {path}")
            return False
        failures = self._save_dirty_silently()
        if failures:
            self.set_status("Project switch cancelled: save or close unsaved files first, Boss.", 6.0)
            return False
        if self.runner.running:
            try:
                self.runner.stop()
            except Exception:
                pass
        self.project_dir = path
        self.selected_path = path
        self.expanded = {path}
        self.tree_scroll = 0
        self.tab_scroll_x = 0
        self.outline_scroll = 0
        self.term_cwd = str(path)
        self.tabs = []
        self.active_tab = -1
        self.focus = None
        self._dragging_editor = False
        self.problems = []
        self.run_lines = []
        self.terminal_lines = [("Chikki Studio terminal ready. Type a command and press Enter.", "info")]
        self.term_input = ""
        self.term_select_all = False
        self.log_scroll = {"terminal": 0, "run": 0, "problems": 0}
        self.show_explorer = True
        self._add_ai_message("system", f"Project opened: {path.name or str(path)}")
        self.set_status(f"Opened project {path.name or str(path)}")
        return True
