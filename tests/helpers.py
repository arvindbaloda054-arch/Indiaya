"""Shared test helpers for Chikki's unittest suite."""
from __future__ import annotations

import os
import tempfile

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

from chikki.audio import AudioEngine  # noqa: E402
from chikki.config import Config  # noqa: E402
from chikki.core import ChikkiCore  # noqa: E402


class FakeResponse:
    def __init__(self, payload, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code
        self.text = str(payload)

    def json(self):
        return self._payload


class FakeHttp:
    """Records POST calls and returns fake OpenAI-compatible or custom responses."""

    def __init__(self, responder=None):
        self.calls = []
        self.responder = responder

    def post(self, url, headers=None, json=None, data=None, files=None, timeout=None, params=None):
        self.calls.append({"url": url, "headers": headers or {}, "json": json, "data": data,
                           "files": files, "timeout": timeout, "params": params})
        if callable(self.responder):
            return self.responder(url, headers or {}, json, self.calls)
        if self.responder is not None:
            return self.responder
        return FakeResponse({"choices": [{"message": {"content": "ok, Boss."}}]})

    def get(self, url, headers=None, params=None, timeout=None):
        self.calls.append({"url": url, "method": "GET", "headers": headers or {}, "params": params})
        if callable(self.responder):
            return self.responder(url, headers or {}, None, self.calls)
        return self.responder or FakeResponse({})


def chat_response(text: str, status_code: int = 200):
    return FakeResponse({"choices": [{"message": {"content": text}}]}, status_code)


def make_config(**overrides):
    home = tempfile.mkdtemp(prefix="chikki_test_")
    cfg = Config(home=home, load_env=False)
    cfg.set("voice_enabled", False, persist=False)
    cfg.set("offline_mode", True, persist=False)
    cfg.set("builder_auto_launch", False, persist=False)
    cfg.set("watchdog_enabled", False, persist=False)
    cfg.set("remote_autostart", False, persist=False)
    cfg.set("telegram_auto_bind", True, persist=False)
    cfg.set("backend_url", "", persist=False)
    cfg.set("voice_local_fallback", True, persist=False)
    for key, value in overrides.items():
        cfg.set(key, value, persist=False)
    return cfg


def make_core(**overrides):
    cfg = make_config(**overrides)
    audio = AudioEngine(cfg, force_backend="silent")
    core = ChikkiCore(cfg, audio_engine=audio, start_background=False)
    return core


def online_brain_config(cfg, **overrides):
    cfg.set("offline_mode", False, persist=False)
    cfg.set("openai_base_url", "http://127.0.0.1:1/v1", persist=False)
    cfg.set("openai_api_key", "test-key", persist=False)
    cfg.set("openai_model", "test-model", persist=False)
    for key, value in overrides.items():
        cfg.set(key, value, persist=False)
    return cfg
