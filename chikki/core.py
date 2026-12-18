"""Chikki core: wires every subsystem, routes intents and manages the assistant lifecycle."""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from .audio import AudioEngine
from .brain import Brain
from .builder import BuilderEngine
from .config import Config
from .control import SITE_ALIASES, WorkstationControl as Control, dictation_stop_phrases
from .events import MODES, HudState
from .gestures import GestureController
from .logger import get_logger
from .memory import CerebroMemory as Memory
from .personas import PERSONAS, get_persona
from .phone import PhoneBridge
from .prometheus import Prometheus
from .remote import RemoteServer
from .sentry import LockdownSentry
from .skills import register_builtin_tools
from .telegram_bot import TelegramBot
from .tools import ToolRegistry
from .updater import UpdateChecker
from .utils import calculate_expression, slugify, strip_markdown, truncate
from .vision import ScreenVision as Vision
from .voice import VoiceLoop
from .watchdog import ContextWatchdog


def _res(ok=True, reply="", intent="", data=None, **extra):
    out = {"ok": bool(ok), "reply": str(reply), "output": str(reply), "intent": intent, "data": data,
           "error": "" if ok else str(extra.pop("error", reply))}
    out.update(extra)
    return out


def _int(text, default=0):
    m = re.search(r"-?\d+", str(text or ""))
    if not m:
        return default
    try:
        return int(m.group(0))
    except Exception:
        return default


def _float(text, default=0.0):
    m = re.search(r"-?\d+(?:\.\d+)?", str(text or ""))
    if not m:
        return default
    try:
        return float(m.group(0))
    except Exception:
        return default


class ChikkiCore:
    """Central orchestrator. All subsystems are injectable-friendly and degrade gracefully."""

    def __init__(self, config=None, logger=None, start_background=False, brain_transport=None,
                 telegram_transport=None, audio_engine=None, camera_factory=None):
        self.config = config or Config()
        self.logger = logger or get_logger(self.config)
        self.log = self.logger
        self.state = HudState()
        self.shutdown_requested = threading.Event()
        self.history = []
        self.dictation_on = False
        self._dictation_chunks = []
        self.last_status = None

        self.memory = Memory(self.config.db_path, logger=self.logger)
        self.brain = Brain(self.config, memory=self.memory, logger=self.logger, transport=brain_transport)
        self.audio = audio_engine if audio_engine is not None else AudioEngine(self.config, logger=self.logger)
        self.control = Control(self.config, state=self.state, logger=self.logger)
        self.vision = Vision(self.config, state=self.state, control=self.control, brain=self.brain,
                             logger=self.logger)
        self.phone = PhoneBridge(self.config, logger=self.logger)
        self.registry = ToolRegistry()

        self.builder = BuilderEngine(self.config, brain=self.brain, memory=self.memory, state=self.state,
                                     logger=self.logger, control=self.control)
        self.prometheus = Prometheus(self.config, self.registry, brain=self.brain, memory=self.memory,
                                     state=self.state, logger=self.logger)
        try:
            self.prometheus.load_all()
        except Exception as exc:
            self.logger.debug("Prometheus load_all failed: %s", exc)

        register_builtin_tools(self, self.registry)

        self.telegram = TelegramBot(self.config, state=self.state, memory=self.memory, logger=self.logger,
                                    core=self, transport=telegram_transport)
        self.remote = RemoteServer(self.config, core=self, state=self.state, memory=self.memory,
                                   logger=self.logger)
        self.sentry = LockdownSentry(self.config, control=self.control, telegram=self.telegram,
                                     audio=self.audio, state=self.state, memory=self.memory,
                                     logger=self.logger, camera_factory=camera_factory)
        self.gestures = GestureController(self.config, core=self, logger=self.logger,
                                          camera_factory=camera_factory)
        self.watchdog = ContextWatchdog(self.config, state=self.state, logger=self.logger,
                                        on_event=self._on_watchdog_event)
        self.voiceloop = VoiceLoop(self.config, self, state=self.state, logger=self.logger)
        self.updater = UpdateChecker(self.config, logger=self.logger)
        try:
            from .ptt import PushToTalk
            self.ptt = PushToTalk(self.config, self, logger=self.logger)
        except Exception:
            self.ptt = None

        self._sync_state()
        self.logger.info("Chikki core initialised (%d tools)", self.registry.count())
        if start_background:
            self.start_background()

    # ------------------------------------------------------------ lifecycle
    def start_background(self):
        started = {}
        try:
            if self.config.gesture_enabled:
                started["gestures"] = self.gestures.start()
        except Exception as exc:
            started["gestures"] = {"ok": False, "error": str(exc)}
        try:
            if self.config.watchdog_enabled:
                started["watchdog"] = self.watchdog.start()
        except Exception as exc:
            started["watchdog"] = {"ok": False, "error": str(exc)}
        try:
            if self.config.remote_autostart:
                started["remote"] = self.remote.start()
        except Exception as exc:
            started["remote"] = {"ok": False, "error": str(exc)}
        try:
            if self.telegram.token:
                started["telegram"] = self.telegram.start()
        except Exception as exc:
            started["telegram"] = {"ok": False, "error": str(exc)}
        try:
            if self.config.voice_stt_enabled and self.config.voice_enabled:
                started["voice"] = self.voiceloop.start()
        except Exception as exc:
            started["voice"] = {"ok": False, "error": str(exc)}
        try:
            started["updater"] = self.updater.start()
        except Exception as exc:
            started["updater"] = {"ok": False, "error": str(exc)}
        try:
            if self.ptt is not None and bool(self.config.get('ptt_enabled', True)):
                started["ptt"] = self.ptt.start()
        except Exception as exc:
            started["ptt"] = {"ok": False, "error": str(exc)}
        return started

    def stop(self):
        for name, stop in (
            ("voice", lambda: self.voiceloop.stop()),
            ("gestures", lambda: self.gestures.stop()),
            ("watchdog", lambda: self.watchdog.stop()),
            ("telegram", lambda: self.telegram.stop()),
            ("remote", lambda: self.remote.stop()),
            ("sentry", lambda: self.sentry.stop()),
            ("audio", lambda: self.audio.shutdown()),
            ("memory", lambda: self.memory.close()),
        ):
            try:
                stop()
            except Exception as exc:
                try:
                    self.logger.debug("Shutdown step %s failed: %s", name, exc)
                except Exception:
                    pass
        try:
            self.state.quit_requested = True
        except Exception:
            pass
        return {"ok": True, "output": "All systems powered down, Boss.", "error": ""}

    def request_shutdown(self):
        self.shutdown_requested.set()
        try:
            self.state.quit_requested = True
            self.state.set_status("SHUTTING DOWN")
            if self.audio is not None:
                self.audio.stop()
        except Exception:
            pass
        return {"ok": True, "output": "Powering down core systems, Boss. Goodbye.", "error": ""}

    @property
    def shutdown_flag(self):
        return self.shutdown_requested

    # ------------------------------------------------------------ state / mode
    def _sync_state(self):
        try:
            if self.audio is not None:
                self.state.set_voice_label(getattr(self.audio, "gender", "male"),
                                           getattr(self.audio, "rate", 1.0))
            self.state.offline = bool(getattr(self.brain, "offline", True))
            backend = str(self.config.get("backend_url") or "").strip()
            providers = getattr(self.brain, "available_providers", lambda: [])()
            label = "VERCEL" if (backend and ("vercel" in providers or not providers)) else ("CLOUD" if providers else "")
            self.state.set_backend(label)
            self.state.telegram_linked = bool(self.telegram.chat_ids) if self.telegram else False
        except Exception:
            pass

    def set_mode(self, mode: str):
        name = str(mode or "").strip().upper()
        if name not in MODES:
            return None
        self.state.set_mode(name)
        return name

    def status_report(self):
        try:
            snap = self.state.snapshot()
        except Exception:
            snap = {}
        parts = [f"Mode {snap.get('mode', 'COGNITION')}"]
        try:
            bstat = self.brain.status()
            if bstat.get("offline"):
                parts.append("brain offline (local tools active)")
            else:
                parts.append(f"brain online via {', '.join(bstat.get('configured') or [])}")
        except Exception:
            parts.append("brain unknown")
        try:
            parts.append(f"voice {self.audio.backend_name()} ({getattr(self.audio, 'gender', 'male')}, "
                         f"{getattr(self.audio, 'rate', 1.0):.1f}x)")
        except Exception:
            parts.append("voice unknown")
        parts.append(f"{self.registry.count()} tools")
        try:
            parts.append(f"{len(self.prometheus.list_skills())} learned skills")
        except Exception:
            pass
        try:
            mstats = self.memory.stats()
            parts.append(f"{mstats.get('nodes', mstats.get('node_count', '?'))} memory nodes")
        except Exception:
            parts.append("memory unknown")
        try:
            s = self.sentry.status()
            parts.append("lockdown ARMED" if s.get("armed") else "lockdown disarmed")
        except Exception:
            pass
        try:
            r = self.remote.status()
            parts.append(f"remote {'online at ' + str(r.get('url')) if r.get('running') else 'offline'}")
        except Exception:
            pass
        try:
            t = self.telegram.status()
            parts.append("telegram polling" if t.get("running") else
                         ("telegram ready" if t.get("configured") else "telegram unconfigured"))
        except Exception:
            pass
        try:
            parts.append(f"context {self.watchdog.context}")
        except Exception:
            pass
        text = "Status, Boss: " + "; ".join(parts) + "."
        self.last_status = {"snapshot": snap, "parts": parts}
        return text

    # ------------------------------------------------------------ voice settings
    def set_voice(self, gender):
        gender = str(gender or "").strip().lower()
        if gender in ("ladki", "female", "aurat", "girl", "woman"):
            gender = "female"
        elif gender in ("ladka", "male", "aadmi", "boy", "man"):
            gender = "male"
        if gender not in ("male", "female"):
            return {"ok": False, "output": "", "error": f"Unknown voice gender '{gender}', Boss. Use male or female."}
        ok = False
        try:
            ok = bool(self.audio.set_gender(gender))
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc)}
        if ok:
            try:
                self.state.set_voice_label(gender, self.audio.rate)
            except Exception:
                pass
            return {"ok": True, "output": f"Voice switched to {gender}, Boss."}
        return {"ok": False, "output": "", "error": f"Could not switch voice to {gender}, Boss."}

    def set_persona(self, name):
        key = str(name or "").strip().lower()
        if key not in PERSONAS:
            return {"ok": False, "output": "", "error": f"Unknown persona '{name}', Boss. Use vani or chikki."}
        persona = get_persona(key)
        self.config.set("persona", persona.key)
        self.config.set("voice_gender", persona.gender)
        try:
            self.audio.set_gender(persona.gender)
        except Exception:
            pass
        try:
            self.state.set_voice_label(persona.gender, getattr(self.audio, "rate", 1.0))
        except Exception:
            pass
        return {"ok": True, "persona": persona.key, "name": persona.display_name,
                "gender": persona.gender, "output": f"{persona.display_name} active, Boss. " + persona.greeting}

    def set_voice_rate(self, rate):
        try:
            value = float(rate)
        except Exception:
            return {"ok": False, "output": "", "error": "Invalid speech rate, Boss."}
        value = max(0.5, min(2.0, value))
        try:
            applied = self.audio.set_rate(value)
            self.state.set_voice_label(getattr(self.audio, "gender", "male"), applied)
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc)}
        return {"ok": True, "output": f"Speech rate set to {applied:.1f}x, Boss."}

    def set_voice_pitch(self, pitch):
        try:
            value = max(0.5, min(2.0, float(pitch)))
            applied = self.audio.set_pitch(value)
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc)}
        return {"ok": True, "output": f"Voice pitch set to {applied:.1f}, Boss."}

    # ------------------------------------------------------------ dictation
    def start_dictation(self):
        self.dictation_on = True
        self._dictation_chunks = []
        try:
            self.state.set_mode("SONIC")
            self.state.set_status("DICTATION")
        except Exception:
            pass
        msg = "Dictation on, Boss. Speak and I will type it."
        try:
            if self.audio is not None:
                self.audio.speak(msg, interrupt=True)
        except Exception:
            pass
        return {"ok": True, "output": msg, "reply": msg, "intent": "dictation_start"}

    def stop_dictation(self):
        self.dictation_on = False
        typed = " ".join(self._dictation_chunks).strip()
        self._dictation_chunks = []
        try:
            self.state.set_status("ONLINE")
        except Exception:
            pass
        msg = "Dictation off, Boss."
        if typed:
            msg = f"Dictation off, Boss. I typed {len(typed.split())} words."
        try:
            if self.audio is not None:
                self.audio.speak(msg, interrupt=True)
        except Exception:
            pass
        return {"ok": True, "output": msg, "reply": msg, "intent": "dictation_stop",
                "data": {"typed": typed}}

    def handle_dictation(self, text, source="voice"):
        text = str(text or "").strip()
        if not text:
            return {"ok": False, "reply": "", "output": "", "error": "empty dictation", "intent": "dictation"}
        low = " ".join(text.lower().split())
        stops = set(dictation_stop_phrases())
        if any(p in low for p in stops) or low.strip(" .!?") in ("stop", "band", "roko", "bas", "stop typing"):
            return self.stop_dictation()
        try:
            self.state.set_user(text)
        except Exception:
            pass
        res = {"ok": True, "output": "", "error": ""}
        try:
            if self.control is not None:
                res = self.control.keyboard_type(text + " ")
        except Exception as exc:
            res = {"ok": False, "error": str(exc)}
        ok = bool(res.get("ok", False))
        if ok:
            self._dictation_chunks.append(text)
            return {"ok": True, "reply": "", "output": "", "error": "", "intent": "dictation",
                    "data": {"typed": text}}
        err = str(res.get("error") or "Could not type dictated text, Boss.")
        try:
            if self.audio is not None:
                self.audio.speak(err, interrupt=True)
        except Exception:
            pass
        return {"ok": False, "reply": err, "output": "", "error": err, "intent": "dictation"}

    # ------------------------------------------------------------ callbacks
    def on_gesture(self, event):
        event = str(event or "").lower()
        labels = {"wake": "WAKE · PALM", "lock": "LOCK · FIST", "volume_up": "VOLUME UP",
                  "volume_down": "VOLUME DOWN", "next": "NEXT TRACK", "prev": "PREVIOUS TRACK"}
        try:
            self.state.set_gesture(labels.get(event, event.upper()))
            if self.state.gesture_text and time.time() > 0:
                self._gesture_clear_at = time.time() + 2.5
        except Exception:
            pass
        reply = ""
        try:
            if event == "wake":
                reply = "Haan Boss, bolo."
                if self.audio is not None:
                    self.audio.speak(reply, interrupt=True)
            elif event == "lock":
                res = self.control.lock_workstation() if self.control is not None else {}
                reply = str(res.get("output") or res.get("error") or "Locked, Boss.")
            elif event == "volume_up":
                self.control.volume_up(2) if self.control is not None else None
                reply = "Volume up, Boss."
            elif event == "volume_down":
                self.control.volume_down(2) if self.control is not None else None
                reply = "Volume down, Boss."
            elif event == "next":
                self.control.media_key("next") if self.control is not None else None
                reply = "Next track, Boss."
            elif event == "prev":
                self.control.media_key("prev") if self.control is not None else None
                reply = "Previous track, Boss."
        except Exception as exc:
            reply = f"Gesture action failed, Boss: {exc}"
        if reply:
            try:
                self.state.set_assistant(reply)
            except Exception:
                pass
        return {"ok": True, "reply": reply, "output": reply, "intent": f"gesture:{event}"}

    def _on_watchdog_event(self, kind, payload):
        try:
            if kind == "fatigue":
                minutes = payload.get("active_minutes", int(self.config.fatigue_minutes or 50))
                msg = (f"Boss, you have been working non-stop for about {minutes} minutes. "
                       f"Please take a short break, hydrate, and rest your eyes.")
                self.state.set_assistant(msg)
                if self.audio is not None:
                    self.audio.speak(msg, interrupt=False)
                if self.memory is not None:
                    try:
                        self.memory.remember("event", f"fatigue-{int(time.time())}", msg,
                                             meta={"kind": "fatigue", "minutes": minutes})
                    except Exception:
                        pass
            elif kind == "context":
                context = payload.get("context", "IDLE")
                if context in ("gaming", "rendering"):
                    try:
                        self.state.set_mode("PURGE" if context == "gaming" else "MATRIX")
                    except Exception:
                        pass
            elif kind == "optimize":
                actions = payload.get("actions") or []
                if actions:
                    self.logger.debug("Watchdog optimize: %s", "; ".join(str(a) for a in actions))
        except Exception as exc:
            self.logger.debug("Watchdog event handler failed: %s", exc)

    # ------------------------------------------------------------ helpers for replies
    @staticmethod
    def _format_recall(results):
        if not results:
            return "I don't have a memory about that yet, Boss."
        lines = []
        for item in results:
            content = str(item.get("content") or item.get("name") or "").strip().replace("\n", " ")
            lines.append(f"- [{item.get('kind', 'note')}] {item.get('name', '')}: {truncate(content, 160)}")
        return "From memory, Boss:\n" + "\n".join(lines)

    def _control_result(self, res, intent, ok_fallback="Done, Boss.", user_text=""):
        if isinstance(res, dict):
            ok = bool(res.get("ok", True))
            if "output" in res or "error" in res:
                out = str(res.get("output") or res.get("error") or "")
                err = str(res.get("error") or "")
                if not ok:
                    return _res(False, out or err or "Command failed, Boss.", intent,
                                data=res.get("data"), error=err or out)
                return _res(True, out or ok_fallback, intent, data=res.get("data"))
            out = str(res.get("output") or "") if ok else str(res.get("error") or "Command failed, Boss.")
            if ok:
                if not out:
                    out = ok_fallback
                    data = res
                else:
                    data = res
                return _res(True, out, intent, data=data)
            return _res(False, out, intent, data=res, error=out)
        if isinstance(res, str):
            return _res(True, res or ok_fallback, intent)
        if res is None:
            return _res(True, ok_fallback, intent)
        return _res(True, ok_fallback, intent, data=res)

    def _do_build(self, text, stack=None):
        try:
            res = self.builder.build(text, stack=stack, launch=None, install=None, run_tests=True)
        except Exception as exc:
            return _res(False, f"Build failed, Boss: {exc}", "build", error=str(exc))
        if isinstance(res, dict):
            ok = bool(res.get("ok", False))
            out = str(res.get("output") or res.get("error") or ("Build complete, Boss." if ok else "Build failed, Boss."))
            return _res(ok, out, "build", data=res.get("data"), error=res.get("error", "") if not ok else "")
        return _res(True, str(res or "Build complete, Boss."), "build")

    def _do_vision_analyze(self, prompt_text):
        try:
            res = self.vision.analyze(prompt_text)
        except Exception as exc:
            return _res(False, f"Screen analysis failed, Boss: {exc}", "screen_analyze", error=str(exc))
        ok = bool(res.get("ok", False))
        out = str(res.get("output") or res.get("error") or "")
        return _res(ok, out, "screen_analyze", data=res.get("data"), error=res.get("error", "") if not ok else "")

    # ------------------------------------------------------------ routing
    def _route(self, text: str):
        low = text.lower().strip()
        low_clean = low.strip(" .!?,")
        c = self.control
        memory = self.memory
        audio = self.audio

        # ---------------- shutdown assistant
        if re.search(r"\b(shut ?down|power off|turn off|exit|quit|stop|band ho|band karo|so jao|so ja)\b.*"
                     r"\b(chikki|assistant|assistant ko|yourself|apne aap|tum|tera system|system ko)\b", low) or \
                re.search(r"\b(chikki|assistant)\b.*\b(shut ?down|exit|quit|band ho|band karo|so jao|so ja)\b", low) or \
                low_clean in ("shutdown chikki", "exit chikki", "quit chikki", "chikki shutdown"):
            self.request_shutdown()
            return _res(True, "Powering down core systems, Boss. Goodbye.", "shutdown")

        # ---------------- dictation
        if self.dictation_on and any(p in low for p in dictation_stop_phrases()):
            return self.stop_dictation()
        if any(p in low for p in dictation_stop_phrases()) or \
                re.search(r"^(dictation|voice typing)\s+(off|band|stop|disable|roko)\b", low):
            return self.stop_dictation()
        if re.search(r"\b(start dictation|dictation (on|mode|start|chalu|shuru)|voice typing|type what i say|"
                     r"jo bolun (likho|type)|bolo aur likho|dictation do)\b", low):
            return self.start_dictation()

        # ---------------- greetings / identity / thanks / help
        if re.match(r"^(hi+|hello+|hey+|namaste|namaskar|salaam|yo)\b", low_clean) and len(low_clean) < 45:
            self.set_mode("COGNITION")
            return _res(True, "Systems online, Boss. All local modules are operational and awaiting your command.",
                        "greeting")
        if re.search(r"\b(who are you|what are you|tum kaun|tu kaun|tera naam|your name|introduce yourself|"
                     r"apna naam batao)\b", low):
            p = get_persona(self.config.get("persona"))
            return _res(True, f"I am {p.display_name}, Boss - the {p.gender} persona of Indiaya, your workstation "
                              f"orchestrator. I see your screen, pilot your PC, build apps and games, remember "
                              f"through Cerebro, learn new skills, run lockdown security, and stay at your side "
                              f"through voice, HUD, Telegram and remote uplink.", "identity", persona=p.key)
        if re.search(r"\b(thank you|thank|thanks|shukriya|dhanyavad|dhanyawad)\b", low):
            return _res(True, "Always at your service, Boss.", "thanks")
        if re.search(r"\b(settings?|config(uration)?)\b.*\b(kholo|open|show|batao|dekho)\b|"
                     r"\b(open|show|kholo)\b.*\b(settings?|config(uration)?)\b", low) or \
                low_clean in ("settings", "setting", "config"):
            return _res(True, "Settings screen khol raha hoon, Boss. F2 se bhi khul jayega.", "settings")
        if re.search(r"\b(update|upgrade|naya version|new version)\b.*\b(check|dekho|karo|install|available|hai)\b|"
                     r"\b(check|install|download)\b.*\b(update|upgrade)\b", low):
            snap = self.updater.snapshot()
            if not snap.get("checked"):
                self.updater.start()
                return _res(True, "Update check chala raha hoon, Boss - result HUD popup me aayega.", "update_check")
            if not snap.get("available"):
                return _res(True, f"Aap latest version {snap.get('current')} par ho, Boss.", "update_check", data=snap)
            if re.search(r"\b(install|download|karo)\b", low):
                res = self.updater.install() if snap.get("downloaded") else self.updater.download()
                if snap.get("downloaded") or res.get("ok"):
                    return _res(True, "Update process shuru, Boss. HUD popup follow karo (U = download, Y = install).",
                                "update_check", data=snap)
                return _res(False, f"Update download start nahi hua: {res.get('error', '')}", "update_check")
            return _res(True, f"Naya version {snap.get('latest')} available hai (aap {snap.get('current')} par ho). "
                              "HUD popup me U = download, Y = install.", "update_check", data=snap)
        if re.search(r"\b(what can you do|what do you do|capabilities|your features|help me|^help$|"
                     r"commands|kya kar sakta|kya kar sakte|kya kar sakti|features batao)\b", low_clean) or \
                low_clean == "help":
            modes = ", ".join(MODES)
            modes_lower = ", ".join(m.lower() for m in MODES)
            reply = ("Boss, I can build games, web apps, React apps and Android PWAs; analyze your screen; "
                     "pilot mouse, keyboard, apps, files and power; control your Android phone over ADB; "
                     "remember facts in Cerebro; learn live Python skills with Project Prometheus; run Lockdown "
                     f"Sentry; talk over Telegram and remote web uplink; and speak with voice commands. Modes: {modes}. "
                     f"Try: 'make me a snake game', 'screen dekho', 'system health', 'remember that ...', "
                     f"'learn to reverse text', 'lockdown', 'remote start', or 'set mode code'. "
                     f"I have {self.registry.count()} native tools ready, Boss.")
            return _res(True, reply, "help")

        # ---------------- sentry / lockdown
        if re.search(r"\b(disarm|deactivate|disable|stop|turn off|unlock|cancel)\b.*\b(lockdown|sentry|intruder)\b", low) or \
                re.search(r"\b(lockdown|sentry)\b.*\b(off|disarm|band|stop|unlock|deactivate)\b", low) or \
                re.search(r"\b(unlock) (the )?(workstation|pc|computer|system)\b", low):
            pin = None
            m_pin = re.search(r"\b(?:pin|code)\s*(?:is|:)?\s*(\d{3,10})\b", low)
            if m_pin:
                pin = m_pin.group(1)
            else:
                m_pin = re.search(r"\b(\d{3,10})\b", low)
                if m_pin and re.search(r"\b(unlock|disarm)\b", low):
                    pin = m_pin.group(1)
            res = self.sentry.disarm(pin=pin, reason="boss_command") if self.sentry else {"ok": False, "error": "Sentry unavailable"}
            return self._control_result(res, "sentry_disarm", "Lockdown disarmed, Boss.")
        if re.search(r"\b(lockdown|sentry)\b.*\b(status|report|state)\b", low) or low_clean in ("sentry", "sentry status"):
            res = self.sentry.status() if self.sentry else {}
            armed = bool(res.get("armed"))
            reply = (f"Lockdown is ARMED, Boss. Intruders caught: {res.get('intruder_count', 0)}."
                     if armed else f"Lockdown is disarmed, Boss. Intruders caught: {res.get('intruder_count', 0)}.")
            return _res(True, reply, "sentry_status", data=res)
        if low_clean == "lockdown" or \
                re.search(r"\b(arm|activate|enable|start|engage|on)\b.*\b(lockdown|sentry|security mode|intruder)\b", low) or \
                re.search(r"\b(lockdown|sentry)\b.*\b(on|arm|activate|start|mode|chalu|lagao|karo)\b", low) or \
                re.search(r"\b(intruder detection|security lockdown)\b", low):
            res = self.sentry.arm("boss_command") if self.sentry else {"ok": False, "error": "Sentry unavailable"}
            return self._control_result(res, "sentry_arm", "Lockdown armed, Boss.")

        # ---------------- modes
        m_mode = None
        m = re.search(r"\b(?:set|switch(?:\s+to)?|change(?:\s+to)?|go(?:\s+to)?|activate|enable|select|"
                      r"hud|mode(?:\s+to)?)\s+(code|search|purge|ghost|sentry|matrix|sonic|cognition)(?:\s+mode)?\b", low)
        if not m:
            m = re.search(r"\b(code|search|purge|ghost|sentry|matrix|sonic|cognition)\s+mode(?!\s+(on|off|chalu|band))\b", low)
        if not m:
            m = re.search(r"^(code|search|purge|ghost|sentry|matrix|sonic|cognition)$", low_clean)
        if m and not re.search(r"\b(sentry|lockdown)\b.*\b(on|arm|activate|start|chalu)\b", low) and \
                not re.search(r"^(code|search|purge|ghost|sentry|matrix|sonic|cognition)$", low_clean):
            m_mode = m.group(1)
        elif m and re.search(r"^(code|search|purge|ghost|sentry|matrix|sonic|cognition)$", low_clean):
            m_mode = m.group(1)
        if m_mode:
            mode = self.set_mode(m_mode)
            if mode:
                return _res(True, f"{mode.title()} mode active, Boss.", "mode", data={"mode": mode})
            return _res(False, f"Unknown mode '{m_mode}', Boss.", "mode")

        # ---------------- build projects
        artifact = r"(game|app|application|website|web ?app|webapp|site|landing page|portfolio|dashboard|pwa|react|android|apk|tool|todo|to-do|game in|khel)"
        build_verb = r"(build|create|make|develop|generate|code|cook|banao|bana do|bana de|banao|banado|banade|banaye|bana|likho)"
        if self.builder is not None and (
                re.search(rf"\b{build_verb}\b.*\b{artifact}\b", low) or
                re.search(rf"\b{artifact}\b.*\b(bana|banao|bana do|bana de|banao|banado|banade|banaye)\b", low) or
                re.search(r"^(build|create|make)\b", low_clean) and re.search(artifact, low)):
            return self._do_build(text)

        # ---------------- webcam / camera
        if re.search(r"\b(webcam|camera|selfie|mera photo|meri photo|mujhe dekho|face dekho|camera dekho)\b", low):
            cam = None
            try:
                cam = self.vision.capture_webcam(camera_index=int(self.config.get("gesture_camera_index", 0) or 0))
            except Exception as exc:
                cam = {"ok": False, "error": str(exc)}
            if not cam or not cam.get("ok"):
                return _res(False, f"Webcam capture nahi ho paya, Boss: {truncate(str((cam or {}).get('error','unknown')), 160)}", "webcam_capture", error=(cam or {}).get("error"))
            path = cam.get("path", "")
            res = {"ok": True, "path": path, "reply": f"Webcam photo le li, Boss: {path}"}
            try:
                prompt = "Describe this webcam photo naturally in Hinglish. Tell Boss what you see like a human companion."
                ar = self.vision.analyze_image(path, prompt=prompt) if hasattr(self.vision, 'analyze_image') else None
                if isinstance(ar, dict) and ar.get("ok"):
                    res = ar
            except Exception:
                pass
            reply = str(res.get("reply") or res.get("output") or f"Webcam photo le li, Boss: {path}")
            return _res(True, reply, "webcam_capture", data={"path": path})

        # ---------------- vision / screen
        if re.search(r"\b(scan|check|find|look for|detect)\b.*\b(error|errors|warning|warnings|bug|crash)\b", low) or \
                re.search(r"\b(error|errors|koi error|screen error)\b.*\b(screen|dekho|check|scan)\b", low):
            return self._do_vision_analyze("Scan the current screen carefully for any errors, warnings, exceptions or "
                                           "crashes. Explain each one and give the likely fix.")
        if re.search(r"\b(screenshot|screen shot|screen capture|capture screen|capture the screen|screen snap|"
                     r"screen ka photo|screen photo)\b", low):
            try:
                res = self.vision.capture()
            except Exception as exc:
                return _res(False, f"Screen capture failed, Boss: {exc}", "screenshot", error=str(exc))
            ok = bool(res.get("ok"))
            if ok:
                return _res(True, f"Screenshot captured, Boss: {res.get('path')}", "screenshot", data=res)
            return _res(False, f"Screen capture failed, Boss: {res.get('error', 'unavailable')}", "screenshot",
                        data=res, error=str(res.get("error", "")))
        if re.search(r"\b(ocr|read (the )?screen|screen (text|padho)|extract text|text from screen|screen pe text)\b", low):
            try:
                cap = self.vision.capture()
                if not cap.get("ok"):
                    return _res(False, f"Could not capture screen, Boss: {cap.get('error', 'unavailable')}", "ocr")
                from PIL import Image
                with Image.open(cap["path"]) as im:
                    ocr_text = self.vision.ocr(im.convert("RGB"))
                ocr_text = str(ocr_text or "").strip()
                if not ocr_text:
                    return _res(True, "No readable text detected on screen, Boss.", "ocr", data={"path": cap["path"]})
                return _res(True, "Screen text, Boss:\n" + truncate(ocr_text, 3400), "ocr",
                            data={"path": cap["path"], "chars": len(ocr_text)})
            except Exception as exc:
                return _res(False, f"OCR failed, Boss: {exc}", "ocr", error=str(exc))
        if re.search(r"\b(what('?s| is)? (on|showing on) (my |the )?screen|screen (dekho|check karo|analy[sz]e|scan)|"
                     r"analy[sz]e (my |the )?screen|describe (my |the )?screen|look at (my |the )?screen|"
                     r"screen pe kya|screen par kya|dekh (meri|screen)|dekho screen|what am i looking at)\b", low):
            return self._do_vision_analyze("Describe what is on Boss's screen: which application is open, what Boss is "
                                           "doing, and any visible errors or issues with a quick fix.")

        # ---------------- persona control
        m_persona = re.search(r"\b(?:switch|change|set|activate|use|select)?\s*(?:persona|character|chatter|chater|ai)\s*(?:to|ko)?\s*(vani|chikki)\b", low) or \
            re.search(r"\b(vani|chikki)\s*(?:mode|persona|bano|activate|se baat)\b", low) or \
            re.search(r"\b(?:switch to|talk to|baat karo)\s*(vani|chikki)\b", low)
        if m_persona:
            res = self.set_persona(m_persona.group(1))
            return self._control_result(res, "set_persona", f"Persona updated, Boss.")
        if re.search(r"\b(persona|character)\s*(status|kaun|who|info)\b|\b(kaun ho|tum kaun ho|who are you)\b", low):
            p = get_persona(self.config.get("persona"))
            other = [x.display_name for x in PERSONAS.values() if x.key != p.key][0]
            return _res(True, f"Active persona: {p.display_name} ({p.gender}) of Indiaya, Boss. "
                              f"Say 'switch to {other.lower()}' to change.", "persona_status", persona=p.key)

        # ---------------- voice control
        if re.search(r"\b(stop (talking|speaking)|shut up|chup ho|chup raho|silence|quiet|stop voice|band karo awaaz)\b", low):
            try:
                if audio is not None:
                    audio.stop()
            except Exception:
                pass
            return _res(True, "Silence, Boss.", "stop_speaking")
        m_speak = re.match(r"^(?:speak|say|bolo|bol do|awaaz me bolo)\s*[:\-]?\s*(.+)$", text, flags=re.I)
        if m_speak and not re.search(r"\b(status|mode)\b", m_speak.group(1).lower()) and \
                m_speak.group(1).strip().lower() not in ("faster", "slower", "up", "down", "more slowly",
                                                         "louder", "quiet", "quietly", "test", "on", "off"):
            spoken_text = m_speak.group(1).strip()
            try:
                if audio is not None:
                    audio.speak(spoken_text, interrupt=True)
            except Exception as exc:
                return _res(False, f"Could not speak, Boss: {exc}", "speak", error=str(exc))
            return _res(True, spoken_text, "speak", spoken=True)
        m_voice_gender = re.search(r"\b(?:change|switch|set|use)?\s*(?:voice|awaaz)\s*(?:to|ko)?\s*(male|female|ladka|ladki|man|woman|boy|girl|aurat|aadmi)\b", low) or \
            re.search(r"\b(male|female|ladki|ladka)\s+(voice|awaaz)\b", low)
        if m_voice_gender:
            g = m_voice_gender.group(1)
            res = self.set_voice(g)
            return self._control_result(res, "set_voice", "Voice updated, Boss.")
        m_rate = re.search(r"\b(?:voice|speech|speaking)?\s*(?:rate|speed)\s*(?:to|ko)?\s*(\d+(?:\.\d+)?)", low)
        if m_rate:
            res = self.set_voice_rate(m_rate.group(1))
            return self._control_result(res, "set_voice_rate", "Voice rate updated, Boss.")
        if re.search(r"\b(speak faster|faster speak|tez bolo|jaldi bolo|increase speed)\b", low):
            res = self.set_voice_rate(min(2.0, float(getattr(audio, "rate", 1.0)) + 0.15))
            return self._control_result(res, "set_voice_rate", "Voice rate updated, Boss.")
        if re.search(r"\b(speak slower|slower speak|dheere bolo|slow bolo|decrease speed)\b", low):
            res = self.set_voice_rate(max(0.5, float(getattr(audio, "rate", 1.0)) - 0.15))
            return self._control_result(res, "set_voice_rate", "Voice rate updated, Boss.")
        if re.search(r"\b(voice on|enable voice|voice enable|awaaz on|awaaz chalu)\b", low):
            if audio is not None:
                audio.set_enabled(True)
            return _res(True, "Voice enabled, Boss.", "voice_enable")
        if re.search(r"\b(mute voice|voice mute|mute chikki|voice off|disable voice|awaaz band|chuppi)\b", low):
            if audio is not None:
                audio.set_enabled(False)
            return _res(True, "Voice muted, Boss. Use 'voice on' to restore.", "voice_mute", spoken=True)
        if re.search(r"\b(voice status|voice test|test voice|audio status|audio check)\b", low):
            try:
                backend = audio.backend_name() if audio else "none"
                enabled = bool(audio.enabled) if audio else False
                reply = (f"Voice backend is {backend}, {'enabled' if enabled else 'disabled'}, "
                         f"gender {getattr(audio, 'gender', 'male')}, rate {getattr(audio, 'rate', 1.0):.1f}x, Boss.")
                if "test" in low and audio is not None and enabled:
                    audio.speak("Chikki voice systems operational, Boss.", interrupt=True)
                    return _res(True, reply, "voice_status", spoken=True)
            except Exception as exc:
                reply = f"Voice status unavailable, Boss: {exc}"
            return _res(True, reply, "voice_status")

        # ---------------- system / performance
        if re.search(r"\b(optimize|optimise|speed up|boost)\b.*\b(pc|computer|system|performance)?\b", low) or \
                re.search(r"\b(pc|system|computer) (is )?(slow|lagging)|lag ho raha|optimize karo|performance (boost|mode)|"
                          r"clean (ram|memory)|free (ram|memory)\b", low):
            return self._control_result(c.optimize_pc(), "optimize_pc", "Optimization complete, Boss.")
        if re.search(r"\b(system|pc|computer|workstation)\s*(health|status|check|report)\b", low_clean) or \
                re.search(r"\b(health check|full checkup|system kaise hai|pc kaise hai|how is (my |the )?(pc|system|computer))\b", low):
            return self._control_result(c.system_health(), "system_health", "System health ready, Boss.")
        if re.search(r"\b(cpu)( usage| status| load| kitna| percent)?\b", low) and \
                not re.search(r"\b(memory|ram|disk)\b", low):
            return self._control_result(c.cpu_usage(), "cpu_usage", "CPU usage ready, Boss.")
        if re.search(r"\b(ram|memory)( usage| status| kitna| percent| free)?\b", low) and \
                not re.search(r"\b(memory (stats|graph|report|search|status|info)|remember|recall|learned|"
                              r"skills?|kitni|yaad|what do you)\b", low):
            return self._control_result(c.memory_usage(), "memory_usage", "Memory usage ready, Boss.")
        if re.search(r"\b(disk|storage)( usage| space| status| kitna| free)?\b", low):
            m_path = re.search(r"\b(?:disk|storage)\s+(?:usage\s+)?(?:for|of|at|in)\s+(\S+)", low)
            return self._control_result(c.disk_usage(m_path.group(1) if m_path else "/"), "disk_usage",
                                        "Disk info ready, Boss.")
        if re.search(r"\bbattery\b", low):
            return self._control_result(c.battery_status(), "battery_status", "Battery info ready, Boss.")
        if re.search(r"\b(top processes|process(es)? list|list processes|running processes|kaun se process|"
                     r"processes dikhao|processes)\b", low):
            return self._control_result(c.processes_list(), "processes_list", "Process list ready, Boss.")
        m_kill = re.match(r"^(?:kill|terminate|end)\s+(?:process\s+)?(.+)$", low)
        if m_kill:
            target = m_kill.group(1).strip()
            pid = _int(target, 0) if target.isdigit() else None
            return self._control_result(c.kill_process(pid=pid, name=None if pid else target), "kill_process",
                                        "Process handled, Boss.")

        # ---------------- network
        m_ping = re.match(r"^(?:ping|ping host|ping to)\s+([a-zA-Z0-9_.\-]+)", low)
        if m_ping:
            return self._control_result(c.ping_host(m_ping.group(1)), "ping", "Ping finished, Boss.")
        if re.search(r"\b(port scan|scan ports|ports scan|open ports|port check)\b", low):
            m_host = re.search(r"\b(?:host|on|of|for)\s+([a-zA-Z0-9_.\-]+)", low)
            return self._control_result(c.port_scan(m_host.group(1) if m_host else "127.0.0.1"), "port_scan",
                                        "Port scan finished, Boss.")
        if re.search(r"\b(wifi|wi-fi)( info| status| details| name| kaun sa| konsa)?\b", low) or \
                re.search(r"\b(which wifi|connected wifi|wifi kaun|wifi konsa)\b", low):
            return self._control_result(c.wifi_info(), "wifi_info", "WiFi info ready, Boss.")
        if re.search(r"\b(network)( status| info| check| details| report)?\b", low) or \
                re.search(r"\b(ip address|my ip|ip dekho|ip kya|ip batao|network kaise hai)\b", low):
            return self._control_result(c.network_status(), "network_status", "Network status ready, Boss.")

        # ---------------- power
        if re.search(r"\b(lock|secure)\s+(the\s+)?(pc|computer|system|workstation|screen|desktop)\b", low) or \
                re.search(r"\b(lock (karo|kar do)|screen lock|pc lock|system lock|workstation lock|lock it)\b", low):
            return self._control_result(c.lock_workstation(), "lock_pc", "Workstation locked, Boss.")
        if re.search(r"\b(is (the )?(pc|computer|system|workstation) locked|lock status)\b", low):
            try:
                locked = bool(c.is_locked())
            except Exception as exc:
                return _res(False, f"Could not check lock state, Boss: {exc}", "is_locked", error=str(exc))
            return _res(True, "The workstation is locked, Boss." if locked else "The workstation is unlocked, Boss.",
                        "is_locked", data={"locked": locked})
        if re.search(r"\b(sleep|suspend)\b.*\b(pc|computer|system|mode|workstation)\b", low) or \
                re.search(r"\b(put (the )?(pc|computer|system) to sleep|sleep karo|so jao pc)\b", low) or \
                low_clean in ("sleep", "sleep pc", "sleep mode"):
            return self._control_result(c.sleep_pc(), "sleep_pc", "Going to sleep, Boss.")
        if re.search(r"\b(shut ?down|power off|turn off)\b.*\b(pc|computer|system|workstation|laptop)\b", low) or \
                re.search(r"\b(pc|computer|system|workstation|laptop)\b.*\b(shut ?down|power off|band karo|band kar do)\b", low) or \
                re.search(r"\b(pc band|computer band|system band|shutdown system|shutdown pc|shutdown computer)\b", low):
            return self._control_result(c.shutdown_pc(), "shutdown_pc", "Shutting down the PC, Boss.")
        if re.search(r"\b(restart|reboot)\b.*\b(pc|computer|system|workstation|laptop)\b", low) or \
                re.search(r"\b(pc|computer|system|workstation|laptop)\b.*\b(restart|reboot|restart karo)\b", low) or \
                re.search(r"\b(pc restart|computer restart|reboot system|restart system|system reboot)\b", low):
            return self._control_result(c.restart_pc(), "restart_pc", "Restarting the PC, Boss.")

        # ---------------- media / volume / brightness
        if re.search(r"\b(focus music|study music|concentration music|focus music)\b", low):
            m_off = re.search(r"\b(stop|off|band|rok|pause|disable|band karo|rok do)\b", low)
            res = c.focus_music(not bool(m_off))
            return self._control_result(res, "focus_music", "Focus music updated, Boss.")
        if re.search(r"\b(stop focus music|focus music band|focus music off|focus music stop)\b", low):
            return self._control_result(c.focus_music(False), "focus_music", "Focus music stopped, Boss.")
        if re.search(r"\b(volume|awaaz|sound)\b", low) and re.search(r"\b(mute|muted|unmute)\b", low):
            return self._control_result(c.mute_toggle(), "mute_toggle", "Toggled mute, Boss.")
        if re.search(r"^(mute|unmute)$", low_clean) or re.search(r"\b(mute (karo|kar do)|mute system|mute sound)\b", low):
            return self._control_result(c.mute_toggle(), "mute_toggle", "Toggled mute, Boss.")
        m_vol = re.search(r"\b(?:set\s+)?(?:volume|awaaz|sound)\s*(?:to|ko|=|:)?\s*(\d{1,3})\b", low)
        if m_vol and re.search(r"\b(volume|awaaz|sound)\b", low) and not re.search(r"\b(up|down|badh|kam)\b", low):
            return self._control_result(c.volume_set(_int(m_vol.group(1), 50)), "volume_set", "Volume set, Boss.")
        if re.search(r"\b(volume up|increase (the )?volume|louder|volume badh|awaaz badh|volume raise|"
                     r"volume badhao|awaaz tez)\b", low):
            m_steps = re.search(r"\b(\d{1,2})\s*(?:steps?|times?|baari|notch)\b", low)
            return self._control_result(c.volume_up(_int(m_steps.group(1), 2) if m_steps else 2), "volume_up",
                                        "Volume up, Boss.")
        if re.search(r"\b(volume down|decrease (the )?volume|quieter|volume kam|awaaz kam|volume lower|"
                     r"volume ghatao|awaaz dheemi)\b", low):
            m_steps = re.search(r"\b(\d{1,2})\s*(?:steps?|times?|baari|notch)\b", low)
            return self._control_result(c.volume_down(_int(m_steps.group(1), 2) if m_steps else 2), "volume_down",
                                        "Volume down, Boss.")
        if re.search(r"\b(brightness|screen bright)\b", low) and re.search(r"\b(up|increase|badh|tez|raise)\b", low):
            return self._control_result(c.brightness_up(), "brightness_up", "Brightness increased, Boss.")
        if re.search(r"\b(brightness|screen bright)\b", low) and re.search(r"\b(down|decrease|kam|dim|ghata|lower)\b", low):
            return self._control_result(c.brightness_down(), "brightness_down", "Brightness decreased, Boss.")
        m_bright = re.search(r"\b(?:set\s+)?brightness\s*(?:to|ko|=|:)?\s*(\d{1,3})\b", low)
        if m_bright:
            return self._control_result(c.brightness_set(_int(m_bright.group(1), 50)), "brightness_set",
                                        "Brightness set, Boss.")
        if re.search(r"\b(brightness full|max brightness|brightness max|full brightness)\b", low):
            return self._control_result(c.brightness_set(100), "brightness_set", "Brightness set to full, Boss.")
        if re.search(r"\b(min brightness|brightness min|lowest brightness|dim screen)\b", low):
            return self._control_result(c.brightness_set(10), "brightness_set", "Brightness set to minimum, Boss.")
        if re.search(r"\b(play music|pause music|resume music|play pause|pause karo|music pause|music play|"
                     r"toggle play|play\/pause)\b", low) or low_clean in ("play", "pause"):
            return self._control_result(c.media_key("play"), "media_play_pause", "Toggled playback, Boss.")
        if re.search(r"\b(next (track|song|music)|skip (track|song)|agla gana|next gaana)\b", low):
            return self._control_result(c.media_key("next"), "media_next", "Next track, Boss.")
        if re.search(r"\b(previous (track|song)|prev (track|song)|pichla gana|last song)\b", low):
            return self._control_result(c.media_key("prev"), "media_previous", "Previous track, Boss.")

        # ---------------- clipboard
        if re.search(r"\b(clipboard|copy paste)\b", low) and re.search(r"\b(read|get|show|dekho|kya|what|content|check)\b", low):
            return self._control_result(c.clipboard_get(), "clipboard_get", "Clipboard read, Boss.")
        m_clip = re.match(r"^(?:copy|set clipboard(?: to)?|clipboard(?: me| mein)? (?:likho|daalo|rakho))\s*[:\-]?\s*(.+)$",
                          text, flags=re.I)
        if m_clip and not re.match(r"^(copy|move)\s+(file|folder|the file)\b", low):
            clip_text = m_clip.group(1).strip()
            if re.match(r"^(to|into|in)\s+clipboard\s+(.+)$", clip_text, flags=re.I):
                clip_text = re.sub(r"^(to|into|in)\s+clipboard\s+", "", clip_text, flags=re.I)
            res = c.clipboard_set(clip_text)
            return self._control_result(res, "clipboard_set", "Copied to clipboard, Boss.")

        # ---------------- open / close / apps / windows
        if re.search(r"\b(minimize all|show desktop|minimize windows|minimise all|desktop dikhao|sab window band|"
                     r"minimize everything)\b", low):
            return self._control_result(c.minimize_all(), "minimize_all", "Desktop shown, Boss.")
        if re.search(r"\b(active window|current window|which window|kaun si window|kaunsi window|window title|"
                     r"window ka naam|what window)\b", low):
            try:
                aw = c.active_window()
            except Exception as exc:
                aw = ""
                self.logger.debug("active_window failed: %s", exc)
            if aw:
                return _res(True, f"Active window is '{truncate(str(aw), 120)}', Boss.", "active_window",
                            data={"window": aw})
            return _res(True, "I can't see an active window title on this system, Boss.", "active_window")
        if re.search(r"\b(list (open )?windows|open windows|window list|windows dikhao|kitni windows)\b", low):
            try:
                wins = c.window_list()
            except Exception as exc:
                wins = []
                self.logger.debug("window_list failed: %s", exc)
            if wins:
                titles = [str(w.get("title") or w.get("process") or "").strip() for w in wins[:10] if isinstance(w, dict)]
                reply = "Open windows, Boss: " + " | ".join(truncate(t, 60) for t in titles if t)
            else:
                reply = "I couldn't list any open windows on this system, Boss."
            return _res(True, reply, "window_list", data={"windows": wins})
        m_focus = re.match(r"^(?:focus|switch to|activate)\s+window\s+(.+)$", text, flags=re.I) or \
            re.match(r"^(.+?)\s+window\s+(?:focus karo|focus|activate karo|par jao|pe jao)\b", text, flags=re.I)
        if m_focus:
            title = m_focus.group(1).strip()
            return self._control_result(c.focus_window(title), "focus_window", f"Focused {title}, Boss.")
        m_open_folder = re.match(r"^(?:open|show|kholo|khol do)\s+(?:the\s+)?(?:folder\s+|directory\s+|dir\s+)"
                                 r"(.+?)(?:\s+(?:folder|directory))?$", text, flags=re.I) or \
            re.match(r"^(?:downloads|documents|desktop|home|pictures|music|videos)\s+(?:folder\s+)?(?:kholo|khol do|open karo)$", low)
        if m_open_folder or (re.search(r"\b(folder|directory|file manager|explorer)\b", low) and
                             re.search(r"\b(open|kholo|khol do|show)\b", low)):
            raw_target = m_open_folder.group(1).strip() if (m_open_folder and m_open_folder.lastindex) else ""
            if not raw_target:
                for key in ("downloads", "documents", "desktop", "pictures", "music", "videos", "home"):
                    if key in low:
                        raw_target = key
                        break
            mapping = {"downloads": "~/Downloads", "download": "~/Downloads", "documents": "~/Documents",
                       "document": "~/Documents", "desktop": "~/Desktop", "pictures": "~/Pictures",
                       "photos": "~/Pictures", "music": "~/Music", "songs": "~/Music", "videos": "~/Videos",
                       "home": "~", "folder": "~", "file manager": "~", "explorer": "~"}
            raw_target = re.sub(r"^(the\s+|my\s+)", "", raw_target, flags=re.I).strip()
            raw_target = re.sub(r"\s+(folder|directory)$", "", raw_target, flags=re.I).strip()
            target = mapping.get(raw_target.lower(), raw_target or "~")
            try:
                target = str(Path(target).expanduser())
            except Exception:
                pass
            return self._control_result(c.open_folder(target), "open_folder", "Folder opened, Boss.")
        m_open = re.match(r"^(?:open|launch|start|run)\s+(.+)$", text, flags=re.I) or \
            re.match(r"^(?:kholo|khol do|chalu karo|open karo)\s+(.+)$", text, flags=re.I) or \
            re.match(r"^(.+?)\s+(?:kholo|khol do|open karo|chalu karo|launch karo)$", text, flags=re.I)
        if m_open and not re.search(r"\b(file|folder|directory|terminal command|dictation)\b", low):
            target = re.sub(r"\s+(?:please|app|application|karo|kar do)$", "", m_open.group(1).strip(), flags=re.I).strip()
            if target:
                if re.match(r"^(https?://|www\.)", target, flags=re.I) or \
                        target.lower() in SITE_ALIASES or \
                        re.fullmatch(r"[a-zA-Z0-9\-]+\.(com|org|net|io|in|dev|app|ai|co|me)(/\S*)?", target, flags=re.I):
                    return self._control_result(c.launch_url(target), "open_url", f"Opening {target}, Boss.")
                res = c.open_app(target)
                return self._control_result(res, "open_app", f"Opening {target}, Boss.")
        m_close = re.match(r"^(?:close|kill|exit|quit|band karo|band kar do)\s+(.+)$", text, flags=re.I) or \
            re.match(r"^(.+?)\s+(?:band karo|band kar do|close karo|exit karo|quit karo)$", text, flags=re.I)
        if m_close:
            target = m_close.group(1).strip()
            if target.lower() not in ("chikki", "assistant", "pc", "computer", "system", "workstation"):
                return self._control_result(c.close_app(target), "close_app", f"Closed {target}, Boss.")

        # ---------------- phone
        if re.search(r"\b(phone|android|mobile|adb)\b", low) and re.search(r"\b(devices?|list|connected|kaun)\b", low) and \
                not re.search(r"\b(launch|open|app|screenshot|lock|unlock|push|pull|install|shell|tap|swipe)\b", low):
            return self._control_result(self.phone.devices(), "phone_devices", "Phone devices listed, Boss.")
        m_pc = re.search(r"\b(?:phone|android|mobile)\s+(?:se\s+)?(connect|disconnect)\b", low) or \
            re.search(r"\b(connect|disconnect)\s+(?:to\s+)?(?:phone|android|mobile|adb)\b", low)
        if m_pc:
            action = m_pc.group(1)
            m_host = re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?)\b", low)
            host = m_host.group(1) if m_host else None
            if action == "connect":
                return self._control_result(self.phone.connect(host), "phone_connect", "Phone connected, Boss.")
            return self._control_result(self.phone.disconnect(host), "phone_disconnect", "Phone disconnected, Boss.")
        m_pl = re.search(r"\b(?:phone|android|mobile)\s+(?:pe\s+|par\s+|mein\s+)?(?:launch|open|start|chalao)\s+(.+)$", text, flags=re.I) or \
            re.match(r"^(?:phone|android)\s+app\s+(.+)$", text, flags=re.I)
        if m_pl:
            app = re.sub(r"\s+(?:app|please|karo)$", "", m_pl.group(1).strip(), flags=re.I).strip()
            return self._control_result(self.phone.launch_app(app), "phone_launch_app", f"Opened {app} on phone, Boss.")
        if re.search(r"\bphone\s*(?:ka\s+|ki\s+)?screenshot\b", low) or re.search(r"\b(screenshot|screen shot)\b", low) and "phone" in low:
            return self._control_result(self.phone.screenshot(), "phone_screenshot", "Phone screenshot saved, Boss.")
        if re.search(r"\bphone\s+(?:ko\s+)?lock\b", low) or re.search(r"\block (the )?phone\b", low):
            return self._control_result(self.phone.lock(), "phone_lock", "Phone locked, Boss.")
        if re.search(r"\bphone\s+(?:ko\s+)?(wake|power|unlock)\b", low) or re.search(r"\bunlock (the )?phone\b", low):
            if "power" in low or "wake" in low:
                return self._control_result(self.phone.power(), "phone_power", "Phone power toggled, Boss.")
            return self._control_result(self.phone.unlock(), "phone_unlock", "Phone unlocked, Boss.")
        m_pshell = re.match(r"^(?:phone|adb)\s+shell\s+(.+)$", text, flags=re.I)
        if m_pshell:
            return self._control_result(self.phone.shell(m_pshell.group(1).strip()), "phone_shell", "Phone command executed, Boss.")
        m_pinstall = re.match(r"^(?:phone\s+install|install\s+(?:apk|app)\s+on\s+phone)\s+(.+)$", text, flags=re.I)
        if m_pinstall:
            return self._control_result(self.phone.install(m_pinstall.group(1).strip()), "phone_install", "APK installed, Boss.")
        m_ppush = re.match(r"^phone\s+push\s+(.+?)(?:\s+to\s+(.+))?$", text, flags=re.I)
        if m_ppush:
            local = m_ppush.group(1).strip()
            remote_dir = (m_ppush.group(2) or "/sdcard/Download/").strip()
            return self._control_result(self.phone.push(local, remote_dir), "phone_push", "File pushed to phone, Boss.")
        m_ppull = re.match(r"^phone\s+pull\s+(.+?)(?:\s+to\s+(.+))?$", text, flags=re.I)
        if m_ppull:
            return self._control_result(self.phone.pull(m_ppull.group(1).strip(), (m_ppull.group(2) or ".").strip()),
                                        "phone_pull", "File pulled from phone, Boss.")
        m_ptap = re.match(r"^phone\s+tap\s+(\d+)\s+(\d+)", low)
        if m_ptap:
            return self._control_result(self.phone.tap(int(m_ptap.group(1)), int(m_ptap.group(2))), "phone_tap",
                                        "Tapped on phone, Boss.")
        m_pswipe = re.match(r"^phone\s+swipe\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)", low)
        if m_pswipe:
            return self._control_result(self.phone.swipe(*[int(g) for g in m_pswipe.groups()]), "phone_swipe",
                                        "Swiped on phone, Boss.")

        # ---------------- files
        if re.search(r"\b(list files|files list|list (the )?files|ls\b|folder dekho|files dikhao|directory listing)\b", low):
            m_dir = re.search(r"\b(?:in|inside|of|at|mein|me)\s+(.+)$", text, flags=re.I)
            path = m_dir.group(1).strip().strip('"\'') if m_dir else "."
            if not m_dir:
                m_ls = re.match(r"^(?:ls|list files|files in)\s+(.+)$", text, flags=re.I)
                if m_ls:
                    path = m_ls.group(1).strip().strip('"\'')
            path = str(Path(path).expanduser())
            return self._control_result(c.file_list(path), "list_files", "Files listed, Boss.")
        m_read = re.match(r"^(?:read|show|cat|open)\s+(?:the\s+)?(?:file\s+)?(.+)$", text, flags=re.I) or \
            re.match(r"^(?:file padho|padho file)\s+(.+)$", text, flags=re.I)
        if m_read and re.search(r"\b(read|cat|file padho|padho file)\b", low):
            path = m_read.group(1).strip().strip('"\'')
            return self._control_result(c.file_read(str(Path(path).expanduser())), "read_file", "File read, Boss.")
        m_write = re.match(r"^(?:write|save)\s+(?:to\s+)?(?:file\s+)?(.+?)\s+(?:with|content|as|contains|:)\s+(.+)$",
                           text, flags=re.I | re.S)
        if m_write:
            path = str(Path(m_write.group(1).strip().strip('"\'')).expanduser())
            return self._control_result(c.file_write(path, m_write.group(2)), "write_file", "File written, Boss.")
        m_search = re.match(r"^(?:find|search)\s+(?:for\s+)?(?:files?\s+)?(.+?)(?:\s+in\s+(.+))?$", text, flags=re.I)
        if m_search and re.search(r"\b(find file|search file|search files|find files)\b", low):
            pattern = m_search.group(1).strip().strip('"\'')
            root = m_search.group(2).strip() if m_search.group(2) else "."
            return self._control_result(c.file_search(pattern, str(Path(root).expanduser())), "search_files",
                                        "File search finished, Boss.")
        m_mkdir = re.match(r"^(?:create|make|mkdir|new)\s+(?:a\s+)?(?:folder|directory|dir)\s+(.+)$", text, flags=re.I)
        if m_mkdir:
            path = str(Path(m_mkdir.group(1).strip().strip('"\'')).expanduser())
            return self._control_result(c.file_mkdir(path), "file_mkdir", "Folder created, Boss.")
        m_info = re.match(r"^(?:file info|info about|stat)\s+(.+)$", text, flags=re.I)
        if m_info:
            path = str(Path(m_info.group(1).strip().strip('"\'')).expanduser())
            return self._control_result(c.file_info(path), "file_info", "File info ready, Boss.")
        m_copy = re.match(r"^(?:copy|cp)\s+(?:file\s+|folder\s+)?(.+?)\s+to\s+(.+)$", text, flags=re.I)
        if m_copy:
            src = str(Path(m_copy.group(1).strip().strip('"\'')).expanduser())
            dst = str(Path(m_copy.group(2).strip().strip('"\'')).expanduser())
            return self._control_result(c.file_copy(src, dst), "file_copy", "Copied, Boss.")
        m_move = re.match(r"^(?:move|mv|rename)\s+(?:file\s+|folder\s+)?(.+?)\s+to\s+(.+)$", text, flags=re.I)
        if m_move:
            src = str(Path(m_move.group(1).strip().strip('"\'')).expanduser())
            dst = str(Path(m_move.group(2).strip().strip('"\'')).expanduser())
            return self._control_result(c.file_move(src, dst), "file_move", "Moved, Boss.")
        m_del = re.match(r"^(?:delete|remove|trash)\s+(?:the\s+)?(?:file\s+|folder\s+)?(.+)$", text, flags=re.I)
        if m_del and re.search(r"\b(delete|remove|trash)\s+(file|folder)\b", low):
            path = str(Path(m_del.group(1).strip().strip('"\'')).expanduser())
            return self._control_result(c.file_delete(path), "file_delete", "Deleted, Boss.")
        m_zip = re.match(r"^(?:zip|compress)\s+(?:file\s+|folder\s+)?(.+)$", text, flags=re.I)
        if m_zip:
            src = str(Path(m_zip.group(1).strip().strip('"\'')).expanduser())
            return self._control_result(c.file_zip(src), "file_zip", "Archive created, Boss.")

        # ---------------- prometheus skills
        if re.search(r"\b(list|show|what|display|which)\b.*\b(skills?|learned skills?|prometheus)\b", low) or \
                low_clean in ("skills", "list skills", "learned skills"):
            skills = self.prometheus.list_skills()
            if not skills:
                return _res(True, "No learned skills yet, Boss. Say 'learn to ...' and I will write and hot-load one.",
                            "list_skills", data=[])
            lines = [f"- {s.get('name')}: {s.get('description', '')}" for s in skills]
            return _res(True, "Learned skills, Boss:\n" + "\n".join(lines), "list_skills", data=skills)
        m_unload = re.match(r"^(?:unload|remove|forget)\s+(?:the\s+)?skill\s+(.+)$", text, flags=re.I)
        if m_unload:
            name = m_unload.group(1).strip()
            try:
                res = self.prometheus.unload(name)
            except Exception as exc:
                res = {"ok": False, "error": str(exc)}
            ok = bool(res.get("ok")) if isinstance(res, dict) else bool(res)
            if isinstance(res, dict) and ("output" in res or "error" in res):
                return _res(ok, res.get("output") or res.get("error") or "", "unload_skill",
                            error=res.get("error", "") if not ok else "")
            return _res(ok, f"Unloaded skill {name}, Boss." if ok else f"Skill '{name}' not found, Boss.",
                        "unload_skill")
        m_learn = re.match(r"^(?:prometheus\s+)?(?:learn(?:\s+(?:a\s+)?(?:new\s+)?skill)?(?:\s+(?:to|how\s+to|that))?|"
                           r"new skill(?:\s+(?:to|for))?|create(?:\s+a)?\s+skill(?:\s+(?:to|for))?|"
                           r"make(?:\s+a)?\s+skill(?:\s+(?:to|for))?|seekho)\s*[:\-]?\s*(.+)$", text, flags=re.I)
        if m_learn:
            desc = m_learn.group(1).strip()
            if desc and not re.match(r"^(that|about)\s+(what|who|where|when|why)\b", desc, flags=re.I):
                try:
                    res = self.prometheus.learn(desc)
                except Exception as exc:
                    return _res(False, f"Skill learning failed, Boss: {exc}", "learn_skill", error=str(exc))
                ok = bool(res.get("ok", False))
                out = str(res.get("output") or res.get("error") or ("Skill learned, Boss." if ok else "Skill learning failed, Boss."))
                return _res(ok, out, "learn_skill", data=res, error="" if ok else out)

        # ---------------- memory
        m_forget = re.match(r"^(?:forget|delete memory|remove memory)\s+(?:about\s+)?(.+)$", text, flags=re.I)
        if m_forget and re.search(r"\b(forget|memory)\b", low):
            name = m_forget.group(1).strip()
            try:
                removed = bool(memory.forget(name=name))
            except Exception as exc:
                return _res(False, f"Memory forget failed, Boss: {exc}", "forget_memory", error=str(exc))
            return _res(True, f"Forgotten: {name}, Boss." if removed else f"Nothing named '{name}' in memory, Boss.",
                        "forget_memory", data={"removed": removed})
        if re.search(r"\b(memory stats|memory status|memory graph|memory report|memory info|show memory|"
                     r"how much do you remember|memory kitni|yaad kitni)\b", low):
            try:
                stats = memory.stats()
            except Exception as exc:
                return _res(False, f"Memory stats failed, Boss: {exc}", "memory_stats", error=str(exc))
            return _res(True, f"Memory graph, Boss: {json.dumps(stats, default=str, ensure_ascii=False)}",
                        "memory_stats", data=stats)
        m_pref = re.match(r"^(?:remember|note|yaad rakho|yaad rakhna)\s+(?:that\s+)?my\s+(.{2,40}?)\s+is\s+(.+)$",
                          text, flags=re.I)
        if m_pref:
            key, value = m_pref.group(1).strip(), m_pref.group(2).strip()
            try:
                memory.remember_preference(key, value)
            except Exception as exc:
                return _res(False, f"Could not save preference, Boss: {exc}", "remember_preference", error=str(exc))
            return _res(True, f"Noted your preference, Boss: {key} is {value}.", "remember_preference",
                        data={"key": key, "value": value})
        m_rem = re.match(r"^(?:remember that|please remember|remember|yaad rakho|yaad rakhna|note that|"
                         r"save this|save that|store this|store that|keep in mind(?: that)?)\s*[:\-]?\s*(.+)$",
                         text, flags=re.I)
        if m_rem:
            fact = m_rem.group(1).strip()
            if fact:
                try:
                    memory.remember_fact(fact)
                except Exception as exc:
                    return _res(False, f"Could not remember, Boss: {exc}", "remember_fact", error=str(exc))
                return _res(True, f"Remembered, Boss: {fact}", "remember_fact", data={"name": fact})
        m_recal = re.match(r"^(?:recall|memory search|search memory)\s*[:\-]?\s*(.*)$", text, flags=re.I) or \
            re.match(r"^(?:what do you (?:remember|know) about|do you remember|yaad hai|kya yaad hai|"
                     r"tumhe kya pata)\s*[:\-]?\s*(.+)$", text, flags=re.I)
        if m_recal:
            query = (m_recal.group(1) or "").strip()
            try:
                results = memory.recall(query, k=5)
            except Exception as exc:
                return _res(False, f"Memory recall failed, Boss: {exc}", "recall_memory", error=str(exc))
            return _res(True, self._format_recall(results), "recall_memory", data=results)

        # ---------------- telegram / remote / gestures / watchdog
        if re.search(r"\b(telegram)\b", low):
            if re.search(r"\b(status|info|check|linked)\b", low) or low_clean == "telegram":
                try:
                    st = self.telegram.status()
                except Exception as exc:
                    return _res(False, f"Telegram status failed, Boss: {exc}", "telegram_status", error=str(exc))
                if not st.get("configured"):
                    reply = "Telegram is not configured, Boss. Add TELEGRAM_BOT_TOKEN and a chat id in the environment or config."
                elif st.get("running"):
                    reply = f"Telegram bot is polling, Boss. Authorized chats: {st.get('chat_ids')}."
                else:
                    reply = f"Telegram is configured but not polling, Boss. Authorized chats: {st.get('chat_ids')}."
                return _res(True, reply, "telegram_status", data=st)
            m_tg = re.match(r"^(?:send\s+)?(?:telegram|tg)\s+(?:message\s+|msg\s+|bhejo\s+|send\s+|par bhejo\s+)?(.+)$",
                            text, flags=re.I)
            if m_tg and re.search(r"\b(send|bhejo|message|msg)\b", low):
                msg = m_tg.group(1).strip()
                try:
                    res = self.telegram.send_message(msg)
                except Exception as exc:
                    return _res(False, f"Telegram send failed, Boss: {exc}", "telegram_send", error=str(exc))
                ok = bool(res.get("ok")) if isinstance(res, dict) else True
                return _res(ok, "Telegram message sent, Boss." if ok else
                            f"Telegram send failed, Boss: {res.get('error') if isinstance(res, dict) else ''}",
                            "telegram_send", error="" if ok else "send failed")
            if re.search(r"\b(start|on|chalu)\b", low):
                try:
                    res = self.telegram.start()
                except Exception as exc:
                    res = {"ok": False, "error": str(exc)}
                ok = bool(res.get("ok")) if isinstance(res, dict) else True
                return _res(ok, (res.get("output") or res.get("error")) if isinstance(res, dict) else "Telegram started, Boss.",
                            "telegram_start", error="" if ok else str(res.get("error", "")))
            if re.search(r"\b(stop|off|band)\b", low):
                try:
                    res = self.telegram.stop()
                except Exception as exc:
                    res = {"ok": False, "error": str(exc)}
                ok = bool(res.get("ok")) if isinstance(res, dict) else True
                return _res(ok, (res.get("output") or res.get("error")) if isinstance(res, dict) else "Telegram stopped, Boss.",
                            "telegram_stop", error="" if ok else str(res.get("error", "")))
        if re.search(r"\b(remote|qr)\b", low):
            if re.search(r"\b(stop|off|band|disconnect|close)\b", low):
                try:
                    res = self.remote.stop()
                except Exception as exc:
                    res = {"ok": False, "error": str(exc)}
                return self._control_result(res, "remote_stop", "Remote uplink stopped, Boss.")
            if re.search(r"\b(status|url|link|clients?|info)\b", low):
                try:
                    st = self.remote.status()
                except Exception as exc:
                    return _res(False, f"Remote status failed, Boss: {exc}", "remote_status", error=str(exc))
                if st.get("running"):
                    reply = f"Remote uplink online at {st.get('url')}, Boss. Local: {st.get('local_url')}. QR: {st.get('qr_path')}"
                else:
                    reply = "Remote uplink is offline, Boss."
                return _res(True, reply, "remote_status", data=st)
            if re.search(r"\b(start|on|share|access|uplink|connect|link|chalu|do)\b", low) or low_clean in ("remote", "qr"):
                try:
                    res = self.remote.start()
                except Exception as exc:
                    res = {"ok": False, "error": str(exc)}
                ok = bool(res.get("ok")) if isinstance(res, dict) else True
                if ok and isinstance(res, dict):
                    st = res.get("data") or {}
                    url = st.get("url") or getattr(self.remote, "url", "")
                    reply = f"Remote uplink online, Boss. Open {url} or scan the QR at {getattr(self.remote, 'qr_path', '')}."
                    return _res(True, reply, "remote_start", data=st)
                return _res(ok, (res.get("error") if isinstance(res, dict) else "") or "Remote uplink failed, Boss.",
                            "remote_start", error="" if ok else "failed")
        if re.search(r"\b(gesture|hand control|hand gesture)\b", low):
            if re.search(r"\b(status|check|info)\b", low):
                try:
                    st = self.gestures.status()
                except Exception as exc:
                    return _res(False, f"Gesture status failed, Boss: {exc}", "gesture_status", error=str(exc))
                reply = "Gesture control is active, Boss." if st.get("active") else \
                    f"Gesture control is idle, Boss. {st.get('error') or ''}".strip()
                return _res(True, reply, "gesture_status", data=st)
            if re.search(r"\b(stop|off|band|disable|disable karo)\b", low):
                try:
                    res = self.gestures.stop()
                except Exception as exc:
                    res = {"ok": False, "error": str(exc)}
                return self._control_result(res, "gestures_stop", "Gesture control stopped, Boss.")
            try:
                res = self.gestures.start()
            except Exception as exc:
                res = {"ok": False, "error": str(exc)}
            return self._control_result(res, "gestures_start", "Gesture control active, Boss.")
        if re.search(r"\b(watchdog|context (detection|watch|status)|what am i doing|active app)\b", low):
            if re.search(r"\b(off|disable|band)\b", low):
                self.watchdog.set_enabled(False)
                return _res(True, "Context watchdog disabled, Boss.", "watchdog_off")
            if re.search(r"\b(on|enable|chalu)\b", low):
                self.watchdog.set_enabled(True)
                return _res(True, "Context watchdog enabled, Boss.", "watchdog_on")
            try:
                st = self.watchdog.status()
            except Exception as exc:
                return _res(False, f"Watchdog status failed, Boss: {exc}", "watchdog_status", error=str(exc))
            return _res(True, f"Context is {st.get('context')} with confidence {st.get('confidence')}, Boss. "
                              f"Active time {st.get('active_minutes')} minutes; fatigue limit "
                              f"{st.get('fatigue_limit_minutes')} minutes.", "watchdog_status", data=st)

        # ---------------- status / time / math
        if re.search(r"\b(chikki status|full status|overall status|status report|^status$|report|"
                     r"system report|apna status|tumhara status)\b", low_clean):
            return _res(True, self.status_report(), "status")
        if re.search(r"\b(what('?s| is)? (the )?time|what time is it|current time|time kya|time batao|"
                     r"kitne baje|samay|today'?s date|what('?s| is)? (the )?date|what date is it|date kya|"
                     r"aaj ki (date|tarikh)|what day( is it)?|aaj kaun sa din)\b", low):
            now = time.localtime()
            if "date" in low or "tarikh" in low or "day" in low:
                reply = time.strftime("Today is %A, %d %B %Y, Boss.", now)
            else:
                reply = time.strftime("It is %I:%M %p, Boss.", now)
            return _res(True, reply, "time", data={"formatted": time.strftime("%A, %d %B %Y, %I:%M %p", now),
                                                   "epoch": time.time()})
        m_calc = re.search(r"^(?:calculate|calc|compute|evaluate|solve)\s+(.+)$", text, flags=re.I)
        if not m_calc:
            m_calc = re.search(r"^(?:what is|what's|whats|kitna hota hai|kitna hai|how much is)\s+"
                               r"([\d\s+\-*/().%^x×÷]+?)(?:\s*\?|$)", text, flags=re.I)
        if m_calc:
            expr = m_calc.group(1).strip()
            try:
                value = calculate_expression(expr)
            except Exception as exc:
                return _res(False, f"Cannot calculate that, Boss: {exc}", "calculate", error=str(exc))
            return _res(True, f"{expr} = {value}", "calculate", data={"value": value})
        if re.fullmatch(r"[\d\s+\-*/().%^x×÷]+", low_clean) and re.search(r"\d", low_clean):
            try:
                value = calculate_expression(low_clean)
                return _res(True, f"{low_clean} = {value}", "calculate", data={"value": value})
            except Exception:
                pass

        # ---------------- LLM tool selection + free conversation
        tools_tried = False
        if self.brain is not None and not self.brain.offline:
            tool_res = self._llm_tool_route(text)
            if tool_res is not None:
                return tool_res
            context = ""
            try:
                context = self.memory.context(text)
            except Exception:
                context = ""
            res = self.brain.ask(text, context=context, history=self.history[-int(self.config.max_history or 12):])
            reply = str(res.get("text") or "").strip() or "Boss, I have no response from cognition."
            reply = self._brain_reply_meta(strip_markdown(reply))
            return _res(True, reply, "llm", data={"provider": res.get("provider", "llm"), "offline": res.get("offline", False)})
        # offline free conversation
        if self.brain is not None:
            context = ""
            try:
                context = self.memory.context(text)
            except Exception:
                context = ""
            res = self.brain.ask(text, context=context, history=self.history[-int(self.config.max_history or 12):])
            reply = str(res.get("text") or "").strip() or self.brain.offline_reply(text)
            reply = self._brain_reply_meta(strip_markdown(reply))
            return _res(True, reply, "offline_chat", data={"provider": "offline"})
        return _res(False, "Boss, I couldn't match that command and cognition is unavailable.", "unknown")

    _ACTION_CLAIM_RE = re.compile(
        r"\b(?:i (?:have )?(?:opened|created|deleted|installed|ran|executed|saved|wrote|built|launched|started|killed)\b"
        r"|done, boss\b|ho gaya boss\b|(?:kar|khol|bana|likh|chala|band|bandh) diya\b)", re.I)

    def _brain_reply_meta(self, reply: str) -> str:
        """Sync the HUD mood and never let a chat reply fake an executed action."""
        try:
            self.state.set_emotion(str(getattr(self.brain, "last_emotion", "neutral") or "neutral"))
        except Exception:
            pass
        if self._ACTION_CLAIM_RE.search(reply):
            reply = reply.rstrip() + " (Note: no action was executed in this turn, Boss - give a direct command if you want it done.)"
        return reply

    # ------------------------------------------------------------ LLM tool routing
    def _llm_tool_route(self, text: str):
        if self.brain is None or self.brain.offline:
            return None
        try:
            candidates = self.registry.search(text, limit=8)
        except Exception:
            return None
        if not candidates:
            return None
        lines = []
        for t in candidates:
            params = ""
            if t.params:
                params = " params=" + json.dumps(t.params, ensure_ascii=False, default=str)
            lines.append(f"- {t.name}: {t.description} [{t.category}]{params}")
        names = ", ".join(t.name for t in candidates)
        prompt = (
            "Pick the SINGLE best tool for Boss's request, or null if no tool fits.\n"
            f"Candidate tools:\n" + "\n".join(lines) + "\n\n"
            f"Boss said: {text!r}\n\n"
            "Respond with ONLY JSON: {\"tool\": \"<name or null>\", \"args\": {...}, \"confidence\": 0.0-1.0}. "
            "Args must be an object using the tool's parameter names."
        )
        try:
            data = self.brain.ask_json(prompt, system="You are Chikki's strict JSON tool router.", temperature=0.0,
                                       max_tokens=500)
        except Exception:
            data = None
        if not isinstance(data, dict):
            return None
        tool_name = data.get("tool")
        if not tool_name or tool_name not in names.split(", "):
            return None
        tool = self.registry.get(tool_name)
        if tool is None:
            return None
        args = data.get("args") or {}
        if not isinstance(args, dict):
            args = {}
        if tool.params:
            args = {k: v for k, v in args.items() if k in tool.params}
        result = self.registry.execute(tool_name, **args)
        ok = bool(result.get("ok"))
        out = str(result.get("output") or result.get("error") or ("Done, Boss." if ok else "Tool failed, Boss."))
        return _res(ok, out, f"tool:{tool_name}", data={"tool": tool_name, "args": args, "result": result},
                    error="" if ok else out)

    # ------------------------------------------------------------ public API
    def handle_command(self, text, source="hud", speak=None):
        raw = str(text if text is not None else "").strip()
        if not raw:
            result = _res(False, "Bolo Boss, I am listening.", "empty", error="empty command")
            return result
        effective_speak = speak if speak is not None else source in ("voice", "console", "hud")
        try:
            if self.audio is not None and self.audio.is_speaking:
                self.audio.stop()
        except Exception:
            pass
        try:
            self.state.set_user(raw)
            self.state.set_status("PROCESSING")
        except Exception:
            pass
        try:
            result = self._route(raw)
        except Exception as exc:
            self.logger.exception("Command routing failed: %s", exc)
            result = _res(False, f"Something went wrong in my routing core, Boss: {exc}", "error", error=str(exc))
        if not isinstance(result, dict):
            result = _res(True, str(result), "unknown")
        ok = bool(result.get("ok", True))
        reply = str(result.get("reply") or result.get("output") or result.get("error") or "").strip()
        if not reply:
            reply = "Done, Boss." if ok else "That command failed, Boss."
        result["ok"] = ok
        result["reply"] = reply
        result["output"] = reply
        result["error"] = str(result.get("error") or ("" if ok else reply))
        try:
            if not result.get("silent"):
                self.state.set_assistant(reply)
            self.state.set_status("ONLINE" if ok else "ALERT")
        except Exception:
            pass
        if effective_speak and not result.get("spoken") and self.audio is not None:
            if not (source == "remote" and not self.config.speak_remote):
                try:
                    self.audio.speak(reply, interrupt=True)
                except Exception as exc:
                    self.logger.warning("Voice playback failed: %s", exc)
        result["_speak"] = bool(effective_speak and not result.get("spoken"))
        self.history.append({"role": "user", "content": raw})
        self.history.append({"role": "assistant", "content": reply})
        try:
            max_keep = max(2, int(self.config.max_history or 12) * 2)
            if len(self.history) > max_keep:
                self.history = self.history[-max_keep:]
        except Exception:
            pass
        try:
            if self.memory is not None:
                self.memory.remember_conversation(raw, reply, source=source)
        except Exception as exc:
            self.logger.debug("Conversation memory failed: %s", exc)
        return result

    def tool_status(self):
        return {
            "count": self.registry.count(),
            "categories": self.registry.categories(),
            "tools": self.registry.names(),
        }
