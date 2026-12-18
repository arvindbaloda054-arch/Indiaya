"""Predictive Context Watchdog: active-app detection, performance tuning & fatigue alerts."""
from __future__ import annotations

import os
import subprocess
import threading
import time

from .utils import run_cmd, which_any

CONTEXT_RULES = {
    "rendering": ["blender", "obs64", "obs.exe", "obs", "adobe premiere", "premiere", "afterfx", "adobe after effects",
                  "davinci", "resolve", "ffmpeg", "unity", "unrealeditor", "unreal", "cinema 4d", "c4d",
                  "handbrake", "kdenlive", "shotcut", "vegas", "natron"],
    "gaming": ["steam", "steamwebhelper", "valorant", "cs2", "csgo", "counter-strike", "gta", "gtav", "minecraft",
               "fortnite", "league of legends", "leagueclient", "dota2", "pubg", "bgmi", "rocketleague",
               "eldenring", "cyberpunk", "witcher", "fifa", "fc24", "fc25", "apex", "destiny2", "overwatch",
               "genshin", "freefire", "among us", "amongus", "epicgameslauncher", "battle.net", "riotclient",
               "game", "emulator", "retroarch", "dolphin", "pcsx2", "rpcs3", "xemu"],
    "coding": ["code", "code.exe", "vscode", "pycharm", "idea64", "idea", "webstorm", "sublime_text", "sublime",
               "cursor", "nvim", "vim", "emacs", "zed", "devenv", "android studio", "studio64", "eclipse",
               "fleet", "atom", "brackets", "kate", "gedit", "postman", "insomnia", "docker desktop"],
}

CONTEXT_MODES = {"rendering": "MATRIX", "gaming": "PURGE", "coding": "CODE"}

CONTEXT_LABELS = {
    "rendering": "RENDERING",
    "gaming": "GAMING",
    "coding": "CODING",
    "IDLE": "IDLE",
}


class ContextWatchdog:
    """Background thread that predicts what Boss is doing and tunes Chikki accordingly."""

    def __init__(self, config, state=None, logger=None, on_event=None, process_provider=None,
                 clock=None, idle_provider=None, optimizer=None):
        self.config = config
        self.state = state
        self.log = logger
        self.on_event = on_event
        self.process_provider = process_provider or self._psutil_processes
        self.clock = clock or time.time
        self.idle_provider = idle_provider or self._idle_seconds
        self.optimizer = optimizer or self._default_optimize
        self.enabled = bool(config.get("watchdog_enabled", True))
        self.interval = max(0.5, float(config.get("watchdog_interval") or 5.0))
        self.fatigue_limit = max(0.0, float(config.get("fatigue_minutes") or 50) * 60.0)
        self.context = "IDLE"
        self.previous_context = "IDLE"
        self.confidence = 0.0
        self.matched = []
        self.since = self.clock()
        self.active_seconds = 0.0
        self._next_fatigue_at = self.fatigue_limit
        self._last_tick = None
        self._optimized_for = None
        self._low_priority_done = False
        self._thread = None
        self._stop_evt = threading.Event()
        self._tick_lock = threading.RLock()
        self.last_result = {}

    # ------------------------------------------------------------ providers
    @staticmethod
    def _psutil_processes():
        try:
            import psutil  # type: ignore
            names = []
            for p in psutil.process_iter(["name"]):
                try:
                    n = p.info.get("name")
                    if n:
                        names.append(n)
                except Exception:
                    continue
            return names
        except Exception:
            return []

    @staticmethod
    def _idle_seconds():
        try:
            if os.name == "nt":
                import ctypes
                from ctypes import wintypes

                class LASTINPUTINFO(ctypes.Structure):
                    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]
                lii = LASTINPUTINFO()
                lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
                if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
                    return max(0.0, (ctypes.windll.kernel32.GetTickCount() - lii.dwTime) / 1000.0)
            else:
                exe = which_any("xprintidle")
                if exe:
                    res = run_cmd([exe], timeout=2)
                    if res["ok"] and res["out"].strip().isdigit():
                        return int(res["out"].strip()) / 1000.0
        except Exception:
            pass
        return 0.0

    # ----------------------------------------------------------- classifier
    @staticmethod
    def classify(process_names):
        names = [str(n or "").lower() for n in process_names]
        best_ctx, best_matched, best_score = "IDLE", [], 0.0
        for ctx, keywords in CONTEXT_RULES.items():
            matched = set()
            for name in names:
                if not name:
                    continue
                base = name[:-4] if name.endswith(".exe") else name
                for kw in keywords:
                    if base == kw or name == kw or (len(kw) >= 5 and kw in name):
                        matched.add(name)
                        break
            if len(matched) > best_score:
                best_ctx, best_matched, best_score = ctx, sorted(matched), float(len(matched))
        if best_ctx == "IDLE":
            return "IDLE", 0.0, []
        confidence = min(0.98, 0.55 + 0.12 * best_score)
        return best_ctx, round(confidence, 2), best_matched

    # -------------------------------------------------------------- optimize
    def _default_optimize(self, context, matched):
        actions = []
        try:
            if not self._low_priority_done:
                if os.name == "nt":
                    try:
                        import psutil  # type: ignore
                        psutil.Process().nice(getattr(psutil, "BELOW_NORMAL_PRIORITY_CLASS", 1))
                        actions.append("Lowered Chikki's CPU priority for the foreground workload")
                    except Exception:
                        pass
                else:
                    try:
                        cur = os.nice(0)
                        if cur < 10:
                            os.nice(5)
                            actions.append("Lowered Chikki's CPU priority so the foreground app runs smoother")
                    except Exception:
                        pass
                self._low_priority_done = True
        except Exception:
            pass
        if context == "gaming":
            actions.append("Performance profile: GAMING (heavy background analysis paused)")
        elif context == "rendering":
            actions.append("Performance profile: RENDERING (keeping Chikki light and responsive)")
        return {"context": context, "actions": actions, "matched": matched}

    # ---------------------------------------------------------------- tick
    def tick(self, now=None):
        with self._tick_lock:
            now = float(self.clock() if now is None else now)
            events = []
            if now < self.since:
                self.since = now
            try:
                names = list(self.process_provider())
            except Exception as exc:
                if self.log:
                    self.log.debug("Watchdog process provider failed: %s", exc)
                names = []
            context, confidence, matched = self.classify(names)
            changed = context != self.context
            self.previous_context = self.context
            if changed:
                self.context = context
                self.confidence = confidence
                self.matched = matched
                self.since = now
                events.append(("context", {"context": context, "previous": self.previous_context,
                                           "confidence": confidence, "matched": matched}))
                if self.state is not None:
                    if context == "IDLE":
                        try:
                            self.state.set_context("MONITORING")
                        except Exception:
                            pass
                    else:
                        try:
                            self.state.set_context(f"{CONTEXT_LABELS.get(context, context)} · {len(matched)} APP")
                        except Exception:
                            pass
                if context in ("gaming", "rendering"):
                    try:
                        result = self.optimizer(context, matched) or {}
                    except Exception as exc:
                        result = {"error": str(exc)}
                    if self._optimized_for != context:
                        self._optimized_for = context
                        events.append(("optimize", result))
                elif context == "IDLE":
                    self._optimized_for = None

            # ---------- fatigue tracking ----------
            delta = 0.0
            if self._last_tick is not None:
                delta = max(0.0, min(now - self._last_tick, self.interval * 4.0))
            self._last_tick = now
            idle = 0.0
            try:
                idle = float(self.idle_provider() or 0.0)
            except Exception:
                idle = 0.0
            if idle >= 300.0:
                self.active_seconds = 0.0
                self._next_fatigue_at = self.fatigue_limit
            elif idle < 60.0:
                self.active_seconds += delta
            if self.fatigue_limit > 0 and self.active_seconds >= self._next_fatigue_at:
                events.append(("fatigue", {"active_seconds": round(self.active_seconds, 1),
                                           "active_minutes": int(self.active_seconds // 60),
                                           "context": self.context}))
                self._next_fatigue_at += self.fatigue_limit
                if self.state is not None:
                    try:
                        self.state.set_context("FATIGUE ALERT · BREAK ADVISED")
                    except Exception:
                        pass

            for kind, payload in events:
                if self.on_event is not None:
                    try:
                        self.on_event(kind, payload)
                    except Exception as exc:
                        if self.log:
                            self.log.debug("Watchdog callback error: %s", exc)
            self.last_result = {"context": self.context, "confidence": self.confidence,
                                "matched": list(self.matched), "changed": changed,
                                "active_seconds": round(self.active_seconds, 1),
                                "events": [k for k, _ in events]}
            return {"context": self.context, "changed": changed, "events": events,
                    "confidence": self.confidence, "matched": list(self.matched),
                    "active_seconds": round(self.active_seconds, 1)}

    # ----------------------------------------------------------- lifecycle
    def _tick_for(self, now, context_payload=None, fatigue_payload=None):
        pass

    def _loop(self):
        while not self._stop_evt.wait(self.interval):
            if not self.enabled:
                continue
            try:
                self.tick()
            except Exception as exc:
                if self.log:
                    self.log.debug("Watchdog tick error: %s", exc)

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return False
        self._stop_evt.clear()
        self._thread = threading.Thread(target=self._loop, name="ChikkiWatchdog", daemon=True)
        self._thread.start()
        return True

    def stop(self):
        self._stop_evt.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None

    @property
    def running(self):
        return bool(self._thread is not None and self._thread.is_alive())

    def set_enabled(self, enabled: bool):
        self.enabled = bool(enabled)
        self.config.set("watchdog_enabled", self.enabled)
        return self.enabled

    def status(self):
        return {
            "enabled": self.enabled, "running": self.running, "context": self.context,
            "confidence": self.confidence, "matched": list(self.matched),
            "active_minutes": int(self.active_seconds // 60),
            "fatigue_limit_minutes": self.fatigue_limit / 60.0,
            "last_result": self.last_result,
        }
