"""Python <-> Java/Android bridge.

Uses the `adb` CLI (via subprocess) to communicate with Android devices,
and scaffolds Android APK/AAB projects using the templates in
`android_java/` or the Java ProjectGenerator (if a JDK is available).

The existing `chikki.phone.PhoneBridge` remains the low-level ADB wrapper;
this module is the higher-level hybrid layer: device control + project generation.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .phone import PhoneBridge
from .utils import IS_WINDOWS, is_wsl, which_any


class _DummyConfig:
    """Minimal config object for PhoneBridge when no real Config is available."""
    def get(self, key: str, default=None):
        return default


class AndroidJavaBridge:
    """Bridge to Android devices: ADB control + APK/AAB project generation."""

    def __init__(self, config=None, logger=None) -> None:
        self.config = config or _DummyConfig()
        self.logger = logger
        self.phone = PhoneBridge(self.config, logger=logger)
        self._adb_path: Optional[str] = None

    # ------------------------------------------------------------ adb discovery
    def adb_path(self) -> Optional[str]:
        if self._adb_path is None:
            self._adb_path = self.phone.adb_path() or None
            if self._adb_path is None:
                self._adb_path = which_any("adb", "adb.exe")
        return self._adb_path

    def has_adb(self) -> bool:
        return self.adb_path() is not None

    # ------------------------------------------------------------ device control
    def devices(self) -> Dict[str, Any]:
        return self.phone.devices()

    def connect(self, host: Optional[str] = None) -> Dict[str, Any]:
        return self.phone.connect(host)

    def disconnect(self, host: Optional[str] = None) -> Dict[str, Any]:
        return self.phone.disconnect(host)

    def shell(self, command: str) -> Dict[str, Any]:
        return self.phone.shell(command)

    def tap(self, x: int, y: int) -> Dict[str, Any]:
        return self.phone.tap(x, y)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> Dict[str, Any]:
        return self.phone.swipe(x1, y1, x2, y2, duration_ms)

    def push(self, local_path: str, remote_dir: str = "/sdcard/Download/") -> Dict[str, Any]:
        return self.phone.push(local_path, remote_dir)

    def pull(self, remote_path: str, local_dir: str = ".") -> Dict[str, Any]:
        return self.phone.pull(remote_path, local_dir)

    def lock(self) -> Dict[str, Any]:
        return self.phone.lock()

    def power(self) -> Dict[str, Any]:
        return self.phone.power()

    def unlock(self) -> Dict[str, Any]:
        return self.phone.unlock()

    def install(self, apk_path: str) -> Dict[str, Any]:
        return self.phone.install(apk_path)

    def launch_app(self, package: str) -> Dict[str, Any]:
        return self.phone.launch_app(package)

    # ------------------------------------------------------- project generation
    def project_dir(self) -> Path:
        root = Path(__file__).resolve().parents[1]
        d = root / "android_java" / "out"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def generate_project(self, app_name: str, package_name: str, kind: str = "apk") -> Dict[str, Any]:
        """Scaffold an Android project (APK or AAB) using the templates in android_java/.

        kind: "apk" -> build.gradle + manifest (unsigned APK layout)
        kind: "aab" -> adds bundle output config
        """
        root = Path(__file__).resolve().parents[1]
        tpl_dir = root / "android_java"
        if not tpl_dir.exists():
            return {"ok": False, "output": "", "data": None,
                    "error": f"Template directory not found: {tpl_dir}"}
        # Find template files
        manifest_path = None
        for pattern in ("AndroidManifest.xml", "Manifest.xml"):
            m = list(tpl_dir.glob(pattern))
            if m:
                manifest_path = m[0]
                break
        if manifest_path is None:
            return {"ok": False, "output": "", "data": None,
                    "error": "No AndroidManifest template found in android_java/"}
        out_dir = self.project_dir() / app_name
        out_dir.mkdir(parents=True, exist_ok=True)
        # Copy manifest
        dest = out_dir / "AndroidManifest.xml"
        dest.write_text(manifest_path.read_text(encoding="utf-8"), encoding="utf-8")
        # Write a minimal settings file
        settings = out_dir / "settings.gradle"
        settings.write_text(f"rootProject.name = '{app_name}'\n", encoding="utf-8")
        # Write a build file
        build = out_dir / "build.gradle"
        build.write_text(
            f"plugins {{\n    id 'com.android.application'\n}}\n" if kind == "apk"
            else f"plugins {{\n    id 'com.android.application'\n    id 'com.android.bundle'\n}}\n",
            encoding="utf-8")
        info = {"ok": True, "output": f"Project scaffolded at {out_dir}",
                "data": {"path": str(out_dir)}, "error": ""}
        return info

    # ------------------------------------------------------------ status
    def status(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "adb": self.adb_path(),
            "adb_available": self.has_adb(),
            "project_templates": str(Path(__file__).resolve().parents[1] / "android_java"),
        }


_default_bridge: Optional[AndroidJavaBridge] = None


def get_bridge(config=None, logger=None) -> AndroidJavaBridge:
    global _default_bridge
    if _default_bridge is None:
        _default_bridge = AndroidJavaBridge(config, logger=logger)
    return _default_bridge
