"""Colour palette and syntax colours for Chikki Studio (Android Studio inspired dark UI)."""
from __future__ import annotations

BG = (43, 43, 43)
PANEL = (60, 63, 65)
PANEL_DARK = (49, 51, 53)
PANEL_LIGHT = (70, 73, 75)
TOOLBAR = (63, 65, 68)
EDITOR_BG = (43, 43, 43)
CURRENT_LINE = (50, 59, 68)
GUTTER = (49, 51, 53)
BORDER = (82, 85, 88)
BORDER_LIGHT = (100, 104, 108)
TAB_ACTIVE = (43, 43, 43)
TAB_INACTIVE = (60, 63, 65)
TEXT = (187, 187, 187)
TEXT_BRIGHT = (230, 232, 234)
TEXT_DIM = (135, 138, 141)
TEXT_MUTED = (104, 108, 112)
ACCENT = (76, 158, 255)
ACCENT_DARK = (48, 112, 196)
GREEN = (106, 180, 90)
GREEN_DARK = (78, 138, 66)
RED = (231, 96, 96)
RED_DARK = (176, 66, 66)
YELLOW = (220, 220, 170)
ORANGE = (207, 146, 66)
PURPLE = (179, 136, 255)
CYAN = (78, 201, 176)
BLUE = (104, 151, 246)
STRING = (106, 180, 90)
COMMENT = (128, 128, 128)
NUMBER = (104, 151, 246)
KEYWORD = (207, 146, 66)
FUNCTION = (255, 198, 109)
CLASS = (78, 201, 176)
DECORATOR = (179, 136, 255)
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
HOVER = (82, 94, 107)
SELECTION = (33, 66, 131)
DIALOG_BG = (60, 63, 65)
INPUT_BG = (33, 35, 37)
SCROLLBAR = (94, 98, 102)
SCROLLBAR_THUMB = (130, 134, 138)
TERM_BG = (30, 31, 34)
TERM_GREEN = (126, 202, 126)
TERM_BLUE = (104, 174, 255)
TERM_RED = (255, 108, 108)
TERM_YELLOW = (231, 214, 130)
BADGE = (78, 138, 66)

FILE_COLORS = {
    ".py": (255, 198, 109),
    ".js": (240, 220, 130),
    ".jsx": (97, 218, 251),
    ".ts": (49, 120, 198),
    ".tsx": (49, 120, 198),
    ".json": (180, 180, 120),
    ".html": (229, 115, 72),
    ".css": (86, 156, 214),
    ".md": (130, 170, 220),
    ".txt": (160, 160, 160),
    ".java": (204, 120, 50),
    ".c": (120, 160, 200),
    ".cpp": (120, 160, 200),
    ".go": (86, 190, 220),
    ".rs": (222, 165, 132),
    ".sh": (140, 200, 140),
    ".png": (170, 130, 220),
    ".jpg": (170, 130, 220),
    ".svg": (220, 170, 90),
}


def shade(color, factor: float):
    return tuple(max(0, min(255, int(c * factor))) for c in color)


def mix(a, b, t: float):
    t = max(0.0, min(1.0, float(t)))
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def file_color(name: str):
    lower = str(name or "").lower()
    for ext, col in FILE_COLORS.items():
        if lower.endswith(ext):
            return col
    return (160, 164, 168)
