"""Logging helper for Chikki."""
from __future__ import annotations

import logging
import sys
import threading


def get_logger(config=None, name: str = "chikki", level=None) -> logging.Logger:
    logger = logging.getLogger(name)
    if getattr(logger, "_chikki_configured", False):
        return logger
    logger.setLevel(level or logging.INFO)
    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s", "%H:%M:%S")
    stream = logging.StreamHandler(sys.stderr)
    stream.setFormatter(fmt)
    stream.setLevel(logging.WARNING)
    logger.addHandler(stream)
    if config is not None:
        try:
            handler = logging.FileHandler(config.path("logs", "chikki.log"), encoding="utf-8")
            handler.setFormatter(fmt)
            handler.setLevel(logging.INFO)
            logger.addHandler(handler)
        except Exception:
            pass
    logger.propagate = False
    logger._chikki_configured = True  # type: ignore[attr-defined]
    return logger
