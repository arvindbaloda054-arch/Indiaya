import json
import unittest

from chikki.core import ChikkiCore
from chikki.audio import AudioEngine
from tests.helpers import (FakeResponse, chat_response, make_config, make_core,
                           online_brain_config)


class StubControl:
    def __init__(self):
        self.calls = []
        self.locked = False

    def keyboard_type(self, text):
        self.calls.append(("type", text))
        return {"ok": True, "output": "typed"}

    def lock_workstation(self):
        self.calls.append(("lock",))
        self.locked = True
        return {"ok": True, "output": "Workstation locked, Boss."}

    def volume_up(self, steps=2):
        self.calls.append(("volume_up", steps))
        return {"ok": True, "output": "Volume up"}

    def volume_down(self, steps=2):
        self.calls.append(("volume_down", steps))
        return {"ok": True, "output": "Volume down"}

    def media_key(self, action):
        self.calls.append(("media", action))
        return {"ok": True, "output": "Media key sent"}

    def focus_music(self, on=True):
        self.calls.append(("focus_music", on))
        return {"ok": True, "output": "Focus music on" if on else "Focus music off"}


class FakeAudio:
    def __init__(self):
        self.is_speaking = True
        self.enabled = True
        self.gender = "male"
        self.rate = 1.0
        self.spoken = []
        self.stopped = 0

    def stop(self):
        self.stopped += 1
        self.is_speaking = False
        return True

    def speak(self, text, interrupt=True, blocking=False):
        self.spoken.append(text)
        return True

    def backend_name(self):
        return "fake"

    def shutdown(self):
        pass


class CoreRoutingTests(unittest.TestCase):
    def setUp(self):
        self.core = make_core()

    def tearDown(self):
        self.core.stop()

    def test_tools_registered_over_55(self):
        self.assertGreaterEqual(self.core.registry.count(), 55)
        cats = self.core.registry.categories()
        for needed in ("vision", "input", "files", "system", "network", "phone", "builder",
                       "prometheus", "sentry", "telegram", "remote", "memory"):
            self.assertIn(needed, cats, needed)

    def test_greeting_identity_help(self):
        r = self.core.handle_command("hello", speak=False)
        self.assertTrue(r["ok"])
        self.assertEqual(r["intent"], "greeting")
        self.assertIn("Boss", r["reply"])
        r = self.core.handle_command("who are you", speak=False)
        self.assertEqual(r["intent"], "identity")
        from chikki.personas import get_persona
        self.assertIn(get_persona(self.core.config.get("persona")).display_name, r["reply"])
        self.assertIn("Indiaya", r["reply"])
        r = self.core.handle_command("help", speak=False)
        self.assertEqual(r["intent"], "help")
        self.assertIn("Boss", r["reply"])
        self.assertIn("CODE", r["reply"])

    def test_mode_switching(self):
        r = self.core.handle_command("set mode code", speak=False)
        self.assertTrue(r["ok"])
        self.assertEqual(r["intent"], "mode")
        self.assertEqual(self.core.state.get_mode(), "CODE")
        r = self.core.handle_command("ghost mode", speak=False)
        self.assertEqual(self.core.state.get_mode(), "GHOST")
        r = self.core.handle_command("switch to MATRIX", speak=False)
        self.assertEqual(self.core.state.get_mode(), "MATRIX")
        self.assertIsNone(self.core.set_mode("BOGUS"))
        self.assertEqual(self.core.set_mode("sonic"), "SONIC")

    def test_time_and_math(self):
        r = self.core.handle_command("what time is it", speak=False)
        self.assertEqual(r["intent"], "time")
        self.assertIn("Boss", r["reply"])
        r = self.core.handle_command("what is the date", speak=False)
        self.assertEqual(r["intent"], "time")
        self.assertIn("Boss", r["reply"])
        r = self.core.handle_command("calculate 12*(3+4)", speak=False)
        self.assertEqual(r["intent"], "calculate")
        self.assertIn("84", r["reply"])
        r = self.core.handle_command("what is 9 * 9?", speak=False)
        self.assertIn("81", r["reply"])
        r = self.core.handle_command("2+2", speak=False)
        self.assertEqual(r["intent"], "calculate")
        self.assertIn("4", r["reply"])
        r = self.core.handle_command("calculate __import__('os')", speak=False)
        self.assertFalse(r["ok"])

    def test_offline_chat_fallback(self):
        r = self.core.handle_command("tell me a story about robots", speak=False)
        self.assertTrue(r["ok"])
        self.assertIn(r["intent"], ("offline_chat", "llm"))
        self.assertIn("Boss", r["reply"])

    def test_memory_commands(self):
        r = self.core.handle_command("remember that my favourite color is blue", speak=False)
        self.assertEqual(r["intent"], "remember_preference")
        self.assertIn("favourite color", r["reply"])
        r = self.core.handle_command("remember that Boss likes maska chai", speak=False)
        self.assertEqual(r["intent"], "remember_fact")
        self.assertIn("Boss likes maska chai", r["reply"])
        r = self.core.handle_command("recall favourite color", speak=False)
        self.assertEqual(r["intent"], "recall_memory")
        self.assertIn("blue", r["reply"])
        r = self.core.handle_command("what do you remember about maska chai", speak=False)
        self.assertIn("maska chai", r["reply"])
        r = self.core.handle_command("memory stats", speak=False)
        self.assertEqual(r["intent"], "memory_stats")
        self.assertIn("nodes", r["reply"])
        # conversation memory stored too
        r = self.core.handle_command("recall robots", speak=False)
        self.assertTrue(r["ok"])

    def test_dictation_flow(self):
        stub = StubControl()
        self.core.control = stub
        r = self.core.handle_command("start dictation", speak=False)
        self.assertEqual(r["intent"], "dictation_start")
        self.assertTrue(self.core.dictation_on)
        r = self.core.handle_dictation("hello boss")
        self.assertTrue(r["ok"])
        self.assertEqual(stub.calls[-1], ("type", "hello boss "))
        r = self.core.handle_dictation("stop dictation")
        self.assertEqual(r["intent"], "dictation_stop")
        self.assertFalse(self.core.dictation_on)
        self.assertIn("Dictation off", r["reply"])
        self.assertEqual(r["data"]["typed"], "hello boss")

    def test_dictation_failure_reports(self):
        class BadCtrl:
            def keyboard_type(self, text):
                return {"ok": False, "error": "No input driver, Boss."}
        self.core.control = BadCtrl()
        self.core.start_dictation()
        r = self.core.handle_dictation("hello")
        self.assertFalse(r["ok"])
        self.assertIn("No input driver", r["reply"])

    def test_voice_barge_in_and_speak(self):
        fake = FakeAudio()
        self.core.audio = fake
        r = self.core.handle_command("hello", source="voice")
        self.assertEqual(fake.stopped, 1)
        self.assertTrue(fake.spoken)
        self.assertIn("Boss", fake.spoken[-1])
        fake.spoken.clear()
        r = self.core.handle_command("hello", source="remote")
        self.assertEqual(fake.spoken, [])
        r = self.core.handle_command("say hello world", source="console", speak=True)
        self.assertEqual(r["intent"], "speak")
        self.assertEqual(fake.spoken[-1], "hello world")

    def test_set_voice_and_rate(self):
        r = self.core.handle_command("change voice to female", speak=False)
        self.assertEqual(r["intent"], "set_voice")
        self.assertEqual(self.core.audio.gender, "female")
        r = self.core.handle_command("speech rate 1.4", speak=False)
        self.assertEqual(r["intent"], "set_voice_rate")
        self.assertAlmostEqual(self.core.audio.rate, 1.4, places=2)
        r = self.core.handle_command("speak faster", speak=False)
        self.assertGreater(self.core.audio.rate, 1.4)

    def test_status_report(self):
        r = self.core.handle_command("status", speak=False)
        self.assertEqual(r["intent"], "status")
        self.assertIn("Mode", r["reply"])
        self.assertIn("tools", r["reply"])
        self.assertIn("lockdown", r["reply"])

    def test_gesture_dispatch(self):
        stub = StubControl()
        self.core.control = stub
        r = self.core.on_gesture("lock")
        self.assertTrue(r["ok"])
        self.assertIn(("lock",), stub.calls)
        self.core.on_gesture("volume_up")
        self.core.on_gesture("next")
        self.core.on_gesture("wake")
        self.assertTrue(any(c[0] == "media" and c[1] == "next" for c in stub.calls))
        self.assertEqual(self.core.state.gesture_text, "WAKE · PALM")

    def test_vision_routing_with_stubbed_vision(self):
        self.core.vision.capture = lambda monitor=1: {"ok": True, "path": "/tmp/fake.png"}
        self.core.vision.analyze = lambda prompt=None, image_path=None, window=None: {
            "ok": True, "output": "Boss, a code editor is open.", "data": {"prompt": prompt}}
        r = self.core.handle_command("screen dekho", speak=False)
        self.assertEqual(r["intent"], "screen_analyze")
        self.assertIn("code editor", r["reply"])
        r = self.core.handle_command("screenshot", speak=False)
        self.assertEqual(r["intent"], "screenshot")
        self.assertIn("/tmp/fake.png", r["reply"])

    def test_build_intent_uses_builder(self):
        captured = {}

        class StubBuilder:
            def build(self, request, **kw):
                captured["request"] = request
                captured["kw"] = kw
                return {"ok": True, "output": "Boss, 'Demo' is ready.", "data": {"path": "/tmp/demo"}}

        self.core.builder = StubBuilder()
        r = self.core.handle_command("make me a snake game", speak=False)
        self.assertEqual(r["intent"], "build")
        self.assertTrue(r["ok"])
        self.assertIn("snake game", captured["request"])

    def test_shutdown_command(self):
        r = self.core.handle_command("shutdown chikki", speak=False)
        self.assertEqual(r["intent"], "shutdown")
        self.assertTrue(self.core.shutdown_requested.is_set())
        self.assertTrue(self.core.state.quit_requested)

    def test_empty_command(self):
        r = self.core.handle_command("   ", speak=False)
        self.assertFalse(r["ok"])
        self.assertEqual(r["intent"], "empty")


class CoreLLMTests(unittest.TestCase):
    def _make_online_core(self, responder):
        cfg = online_brain_config(make_config())
        audio = AudioEngine(cfg, force_backend="silent")
        from tests.helpers import FakeHttp
        http = FakeHttp(responder)
        core = ChikkiCore(cfg, audio_engine=audio, brain_transport=http, start_background=False)
        return core, http

    def test_llm_tool_selection_executes_tool(self):
        payload = json.dumps({"tool": "system_health", "args": {}, "confidence": 0.95})
        core, http = self._make_online_core(lambda url, headers, body, calls: chat_response(payload))
        try:
            self.assertFalse(core.brain.offline)
            r = core.handle_command("health of the machine please", source="console", speak=False)
            self.assertTrue(r["ok"], r)
            self.assertEqual(r["intent"], "tool:system_health")
            self.assertIn("System health", r["reply"])
            self.assertEqual(len(http.calls), 1)
        finally:
            core.stop()

    def test_llm_free_conversation(self):
        core, http = self._make_online_core(
            lambda url, headers, body, calls: chat_response("All subsystems nominal, Boss."))
        try:
            r = core.handle_command("tell me something interesting today", source="console", speak=False)
            self.assertEqual(r["intent"], "llm")
            self.assertEqual(r["reply"], "All subsystems nominal, Boss.")
            self.assertTrue(http.calls)
        finally:
            core.stop()

    def test_llm_tool_route_invalid_tool_falls_back(self):
        calls = {"n": 0}

        def responder(url, headers, body, all_calls):
            calls["n"] += 1
            if calls["n"] == 1:
                return chat_response(json.dumps({"tool": "nonexistent_tool", "args": {}}))
            return chat_response("Fallback answer, Boss.")

        core, http = self._make_online_core(responder)
        try:
            r = core.handle_command("health of the machine please", source="console", speak=False)
            self.assertTrue(r["ok"])
            self.assertEqual(r["reply"], "Fallback answer, Boss.")
            self.assertEqual(calls["n"], 2)
        finally:
            core.stop()


if __name__ == "__main__":
    unittest.main()
