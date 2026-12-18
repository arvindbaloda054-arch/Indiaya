"""Indiaya AI assistant entry point: HUD on the main thread, headless console fallback."""
from __future__ import annotations

import argparse
import os
import signal
import sys
import threading

from chikki import APP_VERSION
from chikki.config import Config
from chikki.core import ChikkiCore
from chikki.logger import get_logger
from chikki.personas import get_persona
from chikki.voice import console_loop


def _ensure_streams():
    """A windowed (no-console) exe has stdout/stderr = None; route them to a log file."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        log_dir = Config().logs_dir
        stream = open(log_dir / "app.log", "a", encoding="utf-8", errors="replace", buffering=1)
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream
    except Exception:
        pass


def _message_box(title, text):
    try:
        if os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, str(text), str(title), 0x10)
    except Exception:
        pass


def _parse_sets(items):
    out = {}
    for item in items or []:
        if "=" not in item:
            raise SystemExit(f"--set expects KEY=VALUE, got: {item}")
        key, _, value = item.partition("=")
        out[key.strip()] = value.strip()
    return out


def build_parser():
    p = argparse.ArgumentParser(prog="indiaya", description="Indiaya Ultra — Vani + Chikki, Boss's workstation orchestrator.")
    p.add_argument("--version", action="version", version=f"Indiaya {APP_VERSION}")
    p.add_argument("--headless", action="store_true", help="Run without the HUD (console mode).")
    p.add_argument("--no-voice", action="store_true", help="Disable microphone and speech output.")
    p.add_argument("--mute", action="store_true", help="Mute speech output only.")
    p.add_argument("--smoke-frames", type=int, default=None, metavar="N",
                   help="Render N HUD frames and exit (headless smoke test).")
    p.add_argument("--smoke-settings", action="store_true",
                   help="Open the settings screen during the HUD smoke test.")
    p.add_argument("--smoke-update", action="store_true",
                   help="Render the update popup during the HUD smoke test.")
    p.add_argument("--screenshot", default=None, help="Save a HUD screenshot PNG when exiting.")
    p.add_argument("--mode", default=None, choices=["CODE", "SEARCH", "PURGE", "GHOST", "SENTRY", "MATRIX", "SONIC", "COGNITION"],
                   help="Start in the given HUD mode.")
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="Override a config value.")
    return p


def _can_use_hud(headless: bool) -> bool:
    if headless:
        return False
    if os.environ.get("CHIKKI_FORCE_HUD") == "1":
        return True
    try:
        import pygame  # noqa: F401
    except Exception:
        return False
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    return True


def main(argv=None) -> int:
    _ensure_streams()
    args = build_parser().parse_args(argv)
    config = Config()
    for key, value in _parse_sets(args.set).items():
        config.set(key, value)
    if args.mute:
        config.set("voice_enabled", False)
    if args.no_voice:
        config.set("voice_enabled", False)
        config.set("voice_stt_enabled", False)
    if args.headless:
        config.set("hud_enabled", False)

    logger = get_logger(config)
    smoke = args.smoke_frames is not None

    if smoke:
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
        config.set("builder_auto_launch", False, persist=False)

    core = ChikkiCore(config, logger=logger, start_background=False)
    if args.mode:
        core.set_mode(args.mode)

    def _handle_signal(signum, frame):
        try:
            core.request_shutdown()
        except Exception:
            pass
        raise KeyboardInterrupt

    for sig_name in ("SIGTERM", "SIGINT"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _handle_signal)
            except Exception:
                pass

    use_hud = _can_use_hud(args.headless)
    exit_code = 0
    try:
        if use_hud and not smoke:
            try:
                from chikki.hud import HudApp
                hud = HudApp(core.state, core.audio, config, core=core, logger=logger, skip_intro=False)
            except Exception as exc:
                logger.warning("HUD unavailable (%s); falling back to console, Boss.", exc)
                hud = None
            if hud is not None:
                core.start_background()
                console_thread = None
                if sys.stdin is not None and getattr(sys.stdin, "isatty", lambda: False)():
                    console_thread = threading.Thread(
                        target=console_loop,
                        kwargs={"core": core, "state": core.state, "quit_event": core.shutdown_requested},
                        name="chikki-console", daemon=True)
                    console_thread.start()
                try:
                    core.audio.speak(get_persona(config.get("persona")).greeting, interrupt=True)
                except Exception:
                    pass
                try:
                    hud.run(quit_event=core.shutdown_requested)
                finally:
                    hud.close()
                return 0
            use_hud = False

        if smoke:
            if use_hud or (not args.headless and _can_use_hud(False)):
                from chikki.hud import HudApp
                hud = HudApp(core.state, core.audio, config, core=core, logger=logger, skip_intro=True)
                if args.smoke_settings:
                    hud.settings.open = True
                if args.smoke_update:
                    hud.update_notice = {"available": True, "latest": "9.9.9", "current": APP_VERSION,
                                         "download_state": "idle", "downloaded": False}
                try:
                    frames = hud.run(max_frames=max(1, int(args.smoke_frames)),
                                     screenshot_path=args.screenshot)
                finally:
                    hud.close()
                if getattr(hud, "render_errors", 0):
                    print(f"HUD smoke FAILED: {hud.render_errors} render error(s)", file=sys.stderr)
                    return 1
                print(f"HUD smoke OK: rendered {frames} frame(s), mode={core.state.get_mode()}, "
                      f"tools={core.registry.count()}")
            else:
                print(f"Headless smoke OK: tools={core.registry.count()}, mode={core.state.get_mode()}")
            return 0

        # Headless console mode
        if sys.stdin is None:
            logger.error("No console available for headless mode, Boss.")
            _message_box("Indiaya",
                         "Indiaya could not start its interface and no console is available.\n"
                         "See the log file in your Indiaya data folder (logs/app.log).")
            return 1
        core.start_background()
        print(f"Indiaya {APP_VERSION} (Vani + Chikki) — headless console. Type 'help' for commands, '/quit' to exit.")
        try:
            if core.audio is not None and getattr(core.audio, "enabled", False):
                core.audio.speak(get_persona(config.get("persona")).greeting, interrupt=True)
        except Exception:
            pass
        console_loop(core, state=core.state, quit_event=core.shutdown_requested,
                     prompt="Boss> ")
        return 0
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        logger.exception("Fatal Chikki error: %s", exc)
        exit_code = 1
        return exit_code
    finally:
        try:
            core.stop()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
