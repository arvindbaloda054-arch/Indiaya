import os
import socket
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.helpers import make_config


class StubDriver:
    def __init__(self):
        self.calls = []
        self.fail = False

    def _rec(self, *args, **kwargs):
        self.calls.append(args if not kwargs else args + (dict(kwargs),))
        if self.fail:
            raise RuntimeError("driver exploded")
        return {"ok": True, "output": "done", "error": ""}

    def __getattr__(self, name):
        def fn(*args, **kwargs):
            return self._rec(name, *args, **kwargs)
        return fn


class ControlTests(unittest.TestCase):
    def setUp(self):
        from chikki.control import WorkstationControl
        from chikki.events import HudState
        self.cfg = make_config()
        self.state = HudState()
        self.ctrl = WorkstationControl(self.cfg, state=self.state)
        self.driver = StubDriver()
        self.ctrl.driver = self.driver
        self.tmp = tempfile.mkdtemp(prefix="chikki_ctrl_")

    def test_driver_wrappers(self):
        c = self.ctrl
        self.assertTrue(c.mouse_move("10", "20")["ok"])
        self.assertEqual(self.driver.calls[-1], ("move", 10, 20))
        self.assertTrue(c.mouse_click(5, 6)["ok"])
        self.assertEqual(self.driver.calls[-1], ("click", 5, 6, {"button": "left", "clicks": 1}))
        c.mouse_double_click(1, 2)
        self.assertEqual(self.driver.calls[-1], ("click", 1, 2, {"button": "left", "clicks": 2}))
        c.mouse_right_click(1, 2)
        self.assertEqual(self.driver.calls[-1], ("click", 1, 2, {"button": "right", "clicks": 1}))
        c.mouse_scroll(-3)
        self.assertEqual(self.driver.calls[-1], ("scroll", -3))
        c.mouse_drag(1, 2, 3, 4)
        self.assertEqual(self.driver.calls[-1], ("drag", 1, 2, 3, 4))
        self.assertTrue(c.keyboard_type("hello")["ok"])
        self.assertEqual(self.driver.calls[-1], ("type_text", "hello"))
        c.keyboard_press("enter")
        self.assertEqual(self.driver.calls[-1], ("press", "enter"))
        c.keyboard_hotkey("ctrl + shift + esc")
        self.assertEqual(self.driver.calls[-1], ("hotkey", ["ctrl", "shift", "esc"]))
        c.media_key("playpause")
        self.assertEqual(self.driver.calls[-1], ("media", 0xB3))
        self.assertFalse(c.media_key("bogus")["ok"])
        c.clipboard_set("abc")
        self.assertEqual(self.driver.calls[-1], ("clipboard_set", "abc"))
        c.clipboard_get()
        self.assertEqual(self.driver.calls[-1][0], "clipboard_get")
        c._init_driver = None
        self.ctrl.driver = None
        res = c.mouse_move(1, 1)
        self.assertFalse(res["ok"])
        self.assertIn("input driver", res["error"].lower())
        self.driver.fail = True
        c.driver = self.driver
        res = c.keyboard_type("x")
        self.assertFalse(res["ok"])
        self.assertIn("driver exploded", res["error"])

    def test_file_operations(self):
        c = self.ctrl
        root = Path(self.tmp) / "work"
        c.file_mkdir(str(root))
        f1 = root / "notes.txt"
        res = c.file_write(str(f1), "hello chikki\nsecond line\n")
        self.assertTrue(res["ok"], res)
        self.assertTrue(f1.is_file())
        res = c.file_read(str(f1))
        self.assertTrue(res["ok"])
        self.assertIn("hello chikki", res["output"])
        res = c.file_list(str(root), show_hidden=True)
        self.assertTrue(res["ok"])
        self.assertIn("notes.txt", res["output"])
        binfile = root / "bin.dat"
        binfile.write_bytes(b"\x00\x01\x02binary")
        self.assertFalse(c.file_read(str(binfile))["ok"])
        res = c.file_search("*.txt", root=str(root))
        self.assertTrue(res["ok"])
        self.assertIn("notes.txt", res["output"])
        copied = root / "copy.txt"
        self.assertTrue(c.file_copy(str(f1), str(copied))["ok"])
        self.assertTrue(copied.is_file())
        moved = root / "moved.txt"
        self.assertTrue(c.file_move(str(copied), str(moved))["ok"])
        self.assertFalse(copied.exists())
        info = c.file_info(str(moved))
        self.assertTrue(info["ok"])
        self.assertFalse(info["data"]["dir"])
        arc = c.file_zip(str(moved))
        self.assertTrue(arc["ok"])
        self.assertTrue((root / "moved.txt.zip").is_file())
        res = c.file_delete(str(moved))
        self.assertTrue(res["ok"])
        self.assertFalse(moved.exists())
        self.assertTrue(any(self.cfg.trash_dir.iterdir()))
        res = c.file_delete(str(moved))
        self.assertFalse(res["ok"])
        self.assertFalse(c.file_delete("/")["ok"])
        self.assertFalse(c.file_move("/", str(root / "x"))["ok"])
        self.assertFalse(c.file_list(str(root / "nope"))["ok"])
        self.assertFalse(c.file_info(str(root / "nope"))["ok"])

    def test_system_and_health(self):
        c = self.ctrl
        res = c.system_health()
        self.assertTrue(res["ok"], res)
        for key in ("cpu", "memory", "disk"):
            self.assertIn(key, res["data"])
        self.assertTrue(c.cpu_usage()["ok"])
        self.assertTrue(c.memory_usage()["ok"])
        self.assertTrue(c.disk_usage("/")["ok"])
        self.assertIsInstance(c.battery_status(), dict)
        res = c.processes_list(limit=3)
        self.assertTrue(res["ok"])
        self.assertLessEqual(len(res["data"]), 3)
        self.assertFalse(c.kill_process()["ok"])
        self.assertFalse(c.kill_process(pid=os.getpid())["ok"])
        self.assertFalse(c.kill_process(pid=99999999)["ok"])

    def test_port_scan_detects_open_port(self):
        c = self.ctrl
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        try:
            res = c.port_scan(host="127.0.0.1", ports=[port])
            self.assertTrue(res["ok"])
            self.assertIn(port, res["data"]["open"])
            self.assertFalse(c.port_scan(host="127.0.0.1", ports="not-a-port")["ok"])
        finally:
            srv.close()

    def test_window_and_driver_errors(self):
        class BoomDriver(StubDriver):
            def move(self, *a):
                raise RuntimeError("bad move")
        self.ctrl.driver = BoomDriver()
        self.assertFalse(self.ctrl.mouse_move(1, 2)["ok"])
        res = self.ctrl.window_list()
        self.assertIsInstance(res, (list, dict))
        res = self.ctrl.active_window()
        self.assertIsInstance(res, (str, dict))


class VisionTests(unittest.TestCase):
    def setUp(self):
        from chikki.vision import ScreenVision
        from chikki.brain import Brain
        from chikki.events import HudState
        self.cfg = make_config(offline_mode=True)
        self.state = HudState()
        self.brain = Brain(self.cfg)
        self.vision = ScreenVision(self.cfg, state=self.state, control=None, brain=self.brain)

    def test_analyze_image_file_heuristic_offline(self):
        from PIL import Image
        tmp = tempfile.mkdtemp(prefix="chikki_vis_")
        path = os.path.join(tmp, "shot.png")
        img = Image.new("RGB", (320, 200), (10, 20, 30))
        img.save(path)
        res = self.vision.analyze(prompt="what is this", image_path=path, window="VS Code")
        self.assertTrue(res["ok"], res)
        self.assertIn("Boss", res["output"])
        self.assertIn("VS Code", res["output"])
        self.assertEqual(res["data"]["provider"], "heuristic")
        self.assertIn("Offline visual analysis", res["output"])
        self.assertEqual(self.state.context_text, "SCREEN ANALYSIS")

    def test_analyze_missing_image(self):
        res = self.vision.analyze(image_path="/tmp/definitely_missing_chikki.png", window="")
        self.assertFalse(res["ok"])
        self.assertIn("Boss", res["output"])

    def test_capture_is_graceful_or_produces_png(self):
        res = self.vision.capture()
        self.assertIn("ok", res)
        if res["ok"]:
            p = Path(res["path"])
            self.assertTrue(p.is_file())
            self.assertEqual(p.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
            self.assertGreater(res["width"], 0)
            self.assertGreater(res["height"], 0)
            self.assertEqual(self.vision.last_capture_path, str(p))
        else:
            self.assertTrue(res["error"])

    def test_error_scan_and_ocr_smoke(self):
        from PIL import Image
        from chikki.vision import scan_errors, analyze_image_stats
        text = "Traceback (most recent call last):\nModuleNotFoundError: No module named 'foo'\n"
        errors = scan_errors(text)
        self.assertTrue(errors)
        img = Image.new("RGB", (100, 100), (100, 100, 100))
        stats = analyze_image_stats(img)
        self.assertIsInstance(stats, dict)
        self.assertIn("description", stats)
        self.assertIsInstance(self.vision.ocr(img), str)


class GestureTests(unittest.TestCase):
    def test_interpreter_wake_lock_volume_swipes(self):
        from chikki.gestures import GestureInterpreter, HandSample
        gi = GestureInterpreter()
        palm = HandSample(fingers=5, cx=0.5, cy=0.5, present=True)
        self.assertEqual(gi.feed(palm, now=0.0), [])
        self.assertEqual(gi.feed(palm, now=1.5), ["wake"])
        self.assertEqual(gi.feed(palm, now=2.0), [])
        self.assertEqual(gi.feed(None, now=2.1), [])

        fist = HandSample(fingers=0, cx=0.5, cy=0.5, present=True)
        self.assertEqual(gi.feed(fist, now=10.0), [])
        self.assertEqual(gi.feed(fist, now=11.7), ["lock"])

        two = HandSample(fingers=2, cx=0.5, cy=0.6, present=True)
        self.assertEqual(gi.feed(two, now=20.0), [])
        up = HandSample(fingers=2, cx=0.5, cy=0.50, present=True)
        self.assertEqual(gi.feed(up, now=20.3), ["volume_up"])
        down = HandSample(fingers=2, cx=0.5, cy=0.62, present=True)
        self.assertEqual(gi.feed(down, now=20.7), ["volume_down"])

        gi.reset()
        a = HandSample(fingers=1, cx=0.25, cy=0.5, present=True)
        b = HandSample(fingers=1, cx=0.60, cy=0.5, present=True)
        self.assertEqual(gi.feed(a, now=30.0), [])
        self.assertEqual(gi.feed(b, now=30.2), ["next"])
        c = HandSample(fingers=1, cx=0.75, cy=0.5, present=True)
        d = HandSample(fingers=1, cx=0.40, cy=0.5, present=True)
        gi.feed(c, now=31.5)
        self.assertEqual(gi.feed(d, now=31.7), ["prev"])

    def test_controller_start_failure_and_dispatch(self):
        from chikki.gestures import GestureController
        cfg = make_config()
        events = []

        class FakeCore:
            def on_gesture(self, ev):
                events.append(ev)
                return {"ok": True}

        gc = GestureController(cfg, core=FakeCore(), camera_factory=lambda idx: None)
        res = gc.start()
        self.assertFalse(res["ok"])
        self.assertFalse(gc.active)
        self.assertIn("error", gc.status())
        gc._dispatch("wake")
        self.assertEqual(events, ["wake"])
        self.assertEqual(gc.stop()["ok"], True)


class WatchdogTests(unittest.TestCase):
    def test_classify_contexts(self):
        from chikki.watchdog import ContextWatchdog
        ctx, conf, matched = ContextWatchdog.classify(["Code.exe", "chrome.exe", "explorer.exe"])
        self.assertIn(ctx, ("coding", "browsing", "study", "IDLE"))
        ctx, conf, matched = ContextWatchdog.classify(["Cyberpunk2077.exe", "steam.exe"])
        self.assertEqual(ctx, "gaming")
        self.assertTrue(matched)
        self.assertGreater(conf, 0.5)
        self.assertEqual(ContextWatchdog.classify(["somethingunknown.exe"])[0], "IDLE")
        # name-only classifier is deterministic
        self.assertEqual(ContextWatchdog.classify([])[0], "IDLE")

    def test_tick_context_change_and_optimizer(self):
        from chikki.events import HudState
        from chikki.watchdog import ContextWatchdog
        cfg = make_config(watchdog_enabled=True, watchdog_interval=5.0, fatigue_minutes=50)
        state = HudState()
        events = []
        opt_calls = []
        procs = {"names": ["Code.exe", "python.exe"]}

        def optimizer(ctx, matched):
            opt_calls.append((ctx, matched))
            return {"context": ctx, "actions": ["tuned"], "matched": matched}

        wd = ContextWatchdog(cfg, state=state, on_event=lambda k, p: events.append((k, p)),
                             process_provider=lambda: procs["names"], clock=lambda: 1000.0,
                             idle_provider=lambda: 0.0, optimizer=optimizer)
        res = wd.tick()
        self.assertEqual(res["context"], "coding")
        self.assertTrue(res["changed"])
        self.assertTrue(any(k == "context" for k, _ in events))
        self.assertIn("APP", state.context_text)
        wd.tick()
        self.assertFalse(wd.last_result["changed"])
        procs["names"] = ["Cyberpunk2077.exe"]
        res = wd.tick()
        self.assertEqual(res["context"], "gaming")
        self.assertTrue(any(k == "optimize" for k, _ in events))
        self.assertEqual(len(opt_calls), 1)
        self.assertEqual(wd.status()["context"], "gaming")

    def test_tick_fatigue_event(self):
        from chikki.watchdog import ContextWatchdog
        cfg = make_config(watchdog_enabled=True, watchdog_interval=1000.0, fatigue_minutes=1)
        now = {"t": 1000.0}
        events = []
        wd = ContextWatchdog(cfg, on_event=lambda k, p: events.append((k, p)),
                             process_provider=lambda: [], clock=lambda: now["t"],
                             idle_provider=lambda: 0.0)
        wd.tick()
        now["t"] += 61.0
        res = wd.tick()
        self.assertIn("fatigue", [k for k, _ in events])
        self.assertGreater(res["active_seconds"], 0.0)
        # long idle resets active timer
        now["t"] += 62.0
        wd.idle_provider = lambda: 400.0
        wd.tick()
        self.assertEqual(wd.active_seconds, 0.0)

    def test_start_stop_lifecycle(self):
        from chikki.watchdog import ContextWatchdog
        cfg = make_config(watchdog_enabled=False, watchdog_interval=0.5)
        wd = ContextWatchdog(cfg, process_provider=lambda: [], idle_provider=lambda: 0.0)
        self.assertFalse(wd.running)
        self.assertTrue(wd.start())
        self.assertTrue(wd.running)
        time.sleep(0.05)
        wd.stop()
        self.assertFalse(wd.running)
        self.assertFalse(wd.set_enabled(True) is False)


class PhoneTests(unittest.TestCase):
    def setUp(self):
        from chikki.phone import PhoneBridge
        self.tmp = tempfile.mkdtemp(prefix="chikki_phone_")
        fake_adb = Path(self.tmp) / "adb"
        fake_adb.write_text("#!/bin/sh\n")
        self.cfg = make_config(adb_path=str(fake_adb))
        self.calls = []

    def _bridge(self, rc=0, out=b"", err=b""):
        from chikki.phone import PhoneBridge

        def runner(cmd, timeout=25):
            self.calls.append((cmd, timeout))
            return SimpleNamespace(returncode=rc, stdout=out, stderr=err)

        return PhoneBridge(self.cfg, runner=runner)

    def test_devices_and_errors(self):
        b = self._bridge(out=b"List of devices attached\nABC123\tdevice product:test\n")
        res = b.devices()
        self.assertTrue(res["ok"])
        self.assertEqual(res["data"][0]["serial"], "ABC123")
        b2 = self._bridge(out=b"List of devices attached\n")
        res = b2.devices()
        self.assertTrue(res["ok"])
        self.assertEqual(res["data"], [])
        b3 = self._bridge(out=b"List of devices attached\nXYZ\tunauthorized\n")
        # unauthorized is surfaced as device detail, not an error
        self.assertTrue(b3.devices()["ok"])
        self.assertTrue(b.status()["available"])

    def test_missing_adb_reports_helpfully(self):
        from chikki.phone import PhoneBridge
        b = PhoneBridge(make_config(adb_path="/nonexistent/adb", phone_default_host=""))
        with mock.patch.object(b, "adb_path", return_value=None):
            res = b.devices()
        self.assertFalse(res["ok"])
        self.assertIn("ADB", res["error"])

    def test_connect_launch_lock_screenshot_push_pull(self):
        tmp = Path(self.tmp)
        local = tmp / "file.txt"
        local.write_text("hello")
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 40
        b = self._bridge(out=b"connected to 192.168.1.50:5555\n")
        res = b.connect("192.168.1.50")
        self.assertTrue(res["ok"])
        self.assertIn("connect", self.calls[-1][0])
        self.assertFalse(b.connect("")["ok"] if not self.cfg.get("phone_default_host") else False)
        b = self._bridge(out=b"Events injected: 1\n")
        self.assertTrue(b.launch_app("whatsapp")["ok"])
        self.assertIn("com.whatsapp", " ".join(self.calls[-1][0]))
        self.assertTrue(b.lock()["ok"])
        self.assertTrue(b.power()["ok"])
        self.assertTrue(b.unlock()["ok"])
        self.assertTrue(b.tap(10, 20)["ok"])
        self.assertTrue(b.swipe(1, 2, 3, 4)["ok"])
        self.assertTrue(b.shell("echo hi")["ok"])
        b = self._bridge(out=png)
        res = b.screenshot(local=str(tmp / "phone.png"))
        self.assertTrue(res["ok"])
        self.assertEqual((tmp / "phone.png").read_bytes()[:4], b"\x89PNG")
        b = self._bridge(out=b"")
        self.assertFalse(b.screenshot(local=str(tmp / "bad.png"))["ok"])
        b = self._bridge(out=b"Success\n")
        self.assertTrue(b.push(str(local))["ok"])
        self.assertTrue(b.pull("/sdcard/x", str(tmp))["ok"])
        self.assertFalse(b.push(str(tmp / "missing.txt"))["ok"])
        self.assertFalse(b.launch_app("unknownapp")["ok"])
        b = self._bridge(rc=1, err=b"error: no devices/emulators found\n")
        res = b.lock()
        self.assertFalse(res["ok"])
        self.assertIn("No Android phone", res["error"])


if __name__ == "__main__":
    unittest.main()
