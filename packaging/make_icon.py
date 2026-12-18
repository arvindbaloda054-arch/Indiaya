"""Generate Indiaya application icons (.ico multi-size + .png) with PIL.

Run from the project root:  python3 packaging/make_icon.py
Outputs:
  assets/indiaya.ico          - Windows executable / installer icon
  assets/indiaya_icon.png     - in-app window icon (HUD)
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"

SIZE = 1024
BG = (7, 16, 24)
MAGENTA = (255, 96, 200)
CYAN = (64, 224, 255)
WHITE = (235, 248, 255)


def _glow(draw, center, radius, color, width, layers=6, max_alpha=140):
    cx, cy = center
    for i in range(layers):
        r = radius + i * 7
        alpha = int(max_alpha * (1 - i / layers))
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(*color, alpha), width=width)


def build() -> Image.Image:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    margin = 40
    d.rounded_rectangle((margin, margin, SIZE - margin, SIZE - margin), radius=190,
                        fill=(*BG, 255))

    cx = cy = SIZE // 2

    halo = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    hd = ImageDraw.Draw(halo)
    _glow(hd, (cx, cy), 330, CYAN, 10, layers=7, max_alpha=110)
    _glow(hd, (cx, cy), 250, MAGENTA, 8, layers=6, max_alpha=120)
    halo = halo.filter(ImageFilter.GaussianBlur(14))
    img.alpha_composite(halo)

    d = ImageDraw.Draw(img)
    d.arc((cx - 330, cy - 330, cx + 330, cy + 330), 205, 335, fill=(*CYAN, 230), width=10)
    d.arc((cx - 330, cy - 330, cx + 330, cy + 330), 25, 155, fill=(*MAGENTA, 230), width=10)
    d.arc((cx - 260, cy - 260, cx + 260, cy + 260), 300, 60, fill=(*CYAN, 140), width=4)
    d.arc((cx - 260, cy - 260, cx + 260, cy + 260), 120, 240, fill=(*MAGENTA, 140), width=4)

    for angle in range(0, 360, 30):
        rad = math.radians(angle)
        px, py = cx + 330 * math.cos(rad), cy + 330 * math.sin(rad)
        r = 8 if angle % 90 == 0 else 4
        color = CYAN if angle < 180 else MAGENTA
        d.ellipse((px - r, py - r, px + r, py + r), fill=(*color, 210))

    v_top, v_bottom = cy - 200, cy + 170
    left, right = cx - 150, cx + 150
    stroke = 64
    d.line([(left, v_top), (cx, v_bottom)], fill=(*WHITE, 255), width=stroke)
    d.line([(right, v_top), (cx, v_bottom)], fill=(*MAGENTA, 255), width=stroke)
    d.ellipse((cx - stroke // 2 - 8, v_bottom - stroke // 2 - 8,
               cx + stroke // 2 + 8, v_bottom + stroke // 2 + 8), fill=(*CYAN, 255))
    d.ellipse((left - stroke // 2, v_top - stroke // 2, left + stroke // 2, v_top + stroke // 2),
              fill=(*WHITE, 255))
    d.ellipse((right - stroke // 2, v_top - stroke // 2, right + stroke // 2, v_top + stroke // 2),
              fill=(*MAGENTA, 255))

    core = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    cd = ImageDraw.Draw(core)
    cd.ellipse((cx - 20, cy - 20, cx + 20, cy + 20), fill=(*CYAN, 255))
    core = core.filter(ImageFilter.GaussianBlur(6))
    img.alpha_composite(core)
    return img


def main():
    ASSETS.mkdir(parents=True, exist_ok=True)
    big = build()
    png = big.resize((512, 512), Image.LANCZOS)
    png.save(ASSETS / "indiaya_icon.png")
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    big.save(ASSETS / "indiaya.ico", sizes=sizes)
    print(f"Wrote {ASSETS / 'indiaya.ico'} and {ASSETS / 'indiaya_icon.png'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
