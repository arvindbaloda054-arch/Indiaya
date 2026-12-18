import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import pygame

from chikki.studio import theme as T
from chikki.studio.app import StudioApp
from chikki.studio.editor import TextBuffer, highlight_line
from chikki.studio.outline import extract_outline
from chikki.studio.runner import ProcessRunner, detect_build_command, detect_run_target


class TextBufferTests(unittest.TestCase):
    def test_insert_newline_and_cursor(self):
        buf = TextBuffer(text="abc\ndef")
        buf.set_cursor(0, 1)
        buf.insert("XYZ")
        self.assertEqual(buf.lines[0], "aXYZbc")
        self.assertEqual(buf.cursor_pos(), (0, 4))
        buf.insert("\nQ")
        self.assertEqual(buf.lines, ["aXYZ", "Qbc", "def"])
        self.assertEqual(buf.cursor_pos(), (1, 1))
        self.assertTrue(buf.dirty)

    def test_backspace_delete_and_merge(self):
        buf = TextBuffer(text="one\ntwo")
        buf.set_cursor(1, 0)
        buf.backspace()
        self.assertEqual(buf.lines, ["onetwo"])
        self.assertEqual(buf.cursor_pos(), (0, 3))
        buf.delete()
        self.assertEqual(buf.lines, ["onewo"])
        buf.set_cursor(0, 0)
        buf.backspace()
        self.assertEqual(buf.lines, ["onewo"])

    def test_selection_copy_cut(self):
        buf = TextBuffer(text="hello\nworld")
        buf.set_cursor(0, 1)
        buf.set_cursor(1, 3, extend=True)
        self.assertTrue(buf.has_selection())
        self.assertEqual(buf.selected_text(), "ello\nwor")
        buf.insert("X")
        self.assertEqual(buf.lines, ["hXld"])
        self.assertFalse(buf.has_selection())

    def test_select_all_and_delete_selection(self):
        buf = TextBuffer(text="a\nb\nc")
        buf.select_all()
        self.assertEqual(buf.selected_text(), "a\nb\nc")
        self.assertTrue(buf.delete_selection())
        self.assertEqual(buf.lines, [""])

    def test_undo_redo_and_save(self):
        tmp = tempfile.mkdtemp(prefix="studio_buf_")
        path = Path(tmp) / "sub" / "file.py"
        buf = TextBuffer(path=path, text="x = 1\n")
        buf.set_cursor(0, 0)
        buf.insert("# top\n")
        self.assertEqual(buf.lines[0], "# top")
        self.assertTrue(buf.undo())
        self.assertEqual(buf.lines[0], "x = 1")
        self.assertTrue(buf.redo())
        buf.save()
        self.assertTrue(path.is_file())
        self.assertFalse(buf.dirty)
        loaded = TextBuffer.from_file(path)
        self.assertEqual(loaded.text(), buf.text())

    def test_smart_indent(self):
        buf = TextBuffer(path="a.py", text="def f():\n    pass")
        buf.set_cursor(0, len(buf.lines[0]))
        buf.newline()
        self.assertEqual(buf.lines[1], "    ")
        buf.insert("return 1")
        self.assertEqual(buf.lines[1], "    return 1")

    def test_highlight_spans_cover_line(self):
        line = 'def hi(x):  # note "s"'
        spans = highlight_line(line, "python")
        self.assertEqual("".join(text for text, _color in spans), line)
        colors = {text.strip(): color for text, color in spans if text.strip()}
        self.assertEqual(colors.get("def"), T.KEYWORD)
        self.assertEqual(colors.get('# note "s"'), T.COMMENT)
        json_spans = highlight_line('{"a": "b"}', "json")
        self.assertEqual("".join(text for text, _c in json_spans), '{"a": "b"}')
        self.assertIn(('"a"', T.CYAN), json_spans)
        self.assertIn(('"b"', T.STRING), json_spans)


class OutlineTests(unittest.TestCase):
    def test_python_outline(self):
        text = "class A:\n    def method(self):\n        pass\n\ndef top():\n    pass\n"
        items = extract_outline(text, "python")
        self.assertEqual([i["name"] for i in items], ["A", "method", "top"])
        self.assertEqual([i["kind"] for i in items], ["class", "method", "function"])
        self.assertEqual([i["line"] for i in items], [0, 1, 4])

    def test_javascript_markdown_json_outline(self):
        js = "export function go() {}\nconst hi = () => 1;\nclass Box {}\n"
        names = [i["name"] for i in extract_outline(js, "javascript")]
        self.assertEqual(names, ["go", "hi", "Box"])
        md = "# Title\n## Sub\n"
        self.assertEqual([i["name"] for i in extract_outline(md, "markdown")], ["Title", "Sub"])
        jsn = '{\n  "a": [1],\n  "b": {"c": 2}\n}\n'
        items = extract_outline(jsn, "json")
        self.assertEqual([i["name"] for i in items], ["a", "b"])
        self.assertEqual(items[0]["kind"], "class")


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="studio_runner_"))
        (self.root / "main.py").write_text("print('hi')\n", encoding="utf-8")
        (self.root / "util.py").write_text("def f():\n    return 1\n", encoding="utf-8")
        (self.root / "index.html").write_text("<h1>hi</h1>\n", encoding="utf-8")

    def test_detect_targets(self):
        target = detect_run_target(self.root)
        self.assertTrue(target["ok"], target)
        self.assertIn("main.py", target["command"])
        active = detect_run_target(self.root, self.root / "util.py")
        self.assertTrue(active["ok"])
        self.assertTrue(any("util.py" in str(part) for part in active["command"]))
        html = detect_run_target(self.root, self.root / "index.html")
        self.assertTrue(html["ok"])
        self.assertTrue(html["url"].startswith("http://127.0.0.1:"))
        build = detect_build_command(self.root, self.root / "main.py")
        self.assertTrue(build["ok"])
        self.assertIn("py_compile", build["label"])

    def test_process_runner_streams_and_exits(self):
        lines, done = [], []
        runner = ProcessRunner(on_line=lambda line, kind: lines.append((line, kind)),
                               on_done=lambda rc, label: done.append(rc))
        code = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"
        self.assertTrue(runner.start([sys.executable, "-u", "-c", code]))
        self.assertEqual(runner.wait(timeout=5), 3)
        self.assertTrue(any("out" in line for line, _k in lines))
        self.assertTrue(any("err" in line for line, _k in lines))
        self.assertEqual(done, [3])

    def test_process_runner_stop(self):
        runner = ProcessRunner()
        self.assertTrue(runner.start([sys.executable, "-u", "-c", "import time; time.sleep(5)"]))
        self.assertTrue(runner.running)
        self.assertTrue(runner.stop(timeout=2))
        runner.wait(timeout=5)
        self.assertFalse(runner.running)


class StudioAppTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="studio_app_"))
        (self.root / "main.py").write_text("print('studio-main')\n", encoding="utf-8")
        (self.root / "util.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        (self.root / "bad.py").write_text("def broken(:\n", encoding="utf-8")
        (self.root / "bad.json").write_text('{"a": 1,}\n', encoding="utf-8")
        self.app = StudioApp(project_dir=self.root, enable_ai=True, size=(1200, 780), smoke=True)

    def tearDown(self):
        self.app.close()

    def test_open_edit_undo_save(self):
        app = self.app
        self.assertTrue(app.open_file(self.root / "main.py"))
        self.assertEqual(len(app.tabs), 1)
        buf = app._active_buffer()
        buf.set_cursor(0, 0)
        app.focus = "editor"
        app.handle_text("# note")
        self.assertTrue(buf.lines[0].startswith("# note"))
        self.assertTrue(buf.dirty)
        app.trigger("undo")
        self.assertFalse(buf.lines[0].startswith("# note"))
        app.trigger("redo")
        self.assertTrue(buf.lines[0].startswith("# note"))
        buf.set_cursor(0, 0)
        buf.insert("# saved\n")
        self.assertTrue(app.save_active())
        self.assertFalse(buf.dirty)
        self.assertIn("# saved", (self.root / "main.py").read_text())

    def test_problems_update_and_clear(self):
        app = self.app
        app.open_file(self.root / "bad.py")
        self.assertTrue(app.problems)
        bad_path = str((self.root / "bad.py").resolve())
        self.assertTrue(any(p["path"] == bad_path for p in app.problems))
        buf = app._active_buffer()
        buf.lines = ["def fine():", "    return 1"]
        buf.dirty = True
        app._check_buffer(buf)
        self.assertFalse(any(p["path"] == bad_path for p in app.problems))
        app.open_file(self.root / "bad.json")
        self.assertTrue(any(p["path"] == str((self.root / "bad.json").resolve()) for p in app.problems))

    def test_welcome_click_and_new_file_dialog(self):
        app = self.app
        editor = app.layout["editor"]
        welcome = app._welcome_layout(editor)
        open_btn = next(b for b in welcome["buttons"] if b["key"] == "open_folder")
        app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=open_btn["rect"].center, button=1))
        self.assertIsNotNone(app.modal)
        self.assertEqual(app.modal["title"], "Open Folder")
        self.assertTrue(app.submit_modal(str(self.root)))
        self.assertIsNone(app.modal)
        app.trigger("new_file")
        self.assertEqual(app.modal["title"], "New File")
        app.handle_text("src/new.py")
        self.assertTrue(app.submit_modal())
        self.assertTrue((self.root / "src" / "new.py").exists())
        self.assertEqual(app._active_buffer().path, (self.root / "src" / "new.py").resolve())

    def test_menu_click_opens_dialog(self):
        app = self.app
        app.menu_open = "File"
        app._render()
        menu = app._open_menu_layout()
        item = next(i for i in menu["items"] if i is not None and i[0] == "New File...")
        app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=item[3].center, button=1))
        self.assertIsNone(app.menu_open)
        self.assertEqual(app.modal["title"], "New File")
        app._close_modal()

    def test_run_project_and_terminal(self):
        app = self.app
        self.assertTrue(app.open_file(self.root / "main.py"))
        self.assertTrue(app.run_project())
        self.assertTrue(app.wait_for_process(5))
        self.assertTrue(any("studio-main" in line for line, _kind in app.run_lines))
        app._run_terminal_command("echo hello-term")
        self.assertTrue(app.wait_for_process(5))
        self.assertTrue(any("hello-term" in line for line, _kind in app.terminal_lines))

    def test_ai_sync_with_fake_core(self):
        calls = []

        class FakeCore:
            def handle_command(self, text, source="hud", speak=None):
                calls.append((text, source, speak))
                return {"ok": True, "reply": f"fake reply: {text}"}

            def stop(self):
                calls.append(("stop", None, None))

        app = self.app
        app.core = FakeCore()
        app.ai_async = False
        app.focus = "ai_input"
        app.handle_text("explain this")
        self.assertTrue(app.send_ai())
        self.assertEqual(calls[0], ("explain this", "studio", False))
        self.assertEqual(app.ai_messages[-1], {"role": "assistant", "text": "fake reply: explain this"})
        self.assertEqual(app.ai_input, "")

    def test_ai_async_queue(self):
        class FakeCore:
            def handle_command(self, text, source="hud", speak=None):
                return {"ok": True, "reply": "async: " + text}

            def stop(self):
                pass

        app = self.app
        app.core = FakeCore()
        app.ai_async = True
        self.assertTrue(app.send_ai("hello"))
        deadline = time.time() + 3
        while app.ai_busy and time.time() < deadline:
            app.update()
            time.sleep(0.01)
        self.assertFalse(app.ai_busy)
        self.assertEqual(app.ai_messages[-1]["text"], "async: hello")

    def test_close_dirty_tab_prompt(self):
        app = self.app
        app.open_file(self.root / "util.py")
        app._active_buffer().insert("x = 1\n")
        app.close_tab()
        self.assertIsNotNone(app.modal)
        self.assertEqual(app.modal["title"], "Unsaved Changes")
        app._modal_button("discard")
        self.assertIsNone(app.modal)
        self.assertEqual(app.tabs, [])

    def test_headless_frame_and_screenshot(self):
        app = self.app
        app.open_file(self.root / "util.py")
        shot = self.root / "shot.png"
        stats = app.run(max_frames=1, screenshot_path=shot)
        self.assertEqual(stats["frames"], 1)
        self.assertTrue(shot.is_file())
        self.assertGreater(shot.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
