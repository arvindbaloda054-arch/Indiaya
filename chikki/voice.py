"""Voice input loop (optional SpeechRecognition STT) and the console command loop."""
from __future__ import annotations

import re
import threading
import time

from .personas import all_wake_words

LANG_MAP = {"hinglish": "en-IN", "hindi": "hi-IN", "english": "en-IN", "en": "en-IN", "hi": "hi-IN"}


class VoiceLoop:
    """Wake-word voice listener with barge-in and dictation routing. Degrades gracefully."""

    def __init__(self, config, core, state=None, logger=None, recognizer_factory=None,
                 microphone_factory=None, recognizer_module=None):
        self.config = config
        self.core = core
        self.state = state
        self.log = logger
        self._recognizer_factory = recognizer_factory
        self._microphone_factory = microphone_factory
        self._recognizer_module = recognizer_module

        self.recognizer = None
        self.microphone = None
        self.available = False
        self.last_error = ""
        self.last_heard = ""
        self.wake_word = str(config.get("wake_word") or "chikki").strip().lower() or "chikki"
        self.wake_words = all_wake_words(self.wake_word, config.get("wake_words"))
        self.wake_required = bool(config.get("wake_word_required", True))
        self.language = LANG_MAP.get(str(config.get("language") or "hinglish").lower(), "en-IN")

        self._stop_event = threading.Event()
        self._thread = None
        self._lock = threading.RLock()
        self.continuous = True
        self._listen_lock = threading.Lock()

    @property
    def running(self) -> bool:
        return bool(self._thread is not None and self._thread.is_alive())

    def _log_msg(self, level: str, msg: str):
        if self.log is not None:
            try:
                getattr(self.log, level)("Voice: %s", msg)
            except Exception:
                pass

    def _set_available(self, available: bool, error: str = ""):
        self.available = bool(available)
        self.last_error = str(error or "")
        if self.state is not None:
            try:
                self.state.listening = False
            except Exception:
                pass

    def _init_stt(self) -> bool:
        if self.available and self.recognizer is not None and self.microphone is not None:
            return True
        sr = self._recognizer_module
        try:
            if sr is None:
                import speech_recognition as sr  # type: ignore
            recognizer = self._recognizer_factory() if self._recognizer_factory else sr.Recognizer()
            if self._microphone_factory:
                microphone = self._microphone_factory()
            else:
                mic_index = -1
                try:
                    mic_index = int(self.config.get("mic_device_index", -1))
                except (TypeError, ValueError):
                    mic_index = -1
                microphone = sr.Microphone(device_index=mic_index) if mic_index >= 0 else sr.Microphone()
            if not self._microphone_factory:
                try:
                    with microphone as source:
                        recognizer.adjust_for_ambient_noise(source, duration=0.4)
                except Exception:
                    pass
            self.recognizer = recognizer
            self.microphone = microphone
            self._set_available(True, "")
            return True
        except Exception as exc:
            self._set_available(False, f"Voice input unavailable ({type(exc).__name__}: {exc}). "
                                      f"Install PyAudio/PortAudio to enable the microphone; console still works.")
            return False

    # -------------------------------------------------------- transcript
    def _transcribe(self, audio_data) -> str:
        if self.recognizer is None:
            return ""
        sr = self._recognizer_module
        try:
            return str(self.recognizer.recognize_google(audio_data, language=self.language) or "").strip()
        except Exception as exc:
            name = type(exc).__name__
            if sr is not None:
                if isinstance(exc, getattr(sr, "UnknownValueError", ())):
                    return ""
                if isinstance(exc, getattr(sr, "RequestError", ())):
                    self._log_msg("debug", f"speech recognition request failed: {exc}")
                    return ""
            if name in ("UnknownValueError", "WaitTimeoutError"):
                return ""
            self._log_msg("debug", f"transcription error: {exc}")
            return ""

    def _extract_wake_command(self, text: str):
        best = None
        for wake in self.wake_words:
            m = re.search(r"(?:^|\b)" + re.escape(wake) + r"(?:\b|$)", text, flags=re.I)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), m.end())
        if best is None:
            return None
        return text[best[1]:].lstrip(" ,.:;!?-—").strip()

    def _handle_transcript(self, text: str):
        text = str(text or "").strip()
        if not text:
            return {"ok": False, "ignored": True, "error": "empty transcript", "text": ""}
        self.last_heard = text
        core = self.core
        audio = getattr(core, "audio", None)
        dictating = bool(getattr(core, "dictation_on", False))
        if dictating:
            if audio is not None and getattr(audio, "is_speaking", False):
                try:
                    audio.stop()
                except Exception:
                    pass
            try:
                if hasattr(core, "handle_dictation"):
                    result = core.handle_dictation(text, source="voice")
                else:
                    result = core.handle_command(text, source="voice")
            except Exception as exc:
                return {"ok": False, "error": str(exc), "text": text}
            return result if isinstance(result, dict) else {"ok": True, "reply": str(result), "text": text}

        command = text
        if self.wake_required:
            extracted = self._extract_wake_command(text)
            if extracted is None:
                return {"ok": False, "ignored": True, "error": "wake word not detected", "text": text}
            command = extracted
            if not command:
                reply = "Haan Boss, bolo."
                if audio is not None:
                    try:
                        audio.speak(reply, interrupt=True)
                    except Exception:
                        pass
                return {"ok": True, "wake_only": True, "reply": reply, "text": text}
        if audio is not None and getattr(audio, "is_speaking", False):
            try:
                audio.stop()
            except Exception:
                pass
        try:
            result = core.handle_command(command, source="voice")
        except Exception as exc:
            return {"ok": False, "error": str(exc), "text": text, "command": command}
        if isinstance(result, str):
            result = {"ok": True, "reply": result}
        result = result if isinstance(result, dict) else {"ok": True, "reply": str(result)}
        result.setdefault("text", text)
        result.setdefault("command", command)
        return result

    # ------------------------------------------------------------- loop
    def _listen_once(self, timeout=2.0, phrase_limit=10.0):
        sr = None
        try:
            if self._recognizer_module is None:
                import speech_recognition as sr  # type: ignore
            else:
                sr = self._recognizer_module
        except Exception:
            sr = None
        if self.microphone is not None and hasattr(self.microphone, "__enter__"):
            with self.microphone as source:
                return self.recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
        return self.recognizer.listen(self.microphone, timeout=timeout, phrase_time_limit=phrase_limit)

    def listen_once_and_handle(self, source="ptt"):
        """One-shot listen (used by global push-to-talk / wake button)."""
        if not self._listen_lock.acquire(blocking=False):
            return {"ok": False, "error": "already listening"}
        try:
            if not self._init_stt():
                return {"ok": False, "error": self.last_error}
            try:
                self.state.set_status("LISTENING...")
                self.state.listening = True
            except Exception:
                pass
            try:
                audio_data = self._listen_once(timeout=5.0, phrase_limit=14.0)
                text = self._transcribe(audio_data)
                if not text:
                    return {"ok": False, "error": "no speech"}
                self.last_heard = text
                cmd = self._extract_wake_command(text) or text
                return self.core.handle_command(cmd, source=source)
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        finally:
            try:
                self.state.listening = False
            except Exception:
                pass
            self._listen_lock.release()

    def _loop(self):
        if not self._init_stt():
            return
        while not self._stop_event.is_set():
            if self.state is not None:
                try:
                    self.state.listening = True
                except Exception:
                    pass
            try:
                audio_data = self._listen_once()
            except Exception as exc:
                name = type(exc).__name__
                if name in ("WaitTimeoutError",):
                    continue
                if self._stop_event.is_set():
                    break
                self._set_available(bool(self.recognizer and self.microphone),
                                    f"Microphone listen error: {exc}")
                self._stop_event.wait(0.8)
                continue
            finally:
                if self.state is not None:
                    try:
                        self.state.listening = False
                    except Exception:
                        pass
            if self._stop_event.is_set():
                break
            text = self._transcribe(audio_data)
            if not text:
                continue
            try:
                self._handle_transcript(text)
            except Exception as exc:
                self._log_msg("debug", f"transcript handling failed: {exc}")

    def start(self):
        with self._lock:
            if self.running:
                return {"ok": True, "output": "Voice loop already listening, Boss.", "error": "",
                        "data": self.status()}
            if not self._init_stt():
                return {"ok": False, "output": "", "error": self.last_error or "Voice input unavailable.",
                        "data": self.status()}
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._loop, name="chikki-voice", daemon=True)
            self._thread.start()
        return {"ok": True, "output": f"Voice loop listening for wake word '{self.wake_word}', Boss.",
                "error": "", "data": self.status()}

    def stop(self):
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            try:
                thread.join(timeout=1.5)
            except Exception:
                pass
        self._thread = None
        if self.state is not None:
            try:
                self.state.listening = False
            except Exception:
                pass
        return {"ok": True, "output": "Voice loop stopped, Boss.", "error": "", "data": self.status()}

    def status(self):
        return {
            "running": self.running,
            "available": self.available,
            "last_error": self.last_error,
            "wake_word": self.wake_word,
            "wake_required": self.wake_required,
            "language": self.language,
            "last_heard": self.last_heard,
            "dictation": bool(getattr(self.core, "dictation_on", False)),
        }


def console_loop(core, state=None, input_fn=input, print_fn=print, quit_event=None, prompt="Boss> "):
    """Simple text REPL. Stops on EOF, Ctrl+C, /quit or when core requests shutdown."""
    while True:
        if quit_event is not None and quit_event.is_set():
            break
        shutdown_event = getattr(core, "shutdown_requested", None)
        if shutdown_event is not None and hasattr(shutdown_event, "is_set") and shutdown_event.is_set():
            break
        try:
            line = input_fn(prompt)
        except (EOFError, KeyboardInterrupt):
            break
        except Exception as exc:
            print_fn(f"Input error: {exc}")
            break
        if line is None:
            break
        line = str(line).strip()
        if not line:
            continue
        if line.lower() in ("/quit", "/exit", "exit", "quit"):
            break
        try:
            result = core.handle_command(line, source="console")
        except Exception as exc:
            print_fn(f"Core error: {exc}")
            continue
        if isinstance(result, dict):
            reply = result.get("reply") or result.get("output") or result.get("error") or ""
        else:
            reply = str(result or "")
        if reply:
            print_fn(reply)
        shutdown_event = getattr(core, "shutdown_requested", None)
        if shutdown_event is not None and hasattr(shutdown_event, "is_set") and shutdown_event.is_set():
            break
    return {"ok": True, "output": "Console loop ended."}
