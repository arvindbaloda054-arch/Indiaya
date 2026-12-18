"""In-app update checker for Indiaya (GitHub Releases).

Checks the latest release, shows an update popup in the HUD, downloads
INDIAYA-Setup.exe and can launch the installer - with the user's key press.
"""
from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path

try:
    import requests as _requests
except Exception:  # pragma: no cover
    _requests = None

from .config import APP_VERSION


def parse_version(text) -> tuple:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", str(text or ""))
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def is_newer(latest, current) -> bool:
    return parse_version(latest) > parse_version(current)


class UpdateChecker:
    """Background update checker with popup-friendly status and installer download."""

    def __init__(self, config, logger=None, fetcher=None, http=None):
        self.config = config
        self.log = logger
        self.fetcher = fetcher or self._fetch
        self.http = http if http is not None else _requests
        self._lock = threading.Lock()
        self._thread = None
        self.download_path = None
        self.download_state = "idle"
        self.download_error = ""
        self.status = {
            "checked": False, "available": False, "current": APP_VERSION,
            "latest": APP_VERSION, "url": "", "setup_url": "", "notes": "", "checked_at": 0.0,
        }

    @property
    def repo(self) -> str:
        return str(self.config.get("update_repo") or "arvindbaloda054-arch/Indiaya")

    def _fetch(self):
        if self.http is None:
            return None
        resp = self.http.get(
            f"https://api.github.com/repos/{self.repo}/releases/latest",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "Indiaya-Updater"},
            timeout=10,
        )
        if int(getattr(resp, "status_code", 0) or 0) != 200:
            return None
        return resp.json()

    def check(self):
        try:
            data = self.fetcher()
        except Exception as exc:
            if self.log:
                self.log.debug("Update check failed: %s", exc)
            data = None
        if not isinstance(data, dict):
            with self._lock:
                self.status["checked_at"] = time.time()
            return self.snapshot()
        tag = str(data.get("tag_name") or "")
        assets = {}
        for asset in data.get("assets") or []:
            if isinstance(asset, dict) and asset.get("name"):
                assets[str(asset["name"])] = str(asset.get("browser_download_url") or "")
        with self._lock:
            self.status = {
                "checked": True,
                "available": is_newer(tag, APP_VERSION),
                "current": APP_VERSION,
                "latest": tag.lstrip("vV") or APP_VERSION,
                "url": str(data.get("html_url") or ""),
                "setup_url": assets.get("INDIAYA-Setup.exe", ""),
                "notes": str(data.get("body") or "")[:600],
                "checked_at": time.time(),
            }
        return self.snapshot()

    def start(self) -> bool:
        if not bool(self.config.get("update_check", True)):
            return False
        if self._thread is not None and self._thread.is_alive():
            return False
        self._thread = threading.Thread(target=self.check, name="IndiayaUpdateCheck", daemon=True)
        self._thread.start()
        return True

    def snapshot(self) -> dict:
        with self._lock:
            out = dict(self.status)
        out["download_state"] = self.download_state
        out["download_error"] = self.download_error
        out["downloaded"] = bool(self.download_path)
        return out

    def download(self) -> dict:
        url = self.snapshot().get("setup_url") or ""
        if not url:
            return {"ok": False, "error": "No installer asset found in the latest release."}
        if self.download_state == "downloading":
            return {"ok": False, "error": "Download already in progress."}
        if self.http is None:
            return {"ok": False, "error": "HTTP client unavailable."}
        self.download_state = "downloading"
        self.download_error = ""

        def worker():
            try:
                target = Path(self.config.path("updates", "INDIAYA-Setup.exe"))
                resp = self.http.get(url, stream=True, timeout=120)
                if int(getattr(resp, "status_code", 0) or 0) != 200:
                    raise RuntimeError(f"HTTP {getattr(resp, 'status_code', 0)}")
                tmp = target.with_suffix(".part")
                with open(tmp, "wb") as fh:
                    for chunk in resp.iter_content(chunk_size=1 << 20):
                        if chunk:
                            fh.write(chunk)
                tmp.replace(target)
                self.download_path = target
                self.download_state = "ready"
            except Exception as exc:
                self.download_path = None
                self.download_state = "error"
                self.download_error = str(exc)

        threading.Thread(target=worker, name="IndiayaUpdateDownload", daemon=True).start()
        return {"ok": True, "state": "downloading"}

    def install(self) -> dict:
        if self.download_path and Path(self.download_path).is_file() and os.name == "nt":
            os.startfile(str(self.download_path))  # type: ignore[attr-defined]
            return {"ok": True, "action": "installer_launched"}
        url = self.snapshot().get("url") or ""
        if url:
            from .utils import open_url
            open_url(url)
            return {"ok": True, "action": "release_page_opened"}
        return {"ok": False, "error": "No update available."}
