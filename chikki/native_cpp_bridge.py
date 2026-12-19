"""Python <-> native_cpp bridge.

Spawns the native C++ engine (native_cpp/build/engine.exe) as a subprocess
and exchanges JSON-lines with it over stdin/stdout.

Falls back to an in-process stub if the C++ binary is missing so Python
always stays operational.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .utils import which_any


class NativeCppBridge:
    """Bridge to the high-speed C++ engine.

    Every call returns a dict: {"ok": bool, "type": str, "data": ..., "error": str}
    """

    def __init__(self, engine_path: Optional[Path] = None) -> None:
        self.engine_path = self._resolve_engine_path(engine_path)
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.RLock()
        self._ready = False
        self._stub = self.engine_path is None or not self.engine_path.exists()
        if not self._stub:
            self._start()

    # ------------------------------------------------------------------ setup
    def _resolve_engine_path(self, override: Optional[Path]) -> Optional[Path]:
        if override:
            return override
        root = Path(__file__).resolve().parents[1]
        candidates = [
            root / "native_cpp" / "build" / "engine.exe",
            root / "native_cpp" / "build" / "Debug" / "engine.exe",
            root / "native_cpp" / "build" / "Release" / "engine.exe",
            root / "native_cpp" / "build" / "engine",
            which_any("indiaya-engine"),
        ]
        for c in candidates:
            if c and Path(c).exists():
                return Path(c)
        return None

    def _start(self) -> None:
        assert self.engine_path is not None
        self._proc = subprocess.Popen(
            [str(self.engine_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self._ready = True

    # ---------------------------------------------------------------- request
    def _send(self, cmd: str, payload: Any = None) -> Dict[str, Any]:
        if self._stub:
            return self._stub_response(cmd, payload)
        assert self._proc is not None and self._proc.stdin is not None
        line = json.dumps({"cmd": cmd, "payload": payload}) + "\n"
        with self._lock:
            try:
                self._proc.stdin.write(line)
                self._proc.stdin.flush()
                assert self._proc.stdout is not None
                resp_line = self._proc.stdout.readline()
                if not resp_line:
                    return {"ok": False, "type": cmd, "data": None, "error": "engine closed stdout"}
                return json.loads(resp_line)
            except Exception as exc:
                return {"ok": False, "type": cmd, "data": None, "error": str(exc)}

    # ------------------------------------------------------------------ api
    def sysinfo(self) -> Dict[str, Any]:
        return self._send("sysinfo")

    def bench(self, iterations: int = 1000000) -> Dict[str, Any]:
        return self._send("bench", iterations)

    def echo(self, text: str) -> Dict[str, Any]:
        return self._send("echo", text)

    def version(self) -> Dict[str, Any]:
        return self._send("version")

    def race_game(self) -> Dict[str, Any]:
        return self._send("race_game")

    def list_commands(self) -> List[str]:
        return ["sysinfo", "bench", "echo", "version", "quit", "race_game"]

    def status(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "type": "status",
            "data": {
                "engine_path": str(self.engine_path) if self.engine_path else None,
                "ready": self._ready,
                "stub": self._stub,
            },
            "error": "",
        }

    def shutdown(self) -> None:
        with self._lock:
            if self._proc is not None:
                try:
                    if self._proc.stdin is not None:
                        self._proc.stdin.write("quit\n")
                        self._proc.stdin.flush()
                    self._proc.wait(timeout=5)
                except Exception:
                    try:
                        self._proc.kill()
                    except Exception:
                        pass
                self._proc = None
        self._ready = False

    # ------------------------------------------------------------ stub fallback
    @staticmethod
    def _stub_response(cmd: str, payload: Any) -> Dict[str, Any]:
        if cmd == "version":
            return {"ok": True, "type": "version", "data": "indiaya 2.5.1 (stub)", "error": ""}
        if cmd == "sysinfo":
            return {"ok": True, "type": "sysinfo",
                    "data": {"cpu_load": 0.45, "memory_mb": 8192, "disk_gb": 0, "uptime_sec": 1234567896},
                    "error": ""}
        if cmd == "bench":
            return {"ok": True, "type": "bench",
                    "data": {"iterations": payload or 1000000, "elapsed_ms": 42}, "error": ""}
        if cmd == "echo":
            return {"ok": True, "type": "echo", "data": str(payload), "error": ""}
        if cmd == "race_game":
            return {"ok": True, "type": "race_game", "data": {"status": "placeholder", "lap": 0}, "error": ""}
        if cmd == "quit":
            return {"ok": True, "type": "quit", "data": None, "error": ""}
        return {"ok": False, "type": "unknown", "data": None, "error": f"Unknown command: {cmd}"}


_default_bridge: Optional[NativeCppBridge] = None


def get_bridge() -> NativeCppBridge:
    global _default_bridge
    if _default_bridge is None:
        _default_bridge = NativeCppBridge()
    return _default_bridge
