"""Chikki Studio application entry point."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame

from .actions import ActionsMixin
from .actions_ai import AIActionsMixin
from .actions_dialogs import ActionsDialogMixin
from .base import StudioBase
from .constants import APP_NAME, VERSION
from .events import EventsMixin
from .panels_layout import PanelLayoutMixin
from .render_chrome import ChromeRenderMixin
from .render_editor import EditorRenderMixin
from .render_panels import PanelRenderMixin


class StudioApp(EventsMixin, ActionsMixin, ActionsDialogMixin, AIActionsMixin,
                ChromeRenderMixin, EditorRenderMixin, PanelRenderMixin,
                PanelLayoutMixin, StudioBase):
    """Chikki Studio desktop IDE."""

    def __init__(self, project_dir=None, enable_ai=True, size=(1400, 860), smoke=False):
        super().__init__(project_dir=project_dir, enable_ai=enable_ai, size=size, smoke=smoke)
        self._render()

    def screenshot(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._render()
        pygame.image.save(self.screen, str(path))
        return path

    def run(self, max_frames=None, screenshot_path=None, fps=60):
        frames = 0
        if max_frames is None:
            while self.running:
                for event in pygame.event.get():
                    self.handle_event(event)
                self.update()
                self._render()
                pygame.display.flip()
                frames += 1
                self.clock.tick(fps)
        else:
            total = max(1, int(max_frames))
            for _ in range(total):
                for event in pygame.event.get():
                    self.handle_event(event)
                self.update()
                self._render()
                pygame.display.flip()
                frames += 1
                self.clock.tick(fps)
        saved = None
        if screenshot_path:
            saved = str(self.screenshot(screenshot_path))
        self.close()
        return {
            "frames": frames,
            "project": str(self.project_dir),
            "tabs": len(self.tabs),
            "problems": len(self.problems),
            "saved": saved,
        }


def _parse_size(value):
    try:
        w, h = str(value).lower().split("x", 1)
        return max(900, int(w)), max(600, int(h))
    except Exception:
        raise argparse.ArgumentTypeError("size must be WIDTHxHEIGHT, e.g. 1400x860")


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="studio.py",
        description="Chikki Studio - Android Studio style desktop IDE built with pygame-ce.",
    )
    parser.add_argument("path", nargs="?", default=None, help="project folder to open (default: current folder)")
    parser.add_argument("--project", "-p", default=None, help="project folder to open")
    parser.add_argument("--no-ai", action="store_true", help="disable the Chikki AI panel")
    parser.add_argument("--smoke-frames", type=int, default=None, metavar="N",
                        help="render N frames in headless mode then exit")
    parser.add_argument("--headless", action="store_true", help="use SDL dummy video/audio drivers")
    parser.add_argument("--screenshot", default=None, metavar="PATH", help="save a PNG screenshot")
    parser.add_argument("--size", default="1400x860", type=_parse_size, help="window size WIDTHxHEIGHT")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {VERSION}")
    args = parser.parse_args(argv)

    max_frames = args.smoke_frames
    if args.headless and max_frames is None:
        max_frames = 1
    smoke = max_frames is not None
    if smoke:
        os.environ["SDL_VIDEODRIVER"] = "dummy"
        os.environ["SDL_AUDIODRIVER"] = "dummy"
    project = args.project or args.path or str(Path.cwd())
    try:
        app = StudioApp(project_dir=project, enable_ai=not args.no_ai, size=args.size, smoke=smoke)
        if smoke:
            stats = app.run(max_frames=max_frames, screenshot_path=args.screenshot)
            extra = f" screenshot={stats['saved']}" if stats.get("saved") else ""
            print(f"Chikki Studio smoke OK: frames={stats['frames']} project={stats['project']} "
                  f"tabs={stats['tabs']} problems={stats['problems']}{extra}")
            return 0
        app.run(screenshot_path=args.screenshot)
        return 0
    except Exception as exc:
        print(f"Chikki Studio error: {exc}", file=sys.stderr)
        return 1
    finally:
        try:
            pygame.quit()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
