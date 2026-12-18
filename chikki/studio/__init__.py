"""Chikki Studio - Android Studio style desktop IDE built on pygame-ce."""
from __future__ import annotations

from .editor import EditorView, TextBuffer, highlight_line, language_for
from .outline import extract_outline
from .runner import ProcessRunner, detect_build_command, detect_run_target

__all__ = [
    "EditorView", "TextBuffer", "highlight_line", "language_for", "extract_outline",
    "ProcessRunner", "detect_build_command", "detect_run_target", "StudioApp", "main",
]


def __getattr__(name):
    if name in ("StudioApp", "main"):
        from . import app
        return getattr(app, name)
    raise AttributeError(name)
