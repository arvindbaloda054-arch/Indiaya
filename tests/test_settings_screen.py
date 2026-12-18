"""Tests for the in-HUD graphical settings screen."""
import unittest

import pygame

from chikki.settings_screen import ROWS, SettingsScreen, mask_secret
from tests.helpers import make_config, make_core


def key(k, unicode=""):
    return pygame.event.Event(pygame.KEYDOWN, key=k, unicode=unicode)


def row_index(field_key):
    return next(i for i, row in enumerate(ROWS) if row[0] == field_key)


class SecretMaskTests(unittest.TestCase):
    def test_secret_is_masked(self):
        secret = "sk-1234567890abcd"
        masked = mask_secret(secret)
        self.assertNotIn(secret, masked)
        self.assertNotIn("1234", masked)
        self.assertTrue(masked.endswith("abcd"))
        self.assertEqual(mask_secret(""), "not set")


class SettingsScreenTests(unittest.TestCase):
    def setUp(self):
        self.core = make_core()
        self.config = self.core.config
        self.settings = SettingsScreen(self.config, core=self.core, audio=self.core.audio)

    def _select(self, field_key):
        self.settings.index = row_index(field_key)

    def test_toggle_open_close(self):
        self.settings.toggle()
        self.assertTrue(self.settings.open)
        result = self.settings.handle_key(key(pygame.K_ESCAPE))
        self.assertEqual(result, "close")
        self.assertFalse(self.settings.open)

    def test_bool_toggle_persists(self):
        self._select("voice_enabled")
        before = bool(self.config.get("voice_enabled"))
        self.settings.handle_key(key(pygame.K_RIGHT))
        self.assertNotEqual(bool(self.config.get("voice_enabled")), before)
        self.assertEqual(bool(self.core.audio.enabled), bool(self.config.get("voice_enabled")))

    def test_choice_cycles_and_persona_applies(self):
        self._select("persona")
        self.config.set("persona", "vani", persist=False)
        self.settings.handle_key(key(pygame.K_RIGHT))
        self.assertEqual(self.config.get("persona"), "chikki")
        self.assertEqual(self.config.get("voice_gender"), "male")
        self.assertEqual(self.core.audio.gender, "male")

    def test_slider_changes(self):
        self._select("speech_rate")
        self.config.set("speech_rate", 1.0, persist=False)
        self.settings.handle_key(key(pygame.K_RIGHT))
        self.assertGreater(float(self.config.get("speech_rate")), 1.0)

    def test_text_editing_saves(self):
        self._select("backend_url")
        self.settings.handle_key(key(pygame.K_RETURN))
        self.assertTrue(self.settings.editing)
        self.settings.buffer = "https://indiaya.vercel.app"
        self.settings.handle_key(key(pygame.K_RETURN))
        self.assertFalse(self.settings.editing)
        self.assertEqual(self.config.get("backend_url"), "https://indiaya.vercel.app")

    def test_no_api_key_fields_in_ui(self):
        keys = [row[0] for row in ROWS]
        self.assertFalse([k for k in keys if "api_key" in k or k.endswith("_key")])
        self.assertIn("backend_url", keys)
        self.assertIn("persona", keys)
        self.assertIn("language", keys)

    def test_escape_cancels_edit_without_saving(self):
        self._select("backend_url")
        original = self.config.get("backend_url")
        self.settings.handle_key(key(pygame.K_RETURN))
        self.settings.buffer = "https://changed.example"
        self.settings.handle_key(key(pygame.K_ESCAPE))
        self.assertFalse(self.settings.editing)
        self.assertEqual(self.config.get("backend_url"), original)


class SettingsRenderTests(unittest.TestCase):
    def test_draw_renders_on_hud(self):
        from chikki.hud import HudApp
        core = make_core()
        hud = HudApp(core.state, core.audio, core.config, core=core, skip_intro=True)
        try:
            settings = SettingsScreen(core.config, core=core, audio=core.audio)
            settings.open = True
            hud.screen.fill((0, 0, 0))
            settings.draw(hud)
        finally:
            hud.close()


if __name__ == "__main__":
    unittest.main()
