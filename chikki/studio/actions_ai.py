"""AI chat, terminal, process runner and build/run actions for Chikki Studio."""
from __future__ import annotations

import os
import threading
from pathlib import Path

from .runner import detect_build_command, detect_run_target


class AIActionsMixin:
    # ----------------------------------------------------------------- process
    def _append_log(self, channel, text, kind="output"):
        lines = self.terminal_lines if channel == "terminal" else self.run_lines
        lines.append((str(text), kind))
        if len(lines) > 3000:
            del lines[:-3000]
        if self.log_scroll.get(channel, 0) > 0:
            self.log_scroll[channel] += 1
        else:
            self.log_scroll[channel] = 0

    def _on_proc_line(self, line, kind="output"):
        try:
            self._append_log(self._proc_channel, line, kind)
        except Exception:
            pass

    def _on_proc_done(self, rc, label=""):
        try:
            channel = self._proc_channel
            if rc is None:
                rc = -1
            if rc == 0:
                self._append_log(channel, "[process finished successfully]", "ok")
                self._pending_status = ("Run finished successfully, Boss." if channel == "run"
                                        else "Command finished, Boss.")
            else:
                self._append_log(channel, f"[process exited with code {rc}]", "error")
                self._pending_status = (f"Process exited with code {rc}, Boss." if channel == "run"
                                        else "Command failed, Boss.")
        except Exception:
            pass

    def stop_process(self):
        if not self.runner.running:
            self.set_status("Nothing is running, Boss.")
            return False
        channel = self._proc_channel
        self._append_log(channel, "Stopping process...", "info")
        try:
            self.runner.stop()
        except Exception:
            pass
        self.set_status("Process stopped, Boss.")
        return True

    def _save_dirty_or_status(self):
        try:
            self._save_dirty_silently()
        except Exception:
            pass

    def run_project(self, active=False):
        self.bottom_visible = True
        self.bottom_tab = "run"
        self.log_scroll["run"] = 0
        if self.runner.running:
            self._append_log("run", "A process is already running. Stop it first, Boss.", "error")
            self.set_status("A process is already running, Boss.")
            return False
        active_path = None
        if active:
            buf = self._active_buffer()
            if buf is None or buf.path is None:
                self.run_lines = [("No active file to run, Boss.", "error")]
                self.set_status("No active file to run, Boss.")
                return False
            active_path = buf.path
            self._save_dirty_or_status()
        else:
            self._save_dirty_or_status()
        target = detect_run_target(self.project_dir, active_path if active else None)
        if not target.get("ok"):
            self.run_lines = [("Run failed: " + target.get("error", "No runnable target found, Boss."), "error")]
            self.set_status("Cannot run: no target found, Boss.")
            return False
        self.run_lines = []
        self.last_run_target = target
        cmd = [str(c) for c in target.get("command", [])]
        self._append_log("run", f"$ {' '.join(cmd)}  (cwd: {target.get('cwd', '')})", "cmd")
        if target.get("url"):
            self._append_log("run", f"Serving at {target['url']}  (keep this running, open it in your browser)", "info")
        self._proc_channel = "run"
        ok = self.runner.start(cmd, cwd=target.get("cwd"), label=target.get("label", ""))
        if not ok:
            self.set_status("Could not start process, Boss.")
            return False
        self._prep_ai_paths(active_path)
        self.set_status(f"Running: {target.get('label', 'project')}")
        return True

    def build_project(self):
        self.bottom_visible = True
        self.bottom_tab = "run"
        self.log_scroll["run"] = 0
        if self.runner.running:
            self._append_log("run", "A process is already running. Stop it first, Boss.", "error")
            self.set_status("A process is already running, Boss.")
            return False
        self._save_dirty_or_status()
        buf = self._active_buffer()
        active_path = buf.path if buf is not None else None
        target = detect_build_command(self.project_dir, active_path)
        if not target.get("ok"):
            self.run_lines = [("Build failed: " + target.get("error", "No build target found, Boss."), "error")]
            self.set_status("Cannot build: no target found, Boss.")
            return False
        self.run_lines = []
        self.last_run_target = target
        cmd = [str(c) for c in target.get("command", [])]
        self._append_log("run", f"$ {' '.join(cmd)}  (cwd: {target.get('cwd', '')})", "cmd")
        self._proc_channel = "run"
        ok = self.runner.start(cmd, cwd=target.get("cwd"), label=target.get("label", ""))
        if not ok:
            self.set_status("Could not start build, Boss.")
            return False
        self.set_status(f"Building: {target.get('label', 'project')}")
        return True

    def _prep_ai_paths(self, active_path=None):
        """Reserved hook for run targets; kept so external code can rely on it."""

    def wait_for_process(self, timeout=5.0):
        self.runner.wait(timeout=timeout)
        self.update()
        return not self.runner.running

    # ---------------------------------------------------------------- terminal
    def _run_terminal_command(self, cmd):
        self.term_input = ""
        self.term_select_all = False
        self.bottom_visible = True
        self.bottom_tab = "terminal"
        self.focus = "term_input"
        if not cmd or not cmd.strip():
            return
        cmd = cmd.strip()
        if self.runner.running:
            self._append_log("terminal", "A process is already running. Stop it first (Ctrl+F2), Boss.", "error")
            self.set_status("A process is already running, Boss.")
            return
        if cmd in ("clear", "cls"):
            self.terminal_lines = []
            self.log_scroll["terminal"] = 0
            return
        if cmd == "cd" or cmd.startswith("cd "):
            rest = cmd[2:].strip().strip('"').strip("'")
            target = Path(rest).expanduser() if rest else Path.home()
            if not target.is_absolute():
                target = Path(self.term_cwd or self.project_dir) / target
            if target.is_dir():
                self.term_cwd = str(target.resolve())
                self._append_log("terminal", f"cwd: {self.term_cwd}", "info")
            else:
                self._append_log("terminal", f"cd: no such directory: {rest}", "error")
            return
        cwd = self.term_cwd or str(self.project_dir)
        if not Path(cwd).is_dir():
            cwd = str(self.project_dir)
        self._append_log("terminal", f"$ {cmd}", "cmd")
        if os.name == "nt":
            argv = ["cmd", "/c", cmd]
        else:
            argv = ["bash", "-lc", cmd]
        self._proc_channel = "terminal"
        ok = self.runner.start(argv, cwd=cwd)
        if not ok:
            self.set_status("Could not start terminal command, Boss.")
        else:
            self.set_status("Terminal command started")

    def _clear_active_bottom(self):
        tab = self.bottom_tab
        if tab == "terminal":
            self.terminal_lines = []
        elif tab == "run":
            self.run_lines = []
        else:
            self.problems = []
        self.log_scroll[tab] = 0
        self.set_status(f"Cleared {tab}")

    # --------------------------------------------------------------------- AI
    def _create_core(self):
        from ..audio import AudioEngine
        from ..config import Config
        from ..core import ChikkiCore
        config = Config()
        audio = AudioEngine(config, force_backend="silent")
        return ChikkiCore(config=config, audio_engine=audio, start_background=False)

    def _ai_call(self, text):
        core = self.core
        if core is None:
            core = self._create_core()
            self.core = core
        result = core.handle_command(text, source="studio", speak=False)
        if isinstance(result, dict):
            reply = (result.get("reply") or result.get("response") or result.get("output")
                     or result.get("text") or "")
            if not reply and not result.get("ok", True):
                reply = result.get("error", "")
        else:
            reply = str(result or "")
        return (str(reply).strip() or "Done, Boss.")

    def _start_ai_worker(self, text):
        def worker():
            try:
                reply = self._ai_call(text)
                self._ai_queue.put(("reply", reply))
            except Exception as exc:
                self._ai_queue.put(("error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def send_ai(self, text=None):
        if not self.enable_ai:
            self._add_ai_message("system", "AI panel is disabled (--no-ai).")
            return False
        if text is None:
            text = self.ai_input.strip()
            if not text:
                self.set_status("Type a question for Chikki first, Boss.")
                return False
            self.ai_input = ""
            self.ai_select_all = False
        else:
            text = str(text).strip()
            if not text:
                return False
        if self.ai_busy:
            self.set_status("Chikki is still thinking, Boss.")
            return False
        self._add_ai_message("user", text)
        self.ai_busy = True
        self.chat_follow = True
        self.core_error = None
        self.set_status("Chikki is thinking...")
        if self.ai_async:
            self._start_ai_worker(text)
            return True
        try:
            reply = self._ai_call(text)
            self.ai_busy = False
            self._add_ai_message("assistant", reply)
            self.set_status("Chikki replied")
        except Exception as exc:
            self.ai_busy = False
            self.core_error = str(exc)
            self._add_ai_message("system", f"Chikki AI error: {exc}")
            self.set_status("Chikki AI failed, Boss.")
        return True

    def _poll_ai(self):
        while True:
            try:
                kind, payload = self._ai_queue.get_nowait()
            except Exception:
                break
            if kind == "reply":
                self.ai_busy = False
                self._add_ai_message("assistant", payload)
                self.set_status("Chikki replied")
            elif kind == "error":
                self.ai_busy = False
                self.core_error = str(payload)
                self._add_ai_message("system", f"Chikki AI error: {payload}")
                self.set_status("Chikki AI failed, Boss.")

    def update(self):
        self._poll_ai()
        if self._pending_status:
            msg = self._pending_status
            self._pending_status = None
            self.set_status(msg)

    # ------------------------------------------------------------------ close
    def close(self):
        self.running = False
        try:
            if self.runner.running:
                self.runner.stop()
        except Exception:
            pass
        core = self.core
        self.core = None
        if core is not None:
            try:
                core.stop()
            except Exception:
                pass
        self.ai_busy = False
