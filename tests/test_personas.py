"""Tests for the Indiaya dual-persona system (Vani female / Chikki male)."""
import unittest

from chikki import APP_NAME
from chikki.brain import Brain
from chikki.config import DEFAULTS
from chikki.personas import (CHIKKI, DEFAULT_PERSONA, PERSONAS, VANI, all_wake_words,
                             get_persona, match_wake_word)
from chikki.voice import VoiceLoop
from tests.helpers import make_config, make_core


class PersonaRegistryTests(unittest.TestCase):
    def test_india_branding(self):
        self.assertEqual(APP_NAME, "Indiaya")

    def test_two_personas_with_genders(self):
        self.assertEqual(set(PERSONAS), {"vani", "chikki"})
        self.assertEqual(VANI.gender, "female")
        self.assertEqual(CHIKKI.gender, "male")
        self.assertEqual(VANI.origin, "India")

    def test_default_persona(self):
        self.assertEqual(get_persona(None).key, DEFAULT_PERSONA)
        self.assertEqual(get_persona("").key, DEFAULT_PERSONA)
        self.assertEqual(get_persona("unknown").key, DEFAULT_PERSONA)
        self.assertEqual(DEFAULTS["persona"], DEFAULT_PERSONA)

    def test_wake_words_cover_both_names(self):
        words = all_wake_words("chikki", "vani,chikki,indiaya")
        for expected in ("vani", "chikki", "indiaya"):
            self.assertIn(expected, words)

    def test_match_wake_word(self):
        self.assertEqual(match_wake_word("Vani, YouTube kholo").key, "vani")
        self.assertEqual(match_wake_word("chikki take a screenshot").key, "chikki")
        self.assertEqual(match_wake_word("indiaya time kya hua").key, DEFAULT_PERSONA)
        self.assertIsNone(match_wake_word("just random chatter"))


class PersonaWiringTests(unittest.TestCase):
    def test_voice_loop_accepts_both_names(self):
        cfg = make_config(wake_word="chikki", wake_word_required=True)
        cfg.set("wake_words", "vani,chikki,indiaya", persist=False)
        voice = VoiceLoop(cfg, make_core())
        self.assertEqual(voice._extract_wake_command("Vani, open YouTube"), "open YouTube")
        self.assertEqual(voice._extract_wake_command("Chikki take a screenshot"), "take a screenshot")
        self.assertIsNone(voice._extract_wake_command("open YouTube"))

    def test_core_switch_persona(self):
        core = make_core()
        res = core.set_persona("chikki")
        self.assertTrue(res["ok"])
        self.assertEqual(core.config.get("persona"), "chikki")
        self.assertEqual(core.config.get("voice_gender"), "male")
        res = core.set_persona("vani")
        self.assertTrue(res["ok"])
        self.assertEqual(core.config.get("persona"), "vani")
        self.assertEqual(core.audio.gender, "female")
        self.assertFalse(core.set_persona("robot")["ok"])

    def test_persona_switch_command(self):
        core = make_core()
        core.handle_command("switch to chikki")
        self.assertEqual(core.config.get("persona"), "chikki")
        core.handle_command("vani mode")
        self.assertEqual(core.config.get("persona"), "vani")

    def test_brain_prompt_follows_persona(self):
        cfg = make_config(persona="vani")
        prompt = Brain(cfg).persona_prompt()
        self.assertIn("Vani", prompt)
        self.assertIn("Indiaya", prompt)
        cfg.set("persona", "chikki", persist=False)
        prompt = Brain(cfg).persona_prompt()
        self.assertIn("Chikki", prompt)
        self.assertNotIn("You are Vani", prompt)


if __name__ == "__main__":
    unittest.main()
