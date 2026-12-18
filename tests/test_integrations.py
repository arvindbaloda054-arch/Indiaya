import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from tests.helpers import FakeResponse, make_config


class PrometheusTests(unittest.TestCase):
    def setUp(self):
        from chikki.prometheus import Prometheus
        from chikki.tools import ToolRegistry
        from chikki.events import HudState
        self.cfg = make_config()
        self.registry = ToolRegistry()
        self.state = HudState()
        self.prom = Prometheus(self.cfg, self.registry, state=self.state)

    def test_learn_offline_skill_hot_loads(self):
        res = self.prom.learn("reverse text")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["name"], "reverse_text")
        self.assertEqual(res["source"], "offline")
        self.assertIn("self_test passed", res["test_output"])
        self.assertIn("reverse_text", self.registry.names())
        self.assertEqual(self.registry.get("reverse_text").category, "learned")
        tool = self.registry.execute("reverse_text", text="Chikki")
        self.assertTrue(tool["ok"])
        self.assertEqual(tool["output"], "ikkihC")
        self.assertTrue(Path(res["path"]).is_file())
        self.assertIn("reverse_text", [s["name"] for s in self.prom.list_skills()])
        self.assertTrue(any("learned reverse_text" in line for line in self.state.snapshot().get("task_lines", [])))

    def test_learn_unknown_offline_request_fails_clearly(self):
        res = self.prom.learn("summarize legal contracts with AI reasoning")
        self.assertFalse(res["ok"])
        self.assertIn("Boss", res["error"])
        self.assertEqual(self.prom.loaded, {})

    def test_custom_skill_code_with_self_test_and_validation(self):
        code = (
            "TOOL_SPEC = {'name': 'shout_text', 'description': 'Shout text', "
            "'params': {'text': {'type': 'str', 'required': True}}}\n"
            "def run(**kwargs):\n"
            "    return {'ok': True, 'output': str(kwargs.get('text', '')).upper() + '!'}\n"
            "def self_test():\n"
            "    assert run(text='hi')['output'] == 'HI!'\n"
            "    return True\n"
        )
        res = self.prom.learn("shout text", name="shout_text", code=code)
        self.assertTrue(res["ok"], res)
        tool = self.registry.execute("shout_text", text="boss")
        self.assertTrue(tool["ok"])
        self.assertEqual(tool["output"], "BOSS!")
        failed = self.prom.learn("broken", name="broken_skill", code="def run(**kwargs):\n    return 1/0\n")
        self.assertFalse(failed["ok"])
        self.assertNotIn("broken_skill", self.registry.names())
        self.assertFalse((self.prom.skills_dir / "broken_skill.py").exists())

    def test_cannot_override_builtin_name(self):
        self.registry.register("built_in", "built in", lambda **k: {"ok": True, "output": "x"})
        res = self.prom.learn("anything", name="built_in", code="def run(**kwargs):\n    return 1\n")
        self.assertFalse(res["ok"])
        self.assertIn("built-in", res["error"])

    def test_cloud_generated_skill_uses_brain(self):
        from tests.helpers import FakeHttp, chat_response, online_brain_config
        from chikki.brain import Brain
        from chikki.prometheus import Prometheus
        cfg = online_brain_config(make_config())
        code = (
            "TOOL_SPEC = {'name': 'magic_number', 'description': 'Return magic', 'params': {}}\n"
            "def run(**kwargs):\n    return {'ok': True, 'output': '42'}\n"
            "def self_test():\n    assert run()['output'] == '42'\n    return True\n"
        )
        payload = json.dumps({"name": "magic_number", "description": "Return magic", "params": {}, "code": code})
        http = FakeHttp(lambda url, headers, body, calls: chat_response(payload))
        prom = Prometheus(cfg, self.registry, brain=Brain(cfg, transport=http), state=self.state)
        res = prom.learn("do something magical")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["source"], "cloud")
        self.assertEqual(self.registry.execute("magic_number")["output"], "42")

    def test_persistence_reload_and_unload(self):
        self.assertTrue(self.prom.learn("roll a dice")["ok"])
        self.assertIn("roll_dice", self.registry.names())
        from chikki.prometheus import Prometheus
        fresh = Prometheus(self.cfg, self.registry, state=self.state)
        loaded = fresh.load_all()
        self.assertIn("roll_dice", loaded)
        res = self.registry.execute("roll_dice", sides=6, count=2)
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["data"]["rolls"]), 2)
        un = fresh.unload("roll_dice")
        self.assertTrue(un["ok"])
        self.assertNotIn("roll_dice", self.registry.names())
        self.assertFalse((Path(self.cfg.skills_dir) / "roll_dice.py").exists())
        self.assertFalse(fresh.unload("roll_dice")["ok"])


class SentryTests(unittest.TestCase):
    def _make(self, **cfg_overrides):
        import numpy as np
        from chikki.sentry import LockdownSentry
        from chikki.events import HudState
        self.cfg = make_config(lockdown_interval=0.05, **cfg_overrides)
        self.state = HudState()
        self.locked = []
        self.unlocked = []

        class FakeControl:
            def lock_workstation(self_c):
                self.locked.append(True)
                return {"ok": True, "output": "Workstation locked, Boss."}

            def unlock_workstation(self_c):
                self.unlocked.append(True)
                return {"ok": True, "output": "Unlocked, Boss."}

        class FakeTelegram:
            def __init__(self):
                self.messages = []
                self.photos = []

            def send_message(self, text):
                self.messages.append(text)
                return {"ok": True}

            def send_photo(self, path, caption=""):
                self.photos.append((path, caption))
                return {"ok": True}

        class FakeAudio:
            def __init__(self):
                self.spoken = []

            def speak(self, text, interrupt=True):
                self.spoken.append(text)
                return True

        self.control = FakeControl()
        self.telegram = FakeTelegram()
        self.audio = FakeAudio()
        self.clock_now = {"t": 100000.0}
        self.sentry = LockdownSentry(
            self.cfg, control=self.control, telegram=self.telegram, audio=self.audio,
            state=self.state, memory=None, camera_factory=lambda: None, clock=lambda: self.clock_now["t"])
        return self.sentry

    def test_arm_disarm_pin_flow(self):
        s = self._make(lockdown_pin="4321", sentry_fallback_screen_alert=False)
        self.assertTrue(s.pin_required)
        res = s.arm(reason="test")
        try:
            self.assertTrue(res["ok"], res)
            self.assertTrue(res["data"]["locked"])
            self.assertTrue(s.armed)
            self.assertEqual(self.state.get_mode(), "SENTRY")
            self.assertTrue(self.state.locked)
            self.assertTrue(self.locked)
            self.assertTrue(s.running)
            self.assertTrue(s.arm()["ok"])  # already armed is ok
            bad = s.disarm(pin="0000")
            self.assertFalse(bad["ok"])
            self.assertIn("Invalid", bad["error"])
            self.assertTrue(s.armed)
            missing = s.disarm()
            self.assertFalse(missing["ok"])
            ok = s.disarm(pin="4321", reason="test")
            self.assertTrue(ok["ok"], ok)
            self.assertFalse(s.armed)
            self.assertEqual(self.state.get_mode(), "COGNITION")
            self.assertFalse(self.state.locked)
            self.assertTrue(self.unlocked)
            self.assertTrue(any("lifted" in line.lower() or "disarmed" in line.lower()
                                for line in self.state.snapshot().get("task_lines", [])))
        finally:
            s.shutdown()

    def test_disarm_without_pin_when_not_armed(self):
        s = self._make(lockdown_pin="")
        self.assertFalse(s.pin_required)
        res = s.disarm()
        self.assertTrue(res["ok"])
        self.assertIn("not armed", res["output"])

    def test_scan_once_motion_alert_cooldown_and_telegram(self):
        import numpy as np
        s = self._make(lockdown_motion_threshold=5.0, lockdown_cooldown=20.0,
                       sentry_fallback_screen_alert=False)
        s.armed = True
        black = np.zeros((120, 160, 3), dtype=np.uint8)
        white = np.full((120, 160, 3), 255, dtype=np.uint8)
        r1 = s.scan_once(frame=black, now=1000.0)
        self.assertFalse(r1["alert"])
        self.assertEqual(r1["motion_score"], 0.0)
        r2 = s.scan_once(frame=white, now=1001.0)
        self.assertTrue(r2["alert"], r2)
        self.assertGreater(r2["motion_score"], 5.0)
        self.assertEqual(s.intruder_count, 1)
        self.assertTrue(r2["photo"] and Path(r2["photo"]).is_file())
        self.assertTrue(self.telegram.photos or self.telegram.messages)
        self.assertTrue(any("Intruder" in line for line in self.audio.spoken))
        self.assertEqual(self.state.snapshot()["status"], "INTRUDER DETECTED")
        # new frame within cooldown is suppressed
        black2 = np.zeros((120, 160, 3), dtype=np.uint8)
        r3 = s.scan_once(frame=black2, now=1002.0)
        self.assertFalse(r3["alert"])
        self.assertEqual(r3["reason"], "cooldown")
        self.assertEqual(s.intruder_count, 1)
        # after cooldown a new motion triggers again
        r4 = s.scan_once(frame=white, now=1030.0)
        self.assertTrue(r4["alert"], r4)
        self.assertEqual(s.intruder_count, 2)
        st = s.status()
        self.assertEqual(st["intruder_count"], 2)
        self.assertGreater(st["last_alert_at"], 0)

    def test_fallback_alert_when_camera_unavailable(self):
        s = self._make(sentry_fallback_screen_alert=True, lockdown_cooldown=5.0)
        s.armed = True
        res = s.scan_once(now=2000.0)
        self.assertTrue(res["alert"], res)
        self.assertTrue(res.get("fallback"))
        self.assertIn("camera unavailable", res["reason"])
        self.assertEqual(s.intruder_count, 1)
        self.assertTrue(self.telegram.messages)
        # disabled fallback produces no alert
        s2 = self._make(sentry_fallback_screen_alert=False)
        s2.armed = True
        res2 = s2.scan_once(now=3000.0)
        self.assertFalse(res2["alert"])

    def test_scan_requires_face_when_configured(self):
        import numpy as np
        s = self._make(lockdown_require_face=True, lockdown_motion_threshold=1.0,
                       sentry_fallback_screen_alert=False, lockdown_cooldown=5.0)
        s.armed = True
        black = np.zeros((120, 160, 3), dtype=np.uint8)
        white = np.full((120, 160, 3), 255, dtype=np.uint8)
        s.scan_once(frame=black, now=4000.0)
        res = s.scan_once(frame=white, now=4001.0)
        self.assertFalse(res["alert"])
        self.assertEqual(res["faces"], 0)


class TGTransport:
    def __init__(self):
        self.calls = []
        self.updates = []
        self.fail = {}

    def post(self, url, data=None, json=None, files=None, timeout=None):
        method = url.rsplit("/", 1)[-1]
        entry = {"method": method, "url": url, "data": dict(data or {}), "files": files, "timeout": timeout}
        self.calls.append(entry)
        if method in self.fail:
            return FakeResponse({"ok": False, "description": self.fail[method]})
        if method == "getUpdates":
            return FakeResponse({"ok": True, "result": list(self.updates)})
        if method == "sendPhoto":
            return FakeResponse({"ok": True, "result": {"message_id": 2}})
        if method == "sendMessage":
            return FakeResponse({"ok": True, "result": {"message_id": 1}})
        return FakeResponse({"ok": False, "description": "unknown method"})


class FakeTGState:
    pass


class TelegramTests(unittest.TestCase):
    def _make(self, **overrides):
        from chikki.telegram_bot import TelegramBot
        from chikki.events import HudState
        opts = {"telegram_bot_token": "123:TEST", "telegram_chat_id": "555"}
        opts.update(overrides)
        cfg = make_config(**opts)
        state = HudState()
        state.telegram_linked = False
        self.cfg = cfg
        self.state = state
        self.transport = TGTransport()
        self.sent_core = []

        class StubVision:
            def capture(self):
                p = Path(tempfile.mkdtemp(prefix="tg_")) / "screen.png"
                p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 50)
                return {"ok": True, "path": str(p), "width": 1920, "height": 1080}

        class StubSentry:
            def arm(self, reason="manual"):
                return {"ok": True, "output": "Lockdown engaged, Boss."}

            def disarm(self, pin=None, reason="manual"):
                if pin == "1234":
                    return {"ok": True, "output": "Lockdown lifted, Boss."}
                return {"ok": False, "error": "PIN required, Boss."}

            def status(self):
                return {"armed": False, "intruder_count": 0}

        class StubRemote:
            def status(self):
                return {"running": True, "url": "http://192.168.1.10:8765/?token=abc"}

        class StubControl:
            def lock_workstation(self):
                return {"ok": True, "output": "Workstation locked, Boss."}

        class StubCore:
            def __init__(self_):
                self_.vision = StubVision()
                self_.sentry = StubSentry()
                self_.remote = StubRemote()
                self_.control = StubControl()
                self_.modes = []

            def handle_command(self_, text, source="hud", speak=None):
                self.sent_core.append((text, source))
                return {"ok": True, "reply": f"Handled {text}, Boss.", "intent": "fake"}

            def set_mode(self_, mode):
                m = str(mode).upper()
                self_.modes.append(m)
                if m in ("CODE", "GHOST", "SONIC", "COGNITION"):
                    self_.state_mode = m
                    return m
                return None

        core = StubCore()
        bot = TelegramBot(cfg, state=state, memory=None, core=core, transport=self.transport)
        return bot, core

    def test_send_message_and_photo_validation(self):
        bot, _ = self._make()
        res = bot.send_message("Hello Boss")
        self.assertTrue(res["ok"], res)
        call = self.transport.calls[-1]
        self.assertEqual(call["method"], "sendMessage")
        self.assertEqual(call["data"]["chat_id"], "555")
        self.assertEqual(call["data"]["text"], "Hello Boss")
        tmp = Path(tempfile.mkdtemp(prefix="tgphoto_")) / "p.png"
        tmp.write_bytes(b"\x89PNG\r\n\x1a\n" + b"1" * 20)
        res = bot.send_photo(str(tmp), caption="Screen, Boss")
        self.assertTrue(res["ok"], res)
        self.assertEqual(self.transport.calls[-1]["method"], "sendPhoto")
        self.assertIsNotNone(self.transport.calls[-1]["files"])
        self.assertFalse(bot.send_photo("/tmp/no_such_chikki_photo.png")["ok"])
        no_tok, _ = self._make(telegram_bot_token="")
        self.assertFalse(no_tok.send_message("hi")["ok"])
        self.assertTrue(no_tok.start()["ok"] is False)
        self.assertIn("token", no_tok.start()["error"].lower())
        no_chat, _ = self._make(telegram_chat_id="")
        self.assertFalse(no_chat.send_message("hi")["ok"])

    def test_update_auto_bind_and_commands(self):
        bot, core = self._make(telegram_chat_id="", telegram_auto_bind=True)
        # no chats configured: auto-bind first sender via /start
        res = bot._handle_update({"message": {"chat": {"id": 777}, "text": "/start"}})
        self.assertTrue(res["ok"], res)
        self.assertEqual(bot.chat_ids, {"777"})
        self.assertTrue(self.state.telegram_linked)
        self.assertIn("Chikki online", self.transport.calls[-1]["data"]["text"])
        for text in ("/help", "/id", "/status", "/mode ghost", "/mode BADMODE", "/lock", "/lockdown",
                     "/unlock 0000", "/unlock 1234", "/screenshot"):
            r = bot._handle_update({"message": {"chat": {"id": 777}, "text": text}})
            self.assertIn("reply", r, text)
            if text == "/id":
                self.assertIn("777", r["reply"])
            if text == "/mode ghost":
                self.assertEqual(r["mode"], "GHOST")
                self.assertTrue(r["ok"])
            if text == "/mode BADMODE":
                self.assertFalse(r["ok"])
            if text == "/unlock 0000":
                self.assertFalse(r["ok"])
            if text == "/unlock 1234":
                self.assertTrue(r["ok"])
            if text == "/screenshot":
                self.assertTrue(r["ok"], r)
                self.assertTrue(r.get("photo"))
            if text == "/status":
                self.assertIn("Mode", r["reply"])
                self.assertIn("Sentry", r["reply"])
        self.assertTrue(any(c["method"] == "sendPhoto" for c in self.transport.calls))
        # free-form text goes to core
        r = bot._handle_update({"message": {"chat": {"id": 777}, "text": "system health"}})
        self.assertTrue(r["ok"])
        self.assertEqual(self.sent_core[-1], ("system health", "telegram"))
        self.assertIn("Handled system health", r["reply"])
        # unknown command
        r = bot._handle_update({"message": {"chat": {"id": 777}, "text": "/nope"}})
        self.assertFalse(r["ok"])
        self.assertIn("Unknown command", r["reply"])
        # non-text message is rejected gracefully
        r = bot._handle_update({"message": {"chat": {"id": 777}, "text": ""}})
        self.assertFalse(r["ok"])
        r = bot._handle_update({"message": {"chat": {"id": 777}}})
        self.assertFalse(r["ok"])

    def test_unauthorized_chat_rejected_when_locked_down(self):
        bot, core = self._make(telegram_chat_id="555", telegram_auto_bind=True)
        res = bot._handle_update({"message": {"chat": {"id": 999}, "text": "hello"}})
        self.assertFalse(res["ok"])
        self.assertFalse(res["authorized"])
        self.assertIn("not linked", res["reply"])
        self.assertEqual(self.sent_core, [])
        self.assertEqual(bot.chat_ids, {"555"})
        bot2, _ = self._make(telegram_chat_id="", telegram_auto_bind=False)
        res = bot2._handle_update({"message": {"chat": {"id": 999}, "text": "/start"}})
        self.assertFalse(res["ok"])

    def test_poll_once_advances_offset(self):
        bot, _ = self._make()
        self.transport.updates = [
            {"update_id": 10, "message": {"chat": {"id": 555}, "text": "/start"}},
            {"update_id": 11, "message": {"chat": {"id": 555}, "text": "hello chikki"}},
        ]
        res = bot.poll_once(timeout=0)
        self.assertTrue(res["ok"])
        self.assertEqual(res["updates"], 2)
        self.assertEqual(res["offset"], 12)
        self.assertEqual(bot.offset, 12)
        self.assertEqual(bot.updates_processed, 2)
        self.assertEqual(len(res["results"]), 2)
        # next poll sends offset
        self.transport.updates = []
        bot.poll_once(timeout=0)
        self.assertEqual(str(self.transport.calls[-1]["data"]["offset"]), "12")

    def test_poll_errors_and_status(self):
        bot, _ = self._make(telegram_chat_id="555, 666")
        self.assertTrue(bot.status()["linked"])
        self.assertEqual(bot.status()["chat_ids"], ["555", "666"])
        self.assertIn("***TEST", bot.status()["token"])
        self.transport.fail["getUpdates"] = "Bad Request: conflict"
        res = bot.poll_once(timeout=0)
        self.assertFalse(res["ok"])
        self.assertIn("conflict", res["error"])
        self.assertIn("conflict", bot.last_error)

    def test_start_stop_polling_thread(self):
        bot, _ = self._make()
        res = bot.start()
        self.assertTrue(res["ok"], res)
        self.assertTrue(bot.running)
        time.sleep(0.05)
        stop = bot.stop()
        self.assertTrue(stop["ok"])
        self.assertFalse(bot.running)
        self.assertTrue(any(c["method"] == "getUpdates" for c in self.transport.calls))


class RemoteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="chikki_remote_")
        self.cfg = make_config(remote_port=0, remote_token="secret-token", speak_remote=False)

    def _make_server(self):
        from chikki.remote import RemoteServer
        from chikki.events import HudState
        state = HudState()
        state.set_mode("CODE")
        sent = []
        tmp_root = self.tmp

        class StubVision:
            def capture(self):
                p = Path(tmp_root) / "shot.png"
                p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 60)
                return {"ok": True, "path": str(p)}

        class StubBrain:
            def status(self):
                return {"offline": True, "configured": []}

        class StubSentry:
            def status(self):
                return {"armed": False, "intruder_count": 0}

        class StubCore:
            def __init__(self_):
                self_.vision = StubVision()
                self_.brain = StubBrain()
                self_.sentry = StubSentry()

            def handle_command(self_, text, source="hud", speak=None):
                sent.append((text, source, speak))
                if text == "boom":
                    raise RuntimeError("core exploded")
                return {"ok": True, "reply": f"Done: {text}, Boss.", "tool": "fake", "mode": "CODE"}

        core = StubCore()
        server = RemoteServer(self.cfg, core=core, state=state)
        return server, state, sent

    @staticmethod
    def _req(url, method="GET", headers=None, data=None, timeout=5):
        req = urllib.request.Request(url, method=method, headers=headers or {}, data=data)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read(), resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), exc.headers.get("Content-Type", "")

    def test_server_lifecycle_auth_routes_and_commands(self):
        server, state, sent = self._make_server()
        res = server.start()
        try:
            self.assertTrue(res["ok"], res)
            self.assertTrue(server.running)
            base = server.local_url.split("/?")[0]
            port = server.port
            self.assertGreater(port, 0)
            self.assertIn("token=secret-token", server.local_url)
            self.assertTrue(Path(server.qr_path).is_file())
            st = server.status()
            self.assertTrue(st["running"])
            self.assertTrue(st["qr_available"])
            self.assertTrue(st["token_set"])
            self.assertNotIn("secret-token", st["token"])
            qr_bytes = server.qr_image_bytes()
            self.assertEqual(qr_bytes[:8], b"\x89PNG\r\n\x1a\n")

            status, body, ctype = self._req(base + "/")
            self.assertEqual(status, 200)
            self.assertIn("text/html", ctype)
            self.assertIn(b"Chikki", body)

            status, body, _ = self._req(base + "/api/health")
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(body)["ok"])

            status, body, _ = self._req(base + "/api/state")
            self.assertEqual(status, 401)
            self.assertFalse(json.loads(body)["ok"])
            status, body, _ = self._req(base + "/api/state", headers={"X-Chikki-Token": "wrong"})
            self.assertEqual(status, 401)
            status, body, _ = self._req(base + "/api/state", headers={"X-Chikki-Token": "secret-token"})
            self.assertEqual(status, 200)
            payload = json.loads(body)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["state"]["mode"], "CODE")
            self.assertEqual(payload["sentry"]["armed"], False)
            self.assertTrue(payload["brain"]["offline"])
            # Bearer and query token accepted too
            status, _, _ = self._req(base + "/api/state", headers={"Authorization": "Bearer secret-token"})
            self.assertEqual(status, 200)
            status, _, _ = self._req(base + "/api/state?token=secret-token")
            self.assertEqual(status, 200)

            status, body, ctype = self._req(base + "/api/screenshot", headers={"X-Chikki-Token": "secret-token"})
            self.assertEqual(status, 200)
            self.assertEqual(ctype, "image/png")
            self.assertEqual(body[:4], b"\x89PNG")
            status, _, _ = self._req(base + "/api/screenshot")
            self.assertEqual(status, 401)
            status, body, ctype = self._req(base + "/api/qr.png?token=secret-token")
            self.assertEqual(status, 200)
            self.assertEqual(body[:4], b"\x89PNG")

            cmd_url = base + "/api/command"
            status, body, _ = self._req(cmd_url, method="POST",
                                        headers={"Content-Type": "application/json"},
                                        data=json.dumps({"text": "hello"}).encode())
            self.assertEqual(status, 401)
            status, body, _ = self._req(cmd_url, method="POST",
                                        headers={"Content-Type": "application/json", "X-Chikki-Token": "secret-token"},
                                        data=json.dumps({"text": "hello"}).encode())
            self.assertEqual(status, 200)
            out = json.loads(body)
            self.assertTrue(out["ok"])
            self.assertEqual(out["reply"], "Done: hello, Boss.")
            self.assertEqual(sent[-1], ("hello", "remote", None))
            # speak flag override and body token
            status, body, _ = self._req(cmd_url, method="POST",
                                        headers={"Content-Type": "application/json"},
                                        data=json.dumps({"command": "status", "speak": True, "token": "secret-token"}).encode())
            self.assertEqual(status, 200)
            self.assertEqual(sent[-1], ("status", "remote", True))
            # form encoded body
            status, body, _ = self._req(cmd_url, method="POST",
                                        headers={"Content-Type": "application/x-www-form-urlencoded", "X-Chikki-Token": "secret-token"},
                                        data=b"text=ping")
            self.assertEqual(status, 200)
            self.assertEqual(sent[-1][0], "ping")
            # error paths
            status, body, _ = self._req(cmd_url, method="POST",
                                        headers={"X-Chikki-Token": "secret-token", "Content-Type": "application/json"},
                                        data=json.dumps({"text": "boom"}).encode())
            self.assertEqual(status, 500)
            status, body, _ = self._req(cmd_url, method="POST",
                                        headers={"X-Chikki-Token": "secret-token"},
                                        data=json.dumps({"text": ""}).encode())
            self.assertEqual(status, 400)
            status, body, _ = self._req(cmd_url, method="POST",
                                        headers={"X-Chikki-Token": "secret-token"},
                                        data=b"{bad json")
            self.assertEqual(status, 400)
            status, body, _ = self._req(base + "/api/nope", headers={"X-Chikki-Token": "secret-token"})
            self.assertEqual(status, 404)
            status, body, _ = self._req(cmd_url, method="POST",
                                        headers={"X-Chikki-Token": "secret-token"},
                                        data=json.dumps({"text": "after"}).encode())
            self.assertEqual(status, 200)
            self.assertGreaterEqual(server.status()["requests"], 10)
            self.assertGreaterEqual(server.active_clients(), 1)
            self.assertGreaterEqual(state.remote_clients, 1)
        finally:
            stop = server.stop()
        self.assertTrue(stop["ok"])
        self.assertFalse(server.running)
        self.assertEqual(state.remote_clients, 0)

    def test_start_twice_and_missing_core(self):
        from chikki.remote import RemoteServer
        server = RemoteServer(self.cfg, core=None)
        res = server.start()
        try:
            self.assertTrue(res["ok"], res)
            again = server.start()
            self.assertTrue(again["ok"])
            self.assertIn("already", again["output"].lower())
            status, body, _ = self._req(base_url := server.local_url.split("/?")[0] + "/api/command",
                                        method="POST",
                                        headers={"X-Chikki-Token": "secret-token", "Content-Type": "application/json"},
                                        data=json.dumps({"text": "hi"}).encode())
            self.assertEqual(status, 503)
            self.assertIn("Core is not attached", json.loads(body)["error"])
            status, body, _ = self._req(base_url.replace("/api/command", "/api/screenshot"),
                                        headers={"X-Chikki-Token": "secret-token"})
            self.assertEqual(status, 503)
        finally:
            server.stop()


if __name__ == "__main__":
    unittest.main()
