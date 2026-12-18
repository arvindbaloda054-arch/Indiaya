"""Shared utilities for Chikki AI Assistant."""
from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import webbrowser
from pathlib import Path

IS_WINDOWS = os.name == "nt"


def is_frozen() -> bool:
    """True when running from a PyInstaller (or similar) bundled executable."""
    return bool(getattr(sys, "frozen", False))


def resource_path(*parts) -> str:
    """Absolute path to a bundled resource (works both from source and frozen exe)."""
    base = getattr(sys, "_MEIPASS", None)
    if base is None:
        base = Path(__file__).resolve().parent.parent
    return str(Path(base).joinpath(*parts))


def is_wsl() -> bool:
    if IS_WINDOWS:
        return False
    if os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"):
        return True
    try:
        return "microsoft" in platform.release().lower()
    except Exception:
        return False


def now_str(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts if ts else time.time()))


def human_size(num: float) -> str:
    try:
        num = float(num)
    except Exception:
        return str(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num) < 1024.0:
            return f"{num:.1f}{unit}" if unit != "B" else f"{int(num)}B"
        num /= 1024.0
    return f"{num:.1f}PB"


def slugify(text: str, default: str = "project", max_len: int = 40) -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    if not text:
        text = default
    return text[:max_len].strip("-") or default


def short_hash(text: str, n: int = 10) -> str:
    return hashlib.sha1((text or "").encode("utf-8", "ignore")).hexdigest()[:n]


def truncate(text: str, limit: int = 300) -> str:
    text = str(text or "")
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def strip_markdown(text: str) -> str:
    text = str(text or "")
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[*_#>~]{1,3}", "", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def clamp(value, lo, hi):
    return max(lo, min(hi, value))


def safe_float(value, default=0.0):
    try:
        return float(value)
    except Exception:
        return default


def safe_int(value, default=0):
    try:
        return int(float(value))
    except Exception:
        return default


def which_any(names, extra_paths=None):
    if isinstance(names, str):
        names = [names]
    for name in names:
        if not name:
            continue
        p = Path(name)
        if p.is_absolute() and p.exists():
            return str(p)
        found = shutil.which(name)
        if found:
            return found
    for p in extra_paths or []:
        try:
            if Path(p).exists():
                return str(p)
        except Exception:
            pass
    return None


def safe_json_load(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default if default is not None else {}


def safe_json_dump(path, data, indent=2):
    try:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=indent, ensure_ascii=False, default=str)
        os.replace(tmp, p)
        return True
    except Exception:
        return False


def _decode(data):
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", "replace")
    return str(data)


def run_cmd(cmd, timeout: float = 30, cwd=None, env=None, shell: bool = False,
            input_text: str | None = None, binary: bool = False):
    """Run a command safely, never raising. Returns a result dict."""
    started = time.time()
    full_env = os.environ.copy()
    if env:
        full_env.update({str(k): str(v) for k, v in env.items()})
    kwargs = {}
    if IS_WINDOWS:
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            env=full_env,
            input=input_text if input_text is not None else None,
            stdin=subprocess.DEVNULL if input_text is None else None,
            capture_output=True,
            timeout=timeout,
            shell=shell,
            text=not binary,
            **kwargs,
        )
        out = proc.stdout
        err = proc.stderr
        if binary:
            raw = out or b""
            return {
                "ok": proc.returncode == 0,
                "rc": proc.returncode,
                "out": raw,
                "err": _decode(err),
                "output": _decode(err),
                "error": "" if proc.returncode == 0 else (_decode(err) or f"exit code {proc.returncode}"),
                "timed_out": False,
                "duration": round(time.time() - started, 2),
            }
        out = _decode(out)
        err = _decode(err)
        combined = out + (("\n" + err) if err else "")
        return {
            "ok": proc.returncode == 0,
            "rc": proc.returncode,
            "out": out,
            "err": err,
            "output": combined,
            "error": "" if proc.returncode == 0 else (err.strip() or out.strip() or f"exit code {proc.returncode}"),
            "timed_out": False,
            "duration": round(time.time() - started, 2),
        }
    except subprocess.TimeoutExpired as exc:
        out = _decode(exc.stdout)
        err = _decode(exc.stderr)
        return {
            "ok": False, "rc": -1, "out": out, "err": err,
            "output": out + ("\n" + err if err else ""),
            "error": f"Command timed out after {timeout}s",
            "timed_out": True, "duration": round(time.time() - started, 2),
        }
    except FileNotFoundError as exc:
        return {
            "ok": False, "rc": 127, "out": "", "err": str(exc), "output": "",
            "error": f"Command not found: {exc}", "timed_out": False,
            "duration": round(time.time() - started, 2),
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {
            "ok": False, "rc": -1, "out": "", "err": str(exc), "output": "",
            "error": str(exc), "timed_out": False,
            "duration": round(time.time() - started, 2),
        }


def launch_detached(cmd, cwd=None, env=None, shell: bool = False):
    """Start a process in the background without blocking. Returns pid or None."""
    full_env = os.environ.copy()
    if env:
        full_env.update({str(k): str(v) for k, v in env.items()})
    kwargs = {}
    if IS_WINDOWS:
        kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
        )
    else:
        kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(
            cmd, cwd=str(cwd) if cwd else None, env=full_env,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, shell=shell, **kwargs,
        )
        return proc.pid
    except Exception:
        return None


def open_url(url: str) -> bool:
    """Open a URL in the user's default browser (works on Windows, Linux, WSL)."""
    try:
        if IS_WINDOWS:
            os.startfile(url)  # type: ignore[attr-defined]
            return True
        if is_wsl():
            cmd_exe = which_any(["cmd.exe", "/mnt/c/Windows/System32/cmd.exe"])
            if cmd_exe:
                if launch_detached([cmd_exe, "/c", "start", "", url]):
                    return True
            ps = which_any(["powershell.exe", "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"])
            if ps:
                if launch_detached([ps, "-NoProfile", "-Command", f"Start-Process '{url}'"]):
                    return True
        return bool(webbrowser.open(url))
    except Exception:
        return False


def windows_temp_dir() -> str:
    """Return a directory usable by Windows executables (native Windows or WSL)."""
    if IS_WINDOWS:
        return os.environ.get("TEMP") or tempfile.gettempdir()
    if is_wsl():
        try:
            cmd = which_any(["cmd.exe", "/mnt/c/Windows/System32/cmd.exe"])
            if cmd:
                res = run_cmd([cmd, "/c", "echo", "%TEMP%"], timeout=5)
                win_path = res["out"].strip().splitlines()[0].strip() if res["out"].strip() else ""
                if win_path:
                    wslpath = which_any("wslpath")
                    if wslpath:
                        conv = run_cmd([wslpath, "-u", win_path], timeout=5)
                        path = conv["out"].strip()
                        if path and os.path.isdir(path):
                            return path
        except Exception:
            pass
    return tempfile.gettempdir()


def to_windows_path(path: str) -> str | None:
    """Convert a Linux path to a Windows path when running under WSL."""
    if IS_WINDOWS:
        return str(path)
    if not is_wsl():
        return None
    wslpath = which_any("wslpath")
    if not wslpath:
        return None
    res = run_cmd([wslpath, "-w", str(path)], timeout=5)
    out = res["out"].strip()
    return out or None


def find_free_port(host: str = "127.0.0.1") -> int:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind((host, 0))
            return s.getsockname()[1]
    except Exception:
        return 8765


def get_local_ip() -> str:
    """Best-effort LAN IP of this machine."""
    if is_wsl():
        ps = which_any(["powershell.exe", "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"])
        if ps:
            cmd = ("$ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | "
                   "Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' "
                   "-and $_.IPAddress -notlike '172.*' } | Select-Object -First 1 -ExpandProperty IPAddress; "
                   "if ($ips) { $ips }")
            res = run_cmd([ps, "-NoProfile", "-Command", cmd], timeout=8)
            ip = res["out"].strip().splitlines()[0].strip() if res["out"].strip() else ""
            if ip and re.match(r"^\d+\.\d+\.\d+\.\d+$", ip):
                return ip
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.5)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except Exception:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip:
            return ip
    except Exception:
        pass
    return "127.0.0.1"


def calculate_expression(expr: str):
    """Safely evaluate a basic arithmetic expression."""
    if not isinstance(expr, str):
        raise ValueError("expression must be text")
    expr = expr.strip().lower().replace("x", "*").replace("×", "*").replace("÷", "/")
    expr = expr.replace("^", "**")
    if len(expr) > 120:
        raise ValueError("expression too long")
    allowed_funcs = {
        "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
        "log": math.log, "log10": math.log10, "abs": abs, "round": round,
        "pi": math.pi, "e": math.e, "pow": pow,
    }
    allowed_chars = set("0123456789+-*/().% ,")
    for ch in expr:
        if ch not in allowed_chars and not ch.isalpha():
            raise ValueError("invalid character in expression")
    # ensure unknown names are rejected
    names = set(re.findall(r"[a-z_]+", expr))
    if not names.issubset(set(allowed_funcs)):
        raise ValueError("unknown name in expression")
    return eval(expr, {"__builtins__": {}}, allowed_funcs)  # noqa: S307 - restricted namespace
