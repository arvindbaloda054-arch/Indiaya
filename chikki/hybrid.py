"""Unified hybrid launcher.

One command from Python triggers the C++ or Java module as needed.

Usage (CLI):
  python hybrid.py status            -> show hybrid status
  python hybrid.py cpp sysinfo      -> run a C++ engine command
  python hybrid.py cpp bench        -> run a C++ engine command
  python hybrid.py java devices     -> run an Android bridge command
  python hybrid.py java generate <app-name>  -> generate an Android project
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from . import native_cpp_bridge
from . import android_java_bridge


def status() -> dict:
    ncb = native_cpp_bridge.get_bridge()
    ncb_status = ncb.status()
    jb = android_java_bridge.get_bridge()
    jb_status = jb.status()
    return {
        "cpp": ncb_status,
        "java": jb_status,
        "ok": True,
    }


def cpp_dispatch(cmd: str, payload=None) -> dict:
    bridge = native_cpp_bridge.get_bridge()
    if cmd in ("sysinfo", "version", "bench", "echo", "race_game"):
        return bridge._send(cmd, payload)
    if cmd == "quit":
        bridge.shutdown()
        return {"ok": True, "type": "quit", "data": None, "error": ""}
    return {"ok": False, "type": "unknown", "data": None, "error": f"Unknown cpp command: {cmd}"}


def java_dispatch(cmd: str, payload=None) -> dict:
    bridge = android_java_bridge.get_bridge()
    if cmd in ("devices", "connect", "disconnect", "shell", "lock", "power", "unlock", "install", "launch_app", "push", "pull", "tap", "swipe", "screenshot"):
        method_map = {
            "devices": lambda: bridge.devices(),
            "connect": lambda: bridge.connect(),
            "disconnect": lambda: bridge.disconnect(),
            "shell": lambda: bridge.shell(payload or ""),
            "lock": lambda: bridge.lock(),
            "power": lambda: bridge.power(),
            "unlock": lambda: bridge.unlock(),
            "install": lambda: bridge.install(payload),
            "launch_app": lambda: bridge.launch_app(payload),
            "push": lambda: bridge.push(payload),
            "pull": lambda: bridge.pull(payload),
            "tap": lambda: bridge.tap(payload[0], payload[1]) if payload else None,
            "swipe": lambda: bridge.swipe(payload[0], payload[1], payload[2], payload[3], payload[4] if len(payload) > 4 else 300),
            "screenshot": lambda: bridge.phone.screenshot() if hasattr(bridge.phone, "screenshot") else {"ok": False, "error": "screenshot not supported"},
        }
        try:
            res = method_map[cmd]()
            if isinstance(res, dict):
                return res
            return {"ok": True, "type": cmd, "output": str(res), "error": "", "data": None}
        except Exception as exc:
            return {"ok": False, "type": cmd, "data": None, "error": str(exc)}
    if cmd == "generate":
        # payload: app_name, package_name, kind
        if payload is None or len(payload) < 2:
            return {"ok": False, "data": None, "error": "generate needs app_name and package_name", "output": ""}
        app_name = payload[0]
        package_name = payload[1] if len(payload) > 1 else "com.indiaya." + app_name.replace("-", ".")
        kind = payload[2] if len(payload) > 2 else "apk"
        return bridge.generate_project(app_name, package_name, kind)
    return {"ok": False, "data": None, "error": f"Unknown java command: {cmd}", "output": ""}


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print(__doc__)
        return 0
    module = args[0]
    if module == "status":
        print(json.dumps(status(), indent=2))
        return 0
    if module == "cpp":
        if not args[1:]:
            print(json.dumps(status()["cpp"], indent=2))
            return 0
        cmd = args[1]
        payload = args[2:] or None
        if cmd in ("echo",):
            payload = " ".join(args[2:]) if len(args) > 2 else None
        result = cpp_dispatch(cmd, payload)
        print(json.dumps(result, indent=2))
        return 0
    if module == "java":
        if not args[1:]:
            print(json.dumps(status()["java"], indent=2))
            return 0
        cmd = args[1]
        payload = args[2:] or None
        if cmd in ("shell",):
            payload = " ".join(args[2:])
        result = java_dispatch(cmd, payload)
        print(json.dumps(result, indent=2))
        return 0
    print(f"Unknown module: {module}. Use status, cpp, java.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
