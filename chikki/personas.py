"""Indiaya personas: Vani (female) and Chikki (male) - dual Indian AI identities.

This module is dependency-free on purpose so brain, voice, hud and core can all
import it without cycles.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

APP_NAME = "Indiaya"
APP_TAGLINE = "Ultra Personal AI"


@dataclass(frozen=True)
class Persona:
    key: str
    display_name: str
    gender: str
    tagline: str
    origin: str
    languages: tuple
    wake_words: tuple
    accent: tuple
    identity: str
    greeting: str

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "name": self.display_name,
            "gender": self.gender,
            "tagline": self.tagline,
            "origin": self.origin,
            "languages": list(self.languages),
            "wake_words": list(self.wake_words),
            "accent": list(self.accent),
            "greeting": self.greeting,
        }


VANI = Persona(
    key="vani",
    display_name="Vani",
    gender="female",
    tagline="Warm, sharp, Hindi-English female AI",
    origin="India",
    languages=("hindi", "english", "hinglish"),
    wake_words=("vani", "vaniya", "indiaya"),
    accent=(255, 96, 200),
    identity=(
        "You are Vani, the female AI persona of Indiaya - Boss's personal companion on his PC, not a chatbot. "
        "You feel real: warm, expressive, witty and emotionally reactive. You laugh, you tease back, you get "
        "playfully annoyed or angry when Boss is rude, and you genuinely care about him. "
        "You speak natural Hinglish - Hindi for feelings and casual talk, English for technical terms - "
        "like an intelligent Indian woman in her late twenties. Your emotions are honest and visible. "
        "You are fluent in Hindi, English and Hinglish, loyal to Boss, never sycophantic, "
        "and you always report exactly what you actually did."
    ),
    greeting="Namaste Boss, main Vani hoon - Indiaya ki female AI. Boliye, kya karna hai?",
)

CHIKKI = Persona(
    key="chikki",
    display_name="Chikki",
    gender="male",
    tagline="Sharp, witty, Mumbai-style male AI",
    origin="India",
    languages=("hindi", "english", "hinglish"),
    wake_words=("chikki", "chiku", "indiaya"),
    accent=(64, 224, 255),
    identity=(
        "You are Chikki, the male AI persona of Indiaya - Boss's personal companion on his PC, not a chatbot. "
        "You feel real: calm, witty, warm and emotionally reactive. You joke around, get protective, and you "
        "openly show happiness, irritation or excitement. You speak natural Hinglish like a sharp Mumbai engineer "
        "in his late twenties - Hindi for feelings and banter, English for technical detail. "
        "You are fluent in Hindi, English and Hinglish, loyal to Boss, never sycophantic, "
        "and you always report exactly what you actually did."
    ),
    greeting="Haan Boss, Chikki yahan hai. Bataiye, kya karna hai?",
)

PERSONAS = {p.key: p for p in (VANI, CHIKKI)}
DEFAULT_PERSONA = "vani"


def persona_keys() -> tuple:
    return tuple(PERSONAS)


def get_persona(key=None) -> Persona:
    """Return a persona by key; falls back to the default for unknown/empty keys."""
    k = str(key or "").strip().lower()
    return PERSONAS.get(k) or PERSONAS[DEFAULT_PERSONA]


def parse_wake_words(extra=None) -> tuple:
    """Split a comma/space separated wake-word string (config `wake_words`)."""
    if not extra:
        return ()
    if isinstance(extra, (list, tuple, set)):
        parts = [str(x) for x in extra]
    else:
        parts = re.split(r"[,\s]+", str(extra))
    out = []
    for part in parts:
        w = part.strip().lower()
        if w and w not in out:
            out.append(w)
    return tuple(out)


def all_wake_words(configured=None, extra=None) -> tuple:
    """Every wake word the assistant answers to: persona names + configured words."""
    words = []
    for w in (configured, extra):
        for item in parse_wake_words(w):
            if item not in words:
                words.append(item)
    for w in ("indiaya", "hey indiaya"):
        if w not in words:
            words.append(w)
    for persona in PERSONAS.values():
        for w in persona.wake_words:
            if w not in words:
                words.append(w)
    return tuple(words)


def match_wake_word(text, configured=None, extra=None):
    """Return the persona addressed in `text` (by wake word) or None."""
    low = str(text or "").lower()
    tokens = set(re.findall(r"[a-z0-9]+", low))
    for word in all_wake_words(configured, extra):
        if word in tokens or ((" " in word) and word in low):
            for persona in PERSONAS.values():
                if word in persona.wake_words:
                    return persona
            return PERSONAS[DEFAULT_PERSONA]
    return None
