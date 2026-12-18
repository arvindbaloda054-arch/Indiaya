"""Ghost Pilot workstation control: input, apps, windows, files, system health, audio, network."""
from __future__ import annotations

import fnmatch
import math
import os
import platform
import shutil
import signal
import socket
import subprocess
import time
import uuid
import wave
import zipfile
from pathlib import Path

import numpy as np

from .utils import (IS_WINDOWS, clamp, get_local_ip, human_size, is_wsl, launch_detached,
                    open_url, run_cmd, safe_int, slugify, to_windows_path, which_any,
                    windows_temp_dir)


def _ok(output="", data=None):
    return {"ok": True, "output": str(output), "data": data, "error": ""}


def _err(error):
    return {"ok": False, "output": "", "data": None, "error": str(error)}


# ============================================================================
# Input drivers
# ============================================================================

PS_INPUT_SCRIPT = r"""
param([Parameter(Mandatory=$true)][string]$Action, [string]$ArgsFile = "")
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
using System.Text;
public class ChikkiNative {
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int X, int Y);
    [DllImport("user32.dll")] public static extern void mouse_event(uint dwFlags, uint dx, uint dy, uint dwData, UIntPtr dwExtraInfo);
    [DllImport("user32.dll")] public static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, StringBuilder text, int count);
    [DllImport("user32.dll")] public static extern uint MapVirtualKey(uint uCode, uint uMapType);
}
"@
$a = @{}
if ($ArgsFile -and (Test-Path $ArgsFile)) {
    $raw = [System.IO.File]::ReadAllText($ArgsFile, [System.Text.Encoding]::UTF8)
    if ($raw) {
        $obj = $raw | ConvertFrom-Json
        foreach ($p in $obj.PSObject.Properties) { $a[$p.Name] = $p.Value }
    }
}
function KeyTap([int]$vk, [int]$times = 1, [int]$pause = 10) {
    for ($i = 0; $i -lt $times; $i++) {
        $scan = [byte][ChikkiNative]::MapVirtualKey([uint32]$vk, 0)
        [ChikkiNative]::keybd_event([byte]$vk, $scan, 0, [UIntPtr]::Zero)
        Start-Sleep -Milliseconds 14
        [ChikkiNative]::keybd_event([byte]$vk, $scan, 2, [UIntPtr]::Zero)
        if ($times -gt 1) { Start-Sleep -Milliseconds $pause }
    }
}
function MouseButton([string]$button, [int]$clicks) {
    $down = 0x0002; $up = 0x0004
    if ($button -eq "right") { $down = 0x0008; $up = 0x0010 }
    elseif ($button -eq "middle") { $down = 0x0020; $up = 0x0040 }
    for ($i = 0; $i -lt $clicks; $i++) {
        [ChikkiNative]::mouse_event($down, 0, 0, 0, [UIntPtr]::Zero)
        Start-Sleep -Milliseconds 28
        [ChikkiNative]::mouse_event($up, 0, 0, 0, [UIntPtr]::Zero)
        if ($clicks -gt 1) { Start-Sleep -Milliseconds 60 }
    }
}
switch ($Action) {
    "move" {
        [void][ChikkiNative]::SetCursorPos([int]$a["x"], [int]$a["y"])
        "Cursor at $($a["x"]),$($a["y"])"
    }
    "click" {
        if ($a.ContainsKey("x") -and $a["x"] -ne $null) {
            [void][ChikkiNative]::SetCursorPos([int]$a["x"], [int]$a["y"])
            Start-Sleep -Milliseconds 45
        }
        $btn = "left"; if ($a.ContainsKey("button") -and $a["button"]) { $btn = [string]$a["button"] }
        $clicks = 1; if ($a.ContainsKey("clicks") -and $a["clicks"]) { $clicks = [int]$a["clicks"] }
        MouseButton $btn $clicks
        "Clicked $btn x$clicks"
    }
    "scroll" {
        $clicks = [int]$a["clicks"]
        $delta = 120 * $clicks
        [ChikkiNative]::mouse_event(0x0800, 0, 0, [uint32]([int]$delta), [UIntPtr]::Zero)
        "Scrolled $clicks"
    }
    "drag" {
        $x1 = [int]$a["x1"]; $y1 = [int]$a["y1"]; $x2 = [int]$a["x2"]; $y2 = [int]$a["y2"]
        [void][ChikkiNative]::SetCursorPos($x1, $y1)
        Start-Sleep -Milliseconds 60
        [ChikkiNative]::mouse_event(0x0002, 0, 0, 0, [UIntPtr]::Zero)
        for ($i = 1; $i -le 18; $i++) {
            $x = [int]($x1 + ($x2 - $x1) * $i / 18.0)
            $y = [int]($y1 + ($y2 - $y1) * $i / 18.0)
            [void][ChikkiNative]::SetCursorPos($x, $y)
            Start-Sleep -Milliseconds 14
        }
        [ChikkiNative]::mouse_event(0x0004, 0, 0, 0, [UIntPtr]::Zero)
        "Dragged from $x1,$y1 to $x2,$y2"
    }
    "sendkeys" {
        [System.Windows.Forms.SendKeys]::SendWait([string]$a["keys"])
        "Sent keys"
    }
    "type" {
        Set-Clipboard -Value ([string]$a["text"])
        Start-Sleep -Milliseconds 70
        [System.Windows.Forms.SendKeys]::SendWait("^v")
        "Typed text"
    }
    "clip_get" {
        $v = Get-Clipboard -Raw
        if ($v -eq $null) { "" } else { $v }
    }
    "clip_set" {
        Set-Clipboard -Value ([string]$a["text"])
        "Clipboard updated"
    }
    "volume" {
        KeyTap ([int]$a["vk"]) ([int]$a["times"])
        "Volume adjusted"
    }
    "volume_set" {
        $target = [int]$a["value"]
        KeyTap 0xAF 50 4
        $down = 50 - [int]($target / 2)
        if ($down -gt 0) { KeyTap 0xAE $down 4 }
        "Volume set to $target%"
    }
    "media" {
        KeyTap ([int]$a["vk"]) 1
        "Media key sent"
    }
    "brightness" {
        $target = [int]$a["value"]
        try {
            Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop | ForEach-Object { $_.SetBrightness(100, [uint32]$target) }
            "Brightness set to $target%"
        } catch {
            Write-Error "Brightness control not supported on this display"
            exit 1
        }
    }
    "active_window" {
        $h = [ChikkiNative]::GetForegroundWindow()
        $sb = New-Object System.Text.StringBuilder 512
        [void][ChikkiNative]::GetWindowText($h, $sb, 512)
        $sb.ToString()
    }
    "windows" {
        Get-Process | Where-Object { $_.MainWindowTitle -and $_.MainWindowTitle.Length -gt 0 } | ForEach-Object { "$($_.Id)|$($_.ProcessName)|$($_.MainWindowTitle)" }
    }
    "focus" {
        $ok = (New-Object -ComObject WScript.Shell).AppActivate([string]$a["title"])
        if ($ok) { "Focused" } else { Write-Error "Window not found"; exit 1 }
    }
    "minimize_all" {
        (New-Object -ComObject Shell.Application).MinimizeAll()
        "Minimized all windows"
    }
    default { Write-Error "Unknown action $Action"; exit 2 }
}
"""


class PyAutoGUIDriver:
    name = "pyautogui"

    def __init__(self):
        import pyautogui  # type: ignore
        import pyperclip  # type: ignore
        self.pag = pyautogui
        self.clip = pyperclip
        try:
            pyautogui.FAILSAFE = False
            pyautogui.PAUSE = 0.03
            _ = pyautogui.size()
        except Exception as exc:
            raise RuntimeError(f"pyautogui display unavailable: {exc}")

    def move(self, x, y):
        self.pag.moveTo(int(x), int(y), duration=0.12)
        return _ok(f"Cursor at {int(x)},{int(y)}")

    def click(self, x=None, y=None, button="left", clicks=1):
        if x is not None and y is not None:
            self.pag.moveTo(int(x), int(y), duration=0.08)
        self.pag.click(button=button, clicks=int(clicks), interval=0.08)
        return _ok(f"Clicked {button} x{int(clicks)}")

    def scroll(self, clicks):
        self.pag.scroll(int(clicks))
        return _ok(f"Scrolled {int(clicks)}")

    def drag(self, x1, y1, x2, y2):
        self.pag.moveTo(int(x1), int(y1))
        self.pag.dragTo(int(x2), int(y2), duration=0.4)
        return _ok(f"Dragged from {int(x1)},{int(y1)} to {int(x2)},{int(y2)}")

    def type_text(self, text):
        text = str(text)
        if text.isascii():
            self.pag.write(text, interval=0.012)
        else:
            self.clip.copy(text)
            self.pag.hotkey("ctrl", "v")
        return _ok("Typed text")

    def press(self, key):
        self.pag.press(str(key))
        return _ok(f"Pressed {key}")

    def hotkey(self, keys):
        self.pag.hotkey(*[str(k) for k in keys])
        return _ok("Hotkey " + "+".join(str(k) for k in keys))

    def clipboard_get(self):
        return _ok(self.clip.paste(), self.clip.paste())

    def clipboard_set(self, text):
        self.clip.copy(str(text))
        return _ok("Clipboard updated")

    def volume(self, vk, times=1):
        key = {0xAF: "volumeup", 0xAE: "volumedown", 0xAD: "volumemute"}.get(int(vk))
        if not key:
            return _err("Unsupported volume key")
        for _ in range(max(1, int(times))):
            self.pag.press(key)
        return _ok("Volume adjusted")

    def media(self, vk):
        key = {0xB0: "nexttrack", 0xB1: "prevtrack", 0xB3: "playpause"}.get(int(vk))
        if not key:
            return _err("Unsupported media key")
        self.pag.press(key)
        return _ok("Media key sent")


class XdotoolDriver:
    name = "xdotool"

    def __init__(self):
        self.xdo = which_any("xdotool")
        if not self.xdo:
            raise RuntimeError("xdotool not installed")
        self.xclip = which_any(["xclip", "xsel"])

    def _run(self, args):
        res = run_cmd([self.xdo] + args, timeout=12)
        return _ok(res["out"].strip()) if res["ok"] else _err(res["error"])

    def move(self, x, y):
        return self._run(["mousemove", str(int(x)), str(int(y))])

    def click(self, x=None, y=None, button="left", clicks=1):
        if x is not None and y is not None:
            self._run(["mousemove", str(int(x)), str(int(y))])
        btn = {"left": "1", "middle": "2", "right": "3"}.get(button, "1")
        return self._run(["click", "--repeat", str(int(clicks)), "--delay", "80", btn])

    def scroll(self, clicks):
        btn = "4" if int(clicks) > 0 else "5"
        return self._run(["click", "--repeat", str(abs(int(clicks))), "--delay", "30", btn])

    def drag(self, x1, y1, x2, y2):
        return self._run(["mousemove", str(int(x1)), str(int(y1)), "mousedown", "1",
                          "mousemove", str(int(x2)), str(int(y2)), "mouseup", "1"])

    def type_text(self, text):
        return self._run(["type", "--delay", "12", "--", str(text)])

    def press(self, key):
        mapping = {"enter": "Return", "esc": "Escape", "escape": "Escape", "space": "space",
                   "tab": "Tab", "backspace": "BackSpace", "delete": "Delete", "up": "Up",
                   "down": "Down", "left": "Left", "right": "Right", "ctrl": "ctrl", "alt": "alt",
                   "shift": "shift", "win": "super", "home": "Home", "end": "End"}
        return self._run(["key", mapping.get(str(key).lower(), str(key))])

    def hotkey(self, keys):
        names = [{"ctrl": "ctrl", "control": "ctrl", "alt": "alt", "shift": "shift", "win": "super",
                  "super": "super", "enter": "Return", "esc": "Escape", "tab": "Tab",
                  "space": "space", "delete": "Delete", "backspace": "BackSpace"}.get(str(k).lower(), str(k))
                 for k in keys]
        return self._run(["key", "+".join(names)])

    def clipboard_get(self):
        if not self.xclip:
            return _err("xclip/xsel not installed")
        if "xclip" in self.xclip:
            res = run_cmd([self.xclip, "-o", "-selection", "clipboard"], timeout=5)
        else:
            res = run_cmd([self.xclip, "-o", "-b"], timeout=5)
        return _ok(res["out"].strip(), res["out"].strip()) if res["ok"] else _err(res["error"])

    def clipboard_set(self, text):
        if not self.xclip:
            return _err("xclip/xsel not installed")
        try:
            if "xclip" in self.xclip:
                subprocess.run([self.xclip, "-i", "-selection", "clipboard"], input=str(text).encode(),
                               timeout=5, check=True, capture_output=True)
            else:
                subprocess.run([self.xclip, "-i", "-b"], input=str(text).encode(), timeout=5,
                               check=True, capture_output=True)
            return _ok("Clipboard updated")
        except Exception as exc:
            return _err(str(exc))

    def volume(self, vk, times=1):
        key = {0xAF: "XF86AudioRaiseVolume", 0xAE: "XF86AudioLowerVolume", 0xAD: "XF86AudioMute"}.get(int(vk))
        if not key:
            return _err("Unsupported volume key")
        for _ in range(max(1, int(times))):
            self._run(["key", key])
        return _ok("Volume adjusted")

    def media(self, vk):
        key = {0xB0: "XF86AudioNext", 0xB1: "XF86AudioPrev", 0xB3: "XF86AudioPlay"}.get(int(vk))
        if not key:
            return _err("Unsupported media key")
        return self._run(["key", key])


class PowerShellDriver:
    name = "powershell"

    def __init__(self):
        self.ps = which_any(["powershell.exe", "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
                             "powershell", "pwsh"])
        if not self.ps:
            raise RuntimeError("PowerShell not available")
        self.tmp = windows_temp_dir()
        self.tmp_win = to_windows_path(self.tmp)
        if not self.tmp_win:
            raise RuntimeError("Cannot map Windows temp directory")
        self.script = os.path.join(self.tmp, "_chikki_input.ps1")
        self.script_win = to_windows_path(self.script)
        if not self.script_win:
            raise RuntimeError("Cannot map PowerShell helper path")
        try:
            with open(self.script, "w", encoding="utf-8") as fh:
                fh.write(PS_INPUT_SCRIPT)
        except Exception as exc:
            raise RuntimeError(f"Cannot write PowerShell helper: {exc}")

    def _call(self, action, timeout=20, **args):
        args_path = os.path.join(self.tmp, f"_chikki_args_{uuid.uuid4().hex}.json")
        args_win = to_windows_path(args_path)
        try:
            import json
            with open(args_path, "w", encoding="utf-8") as fh:
                json.dump(args, fh)
            res = run_cmd([self.ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                           self.script_win, "-Action", action, "-ArgsFile", args_win], timeout=timeout)
        except Exception as exc:
            return _err(str(exc))
        finally:
            try:
                os.remove(args_path)
            except Exception:
                pass
        if res["ok"]:
            return _ok(res["out"].strip())
        return _err(res["err"].strip() or res["out"].strip() or "PowerShell action failed")

    def move(self, x, y):
        return self._call("move", x=int(x), y=int(y))

    def click(self, x=None, y=None, button="left", clicks=1):
        args = {"button": button, "clicks": int(clicks)}
        if x is not None and y is not None:
            args.update({"x": int(x), "y": int(y)})
        return self._call("click", **args)

    def scroll(self, clicks):
        return self._call("scroll", clicks=int(clicks))

    def drag(self, x1, y1, x2, y2):
        return self._call("drag", x1=int(x1), y1=int(y1), x2=int(x2), y2=int(y2))

    def type_text(self, text):
        return self._call("type", text=str(text), timeout=30)

    def press(self, key):
        special = {"enter": "{ENTER}", "esc": "{ESC}", "escape": "{ESC}", "tab": "{TAB}",
                   "backspace": "{BACKSPACE}", "delete": "{DELETE}", "up": "{UP}", "down": "{DOWN}",
                   "left": "{LEFT}", "right": "{RIGHT}", "home": "{HOME}", "end": "{END}",
                   "space": " ", "win": "^{ESC}", "f1": "{F1}", "f2": "{F2}", "f3": "{F3}",
                   "f4": "{F4}", "f5": "{F5}", "f6": "{F6}", "f7": "{F7}", "f8": "{F8}",
                   "f9": "{F9}", "f10": "{F10}", "f11": "{F11}", "f12": "{F12}"}
        k = str(key)
        keys = special.get(k.lower(), k)
        return self._call("sendkeys", keys=keys)

    def hotkey(self, keys):
        mods = ""
        names = []
        for k in keys:
            low = str(k).lower()
            if low in ("ctrl", "control"):
                mods += "^"
            elif low == "alt":
                mods += "%"
            elif low == "shift":
                mods += "+"
            elif low in ("win", "super", "cmd"):
                mods += "^{ESC}"
            else:
                names.append({"enter": "{ENTER}", "esc": "{ESC}", "escape": "{ESC}", "tab": "{TAB}",
                              "space": " ", "delete": "{DELETE}", "backspace": "{BACKSPACE}",
                              "up": "{UP}", "down": "{DOWN}", "left": "{LEFT}", "right": "{RIGHT}",
                              "f4": "{F4}", "f5": "{F5}", "home": "{HOME}", "end": "{END}"}.get(low, str(k)))
        seq = mods + "".join(f"({n})" if len(n) > 1 and not n.startswith("{") else n for n in names)
        return self._call("sendkeys", keys=seq)

    def clipboard_get(self):
        res = self._call("clip_get")
        if res["ok"]:
            res["data"] = res["output"]
        return res

    def clipboard_set(self, text):
        return self._call("clip_set", text=str(text))

    def volume(self, vk, times=1):
        return self._call("volume", vk=int(vk), times=int(times))

    def volume_set(self, value):
        return self._call("volume_set", value=int(clamp(value, 0, 100)), timeout=40)

    def media(self, vk):
        return self._call("media", vk=int(vk))

    def brightness_set(self, value):
        return self._call("brightness", value=int(clamp(value, 0, 100)), timeout=30)

    def active_window(self):
        return self._call("active_window")

    def windows(self):
        return self._call("windows")

    def focus(self, title):
        return self._call("focus", title=str(title))

    def minimize_all(self):
        return self._call("minimize_all")


# ============================================================================
# App aliases
# ============================================================================

APP_ALIASES = {
    "browser": {"win": ["msedge", "chrome", "firefox"], "linux": [["xdg-open", "https://www.google.com"], ["google-chrome"], ["chromium"], ["firefox"]]},
    "chrome": {"win": ["chrome"], "linux": [["google-chrome"], ["chromium"], ["chromium-browser"]]},
    "google chrome": {"win": ["chrome"], "linux": [["google-chrome"], ["chromium"]]},
    "edge": {"win": ["msedge"], "linux": [["microsoft-edge"]]},
    "firefox": {"win": ["firefox"], "linux": [["firefox"]]},
    "notepad": {"win": ["notepad"], "linux": [["gedit"], ["kate"], ["mousepad"], ["xed"]]},
    "calculator": {"win": ["calc"], "linux": [["gnome-calculator"], ["kcalc"], ["galculator"], ["qalculate-gtk"]]},
    "calc": {"win": ["calc"], "linux": [["gnome-calculator"], ["kcalc"]]},
    "terminal": {"win": ["wt", "cmd"], "linux": [["gnome-terminal"], ["konsole"], ["xfce4-terminal"], ["xterm"]]},
    "vscode": {"win": ["code"], "linux": [["code"], ["codium"]]},
    "vs code": {"win": ["code"], "linux": [["code"], ["codium"]]},
    "code": {"win": ["code"], "linux": [["code"], ["codium"]]},
    "explorer": {"win": ["explorer"], "linux": [["nautilus"], ["dolphin"], ["thunar"], ["xdg-open", "."]]},
    "file manager": {"win": ["explorer"], "linux": [["nautilus"], ["dolphin"], ["thunar"]]},
    "files": {"win": ["explorer"], "linux": [["nautilus"], ["dolphin"], ["thunar"]]},
    "settings": {"win": ["ms-settings:"], "linux": [["gnome-control-center"], ["systemsettings"]]},
    "spotify": {"win": ["spotify"], "linux": [["spotify"]]},
    "paint": {"win": ["mspaint"], "linux": [["krita"], ["gimp"]]},
    "task manager": {"win": ["taskmgr"], "linux": [["gnome-system-monitor"], ["ksysguard"]]},
    "cmd": {"win": ["cmd"], "linux": [["xterm"]]},
    "command prompt": {"win": ["cmd"], "linux": [["xterm"]]},
    "powershell": {"win": ["powershell"], "linux": []},
    "camera": {"win": ["microsoft.windows.camera:"], "linux": [["cheese"]]},
    "whatsapp": {"win": ["whatsapp"], "linux": [["whatsapp"]]},
    "telegram": {"win": ["telegram"], "linux": [["telegram-desktop"]]},
}

SITE_ALIASES = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "whatsapp": "https://web.whatsapp.com",
    "chatgpt": "https://chatgpt.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "instagram": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com",
    "spotify": "https://open.spotify.com",
    "maps": "https://maps.google.com",
    "translate": "https://translate.google.com",
    "netflix": "https://www.netflix.com",
    "amazon": "https://www.amazon.in",
}


def generate_focus_wav(path: str, duration: float = 28.0, sr: int = 22050):
    """Generate a calm ambient pad loop as a WAV file (no external assets)."""
    n = int(duration * sr)
    t = np.arange(n, dtype=np.float32) / sr
    # warm A-major-ish pad with slow breathing modulation
    freqs = [(110.0, 0.20, 0.071), (164.81, 0.14, 0.053), (220.0, 0.12, 0.043),
             (277.18, 0.08, 0.037), (329.63, 0.07, 0.031), (440.0, 0.035, 0.023)]
    sig = np.zeros(n, dtype=np.float32)
    for f, amp, lfo in freqs:
        sig += amp * np.sin(2 * np.pi * f * t + 0.8 * np.sin(2 * np.pi * lfo * t))
    sig += 0.05 * np.sin(2 * np.pi * 55.0 * t)
    breath = 0.72 + 0.28 * np.sin(2 * np.pi * 0.036 * t)
    sig *= breath
    fade = int(sr * 1.3)
    if n > 2 * fade:
        env = np.ones(n, dtype=np.float32)
        env[:fade] = np.linspace(0, 1, fade)
        env[-fade:] = np.linspace(1, 0, fade)
        sig *= env
    peak = float(np.max(np.abs(sig))) or 1.0
    sig = sig / peak * 0.55
    pcm = (sig * 32767).astype("<i2")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


class WorkstationControl:
    """High-level workstation automation with graceful degradation."""

    def __init__(self, config, state=None, logger=None):
        self.config = config
        self.state = state
        self.log = logger
        self.data_dir = config.base_dir
        self.win = IS_WINDOWS or is_wsl()
        self.cmd_exe = which_any(["cmd.exe", "/mnt/c/Windows/System32/cmd.exe"]) if self.win else None
        self.ps_exe = which_any(["powershell.exe", "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
                                 "powershell", "pwsh"]) if self.win else which_any(["pwsh", "powershell"])
        self._ps_driver = None
        self.driver = None
        self.driver_name = "none"
        self._init_driver()
        self._focus_channel = None
        self._focus_proc = None
        self._focus_music_on = False
        self._brightness = 60
        self._volume = 50
        self._dictation_on = False

    # ------------------------------------------------------------- drivers
    def _init_driver(self):
        try:
            self.driver = PyAutoGUIDriver()
            self.driver_name = self.driver.name
            return
        except Exception as exc:
            if self.log:
                self.log.debug("pyautogui unavailable: %s", exc)
        if self.win and self.cmd_exe:
            try:
                self._ps_driver = PowerShellDriver()
                self.driver = self._ps_driver
                self.driver_name = "powershell"
                return
            except Exception as exc:
                if self.log:
                    self.log.debug("PowerShell driver unavailable: %s", exc)
        try:
            self.driver = XdotoolDriver()
            self.driver_name = "xdotool"
            return
        except Exception as exc:
            if self.log:
                self.log.debug("xdotool unavailable: %s", exc)
        self.driver = None
        self.driver_name = "none"

    def _ps(self):
        if self._ps_driver is None:
            try:
                self._ps_driver = PowerShellDriver()
            except Exception:
                self._ps_driver = None
        return self._ps_driver

    def _no_driver(self):
        return _err("No input driver available, Boss. Install pyautogui (or xdotool on Linux) to enable Ghost Pilot.")

    # --------------------------------------------------------------- mouse
    def mouse_move(self, x, y):
        if not self.driver:
            return self._no_driver()
        try:
            return self.driver.move(safe_int(x), safe_int(y))
        except Exception as exc:
            return _err(str(exc))

    def mouse_click(self, x=None, y=None, button="left", clicks=1):
        if not self.driver:
            return self._no_driver()
        try:
            x = safe_int(x) if x is not None else None
            y = safe_int(y) if y is not None else None
            return self.driver.click(x, y, button=str(button or "left").lower(), clicks=max(1, safe_int(clicks, 1)))
        except Exception as exc:
            return _err(str(exc))

    def mouse_double_click(self, x=None, y=None):
        return self.mouse_click(x, y, button="left", clicks=2)

    def mouse_right_click(self, x=None, y=None):
        return self.mouse_click(x, y, button="right", clicks=1)

    def mouse_scroll(self, clicks):
        if not self.driver:
            return self._no_driver()
        try:
            return self.driver.scroll(safe_int(clicks, 0))
        except Exception as exc:
            return _err(str(exc))

    def mouse_drag(self, x1, y1, x2, y2):
        if not self.driver:
            return self._no_driver()
        try:
            return self.driver.drag(safe_int(x1), safe_int(y1), safe_int(x2), safe_int(y2))
        except Exception as exc:
            return _err(str(exc))

    # ------------------------------------------------------------ keyboard
    def keyboard_type(self, text):
        if not self.driver:
            return self._no_driver()
        try:
            return self.driver.type_text(str(text))
        except Exception as exc:
            return _err(str(exc))

    def keyboard_press(self, key):
        if not self.driver:
            return self._no_driver()
        try:
            return self.driver.press(str(key))
        except Exception as exc:
            return _err(str(exc))

    def keyboard_hotkey(self, keys):
        if not self.driver:
            return self._no_driver()
        if isinstance(keys, str):
            keys = [k.strip() for k in keys.replace("+", " ").split() if k.strip()]
        try:
            return self.driver.hotkey(keys)
        except Exception as exc:
            return _err(str(exc))

    def media_key(self, action: str):
        vk = {"next": 0xB0, "prev": 0xB1, "previous": 0xB1, "play": 0xB3, "pause": 0xB3,
              "playpause": 0xB3}.get(str(action).lower())
        if vk is None:
            return _err("Unknown media action")
        if not self.driver:
            return self._no_driver()
        try:
            return self.driver.media(vk)
        except Exception as exc:
            return _err(str(exc))

    def clipboard_get(self):
        if not self.driver:
            return self._no_driver()
        try:
            return self.driver.clipboard_get()
        except Exception as exc:
            return _err(str(exc))

    def clipboard_set(self, text):
        if not self.driver:
            return self._no_driver()
        try:
            return self.driver.clipboard_set(str(text))
        except Exception as exc:
            return _err(str(exc))

    # ---------------------------------------------------------------- apps
    def _launch_win(self, candidate: str):
        if not self.cmd_exe:
            return _err("cmd.exe not available")
        res = run_cmd([self.cmd_exe, "/c", "start", "", candidate], timeout=12)
        if res["ok"]:
            return _ok(f"Launched {candidate}")
        return _err(res["error"] or res["output"] or f"Could not launch {candidate}")

    def _launch_linux_candidates(self, candidates):
        for argv in candidates:
            exe = which_any(argv[0])
            if exe:
                pid = launch_detached([exe] + list(argv[1:]))
                if pid:
                    return _ok(f"Launched {argv[0]}")
            elif argv[0] == "xdg-open":
                pid = launch_detached(argv)
                if pid:
                    return _ok(f"Launched {argv[0]}")
        return None

    def open_app(self, name: str):
        name = str(name or "").strip()
        if not name:
            return _err("No application name given")
        low = name.lower().strip()
        spec = APP_ALIASES.get(low)
        if spec:
            if self.win:
                for cand in spec.get("win", []):
                    res = self._launch_win(cand)
                    if res["ok"]:
                        return _ok(f"Opening {name}, Boss.")
            res = self._launch_linux_candidates(spec.get("linux", []))
            if res:
                return _ok(f"Opening {name}, Boss.")
            if self.win:
                return self._launch_win(spec.get("win", [name])[0])
            return _err(f"No launcher found for {name}, Boss.")
        # path to an executable / file
        p = Path(name).expanduser()
        if p.exists():
            pid = launch_detached([str(p)])
            return _ok(f"Launched {p.name}") if pid else _err("Failed to launch path")
        if self.win:
            res = self._launch_win(name)
            if res["ok"]:
                return _ok(f"Opening {name}, Boss.")
        exe = which_any(name)
        if exe:
            pid = launch_detached([exe])
            if pid:
                return _ok(f"Opening {name}, Boss.")
        return _err(f"I couldn't find an application named '{name}', Boss.")

    def close_app(self, name: str):
        name = str(name or "").strip().lower()
        if not name:
            return _err("No application name given")
        target = name[:-4] if name.endswith(".exe") else name
        closed = []
        try:
            import psutil  # type: ignore
            for proc in psutil.process_iter(["pid", "name"]):
                try:
                    pname = (proc.info.get("name") or "").lower()
                    if pname == target or pname == target + ".exe" or pname.startswith(target):
                        if proc.pid in (os.getpid(), 1):
                            continue
                        proc.terminate()
                        closed.append(proc.pid)
                except Exception:
                    continue
        except Exception:
            pass
        if not closed and self.win and self.ps_exe:
            res = run_cmd([self.ps_exe, "-NoProfile", "-Command",
                           f"Get-Process -Name '{target}' -ErrorAction SilentlyContinue | Stop-Process -Force; "
                           f"(Get-Process -Name '{target}' -ErrorAction SilentlyContinue | Measure-Object).Count"],
                          timeout=15)
            if res["ok"] and res["out"].strip() and res["out"].strip().splitlines()[-1].strip() == "0":
                return _ok(f"Closed {name}, Boss.")
        if closed:
            time.sleep(0.3)
            return _ok(f"Closed {name}, Boss.")
        return _err(f"No running app matched '{name}', Boss.")

    def window_list(self):
        windows = []
        if self.win:
            ps = self._ps()
            if ps:
                res = ps.windows()
                if res["ok"]:
                    for line in res["output"].splitlines():
                        parts = line.split("|", 2)
                        if len(parts) == 3:
                            windows.append({"pid": safe_int(parts[0]), "process": parts[1], "title": parts[2]})
        else:
            wmctrl = which_any("wmctrl")
            if wmctrl:
                res = run_cmd([wmctrl, "-lp"], timeout=8)
                if res["ok"]:
                    for line in res["out"].splitlines():
                        parts = line.split(None, 4)
                        if len(parts) >= 5:
                            windows.append({"pid": safe_int(parts[2]), "process": "", "title": parts[4]})
            xdo = which_any("xdotool")
            if not windows and xdo:
                res = run_cmd([xdo, "search", "--onlyvisible", "--name", ""], timeout=8)
                for wid in res["out"].split()[:30]:
                    r = run_cmd([xdo, "getwindowname", wid], timeout=3)
                    if r["ok"] and r["out"].strip():
                        windows.append({"pid": 0, "process": "", "title": r["out"].strip()})
        return windows

    def active_window(self):
        if self.win:
            ps = self._ps()
            if ps:
                res = ps.active_window()
                return res["output"] if res["ok"] else ""
        else:
            xdo = which_any("xdotool")
            if xdo:
                res = run_cmd([xdo, "getactivewindow", "getwindowname"], timeout=5)
                if res["ok"]:
                    return res["out"].strip()
            wmctrl = which_any("wmctrl")
            if wmctrl:
                res = run_cmd([wmctrl, "-l"], timeout=5)
                if res["ok"] and res["out"].strip():
                    return res["out"].strip().splitlines()[0].split(None, 3)[-1]
        return ""

    def focus_window(self, title):
        if self.win:
            ps = self._ps()
            if ps:
                return ps.focus(title)
        xdo = which_any("xdotool")
        if xdo:
            res = run_cmd([xdo, "search", "--name", str(title), "windowactivate", "--sync"], timeout=8)
            return _ok("Window focused") if res["ok"] else _err(res["error"])
        wmctrl = which_any("wmctrl")
        if wmctrl:
            res = run_cmd([wmctrl, "-a", str(title)], timeout=8)
            return _ok("Window focused") if res["ok"] else _err(res["error"])
        return _err("Window focus needs PowerShell or wmctrl, Boss.")

    def minimize_all(self):
        if self.win:
            ps = self._ps()
            if ps:
                return ps.minimize_all()
        xdo = which_any("xdotool")
        if xdo:
            res = run_cmd([xdo, "key", "super+d"], timeout=5)
            return _ok("Desktop shown") if res["ok"] else _err(res["error"])
        return _err("Show-desktop is not available on this system, Boss.")

    def launch_url(self, url_or_name: str):
        target = str(url_or_name or "").strip()
        if not target:
            return _err("No URL given")
        low = target.lower()
        if low in SITE_ALIASES:
            target = SITE_ALIASES[low]
        elif not low.startswith(("http://", "https://", "file://")):
            if "." in target and " " not in target:
                target = "https://" + target
            else:
                return _err(f"Unknown site '{url_or_name}', Boss. Give a full URL or a known site name.")
        ok = open_url(target)
        return _ok(f"Opened {target}, Boss.") if ok else _err("Could not open the browser, Boss.")

    def open_folder(self, path: str = "~"):
        p = Path(str(path or "~")).expanduser()
        if not p.exists():
            return _err(f"Folder not found: {p}")
        if self.win:
            if self.cmd_exe:
                res = run_cmd([self.cmd_exe, "/c", "start", "", str(p)], timeout=10)
                if res["ok"]:
                    return _ok(f"Opened folder {p.name or p}")
        xdg = which_any("xdg-open")
        if xdg:
            pid = launch_detached([xdg, str(p)])
            if pid:
                return _ok(f"Opened folder {p.name or p}")
        return _err("Could not open the file manager, Boss.")

    # ------------------------------------------------------------- audio/display
    def volume_up(self, steps: int = 2):
        steps = max(1, min(10, safe_int(steps, 2)))
        self._volume = min(100, self._volume + steps * 2)
        if self.driver is not None:
            res = self.driver.volume(0xAF, steps)
            if res["ok"]:
                return res
        if not self.win:
            for tool, args in (("pactl", ["set-sink-volume", "@DEFAULT_SINK@", f"+{steps * 2}%"]),
                               ("amixer", ["-D", "pulse", "sset", "Master", f"{steps * 2}%+"]),
                               ("wpctl", ["set-volume", "@DEFAULT_AUDIO_SINK@", f"{steps * 0.02:.2f}+"])):
                exe = which_any(tool)
                if exe:
                    r = run_cmd([exe] + args, timeout=6)
                    if r["ok"]:
                        return _ok("Volume raised, Boss.")
        return _err("Volume control isn't available on this system, Boss.")

    def volume_down(self, steps: int = 2):
        steps = max(1, min(10, safe_int(steps, 2)))
        self._volume = max(0, self._volume - steps * 2)
        if self.driver is not None:
            res = self.driver.volume(0xAE, steps)
            if res["ok"]:
                return res
        if not self.win:
            for tool, args in (("pactl", ["set-sink-volume", "@DEFAULT_SINK@", f"-{steps * 2}%"]),
                               ("amixer", ["-D", "pulse", "sset", "Master", f"{steps * 2}%-"]),
                               ("wpctl", ["set-volume", "@DEFAULT_AUDIO_SINK@", f"{steps * 0.02:.2f}-"])):
                exe = which_any(tool)
                if exe:
                    r = run_cmd([exe] + args, timeout=6)
                    if r["ok"]:
                        return _ok("Volume lowered, Boss.")
        return _err("Volume control isn't available on this system, Boss.")

    def volume_set(self, value):
        value = int(clamp(safe_int(value, 50), 0, 100))
        self._volume = value
        if self.win and self.driver is not None and hasattr(self.driver, "volume_set"):
            return self.driver.volume_set(value)
        if not self.win:
            for tool, args in (("pactl", ["set-sink-volume", "@DEFAULT_SINK@", f"{value}%"]),
                               ("amixer", ["-D", "pulse", "sset", "Master", f"{value}%"]),
                               ("wpctl", ["set-volume", "@DEFAULT_AUDIO_SINK@", f"{value / 100:.2f}"])):
                exe = which_any(tool)
                if exe:
                    r = run_cmd([exe] + args, timeout=6)
                    if r["ok"]:
                        return _ok(f"Volume set to {value}%, Boss.")
        elif self.driver is not None:
            return self.driver.volume_set(value)
        return _err("Volume control isn't available on this system, Boss.")

    def mute_toggle(self):
        if self.driver is not None:
            res = self.driver.volume(0xAD, 1)
            if res["ok"]:
                return _ok("Volume muted/unmuted, Boss.")
        if not self.win:
            for tool, args in (("pactl", ["set-sink-mute", "@DEFAULT_SINK@", "toggle"]),
                               ("amixer", ["-D", "pulse", "sset", "Master", "toggle"]),
                               ("wpctl", ["set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"])):
                exe = which_any(tool)
                if exe:
                    r = run_cmd([exe] + args, timeout=6)
                    if r["ok"]:
                        return _ok("Mute toggled, Boss.")
        return _err("Mute control isn't available on this system, Boss.")

    def brightness_set(self, value):
        value = int(clamp(safe_int(value, 60), 5, 100))
        self._brightness = value
        if self.win:
            drv = self.driver if hasattr(self.driver, "brightness_set") else self._ps()
            if drv is not None and hasattr(drv, "brightness_set"):
                return drv.brightness_set(value)
            return _err("Brightness control isn't supported on this display, Boss.")
        for tool, args in (("brightnessctl", ["set", f"{value}%"]),
                           ("xbacklight", ["-set", str(value)])):
            exe = which_any(tool)
            if exe:
                r = run_cmd([exe] + args, timeout=6)
                if r["ok"]:
                    return _ok(f"Brightness set to {value}%, Boss.")
        xrandr = which_any("xrandr")
        if xrandr:
            q = run_cmd([xrandr, "--query"], timeout=6)
            output = None
            for line in q["out"].splitlines():
                if " connected" in line:
                    output = line.split()[0]
                    break
            if output:
                r = run_cmd([xrandr, "--output", output, "--brightness", f"{value / 100:.2f}"], timeout=6)
                if r["ok"]:
                    return _ok(f"Brightness set to {value}%, Boss.")
        return _err("Brightness control isn't available on this system, Boss.")

    def brightness_up(self, step: int = 10):
        return self.brightness_set(self._brightness + max(1, safe_int(step, 10)))

    def brightness_down(self, step: int = 10):
        return self.brightness_set(self._brightness - max(1, safe_int(step, 10)))

    # ---------------------------------------------------------------- power
    def lock_workstation(self):
        if self.win:
            ps = self._ps()
            if ps is not None:
                res = run_cmd([ps.ps, "-NoProfile", "-Command",
                               "rundll32.exe user32.dll,LockWorkStation"], timeout=10)
                if res["ok"]:
                    return _ok("Workstation locked, Boss.")
            rundll = which_any(["rundll32.exe", "/mnt/c/Windows/System32/rundll32.exe"])
            if rundll:
                res = run_cmd([rundll, "user32.dll,LockWorkStation"], timeout=10)
                if res["ok"]:
                    return _ok("Workstation locked, Boss.")
        for cmd in (["loginctl", "lock-session"], ["xdg-screensaver", "lock"],
                    ["gnome-screensaver-command", "-l"], ["hyprctl", "dispatch", "dpms", "off"]):
            exe = which_any(cmd[0])
            if exe:
                r = run_cmd([exe] + cmd[1:], timeout=8)
                if r["ok"]:
                    return _ok("Workstation locked, Boss.")
        return _err("I couldn't lock the workstation on this system, Boss.")

    def is_locked(self):
        if self.win:
            cmd = self.cmd_exe
            if cmd:
                res = run_cmd([cmd, "/c", "tasklist", "/FI", "IMAGENAME eq LogonUI.exe"], timeout=8)
                out = (res["out"] + res["err"])
                if "LogonUI.exe" in out:
                    return True
                if "No tasks" in out or "INFO:" in out:
                    return False
        else:
            loginctl = which_any("loginctl")
            if loginctl:
                sid = os.environ.get("XDG_SESSION_ID", "")
                args = [loginctl, "show-session", sid, "-p", "LockedHint"] if sid else \
                    [loginctl, "show-session", "auto", "-p", "LockedHint"]
                res = run_cmd(args, timeout=5)
                if "LockedHint=yes" in res["out"]:
                    return True
                if "LockedHint=no" in res["out"]:
                    return False
        return None

    def sleep_pc(self):
        if self.win:
            ps = self._ps()
            if ps is not None:
                res = run_cmd([ps.ps, "-NoProfile", "-Command",
                               "Add-Type -AssemblyName System.Windows.Forms; "
                               "[System.Windows.Forms.Application]::SetSuspendState('Suspend',$true,$false)"], timeout=12)
                if res["ok"]:
                    return _ok("Going to sleep, Boss.")
            rundll = which_any(["rundll32.exe", "/mnt/c/Windows/System32/rundll32.exe"])
            if rundll:
                res = run_cmd([rundll, "powrprof.dll,SetSuspendState", "0,1,0"], timeout=12)
                if res["ok"]:
                    return _ok("Going to sleep, Boss.")
        systemctl = which_any("systemctl")
        if systemctl:
            res = run_cmd([systemctl, "suspend"], timeout=12)
            if res["ok"]:
                return _ok("Going to sleep, Boss.")
        return _err("Sleep isn't available on this system, Boss.")

    def shutdown_pc(self):
        if self.win:
            ps = self._ps()
            if ps is not None:
                res = run_cmd([ps.ps, "-NoProfile", "-Command", "Stop-Computer -Force"], timeout=12)
                if res["ok"]:
                    return _ok("Powering down the PC, Boss.")
        res = run_cmd([which_any("systemctl") or "systemctl", "poweroff"], timeout=12)
        return _ok("Powering down the PC, Boss.") if res["ok"] else _err(res["error"])

    def restart_pc(self):
        if self.win:
            ps = self._ps()
            if ps is not None:
                res = run_cmd([ps.ps, "-NoProfile", "-Command", "Restart-Computer -Force"], timeout=12)
                if res["ok"]:
                    return _ok("Restarting the PC, Boss.")
        res = run_cmd([which_any("systemctl") or "systemctl", "reboot"], timeout=12)
        return _ok("Restarting the PC, Boss.") if res["ok"] else _err(res["error"])

    # ---------------------------------------------------------------- focus music
    def focus_music(self, on: bool = True):
        if not on:
            self._stop_focus_music()
            return _ok("Focus music stopped, Boss.")
        if self._focus_music_on:
            return _ok("Focus music is already playing, Boss.")
        wav_path = str(self.config.path("focus_music.wav"))
        try:
            if not os.path.exists(wav_path) or os.path.getsize(wav_path) < 10000:
                generate_focus_wav(wav_path)
        except Exception as exc:
            return _err(f"Could not generate focus music: {exc}")
        try:
            import pygame  # type: ignore
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=2048)
            if pygame.mixer.get_init():
                sound = pygame.mixer.Sound(wav_path)
                sound.set_volume(float(self.config.focus_music_volume or 0.35))
                self._focus_channel = sound.play(loops=-1)
                self._focus_music_on = True
                return _ok("Calm focus music playing, Boss.")
        except Exception as exc:
            if self.log:
                self.log.debug("pygame focus music failed: %s", exc)
        # Windows fallback through SoundPlayer looping
        ps = self._ps()
        if ps is not None:
            win_path = to_windows_path(wav_path)
            if win_path:
                script = os.path.join(ps.tmp, "_chikki_music.ps1")
                try:
                    with open(script, "w", encoding="utf-8") as fh:
                        fh.write("param([string]$Path)\n$p = New-Object System.Media.SoundPlayer $Path\n$p.PlayLooping()\nStart-Sleep -Seconds 3600\n")
                    script_win = to_windows_path(script)
                    proc = subprocess.Popen(
                        [ps.ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script_win, "-Path", win_path],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    time.sleep(0.4)
                    if proc.poll() is None:
                        self._focus_proc = proc
                        self._focus_music_on = True
                        return _ok("Calm focus music playing, Boss.")
                except Exception:
                    pass
        return _err("No audio output is available for focus music right now, Boss.")

    def _stop_focus_music(self):
        self._focus_music_on = False
        if self._focus_channel is not None:
            try:
                self._focus_channel.stop()
            except Exception:
                pass
            self._focus_channel = None
        if self._focus_proc is not None:
            try:
                self._focus_proc.terminate()
            except Exception:
                pass
            self._focus_proc = None

    @property
    def focus_music_on(self):
        return self._focus_music_on

    # -------------------------------------------------------------- filesystem
    def _safe_path(self, path, default="."):
        raw = str(path if path not in (None, "") else default)
        try:
            p = Path(raw).expanduser()
            if not p.is_absolute():
                p = Path.cwd() / p
            return p.resolve()
        except Exception:
            return None

    def _protected(self, path: Path) -> bool:
        protected = {Path("/"), Path.home().resolve(), Path(self.config.base_dir).resolve()}
        for root in ("C:\\Windows", "C:\\Program Files", "C:\\Program Files (x86)"):
            try:
                protected.add(Path(root))
            except Exception:
                pass
        try:
            rp = path.resolve()
            if rp in protected:
                return True
            if self.win and str(rp).lower().startswith(("c:\\windows", "c:\\program files")):
                return True
        except Exception:
            return True
        return False

    def file_list(self, path=".", show_hidden=False):
        p = self._safe_path(path)
        if p is None:
            return _err("Invalid path")
        if not p.exists():
            return _err(f"Path not found: {p}")
        if p.is_file():
            return _ok(f"{p.name} ({human_size(p.stat().st_size)})", [str(p)])
        try:
            entries = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
            if not show_hidden:
                entries = [e for e in entries if not e.name.startswith(".")]
            lines, items = [], []
            for e in entries[:200]:
                try:
                    if e.is_dir():
                        lines.append(f"[DIR]  {e.name}/")
                        items.append({"name": e.name, "type": "dir", "path": str(e)})
                    else:
                        lines.append(f"[FILE] {e.name}  ({human_size(e.stat().st_size)})")
                        items.append({"name": e.name, "type": "file", "path": str(e), "size": e.stat().st_size})
                except Exception:
                    continue
            if not lines:
                return _ok(f"Directory is empty: {p}", [])
            return _ok(f"Contents of {p} ({len(items)} items):\n" + "\n".join(lines), items)
        except Exception as exc:
            return _err(f"Cannot list {p}: {exc}")

    def file_read(self, path, max_bytes=120_000):
        p = self._safe_path(path)
        if p is None or not p.exists() or not p.is_file():
            return _err(f"File not found: {path}")
        try:
            data = p.read_bytes()
            if b"\x00" in data[:4096]:
                return _err(f"{p.name} looks like a binary file, Boss.")
            text = data[:max_bytes].decode("utf-8", "replace")
            suffix = "\n…(truncated)" if len(data) > max_bytes else ""
            return _ok(text + suffix, {"path": str(p), "size": len(data)})
        except Exception as exc:
            return _err(f"Cannot read {p}: {exc}")

    def file_write(self, path, content):
        p = self._safe_path(path)
        if p is None or not str(path).strip():
            return _err("Invalid file path")
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(str(content), encoding="utf-8")
            return _ok(f"Wrote {len(str(content))} characters to {p}")
        except Exception as exc:
            return _err(f"Cannot write {p}: {exc}")

    def file_search(self, pattern, root="."):
        p = self._safe_path(root or ".")
        if p is None or not p.exists() or not p.is_dir():
            return _err(f"Search root not found: {root}")
        pattern = str(pattern or "").strip()
        if not pattern:
            return _err("No search pattern given")
        glob_pat = pattern if any(ch in pattern for ch in "*?[") else f"*{pattern}*"
        matches = []
        try:
            for item in p.rglob("*"):
                try:
                    if fnmatch.fnmatch(item.name.lower(), glob_pat.lower()):
                        matches.append(item)
                        if len(matches) >= 60:
                            break
                except Exception:
                    continue
        except Exception as exc:
            return _err(f"Search failed: {exc}")
        if not matches:
            return _ok(f"No matches for '{pattern}' under {p}", [])
        lines = [str(m) for m in matches]
        return _ok(f"Found {len(lines)} match(es) for '{pattern}':\n" + "\n".join(lines), lines)

    def file_copy(self, src, dst):
        s = self._safe_path(src)
        d = self._safe_path(dst)
        if s is None or d is None or not s.exists():
            return _err(f"Source not found: {src}")
        try:
            if d.exists() and d.is_dir():
                d = d / s.name
            d.parent.mkdir(parents=True, exist_ok=True)
            if s.is_dir():
                shutil.copytree(s, d, dirs_exist_ok=True)
            else:
                shutil.copy2(s, d)
            return _ok(f"Copied {s} to {d}")
        except Exception as exc:
            return _err(f"Copy failed: {exc}")

    def file_move(self, src, dst):
        s = self._safe_path(src)
        d = self._safe_path(dst)
        if s is None or d is None or not s.exists():
            return _err(f"Source not found: {src}")
        if self._protected(s):
            return _err("Refusing to move a protected path, Boss.")
        try:
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(s), str(d))
            return _ok(f"Moved {s} to {d}")
        except Exception as exc:
            return _err(f"Move failed: {exc}")

    def file_delete(self, path, permanent=False):
        p = self._safe_path(path)
        if p is None or not p.exists():
            return _err(f"Path not found: {path}")
        if self._protected(p):
            return _err("Refusing to delete a protected path, Boss.")
        try:
            if permanent:
                if p.is_dir():
                    shutil.rmtree(p)
                else:
                    p.unlink()
                return _ok(f"Permanently deleted {p}")
            trash = self.config.trash_dir
            dest = trash / f"{int(time.time())}_{p.name}"
            shutil.move(str(p), str(dest))
            return _ok(f"Moved {p.name} to Chikki trash (recoverable at {dest})")
        except Exception as exc:
            return _err(f"Delete failed: {exc}")

    def file_mkdir(self, path):
        p = self._safe_path(path)
        if p is None:
            return _err("Invalid path")
        try:
            p.mkdir(parents=True, exist_ok=True)
            return _ok(f"Created folder {p}")
        except Exception as exc:
            return _err(f"Cannot create folder: {exc}")

    def file_zip(self, src, dest=None):
        s = self._safe_path(src)
        if s is None or not s.exists():
            return _err(f"Path not found: {src}")
        if dest:
            d = self._safe_path(dest)
        else:
            base = s if s.is_dir() else s.parent
            d = base / f"{s.name}.zip"
        try:
            with zipfile.ZipFile(d, "w", zipfile.ZIP_DEFLATED) as zf:
                if s.is_dir():
                    for item in s.rglob("*"):
                        if item.is_file():
                            zf.write(item, item.relative_to(s.parent))
                else:
                    zf.write(s, s.name)
            return _ok(f"Created archive {d} ({human_size(d.stat().st_size)})")
        except Exception as exc:
            return _err(f"Zip failed: {exc}")

    def file_info(self, path):
        p = self._safe_path(path)
        if p is None or not p.exists():
            return _err(f"Path not found: {path}")
        try:
            st = p.stat()
            kind = "directory" if p.is_dir() else "file"
            extra = ""
            if p.is_file():
                extra = f", {len(p.read_bytes()[:2_000_000].splitlines())} lines"
            info = (f"{p} is a {kind}, size {human_size(st.st_size)}, "
                    f"modified {time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime))}{extra}")
            return _ok(info, {"path": str(p), "size": st.st_size, "dir": p.is_dir(), "mtime": st.st_mtime})
        except Exception as exc:
            return _err(f"Cannot stat {p}: {exc}")

    # ------------------------------------------------------------ system / network
    def system_health(self):
        try:
            import psutil  # type: ignore
            cpu = psutil.cpu_percent(interval=0.15)
            mem = psutil.virtual_memory()
            drive = os.environ.get("SystemDrive", "C:") + "\\" if os.name == "nt" else "/"
            disk = psutil.disk_usage(drive)
            data = {"cpu": cpu, "memory": mem.percent, "disk": disk.percent,
                    "memory_used": mem.used, "memory_total": mem.total,
                    "disk_used": disk.used, "disk_total": disk.total}
            lines = [f"CPU {cpu:.0f}%", f"RAM {mem.percent:.0f}% ({human_size(mem.used)}/{human_size(mem.total)})",
                     f"Disk {disk.percent:.0f}% ({human_size(disk.used)}/{human_size(disk.total)})"]
            try:
                bat = psutil.sensors_battery()
                if bat is not None:
                    data["battery"] = bat.percent
                    lines.append(f"Battery {bat.percent:.0f}%{' (charging)' if bat.power_plugged else ''}")
            except Exception:
                pass
            try:
                boot = psutil.boot_time()
                up = time.time() - boot
                data["uptime"] = up
                lines.append(f"Uptime {int(up // 3600)}h {int((up % 3600) // 60)}m")
            except Exception:
                pass
            try:
                procs = sorted(psutil.process_iter(["name", "memory_info"]),
                               key=lambda p: (p.info.get("memory_info").rss if p.info.get("memory_info") else 0),
                               reverse=True)[:3]
                data["top_processes"] = [{"name": p.info.get("name"),
                                          "rss": p.info.get("memory_info").rss if p.info.get("memory_info") else 0}
                                         for p in procs]
                if procs:
                    lines.append("Top RAM: " + ", ".join(
                        f"{p.info.get('name')} ({human_size(p.info.get('memory_info').rss)})"
                        if p.info.get("memory_info") else str(p.info.get("name")) for p in procs))
            except Exception:
                pass
            try:
                data["process_count"] = len(psutil.pids())
                lines.append(f"Processes {data['process_count']}")
            except Exception:
                pass
            return _ok("System health: " + "; ".join(lines), data)
        except Exception as exc:
            return _err(f"System telemetry unavailable: {exc}")

    def cpu_usage(self):
        try:
            import psutil  # type: ignore
            pct = psutil.cpu_percent(interval=0.2)
            per = psutil.cpu_percent(percpu=True)
            cores = len(per)
            return _ok(f"CPU usage is {pct:.0f}% across {cores} logical cores, Boss.",
                       {"percent": pct, "cores": cores, "per_cpu": per})
        except Exception as exc:
            return _err(f"CPU telemetry unavailable: {exc}")

    def memory_usage(self):
        try:
            import psutil  # type: ignore
            m = psutil.virtual_memory()
            sw = psutil.swap_memory()
            return _ok(f"RAM is {m.percent:.0f}% used — {human_size(m.used)} of {human_size(m.total)}, "
                       f"swap {sw.percent:.0f}%, Boss.",
                       {"percent": m.percent, "used": m.used, "total": m.total, "swap_percent": sw.percent})
        except Exception as exc:
            return _err(f"Memory telemetry unavailable: {exc}")

    def disk_usage(self, path="/"):
        try:
            import psutil  # type: ignore
            if path in ("/", None, "") and os.name == "nt":
                path = os.environ.get("SystemDrive", "C:") + "\\"
            d = psutil.disk_usage(path)
            return _ok(f"Disk {path} is {d.percent:.0f}% used — {human_size(d.used)} of {human_size(d.total)}, Boss.",
                       {"percent": d.percent, "used": d.used, "total": d.total, "path": path})
        except Exception as exc:
            return _err(f"Disk telemetry unavailable: {exc}")

    def battery_status(self):
        try:
            import psutil  # type: ignore
            bat = psutil.sensors_battery()
            if bat is None:
                return _ok("No battery detected — this machine is running on mains power, Boss.")
            status = "charging" if bat.power_plugged else "on battery"
            return _ok(f"Battery is at {bat.percent:.0f}%, {status}, Boss.",
                       {"percent": bat.percent, "plugged": bat.power_plugged})
        except Exception as exc:
            return _err(f"Battery telemetry unavailable: {exc}")

    def processes_list(self, limit=12, sort="memory"):
        try:
            import psutil  # type: ignore
            procs = []
            for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
                try:
                    info = p.info
                    rss = info["memory_info"].rss if info.get("memory_info") else 0
                    procs.append({"pid": info["pid"], "name": info.get("name") or "?",
                                  "memory": rss, "cpu": info.get("cpu_percent") or 0.0})
                except Exception:
                    continue
            if str(sort).lower() == "cpu":
                procs.sort(key=lambda x: x["cpu"], reverse=True)
            else:
                procs.sort(key=lambda x: x["memory"], reverse=True)
            top = procs[: max(1, safe_int(limit, 12))]
            lines = [f"{p['pid']:>6}  {p['name'][:24]:<24} {human_size(p['memory']):>9}  cpu {p['cpu']:.0f}%"
                     for p in top]
            return _ok("Top processes:\n" + "\n".join(lines), top)
        except Exception as exc:
            return _err(f"Process list unavailable: {exc}")

    def kill_process(self, pid=None, name=None):
        try:
            import psutil  # type: ignore
            killed = []
            if pid is not None:
                p = psutil.Process(safe_int(pid))
                if p.pid in (os.getpid(), 1):
                    return _err("Refusing to kill a critical process, Boss.")
                pname = p.name()
                p.terminate()
                killed.append(pname)
            elif name:
                target = str(name).lower()
                for p in psutil.process_iter(["pid", "name"]):
                    try:
                        pn = (p.info.get("name") or "").lower()
                        if (pn == target or pn == target + ".exe") and p.pid not in (os.getpid(), 1):
                            p.terminate()
                            killed.append(p.info.get("name"))
                    except Exception:
                        continue
            else:
                return _err("Give me a PID or process name, Boss.")
            if not killed:
                return _err("No matching process found, Boss.")
            return _ok("Terminated: " + ", ".join(str(k) for k in killed), killed)
        except Exception as exc:
            return _err(f"Could not terminate process: {exc}")

    def network_status(self):
        data = {"hostname": socket.gethostname(), "ip": get_local_ip()}
        lines = [f"Host {data['hostname']} · LAN IP {data['ip']}"]
        online = False
        for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.settimeout(1.5)
                    if s.connect_ex((host, port)) == 0:
                        online = True
                        break
            except Exception:
                continue
        data["internet"] = online
        lines.append("Internet: reachable" if online else "Internet: unreachable / restricted")
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.5)
                s.connect(("8.8.8.8", 80))
                data["local_ip"] = s.getsockname()[0]
        except Exception:
            pass
        try:
            import psutil  # type: ignore
            io = psutil.net_io_counters()
            data["bytes_sent"] = io.bytes_sent
            data["bytes_recv"] = io.bytes_recv
            lines.append(f"Traffic: sent {human_size(io.bytes_sent)}, received {human_size(io.bytes_recv)}")
            addrs = psutil.net_if_addrs()
            up = [name for name, stats in psutil.net_if_stats().items() if stats.isup and name != "lo"]
            data["interfaces_up"] = up
            if up:
                lines.append("Interfaces up: " + ", ".join(up[:6]))
        except Exception:
            pass
        return _ok("Network status: " + " | ".join(lines), data)

    def ping_host(self, host="1.1.1.1", count=2):
        host = str(host or "1.1.1.1").strip()
        count = max(1, min(6, safe_int(count, 2)))
        ping = which_any("ping")
        if not ping:
            return _err("ping utility not found, Boss.")
        flag = "-n" if os.name == "nt" else "-c"
        res = run_cmd([ping, flag, str(count), host], timeout=15)
        ok = res["ok"]
        return _ok(f"{host} is reachable, Boss.\n{res['out'].strip()}", {"host": host, "reachable": True}) if ok else \
            _err(f"{host} did not respond, Boss. {res['error'][:120]}")

    def port_scan(self, host="127.0.0.1", ports="22,80,443,8000,8080,8765,3000,5000"):
        host = str(host or "127.0.0.1").strip()
        port_list = []
        if isinstance(ports, (list, tuple)):
            port_list = [safe_int(p) for p in ports]
        else:
            for part in str(ports or "").split(","):
                part = part.strip()
                if not part:
                    continue
                if "-" in part:
                    a, _, b = part.partition("-")
                    try:
                        port_list.extend(range(int(a), int(b) + 1))
                    except Exception:
                        pass
                else:
                    port_list.append(safe_int(part))
        port_list = [p for p in port_list if 0 < p < 65536][:60]
        if not port_list:
            return _err("No valid ports to scan, Boss.")
        open_ports = []
        for port in port_list:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.settimeout(0.25)
                    if s.connect_ex((host, port)) == 0:
                        open_ports.append(port)
            except Exception:
                continue
        if open_ports:
            return _ok(f"Open ports on {host}: {', '.join(map(str, open_ports))}", {"host": host, "open": open_ports})
        return _ok(f"No open ports found among {len(port_list)} scanned on {host}, Boss.",
                   {"host": host, "open": []})

    def wifi_info(self):
        if self.win:
            netsh = which_any(["netsh.exe", "netsh", "/mnt/c/Windows/System32/netsh.exe"])
            if netsh:
                res = run_cmd([netsh, "wlan", "show", "interfaces"], timeout=8)
                if res["ok"] and res["out"].strip():
                    keep = [ln.strip() for ln in res["out"].splitlines()
                            if any(k in ln for k in ("Name", "State", "SSID", "Signal", "Receive rate", "Transmit rate", "Authentication"))]
                    return _ok("WiFi: " + " | ".join(keep[:10]) if keep else "WiFi adapter info unavailable, Boss.",
                               {"raw": res["out"]})
        for args, label in ((["nmcli", "-t", "-f", "active,ssid,signal", "dev", "wifi"], "nmcli"),
                            (["iwgetid"], "iwgetid")):
            exe = which_any(args[0])
            if exe:
                res = run_cmd([exe] + args[1:], timeout=6)
                if res["ok"] and res["out"].strip():
                    return _ok(f"WiFi ({label}): {res['out'].strip()}", {"raw": res["out"]})
        return _ok("WiFi details aren't exposed on this system, Boss.")

    def optimize_pc(self):
        actions, suggestions = [], []
        try:
            import psutil  # type: ignore
            me = psutil.Process()
            try:
                if os.name != "nt":
                    cur = os.nice(0)
                    if cur < 10:
                        os.nice(5)
                        actions.append("Lowered Chikki's CPU priority so foreground apps run smoother")
                else:
                    me.nice(getattr(psutil, "BELOW_NORMAL_PRIORITY_CLASS", 1))
                    actions.append("Lowered Chikki's CPU priority")
            except Exception:
                pass
            procs = []
            for p in psutil.process_iter(["name", "memory_info"]):
                try:
                    rss = p.info["memory_info"].rss if p.info.get("memory_info") else 0
                    procs.append((rss, p.info.get("name") or "?"))
                except Exception:
                    continue
            procs.sort(reverse=True)
            for rss, name in procs[:5]:
                if name.lower() in ("python", "python3", "python.exe", "chikki"):
                    continue
                suggestions.append(f"{name} ({human_size(rss)})")
            cpu = psutil.cpu_percent(interval=0.1)
            mem = psutil.virtual_memory().percent
            actions.append(f"Snapshot: CPU {cpu:.0f}%, RAM {mem:.0f}%")
        except Exception as exc:
            suggestions.append(f"telemetry error: {exc}")
        text = "Optimization complete, Boss. " + "; ".join(actions)
        if suggestions:
            text += ". Heaviest background apps: " + ", ".join(suggestions[:4])
        return _ok(text, {"actions": actions, "suggestions": suggestions})


def dictation_stop_phrases():
    return ("dictation off", "dictation band", "dictation stop", "stop dictation", "dictation roko",
            "dictation बंद", "dictation बंद करो", "turn off dictation", "disable dictation")
