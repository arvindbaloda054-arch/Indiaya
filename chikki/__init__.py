"""Indiaya Ultra AI assistant — dual personas Vani (female) and Chikki (male)."""
from .config import APP_NAME, APP_VERSION, DEFAULTS, Config
from .hybrid import status, cpp_dispatch, java_dispatch

__all__ = [
    "APP_NAME",
    "APP_VERSION",
    "Config",
    "DEFAULTS",
    "status",
    "cpp_dispatch",
    "java_dispatch",
]
