"""Integration tests: Vercel backend client, brain routing and neural TTS (local mock server)."""
import json
import math
import struct
import threading
import unittest
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from chikki.backend_client import VercelBackend
from chikki.brain import Brain
from chikki.audio import AudioEngine
from tests.helpers import make_config, make_core


def _make_wav(path: Path, seconds: float = 0.3, rate: int = 24000) -> bytes:
    n = int(seconds * rate)
    frames = bytearray()
    for i in range(n):
        value = int(12000 * math.sin(2 * math.pi * 440 * i / rate))
        frames += struct.pack("<h", value)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(bytes(frames))
    return path.read_bytes()


class MockBackendHandler(BaseHTTPRequestHandler):
    wav_bytes = b""
    calls = []

    def log_message(self, *args):
        pass

    def _send_json(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/agent":
            self._send_json(200, {"ok": True, "service": "indiaya-agent", "has_key": True})
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        MockBackendHandler.calls.append((self.path, body))
        if self.path == "/api/agent":
            if not body.get("messages"):
                self._send_json(400, {"error": "messages required"})
                return
            self._send_json(200, {"reply": "Haan Boss, main Vani hoon.", "emotion": "warm",
                                  "provider": "gemini", "persona": body.get("persona")})
        elif self.path == "/api/tts":
            if not body.get("text"):
                self._send_json(400, {"error": "text required"})
                return
            wav = MockBackendHandler.wav_bytes
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(wav)))
            self.end_headers()
            self.wfile.write(wav)
        else:
            self._send_json(404, {"error": "not found"})


class BackendIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="indiaya_wav_")) / "voice.wav"
        MockBackendHandler.wav_bytes = _make_wav(tmp)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MockBackendHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        MockBackendHandler.calls = []

    def test_health(self):
        backend = VercelBackend(self.base_url, timeout=5)
        data = backend.health()
        self.assertTrue(data["ok"])
        self.assertEqual(data["service"], "indiaya-agent")

    def test_chat(self):
        backend = VercelBackend(self.base_url, timeout=5)
        res = backend.chat([{"role": "user", "content": "kaise ho?"}], persona="vani")
        self.assertTrue(res["ok"])
        self.assertEqual(res["reply"], "Haan Boss, main Vani hoon.")
        self.assertEqual(res["emotion"], "warm")
        path, body = MockBackendHandler.calls[-1]
        self.assertEqual(body["persona"], "vani")

    def test_tts_returns_wav(self):
        backend = VercelBackend(self.base_url, timeout=5)
        wav = backend.tts("Namaste Boss", persona="vani")
        self.assertIsNotNone(wav)
        self.assertEqual(wav[:4], b"RIFF")

    def test_brain_routes_to_vercel_first(self):
        cfg = make_config(backend_url=self.base_url)
        cfg.set("offline_mode", False, persist=False)
        brain = Brain(cfg)
        self.assertEqual(brain.providers[0]["name"], "vercel")
        self.assertIn("vercel", brain.available_providers())
        res = brain.ask("kaise ho?")
        self.assertTrue(res["ok"])
        self.assertFalse(res["offline"])
        self.assertEqual(res["provider"], "vercel")
        self.assertEqual(brain.last_emotion, "warm")

    def test_audio_synthesizes_neural_wav(self):
        cfg = make_config(backend_url=self.base_url)
        audio = AudioEngine(cfg, force_backend="silent")
        target = cfg.path("captures", "neural.wav")
        wav_path, env, duration = audio._synthesize("Namaste Boss", str(target))
        self.assertIsNotNone(wav_path)
        self.assertGreater(duration, 0.1)
        self.assertGreater(len(env), 0)

    def test_audio_falls_back_without_backend(self):
        cfg = make_config(backend_url="http://127.0.0.1:1", backend_tts=True)
        audio = AudioEngine(cfg, force_backend="silent")
        target = cfg.path("captures", "fallback.wav")
        wav_path, env, duration = audio._synthesize("Namaste Boss", str(target))
        self.assertIsNone(wav_path)
        self.assertGreaterEqual(duration, 0.0)


class EmotionAndHonestyTests(unittest.TestCase):
    def test_emotion_syncs_to_hud(self):
        core = make_core()
        core.brain.last_emotion = "playful"
        core._brain_reply_meta("Arre Boss, mazak kar rahi hoon.")
        self.assertEqual(core.state.get_emotion(), "playful")

    def test_hallucinated_action_is_flagged(self):
        core = make_core()
        reply = core._brain_reply_meta("I opened Chrome for you, Boss.")
        self.assertIn("no action was executed", reply)

    def test_normal_reply_untouched(self):
        core = make_core()
        reply = core._brain_reply_meta("Namaste Boss, kaise ho?")
        self.assertEqual(reply, "Namaste Boss, kaise ho?")

    def test_backend_label_in_state(self):
        cfg = make_config(backend_url="https://indiaya.vercel.app")
        core = make_core()
        core.config.set("backend_url", "https://indiaya.vercel.app", persist=False)
        core._sync_state()
        snap = core.state.snapshot()
        self.assertEqual(snap["backend"], "VERCEL")


if __name__ == "__main__":
    unittest.main()
