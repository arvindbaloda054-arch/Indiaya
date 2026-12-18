"""Tests for the in-app updater (GitHub Releases check + installer download)."""
import time
import unittest
from pathlib import Path
from unittest import mock

from chikki.updater import UpdateChecker, is_newer, parse_version
from tests.helpers import make_config

FAKE_RELEASE = {
    "tag_name": "v9.9.9",
    "html_url": "https://github.com/arvindbaloda054-arch/Indiaya/releases/tag/v9.9.9",
    "body": "New stuff",
    "assets": [
        {"name": "INDIAYA-Setup.exe", "browser_download_url": "https://example.test/INDIAYA-Setup.exe"},
        {"name": "INDIAYA-Portable.zip", "browser_download_url": "https://example.test/INDIAYA-Portable.zip"},
    ],
}


class FakeResponse:
    def __init__(self, status_code=200, payload=None, chunks=None):
        self.status_code = status_code
        self._payload = payload or {}
        self._chunks = chunks or []

    def json(self):
        return self._payload

    def iter_content(self, chunk_size=1024):
        for chunk in self._chunks:
            yield chunk


class FakeHttp:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


class VersionTests(unittest.TestCase):
    def test_parse_and_compare(self):
        self.assertEqual(parse_version("v2.2.0"), (2, 2, 0))
        self.assertEqual(parse_version("garbage"), (0, 0, 0))
        self.assertTrue(is_newer("v2.2.1", "2.2.0"))
        self.assertFalse(is_newer("v2.2.0", "2.2.0"))
        self.assertFalse(is_newer("v2.1.9", "2.2.0"))


class UpdateCheckerTests(unittest.TestCase):
    def test_check_finds_update(self):
        checker = UpdateChecker(make_config(), fetcher=lambda: FAKE_RELEASE)
        snap = checker.check()
        self.assertTrue(snap["checked"])
        self.assertTrue(snap["available"])
        self.assertEqual(snap["latest"], "9.9.9")
        self.assertEqual(snap["setup_url"], "https://example.test/INDIAYA-Setup.exe")

    def test_check_no_update_for_old_tag(self):
        release = dict(FAKE_RELEASE, tag_name="v0.0.1")
        checker = UpdateChecker(make_config(), fetcher=lambda: release)
        snap = checker.check()
        self.assertTrue(snap["checked"])
        self.assertFalse(snap["available"])

    def test_check_handles_failure(self):
        def boom():
            raise RuntimeError("network down")
        checker = UpdateChecker(make_config(), fetcher=boom)
        snap = checker.check()
        self.assertFalse(snap["available"])

    def test_start_runs_in_background(self):
        cfg = make_config()
        checker = UpdateChecker(cfg, fetcher=lambda: FAKE_RELEASE)
        self.assertTrue(checker.start())
        for _ in range(100):
            if checker.snapshot()["checked"]:
                break
            time.sleep(0.01)
        self.assertTrue(checker.snapshot()["checked"])

    def test_start_respects_disabled_setting(self):
        cfg = make_config(update_check=False)
        checker = UpdateChecker(cfg, fetcher=lambda: FAKE_RELEASE)
        self.assertFalse(checker.start())

    def test_download_writes_installer(self):
        cfg = make_config()
        http = FakeHttp(FakeResponse(200, chunks=[b"MZ-fake-installer", b"-part2"]))
        checker = UpdateChecker(cfg, fetcher=lambda: FAKE_RELEASE, http=http)
        checker.check()
        res = checker.download()
        self.assertTrue(res["ok"])
        for _ in range(200):
            if checker.download_state in ("ready", "error"):
                break
            time.sleep(0.01)
        self.assertEqual(checker.download_state, "ready", checker.download_error)
        target = Path(cfg.path("updates", "INDIAYA-Setup.exe"))
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_bytes(), b"MZ-fake-installer-part2")

    def test_download_without_asset_fails(self):
        checker = UpdateChecker(make_config(), fetcher=lambda: dict(FAKE_RELEASE, assets=[]))
        checker.check()
        res = checker.download()
        self.assertFalse(res["ok"])

    def test_install_opens_release_page_without_download(self):
        checker = UpdateChecker(make_config(), fetcher=lambda: FAKE_RELEASE)
        checker.check()
        with mock.patch("chikki.utils.open_url", return_value=True) as open_url:
            res = checker.install()
        self.assertTrue(res["ok"])
        self.assertEqual(res["action"], "release_page_opened")
        open_url.assert_called_once()


if __name__ == "__main__":
    unittest.main()
