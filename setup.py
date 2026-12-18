#!/usr/bin/env python3
"""Indiaya AI Assistant setup: dependency installer and environment diagnostics."""
from __future__ import annotations

import argparse
import importlib
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

REQUIRED_PACKAGES = [
    ("numpy", "numpy", "arrays, embeddings, audio envelope"),
    ("PIL", "pillow", "image capture, icons and vision stats"),
    ("psutil", "psutil", "CPU/RAM/disk telemetry and process control"),
    ("pygame", "pygame-ce", "60 FPS HUD, audio playback, focus music"),
    ("qrcode", "qrcode", "remote uplink QR pairing"),
    ("mss", "mss", "fast screen capture"),
    ("cv2", "opencv-python-headless", "webcam gestures and sentry motion/faces"),
    ("pyttsx3", "pyttsx3", "offline fallback text-to-speech"),
    ("speech_recognition", "SpeechRecognition", "wake-word speech recognition"),
    ("pyperclip", "pyperclip", "clipboard access"),
    ("requests", "requests", "Telegram API and LLM providers"),
]

OPTIONAL_PACKAGES = [
    ("pyaudio", "PyAudio", "microphone capture (needs PortAudio on Linux)"),
    ("pyautogui", "pyautogui", "desktop input fallback driver"),
    ("pytesseract", "pytesseract", "OCR on screenshots (needs tesseract binary)"),
]

EXTERNAL_TOOLS = [
    ("powershell.exe", "Windows PowerShell bridge (WSL)"),
    ("cmd.exe", "Windows cmd.exe (WSL)"),
    ("node", "JavaScript syntax checks / React build"),
    ("npm", "React dependency install / build"),
    ("adb", "Android phone bridge"),
    ("tesseract", "OCR engine"),
    ("espeak-ng", "offline TTS fallback"),
    ("xdotool", "X11 input automation"),
    ("wmctrl", "X11 window management"),
    ("xdg-open", "open URLs and folders"),
]

CONFIG_KEYS = [
    ("GEMINI_API_KEY", "Gemini free cloud brain"),
    ("OPENROUTER_API_KEY", "OpenRouter free cloud brain"),
    ("OPENAI_API_KEY", "OpenAI-compatible cloud brain"),
    ("OPENAI_BASE_URL", "local/custom OpenAI-compatible server"),
    ("TELEGRAM_BOT_TOKEN", "Telegram bot control"),
    ("TELEGRAM_CHAT_ID", "Telegram authorized chat"),
    ("CHIKKI_LOCKDOWN_PIN", "Lockdown Sentry disarm PIN"),
    ("CHIKKI_REMOTE_TOKEN", "remote web uplink auth token"),
]


def _import_ok(module_name: str):
    try:
        mod = importlib.import_module(module_name)
        version = getattr(mod, "__version__", "") or getattr(mod, "version", "")
        return True, str(version)
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def _pip_install(spec: str) -> tuple[bool, str]:
    cmd = [sys.executable, "-m", "pip", "install", "--user", spec]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    if res.returncode == 0:
        return True, (res.stdout or "").strip().splitlines()[-1] if (res.stdout or "").strip() else "installed"
    output = (res.stderr or res.stdout or "").strip()
    if "externally-managed-environment" in output or "--break-system-packages" in output:
        cmd2 = [sys.executable, "-m", "pip", "install", "--user", "--break-system-packages", spec]
        try:
            res2 = subprocess.run(cmd2, capture_output=True, text=True, timeout=600)
            if res2.returncode == 0:
                return True, "installed (--break-system-packages)"
            return False, (res2.stderr or res2.stdout or "").strip()[-400:]
        except Exception as exc:
            return False, f"{type(exc).__name__}: {exc}"
    return False, output[-400:]


def diagnose(verbose: bool = True) -> dict:
    report = {"python": platform.python_version(), "platform": platform.platform(),
              "missing_required": [], "missing_optional": [], "tools": {}, "env": {}, "ok": True}
    if verbose:
        print("=" * 68)
        print(f"Indiaya AI Assistant setup / diagnostics")
        print("=" * 68)
        print(f"Python  : {report['python']}  ({sys.executable})")
        print(f"System  : {report['platform']}")
        print(f"Project : {ROOT}")
        print()
        print("-- Python packages " + "-" * 47)
    for mod_name, spec, purpose in REQUIRED_PACKAGES:
        ok, info = _import_ok(mod_name)
        if not ok:
            report["missing_required"].append((mod_name, spec))
        if verbose:
            print(f"  [{'OK' if ok else '--'}] {spec:<24} {purpose}" + (f"  ({info})" if ok and info else ""))
    for mod_name, spec, purpose in OPTIONAL_PACKAGES:
        ok, info = _import_ok(mod_name)
        if not ok:
            report["missing_optional"].append((mod_name, spec))
        if verbose:
            print(f"  [{'OK' if ok else '--'}] {spec:<24} optional: {purpose}")
    if verbose:
        print()
        print("-- External tools " + "-" * 49)
    from chikki.utils import which_any
    for tool, purpose in EXTERNAL_TOOLS:
        exe = which_any(tool)
        report["tools"][tool] = exe or ""
        if verbose:
            print(f"  [{'OK' if exe else '--'}] {tool:<16} {purpose}" + (f"  -> {exe}" if exe else ""))
    if verbose:
        print()
        print("-- Environment keys " + "-" * 47)
        try:
            from chikki.config import Config
            cfg = Config()
            from chikki.config import ENV_MAP
            for key, purpose in CONFIG_KEYS:
                value = os.environ.get(key, "")
                if not value:
                    mapped = ENV_MAP.get(key)
                    if mapped:
                        value = str(cfg.get(mapped) or "")
                present = bool(value) and not (key == "CHIKKI_REMOTE_TOKEN" and not os.environ.get(key))
                report["env"][key] = "set" if present else "missing"
                if verbose:
                    print(f"  [{'SET' if present else '-- '}] {key:<24} {purpose}")
        except Exception as exc:
            if verbose:
                print(f"  config check failed: {exc}")
        print()
        print("-- Summary " + "-" * 55)
        print(f"  Missing required packages : {len(report['missing_required'])}")
        for mod_name, spec in report["missing_required"]:
            print(f"     - {spec} (import {mod_name})")
        if report["missing_optional"]:
            print("  Optional extras not installed: " + ", ".join(spec for _, spec in report["missing_optional"]))
        report["ok"] = not report["missing_required"]
        print("  Status: " + ("READY" if report["ok"] else "install missing packages with: python3 setup.py"))
        print("=" * 68)
    else:
        report["ok"] = all(_import_ok(m)[0] for m, _, _ in REQUIRED_PACKAGES)
    return report


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Chikki setup: install dependencies and run diagnostics.")
    p.add_argument("--no-install", action="store_true", help="Never run pip; only check.")
    p.add_argument("--check", action="store_true", help="Run diagnostics only (no install).")
    args = p.parse_args(argv)

    report = diagnose(verbose=not args.check)
    if args.check or args.no_install:
        if args.check:
            # concise machine-friendly line even in check mode
            print("Indiaya check: " + ("READY" if report["ok"] else
                                      "MISSING " + ", ".join(spec for _, spec in report["missing_required"])))
        return 0 if report["ok"] else 1

    missing = report["missing_required"]
    if not missing:
        print("All required Python packages are already installed, Boss.")
        return 0
    print(f"\nInstalling {len(missing)} missing package(s)...")
    failed = []
    for mod_name, spec in missing:
        print(f"  -> pip install {spec}")
        ok, info = _pip_install(spec)
        print(f"     {'OK' if ok else 'FAILED'}: {info}")
        if not ok:
            failed.append(spec)
    print()
    diagnose(verbose=True)
    if failed:
        print("Some packages failed to install: " + ", ".join(failed))
        print("On Debian/Kali, you can also try: pip install --user --break-system-packages " + " ".join(failed))
        return 1
    print("Setup complete, Boss. Run: python3 main.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
