"""ADB / wireless bridge for controlling a connected Android phone."""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import time
from pathlib import Path

from .utils import IS_WINDOWS, is_wsl, which_any

APP_PACKAGES = {
    "youtube": "com.google.android.youtube",
    "whatsapp": "com.whatsapp",
    "instagram": "com.instagram.android",
    "chrome": "com.android.chrome",
    "camera": "com.android.camera",
    "spotify": "com.spotify.music",
    "settings": "com.android.settings",
    "telegram": "org.telegram.messenger",
    "gmail": "com.google.android.gm",
    "maps": "com.google.android.apps.maps",
    "phone": "com.android.dialer",
    "dialer": "com.android.dialer",
    "messages": "com.google.android.apps.messaging",
    "play store": "com.android.vending",
    "playstore": "com.android.vending",
    "files": "com.google.android.documentsui",
    "clock": "com.google.android.deskclock",
    "calculator": "com.google.android.calculator",
}


def _ok(output="", data=None):
    return {"ok": True, "output": str(output), "data": data, "error": ""}


def _err(error):
    return {"ok": False, "output": "", "data": None, "error": str(error)}


class PhoneBridge:
    def __init__(self, config, logger=None, runner=None):
        self.config = config
        self.log = logger
        self._runner = runner
        self.last_error = ""

    def adb_path(self):
        configured = str(self.config.get("adb_path") or "").strip()
        candidates = [configured] if configured else []
        candidates += [os.environ.get("ADB_PATH", ""), which_any("adb"), which_any("adb.exe")]
        if is_wsl() or IS_WINDOWS:
            candidates += [
                "/mnt/c/platform-tools/adb.exe",
                "/mnt/c/Android/platform-tools/adb.exe",
                "/mnt/c/Users/*/AppData/Local/Android/Sdk/platform-tools/adb.exe",
                "/mnt/c/Program Files/Android/platform-tools/adb.exe",
            ]
        candidates += [str(Path.home() / "Android/Sdk/platform-tools/adb"),
                       str(Path.home() / "platform-tools/adb")]
        for cand in candidates:
            if not cand:
                continue
            if "*" in cand:
                for match in glob.glob(cand):
                    if os.path.exists(match):
                        return match
                continue
            if os.path.exists(cand):
                return cand
            found = shutil.which(cand)
            if found:
                return found
        return None

    def _run(self, args, timeout=25, binary=False):
        adb = self.adb_path()
        if not adb:
            self.last_error = "ADB not found"
            return None, "ADB not found. Install Android platform-tools and add adb to PATH, "
        cmd = [adb] + [str(a) for a in args]
        try:
            if self._runner is not None:
                res = self._runner(cmd, timeout=timeout)
            else:
                kwargs = {}
                if IS_WINDOWS:
                    kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                res = subprocess.run(cmd, capture_output=True, timeout=timeout, **kwargs)
        except subprocess.TimeoutExpired:
            return None, f"ADB command timed out after {timeout}s"
        except Exception as exc:
            return None, f"ADB command failed: {exc}"
        rc = getattr(res, "returncode", 0)
        out = getattr(res, "stdout", b"") or b""
        err = getattr(res, "stderr", b"") or b""
        if isinstance(out, bytes) and not binary:
            out = out.decode("utf-8", "replace")
        if isinstance(err, bytes):
            err = err.decode("utf-8", "replace")
        return {"rc": rc, "out": out, "err": err}, ""

    @staticmethod
    def _friendly_error(out, err, default="ADB command failed"):
        text = (str(err or "") + "\n" + str(out or "")).strip()
        if not text:
            return default
        low = text.lower()
        if "no devices" in low or "device not found" in low or "no devices/emulators found" in low:
            return "No Android phone is connected, Boss. Enable USB debugging or use wireless ADB connect first."
        if "unauthorized" in low:
            return "Phone is connected but unauthorized, Boss. Accept the USB debugging prompt on the phone."
        if "offline" in low:
            return "Phone is offline, Boss. Reconnect the USB cable or wireless ADB."
        if "not found" in low:
            return f"ADB reported: {text.splitlines()[0][:160]}"
        return text.splitlines()[0][:200]

    # ------------------------------------------------------------- commands
    def devices(self):
        res, err = self._run(["devices", "-l"])
        if res is None:
            return _err(err)
        if res["rc"] != 0:
            return _err(self._friendly_error(res["out"], res["err"]))
        devices = []
        for line in str(res["out"]).splitlines():
            line = line.strip()
            if not line or line.startswith("List of devices") or line.startswith("*"):
                continue
            parts = line.split()
            if len(parts) >= 2:
                devices.append({"serial": parts[0], "state": parts[1], "detail": " ".join(parts[2:])})
        if not devices:
            return _ok("No Android devices connected, Boss. Plug in via USB or run wireless connect.", [])
        lines = [f"{d['serial']} — {d['state']} {d['detail']}" for d in devices]
        return _ok(f"Connected Android devices ({len(devices)}):\n" + "\n".join(lines), devices)

    def connect(self, host=None):
        host = str(host or self.config.get("phone_default_host") or "").strip()
        if not host:
            return _err("Give me the phone's IP:port for wireless ADB, Boss (e.g. 192.168.1.50:5555). Enable Wireless debugging in Developer options.")
        if ":" not in host and not host.startswith("adb"):
            host = host + ":5555"
        res, err = self._run(["connect", host], timeout=20)
        if res is None:
            return _err(err)
        out = str(res["out"]).strip() or str(res["err"]).strip()
        if res["rc"] == 0 and ("connected" in out.lower() or "already" in out.lower()):
            return _ok(f"Wireless ADB result: {out}", {"host": host})
        return _err(f"Could not connect to {host}, Boss. {out[:180] or 'Make sure wireless debugging is enabled.'}")

    def disconnect(self, host=None):
        args = ["disconnect"] + ([host] if host else [])
        res, err = self._run(args, timeout=10)
        if res is None:
            return _err(err)
        return _ok(str(res["out"]).strip() or "Disconnected", None) if res["rc"] == 0 else _err(self._friendly_error(res["out"], res["err"]))

    @staticmethod
    def _resolve_package(app):
        app = str(app or "").strip()
        low = app.lower()
        if low in APP_PACKAGES:
            return APP_PACKAGES[low]
        return app

    def launch_app(self, package):
        pkg = self._resolve_package(package)
        if not pkg:
            return _err("No app name or package given, Boss.")
        if "." not in pkg and not pkg.startswith("com."):
            return _err(f"Unknown app '{package}', Boss. Give an Android package name like com.whatsapp.")
        res, err = self._run(["shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1"], timeout=20)
        if res is None:
            return _err(err)
        out = str(res["out"]) + "\n" + str(res["err"])
        if res["rc"] != 0 or "No activities found" in out or "monkey aborted" in out.lower():
            return _err(f"Could not launch {pkg} on the phone, Boss. {out.strip().splitlines()[-1][:160] if out.strip() else ''}")
        return _ok(f"Launched {pkg} on the phone, Boss.", {"package": pkg})

    def push(self, local_path, remote_dir="/sdcard/Download/"):
        p = Path(str(local_path)).expanduser()
        if not p.exists():
            return _err(f"Local file not found: {p}, Boss.")
        remote = str(remote_dir or "/sdcard/Download/")
        if remote.endswith("/"):
            remote = remote + p.name
        res, err = self._run(["push", str(p), remote], timeout=90)
        if res is None:
            return _err(err)
        if res["rc"] != 0:
            return _err(f"File transfer failed, Boss. {self._friendly_error(res['out'], res['err'])}")
        return _ok(f"Copied {p.name} to the phone at {remote}, Boss.", {"local": str(p), "remote": remote})

    def pull(self, remote_path, local_dir="."):
        dest = Path(str(local_dir)).expanduser()
        res, err = self._run(["pull", str(remote_path), str(dest)], timeout=90)
        if res is None:
            return _err(err)
        if res["rc"] != 0:
            return _err(f"Pull failed, Boss. {self._friendly_error(res['out'], res['err'])}")
        return _ok(f"Pulled {remote_path} to {dest}, Boss.", {"remote": str(remote_path), "local": str(dest)})

    def lock(self):
        res, err = self._run(["shell", "input", "keyevent", "KEYCODE_SLEEP"], timeout=12)
        if res is None:
            return _err(err)
        return _ok("Phone screen locked, Boss.") if res["rc"] == 0 else _err(self._friendly_error(res["out"], res["err"]))

    def power(self):
        res, err = self._run(["shell", "input", "keyevent", "KEYCODE_POWER"], timeout=12)
        if res is None:
            return _err(err)
        return _ok("Phone power key toggled, Boss.") if res["rc"] == 0 else _err(self._friendly_error(res["out"], res["err"]))

    def unlock(self):
        res, err = self._run(["shell", "input", "keyevent", "KEYCODE_WAKEUP"], timeout=12)
        if res is None:
            return _err(err)
        if res["rc"] != 0:
            return _err(self._friendly_error(res["out"], res["err"]))
        self._run(["shell", "input", "keyevent", "82"], timeout=10)
        return _ok("Phone wake signal sent, Boss. Unlock it on the device if a PIN is set.")

    def screenshot(self, local=None):
        if local is None:
            local = str(Path(self.config.captures_dir) / f"phone_{time.strftime('%Y%m%d_%H%M%S')}.png")
        res, err = self._run(["exec-out", "screencap", "-p"], timeout=25, binary=True)
        if res is None:
            return _err(err)
        data = res["out"]
        if isinstance(data, str):
            data = data.encode("utf-8", "replace")
        if res["rc"] != 0 or not data:
            return _err(f"Phone screenshot failed, Boss. {self._friendly_error(res['out'] if isinstance(res['out'], str) else '', res['err'])}")
        if not data.startswith(b"\x89PNG"):
            return _err("Phone screenshot failed, Boss. ADB returned no PNG data.")
        path = Path(local)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return _ok(f"Phone screenshot saved to {path}, Boss.", {"path": str(path)})

    def install(self, apk_path):
        p = Path(str(apk_path)).expanduser()
        if not p.exists():
            return _err(f"APK not found: {p}, Boss.")
        res, err = self._run(["install", "-r", str(p)], timeout=120)
        if res is None:
            return _err(err)
        if res["rc"] != 0 or "Failure" in str(res["out"]):
            return _err(f"APK install failed, Boss. {self._friendly_error(res['out'], res['err'])}")
        return _ok(f"Installed {p.name} on the phone, Boss.")

    def shell(self, command):
        res, err = self._run(["shell", str(command)], timeout=25)
        if res is None:
            return _err(err)
        if res["rc"] != 0:
            return _err(self._friendly_error(res["out"], res["err"]))
        return _ok(str(res["out"]).strip() or "Command executed", None)

    def tap(self, x, y):
        res, err = self._run(["shell", "input", "tap", str(int(x)), str(int(y))], timeout=12)
        if res is None:
            return _err(err)
        return _ok(f"Tapped {int(x)},{int(y)} on the phone, Boss.") if res["rc"] == 0 else _err(self._friendly_error(res["out"], res["err"]))

    def swipe(self, x1, y1, x2, y2, duration_ms=300):
        res, err = self._run(["shell", "input", "swipe", str(int(x1)), str(int(y1)), str(int(x2)), str(int(y2)), str(int(duration_ms))], timeout=15)
        if res is None:
            return _err(err)
        return _ok("Swiped on the phone, Boss.") if res["rc"] == 0 else _err(self._friendly_error(res["out"], res["err"]))

    def status(self):
        adb = self.adb_path()
        return {"adb": adb, "available": bool(adb)}
