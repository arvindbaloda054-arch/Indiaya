"""In-HUD graphical settings screen: AI providers, voice, language and persona.

Rendered by the HUD (F2). Changes are persisted immediately to config.json.
"""
from __future__ import annotations

import pygame

from .personas import PERSONAS, get_persona

ACCENT = (64, 224, 255)
TEXT = (222, 240, 250)
MUTED = (120, 156, 176)
DIM = (70, 100, 120)
OK = (80, 220, 160)
SECRET_MASK = "•"

WINDOW_PRESETS = {"compact": (1024, 640), "normal": (1180, 720), "large": (1360, 840)}


def list_microphones():
    try:
        import speech_recognition as sr
        return list(sr.Microphone.list_microphone_names() or [])
    except Exception:
        return []


FIELDS = [
    ("section", "PERSONA"),
    ("persona", "Active persona", "choice", tuple(PERSONAS)),
    ("section", "VOICE"),
    ("voice_enabled", "Voice output", "bool"),
    ("voice_gender", "Voice gender", "choice", ("female", "male")),
    ("speech_rate", "Speech rate", "slider", (0.5, 2.0, 0.05)),
    ("speech_pitch", "Speech pitch", "slider", (0.5, 2.0, 0.05)),
    ("tts_volume", "Volume", "slider", (0.0, 1.0, 0.05)),
    ("wake_word_required", "Wake word ('Vani')", "bool"),
    ("section", "MICROPHONE"),
    ("mic_device_index", "Mic device", "mic"),
    ("ptt_enabled", "Hold-to-talk (global)", "bool"),
    ("ptt_hotkey", "Hold-to-talk hotkey", "text"),
    ("section", "LANGUAGE"),
    ("language", "Language", "choice", ("hinglish", "hindi", "english")),
    ("section", "WINDOW"),
    ("window_size", "Window size", "choice", tuple(WINDOW_PRESETS)),
    ("overlay_mode", "Compact overlay mode", "bool"),
    ("section", "AI BRAIN (API KEYS)"),
    ("gemini_api_key", "Gemini API key", "secret"),
    ("gemini_model", "Gemini model", "text"),
    ("openai_api_key", "OpenAI / compatible key", "secret"),
    ("openai_base_url", "OpenAI-compatible base URL", "text"),
    ("openai_model", "OpenAI model", "text"),
    ("openrouter_api_key", "OpenRouter API key", "secret"),
    ("openrouter_model", "OpenRouter model", "text"),
    ("provider_order", "Provider order (csv)", "text"),
    ("section", "VERCEL BACKEND"),
    ("backend_url", "Backend URL", "text"),
    ("backend_tts", "Neural voice via backend", "bool"),
    ("section", "UPDATES"),
    ("update_check", "Check on startup", "bool"),
    ("auto_update", "Auto-download updates", "bool"),
    ("auto_install_update", "Auto-install on exit", "bool"),
    ("section", "SYSTEM"),
    ("offline_mode", "Offline mode (no cloud)", "bool"),
]
ROWS = [f for f in FIELDS if f[0] != "section"]

def mask_secret(value: str) -> str:
    s = str(value or "")
    if not s:
        return "not set"
    tail = s[-4:] if len(s) > 4 else ""
    return SECRET_MASK * 8 + tail


class SettingsScreen:
    """Keyboard-driven settings overlay drawn on top of the HUD."""

    def __init__(self, config, core=None, audio=None, logger=None):
        self.config = config
        self.core = core
        self.audio = audio
        self.log = logger
        self.open = False
        self.index = 0
        self.editing = False
        self.buffer = ""
        self.saved_flash = 0.0
        self.message = ""

    # ------------------------------------------------------------------ state
    def _row(self):
        return ROWS[self.index]

    def toggle(self):
        self.open = not self.open
        self.editing = False
        self.saved_flash = 0.0
        self.message = ""
        self.index = max(0, min(self.index, len(ROWS) - 1))

    def _apply(self, key, value):
        try:
            self.config.set(key, value)
        except Exception as exc:
            self.message = f"Could not save: {exc}"
            return
        self.saved_flash = 1.4
        if key == "window_size":
            size = WINDOW_PRESETS.get(str(value))
            if size:
                self.config.set("hud_width", size[0])
                self.config.set("hud_height", size[1])
                self.message = f"Window resizing to {size[0]}x{size[1]}."
            return
        if key == "mic_device_index":
            self.message = "Mic device applies to the next voice session."
            return
        if key == "persona":
            if self.core is not None and hasattr(self.core, "set_persona"):
                try:
                    self.core.set_persona(value)
                except Exception:
                    pass
            return
        if key == "voice_gender" and self.audio is not None:
            try:
                self.audio.set_gender(value)
            except Exception:
                pass
        elif key == "voice_enabled" and self.audio is not None:
            try:
                self.audio.set_enabled(bool(value))
            except Exception:
                pass
        elif key == "speech_rate" and self.audio is not None:
            try:
                self.audio.set_rate(value)
            except Exception:
                pass
        elif key == "tts_volume" and self.audio is not None:
            try:
                self.audio.set_volume(value)
            except Exception:
                pass
        elif key == "speech_pitch" and self.audio is not None:
            try:
                self.audio.pitch = max(0.5, min(2.0, float(value)))
            except Exception:
                pass
        elif key in ("gemini_api_key","gemini_model","openai_api_key","openai_base_url","openai_model","openrouter_api_key","openrouter_model","provider_order","backend_url","offline_mode"):
            if self.core is not None and hasattr(self.core, "brain"):
                try:
                    self.core.brain.reload()
                    self.core._sync_state()
                except Exception:
                    pass
        elif key == "language":
            self.message = "Language applies to the next voice session."

    def _nudge(self, direction):
        key, _label, kind, *extra = self._row()
        value = self.config.get(key)
        if kind == "bool":
            self._apply(key, not bool(value))
        elif kind == "choice":
            options = extra[0]
            try:
                idx = options.index(str(value))
            except ValueError:
                idx = 0
            self._apply(key, options[(idx + direction) % len(options)])
        elif kind == "slider":
            lo, hi, step = extra[0]
            try:
                val = float(value if value is not None else lo) + direction * step
            except (TypeError, ValueError):
                val = lo
            val = max(lo, min(hi, round(val, 2)))
            self._apply(key, val)
        elif kind == "mic":
            try:
                current = int(value)
            except (TypeError, ValueError):
                current = -1
            options = [-1] + list(range(len(list_microphones())))
            try:
                pos = options.index(current)
            except ValueError:
                pos = 0
            self._apply(key, options[(pos + direction) % len(options)])

    def _activate(self):
        key, _label, kind, *extra = self._row()
        if kind in ("bool", "choice", "slider"):
            self._nudge(1)
            return
        self.editing = True
        self.buffer = str(self.config.get(key) or "")

    # ------------------------------------------------------------------ input
    def handle_key(self, event) -> str | None:
        """Handle a pygame KEYDOWN event. Returns 'close' when the screen closes."""
        if event.key == pygame.K_ESCAPE:
            if self.editing:
                self.editing = False
            else:
                self.open = False
                return "close"
            return None
        if self.editing:
            if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self._apply(self._row()[0], self.buffer.strip())
                self.editing = False
            elif event.key == pygame.K_BACKSPACE:
                self.buffer = self.buffer[:-1]
            elif event.unicode and event.unicode.isprintable() and event.key != pygame.K_TAB:
                self.buffer += event.unicode
            return None
        if event.key in (pygame.K_UP, pygame.K_k):
            self.index = (self.index - 1) % len(ROWS)
        elif event.key in (pygame.K_DOWN, pygame.K_j):
            self.index = (self.index + 1) % len(ROWS)
        elif event.key == pygame.K_LEFT:
            self._nudge(-1)
        elif event.key == pygame.K_RIGHT:
            self._nudge(1)
        elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            self._activate()
        return None

    def tick(self, dt):
        if self.saved_flash > 0:
            self.saved_flash = max(0.0, self.saved_flash - dt)

    # ------------------------------------------------------------------ draw
    def _display_lines(self):
        lines = []
        for field in FIELDS:
            if field[0] == "section":
                lines.append(("section", field[1]))
            else:
                lines.append(("row", ROWS.index(field)))
        return lines

    def _value_text(self, key, kind, *extra):
        value = self.config.get(key)
        if kind == "bool":
            return "ON" if value else "OFF", (OK if value else MUTED)
        if kind == "choice":
            if key == "window_size":
                size = WINDOW_PRESETS.get(str(value), (self.config.get("hud_width"), self.config.get("hud_height")))
                return f"{str(value).upper()} · {size[0]}x{size[1]}", TEXT
            return str(value or "").upper(), TEXT
        if kind == "mic":
            try:
                idx = int(value)
            except (TypeError, ValueError):
                idx = -1
            if idx < 0:
                return "DEFAULT", MUTED
            names = list_microphones()
            if 0 <= idx < len(names):
                return names[idx][:40], TEXT
            return f"DEVICE {idx}", MUTED
        if kind == "slider":
            lo, hi, _step = extra[0]
            try:
                val = float(value)
            except (TypeError, ValueError):
                val = lo
            return f"{val:.2f}", TEXT
        if kind == "secret":
            return mask_secret(value), (MUTED if not value else TEXT)
        text = str(value or "")
        shown = text if len(text) <= 46 else text[:22] + "…" + text[-20:]
        return shown or "not set", (MUTED if not text else TEXT)

    def draw(self, hud):
        W, H = hud.W, hud.H
        w, h = min(880, W - 60), min(660, H - 60)
        rect = pygame.Rect((W - w) // 2, (H - h) // 2, w, h)
        dim = pygame.Surface((W, H), pygame.SRCALPHA)
        dim.fill((0, 0, 0, 175))
        hud.screen.blit(dim, (0, 0))
        hud._draw_panel(rect, "SETTINGS // CONTROL MATRIX", ACCENT, alpha=246)

        persona = get_persona(self.config.get("persona"))
        hud._text(f"PERSONA: {persona.display_name.upper()} · {persona.tagline}", (rect.left + 20, rect.top + 38),
                  11, ACCENT, mono=True)

        lines = self._display_lines()
        sel_line = next(i for i, ln in enumerate(lines) if ln[0] == "row" and ln[1] == self.index)
        row_h = 22
        top = rect.top + 62
        view_h = rect.bottom - 96 - top
        max_lines = max(4, view_h // row_h)
        start = max(0, min(sel_line - max_lines // 2, len(lines) - max_lines))
        x_label = rect.left + 26
        x_value = rect.left + int(w * 0.52)
        y = top
        for pos in range(start, min(len(lines), start + max_lines)):
            kind, payload = lines[pos]
            if kind == "section":
                hud._text(payload, (x_label, y + 6), 11, ACCENT, bold=True, mono=True)
                pygame.draw.line(hud.screen, (30, 60, 74), (x_label + 110, y + 12), (rect.right - 26, y + 12), 1)
                y += row_h
                continue
            field = ROWS[payload]
            key, label, fkind, *extra = field
            selected = payload == self.index
            if selected:
                bar = pygame.Rect(rect.left + 14, y, w - 28, row_h - 3)
                s = pygame.Surface((bar.w, bar.h), pygame.SRCALPHA)
                s.fill((*ACCENT, 26))
                hud.screen.blit(s, bar.topleft)
                pygame.draw.rect(hud.screen, ACCENT, bar, 1)
            hud._text(label, (x_label, y + 4), 13, TEXT if selected else MUTED)
            if selected and self.editing:
                view_start = max(0, len(self.buffer) - 40)
                shown = self.buffer[view_start:]
                cursor = "█" if int(pygame.time.get_ticks() / 400) % 2 == 0 else " "
                hud._text(shown + cursor, (x_value, y + 4), 12, ACCENT, mono=True,
                          max_w=rect.right - 30 - x_value)
                hud._text("ENTER: SAVE · ESC: CANCEL", (rect.right - 26, y + 4), 9, DIM, mono=True,
                          anchor="topright")
            else:
                value_text, color = self._value_text(key, fkind, *extra)
                hud._text(value_text, (x_value, y + 4), 12, color, mono=True,
                          max_w=rect.right - 30 - x_value)
            y += row_h

        footer_y = rect.bottom - 52
        hud._text("↑/↓ NAVIGATE · ←/→ CHANGE · ENTER EDIT/TOGGLE · ESC CLOSE", (x_label, footer_y),
                  10, DIM, mono=True)
        hud._text("AI keys are stored locally in config.json on this PC. Vercel backend is optional. "
                  "PC control, memory, HUD and Python work offline.",
                  (x_label, footer_y + 16), 10, MUTED, mono=True, max_w=w - 40)
        if self.saved_flash > 0:
            hud._text("SAVED ✓", (rect.right - 26, footer_y), 11, OK, bold=True, mono=True,
                      anchor="topright")
        if self.message:
            hud._text(self.message, (rect.right - 26, footer_y + 16), 10, ACCENT, mono=True,
                      anchor="topright")
