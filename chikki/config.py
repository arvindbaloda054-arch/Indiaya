"""Configuration for Indiaya AI Assistant (env + data/config.json)."""
from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

from .personas import DEFAULT_PERSONA
from .utils import safe_json_dump, safe_json_load

APP_NAME = "Indiaya"
APP_VERSION = "2.5.0"

DEFAULTS = {
    "user_name": "Boss",
    "persona": DEFAULT_PERSONA,
    "wake_words": "vani,chikki,indiaya",
    "backend_url": "https://indiaya.vercel.app",
    "backend_tts": True,
    "update_check": True,
    "update_repo": "arvindbaloda054-arch/Indiaya",
    "voice_enabled": True,
    "voice_gender": "female",
    "speech_rate": 1.0,
    "speech_pitch": 1.0,
    "tts_volume": 1.0,
    "voice_stt_enabled": True,
    "wake_word": "vani",
    "wake_word_required": True,
    "language": "hinglish",
    "hud_enabled": True,
    "hud_width": 1024,
    "hud_height": 640,
    "hud_fullscreen": False,
    "hud_fps": 60,
    "hud_show_help": True,
    "window_size": "compact",
    "mic_device_index": -1,
    "auto_update": True,
    "auto_install_update": True,
    "voice_local_fallback": False,
    "ptt_enabled": True,
    "ptt_hotkey": "ctrl+space",
    "ptt_enabled": True,
    "ptt_hotkey": "ctrl+space",
    "ptt_enabled": True,
    "ptt_hotkey": "ctrl+space",
    "overlay_mode": False,
    "builder_auto_launch": True,
    "builder_max_fixes": 2,
    "builder_install_deps": True,
    "gesture_enabled": False,
    "gesture_camera_index": 0,
    "watchdog_enabled": True,
    "watchdog_interval": 5.0,
    "fatigue_minutes": 50,
    "remote_autostart": False,
    "remote_port": 8765,
    "remote_token": "",
    "speak_remote": False,
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "telegram_poll_timeout": 25,
    "telegram_auto_bind": True,
    "gemini_api_key": "",
    "gemini_model": "gemini-2.0-flash",
    "openrouter_api_key": "",
    "openrouter_model": "meta-llama/llama-3.3-70b-instruct:free",
    "openai_api_key": "",
    "openai_base_url": "",
    "openai_model": "gpt-4o-mini",
    "provider_order": "openai_compatible,gemini,openrouter",
    "llm_timeout": 30,
    "offline_mode": False,
    "lockdown_pin": "",
    "lockdown_camera_index": 0,
    "lockdown_interval": 0.35,
    "lockdown_motion_threshold": 8.0,
    "lockdown_cooldown": 20.0,
    "lockdown_require_face": False,
    "sentry_fallback_screen_alert": True,
    "adb_path": "",
    "phone_default_host": "192.168.1.100:5555",
    "focus_music_volume": 0.35,
    "max_history": 12,
    "theme": "default",
}

ENV_MAP = {
    "CHIKKI_USER_NAME": "user_name",
    "CHIKKI_VOICE_ENABLED": "voice_enabled",
    "CHIKKI_VOICE_GENDER": "voice_gender",
    "CHIKKI_VOICE": "voice_gender",
    "CHIKKI_SPEECH_RATE": "speech_rate",
    "CHIKKI_SPEECH_PITCH": "speech_pitch",
    "CHIKKI_TTS_VOLUME": "tts_volume",
    "CHIKKI_WAKE_WORD": "wake_word",
    "INDIAYA_BACKEND_URL": "backend_url",
    "CHIKKI_BACKEND_URL": "backend_url",
    "INDIAYA_PERSONA": "persona",
    "CHIKKI_PERSONA": "persona",
    "INDIAYA_WAKE_WORDS": "wake_words",
    "CHIKKI_WAKE_WORDS": "wake_words",
    "CHIKKI_LANGUAGE": "language",
    "CHIKKI_HUD_FULLSCREEN": "hud_fullscreen",
    "CHIKKI_HUD_WIDTH": "hud_width",
    "CHIKKI_HUD_HEIGHT": "hud_height",
    "CHIKKI_GESTURE_ENABLED": "gesture_enabled",
    "CHIKKI_CAMERA_INDEX": "gesture_camera_index",
    "CHIKKI_WATCHDOG_ENABLED": "watchdog_enabled",
    "CHIKKI_FATIGUE_MINUTES": "fatigue_minutes",
    "CHIKKI_REMOTE_PORT": "remote_port",
    "CHIKKI_REMOTE_TOKEN": "remote_token",
    "CHIKKI_REMOTE_AUTOSTART": "remote_autostart",
    "CHIKKI_SPEAK_REMOTE": "speak_remote",
    "TELEGRAM_BOT_TOKEN": "telegram_bot_token",
    "TELEGRAM_CHAT_ID": "telegram_chat_id",
    "CHIKKI_TELEGRAM_BOT_TOKEN": "telegram_bot_token",
    "CHIKKI_TELEGRAM_CHAT_ID": "telegram_chat_id",
    "GEMINI_API_KEY": "gemini_api_key",
    "GOOGLE_API_KEY": "gemini_api_key",
    "CHIKKI_GEMINI_API_KEY": "gemini_api_key",
    "GEMINI_MODEL": "gemini_model",
    "OPENROUTER_API_KEY": "openrouter_api_key",
    "OPENROUTER_MODEL": "openrouter_model",
    "OPENAI_API_KEY": "openai_api_key",
    "OPENAI_BASE_URL": "openai_base_url",
    "OPENAI_MODEL": "openai_model",
    "CHIKKI_LLM_BASE_URL": "openai_base_url",
    "CHIKKI_LLM_API_KEY": "openai_api_key",
    "CHIKKI_LLM_MODEL": "openai_model",
    "CHIKKI_PROVIDER_ORDER": "provider_order",
    "CHIKKI_OFFLINE_MODE": "offline_mode",
    "CHIKKI_LOCKDOWN_PIN": "lockdown_pin",
    "CHIKKI_ADB_PATH": "adb_path",
    "CHIKKI_BUILDER_AUTO_LAUNCH": "builder_auto_launch",
}

BOOL_KEYS = {
    "voice_enabled", "voice_stt_enabled", "wake_word_required", "hud_enabled",
    "hud_fullscreen", "hud_show_help", "builder_auto_launch", "builder_install_deps",
    "gesture_enabled", "watchdog_enabled", "remote_autostart", "speak_remote",
    "telegram_auto_bind", "offline_mode", "lockdown_require_face",
    "sentry_fallback_screen_alert", "backend_tts", "update_check", "auto_update",
    "auto_install_update", "voice_local_fallback", "ptt_enabled", "overlay_mode",
}
INT_KEYS = {
    "hud_width", "hud_height", "hud_fps", "builder_max_fixes", "gesture_camera_index",
    "fatigue_minutes", "remote_port", "telegram_poll_timeout", "lockdown_camera_index",
    "max_history", "mic_device_index",
}
FLOAT_KEYS = {
    "speech_rate", "speech_pitch", "tts_volume", "watchdog_interval",
    "lockdown_interval", "lockdown_motion_threshold", "lockdown_cooldown",
    "focus_music_volume", "llm_timeout",
}


def _parse_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on", "y", "haan", "ha")


def _coerce(key, value):
    try:
        if key in BOOL_KEYS:
            return _parse_bool(value)
        if key in INT_KEYS:
            return int(float(value))
        if key in FLOAT_KEYS:
            return float(value)
    except Exception:
        return DEFAULTS.get(key)
    return value


def _load_dotenv_file(path: Path):
    try:
        if not path.is_file():
            return
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
    except Exception:
        pass


class Config:
    """Dict-like settings store with attribute access and persistence."""

    def __init__(self, home=None, load_env: bool = True):
        self.home_override = Path(home).expanduser().resolve() if home else None
        if load_env:
            root = Path(__file__).resolve().parent.parent
            _load_dotenv_file(root / ".env")
            _load_dotenv_file(Path.cwd() / ".env")
        self.data = {}
        self.reload()

    # ---------------------------------------------------------------- paths
    @property
    def base_dir(self) -> Path:
        if self.home_override is not None:
            base = self.home_override
        else:
            env_home = os.environ.get("INDIAYA_HOME") or os.environ.get("CHIKKI_HOME")
            if env_home:
                base = Path(env_home).expanduser()
            elif getattr(sys, "frozen", False):
                if os.name == "nt":
                    appdata = os.environ.get("APPDATA")
                    base = Path(appdata) / "Indiaya" if appdata else Path.home() / "AppData" / "Roaming" / "Indiaya"
                else:
                    base = Path.home() / ".indiaya"
            else:
                base = Path(__file__).resolve().parent.parent / "data"
        try:
            base.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        return base

    def path(self, *parts) -> Path:
        p = self.base_dir.joinpath(*parts)
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        return p

    @property
    def config_path(self) -> Path:
        return self.path("config.json")

    @property
    def db_path(self) -> Path:
        return self.path("chikki.db")

    @property
    def projects_dir(self) -> Path:
        p = self.path("projects")
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def captures_dir(self) -> Path:
        p = self.path("captures")
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def logs_dir(self) -> Path:
        p = self.path("logs")
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def skills_dir(self) -> Path:
        p = self.path("skills")
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def trash_dir(self) -> Path:
        p = self.path("trash")
        p.mkdir(parents=True, exist_ok=True)
        return p

    # ----------------------------------------------------------- load/save
    def reload(self):
        data = dict(DEFAULTS)
        stored = safe_json_load(self.config_path, {})
        if isinstance(stored, dict):
            for k, v in stored.items():
                if k in DEFAULTS:
                    data[k] = _coerce(k, v)
                else:
                    data[k] = v
        # environment overrides
        for env_key, key in ENV_MAP.items():
            val = os.environ.get(env_key)
            if val is not None and val != "":
                data[key] = _coerce(key, val)
        # convenience: CHIKKI_OPENAI_* aliases
        for env_key, key in (("CHIKKI_OPENAI_API_KEY", "openai_api_key"),
                             ("CHIKKI_OPENAI_BASE_URL", "openai_base_url"),
                             ("CHIKKI_OPENAI_MODEL", "openai_model")):
            val = os.environ.get(env_key)
            if val:
                data[key] = val
        self.data = data
        if not data.get("remote_token"):
            data["remote_token"] = secrets.token_urlsafe(12)
        return data

    def save(self):
        to_save = {k: v for k, v in self.data.items() if k != "remote_token" or v}
        return safe_json_dump(self.config_path, to_save)

    def get(self, key, default=None):
        return self.data.get(key, DEFAULTS.get(key, default))

    def set(self, key, value, persist: bool = True):
        value = _coerce(key, value) if key in DEFAULTS else value
        self.data[key] = value
        if persist:
            self.save()
            if key == "remote_token":
                self.save()
        return value

    def update(self, values: dict, persist: bool = True):
        for k, v in values.items():
            self.set(k, v, persist=False)
        if persist:
            self.save()

    def masked(self) -> dict:
        out = {}
        for k, v in sorted(self.data.items()):
            if any(s in k for s in ("key", "token")) and v:
                s = str(v)
                out[k] = s[:4] + "…" + s[-4:] if len(s) > 10 else "•••"
            else:
                out[k] = v
        return out

    def __getattr__(self, item):
        if item in ("data", "home_override"):
            raise AttributeError(item)
        if item in DEFAULTS:
            return self.data.get(item, DEFAULTS.get(item))
        raise AttributeError(item)

    def __getitem__(self, item):
        return self.get(item)

    def __setitem__(self, key, value):
        self.set(key, value)
