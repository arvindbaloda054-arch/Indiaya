"""Shared HUD state and a tiny event bus."""
from __future__ import annotations

import threading
import time
from collections import deque

MODES = ("CODE", "SEARCH", "PURGE", "GHOST", "SENTRY", "MATRIX", "SONIC", "COGNITION")

MODE_COLORS = {
    "CODE": (0, 229, 255),
    "SEARCH": (255, 176, 0),
    "PURGE": (255, 56, 72),
    "GHOST": (120, 150, 255),
    "SENTRY": (255, 96, 40),
    "MATRIX": (0, 255, 128),
    "SONIC": (196, 96, 255),
    "COGNITION": (0, 224, 204),
}

MODE_LABELS = {
    "CODE": "AUTONOMOUS BUILDER",
    "SEARCH": "SCREEN VISION / RECON",
    "PURGE": "PERFORMANCE OVERDRIVE",
    "GHOST": "GHOST PILOT CONTROL",
    "SENTRY": "LOCKDOWN SECURITY",
    "MATRIX": "SYSTEM MATRIX",
    "SONIC": "VOICE & AUDIO CORE",
    "COGNITION": "NEURAL COGNITION",
}


class HudState:
    """Thread-safe state consumed by the HUD at 60 FPS."""

    def __init__(self):
        self._lock = threading.RLock()
        self.mode = "COGNITION"
        self.status = "ONLINE"
        self.user_line = ""
        self.assistant_line = ""
        self.assistant_history = deque(maxlen=6)
        self.task_title = ""
        self.task_lines = []
        self.task_progress = None
        self.task_active = False
        self.gesture_text = ""
        self.context_text = "MONITORING"
        self.locked = False
        self.remote_clients = 0
        self.telegram_linked = False
        self.voice_label = "MALE · 1.0x"
        self.offline = True
        self.backend = ""
        self.emotion = "neutral"
        self.listening = False
        self.updated_at = time.time()
        self.quit_requested = False

    def set_mode(self, mode: str) -> str:
        mode = str(mode or "").upper().strip()
        with self._lock:
            if mode in MODES:
                self.mode = mode
                self.updated_at = time.time()
            return self.mode

    def get_mode(self) -> str:
        with self._lock:
            return self.mode

    def set_status(self, status: str):
        with self._lock:
            self.status = str(status)
            self.updated_at = time.time()

    def set_user(self, text: str):
        with self._lock:
            self.user_line = str(text or "")
            self.updated_at = time.time()

    def set_assistant(self, text: str):
        text = str(text or "")
        with self._lock:
            self.assistant_line = text
            if text:
                self.assistant_history.append(text)
            self.updated_at = time.time()

    def set_task(self, title=None, lines=None, progress=None, active=True):
        with self._lock:
            if title is not None:
                self.task_title = str(title)
            if lines is not None:
                self.task_lines = [str(x) for x in lines][-8:]
            if progress is not None:
                self.task_progress = max(0.0, min(1.0, float(progress)))
            self.task_active = bool(active)
            self.updated_at = time.time()

    def add_task_line(self, line: str):
        with self._lock:
            self.task_lines = (self.task_lines + [str(line)])[-8:]
            self.updated_at = time.time()

    def finish_task(self, title=None, lines=None):
        with self._lock:
            if title is not None:
                self.task_title = str(title)
            if lines is not None:
                self.task_lines = [str(x) for x in lines][-8:]
            self.task_progress = 1.0
            self.task_active = False
            self.updated_at = time.time()

    def set_gesture(self, text: str):
        with self._lock:
            self.gesture_text = str(text or "")
            self.updated_at = time.time()

    def set_context(self, text: str):
        with self._lock:
            self.context_text = str(text or "").upper()
            self.updated_at = time.time()

    def set_voice_label(self, gender: str, rate: float):
        with self._lock:
            self.voice_label = f"{str(gender).upper()} · {float(rate):.1f}x"
            self.updated_at = time.time()

    def set_backend(self, label: str):
        with self._lock:
            self.backend = str(label or "").upper()
            self.updated_at = time.time()

    def set_emotion(self, emotion: str):
        with self._lock:
            self.emotion = str(emotion or "neutral").lower()
            self.updated_at = time.time()

    def get_emotion(self) -> str:
        with self._lock:
            return self.emotion

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "mode": self.mode,
                "status": self.status,
                "user_line": self.user_line,
                "assistant_line": self.assistant_line,
                "assistant_history": list(self.assistant_history),
                "task_title": self.task_title,
                "task_lines": list(self.task_lines),
                "task_progress": self.task_progress,
                "task_active": self.task_active,
                "gesture_text": self.gesture_text,
                "context_text": self.context_text,
                "locked": self.locked,
                "remote_clients": self.remote_clients,
                "telegram_linked": self.telegram_linked,
                "voice_label": self.voice_label,
                "offline": self.offline,
                "backend": self.backend,
                "emotion": self.emotion,
                "listening": self.listening,
                "updated_at": self.updated_at,
            }


class EventBus:
    """Tiny thread-safe publish/subscribe hub."""

    def __init__(self):
        self._lock = threading.RLock()
        self._subs = {}

    def subscribe(self, event: str, callback):
        with self._lock:
            self._subs.setdefault(event, []).append(callback)
        return callback

    def unsubscribe(self, event: str, callback):
        with self._lock:
            try:
                self._subs.get(event, []).remove(callback)
            except ValueError:
                pass

    def publish(self, event: str, *args, **kwargs):
        with self._lock:
            callbacks = list(self._subs.get(event, []))
        for cb in callbacks:
            try:
                cb(*args, **kwargs)
            except Exception:
                pass
