"""Background process runner and project target detection for Chikki Studio."""
from __future__ import annotations

import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path

IGNORED_DIRS = {".git", ".hg", ".svn", "__pycache__", "node_modules", ".venv", "venv", "env",
                ".idea", ".vscode", "dist", "build", ".pytest_cache", ".mypy_cache", ".tox",
                ".next", ".nuxt", ".gradle", "target", ".dart_tool", ".cache"}

SERVER_PROCESSES = []


def python_exe() -> str:
    return shutil.which("python3") or shutil.which("python") or sys.executable


def node_exe() -> str | None:
    found = shutil.which("node") or shutil.which("node.exe")
    if found:
        return found
    for cand in ("/mnt/c/Program Files/nodejs/node.exe", "/mnt/c/Program Files (x86)/nodejs/node.exe"):
        if os.path.exists(cand):
            return cand
    return None


def npm_exe() -> str | None:
    if os.name == "nt" or sys.platform.startswith("linux"):
        for name in ("npm", "npm.cmd"):
            found = shutil.which(name)
            if found and not found.endswith(".cmd"):
                return found
    return None


def detect_run_target(project_dir, active_path=None) -> dict:
    """Pick a sensible command to run for the project or the active file."""
    root = Path(project_dir).resolve() if project_dir else Path.cwd().resolve()
    if active_path:
        active = Path(active_path)
        if not active.is_absolute():
            active = root / active
        if active.is_file():
            suffix = active.suffix.lower()
            rel = str(active.relative_to(root)) if str(active).startswith(str(root)) else active.name
            if suffix == ".py":
                return {"ok": True, "label": f"Python · {active.name}",
                        "command": [python_exe(), "-u", str(active)], "cwd": str(root), "kind": "python"}
            if suffix in (".js", ".mjs", ".cjs"):
                node = node_exe()
                if not node:
                    return {"ok": False, "error": "Node.js not found, Boss."}
                return {"ok": True, "label": f"Node · {active.name}",
                        "command": [node, str(active)], "cwd": str(root), "kind": "node"}
            if suffix == ".html":
                return _html_target(root, active)
            if suffix == ".sh":
                return {"ok": True, "label": f"Shell · {active.name}",
                        "command": ["bash", str(active)], "cwd": str(root), "kind": "shell"}
            if suffix == ".java":
                return {"ok": False, "error": "Java run needs a build tool (Maven/Gradle), Boss. Use the terminal."}
            return {"ok": False, "error": f"I don't know how to run {active.name} directly, Boss. Use the terminal."}
    candidates = [
        ("main.py", lambda: {"ok": True, "label": "Python · main.py",
                             "command": [python_exe(), "-u", "main.py"], "cwd": str(root), "kind": "python"}),
        ("app.py", lambda: {"ok": True, "label": "Python · app.py",
                            "command": [python_exe(), "-u", "app.py"], "cwd": str(root), "kind": "python"}),
        ("package.json", lambda: _node_target(root)),
        ("Cargo.toml", lambda: {"ok": True, "label": "Cargo run",
                                "command": ["cargo", "run"], "cwd": str(root), "kind": "rust"}),
        ("go.mod", lambda: {"ok": True, "label": "Go run", "command": ["go", "run", "."],
                            "cwd": str(root), "kind": "go"}),
        ("index.html", lambda: _html_target(root, root / "index.html")),
    ]
    for name, builder in candidates:
        if (root / name).is_file():
            target = builder()
            if target.get("ok"):
                return target
    py_files = sorted(p for p in root.glob("*.py") if p.name != "__init__.py")
    if py_files:
        return {"ok": True, "label": f"Python · {py_files[0].name}",
                "command": [python_exe(), "-u", py_files[0].name], "cwd": str(root), "kind": "python"}
    return {"ok": False, "error": "No runnable entry point found, Boss. Open a file or add main.py/index.html/package.json."}


def _node_target(root: Path) -> dict:
    npm = npm_exe()
    if not npm:
        return {"ok": False, "error": "npm not found in this environment, Boss. Use the terminal to run Node manually."}
    script = "start"
    try:
        pkg = json.loads((root / "package.json").read_text(encoding="utf-8"))
        scripts = pkg.get("scripts") or {}
        if "dev" in scripts:
            script = "dev"
        elif "start" in scripts:
            script = "start"
        elif scripts:
            script = sorted(scripts.keys())[0]
    except Exception:
        pass
    return {"ok": True, "label": f"npm run {script}", "command": [npm, "run", script],
            "cwd": str(root), "kind": "node"}


def _html_target(root: Path, html_file: Path) -> dict:
    from ..utils import find_free_port
    port = find_free_port()
    directory = str(html_file.parent if html_file.is_file() and html_file.parent != root else root)
    rel = html_file.name
    return {"ok": True, "label": f"Static server · {rel}",
            "command": [python_exe(), "-u", "-m", "http.server", str(port), "--bind", "127.0.0.1"],
            "cwd": directory, "kind": "html", "url": f"http://127.0.0.1:{port}/{rel}", "port": port}


def detect_build_command(project_dir, active_path=None) -> dict:
    root = Path(project_dir).resolve() if project_dir else Path.cwd().resolve()
    if (root / "package.json").is_file():
        npm = npm_exe()
        if not npm:
            return {"ok": False, "error": "npm not found, Boss."}
        script = "build"
        try:
            pkg = json.loads((root / "package.json").read_text(encoding="utf-8"))
            scripts = pkg.get("scripts") or {}
            if "build" not in scripts:
                return {"ok": False, "error": "package.json has no build script, Boss."}
        except Exception:
            pass
        return {"ok": True, "label": f"npm run {script}", "command": [npm, "run", script],
                "cwd": str(root), "kind": "node"}
    if (root / "Cargo.toml").is_file():
        return {"ok": True, "label": "cargo build", "command": ["cargo", "build"], "cwd": str(root), "kind": "rust"}
    if (root / "go.mod").is_file():
        return {"ok": True, "label": "go build ./...", "command": ["go", "build", "./..."], "cwd": str(root), "kind": "go"}
    if (root / "Makefile").is_file():
        return {"ok": True, "label": "make", "command": ["make"], "cwd": str(root), "kind": "make"}
    if active_path and Path(active_path).suffix.lower() == ".py" and Path(active_path).is_file():
        return {"ok": True, "label": f"py_compile · {Path(active_path).name}",
                "command": [python_exe(), "-u", "-m", "py_compile", str(Path(active_path).resolve())],
                "cwd": str(root), "kind": "python"}
    py_files = list(root.rglob("*.py"))
    py_files = [p for p in py_files if not any(part in IGNORED_DIRS for part in p.parts)]
    if py_files:
        return {"ok": True, "label": "py_compile (project)",
                "command": [python_exe(), "-u", "-m", "compileall", "-q", "."],
                "cwd": str(root), "kind": "python"}
    return {"ok": False, "error": "No build target detected for this project, Boss."}


def _popen_kwargs():
    kwargs = {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL,
              "bufsize": 1, "text": True, "errors": "replace", "cwd": None}
    env = dict(os.environ)
    env.setdefault("PYTHONUNBUFFERED", "1")
    env.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    kwargs["env"] = env
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        kwargs["start_new_session"] = True
    return kwargs


class ProcessRunner:
    """Runs one subprocess at a time, streaming merged stdout/stderr lines."""

    def __init__(self, on_line=None, on_done=None):
        self.on_line = on_line
        self.on_done = on_done
        self.proc = None
        self.command = None
        self.cwd = None
        self._thread = None
        self._lock = threading.RLock()
        self._started_at = 0.0
        self._stopping = False
        self.last_error = ""
        self.last_returncode = None

    @property
    def running(self) -> bool:
        with self._lock:
            return bool(self.proc is not None and self.proc.poll() is None)

    def start(self, command, cwd=None, label="", shell=False) -> bool:
        with self._lock:
            if self.running:
                self.last_error = "A process is already running, Boss."
                return False
            kwargs = _popen_kwargs()
            kwargs["cwd"] = str(cwd) if cwd else None
            kwargs["shell"] = bool(shell)
            self._stopping = False
            self.last_error = ""
            try:
                proc = subprocess.Popen(command, **kwargs)
            except Exception as exc:
                self.last_error = f"Could not start process: {exc}"
                if self.on_line:
                    try:
                        self.on_line(self.last_error, "error")
                    except Exception:
                        pass
                if self.on_done:
                    try:
                        self.on_done(-1, self.last_error)
                    except Exception:
                        pass
                return False
            self.proc = proc
            self.command = command
            self.cwd = str(cwd) if cwd else None
            self.last_returncode = None
            self._started_at = __import__("time").time()
            self._done_info = {"rc": None}
            self._thread = threading.Thread(target=self._reader, args=(proc, label), daemon=True)
            self._thread.start()
            return True

    def _reader(self, proc, label=""):
        rc = None
        try:
            for raw in iter(proc.stdout.readline, ""):
                if raw == "":
                    break
                line = raw.rstrip("\r\n")
                if self.on_line:
                    try:
                        self.on_line(line, "output")
                    except Exception:
                        pass
        except Exception as exc:
            if self.on_line:
                try:
                    self.on_line(f"[reader error] {exc}", "error")
                except Exception:
                    pass
        finally:
            try:
                rc = proc.wait(timeout=5)
            except Exception:
                rc = proc.poll()
            try:
                if proc.stdout:
                    proc.stdout.close()
            except Exception:
                pass
            with self._lock:
                if self.proc is proc:
                    self.proc = None
            self.last_returncode = rc if rc is not None else -1
            if self.on_done:
                try:
                    self.on_done(rc if rc is not None else -1, label)
                except Exception:
                    pass

    def stop(self, timeout: float = 2.0) -> bool:
        with self._lock:
            proc = self.proc
            if proc is None:
                return False
            self._stopping = True
        pid = getattr(proc, "pid", None)
        try:
            if os.name == "nt":
                proc.terminate()
            else:
                try:
                    os.killpg(os.getpgid(pid), signal.SIGTERM)
                except Exception:
                    proc.terminate()
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
        deadline = __import__("time").time() + timeout
        while __import__("time").time() < deadline:
            if proc.poll() is not None:
                break
            __import__("time").sleep(0.03)
        if proc.poll() is None:
            try:
                if os.name == "nt":
                    proc.kill()
                else:
                    try:
                        os.killpg(os.getpgid(pid), signal.SIGKILL)
                    except Exception:
                        proc.kill()
            except Exception:
                pass
        return True

    def wait(self, timeout=None):
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        return self.last_returncode
