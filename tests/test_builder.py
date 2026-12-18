import json
import tempfile
import unittest
from pathlib import Path

from chikki.audio import AudioEngine
from chikki.brain import Brain
from chikki.builder import BuilderEngine
from chikki.templates import parse_request
from tests.helpers import FakeHttp, chat_response, make_config, online_brain_config


class BuilderTests(unittest.TestCase):
    def setUp(self):
        self.cfg = make_config()
        self.b = BuilderEngine(self.cfg)

    def test_parse_request_stack_detection(self):
        self.assertEqual(parse_request("make me a snake game")["stack"], "python_pygame")
        self.assertEqual(parse_request("make me a snake game")["variant"], "snake")
        self.assertEqual(parse_request("build a 3d web game with three")["stack"], "webgame_three")
        self.assertEqual(parse_request("create an android pwa app for tasks")["stack"], "android_pwa")
        self.assertEqual(parse_request("build a react todo app")["stack"], "react")
        self.assertEqual(parse_request("create a landing page for my portfolio")["variant"], "landing")
        self.assertFalse(parse_request("x", stack="unknown")["ok"])

    def test_build_python_snake_game(self):
        res = self.b.build("make me a snake game", launch=False, install=False, run_tests=True)
        self.assertTrue(res["ok"], res.get("error"))
        data = res["data"]
        self.assertEqual(data["stack"], "python_pygame")
        self.assertEqual(data["variant"], "snake")
        self.assertTrue(data["verified"])
        self.assertFalse(data["launched"])
        root = Path(data["path"])
        for rel in ("main.py", "game.py", "tests/test_game.py", "requirements.txt", "README.md", ".gitignore"):
            self.assertTrue((root / rel).is_file(), rel)
        names = [c["name"] for c in data["checks"]]
        self.assertTrue(any("unittest" in n or "tests" in n for n in names), names)
        self.assertTrue(all(c["ok"] for c in data["checks"]), [c for c in data["checks"] if not c["ok"]])
        self.assertIn("Snake", data["title"])

    def test_build_unique_dirs(self):
        res1 = self.b.build("make a pong game", launch=False, install=False)
        res2 = self.b.build("make a pong game", launch=False, install=False)
        self.assertTrue(res1["ok"], res1.get("error"))
        self.assertTrue(res2["ok"], res2.get("error"))
        self.assertNotEqual(res1["data"]["path"], res2["data"]["path"])
        self.assertTrue(res2["data"]["path"].endswith("-2"))

    def test_build_webapp_todo(self):
        res = self.b.build("make me a to-do web app", launch=False, run_tests=True)
        self.assertTrue(res["ok"], res.get("error"))
        data = res["data"]
        self.assertEqual(data["stack"], "webapp")
        self.assertEqual(data["variant"], "todo")
        root = Path(data["path"])
        self.assertTrue((root / "index.html").is_file())
        self.assertTrue((root / "app.js").is_file())
        html = (root / "index.html").read_text(encoding="utf-8")
        self.assertIn("TaskFlow", html)
        checks = data["checks"]
        self.assertTrue(any(c["name"].startswith("http GET /") for c in checks), [c["name"] for c in checks])
        self.assertTrue(all(c["ok"] for c in checks), [c for c in checks if not c["ok"]])

    def test_build_landing_page(self):
        res = self.b.build("create a portfolio landing page", launch=False, run_tests=True)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(res["data"]["variant"], "landing")
        self.assertIn("Portfolio", res["data"]["title"])

    def test_build_webgame_and_three(self):
        res = self.b.build("make a browser game", launch=False, run_tests=True)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(res["data"]["stack"], "webgame")
        res2 = self.b.build("make a 3d web game with three", launch=False, run_tests=True)
        self.assertTrue(res2["ok"], res2.get("error"))
        self.assertEqual(res2["data"]["stack"], "webgame_three")
        self.assertEqual(res2["data"]["title"], "Orbit Collector")
        self.assertIn("main.js", res2["data"]["files"])

    def test_build_android_pwa(self):
        res = self.b.build("create an android pwa app for tasks", launch=False, run_tests=True)
        self.assertTrue(res["ok"], res.get("error"))
        data = res["data"]
        self.assertEqual(data["stack"], "android_pwa")
        root = Path(data["path"])
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["display"], "standalone")
        self.assertIn("192", manifest["icons"][0]["sizes"])
        from PIL import Image
        with Image.open(root / "icons" / "icon-192.png") as im:
            self.assertEqual(im.size, (192, 192))
        with Image.open(root / "icons" / "icon-512.png") as im:
            self.assertEqual(im.size, (512, 512))
        self.assertIn("serviceWorker", (root / "app.js").read_text(encoding="utf-8"))
        self.assertTrue(all(c["ok"] for c in data["checks"]), [c for c in data["checks"] if not c["ok"]])

    def test_build_react_static(self):
        res = self.b.build("build a react todo app", launch=False, install=False, run_tests=True)
        self.assertTrue(res["ok"], res.get("error"))
        data = res["data"]
        self.assertEqual(data["stack"], "react")
        root = Path(data["path"])
        for rel in ("package.json", "vite.config.js", "index.html", "src/main.jsx", "src/App.jsx",
                    "src/styles.css", "README.md"):
            self.assertTrue((root / rel).is_file(), rel)
        self.assertIn("react", json.loads((root / "package.json").read_text(encoding="utf-8"))["dependencies"])

    def test_build_rejects_empty(self):
        res = self.b.build("   ", launch=False)
        self.assertFalse(res["ok"])

    def test_auto_fix_with_fake_brain(self):
        cfg = online_brain_config(make_config(builder_max_fixes=1))
        payload = json.dumps({"explanation": "patched README", "files": {"README.md": "# Auto Fixed\n"}})
        http = FakeHttp(lambda url, headers, body, calls: chat_response(payload))
        brain = Brain(cfg, transport=http)
        b = BuilderEngine(cfg, brain=brain)
        original_verify = b._verify
        calls = {"n": 0}

        def flaky_verify(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                return {"ok": False, "checks": [{"name": "static", "ok": False, "detail": "simulated failure"}],
                        "errors": "simulated failure", "skipped": []}
            return original_verify(*args, **kwargs)

        b._verify = flaky_verify
        res = b.build("make a simple to-do web app", launch=False, run_tests=True, max_fixes=1)
        self.assertTrue(res["ok"], res.get("error"))
        data = res["data"]
        self.assertEqual(data["attempts"], 2)
        self.assertEqual(len(data["fixes"]), 1)
        self.assertEqual(data["fixes"][0]["patched"], ["README.md"])
        self.assertEqual((Path(data["path"]) / "README.md").read_text(encoding="utf-8"), "# Auto Fixed\n")
        self.assertTrue(http.calls)

    def test_llm_fix_rejects_path_traversal(self):
        cfg = online_brain_config(make_config())
        payload = json.dumps({"explanation": "evil", "files": {"../evil.txt": "bad", "ok.txt": "good"}})
        http = FakeHttp(lambda url, headers, body, calls: chat_response(payload))
        b = BuilderEngine(cfg, brain=Brain(cfg, transport=http))
        with tempfile.TemporaryDirectory() as tmp:
            build_dir = Path(tmp) / "proj"
            build_dir.mkdir()
            files = {"index.html": "<html></html>"}
            applied, explanation, info = b._llm_fix(build_dir, "webapp", files, "failure")
            self.assertTrue(applied)
            self.assertEqual(info["patched"], ["ok.txt"])
            self.assertIn("../evil.txt", info["rejected"])
            self.assertFalse((Path(tmp) / "evil.txt").exists())
            self.assertTrue((build_dir / "ok.txt").is_file())

    def test_prometheus_skill_integration_with_build(self):
        cfg = make_config()
        b = BuilderEngine(cfg)
        res = b.build("make a flappy bird game", launch=False, install=False, run_tests=True)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(res["data"]["variant"], "flappy")


if __name__ == "__main__":
    unittest.main()
