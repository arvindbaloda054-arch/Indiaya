"""Neural-style TTS engine with audio-reactive lip-sync envelope and barge-in."""
from __future__ import annotations

import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import numpy as np

from .utils import (IS_WINDOWS, clamp, is_wsl, run_cmd, strip_markdown, to_windows_path,
                    truncate, which_any, windows_temp_dir)

ENVELOPE_FPS = 60


def read_wav(path):
    """Read a 16-bit PCM WAV file. Returns (float mono samples, sample_rate) or (None, 0)."""
    try:
        with wave.open(str(path), "rb") as wf:
            channels = wf.getnchannels()
            width = wf.getsampwidth()
            rate = wf.getframerate()
            n = wf.getnframes()
            raw = wf.readframes(n)
        if width == 2:
            data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        elif width == 1:
            data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
        elif width == 4:
            data = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
        else:
            return None, 0
        if channels > 1:
            data = data.reshape(-1, channels).mean(axis=1)
        return data, int(rate)
    except Exception:
        return None, 0


def compute_envelope(samples, sr, fps: int = ENVELOPE_FPS):
    """Compute a normalized RMS amplitude envelope at `fps` frames per second."""
    if samples is None or sr <= 0 or len(samples) == 0:
        return np.zeros(0, dtype=np.float32)
    samples = np.asarray(samples, dtype=np.float32)
    hop = max(1, int(sr / fps))
    n_frames = int(np.ceil(len(samples) / hop))
    env = np.zeros(n_frames, dtype=np.float32)
    for i in range(n_frames):
        chunk = samples[i * hop:(i + 1) * hop]
        if len(chunk):
            env[i] = float(np.sqrt(np.mean(chunk * chunk)))
    peak = float(np.percentile(env, 95)) if len(env) else 0.0
    if peak < 1e-5:
        return np.zeros(n_frames, dtype=np.float32)
    env = np.clip(env / peak, 0.0, 1.0)
    # light smoothing so the mouth motion looks fluid yet snaps shut on silence
    if len(env) > 2:
        smoothed = env.copy()
        smoothed[1:-1] = 0.25 * env[:-2] + 0.5 * env[1:-1] + 0.25 * env[2:]
        env = smoothed
    env[env < 0.04] = 0.0
    return env.astype(np.float32)


def pitch_shift(samples, sr, factor: float):
    """Simple resampling pitch shift (factor > 1 raises pitch)."""
    try:
        factor = float(factor)
        if samples is None or len(samples) == 0 or abs(factor - 1.0) < 0.02:
            return samples, sr
        factor = clamp(factor, 0.5, 2.0)
        n_out = max(1, int(len(samples) / factor))
        idx = np.linspace(0, len(samples) - 1, n_out)
        out = np.interp(idx, np.arange(len(samples)), samples).astype(np.float32)
        return out, sr
    except Exception:
        return samples, sr


def silent_envelope(text: str, rate: float = 1.0):
    """Fallback envelope when no TTS backend is available (estimates speech cadence)."""
    text = (text or "").strip()
    duration = max(0.5, (0.25 * len(text.split()) + 0.028 * len(text)) / max(0.5, rate))
    n = max(1, int(duration * ENVELOPE_FPS))
    env = np.zeros(n, dtype=np.float32)
    for i in range(n):
        t = i / ENVELOPE_FPS
        word_phase = (t * 2.8) % 1.0
        syllable = 0.5 + 0.5 * np.sin(t * 19.0) * np.sin(t * 7.3 + 0.6)
        env[i] = max(0.0, syllable) * (1.0 if word_phase < 0.78 else 0.0)
    peak = float(env.max()) if len(env) else 0.0
    if peak > 0:
        env = env / peak
    return env, duration


SAPI_SCRIPT = r"""
param(
    [Parameter(Mandatory=$true)][string]$TextPath,
    [Parameter(Mandatory=$true)][string]$OutPath,
    [string]$Gender = "male",
    [double]$Rate = 1.0,
    [double]$Volume = 1.0
)
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $voices = $synth.GetInstalledVoices()
    $want = $Gender.ToLower()
    $target = $voices | Where-Object {
        $_.Enabled -and ($_.VoiceInfo.Gender.ToString().ToLower() -eq $want -or $_.VoiceInfo.Name.ToLower().Contains($want))
    } | Select-Object -First 1
    if (-not $target) { $target = $voices | Where-Object { $_.Enabled } | Select-Object -First 1 }
    if ($target) { try { $synth.SelectVoice($target.VoiceInfo.Name) } catch {} }
    $synth.Rate = [Math]::Max(-10, [Math]::Min(10, [int](($Rate - 1.0) * 5)))
    $synth.Volume = [Math]::Max(0, [Math]::Min(100, [int]($Volume * 100)))
    $text = [System.IO.File]::ReadAllText($TextPath, [System.Text.Encoding]::UTF8)
    $synth.SetOutputToWaveFile($OutPath)
    $synth.Speak($text)
} catch {
    Write-Error $_.Exception.Message
    exit 1
} finally {
    try { $synth.Dispose() } catch {}
}
"""


class AudioEngine:
    """Multi-backend TTS with shared amplitude envelope for HUD lip-sync."""

    def __init__(self, config, logger=None, force_backend: str | None = None):
        self.config = config
        self.log = logger
        self._lock = threading.RLock()
        self.enabled = bool(config.voice_enabled) and force_backend != "disabled"
        self.gender = str(config.voice_gender or "male").lower()
        if self.gender not in ("male", "female"):
            self.gender = "male"
        self.rate = clamp(float(config.speech_rate or 1.0), 0.5, 2.0)
        self.pitch = clamp(float(config.speech_pitch or 1.0), 0.5, 2.0)
        self.volume = clamp(float(config.tts_volume or 1.0), 0.0, 1.0)
        self.force_backend = force_backend
        self._listeners = []

        self._queue: queue.Queue = queue.Queue()
        self._worker = None
        self._generation = 0
        self._cancel_evt = threading.Event()
        self._shutdown = False

        self._speaking = False
        self._envelope = np.zeros(0, dtype=np.float32)
        self._play_start = 0.0
        self._dur = 0.0
        self._channel = None
        self._proc = None
        self._current_text = ""

        self.powershell = None
        self.espeak = None
        self.pygame = None
        self.mixer_ok = False
        self._init_backends()

    # ------------------------------------------------------------ backends
    def _init_backends(self):
        candidates = [
            which_any(["powershell.exe", "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"])
            if (is_wsl() or IS_WINDOWS) else None,
            which_any("pwsh") if not IS_WINDOWS else None,
        ]
        self.powershell = next((c for c in candidates if c), None)
        self.espeak = which_any(["espeak-ng", "espeak"])
        try:
            import pygame  # type: ignore
            self.pygame = pygame
            try:
                if not pygame.mixer.get_init():
                    pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=1024)
                self.mixer_ok = bool(pygame.mixer.get_init())
            except Exception as exc:
                self.mixer_ok = False
                if self.log:
                    self.log.warning("Audio device unavailable (mixer init failed: %s); playback will be silent.", exc)
        except Exception:
            self.pygame = None
            self.mixer_ok = False

        if self.force_backend:
            base = self.config.path("tmp", "tts")
            base.mkdir(parents=True, exist_ok=True)
            self.tmpdir = str(base)
        elif self.powershell:
            self.tmpdir = os.path.join(windows_temp_dir(), "chikki_tts")
            try:
                os.makedirs(self.tmpdir, exist_ok=True)
            except Exception:
                self.tmpdir = tempfile.mkdtemp(prefix="chikki_tts_")
        else:
            self.tmpdir = tempfile.mkdtemp(prefix="chikki_tts_")
        self._sapi_script_path = os.path.join(self.tmpdir, "_chikki_sapi.ps1")
        if self.powershell:
            try:
                with open(self._sapi_script_path, "w", encoding="utf-8") as fh:
                    fh.write(SAPI_SCRIPT)
            except Exception:
                self._sapi_script_path = None

    def backend_name(self) -> str:
        if self.force_backend:
            return self.force_backend
        # prefer natural neural backend when configured
        try:
            if bool(self.config.get("backend_tts", True)) and str(self.config.get("backend_url") or "").strip():
                return "neural"
        except Exception:
            pass
        if self.powershell and self._sapi_script_path:
            return "sapi"
        try:
            import pyttsx3  # noqa: F401
            return "pyttsx3"
        except Exception:
            pass
        if self.espeak:
            return "espeak"
        return "silent"

    def available_voices(self):
        if self.powershell and self._sapi_script_path and not self.force_backend:
            cmd = ("Add-Type -AssemblyName System.Speech; "
                   "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                   "$s.GetInstalledVoices() | ForEach-Object { "
                   "$_.VoiceInfo.Name + '|' + $_.VoiceInfo.Gender + '|' + $_.VoiceInfo.Culture }; "
                   "$s.Dispose()")
            res = run_cmd([self.powershell, "-NoProfile", "-Command", cmd], timeout=12)
            voices = []
            for line in res["out"].splitlines():
                parts = [p.strip() for p in line.split("|")]
                if len(parts) >= 3 and parts[0]:
                    voices.append({"name": parts[0], "gender": parts[1].lower(), "culture": parts[2]})
            if voices:
                return voices
        return [{"name": "default-male", "gender": "male", "culture": "en-US"},
                {"name": "default-female", "gender": "female", "culture": "en-US"}]

    # ----------------------------------------------------------- listeners
    def add_listener(self, cb):
        if cb not in self._listeners:
            self._listeners.append(cb)

    def _notify(self, event: str, data=None):
        for cb in list(self._listeners):
            try:
                cb(event, data)
            except Exception:
                pass

    # ------------------------------------------------------------ synthesis
    def _synth_sapi(self, text: str, path: str):
        if not (self.powershell and self._sapi_script_path):
            return False
        try:
            self._write_text(text, path + ".txt")
            ps = self.powershell
            args = [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", self._sapi_script_path,
                    "-TextPath", path + ".txt", "-OutPath", path,
                    "-Gender", self.gender, "-Rate", str(self.rate), "-Volume", str(self.volume)]
            res = run_cmd(args, timeout=45)
            if res["ok"] and os.path.exists(path) and os.path.getsize(path) > 100:
                return True
            if self.log:
                self.log.debug("SAPI TTS failed: %s", res.get("error"))
        except Exception as exc:
            if self.log:
                self.log.debug("SAPI TTS error: %s", exc)
        return False

    def _synth_pyttsx3(self, text: str, path: str):
        if self.force_backend:
            return False
        try:
            import pyttsx3
            engine = pyttsx3.init()
            voices = engine.getProperty("voices") or []
            chosen = None
            for v in voices:
                blob = f"{getattr(v, 'id', '')} {getattr(v, 'name', '')}".lower()
                vgender = str(getattr(v, "gender", "") or "").lower()
                if self.gender in blob or (self.gender == "female" and "female" in vgender) or \
                        (self.gender == "male" and "male" in vgender):
                    chosen = v
                    if self.gender in blob:
                        break
            if chosen is not None:
                try:
                    engine.setProperty("voice", chosen.id)
                except Exception:
                    pass
            engine.setProperty("rate", int(clamp(175 * self.rate, 80, 400)))
            engine.setProperty("volume", self.volume)
            engine.save_to_file(text, path)
            engine.runAndWait()
            try:
                engine.stop()
            except Exception:
                pass
            return os.path.exists(path) and os.path.getsize(path) > 100
        except Exception as exc:
            if self.log:
                self.log.debug("pyttsx3 TTS failed: %s", exc)
            return False

    def _synth_espeak(self, text: str, path: str):
        if not self.espeak:
            return False
        try:
            variant = "f3" if self.gender == "female" else "m3"
            args = [self.espeak, "-v", f"en-us+{variant}", "-s", str(int(clamp(175 * self.rate, 80, 450))),
                    "-p", str(int(clamp(50 * self.pitch, 0, 99))), "-w", path, text]
            res = run_cmd(args, timeout=30)
            return res["ok"] and os.path.exists(path) and os.path.getsize(path) > 44
        except Exception:
            return False

    @staticmethod
    def _write_text(text: str, path: str):
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
        except Exception:
            pass

    def _synth_backend(self, text: str, wav_path: str) -> bool:
        """Natural neural voice from the Vercel backend (Gemini TTS)."""
        try:
            from .backend_client import VercelBackend
            backend = VercelBackend(self.config.get("backend_url"), timeout=25.0)
            if not backend.configured:
                return False
            wav = backend.tts(text, persona=self.config.get("persona") or "vani", gender=self.gender)
            if not wav:
                if self.log:
                    self.log.warning("Neural voice backend returned no audio (%s); "
                                     "check backend URL / GEMINI_API_KEY on Vercel.", backend.last_error or "empty")
                return False
            with open(wav_path, "wb") as fh:
                fh.write(wav)
            return True
        except Exception as exc:
            if self.log:
                self.log.warning("Neural voice backend failed: %s", exc)
            return False

    def _synthesize(self, text: str, wav_path: str):
        """Returns (wav_path_or_None, envelope, duration)."""
        backend = self.backend_name()
        ok = False
        neural_failed = False
        use_backend = bool(self.config.get("backend_tts", True)) and bool(str(self.config.get("backend_url") or "").strip())
        if use_backend:
            ok = self._synth_backend(text, wav_path)
            if ok:
                backend = "backend"
            else:
                neural_failed = True
        allow_local = bool(self.config.get("voice_local_fallback", False))
        if not ok and neural_failed and not allow_local:
            env, duration = silent_envelope(text, self.rate)
            return None, env, duration
        # explicit silent backend: only use neural/backend result, never local engines
        if self.force_backend == "silent":
            if not ok:
                env, duration = silent_envelope(text, self.rate)
                return None, env, duration
        elif not ok:
            # try local engines (including when neural failed but fallback allowed)
            if self.powershell and self._sapi_script_path:
                ok = self._synth_sapi(text, wav_path)
            if not ok:
                try:
                    import pyttsx3  # noqa: F401
                    ok = self._synth_pyttsx3(text, wav_path)
                except Exception:
                    ok = False
            if not ok and self.espeak:
                ok = self._synth_espeak(text, wav_path)
        if ok:
            samples, sr = read_wav(wav_path)
            if samples is not None and len(samples) > 0 and sr > 0:
                if abs(self.pitch - 1.0) >= 0.03 and backend != "espeak":
                    samples, sr = pitch_shift(samples, sr, self.pitch)
                    try:
                        self._write_wav(wav_path, samples, sr)
                    except Exception:
                        pass
                env = compute_envelope(samples, sr)
                duration = len(samples) / float(sr)
                if duration > 0.05 and len(env) > 0:
                    return wav_path, env, duration
        env, duration = silent_envelope(text, self.rate)
        return None, env, duration

    @staticmethod
    def _write_wav(path, samples, sr):
        data = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
        pcm = (data * 32767.0).astype("<i2")
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(int(sr))
            wf.writeframes(pcm.tobytes())

    # ------------------------------------------------------------- playback
    def _play(self, wav_path, env, duration, token):
        with self._lock:
            if token != self._generation:
                return
            self._envelope = env
            self._dur = float(duration)
            self._play_start = time.monotonic()
            self._speaking = True
            self._channel = None
            self._proc = None
        self._notify("start", self._current_text)
        cancel = self._cancel_evt
        try:
            if wav_path and self.mixer_ok and self.pygame is not None:
                try:
                    sound = self.pygame.mixer.Sound(wav_path)
                    channel = sound.play()
                    with self._lock:
                        self._channel = channel
                        self._dur = float(sound.get_length() or duration)
                        self._play_start = time.monotonic()
                    while channel is not None and channel.get_busy():
                        if cancel.wait(0.01):
                            break
                        if token != self._generation:
                            break
                    try:
                        if channel is not None and (cancel.is_set() or token != self._generation):
                            channel.stop()
                    except Exception:
                        pass
                    self._done_playing(token)
                    return
                except Exception as exc:
                    if self.log:
                        self.log.warning("Audio playback failed for %s: %s", wav_path, exc)
            if wav_path and self.powershell and not IS_WINDOWS:
                winpath = to_windows_path(wav_path)
                if winpath:
                    ps1 = os.path.join(self.tmpdir, "_chikki_play.ps1")
                    try:
                        with open(ps1, "w", encoding="utf-8") as fh:
                            fh.write("param([string]$Path)\n"
                                     "$p = New-Object System.Media.SoundPlayer $Path\n"
                                     "$p.PlaySync()\n")
                        wp = to_windows_path(ps1)
                        if wp:
                            proc = subprocess.Popen(
                                [self.powershell, "-NoProfile", "-ExecutionPolicy", "Bypass",
                                 "-File", wp, "-Path", winpath],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                            )
                            with self._lock:
                                self._proc = proc
                            started = time.monotonic()
                            while proc.poll() is None and (time.monotonic() - started) < self._dur + 1.5:
                                if cancel.wait(0.01) or token != self._generation:
                                    break
                            if proc.poll() is None and (cancel.is_set() or token != self._generation):
                                try:
                                    proc.terminate()
                                except Exception:
                                    pass
                            if proc.poll() is not None and (time.monotonic() - started) < 0.12 and proc.returncode not in (0, None):
                                raise RuntimeError("SoundPlayer failed to start")
                            time.sleep(min(0.05, max(0.0, self._dur - (time.monotonic() - started))))
                            self._done_playing(token)
                            return
                    except Exception as exc:
                        if self.log:
                            self.log.warning("SoundPlayer playback failed: %s", exc)
            # virtual clock playback (keeps lip-sync alive without an audio device)
            deadline = time.monotonic() + self._dur
            while True:
                if cancel.wait(0.01) or token != self._generation:
                    break
                if time.monotonic() >= deadline:
                    break
            self._done_playing(token)
        except Exception as exc:
            if self.log:
                self.log.debug("Playback error: %s", exc)
            self._done_playing(token)

    def _done_playing(self, token):
        with self._lock:
            if token != self._generation:
                return
            self._speaking = False
            self._envelope = np.zeros(0, dtype=np.float32)
            self._dur = 0.0
            self._channel = None
            self._proc = None
        self._notify("end", None)

    # --------------------------------------------------------------- worker
    def _ensure_worker(self):
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._worker_loop, name="ChikkiTTS", daemon=True)
            self._worker.start()

    def _worker_loop(self):
        while not self._shutdown:
            try:
                item = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if item is None:
                break
            text, token, done_evt, blocking = item
            try:
                if token != self._generation or self._cancel_evt.is_set():
                    continue
                wav_path = None
                if self.enabled:
                    wav_path = os.path.join(self.tmpdir, f"speech_{token}_{int(time.time() * 1000)}.wav")
                if wav_path:
                    wav_path, env, duration = self._synthesize(text, wav_path)
                else:
                    env, duration = silent_envelope(text, self.rate)
                    wav_path = None
                if token != self._generation:
                    self._cleanup(wav_path)
                    continue
                self._current_text = text
                self._play(wav_path, env, duration, token)
                self._cleanup(wav_path)
            except Exception as exc:
                if self.log:
                    self.log.debug("TTS worker error: %s", exc)
                self._done_playing(token)
            finally:
                if done_evt is not None:
                    done_evt.set()

    @staticmethod
    def _cleanup(wav_path):
        if not wav_path:
            return
        for p in (wav_path, wav_path + ".txt"):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass

    # ----------------------------------------------------------------- API
    def speak(self, text: str, interrupt: bool = True, blocking: bool = False):
        if not self.enabled:
            return False
        text = strip_markdown(text)
        if not text:
            return False
        text = truncate(text, 900)
        if interrupt:
            self.stop()
        with self._lock:
            token = self._generation
            done_evt = threading.Event() if blocking else None
            self._queue.put((text, token, done_evt, blocking))
        self._ensure_worker()
        if blocking:
            done_evt.wait(timeout=min(90.0, 5.0 + len(text) * 0.12 / max(0.5, self.rate)))
        return True

    def stop(self):
        """Instant barge-in: cut current speech and clear queued utterances."""
        with self._lock:
            self._generation += 1
            self._cancel_evt.set()
            channel = self._channel
            proc = self._proc
            was_speaking = self._speaking
            self._speaking = False
            self._envelope = np.zeros(0, dtype=np.float32)
            self._dur = 0.0
            self._channel = None
            self._proc = None
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        if channel is not None:
            try:
                channel.stop()
            except Exception:
                pass
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass
        self._cancel_evt.clear()
        if was_speaking:
            self._notify("end", None)
        return True

    @property
    def is_speaking(self) -> bool:
        with self._lock:
            return bool(self._speaking)

    @property
    def amplitude(self) -> float:
        with self._lock:
            if not self._speaking or len(self._envelope) == 0:
                return 0.0
            elapsed = time.monotonic() - self._play_start
            if elapsed < 0 or elapsed >= self._dur:
                return 0.0
            idx = int(elapsed * ENVELOPE_FPS)
            if idx >= len(self._envelope):
                return 0.0
            return float(self._envelope[idx])

    @property
    def current_text(self) -> str:
        with self._lock:
            return self._current_text

    # ------------------------------------------------------------ settings
    def set_gender(self, gender: str):
        gender = str(gender or "").lower().strip()
        if gender in ("male", "female"):
            self.gender = gender
            self.config.set("voice_gender", gender)
            return True
        return False

    def set_rate(self, rate):
        self.rate = clamp(float(rate), 0.5, 2.0)
        self.config.set("speech_rate", round(self.rate, 2))
        return self.rate

    def set_pitch(self, pitch):
        self.pitch = clamp(float(pitch), 0.5, 2.0)
        self.config.set("speech_pitch", round(self.pitch, 2))
        return self.pitch

    def set_volume(self, volume):
        self.volume = clamp(float(volume), 0.0, 1.0)
        self.config.set("tts_volume", round(self.volume, 2))
        return self.volume

    def set_enabled(self, enabled: bool):
        self.enabled = bool(enabled)
        self.config.set("voice_enabled", self.enabled)
        if not self.enabled:
            self.stop()
        return self.enabled

    def shutdown(self):
        self.stop()
        self._shutdown = True
        try:
            self._queue.put_nowait(None)
        except Exception:
            pass
        if self._worker is not None and self._worker.is_alive():
            self._worker.join(timeout=1.5)
