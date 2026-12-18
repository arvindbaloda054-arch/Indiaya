import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import FakeHttp, FakeResponse, chat_response, make_config, online_brain_config


class ConfigUtilsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="chikki_cfg_")

    def test_defaults_and_persistence(self):
        from chikki.config import Config
        cfg = Config(home=self.tmp, load_env=False)
        self.assertEqual(cfg.get("user_name"), "Boss")
        self.assertEqual(cfg.user_name, "Boss")
        self.assertEqual(cfg["hud_fps"], 60)
        cfg.set("openai_api_key", "sk-secret-123456")
        cfg.set("user_name", "Arvin")
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "", "CHIKKI_OPENAI_API_KEY": "",
                                         "CHIKKI_USER_NAME": ""}):
            cfg2 = Config(home=self.tmp, load_env=False)
        self.assertEqual(cfg2.get("user_name"), "Arvin")
        self.assertEqual(cfg2.get("openai_api_key"), "sk-secret-123456")
        masked = cfg2.masked()
        self.assertNotIn("sk-secret-123456", json.dumps(masked))
        self.assertEqual(cfg2.path("logs").parent, cfg2.base_dir)
        self.assertEqual(cfg2.config_path, Path(self.tmp).resolve() / "config.json")
        self.assertEqual(cfg2.db_path, Path(self.tmp).resolve() / "chikki.db")

    def test_env_override_and_invalid_persisted_values(self):
        from chikki.config import Config
        with open(Path(self.tmp) / "config.json", "w", encoding="utf-8") as fh:
            json.dump({"hud_fps": 30, "voice_enabled": False}, fh)
        with mock.patch.dict(os.environ, {"CHIKKI_USER_NAME": "EnvBoss", "CHIKKI_FATIGUE_MINUTES": "20"}):
            cfg = Config(home=self.tmp, load_env=True)
        self.assertEqual(cfg.get("hud_fps"), 30)
        self.assertFalse(cfg.get("voice_enabled"))
        self.assertEqual(cfg.get("fatigue_minutes"), 20)

    def test_utils_helpers(self):
        from chikki import utils
        self.assertEqual(utils.clamp(5, 0, 1), 1)
        self.assertEqual(utils.safe_int("bad", 7), 7)
        self.assertAlmostEqual(utils.safe_float("2.5", 0.0), 2.5)
        self.assertEqual(utils.truncate("abcdef", 4), "abc…")
        self.assertEqual(utils.slugify("My Cool App!"), "my-cool-app")
        self.assertEqual(utils.slugify("   "), "project")
        self.assertEqual(utils.human_size(1536), "1.5KB")
        self.assertEqual(len(utils.short_hash("x")), 10)
        self.assertNotIn("**", utils.strip_markdown("**bold** and `code`"))
        res = utils.run_cmd(["python3", "-c", "print('hi')"], timeout=10)
        self.assertTrue(res["ok"])
        self.assertEqual(res["out"].strip(), "hi")
        port = utils.find_free_port()
        self.assertGreater(port, 0)
        self.assertEqual(utils.calculate_expression("2+3*4"), 14)
        self.assertEqual(utils.calculate_expression("sqrt(16)"), 4.0)
        with self.assertRaises(Exception):
            utils.calculate_expression("__import__('os').system('echo bad')")
        parsed = utils.safe_json_load(Path(self.tmp) / "missing.json", {"x": 1})
        self.assertEqual(parsed, {"x": 1})
        p = Path(self.tmp) / "a.json"
        utils.safe_json_dump(p, {"ok": True})
        self.assertEqual(utils.safe_json_load(p), {"ok": True})


class MemoryTests(unittest.TestCase):
    def setUp(self):
        from chikki.memory import CerebroMemory
        self.tmp = tempfile.mkdtemp(prefix="chikki_mem_")
        self.mem = CerebroMemory(Path(self.tmp) / "brain.db")

    def tearDown(self):
        self.mem.close()

    def test_embedder_deterministic_normalized(self):
        from chikki.memory import TfidfEmbedder
        emb = TfidfEmbedder()
        a = emb.embed("maska chai favourite drink", update=True)
        b = emb.embed("maska chai favourite drink")
        self.assertEqual(a.shape, (512,))
        self.assertAlmostEqual(float((a * a).sum()), 1.0, places=4)
        self.assertGreater(float((a * b).sum()), 0.99)
        self.assertAlmostEqual(float(emb.embed("").sum()), 0.0)

    def test_remember_various_kinds_and_stats(self):
        fact_id = self.mem.remember_fact("Boss likes maska chai", category="food")
        pref_id = self.mem.remember_preference("favourite_color", "blue")
        proj_id = self.mem.remember_project("Demo Game", "/tmp/demo", "python_pygame", "make a game",
                                            features=["snake"], verified=True)
        self.mem.remember_file("/tmp/a.py", "demo script")
        conv_id = self.mem.remember_conversation("hello chikki", "Systems online, Boss.", source="console")
        sid = self.mem.start_session()
        self.mem.end_session(sid, "test session")
        stats = self.mem.stats()
        self.assertGreaterEqual(stats["nodes"], 5)
        self.assertGreaterEqual(stats["edges"], 1)
        self.assertEqual(stats["sessions"], 1)
        self.assertIn("fact", stats["kinds"])
        self.assertIn("preference", stats["kinds"])
        self.assertIsNotNone(fact_id)
        self.assertIsNotNone(pref_id)
        self.assertIsNotNone(proj_id)
        self.assertIsNotNone(conv_id)
        self.assertIsInstance(self.mem.get(fact_id), dict)
        self.assertGreaterEqual(len(self.mem.search_kind("preference")), 1)

    def test_recall_and_context(self):
        self.mem.remember_fact("Boss likes maska chai", category="food")
        self.mem.remember_fact("Boss works on Chikki assistant project", category="work")
        self.mem.remember_preference("favourite_color", "blue")
        results = self.mem.recall("what is my favourite colour", k=3)
        self.assertTrue(results)
        self.assertTrue(any("blue" in r["content"] for r in results[:3]))
        results = self.mem.recall("maska chai", k=3)
        self.assertTrue(any("maska chai" in r["content"] for r in results))
        ctx = self.mem.context("favourite color", max_chars=200)
        self.assertIn("blue", ctx)
        self.assertTrue(self.mem.recall(""))
        # multi-hop via links
        nid = self.mem.remember("concept", "SecretProject", "linked to hidden base", links=[("Boss", "owns")])
        hops = self.mem.neighbors(nid)
        self.assertTrue(hops)
        self.assertTrue(self.mem.recall("hidden base", k=4, hops=2))

    def test_forget_and_persistence(self):
        self.mem.remember_fact("Temporary note about zebras", name="temp_fact")
        hits = self.mem.recall("zebras", k=2)
        self.assertTrue(any(h["name"] == "temp_fact" for h in hits))
        self.assertTrue(self.mem.forget(name="temp_fact"))
        self.assertFalse(self.mem.forget(name="temp_fact"))
        self.mem.close()
        from chikki.memory import CerebroMemory
        self.mem = CerebroMemory(Path(self.tmp) / "brain.db")
        self.assertGreaterEqual(self.mem.stats()["nodes"], 1)

    def test_remember_returns_id_and_auto_links_entity(self):
        from chikki.memory import CerebroMemory
        id1 = self.mem.remember("fact", "chai_pref", "Boss likes chai with ginger", links=[("Boss", "likes")])
        id2 = self.mem.remember("fact", "chai_time", "Boss drinks chai at 5pm", links=[("Boss", "likes")])
        self.assertIsInstance(id1, int)
        self.assertIsInstance(id2, int)
        nodes = [n for n in self.mem.recall("chai", k=8) if n["name"] in ("chai_pref", "chai_time")]
        self.assertGreaterEqual(len(nodes), 1)


class BrainTests(unittest.TestCase):
    def test_offline_brain_never_raises(self):
        from chikki.brain import Brain
        cfg = make_config(offline_mode=True)
        brain = Brain(cfg)
        self.assertTrue(brain.offline)
        self.assertEqual(brain.available_providers(), [])
        res = brain.chat([{"role": "user", "content": "hi"}])
        self.assertFalse(res["ok"])
        self.assertTrue(res["offline"])
        res = brain.ask("hello")
        self.assertTrue(res["ok"])
        self.assertTrue(res["offline"])
        self.assertIn("Boss", res["text"])
        self.assertIn("Boss", brain.offline_reply("how are you"))
        self.assertIn("Chikki", brain.offline_reply("who are you"))
        self.assertIsNone(brain.complete("hi"))
        self.assertIsNone(brain.ask_json("hi"))
        self.assertIsNone(brain.parse_json("not json"))
        self.assertEqual(brain.parse_json('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(brain.parse_json('prefix {"a": 2} suffix'), {"a": 2})
        self.assertIn("Boss", brain.persona_prompt())
        self.assertFalse(brain.analyze_image("/tmp/nope.png", "what?")["ok"])

    def test_openai_compatible_success(self):
        from chikki.brain import Brain
        cfg = online_brain_config(make_config())
        http = FakeHttp(lambda url, headers, body, calls: chat_response('{"tool":"x"}'))
        brain = Brain(cfg, transport=http)
        self.assertFalse(brain.offline)
        self.assertIn("openai_compatible", brain.available_providers())
        res = brain.ask("What is up?")
        self.assertTrue(res["ok"])
        self.assertEqual(res["text"], '{"tool":"x"}')
        self.assertEqual(brain.last_provider, "openai_compatible")
        self.assertEqual(http.calls[0]["url"], "http://127.0.0.1:1/v1/chat/completions")
        self.assertEqual(http.calls[0]["headers"]["Authorization"], "Bearer test-key")
        self.assertEqual(http.calls[0]["json"]["model"], "test-model")
        self.assertEqual(brain.ask_json("give json"), {"tool": "x"})

    def test_provider_failover_and_failure_tracking(self):
        from chikki.brain import Brain
        cfg = online_brain_config(
            make_config(openrouter_api_key="or-key", provider_order="openai_compatible,openrouter"))
        calls = []

        def responder(url, headers, body, all_calls):
            calls.append(url)
            if "openrouter" in url:
                return chat_response("from openrouter, Boss")
            return FakeResponse({"error": "boom"}, 500)

        http = FakeHttp(responder)
        brain = Brain(cfg, transport=http)
        self.assertEqual(brain.available_providers(), ["openai_compatible", "openrouter"])
        res = brain.ask("hello")
        self.assertTrue(res["ok"])
        self.assertFalse(res["offline"])
        self.assertEqual(res["text"], "from openrouter, Boss")
        self.assertEqual(res["provider"], "openrouter")
        self.assertEqual(len(calls), 2)
        self.assertEqual(brain.failures, 0)

    def test_all_providers_fail_returns_offline_reply(self):
        from chikki.brain import Brain
        cfg = online_brain_config(make_config())
        http = FakeHttp(lambda url, headers, body, calls: FakeResponse({"error": "down"}, 503))
        brain = Brain(cfg, transport=http)
        res = brain.ask("hello there")
        self.assertTrue(res["ok"])
        self.assertTrue(res["offline"])
        self.assertEqual(res["provider"], "offline")
        self.assertIn("Boss", res["text"])
        self.assertEqual(brain.failures, 1)
        self.assertIn("503", brain.last_error)

    def test_http_transport_exception_degrades(self):
        from chikki.brain import Brain
        cfg = online_brain_config(make_config())
        http = FakeHttp(lambda url, headers, body, calls: (_ for _ in ()).throw(ConnectionError("refused")))
        brain = Brain(cfg, transport=http)
        res = brain.ask("hello")
        self.assertTrue(res["offline"])
        self.assertIn("refused", brain.last_error)


class AudioTests(unittest.TestCase):
    def test_silent_backend_initializes_and_speaks_envelope(self):
        from chikki.audio import AudioEngine, silent_envelope
        cfg = make_config(voice_enabled=True, speech_rate=1.5)
        audio = AudioEngine(cfg, force_backend="silent")
        try:
            self.assertEqual(audio.backend_name(), "silent")
            self.assertTrue(audio.enabled)
            env, dur = silent_envelope("Hello Boss, systems are online.", 1.5)
            self.assertGreater(len(env), 0)
            self.assertGreater(dur, 0.1)
            self.assertLessEqual(float(env.max()), 1.0)
            self.assertGreaterEqual(float(env.min()), 0.0)
            started = audio.speak("Testing silent speech, Boss.", interrupt=True)
            self.assertTrue(started)
            deadline = time.time() + 1.5
            while not audio.is_speaking and time.time() < deadline:
                time.sleep(0.01)
            self.assertTrue(audio.is_speaking)
            self.assertGreater(audio.amplitude, 0.0)
            self.assertIn("Testing", audio.current_text)
            self.assertTrue(audio.stop())
            self.assertFalse(audio.is_speaking)
            self.assertEqual(audio.amplitude, 0.0)
        finally:
            audio.shutdown()

    def test_disabled_audio_does_not_speak(self):
        from chikki.audio import AudioEngine
        cfg = make_config(voice_enabled=False)
        audio = AudioEngine(cfg, force_backend="silent")
        try:
            self.assertFalse(audio.enabled)
            self.assertFalse(audio.speak("hello"))
            self.assertFalse(audio.speak(""))
        finally:
            audio.shutdown()

    def test_voice_settings_clamped_and_persisted(self):
        from chikki.audio import AudioEngine
        cfg = make_config(voice_enabled=True)
        audio = AudioEngine(cfg, force_backend="silent")
        try:
            self.assertTrue(audio.set_gender("female"))
            self.assertFalse(audio.set_gender("robot"))
            self.assertEqual(audio.gender, "female")
            self.assertEqual(audio.set_rate(9.0), 2.0)
            self.assertEqual(audio.set_pitch(0.1), 0.5)
            self.assertEqual(cfg.get("speech_rate"), 2.0)
            self.assertEqual(cfg.get("speech_pitch"), 0.5)
            self.assertEqual(audio.set_enabled(False), False)
            self.assertFalse(audio.enabled)
            events = []
            audio.add_listener(lambda k, d: events.append(k))
            self.assertTrue(audio.set_enabled(True))
            audio.speak("hey Boss")
            time.sleep(0.05)
            audio.stop()
            self.assertIn("start", events)
        finally:
            audio.shutdown()

    def test_wav_helpers_roundtrip(self):
        import numpy as np
        from chikki.audio import read_wav, compute_envelope, pitch_shift, ENVELOPE_FPS
        tmp = tempfile.mkdtemp(prefix="chikki_wav_")
        path = os.path.join(tmp, "tone.wav")
        sr = 16000
        t = np.linspace(0, 1.0, sr, endpoint=False, dtype=np.float32)
        samples = (0.5 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
        from chikki.audio import AudioEngine
        AudioEngine._write_wav(path, samples, sr)
        loaded, got_sr = read_wav(path)
        self.assertEqual(got_sr, sr)
        self.assertAlmostEqual(len(loaded), len(samples), delta=2)
        env = compute_envelope(loaded, sr)
        self.assertGreater(len(env), ENVELOPE_FPS // 2)
        self.assertGreater(float(env.max()), 0.05)
        shifted, sr2 = pitch_shift(loaded, sr, 1.5)
        self.assertGreater(len(shifted), 0)
        self.assertGreater(sr2, 0)


class HudTests(unittest.TestCase):
    def test_all_modes_render_without_errors_and_screenshot(self):
        from chikki.events import HudState, MODES
        from chikki.hud import HudApp
        from chikki.audio import AudioEngine
        cfg = make_config(voice_enabled=False, hud_width=1280, hud_height=800)
        state = HudState()
        audio = AudioEngine(cfg, force_backend="silent")
        hud = HudApp(state, audio, cfg, core=None, skip_intro=True)
        try:
            for mode in ("CODE", "SEARCH", "PURGE", "GHOST", "SENTRY", "MATRIX", "SONIC", "COGNITION"):
                self.assertTrue(state.set_mode(mode))
                state.add_task_line(f"testing {mode}")
                state.set_assistant(f"Boss, {mode} mode online.")
                frames = hud.run(max_frames=2)
                self.assertEqual(frames, 2)
                self.assertEqual(hud.render_errors, 0, mode)
            self.assertIn("COGNITION", MODES)
            state.set_mode("CODE")
            shot = Path(tempfile.mkdtemp(prefix="chikki_shot_")) / "hud.png"
            hud.run(max_frames=1, screenshot_path=str(shot))
            self.assertTrue(shot.is_file())
            self.assertGreater(shot.stat().st_size, 1000)
            self.assertEqual(hud.render_errors, 0)
            hud.running = False
        finally:
            hud.close()
            audio.shutdown()


class ToolsRegistryTests(unittest.TestCase):
    def test_register_search_execute_validation(self):
        from chikki.tools import ToolRegistry
        reg = ToolRegistry()

        def add(a, b=1):
            return {"ok": True, "output": a + b, "error": ""}

        reg.register("add", "Add two numbers together", add, category="math",
                     params={"a": {"type": "integer"}, "b": {"type": "integer", "default": 1}})
        self.assertEqual(reg.count(), 1)
        self.assertEqual(reg.categories(), {"math": 1})
        self.assertEqual(reg.names(), ["add"])
        self.assertIsNotNone(reg.get("add"))
        self.assertTrue(reg.search("add numbers"))
        res = reg.execute("add", a=2, b=3)
        self.assertTrue(res["ok"])
        self.assertEqual(str(res["output"]), "5")
        # handler receives args as given and raw handlers are stringified
        res = reg.execute("add", a="4", b="5")
        self.assertTrue(res["ok"])
        self.assertEqual(str(res["output"]), "45")
        res = reg.execute("add", b=2)
        self.assertFalse(res["ok"])
        res = reg.execute("add", a=1, unknown="ignored")
        self.assertFalse(res["ok"])
        self.assertIn("Invalid arguments", res["error"])
        res = reg.execute("missing_tool")
        self.assertFalse(res["ok"])
        res = reg.execute("add", a="not-a-number")
        self.assertFalse(res["ok"])
        self.assertIn("add", reg.describe_for_llm().lower())
        self.assertTrue(reg.unregister("add"))
        self.assertEqual(reg.count(), 0)

    def test_handler_exception_is_captured(self):
        from chikki.tools import ToolRegistry
        reg = ToolRegistry()

        def boom(**kwargs):
            raise ValueError("exploded")

        reg.register("boom", "Always explodes", boom)
        res = reg.execute("boom")
        self.assertFalse(res["ok"])
        self.assertIn("exploded", res["error"])

    def test_builtin_tools_via_core(self):
        from tests.helpers import make_core
        core = make_core()
        try:
            reg = core.registry
            self.assertGreaterEqual(reg.count(), 55)
            names = set(reg.names())
            for needed in ("system_health", "calculate", "remember_fact", "recall_memory",
                           "list_skills", "learn_skill", "screen_capture", "open_app"):
                self.assertIn(needed, names)
            res = reg.execute("calculate", expression="6*7")
            self.assertTrue(res["ok"])
            self.assertIn("42", str(res["output"]))
            res = reg.execute("remember_fact", text="Boss likes testing", category="test")
            self.assertTrue(res["ok"])
            res = reg.execute("recall_memory", query="testing")
            self.assertTrue(res["ok"])
            self.assertIn("testing", str(res["output"]))
            res = reg.execute("system_health")
            self.assertTrue(res["ok"])
            res = reg.execute("list_skills")
            self.assertTrue(res["ok"])
            self.assertTrue(reg.search("volume up"))
        finally:
            core.stop()


if __name__ == "__main__":
    unittest.main()
