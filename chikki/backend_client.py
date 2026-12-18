"""HTTP client for the Indiaya Vercel backend (Gemini chat + neural TTS).

The desktop app never stores AI API keys: the backend URL is the only link,
and the Gemini key lives in Vercel environment variables.
"""
from __future__ import annotations

import base64

try:
    import requests as _requests
except Exception:  # pragma: no cover
    _requests = None


class VercelBackend:
    """Thin, never-raising client for /api/agent and /api/tts."""

    def __init__(self, base_url, timeout: float = 30.0, transport=None):
        self.base_url = str(base_url or "").strip().rstrip("/")
        self.timeout = float(timeout or 30.0)
        self.http = transport if transport is not None else _requests
        self.last_error = ""
        self.health_cache = None

    @property
    def configured(self) -> bool:
        return bool(self.base_url)

    def _url(self, path: str) -> str:
        return self.base_url + path

    def _post(self, path, payload, timeout=None):
        if not self.configured or self.http is None:
            self.last_error = "backend not configured"
            return None
        try:
            resp = self.http.post(self._url(path), json=payload, timeout=timeout or self.timeout)
        except Exception as exc:
            self.last_error = f"backend request failed: {exc}"
            return None
        if int(getattr(resp, "status_code", 0) or 0) != 200:
            detail = str(getattr(resp, "text", "") or "")[:180]
            self.last_error = f"HTTP {getattr(resp, 'status_code', 0)}: {detail}"
            return None
        return resp

    def health(self, timeout: float | None = None):
        if not self.configured or self.http is None:
            return None
        try:
            resp = self.http.get(self._url("/api/agent"), timeout=timeout or min(10.0, self.timeout))
            if int(getattr(resp, "status_code", 0) or 0) == 200:
                data = resp.json()
                self.health_cache = data
                return data
        except Exception as exc:
            self.last_error = f"health check failed: {exc}"
        return None

    def chat(self, messages, persona: str = "vani", timeout: float | None = None) -> dict:
        """Returns {ok, reply, emotion, provider} or {ok: False, error}."""
        clean = []
        for msg in messages or []:
            if not isinstance(msg, dict):
                continue
            content = msg.get("content")
            if isinstance(content, list):
                content = " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
            if content:
                clean.append({"role": str(msg.get("role") or "user"), "content": str(content)})
        resp = self._post("/api/agent", {"messages": clean, "persona": persona}, timeout)
        if resp is None:
            return {"ok": False, "error": self.last_error}
        try:
            data = resp.json()
        except Exception:
            return {"ok": False, "error": "invalid JSON from backend"}
        reply = str(data.get("reply") or "").strip()
        if not reply:
            return {"ok": False, "error": str(data.get("error") or "empty reply from backend")}
        return {
            "ok": True,
            "reply": reply,
            "emotion": str(data.get("emotion") or "neutral"),
            "provider": str(data.get("provider") or "vercel"),
        }

    def tts(self, text: str, persona: str = "vani", gender: str = "female", timeout: float | None = None):
        """Returns WAV bytes or None."""
        resp = self._post(
            "/api/tts",
            {"text": str(text or "")[:900], "persona": persona, "gender": gender, "format": "wav"},
            timeout,
        )
        if resp is None:
            return None
        content = getattr(resp, "content", None)
        if isinstance(content, (bytes, bytearray)) and bytes(content[:4]) == b"RIFF":
            return bytes(content)
        try:
            data = resp.json()
        except Exception:
            return None
        b64 = data.get("audio_base64") if isinstance(data, dict) else None
        if b64:
            try:
                raw = base64.b64decode(b64)
                if raw[:4] == b"RIFF":
                    return raw
            except Exception:
                return None
        return None
