import threading
import time
import unittest

from chikki.events import HudState
from chikki.voice import VoiceLoop, console_loop
from tests.helpers import make_config


class WaitTimeoutError(Exception):
    pass


class FakeAudio:
    def __init__(self):
        self.is_speaking = False
        self.spoken = []
        self.stops = 0

    def stop(self):
        self.stops += 1
        self.is_speaking = False
        return True

    def speak(self, text, interrupt=True, blocking=False):
        self.spoken.append(text)
        return True


class FakeCore:
    def __init__(self):
        self.audio = FakeAudio()
        self.dictation_on = False
        self.commands = []
        self.dictations = []
        self.shutdown_requested = threading.Event()

    def handle_command(self, text, source="hud", speak=None):
        self.commands.append((text, source))
        return {"ok": True, "reply": f"handled: {text}", "intent": "fake"}

    def handle_dictation(self, text, source="voice"):
        self.dictations.append((text, source))
        return {"ok": True, "reply": ""}


class VoiceTranscriptTests(unittest.TestCase):
    def setUp(self):
        self.cfg = make_config(wake_word="chikki", wake_word_required=True)
        self.core = FakeCore()
        self.state = HudState()
        self.voice = VoiceLoop(self.cfg, self.core, state=self.state)

    def test_wake_word_required_ignores_chatter(self):
        r = self.voice._handle_transcript("just talking to myself")
        self.assertTrue(r.get("ignored"))
        self.assertEqual(self.core.commands, [])

    def test_wake_word_strips_prefix(self):
        r = self.voice._handle_transcript("Chikki, set mode code")
        self.assertTrue(r["ok"])
        self.assertEqual(self.core.commands[-1], ("set mode code", "voice"))

    def test_wake_word_mid_sentence(self):
        self.voice._handle_transcript("hey chikki system health")
        self.assertEqual(self.core.commands[-1], ("system health", "voice"))

    def test_wake_word_only_prompts(self):
        r = self.voice._handle_transcript("chikki")
        self.assertTrue(r.get("wake_only"))
        self.assertIn("Boss", self.core.audio.spoken[-1])
        self.assertEqual(self.core.commands, [])

    def test_wake_not_required(self):
        voice = VoiceLoop(make_config(wake_word_required=False), self.core)
        voice._handle_transcript("system health")
        self.assertEqual(self.core.commands[-1], ("system health", "voice"))

    def test_barge_in_stops_speech_before_command(self):
        self.core.audio.is_speaking = True
        self.voice._handle_transcript("chikki hello")
        self.assertEqual(self.core.audio.stops, 1)
        self.assertEqual(self.core.commands[-1][0], "hello")

    def test_dictation_routes_and_barges_in(self):
        self.core.dictation_on = True
        self.core.audio.is_speaking = True
        r = self.voice._handle_transcript("hello world")
        self.assertTrue(r["ok"])
        self.assertEqual(self.core.audio.stops, 1)
        self.assertEqual(self.core.dictations, [("hello world", "voice")])
        self.assertEqual(self.core.commands, [])

    def test_empty_transcript(self):
        r = self.voice._handle_transcript("   ")
        self.assertFalse(r["ok"])
        self.assertTrue(r.get("ignored"))

    def test_core_exception_is_reported(self):
        class BoomCore(FakeCore):
            def handle_command(self, *a, **kw):
                raise RuntimeError("boom")
        voice = VoiceLoop(make_config(wake_word_required=False), BoomCore())
        r = voice._handle_transcript("hello")
        self.assertFalse(r["ok"])
        self.assertIn("boom", r["error"])


class VoiceLifecycleTests(unittest.TestCase):
    def test_start_graceful_without_microphone(self):
        class DummyRecognizerModule:
            @staticmethod
            def Recognizer():
                return object()

            @staticmethod
            def Microphone():
                raise RuntimeError("PyAudio/PortAudio not installed")

        cfg = make_config()
        core = FakeCore()
        voice = VoiceLoop(cfg, core, recognizer_module=DummyRecognizerModule())
        r = voice.start()
        self.assertFalse(r["ok"])
        self.assertIn("Voice input unavailable", r["error"])
        self.assertFalse(voice.running)
        self.assertFalse(voice.available)

    def test_start_and_stop_with_fake_microphone(self):
        class FakeMic:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        class FakeRecognizer:
            def adjust_for_ambient_noise(self, source, duration=0.4):
                pass

            def listen(self, source, timeout=2, phrase_time_limit=10):
                time.sleep(0.005)
                raise WaitTimeoutError("timeout")

            def recognize_google(self, audio, language="en-IN"):
                return ""

        cfg = make_config()
        core = FakeCore()
        voice = VoiceLoop(cfg, core, recognizer_factory=FakeRecognizer,
                          microphone_factory=FakeMic)
        r = voice.start()
        self.assertTrue(r["ok"], r)
        self.assertTrue(voice.available)
        time.sleep(0.03)
        self.assertTrue(voice.running)
        st = voice.status()
        self.assertTrue(st["running"])
        self.assertEqual(st["wake_word"], "chikki")
        r = voice.stop()
        self.assertTrue(r["ok"])
        self.assertFalse(voice.running)

    def test_transcribe_handles_timeout(self):
        class SR:
            class UnknownValueError(Exception):
                pass

            class RequestError(Exception):
                pass

        class Rec:
            def recognize_google(self, audio, language="en-IN"):
                raise SR.UnknownValueError()

        voice = VoiceLoop(make_config(), FakeCore(), recognizer_module=SR)
        voice.recognizer = Rec()
        self.assertEqual(voice._transcribe(object()), "")
        self.assertEqual(voice.status()["language"], "en-IN")


class ConsoleLoopTests(unittest.TestCase):
    def test_console_loop_prints_and_exits_on_quit(self):
        core = FakeCore()
        lines = iter(["hello", "", "system health", "/quit"])
        printed = []
        res = console_loop(core, input_fn=lambda prompt: next(lines), print_fn=printed.append)
        self.assertTrue(res["ok"])
        self.assertEqual([c[0] for c in core.commands], ["hello", "system health"])
        self.assertEqual(printed, ["handled: hello", "handled: system health"])

    def test_console_loop_stops_on_eof(self):
        core = FakeCore()

        def raise_eof(prompt):
            raise EOFError

        res = console_loop(core, input_fn=raise_eof, print_fn=lambda *a: None)
        self.assertTrue(res["ok"])

    def test_console_loop_exits_on_core_shutdown(self):
        class ShutdownCore(FakeCore):
            def handle_command(self, text, source="hud", speak=None):
                super().handle_command(text, source, speak)
                if "shutdown" in text:
                    self.shutdown_requested.set()
                return {"ok": True, "reply": "bye"}

        core = ShutdownCore()
        lines = iter(["shutdown chikki", "should not run"])
        printed = []
        console_loop(core, input_fn=lambda p: next(lines), print_fn=printed.append)
        self.assertEqual([c[0] for c in core.commands], ["shutdown chikki"])
        self.assertIn("bye", printed)


if __name__ == "__main__":
    unittest.main()
