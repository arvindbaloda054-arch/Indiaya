"""Static UI configuration for Chikki Studio."""
from __future__ import annotations

from . import theme as T

APP_NAME = "Chikki Studio"
VERSION = "1.0.0"

TOOLBAR_ITEMS = [
    ("open", "Open", T.YELLOW, "open_folder"),
    ("new", "New", T.ACCENT, "new_file"),
    ("save", "Save", T.TEXT, "save"),
    ("sep",),
    ("run", "Run", T.GREEN, "run"),
    ("run_active", "Run File", T.GREEN, "run_active"),
    ("stop", "Stop", T.RED, "stop"),
    ("build", "Build", T.ORANGE, "build"),
    ("sep",),
    ("terminal", "Terminal", T.TEXT, "toggle_terminal"),
    ("ai", "Chikki AI", T.ACCENT, "focus_ai"),
]

MENUS = [
    ("File", [
        ("New File...", "new_file", "Ctrl+N"),
        ("New Folder...", "new_folder", ""),
        ("New Project...", "new_project", "Ctrl+Shift+N"),
        None,
        ("Open Folder...", "open_folder", "Ctrl+O"),
        ("Open File...", "open_file", "Ctrl+Shift+O"),
        None,
        ("Save", "save", "Ctrl+S"),
        ("Save All", "save_all", "Ctrl+Shift+S"),
        None,
        ("Close Tab", "close_tab", "Ctrl+W"),
        ("Exit", "quit", "Ctrl+Q"),
    ]),
    ("Edit", [
        ("Undo", "undo", "Ctrl+Z"),
        ("Redo", "redo", "Ctrl+Y"),
        None,
        ("Cut", "cut", "Ctrl+X"),
        ("Copy", "copy", "Ctrl+C"),
        ("Paste", "paste", "Ctrl+V"),
        ("Select All", "select_all", "Ctrl+A"),
    ]),
    ("View", [
        ("Toggle Explorer", "toggle_explorer", ""),
        ("Toggle Terminal", "toggle_terminal", "Ctrl+`"),
        ("Toggle AI Panel", "toggle_ai", "Ctrl+Shift+A"),
    ]),
    ("Run", [
        ("Run Project", "run", "F5"),
        ("Run Active File", "run_active", "Shift+F5"),
        ("Stop", "stop", "Ctrl+F2"),
    ]),
    ("Build", [
        ("Build Project", "build", "Ctrl+F9"),
    ]),
    ("Tools", [
        ("Terminal Here", "terminal_here", ""),
        ("Chikki AI Chat", "focus_ai", ""),
    ]),
    ("Help", [
        ("Keyboard Shortcuts", "shortcuts", "F1"),
        ("About Chikki Studio", "about", ""),
    ]),
]

SHORTCUTS_TEXT = (
    "File:  Ctrl+N new file | Ctrl+Shift+N new project | Ctrl+O open folder | Ctrl+S save | Ctrl+W close tab\n"
    "Edit:  Ctrl+Z / Ctrl+Y undo/redo | Ctrl+C/X/V copy/cut/paste | Ctrl+A select all | Shift+arrows select\n"
    "Run:   F5 run project | Shift+F5 run active file | Ctrl+F2 stop | Ctrl+F9 build\n"
    "View:  Ctrl+` terminal | Ctrl+Shift+A Chikki AI | F1 shortcuts\n"
    "Editor: Tab indent | Enter smart indent | Ctrl+Backspace/Delete word delete | Ctrl+Left/Right word move"
)

LOG_COLORS = {
    "output": T.TEXT,
    "info": T.TEXT_DIM,
    "cmd": T.TERM_BLUE,
    "ok": T.TERM_GREEN,
    "exit": T.TERM_YELLOW,
    "error": T.TERM_RED,
}
