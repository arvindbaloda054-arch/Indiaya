"""Telegram bridge: long-poll bot, chat authorization, commands and proactive alerts."""
from __future__ import annotations

import json
import mimetypes
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from .utils import get_local_ip, truncate

HELP_TEXT = """Chikki AI Assistant — Telegram Control, Boss

Commands:
/start — connect this chat
/help — this message
/id — show this chat's numeric ID
/status — mode, health and security status
/screenshot — grab the workstation screen and send it here
/lock — lock the workstation
/lockdown — engage Lockdown Sentry (workstation lock + webcam trap)
/unlock <pin> — lift lockdown (PIN required if configured)
/mode <CODE|SEARCH|PURGE|GHOST|SENTRY|MATRIX|SONIC|COGNITION> — switch HUD mode

Anything else is treated as a command for Chikki, e.g.:
  "Chikki, laptop lock karo"
  "Chikki, ek snake game banao"
  "remember that my wifi password is ..."
"""


class _SimpleResponse:
    def __init__(self, status_code: int, raw: bytes):
        self.status_code = status_code
        self._raw = raw or b""
        self.text = self._raw.decode("utf-8", "replace")

    def json(self):
        try:
            return json.loads(self.text or "{}")
        except Exception:
            return {}


class _UrllibTelegramTransport:
    """Minimal requests-like transport used when `requests` is unavailable."""

    def post(self, url, data=None, json=None, files=None, timeout=None):
        headers = {}
        if files:
            boundary = "----chikki" + uuid.uuid4().hex
            parts = []
            for key, val in (data or {}).items():
                parts.append(
                    (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n"
                     f"{'' if val is None else val}\r\n").encode("utf-8"))
            for key, handle in files.items():
                fname = getattr(handle, "name", "upload.jpg")
                base = os.path.basename(str(fname)) or "upload.jpg"
                ctype = mimetypes.guess_type(base)[0] or "application/octet-stream"
                content = handle.read() if hasattr(handle, "read") else handle
                if isinstance(content, str):
                    content = content.encode("utf-8")
                parts.append(
                    (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"; filename=\"{base}\"\r\n"
                     f"Content-Type: {ctype}\r\n\r\n").encode("utf-8") + content + b"\r\n")
            parts.append(f"--{boundary}--\r\n".encode("utf-8"))
            body = b"".join(parts)
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        elif json is not None:
            body = _json_dumps_bytes(json)
            headers["Content-Type"] = "application/json"
        else:
            body = urllib.parse.urlencode(
                {k: ("" if v is None else v) for k, v in (data or {}).items()}).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        http_timeout = float(timeout) if timeout else 15.0
        try:
            with urllib.request.urlopen(req, timeout=http_timeout) as resp:
                return _SimpleResponse(getattr(resp, "status", 200), resp.read())
        except urllib.error.HTTPError as exc:
            return _SimpleResponse(exc.code, exc.read())


def _json_dumps_bytes(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def _default_transport():
    try:
        import requests
        return requests
    except Exception:
        return _UrllibTelegramTransport()


class TelegramBot:
    def __init__(self, config, state=None, memory=None, logger=None, core=None, transport=None):
        self.config = config
        self.state = state
        self.memory = memory
        self.log = logger
        self.core = core
        self.transport = transport

        self.offset = 0
        self.updates_processed = 0
        self.last_error = ""
        self.linked_chats = set()
        self._chat_ids = set()
        self._load_chat_ids()
        self._stop_event = threading.Event()
        self._thread = None
        self._lock = threading.RLock()

    # ------------------------------------------------------------- config
    def _load_chat_ids(self):
        raw = str(self.config.get("telegram_chat_id") or "")
        ids = set()
        for chunk in raw.replace(";", ",").replace(" ", ",").split(","):
            chunk = chunk.strip()
            if chunk:
                ids.add(chunk)
        self._chat_ids = ids
        self.linked_chats = set(ids)

    @property
    def token(self) -> str:
        return str(self.config.get("telegram_bot_token") or "").strip()

    @property
    def enabled(self) -> bool:
        return bool(self.token)

    @property
    def auto_bind(self) -> bool:
        return bool(self.config.get("telegram_auto_bind", True))

    @property
    def poll_timeout(self) -> int:
        try:
            return max(0, int(self.config.get("telegram_poll_timeout", 25)))
        except Exception:
            return 25

    @property
    def chat_ids(self):
        return set(self._chat_ids)

    @property
    def running(self) -> bool:
        return bool(self._thread is not None and self._thread.is_alive())

    def _is_authorized(self, chat_id) -> bool:
        return str(chat_id) in self._chat_ids

    def _bind_chat(self, chat_id):
        cid = str(chat_id)
        self._chat_ids.add(cid)
        self.linked_chats.add(cid)
        try:
            self.config.set("telegram_chat_id", ",".join(sorted(self._chat_ids)))
        except Exception:
            pass
        if self.state is not None:
            try:
                self.state.telegram_linked = True
            except Exception:
                pass

    def api_url(self, method: str) -> str:
        return f"https://api.telegram.org/bot{self.token}/{method}"

    def _mark_linked(self, linked: bool):
        if self.state is not None:
            try:
                self.state.telegram_linked = bool(linked)
            except Exception:
                pass

    # ---------------------------------------------------------- transport
    def _request(self, method: str, data: dict | None = None, files: dict | None = None,
                 timeout: float | None = None):
        if not self.token:
            self.last_error = "Telegram bot token is not configured, Boss."
            return {"ok": False, "data": None, "result": None, "error": self.last_error}
        if self.transport is None:
            self.transport = _default_transport()
        payload = {str(k): ("" if v is None else str(v)) for k, v in (data or {}).items()}
        http_timeout = float(timeout) if timeout else 15.0
        try:
            try:
                resp = self.transport.post(self.api_url(method), data=payload, files=files or None,
                                           timeout=http_timeout)
            except TypeError:
                resp = self.transport.post(self.api_url(method), data=payload, timeout=http_timeout)
        except Exception as exc:
            self.last_error = f"Telegram network error: {exc}"
            if self.log:
                self.log.debug("Telegram %s failed: %s", method, exc)
            return {"ok": False, "data": None, "result": None, "error": self.last_error}
        try:
            parsed = resp.json() if hasattr(resp, "json") else resp
        except Exception:
            parsed = None
        if not isinstance(parsed, dict):
            parsed = {"ok": False, "description": f"Unexpected response ({getattr(resp, 'status_code', '?')})"}
        ok = bool(parsed.get("ok"))
        if ok:
            self.last_error = ""
            self._mark_linked(True)
        else:
            self.last_error = str(parsed.get("description") or parsed.get("error")
                                  or f"Telegram API error ({getattr(resp, 'status_code', '?')})")
            if self.log:
                self.log.debug("Telegram %s error: %s", method, self.last_error)
        return {"ok": ok, "data": parsed, "result": parsed.get("result"), "error": "" if ok else self.last_error}

    def _target_chats(self, chat_id=None):
        if chat_id is not None:
            return [str(chat_id)]
        if self._chat_ids:
            return sorted(self._chat_ids)
        return []

    # ------------------------------------------------------------ sending
    def send_message(self, text: str, chat_id=None, parse_mode=None):
        text = truncate(str(text or ""), 4000).strip()
        if not text:
            text = "(empty message)"
        targets = self._target_chats(chat_id)
        if not self.token:
            return {"ok": False, "output": "", "error": "Telegram bot token is not configured, Boss.",
                    "data": {}}
        if not targets:
            return {"ok": False, "output": "",
                    "error": "No Telegram chat is linked yet, Boss. Send /start to the bot or set telegram_chat_id.",
                    "data": {}}
        results = []
        errors = []
        for cid in targets:
            data = {"chat_id": cid, "text": text, "disable_web_page_preview": "true"}
            if parse_mode:
                data["parse_mode"] = parse_mode
            res = self._request("sendMessage", data=data, timeout=15)
            results.append(res)
            if not res["ok"]:
                errors.append(res["error"])
        ok = any(r["ok"] for r in results)
        return {"ok": ok,
                "output": f"Message sent to Telegram ({len([r for r in results if r['ok']])}/{len(targets)} chat(s))." if ok else "",
                "error": "" if ok else (errors[0] if errors else "Telegram send failed, Boss."),
                "data": {"results": [r["data"] for r in results], "chat_ids": targets}}

    def send_photo(self, photo_path: str, caption: str = "", chat_id=None):
        path = Path(str(photo_path or ""))
        if not path.is_file():
            return {"ok": False, "output": "", "error": f"Photo not found: {photo_path}", "data": {}}
        targets = self._target_chats(chat_id)
        if not self.token:
            return {"ok": False, "output": "", "error": "Telegram bot token is not configured, Boss.", "data": {}}
        if not targets:
            return {"ok": False, "output": "",
                    "error": "No Telegram chat is linked yet, Boss. Send /start to the bot or set telegram_chat_id.",
                    "data": {}}
        results = []
        errors = []
        for cid in targets:
            data = {"chat_id": cid, "caption": truncate(str(caption or ""), 1000)}
            handle = open(path, "rb")
            try:
                res = self._request("sendPhoto", data=data, files={"photo": handle}, timeout=30)
            finally:
                try:
                    handle.close()
                except Exception:
                    pass
            results.append(res)
            if not res["ok"]:
                errors.append(res["error"])
        ok = any(r["ok"] for r in results)
        return {"ok": ok,
                "output": f"Photo sent to Telegram ({len([r for r in results if r['ok']])}/{len(targets)} chat(s))." if ok else "",
                "error": "" if ok else (errors[0] if errors else "Telegram photo send failed, Boss."),
                "data": {"results": [r["data"] for r in results], "chat_ids": targets, "path": str(path)}}

    def notify(self, text: str, photo: str | None = None):
        if photo:
            return self.send_photo(photo, caption=text)
        return self.send_message(text)

    # ----------------------------------------------------------- updating
    def poll_once(self, offset=None, timeout: float | None = None):
        if not self.token:
            return {"ok": False, "error": "Telegram bot token is not configured, Boss.", "updates": 0,
                    "offset": self.offset, "results": []}
        use_offset = self.offset if offset is None else int(offset)
        poll = self.poll_timeout if timeout is None else max(0, int(timeout))
        data = {"timeout": poll, "allowed_updates": json.dumps(["message", "edited_message"])}
        if use_offset:
            data["offset"] = use_offset
        res = self._request("getUpdates", data=data, timeout=poll + 10)
        if not res["ok"]:
            return {"ok": False, "error": res["error"], "updates": 0, "offset": self.offset, "results": []}
        updates = res["result"] if isinstance(res["result"], list) else []
        next_offset = self.offset if offset is None else use_offset
        processed = []
        for update in updates:
            if not isinstance(update, dict):
                continue
            uid = update.get("update_id")
            if isinstance(uid, int) and uid >= next_offset:
                next_offset = uid + 1
            try:
                outcome = self._handle_update(update)
            except Exception as exc:
                if self.log:
                    self.log.warning("Telegram update handling error: %s", exc)
                outcome = {"ok": False, "error": str(exc)}
            processed.append(outcome)
            self.updates_processed += 1
        self.offset = max(self.offset, next_offset)
        return {"ok": True, "updates": len(updates), "offset": self.offset, "results": processed}

    def _handle_update(self, update: dict):
        message = update.get("message") or update.get("edited_message") or update.get("channel_post")
        if not isinstance(message, dict):
            return {"ok": False, "error": "no message in update"}
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        if chat_id is None:
            return {"ok": False, "error": "message has no chat id"}
        chat_id = str(chat_id)
        text = str(message.get("text") or "").strip()
        if not text:
            if self._is_authorized(chat_id):
                self.send_message("Boss, I can only read text messages right now.", chat_id=chat_id)
            return {"ok": False, "chat_id": chat_id, "error": "non-text message"}

        authorized = self._is_authorized(chat_id)
        if not authorized:
            if self.auto_bind and not self._chat_ids:
                self._bind_chat(chat_id)
                authorized = True
            else:
                reply = (f"Chikki here. This chat ({chat_id}) is not linked yet, Boss. "
                         f"Add it to telegram_chat_id in config or enable auto-bind.")
                try:
                    self.send_message(reply, chat_id=chat_id)
                except Exception:
                    pass
                return {"ok": False, "chat_id": chat_id, "authorized": False, "reply": reply}

        cmd, _, arg = text.partition(" ")
        cmd_low = cmd.split("@")[0].lower() if cmd.startswith("/") else ""
        arg = arg.strip()

        if cmd_low in ("/start", "/help"):
            reply = HELP_TEXT if cmd_low == "/help" else (
                "Chikki online, Boss. This chat is linked — send me commands or /help for the list.")
            self.send_message(reply, chat_id=chat_id)
            return {"ok": True, "chat_id": chat_id, "reply": reply, "command": cmd_low}
        if cmd_low == "/id":
            reply = f"Chat ID: {chat_id}"
            self.send_message(reply, chat_id=chat_id)
            return {"ok": True, "chat_id": chat_id, "reply": reply, "command": "/id"}
        if cmd_low == "/status":
            reply = self._status_text()
            self.send_message(reply, chat_id=chat_id)
            return {"ok": True, "chat_id": chat_id, "reply": reply, "command": "/status"}
        if cmd_low == "/screenshot":
            return self._cmd_screenshot(chat_id)
        if cmd_low == "/lockdown":
            return self._cmd_lockdown(chat_id)
        if cmd_low == "/unlock":
            return self._cmd_unlock(chat_id, arg)
        if cmd_low == "/lock":
            return self._cmd_lock(chat_id)
        if cmd_low == "/mode":
            return self._cmd_mode(chat_id, arg)
        if cmd_low:
            reply = f"Unknown command {cmd_low}, Boss. Send /help for the list."
            self.send_message(reply, chat_id=chat_id)
            return {"ok": False, "chat_id": chat_id, "reply": reply, "command": cmd_low,
                    "error": "unknown command"}

        # free-form text -> core router
        core = self.core
        if core is None:
            reply = "Core is not attached yet, Boss."
            self.send_message(reply, chat_id=chat_id)
            return {"ok": False, "chat_id": chat_id, "reply": reply, "error": "no core"}
        try:
            result = core.handle_command(text, source="telegram")
        except Exception as exc:
            result = {"ok": False, "reply": f"Core error, Boss: {exc}", "error": str(exc)}
        if isinstance(result, str):
            result = {"ok": True, "reply": result}
        result = result if isinstance(result, dict) else {"ok": True, "reply": str(result)}
        reply = str(result.get("reply") or result.get("output") or result.get("error") or "Done, Boss.")
        self.send_message(reply, chat_id=chat_id)
        return {"ok": bool(result.get("ok", True)), "chat_id": chat_id, "reply": reply,
                "core": result}

    # ----------------------------------------------------------- commands
    def _status_text(self) -> str:
        lines = ["Chikki status, Boss:"]
        if self.state is not None:
            try:
                snap = self.state.snapshot()
                lines.append(f"Mode: {snap.get('mode')}")
                lines.append(f"Status: {snap.get('status')}")
                lines.append(f"Context: {snap.get('context_text')}")
                lines.append(f"Locked: {'yes' if snap.get('locked') else 'no'}")
                lines.append(f"Remote clients: {snap.get('remote_clients', 0)}")
                lines.append(f"Cognition: {'offline fallback' if snap.get('offline') else 'cloud online'}")
            except Exception:
                pass
        core = self.core
        if core is not None:
            sentry = getattr(core, "sentry", None)
            if sentry is not None:
                try:
                    st = sentry.status()
                    lines.append(f"Sentry: {'ARMED' if st.get('armed') else 'standby'} "
                                 f"(intruders: {st.get('intruder_count', 0)})")
                except Exception:
                    pass
            remote = getattr(core, "remote", None)
            if remote is not None:
                try:
                    rs = remote.status()
                    if rs.get("running"):
                        lines.append(f"Remote: {rs.get('url', '')}")
                except Exception:
                    pass
        lines.append(f"Telegram: linked ({len(self._chat_ids)} chat(s))")
        lines.append(f"Workstation IP: {get_local_ip()}")
        return truncate("\n".join(lines), 3800)

    def _cmd_screenshot(self, chat_id):
        core = self.core
        vision = getattr(core, "vision", None) if core is not None else None
        if vision is None:
            reply = "Screen vision is not available, Boss."
            self.send_message(reply, chat_id=chat_id)
            return {"ok": False, "chat_id": chat_id, "reply": reply, "command": "/screenshot",
                    "error": "no vision"}
        try:
            cap = vision.capture()
        except Exception as exc:
            cap = {"ok": False, "path": "", "error": str(exc)}
        if not cap.get("ok"):
            reply = f"Could not capture the screen, Boss: {cap.get('error', 'unknown error')}"
            self.send_message(reply, chat_id=chat_id)
            return {"ok": False, "chat_id": chat_id, "reply": reply, "command": "/screenshot",
                    "error": reply}
        caption = f"Workstation screen, Boss ({cap.get('width', '?')}x{cap.get('height', '?')})."
        sent = self.send_photo(cap["path"], caption=caption, chat_id=chat_id)
        if not sent.get("ok"):
            self.send_message(f"Screenshot captured at {cap['path']}, but upload failed: {sent.get('error')}",
                              chat_id=chat_id)
        return {"ok": bool(sent.get("ok")), "chat_id": chat_id, "reply": caption,
                "command": "/screenshot", "photo": cap["path"], "error": sent.get("error", "")}

    def _sentry(self):
        core = self.core
        if core is None:
            return None
        return getattr(core, "sentry", None) or getattr(core, "lockdown", None)

    def _cmd_lockdown(self, chat_id):
        sentry = self._sentry()
        if sentry is None:
            reply = "Sentry module is not loaded, Boss."
            self.send_message(reply, chat_id=chat_id)
            return {"ok": False, "chat_id": chat_id, "reply": reply, "command": "/lockdown",
                    "error": "no sentry"}
        res = sentry.arm(reason="telegram")
        reply = str(res.get("output") or res.get("error") or "Lockdown requested, Boss.")
        self.send_message("🔒 " + reply, chat_id=chat_id)
        return {"ok": bool(res.get("ok")), "chat_id": chat_id, "reply": reply,
                "command": "/lockdown", "sentry": res}

    def _cmd_unlock(self, chat_id, pin: str):
        sentry = self._sentry()
        if sentry is None:
            reply = "Sentry module is not loaded, Boss."
            self.send_message(reply, chat_id=chat_id)
            return {"ok": False, "chat_id": chat_id, "reply": reply, "command": "/unlock",
                    "error": "no sentry"}
        res = sentry.disarm(pin=pin or None, reason="telegram")
        reply = str(res.get("output") or res.get("error") or "Unlock requested, Boss.")
        self.send_message(reply, chat_id=chat_id)
        return {"ok": bool(res.get("ok")), "chat_id": chat_id, "reply": reply,
                "command": "/unlock", "sentry": res}

    def _cmd_lock(self, chat_id):
        core = self.core
        control = getattr(core, "control", None) if core is not None else None
        if control is None:
            reply = "Control layer is not available, Boss."
            self.send_message(reply, chat_id=chat_id)
            return {"ok": False, "chat_id": chat_id, "reply": reply, "command": "/lock",
                    "error": "no control"}
        try:
            res = control.lock_workstation()
        except Exception as exc:
            res = {"ok": False, "output": "", "error": str(exc)}
        reply = str(res.get("output") or res.get("error") or "Workstation locked, Boss.")
        self.send_message(reply, chat_id=chat_id)
        return {"ok": bool(res.get("ok")), "chat_id": chat_id, "reply": reply,
                "command": "/lock", "control": res}

    def _cmd_mode(self, chat_id, arg: str):
        core = self.core
        if core is None or not hasattr(core, "set_mode"):
            reply = "Mode control is not available, Boss."
            self.send_message(reply, chat_id=chat_id)
            return {"ok": False, "chat_id": chat_id, "reply": reply, "command": "/mode",
                    "error": "no core"}
        if not arg:
            current = ""
            if self.state is not None:
                try:
                    current = self.state.get_mode()
                except Exception:
                    pass
            reply = f"Current mode is {current or 'unknown'}, Boss. Use /mode CODE|SEARCH|PURGE|GHOST|SENTRY|MATRIX|SONIC|COGNITION."
            self.send_message(reply, chat_id=chat_id)
            return {"ok": True, "chat_id": chat_id, "reply": reply, "command": "/mode"}
        try:
            mode = core.set_mode(arg)
        except Exception as exc:
            mode = None
            reply = f"Could not switch mode, Boss: {exc}"
            self.send_message(reply, chat_id=chat_id)
            return {"ok": False, "chat_id": chat_id, "reply": reply, "command": "/mode", "error": str(exc)}
        reply = f"Mode switched to {mode}, Boss." if mode else f"Unknown mode '{arg}', Boss."
        self.send_message(reply, chat_id=chat_id)
        return {"ok": bool(mode), "chat_id": chat_id, "reply": reply, "command": "/mode",
                "mode": mode}

    # ------------------------------------------------------------- polling
    def _poll_loop(self):
        while not self._stop_event.is_set():
            try:
                res = self.poll_once()
            except Exception as exc:
                self.last_error = str(exc)
                if self.log:
                    self.log.debug("Telegram poll error: %s", exc)
                res = {"ok": False, "error": str(exc)}
            if not res.get("ok"):
                self._stop_event.wait(3.0)
            else:
                self._stop_event.wait(0.2)

    def start(self):
        if not self.token:
            return {"ok": False, "output": "",
                    "error": "Telegram bot token is not configured, Boss. Set TELEGRAM_BOT_TOKEN in .env.",
                    "data": {}}
        with self._lock:
            if self.running:
                return {"ok": True, "output": "Telegram bot is already polling, Boss.", "error": "",
                        "data": self.status()}
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._poll_loop, name="chikki-telegram", daemon=True)
            self._thread.start()
        self._mark_linked(bool(self._chat_ids))
        return {"ok": True, "output": "Telegram bot polling started, Boss.", "error": "",
                "data": self.status()}

    def stop(self):
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            try:
                thread.join(timeout=1.5)
            except Exception:
                pass
        self._thread = None
        return {"ok": True, "output": "Telegram bot polling stopped, Boss."}

    def status(self):
        tok = self.token
        tail = tok[-4:] if len(tok) > 4 else ("set" if tok else "missing")
        return {
            "enabled": bool(tok),
            "running": self.running,
            "token": f"***{tail}",
            "chat_ids": sorted(self._chat_ids),
            "auto_bind": self.auto_bind,
            "linked": bool(self._chat_ids),
            "offset": self.offset,
            "updates_processed": self.updates_processed,
            "last_error": self.last_error,
            "poll_timeout": self.poll_timeout,
        }
