"""Autonomous Project Builder: scaffold, verify, auto-fix and launch games/apps."""
from __future__ import annotations

import html
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import templates as T
from . import webtemplates as W
from .utils import (find_free_port, is_wsl, launch_detached, open_url, run_cmd, slugify,
                    to_windows_path, truncate, which_any, windows_temp_dir)

FIX_PROMPT = """You are the auto-fix engineer inside Chikki's Autonomous Project Builder.
A generated project failed verification. Return ONLY valid JSON:
{"explanation": "short reason", "files": {"relative/path.py": "FULL NEW FILE CONTENT"}}

Rules:
- Only include files that need changes, with their COMPLETE new contents.
- Relative paths inside the project only. No deletions or binary files.
- Keep the project's features, title and style; make the smallest fix that makes tests/build pass.
- Python stack: keep stdlib + pygame only, tests in tests/ must still pass.
- Web stacks: plain HTML/CSS/JS, relative asset paths, no build step.
- React stack: Vite + React, files under src/.

Stack: __STACK__
Project files: __FILES__
Current sources (truncated):
__SNIPPETS__

Failure output:
__ERROR__
"""

ALLOWED_PATCH_EXT = {".py", ".js", ".mjs", ".jsx", ".ts", ".tsx", ".html", ".css", ".json", ".md", ".txt"}
MAX_FIX_SNIPPET_BUDGET = 9000


class _QuietHTTPHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass


class BuilderEngine:
    """Scaffolds full projects from natural language, tests them and fixes failures."""

    def __init__(self, config, brain=None, memory=None, state=None, logger=None, control=None):
        self.config = config
        self.brain = brain
        self.memory = memory
        self.state = state
        self.log = logger
        self.control = control
        self.projects_dir = Path(config.projects_dir)
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self._build_lock = threading.RLock()

    # ----------------------------------------------------------- helpers
    @staticmethod
    def _err(error, data=None):
        return {"ok": False, "output": "", "error": str(error), "data": data or {}}

    def _log_msg(self, level: str, msg: str):
        if self.log is not None:
            try:
                getattr(self.log, level)("Builder: %s", msg)
            except Exception:
                pass

    def _task(self, title: str, lines: list, progress: float):
        if self.state is None:
            return
        try:
            self.state.set_mode("CODE")
            self.state.set_task(title=title, lines=lines, progress=progress, active=True)
        except Exception:
            pass

    def _task_line(self, line: str):
        if self.state is None:
            return
        try:
            self.state.add_task_line(line)
        except Exception:
            pass

    def _task_progress(self, progress: float):
        if self.state is None:
            return
        try:
            self.state.set_task(progress=progress)
        except Exception:
            pass

    def _task_finish(self, title: str, lines: list, ok: bool):
        if self.state is None:
            return
        try:
            self.state.finish_task(title=title, lines=lines)
            self.state.set_status("BUILD COMPLETE" if ok else "BUILD FAILED")
        except Exception:
            pass

    # --------------------------------------------------------- templates
    def _render_files(self, stack: str, variant: str | None, title: str, slug: str):
        esc = html.escape(title, quote=True)
        js_title = json.dumps(title, ensure_ascii=False)[1:-1].replace("'", "\\'")
        if stack == "python_pygame":
            variant = variant if variant in T.PY_VARIANTS else "shooter"
            spec = T.PY_VARIANTS[variant]
            sdoc = T.doc_title(title)
            files = {
                "main.py": T.PY_MAIN.replace("__TITLE__", sdoc),
                "game.py": spec["game"].replace("__TITLE__", sdoc),
                "tests/test_game.py": spec["test"],
                "requirements.txt": T.PY_REQUIREMENTS,
                "README.md": T.PY_README.replace("__TITLE__", title),
                ".gitignore": "__pycache__/\n*.pyc\n.venv/\n",
            }
            return files, {"features": list(spec["features"]), "variant": variant}
        if stack == "webgame":
            files = {
                "index.html": W.WEBGAME_HTML.replace("__TITLE__", esc),
                "style.css": W.WEBGAME_CSS,
                "game.js": W.WEBGAME_JS.replace("__TITLE__", js_title),
                "README.md": W.WEBGAME_README.replace("__TITLE__", title),
            }
            return files, {"features": ["canvas arcade shooter", "mouse/touch + keyboard controls",
                                         "enemy waves", "score, lives, pause and restart"],
                           "variant": "arcade"}
        if stack == "webgame_three":
            files = {
                "index.html": W.WEBTHREE_HTML.replace("__TITLE__", esc),
                "style.css": W.WEBTHREE_CSS,
                "main.js": W.WEBTHREE_JS.replace("__TITLE__", js_title),
                "README.md": W.WEBTHREE_README.replace("__TITLE__", title),
            }
            return files, {"features": ["three.js 3D scene", "pointer-controlled torus knot",
                                         "raycast cube collection", "score counter"],
                           "variant": "three"}
        if stack == "webapp":
            if variant == "landing":
                files = {
                    "index.html": W.LANDING_HTML.replace("__TITLE__", esc),
                    "style.css": W.LANDING_CSS,
                    "app.js": W.LANDING_JS.replace("__TITLE__", js_title),
                    "README.md": W.LANDING_README.replace("__TITLE__", title),
                }
                return files, {"features": ["responsive landing page", "sticky nav with mobile menu",
                                             "scroll reveal animations", "contact form (front-end)"],
                               "variant": "landing"}
            files = {
                "index.html": W.WEBAPP_HTML.replace("__TITLE__", esc),
                "style.css": W.WEBAPP_CSS,
                "app.js": W.WEBAPP_JS.replace("__TITLE__", js_title),
                "README.md": W.WEBAPP_README.replace("__TITLE__", title),
            }
            return files, {"features": ["offline-first task manager", "localStorage persistence",
                                         "filters and stats", "responsive neon UI"],
                           "variant": "todo"}
        if stack == "android_pwa":
            short = title if len(title) <= 12 else " ".join(title.split()[:2])
            html_text = W.WEBAPP_HTML.replace("__TITLE__", esc)
            html_text = html_text.replace(
                '<meta name="theme-color" content="#06101d">',
                '<meta name="theme-color" content="#06101d">\n'
                '<link rel="manifest" href="manifest.json">\n'
                '<link rel="icon" type="image/png" href="icons/icon-192.png">')
            html_text = html_text.replace(
                '<div class="meta" id="date"></div>',
                '<div class="meta" id="date"></div>\n  <button id="install-btn" style="display:none">INSTALL APP</button>')
            app_js = W.WEBAPP_JS.replace("__TITLE__", js_title) + W.PWA_INSTALL_JS
            manifest = json.loads(json.dumps(W.PWA_MANIFEST))
            manifest["name"] = title
            manifest["short_name"] = short
            manifest["description"] = f"{title} — offline-first app installable on Android, built by Chikki AI Assistant."
            files = {
                "index.html": html_text,
                "style.css": W.WEBAPP_CSS,
                "app.js": app_js,
                "manifest.json": json.dumps(manifest, indent=2, ensure_ascii=False),
                "sw.js": W.PWA_SW.replace("__TITLE__", T.strip_safe_title(title)),
                "icons/icon-192.png": T.make_icon_png(192),
                "icons/icon-512.png": T.make_icon_png(512),
                "README.md": W.PWA_README.replace("__TITLE__", title),
            }
            return files, {"features": ["installable Android PWA", "offline service worker cache",
                                         "app manifest + maskable icons", "offline-first task app"],
                           "variant": "pwa"}
        if stack == "react":
            package = json.loads(json.dumps(W.REACT_PACKAGE))
            package["name"] = slugify(slug, default="chikki-react-app").lower()
            files = {
                "package.json": json.dumps(package, indent=2) + "\n",
                "vite.config.js": W.REACT_VITE,
                "index.html": W.REACT_INDEX.replace("__TITLE__", esc),
                "src/main.jsx": W.REACT_MAIN,
                "src/App.jsx": W.REACT_APP.replace("__TITLE__", esc),
                "src/styles.css": W.REACT_CSS,
                "README.md": W.REACT_README.replace("__TITLE__", title),
                ".gitignore": "node_modules/\ndist/\n.vite/\n",
            }
            return files, {"features": ["React 18 + Vite", "localStorage task manager",
                                         "component state and filters", "relative production build"],
                           "variant": "react"}
        return {}, {}

    def _unique_dir(self, slug: str) -> Path:
        base = slug or "project"
        candidate = self.projects_dir / base
        index = 2
        while candidate.exists() and any(candidate.iterdir()):
            candidate = self.projects_dir / f"{base}-{index}"
            index += 1
        candidate.mkdir(parents=True, exist_ok=True)
        return candidate

    def _write_files(self, build_dir: Path, files: dict) -> list:
        written = []
        for rel in sorted(files):
            content = files[rel]
            target = build_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                target.write_bytes(content)
            else:
                target.write_text(str(content), encoding="utf-8")
            written.append(rel)
        return written

    # --------------------------------------------------------------- build
    def build(self, request: str, stack: str | None = None, title: str | None = None,
              launch: bool | None = None, install: bool | None = None, run_tests: bool = True,
              allow_llm: bool = True, max_fixes: int | None = None):
        request = str(request or "").strip()
        if not request:
            return self._err("Tell me what project to build, Boss.")
        parsed = T.parse_request(request, stack=stack, title=title)
        if not parsed.get("ok"):
            return self._err(parsed.get("error", "Could not parse the build request, Boss."))
        with self._build_lock:
            if launch is None:
                launch = bool(self.config.get("builder_auto_launch", True))
            if install is None:
                install = bool(self.config.get("builder_install_deps", True))
            if max_fixes is None:
                try:
                    max_fixes = int(self.config.get("builder_max_fixes", 2))
                except Exception:
                    max_fixes = 2
            max_fixes = max(0, int(max_fixes))

            resolved_stack = parsed["stack"]
            variant = parsed["variant"]
            resolved_title = parsed["title"]
            slug_base = parsed["slug_base"]
            stack_label = T.STACK_LABELS.get(resolved_stack, resolved_stack)
            build_dir = self._unique_dir(slug_base)
            slug = build_dir.name
            task_title = f"BUILD · {T.strip_safe_title(resolved_title).upper()}"

            self._task(task_title, ["Request parsed: " + truncate(request, 70),
                                    f"Stack: {stack_label} ({variant})",
                                    f"Workspace: {build_dir}"], 0.1)
            self._task_line("Scaffolding files")
            self._task_progress(0.2)

            files, meta = self._render_files(resolved_stack, variant, resolved_title, slug)
            if not files:
                self._task_finish(task_title, ["No templates available"], False)
                return self._err(f"No template available for stack '{resolved_stack}', Boss.")
            written = self._write_files(build_dir, files)
            self._task_line(f"Wrote {len(written)} files")
            self._task_progress(0.35)

            warnings = []
            if resolved_stack == "python_pygame":
                dep = self._ensure_pygame(install)
                if dep.get("attempted"):
                    self._task_line("Dependencies: " + dep["detail"])
                    if not dep["ok"]:
                        warnings.append("Dependency install: " + dep["detail"])
                elif dep.get("skipped"):
                    warnings.append(dep["detail"])

            self._task_line("Running verification")
            self._task_progress(0.5)
            tests = self._verify(build_dir, files, resolved_stack, variant, install, run_tests)
            attempts = 1
            fixes = []
            while (not tests["ok"] and allow_llm and len(fixes) < max_fixes
                   and self.brain is not None and not getattr(self.brain, "offline", True)):
                error_text = tests.get("errors") or "verification failed"
                self._task_line("Auto-fix attempt " + str(len(fixes) + 1))
                applied, explanation, info = self._llm_fix(build_dir, resolved_stack, files, error_text)
                if not applied:
                    break
                fixes.append({"attempt": len(fixes) + 1, "explanation": truncate(explanation or "patch applied", 200),
                              "patched": info.get("patched", [])})
                self._task_line("Patched: " + ", ".join(info.get("patched", []))[:48])
                attempts += 1
                tests = self._verify(build_dir, files, resolved_stack, variant, install, run_tests)
            self._task_progress(0.75)
            ok = bool(tests["ok"])
            checks = tests.get("checks", [])
            skipped = tests.get("skipped", [])
            passed_count = len([c for c in checks if c["ok"]])
            warnings.extend(skipped)

            launched = False
            launch_res = {}
            if ok and launch:
                self._task_line("Launching project")
                launch_res = self._launch(build_dir, resolved_stack, variant, files)
                launched = bool(launch_res.get("ok"))
                if not launched:
                    warnings.append("Launch: " + str(launch_res.get("detail") or "failed"))
                self._task_line("Launch: " + str(launch_res.get("detail") or "done")[:44])

            memory_id = None
            if self.memory is not None:
                try:
                    memory_id = self.memory.remember_project(
                        resolved_title, str(build_dir), resolved_stack, request,
                        features=meta.get("features", []), verified=ok)
                except Exception:
                    memory_id = None

            line = f"Stack: {stack_label}"
            summary_lines = [line, f"{len(written)} files · {passed_count}/{len(checks)} checks passed"]
            if fixes:
                summary_lines.append(f"Auto-fixes applied: {len(fixes)}")
            if skipped:
                summary_lines.append("Skipped: " + "; ".join(str(s) for s in skipped)[:60])
            summary_lines.append("Launched" if launched else ("Verified" if ok else "Verification failed"))
            self._task_finish(task_title, summary_lines, ok)
            self._task_progress(1.0)

            data = {
                "name": resolved_title, "title": resolved_title, "slug": slug, "stack": resolved_stack,
                "stack_label": stack_label, "variant": meta.get("variant", variant),
                "features": meta.get("features", []), "path": str(build_dir),
                "files": written, "file_count": len(written), "checks": checks, "skipped": skipped,
                "warnings": warnings, "fixes": fixes, "attempts": attempts, "verified": ok,
                "launched": launched, "launch": launch_res, "memory_id": memory_id,
                "install": bool(install), "run_tests": bool(run_tests),
            }
            if not ok:
                first_error = ""
                for check in checks:
                    if not check["ok"]:
                        first_error = f"{check['name']} failed: {truncate(str(check.get('detail') or ''), 160)}"
                        break
                if not first_error:
                    first_error = truncate(tests.get("errors") or "unknown verification error", 160)
                failure = (f"Boss, I generated '{resolved_title}' at {build_dir} but verification failed — "
                           f"{first_error}. The project files are saved so we can fix and rebuild.")
                self._log_msg("warning", failure)
                data["errors"] = tests.get("errors", "")
                return {"ok": False, "output": "", "error": failure, "data": data}

            verified_note = f"{passed_count}/{len(checks)} verification checks passed"
            if skipped:
                verified_note += f", {len(skipped)} skipped"
            fix_note = f" Auto-fixes applied: {len(fixes)}." if fixes else ""
            launch_note = ""
            if launched:
                launch_note = " " + str(launch_res.get("detail") or "Launched.")
            output = (f"Boss, '{resolved_title}' is ready. Stack: {stack_label}. "
                      f"{verified_note}. Saved at {build_dir} with {len(written)} files.{fix_note}{launch_note}")
            return {"ok": True, "output": output, "error": "", "data": data}

    # ------------------------------------------------------- python deps
    def _ensure_pygame(self, install: bool) -> dict:
        try:
            import importlib.util
            if importlib.util.find_spec("pygame") is not None:
                return {"ok": True, "attempted": False, "detail": "pygame already available"}
        except Exception:
            pass
        if not install or not bool(self.config.get("builder_install_deps", True)):
            return {"ok": False, "attempted": False, "skipped": True,
                    "detail": "pygame is not installed and dependency install is disabled"}
        res = run_cmd([sys.executable, "-m", "pip", "install", "--user", "--break-system-packages",
                       "pygame-ce"], timeout=180)
        if not res["ok"]:
            res = run_cmd([sys.executable, "-m", "pip", "install", "--user", "pygame-ce"], timeout=180)
        installed = False
        try:
            import importlib.util
            installed = importlib.util.find_spec("pygame") is not None
        except Exception:
            installed = False
        return {"ok": bool(installed), "attempted": True,
                "detail": "installed pygame-ce" if installed else truncate(res.get("output") or "pip install failed", 280)}

    # --------------------------------------------------------- node tools
    @staticmethod
    def _node_tools():
        node = which_any("node")
        if not node:
            for cand in ("/mnt/c/Program Files/nodejs/node.exe",
                         "/mnt/c/Program Files (x86)/nodejs/node.exe"):
                if Path(cand).exists():
                    node = cand
                    break
        npm = which_any("npm")
        if npm and npm.endswith(".cmd"):
            npm = None
        if node and node.endswith(".exe"):
            npm = None
        return node, npm

    # --------------------------------------------------------- validation
    def _static_checks(self, build_dir: Path, files: dict, stack: str) -> list:
        checks = []
        missing = []
        for rel, content in files.items():
            target = build_dir / rel
            if not target.is_file():
                missing.append(rel)
                continue
            if isinstance(content, bytes):
                if target.stat().st_size == 0:
                    missing.append(rel)
            elif not str(content).strip():
                missing.append(rel)
        checks.append({"name": "files present", "ok": not missing,
                       "detail": "" if not missing else "missing/empty: " + ", ".join(missing)})
        for rel, content in sorted(files.items()):
            if isinstance(content, bytes):
                if rel.endswith(".png"):
                    ok = content.startswith(b"\x89PNG\r\n\x1a\n") and len(content) > 50
                    checks.append({"name": f"png header {rel}", "ok": ok,
                                   "detail": "" if ok else "invalid PNG signature"})
                continue
            if rel.endswith(".json"):
                try:
                    parsed = json.loads(content)
                    detail = "" if isinstance(parsed, (dict, list)) else "JSON root must be object/array"
                    checks.append({"name": f"json valid {rel}", "ok": bool(detail == ""), "detail": detail})
                except Exception as exc:
                    checks.append({"name": f"json valid {rel}", "ok": False, "detail": str(exc)})
            elif rel.endswith(".html"):
                low = content.lower()
                ok = "<html" in low and "</html>" in low
                checks.append({"name": f"html valid {rel}", "ok": ok,
                               "detail": "" if ok else "missing <html> or </html>"})
        if stack == "python_pygame":
            checks.append({"name": "tests/test_game.py present", "ok": "tests/test_game.py" in files,
                           "detail": "" if "tests/test_game.py" in files else "game tests missing"})
        if stack == "react":
            pkg = files.get("package.json", "")
            try:
                parsed = json.loads(pkg) if isinstance(pkg, str) else {}
            except Exception:
                parsed = {}
            scripts = parsed.get("scripts", {}) if isinstance(parsed, dict) else {}
            deps = parsed.get("dependencies", {}) if isinstance(parsed, dict) else {}
            ok = "build" in scripts and "react" in deps and (build_dir / "src/App.jsx").is_file()
            checks.append({"name": "react project structure", "ok": ok,
                           "detail": "" if ok else "missing build script, react dependency or src/App.jsx"})
        if stack == "android_pwa":
            manifest = {}
            try:
                manifest = json.loads(files.get("manifest.json", "{}"))
            except Exception:
                manifest = {}
            icons = manifest.get("icons", []) if isinstance(manifest, dict) else []
            ok = bool(isinstance(icons, list) and len(icons) >= 2 and manifest.get("start_url")
                      and (build_dir / "sw.js").is_file())
            checks.append({"name": "pwa manifest + service worker", "ok": ok,
                           "detail": "" if ok else "manifest icons/start_url or sw.js missing"})
        return checks

    def _node_check_js(self, build_dir: Path, files: dict):
        node, _ = self._node_tools()
        if not node:
            return [], ["node --check skipped (node not found)"]
        checks = []
        is_win_node = node.lower().endswith(".exe")
        temp_dir = None
        if is_win_node:
            base = windows_temp_dir() if is_wsl() else tempfile.gettempdir()
            temp_dir = Path(base) / f"chikki_nodecheck_{os.getpid()}_{int(time.time() * 1000) % 100000}"
            try:
                temp_dir.mkdir(parents=True, exist_ok=True)
            except Exception:
                temp_dir = None
        try:
            for rel in sorted(files):
                if isinstance(files[rel], bytes) or not rel.endswith((".js", ".mjs")):
                    continue
                target = build_dir / rel
                cwd = str(build_dir)
                arg = str(target)
                temp_file = None
                if is_win_node:
                    if temp_dir is None:
                        continue
                    temp_file = temp_dir / (Path(rel).name if Path(rel).suffix in (".js", ".mjs") else Path(rel).name + ".js")
                    try:
                        temp_file.write_text(str(files[rel]), encoding="utf-8")
                    except Exception as exc:
                        checks.append({"name": f"node --check {rel}", "ok": False, "detail": str(exc)})
                        continue
                    arg = to_windows_path(temp_file) or str(temp_file)
                    cwd = None
                res = run_cmd([node, "--check", arg], cwd=cwd, timeout=20)
                checks.append({"name": f"node --check {rel}", "ok": res["ok"],
                               "detail": "" if res["ok"] else truncate(res.get("output", ""), 400)})
                if temp_file is not None:
                    try:
                        temp_file.unlink(missing_ok=True)
                    except Exception:
                        pass
        finally:
            if temp_dir is not None:
                try:
                    shutil.rmtree(temp_dir, ignore_errors=True)
                except Exception:
                    pass
        return checks, []

    def _serve_check(self, serve_dir: Path, paths: list) -> list:
        checks = []
        server = None
        try:
            handler = partial(_QuietHTTPHandler, directory=str(serve_dir))
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            port = int(server.server_address[1])
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            thread.start()
            for rel, kind in paths:
                url = f"http://127.0.0.1:{port}{rel}"
                name = f"http GET {rel}"
                try:
                    with urllib.request.urlopen(url, timeout=5) as resp:
                        status = getattr(resp, "status", 200)
                        raw = resp.read()
                    ok = status == 200 and len(raw) > 0
                    detail = ""
                    if kind == "json":
                        try:
                            parsed = json.loads(raw.decode("utf-8", "replace"))
                            ok = ok and isinstance(parsed, (dict, list))
                        except Exception as exc:
                            ok = False
                            detail = f"invalid JSON: {exc}"
                    elif kind == "html":
                        body = raw.decode("utf-8", "replace").lower()
                        ok = ok and "<html" in body and "</html>" in body
                        if not ok:
                            detail = f"status {status}, html incomplete"
                    if not ok and not detail:
                        detail = f"status {status}, body {len(raw)} bytes"
                    checks.append({"name": name, "ok": ok, "detail": detail})
                except Exception as exc:
                    checks.append({"name": name, "ok": False, "detail": str(exc)})
        except Exception as exc:
            checks.append({"name": "static http server", "ok": False, "detail": str(exc)})
        finally:
            if server is not None:
                try:
                    server.shutdown()
                except Exception:
                    pass
                try:
                    server.server_close()
                except Exception:
                    pass
        return checks

    def _verify(self, build_dir: Path, files: dict, stack: str, variant, install: bool,
                run_tests: bool) -> dict:
        checks = self._static_checks(build_dir, files, stack)
        skipped = []
        if stack == "python_pygame":
            res = run_cmd([sys.executable, "-m", "compileall", "-q", str(build_dir)],
                          cwd=str(build_dir), timeout=45)
            checks.append({"name": "python compileall", "ok": res["ok"],
                           "detail": "" if res["ok"] else truncate(res.get("output", ""), 500)})
            if run_tests:
                env = {"SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy",
                       "PYGAME_HIDE_SUPPORT_PROMPT": "1"}
                ut = run_cmd([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
                             cwd=str(build_dir), env=env, timeout=60)
                checks.append({"name": "game logic unit tests", "ok": ut["ok"],
                               "detail": "" if ut["ok"] else truncate(ut.get("output", ""), 900)})
                smoke_env = dict(env)
                smoke_env["CHIKKI_SMOKE_FRAMES"] = "3"
                smoke = run_cmd([sys.executable, "main.py"], cwd=str(build_dir), env=smoke_env, timeout=30)
                smoke_ok = bool(smoke["ok"] and "SMOKE_OK" in (smoke.get("out") or ""))
                checks.append({"name": "headless smoke run", "ok": smoke_ok,
                               "detail": "" if smoke_ok else truncate(smoke.get("output", ""), 700)})
            else:
                skipped.append("runtime tests disabled")
        elif stack == "react":
            node, npm = self._node_tools()
            if not run_tests:
                skipped.append("runtime tests disabled")
            elif not node or not npm:
                skipped.append("node/npm not found — npm install/build skipped, static checks only")
            elif not install:
                skipped.append("dependency install disabled — npm install/build skipped")
            else:
                inst = run_cmd([npm, "install", "--no-audit", "--no-fund"], cwd=str(build_dir),
                               timeout=240, env={"CI": "1"})
                checks.append({"name": "npm install", "ok": inst["ok"],
                               "detail": "" if inst["ok"] else truncate(inst.get("output", ""), 700)})
                if inst["ok"]:
                    build = run_cmd([npm, "run", "build"], cwd=str(build_dir), timeout=180,
                                    env={"CI": "1"})
                    dist_ok = (build_dir / "dist" / "index.html").is_file()
                    ok = bool(build["ok"] and dist_ok)
                    checks.append({"name": "vite production build", "ok": ok,
                                   "detail": "" if ok else truncate(build.get("output", "") or "dist/index.html missing", 800)})
        else:
            web_paths = [("/", "html")]
            if isinstance(files.get("style.css"), str):
                web_paths.append(("/style.css", "raw"))
            for js_name in ("app.js", "game.js", "main.js"):
                if isinstance(files.get(js_name), str):
                    web_paths.append(("/" + js_name, "raw"))
            if stack == "android_pwa":
                web_paths.extend([("/manifest.json", "json"), ("/sw.js", "raw"),
                                  ("/icons/icon-192.png", "raw"), ("/icons/icon-512.png", "raw")])
            checks.extend(self._serve_check(build_dir, web_paths))
            if run_tests:
                js_checks, js_skipped = self._node_check_js(build_dir, files)
                checks.extend(js_checks)
                skipped.extend(js_skipped)
            else:
                skipped.append("runtime tests disabled")
        failed = [c for c in checks if not c["ok"]]
        errors = "\n".join(f"{c['name']}: {c.get('detail') or 'failed'}" for c in failed)
        return {"ok": not failed, "checks": checks, "skipped": skipped, "errors": truncate(errors, 4000)}

    # ------------------------------------------------------------ AI fixes
    def _llm_fix(self, build_dir: Path, stack: str, files: dict, error_text: str):
        brain = self.brain
        if brain is None or getattr(brain, "offline", True):
            return False, "", {}
        listing = ", ".join(sorted(files))
        snippets = []
        budget = MAX_FIX_SNIPPET_BUDGET
        for rel in sorted(files):
            content = files[rel]
            if isinstance(content, bytes):
                continue
            if not rel.endswith((".py", ".js", ".jsx", ".html", ".json", ".css")):
                continue
            if budget <= 0:
                break
            text = str(content)[: min(3000, budget)]
            snippets.append(f"--- {rel} ---\n{text}")
            budget -= len(text)
        prompt = (FIX_PROMPT.replace("__STACK__", stack)
                  .replace("__FILES__", listing)
                  .replace("__SNIPPETS__", "\n".join(snippets))
                  .replace("__ERROR__", truncate(error_text, 2500)))
        try:
            data = brain.ask_json(prompt, temperature=0.1, max_tokens=2600)
        except Exception as exc:
            self._log_msg("debug", f"LLM fix call failed: {exc}")
            return False, "", {"error": str(exc)}
        if not isinstance(data, dict):
            return False, "", {"error": "LLM returned no JSON"}
        patches = data.get("files")
        if patches is None:
            patches = data.get("patches")
        if isinstance(patches, list):
            converted = {}
            for item in patches:
                if isinstance(item, dict) and item.get("path") and isinstance(item.get("content"), str):
                    converted[str(item["path"])] = item["content"]
            patches = converted
        if not isinstance(patches, dict) or not patches:
            return False, str(data.get("explanation") or ""), {"patched": [], "rejected": [], "error": "no files in fix"}
        applied = []
        rejected = []
        root = build_dir.resolve()
        for rel, content in patches.items():
            if not isinstance(rel, str) or not isinstance(content, str):
                rejected.append(str(rel))
                continue
            rel_path = Path(rel.strip().replace("\\", "/"))
            if rel_path.is_absolute() or any(part in ("", "..") for part in rel_path.parts):
                rejected.append(rel)
                continue
            if rel_path.suffix.lower() not in ALLOWED_PATCH_EXT:
                rejected.append(rel)
                continue
            target = (build_dir / rel_path).resolve()
            try:
                target.relative_to(root)
            except ValueError:
                rejected.append(rel)
                continue
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                files[str(rel_path)] = content
                applied.append(str(rel_path))
            except Exception:
                rejected.append(rel)
        if not applied:
            return False, str(data.get("explanation") or ""), {"patched": [], "rejected": rejected}
        return True, str(data.get("explanation") or ""), {"patched": applied, "rejected": rejected}

    # ------------------------------------------------------------- launch
    def _launch(self, build_dir: Path, stack: str, variant, files: dict):
        if stack == "python_pygame":
            pid = launch_detached([sys.executable, "main.py"], cwd=str(build_dir))
            return {"ok": bool(pid), "method": "python", "pid": pid,
                    "detail": "Game process started, Boss." if pid else "Could not start game process."}
        serve_dir = build_dir
        if stack == "react":
            dist = build_dir / "dist"
            if (dist / "index.html").is_file():
                serve_dir = dist
            else:
                return {"ok": False, "method": "none",
                        "detail": "React build output is missing — run npm install && npm run build in the project folder."}
        port = find_free_port()
        pid = launch_detached([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
                              cwd=str(serve_dir))
        if not pid:
            return {"ok": False, "method": "http", "detail": "Could not start the local web server."}
        url = f"http://127.0.0.1:{port}/"
        opened = open_url(url)
        return {"ok": True, "method": "http-server", "pid": pid, "url": url, "opened": bool(opened),
                "detail": f"Serving {serve_dir.name} at {url}"}

    # ------------------------------------------------------------ workspace
    def setup_workspace(self, project_path: str | None = None, open_tools: bool = True):
        """Prepare a coding workspace: VS Code, terminal, folder and focus music."""
        path = Path(project_path).expanduser() if project_path else self.projects_dir
        try:
            path = path.resolve()
        except Exception:
            pass
        if not path.exists():
            return self._err(f"Project folder not found, Boss: {path}")
        actions = []
        warnings = []
        if open_tools:
            if self.control is not None:
                try:
                    res = self.control.open_folder(str(path))
                    ok = bool(res.get("ok")) if isinstance(res, dict) else bool(res)
                    actions.append({"tool": "folder", "ok": ok,
                                    "detail": truncate(str(res.get("output") or res.get("error") or ""), 120) if isinstance(res, dict) else ""})
                except Exception as exc:
                    warnings.append(f"folder open failed: {exc}")
                try:
                    res = self.control.focus_music(True)
                    ok = bool(res.get("ok")) if isinstance(res, dict) else bool(res)
                    actions.append({"tool": "focus_music", "ok": ok,
                                    "detail": truncate(str(res.get("output") or res.get("error") or ""), 120) if isinstance(res, dict) else ""})
                except Exception as exc:
                    warnings.append(f"focus music failed: {exc}")
            code = which_any("code")
            if code:
                pid = launch_detached([code, str(path)], cwd=str(path))
                actions.append({"tool": "vscode", "ok": bool(pid), "detail": code})
                if not pid:
                    warnings.append("VS Code launcher failed.")
            else:
                actions.append({"tool": "vscode", "ok": False, "detail": "VS Code CLI 'code' not found"})
                warnings.append("VS Code CLI 'code' not found — open the folder manually.")
            terminal_ok = False
            if is_wsl():
                cmd_exe = which_any(["cmd.exe", "/mnt/c/Windows/System32/cmd.exe"])
                if cmd_exe:
                    win = to_windows_path(path) or str(path)
                    pid = launch_detached([cmd_exe, "/c", "start", "", "cmd.exe", "/K", f"cd /d {win}"],
                                          cwd=str(path))
                    terminal_ok = bool(pid)
                    actions.append({"tool": "terminal", "ok": terminal_ok, "detail": "Windows cmd at " + win})
            if not terminal_ok and not is_wsl():
                for term in ("x-terminal-emulator", "gnome-terminal", "konsole", "xterm"):
                    exe = which_any(term)
                    if not exe:
                        continue
                    args = [exe]
                    if term == "gnome-terminal":
                        args += ["--working-directory", str(path)]
                    pid = launch_detached(args, cwd=str(path))
                    terminal_ok = bool(pid)
                    actions.append({"tool": "terminal", "ok": terminal_ok, "detail": exe})
                    if terminal_ok:
                        break
            if not terminal_ok:
                warnings.append("Could not launch a terminal — open one manually in the project folder.")
        else:
            warnings.append("Tool launch skipped (open_tools=False).")
        return {"ok": True, "error": "",
                "output": f"Workspace ready at {path}, Boss.",
                "data": {"path": str(path), "actions": actions, "warnings": warnings}}

    # --------------------------------------------------------- convenience
    def build_game(self, request: str, **kwargs):
        kwargs.setdefault("stack", "python_pygame")
        return self.build(request, **kwargs)

    def build_webapp(self, request: str, **kwargs):
        kwargs.setdefault("stack", "webapp")
        return self.build(request, **kwargs)

    def build_android_app(self, request: str, **kwargs):
        kwargs.setdefault("stack", "android_pwa")
        return self.build(request, **kwargs)
