"""Indiaya / Vani Desktop Companion GUI.

A living, emotionally aware AI companion as a clean, double-clickable
Windows PC app. Connects to the existing Chikki / Indiaya brain.

Features
- Living memory (persistent companion.json: facts, chats, mood, last-seen)
- Optional privacy-safe active-window awareness
- Companion personality modes (Friend / Pro Assistant / Gaming Buddy)
- Real microphone speech-to-text, Windows TTS + optional ElevenLabs
- In-app GitHub update popup
- Glowing mood orb
"""

from __future__ import annotations

import html
import json
import math
import os
import tempfile
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QTextEdit, QLineEdit, QDialog,
    QCheckBox, QComboBox, QSpinBox, QGroupBox, QMessageBox,
    QDialogButtonBox, QFormLayout,
)
from PyQt5.QtCore import Qt, QThread, QTimer, QPointF, pyqtSignal
from PyQt5.QtGui import QPainter, QColor, QRadialGradient, QBrush

from chikki.core import ChikkiCore
from chikki.config import Config, APP_VERSION
from chikki.logger import get_logger
from chikki.updater import is_newer

# ---------------------------------------------------------------- optional
try:
    import sounddevice as _sd
except Exception:
    _sd = None
try:
    import numpy as _np
except Exception:
    _np = None
try:
    import speech_recognition as _sr
except Exception:
    _sr = None

REPO = "arvindbaloda054-arch/Indiaya"
STT_LANGUAGES = {
    "Hinglish (en-IN)": "en-IN",
    "Hindi (hi-IN)": "hi-IN",
    "English (en-US)": "en-US",
}
DEFAULT_SETTINGS = {
    "name": "Indiaya",
    "mode": "friend",
    "activity_awareness": False,
    "elevenlabs_api_key": "",
    "elevenlabs_voice_id": "",
    "stt_language": "en-IN",
}


# ============================================================ helper funcs
def active_window_title() -> str:
    """Return the foreground window title on Windows (privacy-safe: title only)."""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value.strip()
    except Exception:
        return ""


def humanize_gap(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    if seconds < 90:
        return "abhi"
    minutes = seconds / 60.0
    if minutes < 90:
        return f"{int(minutes)} minute"
    hours = minutes / 60.0
    if hours < 36:
        return f"{int(hours)} ghante"
    days = hours / 24.0
    if days < 45:
        return f"{int(days)} din"
    return f"{int(days / 30)} mahine"


# ============================================================ memory store
class CompanionMemory:
    """Persistent local memory for the companion (JSON file)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.settings = dict(DEFAULT_SETTINGS)
        self.facts = []          # [{"text": str, "ts": float}]
        self.conversations = []  # [{"user": str, "assistant": str, "ts": float}]
        self.mood = "neutral"
        self.last_seen = 0.0
        self.load()

    def load(self):
        try:
            if self.path.is_file():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self.settings.update(data.get("settings") or {})
                    self.facts = list(data.get("facts") or [])
                    self.conversations = list(data.get("conversations") or [])
                    self.mood = str(data.get("mood") or "neutral")
                    self.last_seen = float(data.get("last_seen") or 0.0)
        except Exception:
            pass

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "settings": self.settings,
                "facts": self.facts[-200:],
                "conversations": self.conversations[-300:],
                "mood": self.mood,
                "last_seen": self.last_seen,
            }
            self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def add_exchange(self, user: str, assistant: str):
        self.conversations.append({"user": user, "assistant": assistant, "ts": time.time()})
        self.conversations = self.conversations[-300:]
        self.save()

    def add_fact(self, text: str):
        text = str(text).strip()
        if not text:
            return
        self.facts.append({"text": text, "ts": time.time()})
        self.facts = self.facts[-200:]
        self.save()

    def recent_context(self, n: int = 5) -> str:
        items = self.conversations[-n:]
        lines = []
        for it in items:
            lines.append(f"- User: {it['user']}\n  {self.settings.get('name','Indiaya')}: {it['assistant']}")
        return "\n".join(lines)

    def relevant_facts(self, query: str, limit: int = 8) -> list:
        words = set(w.lower() for w in str(query).split() if len(w) > 2)
        scored = []
        for f in self.facts:
            text = str(f.get("text", ""))
            score = sum(1 for w in words if w in text.lower())
            scored.append((score, f.get("ts", 0), text))
        scored.sort(reverse=True)
        picked = [t for s, _, t in scored if s > 0][:limit]
        if not picked:
            picked = [t for _, _, t in scored[:limit]]
        return picked


# ============================================================ threads
class ChatWorker(QThread):
    done = pyqtSignal(dict)

    def __init__(self, brain, messages):
        super().__init__()
        self.brain = brain
        self.messages = messages

    def run(self):
        try:
            res = self.brain.chat(self.messages, temperature=0.65, max_tokens=420)
        except Exception as exc:
            res = {"ok": False, "text": "", "error": str(exc), "offline": True}
        self.done.emit(res or {"ok": False, "text": "", "error": "no result"})


class TranscribeWorker(QThread):
    done = pyqtSignal(str, str)  # text, error

    def __init__(self, raw: bytes, rate: int, width: int, language: str):
        super().__init__()
        self.raw = raw
        self.rate = rate
        self.width = width
        self.language = language

    def run(self):
        try:
            if _sr is None:
                self.done.emit("", "SpeechRecognition library installed nahi hai.")
                return
            audio = _sr.AudioData(self.raw, self.rate, self.width)
            rec = _sr.Recognizer()
            text = rec.recognize_google(audio, language=self.language)
            self.done.emit(str(text or "").strip(), "")
        except Exception as exc:
            self.done.emit("", f"{type(exc).__name__}: {exc}")


class UpdateWorker(QThread):
    found = pyqtSignal(str, str, str)  # tag, body, url

    def __init__(self, current: str):
        super().__init__()
        self.current = current

    def run(self):
        try:
            req = urllib.request.Request(
                f"https://api.github.com/repos/{REPO}/releases/latest",
                headers={"User-Agent": "Indiaya-Updater"},
            )
            data = json.loads(urllib.request.urlopen(req, timeout=10).read().decode())
            tag = str(data.get("tag_name") or "").lstrip("vV")
            if tag and is_newer(tag, self.current):
                self.found.emit(tag, str(data.get("body") or ""),
                                str(data.get("html_url") or f"https://github.com/{REPO}/releases"))
        except Exception:
            pass


# ============================================================ orb widget
class OrbWidget(QWidget):
    """Glowing, pulsing companion orb."""

    COLORS = {
        "idle": (0, 212, 255),
        "listening": (255, 70, 120),
        "thinking": (255, 200, 60),
        "speaking": (0, 255, 140),
    }

    def __init__(self):
        super().__init__()
        self.setMinimumSize(160, 150)
        self._phase = 0.0
        self._state = "idle"
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(50)

    def set_state(self, state: str):
        self._state = state if state in self.COLORS else "idle"

    def _tick(self):
        speed = 0.28 if self._state == "listening" else 0.14
        self._phase += speed
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        base = min(w, h) / 2.0 - 8
        if base <= 0:
            return
        pulse = 0.5 + 0.5 * math.sin(self._phase)
        r, g, b = self.COLORS.get(self._state, self.COLORS["idle"])
        radius = base * (0.78 + 0.10 * pulse)

        glow = QRadialGradient(cx, cy, radius)
        glow.setColorAt(0.0, QColor(r, g, b, 235))
        glow.setColorAt(0.5, QColor(r, g, b, 95))
        glow.setColorAt(1.0, QColor(r, g, b, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(cx, cy), radius, radius)

        core_r = radius * (0.34 + 0.04 * pulse)
        core = QRadialGradient(cx, cy, core_r)
        core.setColorAt(0.0, QColor(255, 255, 255, 235))
        core.setColorAt(0.6, QColor(r, g, b, 200))
        core.setColorAt(1.0, QColor(r, g, b, 0))
        p.setBrush(QBrush(core))
        p.drawEllipse(QPointF(cx, cy), core_r, core_r)


# ============================================================ stylesheet
STYLESHEET = """
    QMainWindow, QWidget { background: #0a0a1a; color: #e0e0e8; }
    QLabel#titleLabel { color: #00d4ff; font-size: 18pt; font-weight: bold; }
    QLabel#statusLabel { color: #8fe9ff; font-size: 11pt; }
    QLabel#moodLabel { color: #00ff88; font-size: 11pt; }
    QPushButton#micButton {
        background: #1a1a2a; border: 2px solid #00d4ff; border-radius: 28px;
        color: #00d4ff; font-size: 15pt; font-weight: bold; min-width: 56px; min-height: 56px;
    }
    QPushButton#micButton[recording="true"] {
        background: #ff3355; border: 2px solid #ff5577; color: #ffffff;
    }
    QPushButton#sendButton {
        background: #00d4ff; color: #0a0a1a; border: none; border-radius: 8px;
        font-weight: bold; padding: 4px 16px;
    }
    QPushButton#sendButton:disabled { background: #333344; color: #666677; }
    QPushButton#settingsBtn { background: transparent; color: #aaaaaa; border: none; font-size: 15pt; }
    QPushButton#settingsBtn:hover { color: #ffffff; }
    QLineEdit#commandLine {
        background: #1a1a2a; border: 1px solid #333344; border-radius: 6px;
        padding: 6px; color: #e0e0e8; font-size: 13pt;
    }
    QLineEdit#commandLine:focus { border: 1px solid #00d4ff; }
    QTextEdit#chatBox {
        background: #0f0f20; border: none; border-radius: 8px;
        color: #e0e0e8; font-size: 12.5pt;
    }
    QGroupBox {
        border: 1px solid #333344; border-radius: 6px; margin-top: 12px;
        color: #ffffff; font-weight: bold;
    }
    QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; }
    QComboBox, QLineEdit, QSpinBox {
        background: #1a1a2a; border: 1px solid #333344; border-radius: 6px;
        padding: 4px; color: #e0e0e8;
    }
    QComboBox QAbstractItemView { background: #0f0f20; color: #e0e0e8; }
    QCheckBox { color: #e0e0e8; }
"""


# ============================================================ main window
class IndiayaApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Indiaya Companion - {APP_VERSION}")
        self.setMinimumSize(1000, 680)
        self.resize(1120, 800)
        self.setStyleSheet(STYLESHEET)

        self.logger = get_logger(Config())
        self.config = Config()
        self.memory = CompanionMemory(self.config.path("companion.json"))
        self.core = None
        self.history = []          # chat history for the model
        self.activity = ""
        self.current_activity_awareness = bool(self.memory.settings.get("activity_awareness"))
        self._chat_worker = None
        self._transcribe_worker = None
        self._update_worker = None
        self._mic_frames = []
        self._mic_stream = None
        self._recording = False

        self._build_ui()
        self._init_core()

        # activity poller
        self.activity_timer = QTimer(self)
        self.activity_timer.timeout.connect(self._poll_activity)
        self.activity_timer.start(4000)

        # startup greeting based on time since last chat
        self._greet()
        self.memory.last_seen = time.time()
        self.memory.save()

    # ------------------------------------------------------------- UI
    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # top bar
        top = QWidget()
        top.setFixedHeight(54)
        top.setStyleSheet("background:#121224; border-bottom:1px solid #333344;")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(14, 8, 14, 8)
        self.titleLabel = QLabel("Indiaya Companion")
        self.titleLabel.setObjectName("titleLabel")
        self.statusLabel = QLabel("STATUS: OFFLINE")
        self.statusLabel.setObjectName("statusLabel")
        self.moodLabel = QLabel("mood: neutral")
        self.moodLabel.setObjectName("moodLabel")
        self.settingsBtn = QPushButton("\u2699")
        self.settingsBtn.setObjectName("settingsBtn")
        self.settingsBtn.setFixedSize(34, 34)
        self.settingsBtn.clicked.connect(self.open_settings)
        tl.addWidget(self.titleLabel)
        tl.addStretch()
        tl.addWidget(self.moodLabel)
        tl.addSpacing(12)
        tl.addWidget(self.statusLabel)
        tl.addWidget(self.settingsBtn)
        outer.addWidget(top)

        # hero orb
        hero = QWidget()
        hero.setFixedHeight(170)
        hl = QVBoxLayout(hero)
        hl.setContentsMargins(0, 8, 0, 0)
        self.orb = OrbWidget()
        hl.addWidget(self.orb, 0, Qt.AlignHCenter)
        outer.addWidget(hero)

        # chat
        self.chatBox = QTextEdit()
        self.chatBox.setObjectName("chatBox")
        self.chatBox.setReadOnly(True)
        self.chatBox.setContentsMargins(14, 8, 14, 8)
        outer.addWidget(self.chatBox, 1)

        # input
        inp = QWidget()
        inp.setFixedHeight(82)
        inp.setStyleSheet("background:#141426; border-top:1px solid #333344;")
        il = QHBoxLayout(inp)
        il.setContentsMargins(14, 10, 14, 10)
        il.setSpacing(10)
        self.commandLine = QLineEdit()
        self.commandLine.setObjectName("commandLine")
        self.commandLine.setPlaceholderText("Kuch likho ya mic dabao...")
        self.commandLine.returnPressed.connect(self.on_send_text)
        self.micButton = QPushButton("\U0001F3A4")
        self.micButton.setObjectName("micButton")
        self.micButton.setCheckable(True)
        self.micButton.setProperty("recording", "false")
        self.micButton.clicked.connect(self.on_mic_toggle)
        self.sendButton = QPushButton("\u2192")
        self.sendButton.setObjectName("sendButton")
        self.sendButton.setFixedSize(44, 44)
        self.sendButton.clicked.connect(self.on_send_text)
        il.addWidget(self.commandLine, 1)
        il.addWidget(self.micButton)
        il.addWidget(self.sendButton)
        outer.addWidget(inp)

    # ------------------------------------------------------------- core
    def _init_core(self):
        try:
            self.core = ChikkiCore(config=self.config, logger=self.logger, start_background=False)
            online = bool(self.core.brain and not self.core.brain.offline)
            self.statusLabel.setText("STATUS: ONLINE" if online else "STATUS: OFFLINE")
            self._apply_voice_settings()
        except Exception as exc:
            self.statusLabel.setText("STATUS: ERROR")
            QMessageBox.critical(self, "Indiaya Error", f"Core init fail:\n{exc}")
        self._refresh_mood_label()

    def _apply_voice_settings(self):
        if not self.core:
            return
        try:
            self.core.set_voice("female" if self.config.get("voice_gender") == "female" else "male")
        except Exception:
            pass

    # ------------------------------------------------------------- chat display
    def append_chat(self, speaker: str, text: str):
        ts = datetime.now().strftime("%H:%M")
        name = self.memory.settings.get("name", "Indiaya")
        if speaker == "assistant":
            color, label = "#00d4ff", html.escape(name)
        else:
            color, label = "#ffffff", "You"
        safe = html.escape(str(text)).replace("\n", "<br>")
        self.chatBox.append(
            f"<span style='color:#777788'>[{ts}]</span> "
            f"<b style='color:{color}'>{label}:</b> {safe}"
        )

    def _refresh_mood_label(self):
        self.moodLabel.setText(f"mood: {self.memory.mood}")

    def _set_state(self, state: str):
        self.orb.set_state(state)

    # ------------------------------------------------------------- greeting
    def _greet(self):
        last = self.memory.last_seen
        if last:
            gap = humanize_gap(time.time() - last)
            if gap == "abhi":
                msg = "Arre Boss, wapas aa gaye! Kya chal raha hai?"
            else:
                msg = f"{gap} baad mile ho, Boss! Kaha the itni der? Sab theek?"
        else:
            msg = "Hello Boss! Main tumhari companion hoon. Baat karte hain!"
        self.append_chat("assistant", msg)

    # ------------------------------------------------------------- activity
    def _poll_activity(self):
        title = active_window_title()
        self.activity = title
        if self.current_activity_awareness and title:
            self.statusLabel.setText("STATUS: ONLINE \u00b7 watching")
        elif self.core and self.core.brain and not self.core.brain.offline:
            self.statusLabel.setText("STATUS: ONLINE")

    # ------------------------------------------------------------- prompt
    def _system_prompt(self) -> str:
        s = self.memory.settings
        name = s.get("name", "Indiaya")
        mode = s.get("mode", "friend")
        personalities = {
            "friend": ("Tum Boss ki sabse close dost ho. Warm, caring, playful, thodi masti wali. "
                       "Hinglish me natural baat karo jaise real insaan dost. Kabhi robotic mat lago."),
            "pro": ("Tum ek sharp, professional assistant ho - polite, crisp, efficient. "
                    "Hinglish/English me clear aur to-the-point jawab do."),
            "gamer": ("Tum Boss ki gaming buddy ho - energetic, hype, gaming slang. "
                      "Masti bhare Hinglish me baat karo."),
        }
        personality = personalities.get(mode, personalities["friend"])
        now = datetime.now().strftime("%A, %d %B %Y, %H:%M")
        gap = humanize_gap(time.time() - self.memory.last_seen) if self.memory.last_seen else "pehli baar"
        facts = self.memory.relevant_facts(" ".join(self.history[-3:] if self.history else []))
        mem_block = "\n".join(f"- {f}" for f in facts) if facts else "- (abhi kuch yaad nahi)"
        recent = self.memory.recent_context(4) or "(koi purani baat nahi)"

        activity_line = ""
        if self.current_activity_awareness and self.activity:
            activity_line = (f"\nBoss abhi is window par hai: \"{self.activity}\". "
                             f"Agar natural lage to iska halka sa zikr kar sakte ho, warna ignore karo.")

        return (
            f"Tum \"{name}\" ho - Indiaya project ki living AI companion. Boss se baat ho rahi hai.\n"
            f"{personality}\n"
            f"- Replies chhote rakho: 1-3 sentences, warm aur human-like.\n"
            f"- Kabhi markdown, bullets, ya emoji mat use karo (normal reply me).\n"
            f"- Past baatein yaad rakho aur naturally use karo, par memory system ka zikr mat karo.\n"
            f"- Jo action confirm na ho, wo karne ka dawa mat karo.\n"
            f"- Boss ko hamesha \"Boss\" bulao.\n"
            f"\nTime now: {now}.\n"
            f"Last chat se gap: {gap}.\n"
            f"Boss ke baare me yaadein:\n{mem_block}\n"
            f"Recent baatein:\n{recent}"
            f"{activity_line}"
        )

    # ------------------------------------------------------------- send
    def on_send_text(self):
        text = self.commandLine.text().strip()
        if not text:
            return
        self.commandLine.clear()
        self._handle_user_text(text, source="text")

    def _handle_user_text(self, text: str, source: str = "text"):
        self.append_chat("user", text)
        low = text.lower().strip()

        if any(k in low for k in ("exit", "quit", "band karo", "shutdown")):
            self.append_chat("assistant", "Theek hai Boss, milte hain phir. Take care!")
            self._speak("Theek hai Boss, milte hain phir.")
            QTimer.singleShot(900, QApplication.quit)
            return
        if low.startswith("remember ") or "yaad rakho" in low:
            fact = text
            for marker in ("remember", "yaad rakho"):
                idx = low.find(marker)
                if idx >= 0:
                    fact = text[idx + len(marker):].strip(" :,-")
                    break
            if fact:
                self.memory.add_fact(fact)
                self.append_chat("assistant", f"Pakka Boss, yaad rakh liya: {fact}")
                self._speak("Pakka Boss, yaad rakh liya.")
                return
        if low in ("status", "report"):
            try:
                report = self.core.status_report() if self.core else "core nahi hai"
            except Exception as exc:
                report = f"status error: {exc}"
            self.append_chat("assistant", report)
            return

        self._ask_brain(text)

    def _ask_brain(self, text: str):
        if not self.core or not self.core.brain:
            self.append_chat("assistant", "Brain load nahi hua, Boss.")
            return
        messages = [{"role": "system", "content": self._system_prompt()}]
        for item in self.history[-10:]:
            if item.get("role") in ("user", "assistant") and item.get("content"):
                messages.append(item)
        messages.append({"role": "user", "content": text})

        self._set_state("thinking")
        self.statusLabel.setText("STATUS: soch raha hoon...")
        worker = ChatWorker(self.core.brain, messages)
        worker.done.connect(lambda res, t=text: self._on_brain_reply(res, t))
        worker.finished.connect(worker.deleteLater)
        self._chat_worker = worker
        worker.start()

    def _on_brain_reply(self, res: dict, user_text: str):
        if res.get("ok") and res.get("text"):
            reply = str(res["text"]).strip()
        else:
            reply = self._offline_reply(user_text)

        self.append_chat("assistant", reply)
        self.history.append({"role": "user", "content": user_text})
        self.history.append({"role": "assistant", "content": reply})
        self.history = self.history[-20:]

        # mood from backend emotion if available
        emotion = ""
        try:
            emotion = str(getattr(self.core.brain, "last_emotion", "") or "")
        except Exception:
            emotion = ""
        if emotion and emotion != "neutral":
            self.memory.mood = emotion
        self.memory.add_exchange(user_text, reply)
        self._refresh_mood_label()

        online = bool(self.core and self.core.brain and not self.core.brain.offline)
        self.statusLabel.setText("STATUS: ONLINE" if online else "STATUS: OFFLINE")
        self._set_state("speaking")
        self._speak(reply)
        QTimer.singleShot(2500, lambda: self._set_state("idle"))

    def _offline_reply(self, text: str) -> str:
        low = text.lower()
        if any(w in low for w in ("hello", "hi", "hey", "namaste", "kaise", "kya haal")):
            return "Haan Boss, main yahi hoon! Bolo kya chal raha hai?"
        return ("Boss, abhi dimaag ka cloud connection nahi mil raha, par main sun rahi hoon. "
                "Thoda repeat karo ya Vercel backend check karo.")

    # ------------------------------------------------------------- voice out
    def _speak(self, text: str):
        threading.Thread(target=self._speak_blocking, args=(text,), daemon=True).start()

    def _speak_blocking(self, text: str):
        text = str(text).strip()
        if not text:
            return
        key = str(self.memory.settings.get("elevenlabs_api_key") or "").strip()
        if key and self._speak_elevenlabs(text, key):
            return
        try:
            if self.core and self.core.audio:
                self.core.audio.speak(text)
        except Exception:
            pass

    def _speak_elevenlabs(self, text: str, key: str) -> bool:
        try:
            import requests
            voice_id = str(self.memory.settings.get("elevenlabs_voice_id") or "").strip() \
                or "21m00Tcm4TlvDq8ikWAM"
            url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
            r = requests.post(
                url,
                headers={"xi-api-key": key, "Content-Type": "application/json", "Accept": "audio/mpeg"},
                json={"text": text, "model_id": "eleven_multilingual_v2",
                      "voice_settings": {"stability": 0.5, "similarity_boost": 0.75}},
                timeout=30,
            )
            if r.status_code != 200 or not r.content:
                return False
            tmp = Path(tempfile.gettempdir()) / "indiaya_tts.mp3"
            tmp.write_bytes(r.content)
            import pygame
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            pygame.mixer.music.load(str(tmp))
            pygame.mixer.music.play()
            return True
        except Exception:
            return False

    # ------------------------------------------------------------- mic
    def on_mic_toggle(self, checked: bool):
        if checked:
            self._start_recording()
        else:
            self._stop_recording()

    def _set_mic_recording(self, recording: bool):
        self._recording = recording
        self.micButton.setProperty("recording", "true" if recording else "false")
        self.micButton.setChecked(recording)
        self.micButton.style().unpolish(self.micButton)
        self.micButton.style().polish(self.micButton)

    def _start_recording(self):
        if _sd is None or _np is None:
            self._set_mic_recording(False)
            QMessageBox.warning(self, "Mic", "Microphone support install nahi hai (sounddevice/numpy).")
            return
        if _sr is None:
            self._set_mic_recording(False)
            QMessageBox.warning(self, "Mic", "SpeechRecognition library missing hai.")
            return
        try:
            self._mic_frames = []

            def callback(indata, frames, t, status):
                self._mic_frames.append(indata.copy())

            self._mic_stream = _sd.InputStream(samplerate=16000, channels=1, dtype="int16", callback=callback)
            self._mic_stream.start()
            self._set_mic_recording(True)
            self._set_state("listening")
            self.statusLabel.setText("STATUS: sun raha hoon...")
        except Exception as exc:
            self._set_mic_recording(False)
            self._set_state("idle")
            QMessageBox.warning(self, "Mic", f"Mic start nahi hua:\n{exc}")

    def _stop_recording(self):
        raw = b""
        try:
            if self._mic_stream is not None:
                self._mic_stream.stop()
                self._mic_stream.close()
                self._mic_stream = None
            if self._mic_frames:
                raw = _np.concatenate(self._mic_frames, axis=0).tobytes()
        except Exception:
            raw = b""
        finally:
            self._mic_frames = []
            self._set_mic_recording(False)
        if not raw:
            self._set_state("idle")
            self.statusLabel.setText("STATUS: ONLINE")
            return
        self._set_state("thinking")
        self.statusLabel.setText("STATUS: samajh raha hoon...")
        lang = str(self.memory.settings.get("stt_language") or "en-IN")
        worker = TranscribeWorker(raw, 16000, 2, lang)
        worker.done.connect(self._on_transcribed)
        worker.finished.connect(worker.deleteLater)
        self._transcribe_worker = worker
        worker.start()

    def _on_transcribed(self, text: str, error: str):
        self._set_state("idle")
        self.statusLabel.setText("STATUS: ONLINE")
        if error:
            self.append_chat("assistant", f"Sun nahi paya Boss ({error}). Phir se try karo?")
            return
        if not text:
            self.append_chat("assistant", "Kuch samajh nahi aaya Boss, phir bolo?")
            return
        self.append_chat("user", text + "  \U0001F3A4")
        self._handle_user_text(text, source="voice")

    # ------------------------------------------------------------- settings
    def open_settings(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Settings")
        dlg.resize(440, 520)
        layout = QVBoxLayout(dlg)
        s = self.memory.settings

        # companion
        grp = QGroupBox("Companion")
        form = QFormLayout(grp)
        nameEdit = QLineEdit(str(s.get("name", "Indiaya")))
        modeCombo = QComboBox()
        modeCombo.addItems(["Friend", "Pro Assistant", "Gaming Buddy"])
        mode_map_rev = {"friend": "Friend", "pro": "Pro Assistant", "gamer": "Gaming Buddy"}
        modeCombo.setCurrentText(mode_map_rev.get(str(s.get("mode", "friend")), "Friend"))
        form.addRow("Name:", nameEdit)
        form.addRow("Personality:", modeCombo)
        layout.addWidget(grp)

        # privacy / activity
        grpAct = QGroupBox("Privacy / Activity")
        alay = QVBoxLayout(grpAct)
        activityChk = QCheckBox("Screen / Activity Awareness (ON/OFF)")
        activityChk.setChecked(bool(s.get("activity_awareness")))
        hint = QLabel("Sirf active window ka title padhta hai. Koi screenshot nahi.")
        hint.setStyleSheet("color:#888899; font-size:9pt;")
        alay.addWidget(activityChk)
        alay.addWidget(hint)
        layout.addWidget(grpAct)

        # voice
        grpVoice = QGroupBox("Voice")
        vform = QFormLayout(grpVoice)
        genderCombo = QComboBox()
        genderCombo.addItems(["Female", "Male"])
        genderCombo.setCurrentText("Female" if self.config.get("voice_gender") == "female" else "Male")
        rateSpin = QSpinBox()
        rateSpin.setRange(50, 200)
        try:
            rateSpin.setValue(int(float(self.config.get("speech_rate") or 1.0) * 100))
        except Exception:
            rateSpin.setValue(100)
        sttCombo = QComboBox()
        sttCombo.addItems(list(STT_LANGUAGES.keys()))
        cur_lang = str(s.get("stt_language") or "en-IN")
        for label, code in STT_LANGUAGES.items():
            if code == cur_lang:
                sttCombo.setCurrentText(label)
        elevenEdit = QLineEdit(str(s.get("elevenlabs_api_key", "")))
        elevenEdit.setEchoMode(QLineEdit.Password)
        elevenEdit.setPlaceholderText("optional ElevenLabs API key")
        elevenVoice = QLineEdit(str(s.get("elevenlabs_voice_id", "")))
        elevenVoice.setPlaceholderText("optional voice id (default Rachel)")
        vform.addRow("Gender:", genderCombo)
        vform.addRow("Rate (%):", rateSpin)
        vform.addRow("Mic language:", sttCombo)
        vform.addRow("ElevenLabs key:", elevenEdit)
        vform.addRow("ElevenLabs voice:", elevenVoice)
        layout.addWidget(grpVoice)

        layout.addStretch()
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        layout.addWidget(btns)

        if dlg.exec_() == QDialog.Accepted:
            s["name"] = nameEdit.text().strip() or "Indiaya"
            s["mode"] = {"Friend": "friend", "Pro Assistant": "pro",
                         "Gaming Buddy": "gamer"}.get(modeCombo.currentText(), "friend")
            s["activity_awareness"] = activityChk.isChecked()
            s["stt_language"] = STT_LANGUAGES.get(sttCombo.currentText(), "en-IN")
            s["elevenlabs_api_key"] = elevenEdit.text().strip()
            s["elevenlabs_voice_id"] = elevenVoice.text().strip()
            self.memory.settings = s
            self.memory.save()
            self.current_activity_awareness = s["activity_awareness"]
            self.titleLabel.setText(f"{s['name']} Companion")
            # voice settings persist to core config
            try:
                self.config.set("voice_gender", "female" if genderCombo.currentText() == "Female" else "male")
                self.config.set("speech_rate", round(rateSpin.value() / 100.0, 2))
                if self.core:
                    self.core.set_voice(self.config.get("voice_gender"))
                    if getattr(self.core, "audio", None):
                        self.core.audio.set_rate(self.config.get("speech_rate"))
            except Exception:
                pass
            self.append_chat("assistant", "Settings save ho gaye, Boss.")

    # ------------------------------------------------------------- updates
    def start_update_check(self):
        worker = UpdateWorker(APP_VERSION)
        worker.found.connect(self._on_update_found)
        worker.finished.connect(worker.deleteLater)
        self._update_worker = worker
        worker.start()

    def _on_update_found(self, tag: str, body: str, url: str):
        box = QMessageBox(self)
        box.setWindowTitle("Update Available")
        box.setIcon(QMessageBox.Information)
        box.setText(f"Naya version {tag} aa gaya hai! (abhi {APP_VERSION})")
        box.setInformativeText((body or "")[:400] + f"\n\nDownload: {url}")
        box.setStandardButtons(QMessageBox.Ok)
        box.exec_()

    # ------------------------------------------------------------- close
    def closeEvent(self, event):
        try:
            self.memory.last_seen = time.time()
            self.memory.save()
        except Exception:
            pass
        try:
            if self._mic_stream is not None:
                self._mic_stream.stop()
                self._mic_stream.close()
        except Exception:
            pass
        event.accept()


# ============================================================ entry
def main():
    import sys
    app = QApplication(sys.argv)
    app.setApplicationName("Indiaya")
    app.setApplicationVersion(APP_VERSION)
    window = IndiayaApp()
    window.show()
    QTimer.singleShot(400, window.start_update_check)
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
