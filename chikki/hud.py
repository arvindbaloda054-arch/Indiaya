"""Stonic-style living holographic HUD: fluid energy orb, glass UI, 60 FPS."""
from __future__ import annotations

import math
import os
import random
import threading
import time

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

try:
    import numpy as np
    import pygame
except Exception as exc:  # pragma: no cover - handled by caller
    pygame = None
    np = None
    _IMPORT_ERROR = exc
else:
    _IMPORT_ERROR = None

from .events import MODE_COLORS, MODE_LABELS, MODES
from .personas import APP_NAME, get_persona
from .settings_screen import SettingsScreen
from .utils import clamp, resource_path, truncate

TEXT_MAIN = (228, 245, 255)
TEXT_MUTED = (130, 170, 196)
TEXT_DIM = (86, 118, 145)
PANEL_DARK = (8, 18, 32)
GLASS = (14, 30, 52)
MOOD_COLORS = {
    "happy": (90, 255, 190), "playful": (255, 140, 225), "warm": (255, 185, 120),
    "caring": (255, 150, 170), "excited": (255, 235, 120), "annoyed": (255, 150, 90),
    "angry": (255, 90, 95), "sad": (120, 170, 255), "thinking": (120, 225, 255),
    "curious": (120, 255, 230), "calm": (90, 210, 255), "focused": (80, 190, 255),
    "empathetic": (255, 170, 200), "neutral": (64, 224, 255),
}


def _mix(a, b, t):
    t = clamp(t, 0.0, 1.0)
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _scale(color, factor):
    return tuple(max(0, min(255, int(c * factor))) for c in color)


class HudApp:
    """The Chikki holographic interface. Runs on the main thread at 60 FPS."""

    def __init__(self, state, audio, config, core=None, logger=None, skip_intro=False):
        if pygame is None:
            raise RuntimeError(f"pygame is not available: {_IMPORT_ERROR}")
        self.state = state
        self.audio = audio
        self.config = config
        self.core = core
        self.log = logger
        self.skip_intro = skip_intro

        pygame.init()
        try:
            _p = get_persona(config.get("persona"))
            pygame.display.set_caption(f"{APP_NAME.upper()} // {_p.display_name.upper()} AI")
        except Exception:
            pass
        try:
            icon_path = resource_path("assets", "indiaya_icon.png")
            if os.path.isfile(icon_path):
                pygame.display.set_icon(pygame.image.load(icon_path))
        except Exception:
            pass
        self.fps_limit = int(config.hud_fps or 60)
        w = int(config.hud_width or 1280)
        h = int(config.hud_height or 800)
        self.fullscreen = bool(config.hud_fullscreen)
        try:
            if self.fullscreen:
                self.screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
            else:
                self.screen = pygame.display.set_mode((w, h), pygame.RESIZABLE)
        except Exception:
            self.screen = pygame.display.set_mode((w, h))
        self.W, self.H = self.screen.get_size()
        self._fonts = {}
        self._panel_cache = {}
        self._pre_render()

        self.running = True
        self.settings = SettingsScreen(config, core=core, audio=audio, logger=logger)
        self.update_notice = None
        self._update_next = 0.0
        self.render_errors = 0
        self.clock = pygame.time.Clock()
        self.start_time = time.monotonic()
        self.boot_time = self.start_time
        self.display_color = [float(c) for c in MODE_COLORS["COGNITION"]]
        self.flash = 0.0
        self.fps_now = float(self.fps_limit)
        self._last_frame = time.monotonic()

        self.input_active = False
        self.input_text = ""
        self.show_help = False
        self._busy_text = ""
        self.submit_thread = None

        self._sys = {"cpu": 0.0, "mem": 0.0, "disk": 0.0, "battery": None}
        self._sys_next = 0.0
        self._psutil = None
        self._last_mode = self.state.get_mode()
        self._update_audio_label()

    # ============================================================ pre-render
    def _font(self, size, bold=False, mono=False):
        key = (size, bold, mono)
        if key in self._fonts:
            return self._fonts[key]
        try:
            name = "dejavusansmono" if mono else "dejavusans"
            font = pygame.font.SysFont(name, max(8, int(size)), bold=bold)
        except Exception:
            font = pygame.font.Font(None, max(8, int(size)))
        self._fonts[key] = font
        return font

    def _layout(self):
        W, H = self.W, self.H
        self.R = max(110.0, min(H * 0.30, W * 0.19))
        self.face_cx = W * 0.5
        self.face_cy = H * 0.455
        self.top_h = max(72, int(H * 0.10))
        self.bottom_rect = pygame.Rect(int(24), int(H - 128), int(W - 48), int(104))
        pw = max(220, int(min(300, W * 0.22)))
        self.left_rect = pygame.Rect(24, self.top_h + 8, pw, int(H - self.top_h - 128 - 36))
        self.right_rect = pygame.Rect(int(W - 24 - pw), self.top_h + 8, pw, int(H - self.top_h - 128 - 36))
        self.small = W < 1050 or H < 680

    def _build_background(self):
        W, H = self.W, self.H
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        nx = (xx - W * 0.5) / (W * 0.5)
        ny = (yy - H * 0.5) / (H * 0.5)
        rad = np.sqrt(nx * nx + ny * ny)
        vignette = np.clip(1.0 - 0.62 * rad ** 1.6, 0.18, 1.0)
        center_glow = np.exp(-((nx * 1.1) ** 2 + (ny * 1.35) ** 2) * 2.2)
        base = np.zeros((H, W, 3), dtype=np.float32)
        base[..., 0] = 3 + 5 * center_glow + 3 * (yy / H)
        base[..., 1] = 7 + 10 * center_glow + 5 * (yy / H)
        base[..., 2] = 13 + 18 * center_glow + 8 * (yy / H)
        base *= vignette[..., None]
        surf = pygame.surfarray.make_surface(np.transpose(np.clip(base, 0, 255).astype(np.uint8), (1, 0, 2)))
        # subtle grid
        grid = pygame.Surface((W, H), pygame.SRCALPHA)
        step = 44
        for x in range(0, W, step):
            pygame.draw.line(grid, (70, 130, 160, 12), (x, 0), (x, H), 1)
        for y in range(0, H, step):
            pygame.draw.line(grid, (70, 130, 160, 12), (0, y), (W, y), 1)
        # horizon glow line
        hy = int(H * 0.86)
        for i in range(6):
            pygame.draw.line(grid, (80, 180, 220, 20 - i * 3), (0, hy + i), (W, hy + i), 1)
        surf.blit(grid, (0, 0))
        self.bg = surf.convert()

        # scanline overlay
        scan = pygame.Surface((W, H), pygame.SRCALPHA)
        for y in range(0, H, 3):
            pygame.draw.line(scan, (0, 0, 0, 34), (0, y), (W, y), 1)
        self.scanlines = scan.convert_alpha()

    def _helmet_points(self, R, cx, cy):
        # human-like face silhouette (soft jaw, forehead)
        pts = []
        n = 90
        for i in range(n):
            a = 2 * math.pi * i / n
            ex, ey = math.cos(a), math.sin(a)
            x = 0.78 * R * (1 if ex >= 0 else -1) * abs(ex) ** 0.90
            y = 0.98 * R * (1 if ey >= 0 else -1) * abs(ey) ** 0.88
            if ey > 0:
                x *= 1.0 - 0.46 * (ey ** 1.7)  # jaw taper
                y += 0.10 * R * (ey ** 1.2)
            else:
                x *= 1.0 + 0.06 * (abs(ey) ** 1.4)  # forehead width
                y -= 0.03 * R * (abs(ey) ** 1.6)
            pts.append((cx + x, cy + y))
        return pts

    def _visor_points(self, R, cx, cy):
        rel = [(-0.73, -0.36), (-0.42, -0.41), (0.42, -0.41), (0.73, -0.36),
               (0.83, -0.05), (0.61, 0.17), (-0.61, 0.17), (-0.83, -0.05)]
        return [(cx + x * R, cy + y * R) for x, y in rel]

    def _build_face(self):
        R = self.R
        size = int(R * 2.7)
        if size % 2:
            size += 1
        c = size // 2
        self.face_size = size
        self.face_pts = self._helmet_points(R, c, c)
        self.visor_pts = self._visor_points(R, c, c)

        mask = pygame.Surface((size, size), pygame.SRCALPHA)
        pygame.draw.polygon(mask, (255, 255, 255, 255), self.face_pts)

        yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
        nx = (xx - c) / R
        ny = (yy - c) / R
        light = (0.40
                 + 0.42 * np.exp(-((nx + 0.30) ** 2) / 0.055) * (1.0 - 0.35 * np.clip(ny + 0.3, 0, 1))
                 + 0.17 * np.exp(-((nx - 0.58) ** 2) / 0.035)
                 - 0.16 * np.clip(ny - 0.05, 0, 1))
        brushed = (0.030 * np.sin(yy * 1.9) + 0.018 * np.sin(yy * 0.47 + xx * 0.06)
                   + 0.012 * np.sin(xx * 0.21 + yy * 0.31))
        g = np.clip(light + brushed, 0.06, 1.0)
        r = np.clip(26 + g * 92, 0, 255)
        gg = np.clip(34 + g * 106, 0, 255)
        b = np.clip(46 + g * 126, 0, 255)
        rgb = np.stack([r, gg, b], axis=-1).astype(np.uint8)
        metal = pygame.surfarray.make_surface(np.transpose(rgb, (1, 0, 2))).convert_alpha()
        metal.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)

        face = pygame.Surface((size, size), pygame.SRCALPHA)
        face.blit(metal, (0, 0))

        def P(x, y):
            return int(c + x * R), int(c + y * R)

        # panel seams and highlights
        seam = (96, 18, 24, 150)
        hi = (150, 185, 210, 55)
        pygame.draw.arc(face, seam, pygame.Rect(int(c - 0.70 * R), int(c - 0.82 * R), int(1.4 * R), int(1.05 * R)),
                        math.radians(202), math.radians(338), max(1, int(R * 0.012)))
        pygame.draw.arc(face, hi, pygame.Rect(int(c - 0.69 * R), int(c - 0.80 * R), int(1.4 * R), int(1.05 * R)),
                        math.radians(208), math.radians(250), 1)
        # cheek plates
        for side in (-1, 1):
            pts = [P(side * 0.62, 0.20), P(side * 0.78, 0.38), P(side * 0.62, 0.66), P(side * 0.38, 0.84),
                   P(side * 0.44, 0.62), P(side * 0.56, 0.42)]
            pygame.draw.lines(face, seam, False, pts, max(1, int(R * 0.014)))
            pygame.draw.lines(face, hi, False, [(x - 1, y - 1) for x, y in pts], 1)
            # cheek vents
            for k in range(3):
                y0 = 0.44 + k * 0.075
                pygame.draw.line(face, (12, 20, 28, 170), P(side * 0.54, y0), P(side * 0.70, y0 + 0.03),
                                 max(2, int(R * 0.03)))
        # forehead crest
        crest = [P(-0.20, -0.67), P(0.0, -0.80), P(0.20, -0.67), P(0.12, -0.55), P(0.0, -0.64), P(-0.12, -0.55)]
        pygame.draw.polygon(face, (22, 34, 46, 220), crest)
        pygame.draw.lines(face, (120, 160, 190, 130), True, crest, 1)
        # rivets
        for side in (-1, 1):
            for (rx, ry) in ((0.74, 0.24), (0.52, 0.78), (0.34, 0.90)):
                pygame.draw.circle(face, (16, 26, 36, 220), P(side * rx, ry), max(2, int(R * 0.016)))
                pygame.draw.circle(face, (120, 155, 180, 140), P(side * rx - 0.01, ry - 0.008), max(1, int(R * 0.007)))

        # soft human-like face skin/glow
        skin = pygame.Surface((size, size), pygame.SRCALPHA)
        pygame.draw.polygon(skin, (28, 20, 34, 235), self.face_pts)
        yy2, xx2 = np.mgrid[0:size, 0:size].astype(np.float32)
        glow = np.clip(70 - 35*((yy2-c)/(R+1)) + 30*np.exp(-((xx2-c+0.2*R)**2 + (yy2-c+0.25*R)**2)/(0.25*R*R)), 10, 120)
        grgb = np.stack([glow*1.15, glow*0.78, glow*0.95], axis=-1).clip(0,255).astype(np.uint8)
        gs = pygame.surfarray.make_surface(np.transpose(grgb,(1,0,2))).convert_alpha()
        gmask = pygame.Surface((size,size), pygame.SRCALPHA); pygame.draw.polygon(gmask,(255,255,255,255), self.face_pts)
        gs.blit(gmask,(0,0), special_flags=pygame.BLEND_RGBA_MULT)
        face.blit(gs,(0,0))
        # cheeks blush
        for side in (-1,1):
            blush = pygame.Surface((size,size), pygame.SRCALPHA)
            pygame.draw.ellipse(blush, (255,120,150,35), (int(c+side*0.28*R-0.16*R), int(c+0.02*R-0.09*R), int(0.32*R), int(0.18*R)))
            face.blit(blush,(0,0))
        # hair frame
        hair = [P(-0.82,-0.15), P(-0.72,-0.62), P(-0.35,-0.95), P(0.0,-1.02), P(0.35,-0.95), P(0.72,-0.62), P(0.82,-0.15),
                P(0.70,-0.30), P(0.45,-0.72), P(0.0,-0.80), P(-0.45,-0.72), P(-0.70,-0.30)]
        pygame.draw.polygon(face, (18, 10, 24, 245), hair)
        pygame.draw.lines(face, (120, 70, 110, 120), True, hair[:7], 2)
        # brows
        for side in (-1,1):
            pygame.draw.arc(face, (70,45,60,220), pygame.Rect(int(c+side*0.48*R-0.20*R), int(c-0.34*R-0.07*R), int(0.40*R), int(0.16*R)),
                            math.radians(20) if side>0 else math.radians(20), math.radians(160) if side>0 else math.radians(160), 3)
        # nose hint
        pygame.draw.lines(face, (180,140,150,90), False, [P(-0.03,-0.02), P(0.0,0.18), P(0.05,0.22)], 2)

        # speaker grille frame below the visor
        gy = c + 0.52 * R
        gx0, gx1 = c - 0.34 * R, c + 0.34 * R
        pygame.draw.line(face, (16, 26, 36, 220), (int(gx0), int(gy - 0.10 * R)), (int(gx1), int(gy - 0.10 * R)), max(2, int(R * 0.018)))
        pygame.draw.line(face, (16, 26, 36, 220), (int(gx0), int(gy + 0.10 * R)), (int(gx1), int(gy + 0.10 * R)), max(2, int(R * 0.018)))
        pygame.draw.arc(face, (130, 165, 195, 110), pygame.Rect(int(gx0 - 0.04 * R), int(gy - 0.16 * R), int((gx1 - gx0) + 0.08 * R), int(0.32 * R)), math.radians(20), math.radians(160), 1)
        # chin center seam
        pygame.draw.line(face, seam, P(0, 0.66), P(0, 0.95), max(1, int(R * 0.012)))

        self.face_base = face
        self._face_top = (int(self.face_cx - size // 2), int(self.face_cy - size // 2))
        # HD avatar image (preferred over procedural robot face)
        self.avatar_img = None
        try:
            from .utils import resource_path
            ap = resource_path('assets','vani_avatar.png')
            if os.path.isfile(ap):
                img = pygame.image.load(ap).convert_alpha()
                target = int(R*2.35)
                self.avatar_img = pygame.transform.smoothscale(img, (target, target))
                self._avatar_top = (int(self.face_cx - target//2), int(self.face_cy - target//2 - R*0.05))
        except Exception:
            self.avatar_img = None

    # pools for text rain and particles
    def _build_pools(self):
        code_color = _scale(MODE_COLORS["CODE"], 0.52)
        self.code_pool = []
        snippets = ["def run():", "return 0", "if ok:", "for i in range", "async def", "await fut",
                    "import sys", "class Core:", "try:", "except:", "0x3F", "=> true", "{ }", "[ ]",
                    "git push", "npm run dev", "SELECT *", "0b10110", "while True:", "lambda x: x",
                    "self.state", "render()", "compile()", "hot_load()"]
        for i, s in enumerate(snippets):
            surf = self._font(14, mono=True).render(s, True, code_color)
            self.code_pool.append(surf)

        matrix_color_dim = _scale(MODE_COLORS["MATRIX"], 0.22)
        matrix_color_mid = _scale(MODE_COLORS["MATRIX"], 0.48)
        matrix_color_hi = _scale(MODE_COLORS["MATRIX"], 0.95)
        glyphs = "01{}[]<>/\\|=+*#$%&ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾂﾃﾅﾊﾋﾎﾏﾐﾑﾒﾓﾔﾕﾗﾘﾜ"
        font = self._font(16, bold=True, mono=True)
        self.matrix_pool = []
        for ch in glyphs:
            try:
                self.matrix_pool.append((
                    font.render(ch, True, matrix_color_dim),
                    font.render(ch, True, matrix_color_mid),
                    font.render(ch, True, matrix_color_hi),
                ))
            except Exception:
                pass

        rng = random.Random(7)
        self.code_cols = [{"x": rng.randint(0, self.W), "speed": rng.uniform(40, 110), "off": rng.uniform(0, 1),
                           "idx": rng.randrange(len(self.code_pool)), "gap": rng.randint(4, 8)} for _ in range(18)]
        self.matrix_cols = [{"x": rng.randint(0, self.W), "speed": rng.uniform(70, 190), "off": rng.uniform(0, 1),
                             "len": rng.randint(7, 14), "seed": rng.randrange(1000)} for _ in range(22)]
        self.particles = [{"x": rng.random(), "y": rng.random(), "vx": rng.uniform(-0.035, 0.035),
                           "vy": rng.uniform(-0.025, 0.025), "size": rng.uniform(1.2, 3.4), "ph": rng.random() * 6.28}
                          for _ in range(46)]
        self.radar_blips = [{"ang": rng.random() * 6.28, "rad": rng.uniform(0.45, 1.35), "ph": rng.random() * 6.28}
                            for _ in range(9)]
        # neural constellation around the face
        self.neural_nodes = []
        for i in range(22):
            ang = rng.random() * 6.28
            rad = rng.uniform(1.18, 1.62)
            self.neural_nodes.append({"ang": ang, "rad": rad, "ph": rng.random() * 6.28, "size": rng.uniform(2.2, 4.5)})
        self.neural_edges = []
        for i in range(len(self.neural_nodes)):
            for j in range(i + 1, len(self.neural_nodes)):
                a, b = self.neural_nodes[i], self.neural_nodes[j]
                ax, ay = a["rad"] * math.cos(a["ang"]), a["rad"] * math.sin(a["ang"])
                bx, by = b["rad"] * math.cos(b["ang"]), b["rad"] * math.sin(b["ang"])
                if math.hypot(ax - bx, ay - by) < 0.62:
                    self.neural_edges.append((i, j))

    def _pre_render(self):
        self._layout()
        self._build_background()
        self._build_face()
        self._build_pools()
        self.fx = pygame.Surface((self.W, self.H), pygame.SRCALPHA)
        self._panel_cache = {}
        self._last_mode = self.state.get_mode()

    # =============================================================== helpers
    def _panel_bg(self, w, h, alpha=178):
        key = (w, h, alpha)
        if key not in self._panel_cache:
            s = pygame.Surface((w, h), pygame.SRCALPHA)
            s.fill((PANEL_DARK[0], PANEL_DARK[1], PANEL_DARK[2], alpha))
            self._panel_cache[key] = s
        return self._panel_cache[key]

    def _draw_panel(self, rect, title, color, alpha=138):
        rect = pygame.Rect(int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3]))
        surf = pygame.Surface((rect.w, rect.h), pygame.SRCALPHA)
        pygame.draw.rect(surf, (GLASS[0], GLASS[1], GLASS[2], alpha), surf.get_rect(), border_radius=18)
        pygame.draw.rect(surf, (*_scale(color, 0.45), 90), surf.get_rect(), width=1, border_radius=18)
        # subtle top highlight
        pygame.draw.line(surf, (255,255,255,28), (18, 1), (rect.w-18, 1), 1)
        self.screen.blit(surf, rect.topleft)
        if title:
            f = self._font(12 if not self.small else 11, bold=True)
            surf_t = f.render(title, True, color)
            self.screen.blit(surf_t, (rect.left + 16, rect.top + 12))
        return rect

    def _text(self, text, pos, size=14, color=TEXT_MAIN, bold=False, mono=False, anchor="topleft", max_w=None):
        font = self._font(size if not self.small else max(10, size - 1), bold=bold, mono=mono)
        text = str(text)
        if max_w:
            text = self._fit(font, text, max_w)
        surf = font.render(text, True, color)
        rect = surf.get_rect(**{anchor: (int(pos[0]), int(pos[1]))})
        self.screen.blit(surf, rect)
        return rect

    @staticmethod
    def _fit(font, text, max_w):
        if font.size(text)[0] <= max_w:
            return text
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if font.size(text[:mid] + "…")[0] <= max_w:
                lo = mid
            else:
                hi = mid - 1
        return text[:lo].rstrip() + "…"

    def _add_ellipse(self, color, cx, cy, rx, ry, intensity):
        if rx < 1 or ry < 1 or intensity <= 0:
            return
        c = _scale(color, intensity)
        rect = pygame.Rect(int(cx - rx), int(cy - ry), max(1, int(rx * 2)), max(1, int(ry * 2)))
        pygame.draw.ellipse(self.fx, c, rect)

    def _add_circle_line(self, color, cx, cy, radius, width, intensity, start=None, end=None):
        if radius < 1:
            return
        c = _scale(color, intensity)
        rect = pygame.Rect(int(cx - radius), int(cy - radius), int(radius * 2), int(radius * 2))
        if start is None:
            pygame.draw.circle(self.fx, c, (int(cx), int(cy)), int(radius), max(1, int(width)))
        else:
            pygame.draw.arc(self.fx, c, rect, start, end, max(1, int(width)))

    # ============================================================== FX layers
    def _draw_mode_bg(self, t, color, amp):
        mode = self.state.get_mode()
        W, H = self.W, self.H
        cx, cy, R = self.face_cx, self.face_cy, self.R
        fx = self.fx
        fx.fill((0, 0, 0, 0))

        if mode == "SEARCH":
            for k in range(1, 4):
                rad = R * (0.55 + k * 0.34)
                self._add_circle_line(color, cx, cy, rad, 1, 0.22)
            # rotating sweep
            sweep = (t * 1.9) % (2 * math.pi)
            for k in range(14):
                a = sweep - k * 0.035
                rad = R * 1.6
                self._add_circle_line(color, cx, cy, R * (0.25 + 0.05 * k), 1, 0.35 * (1 - k / 14),
                                      a - 0.05, a + 0.05)
            for b in self.radar_blips:
                if (t * 0.9 + b["ph"]) % (2 * math.pi) < 2.4:
                    bx = cx + R * b["rad"] * math.cos(b["ang"])
                    by = cy + R * b["rad"] * math.sin(b["ang"])
                    self._add_ellipse(color, bx, by, 3.5, 3.5, 0.8)
            for k in range(24):
                a = 2 * math.pi * k / 24
                x0, y0 = cx + R * 1.52 * math.cos(a), cy + R * 1.52 * math.sin(a)
                x1, y1 = cx + R * (1.57 if k % 6 else 1.62) * math.cos(a), cy + R * (1.57 if k % 6 else 1.62) * math.sin(a)
                pygame.draw.line(fx, _scale(color, 0.35), (int(x0), int(y0)), (int(x1), int(y1)), 1)

        elif mode == "PURGE":
            pulse = 0.5 + 0.5 * math.sin(t * 5.0)
            for k, rot in enumerate((t * 0.35, -t * 0.25)):
                rad = R * (1.22 + k * 0.22)
                pts = []
                for i in range(6):
                    a = rot + i * math.pi / 3
                    pts.append((int(cx + rad * math.cos(a)), int(cy + rad * math.sin(a))))
                pygame.draw.lines(fx, _scale(color, 0.28 + 0.25 * pulse), True, pts, 2)
            # corner chevrons
            for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                bx = cx + sx * R * 1.62
                by = cy + sy * R * 1.22
                for k in range(3):
                    off = k * 14 + 6
                    pts = [(bx - sx * off, by - sy * (off * 0.45)), (bx - sx * (off + 8), by),
                           (bx - sx * (off - 2), by + sy * (off * 0.45))]
                    pygame.draw.lines(fx, _scale(color, 0.30 + 0.45 * pulse * (1 - k / 4)), False, pts, 2)

        elif mode == "GHOST":
            for p in self.particles:
                x = ((p["x"] + p["vx"] * t) % 1.0) * W
                y = ((p["y"] + p["vy"] * t) % 1.0) * H
                tw = 0.35 + 0.35 * math.sin(t * 2.4 + p["ph"])
                self._add_ellipse(color, x, y, p["size"] * 2.0, p["size"] * 2.0, 0.35 * tw)
                self._add_ellipse(color, x, y, p["size"] * 0.7, p["size"] * 0.7, 0.85)
            for k in range(3):
                off = R * (0.84 + 0.06 * k)
                self._add_ellipse(color, cx - R * 0.06 * (k + 1), cy, off * 0.86, off * 1.02, 0.10 - k * 0.025)

        elif mode == "SENTRY":
            rot = (t * 0.6) % (2 * math.pi)
            for k in range(4):
                a0 = rot + k * math.pi / 2 + 0.18
                self._add_circle_line(color, cx, cy, R * 1.38, 2, 0.42, a0, a0 + 0.95)
            for k in range(4):
                a = k * math.pi / 2
                x0, y0 = cx + R * 1.30 * math.cos(a), cy + R * 1.30 * math.sin(a)
                x1, y1 = cx + R * 1.50 * math.cos(a), cy + R * 1.50 * math.sin(a)
                pygame.draw.line(fx, _scale(color, 0.6), (int(x0), int(y0)), (int(x1), int(y1)), 2)
            sy = cy + math.sin(t * 0.9) * R * 1.28
            pygame.draw.line(fx, _scale(color, 0.34), (int(cx - R * 1.42), int(sy)), (int(cx + R * 1.42), int(sy)), 1)
            for sx in (-1, 1):
                pygame.draw.line(fx, _scale(color, 0.7), (int(cx + sx * R * 1.42), int(sy - 8)), (int(cx + sx * R * 1.42), int(sy + 8)), 2)
            self._add_ellipse(color, cx, cy, R * 1.62, R * 1.62, 0.05 + 0.04 * math.sin(t * 3))

        elif mode == "SONIC":
            beat = amp
            for k in range(4):
                rad = R * (0.92 + k * 0.18) + R * 0.10 * beat * (1 + 0.35 * math.sin(t * 6 + k))
                self._add_circle_line(color, cx, cy, rad, 2, 0.20 + 0.25 * beat, t * (0.6 + 0.1 * k), t * (0.6 + 0.1 * k) + 1.8 + beat)
            # bottom equalizer
            base_y = self.bottom_rect.top - 8
            n = 46
            x0 = cx - 250
            for i in range(n):
                shape = 0.25 + 0.75 * abs(math.sin(t * 4.2 + i * 0.42) * math.cos(t * 1.7 + i * 0.13))
                h = 6 + (self.R * 0.42) * amp * shape * (0.4 + 0.6 * math.sin(math.pi * i / (n - 1)))
                x = x0 + i * 11
                pygame.draw.rect(fx, _scale(color, 0.55 + 0.45 * min(1.0, amp + 0.1)), (int(x), int(base_y - h), 6, int(h)))
                pygame.draw.rect(fx, _scale(color, 0.18), (int(x), int(base_y - 4), 6, 4))

        elif mode == "COGNITION":
            cx2, cy2 = cx, cy
            cos_t = math.cos(t * 0.08)
            sin_t = math.sin(t * 0.08)
            pts = []
            for n in self.neural_nodes:
                ang = n["ang"] + t * 0.03
                px = cx2 + R * n["rad"] * math.cos(ang) * 1.05
                py = cy2 + R * n["rad"] * math.sin(ang) * 0.92
                pts.append((px, py))
            for i, j in self.neural_edges:
                ax, ay = pts[i]
                bx, by = pts[j]
                glow = 0.16 + 0.10 * math.sin(t * 1.6 + i + j)
                pygame.draw.line(fx, _scale(color, glow), (int(ax), int(ay)), (int(bx), int(by)), 1)
            for i, (px, py) in enumerate(pts):
                n = self.neural_nodes[i]
                pulse = 0.55 + 0.45 * math.sin(t * 2.2 + n["ph"])
                sz = n["size"] * (1 + 0.25 * pulse)
                self._add_ellipse(color, px, py, sz * 2.6, sz * 2.6, 0.16 * pulse)
                self._add_ellipse(color, px, py, sz, sz, 0.55 + 0.35 * pulse)
                if i % 5 == 0:
                    self._add_ellipse((230, 255, 250), px, py, sz * 0.42, sz * 0.42, 0.9)

        elif mode == "MATRIX":
            # faint green grid
            for x in range(0, W, 88):
                pygame.draw.line(fx, _scale(color, 0.10), (x, 0), (x, H), 1)
            for y in range(0, H, 88):
                pygame.draw.line(fx, _scale(color, 0.10), (0, y), (W, y), 1)

        elif mode == "CODE":
            # faint brackets around the face
            for sx in (-1, 1):
                bx = cx + sx * R * 1.50
                pts = [(bx - sx * 20, cy - R * 0.9), (bx, cy - R * 0.9), (bx, cy + R * 0.9), (bx - sx * 20, cy + R * 0.9)]
                pygame.draw.lines(fx, _scale(color, 0.25), False, [(int(x), int(y)) for x, y in pts], 2)

        # ambient rotating arcs visible in every mode
        rot = t * 0.12
        for k in range(3):
            a0 = rot * (1 + k * 0.4) + k * 2.1
            self._add_circle_line(color, cx, cy, R * (1.70 + 0.04 * k), 1, 0.20, a0, a0 + 1.1)

        self.screen.blit(fx, (0, 0), special_flags=pygame.BLEND_RGB_ADD)

        # falling code / digital rain are drawn normally on the background
        if mode == "CODE" and self.code_pool:
            fh = 20
            for c in self.code_cols:
                total = H + 260
                y = ((t * c["speed"] + c["off"] * total) % total) - 130
                for k in range(4):
                    surf = self.code_pool[(c["idx"] + k) % len(self.code_pool)]
                    alpha = 130 - k * 30
                    if alpha <= 0:
                        continue
                    surf.set_alpha(alpha)
                    self.screen.blit(surf, (int(c["x"]), int(y - k * fh)))
        elif mode == "MATRIX" and self.matrix_pool:
            fh = 19
            for c in self.matrix_cols:
                total = H + 300
                y_head = ((t * c["speed"] + c["off"] * total) % total) - 150
                for k in range(c["len"]):
                    y = y_head - k * fh
                    if y < -fh or y > H:
                        continue
                    gi = (c["seed"] * 7 + k * 13 + int(t * 3 + c["seed"])) % len(self.matrix_pool)
                    if k == 0:
                        surf = self.matrix_pool[gi][2]
                    elif k < 3:
                        surf = self.matrix_pool[gi][1]
                    else:
                        surf = self.matrix_pool[gi][0]
                    self.screen.blit(surf, (int(c["x"]), int(y)))

    def _orb_points(self, cx, cy, radius, t, amp, wobble=1.0, phase=0.0, n=96):
        pts = []
        for i in range(n):
            a = (i / n) * math.tau
            r = radius
            r += math.sin(a * 3 + t * 1.8 + phase) * radius * 0.045 * wobble
            r += math.sin(a * 5 - t * 2.4 + phase) * radius * 0.030 * wobble
            r += math.sin(a * 2 + t * 1.1) * radius * 0.025
            r += amp * math.sin(a * 6 - t * 8.0 + phase) * radius * 0.08
            pts.append((cx + math.cos(a) * r, cy + math.sin(a) * r * (0.92 + 0.03 * math.sin(t + phase))))
        return pts

    def _draw_orb(self, t, color, amp):
        cx, cy, R = self.face_cx, self.face_cy, self.R
        fx = self.fx
        mood = self.state.get_emotion()
        mcol = MOOD_COLORS.get(mood, color)
        mix = _mix(color, mcol, 0.45)
        breath = 1.0 + 0.035 * math.sin(t * 1.4) + amp * 0.10
        bob = math.sin(t * 1.2) * 4
        cy2 = cy + bob
        try:
            self._draw_orb_inner(t, color, amp, cx, cy, cy2, R, fx, mix, breath)
        except Exception:
            pass
        return cy2, mix

    def _draw_orb_inner(self, t, color, amp, cx, cy, cy2, R, fx, mix, breath):
        # outer glow field
        for k, (sc, inten) in enumerate(((1.55,0.05),(1.30,0.08),(1.12,0.12),(1.02,0.18))):
            rr = R * sc * breath
            pts = self._orb_points(cx, cy2, rr, t, amp*0.6, wobble=0.8+0.2*k, phase=k*0.7)
            pygame.draw.polygon(fx, (*_scale(mix, inten * (1+amp*0.8)),), [(int(px),int(py)) for px,py in pts], 1)
        # filled core layers
        core_surf = pygame.Surface((int(R*3.2), int(R*3.2)), pygame.SRCALPHA)
        ox, oy = core_surf.get_width()//2, core_surf.get_height()//2
        for sc, alpha, col in ((0.98,(55,90,120),mix),(0.82,(30,70,110),_scale(mix,0.8)),(0.62,(20,55,95),_scale(mix,0.6)),(0.40,(40,120,160),_mix(mix,(180,240,255),0.35))):
            pts = self._orb_points(ox, oy, R*sc*breath, t, amp, wobble=1.0-sc*0.2, phase=sc*3)
            pygame.draw.polygon(core_surf, (*col, alpha[0]), [(int(px),int(py)) for px,py in pts])
        # inner bright nucleus
        nuc_r = int(R*0.22*(1+amp*0.8+0.08*math.sin(t*3)))
        pygame.draw.circle(core_surf, (*_mix((220,255,255), mix,0.3), 90), (ox,oy), nuc_r+18)
        pygame.draw.circle(core_surf, (*_mix((235,255,255), mix,0.2), 150), (ox,oy), nuc_r)
        # waveform ring inside orb
        pts = []
        for i in range(120):
            a = (i/120)*math.tau
            wave = math.sin(a*8 - t*6.0) * (0.04 + amp*0.18) + math.sin(a*3 + t*2.0)*0.02
            r = R*0.56*(1+wave)*breath
            pts.append((int(ox+math.cos(a)*r), int(oy+math.sin(a)*r*0.92)))
        if len(pts)>2:
            pygame.draw.lines(core_surf, (*_mix((180,255,255),mix,0.4), 130), True, pts, 2)
        # rotating arcs
        for i in range(3):
            ang = t*(0.7+i*0.25) + i*2.1
            rr = R*(0.72+i*0.12)*breath
            rect = pygame.Rect(int(ox-rr), int(oy-rr*0.92), int(rr*2), int(rr*1.84))
            pygame.draw.arc(core_surf, (*_scale(mix,0.65+0.2*i), 140), rect, ang, ang+1.5, 2)
        try:
            self.screen.blit(core_surf, (int(cx-core_surf.get_width()//2), int(cy2-core_surf.get_height()//2)), special_flags=pygame.BLEND_PREMULTIPLIED)
        except Exception:
            self.screen.blit(core_surf, (int(cx-core_surf.get_width()//2), int(cy2-core_surf.get_height()//2)))
        # outer halo
        self._add_ellipse(_mix(mix,(120,230,255),0.4), cx, cy2, R*1.18*breath, R*1.05*breath, 0.10+0.12*amp)

    def _draw_face_dynamic(self, t, color, amp):
        mode = self.state.get_mode()
        cx, cy, R = self.face_cx, self.face_cy, self.R
        fx = self.fx
        fx.fill((0, 0, 0, 0))

        # living stonic orb
        cy2, mcol = self._draw_orb(t, color, amp)
        fx.fill((0, 0, 0, 0))

        # ---------------- eyes / expression ----------------
        blink_phase = t % 5.3
        blink = 0.0
        if blink_phase < 0.16 and not self.skip_intro:
            blink = math.sin(blink_phase / 0.16 * math.pi)
        if mode == "PURGE" and (t % 1.6) < 0.07:
            blink = 0.7
        look_x = math.sin(t * 0.45) * 0.018 * R
        look_y = math.sin(t * 0.31 + 1.0) * 0.010 * R
        mood = self.state.get_emotion()
        mood_eye = {"angry": 0.62, "annoyed": 0.72, "happy": 0.80, "playful": 0.86, "warm": 0.90,
                    "caring": 0.90, "excited": 1.15, "thinking": 0.74, "sad": 0.78}.get(mood, 1.0)
        if mood in ("thinking", "sad"):
            look_y += 0.012 * R
        elif mood in ("excited", "happy", "playful"):
            look_y -= 0.006 * R
        boost = 1.0 + amp * 0.45
        glow_i = 1.0 + 0.15 * math.sin(t * 2.6) + amp * 0.5
        if getattr(self, 'avatar_img', None) is None:
            for side in (-1, 1):
                ex = cx + side * 0.345 * R + look_x
                ey = cy - 0.085 * R + look_y
                ew = 0.31 * R
                eh = max(1.6, 0.105 * R * (1.0 - blink) * mood_eye)
                for scale, inten in ((2.6, 0.10), (2.0, 0.18), (1.5, 0.34)):
                    self._add_ellipse(color, ex, ey, ew * scale * 0.5 * boost, eh * scale * 0.85 * boost, inten * glow_i)
                core = _mix(color, (240, 252, 255), 0.55 + 0.35 * amp)
                self._add_ellipse(core, ex, ey, ew * 0.5, eh * 0.52, 1.0)
                self._add_ellipse((240, 252, 255), ex - side * ew * 0.08, ey, ew * 0.20, max(1.0, eh * 0.24), 0.95)
        else:
            # subtle eye glints on HD avatar
            for side in (-1, 1):
                ex = cx + side * 0.18 * R + look_x*0.4
                ey = cy - 0.12 * R + look_y*0.4
                self._add_ellipse((255,255,255), ex, ey, 3.5, max(1.2, 2.2*(1.0-blink)), 0.25*glow_i)

        # listening/speaking waveform under orb
        my = cy2 + R*0.95
        mw = R*1.1
        n = 48
        for i in range(n):
            x = cx - mw/2 + i*(mw/n)
            rel = abs(i-n/2)/(n/2)
            h = (2 + amp*28*(1-rel**1.5)) * (0.4+0.6*abs(math.sin(t*5.0 + i*0.45)))
            col = _mix(color, mcol, 0.5)
            pygame.draw.line(self.screen, (*_scale(col,0.35+0.55*amp),), (int(x), int(my-h)), (int(x), int(my+h)), 2)

        self.screen.blit(fx, (0, 0), special_flags=pygame.BLEND_RGB_ADD)

    # ================================================================ panels
    def _update_stats(self, now):
        if now < self._sys_next:
            return
        self._sys_next = now + 0.5
        try:
            if self._psutil is None:
                import psutil  # type: ignore
                self._psutil = psutil
            ps = self._psutil
            self._sys["cpu"] = float(ps.cpu_percent(interval=None))
            self._sys["mem"] = float(ps.virtual_memory().percent)
            try:
                drive = os.environ.get("SystemDrive", "C:") + "\\" if os.name == "nt" else "/"
                self._sys["disk"] = float(ps.disk_usage(drive).percent)
            except Exception:
                self._sys["disk"] = 0.0
            try:
                bat = ps.sensors_battery()
                self._sys["battery"] = None if bat is None else float(bat.percent)
            except Exception:
                self._sys["battery"] = None
        except Exception:
            pass

    def _bar(self, x, y, w, label, value, color):
        self._text(label, (x, y), 12, TEXT_MUTED, mono=True)
        self._text(f"{value:4.0f}%", (x + w, y), 12, TEXT_MAIN, mono=True, anchor="topright")
        by = y + 17
        pygame.draw.rect(self.screen, (20, 34, 46), (int(x), int(by), int(w), 4))
        fill = int(w * clamp(value / 100.0, 0, 1))
        if fill > 0:
            col = color if value < 80 else _mix(color, (255, 80, 80), (value - 80) / 20.0)
            pygame.draw.rect(self.screen, col, (int(x), int(by), fill, 4))
            pygame.draw.rect(self.screen, _scale(col, 0.45), (int(x), int(by) + 4, fill, 1))

    def _draw_left_panel(self, t, color):
        r = self.left_rect
        self._draw_panel(r, "SYSTEM TELEMETRY", color)
        x = r.left + 16
        w = r.width - 32
        y = r.top + 42
        self._bar(x, y, w, "CPU", self._sys["cpu"], color)
        self._bar(x, y + 32, w, "MEMORY", self._sys["mem"], color)
        self._bar(x, y + 64, w, "DISK", self._sys["disk"], color)
        y += 104
        pygame.draw.line(self.screen, _scale(color, 0.22), (x, y), (x + w, y), 1)
        y += 12

        snap = self.state.snapshot()
        rows = [
            ("VOICE CORE", snap["voice_label"]),
            ("BRAIN LINK", f"ONLINE // {snap['backend']}" if snap.get("backend") else
                           ("OFFLINE // LOCAL" if snap["offline"] else "CLOUD LINKED")),
            ("TELEGRAM", "LINKED" if snap["telegram_linked"] else "STANDBY"),
            ("REMOTE UPLINK", f"ACTIVE · {snap['remote_clients']} CLIENT" if snap["remote_clients"] else "STANDBY"),
            ("CONTEXT", snap["context_text"] or "MONITORING"),
            ("GESTURE", snap["gesture_text"] or "IDLE"),
        ]
        if self._sys.get("battery") is not None:
            rows.append(("BATTERY", f"{self._sys['battery']:.0f}%"))
        for label, value in rows:
            self._text(label, (x, y), 10, TEXT_DIM, mono=True)
            self._text(value, (x + w, y), 12, TEXT_MAIN, mono=True, anchor="topright", max_w=w - 72)
            y += 24
        # mini ECG line at the bottom of the panel
        base = r.bottom - 34
        if base > y + 20:
            self._text("VITALS", (x, base - 20), 10, TEXT_DIM, mono=True)
            pts = []
            for i in range(int(w)):
                px = x + i
                ph = (i * 0.09 + t * 3.2) % 8
                v = math.sin(ph) * 3 + (12 * math.exp(-((ph - 2.0) ** 2) * 30)) - (7 * math.exp(-((ph - 2.35) ** 2) * 60))
                if snap["locked"]:
                    v *= 0.3
                pts.append((int(px), int(base - 8 + v)))
            if len(pts) > 1:
                pygame.draw.lines(self.screen, _scale(color, 0.7), False, pts, 1)

    def _draw_right_panel(self, t, color):
        r = self.right_rect
        snap = self.state.snapshot()
        title = "TASK MATRIX" if (snap["task_title"] or snap["task_active"]) else "NEURAL CORE"
        self._draw_panel(r, title, color)
        x = r.left + 16
        w = r.width - 32
        y = r.top + 42
        if snap["task_title"] or snap["task_active"]:
            self._text(snap["task_title"] or "WORKING", (x, y), 14, color, bold=True, max_w=w)
            y += 24
            prog = snap["task_progress"]
            if prog is not None:
                pygame.draw.rect(self.screen, (20, 34, 46), (int(x), int(y), int(w), 5))
                pygame.draw.rect(self.screen, color, (int(x), int(y), int(w * clamp(prog, 0, 1)), 5))
                self._text(f"{int(prog * 100):d}%", (x + w, y - 15), 10, TEXT_MUTED, mono=True, anchor="topright")
                y += 16
            y += 4
            for line in snap["task_lines"][-9:]:
                self._text("› " + truncate(line, 46), (x, y), 11, TEXT_MAIN, mono=True, max_w=w)
                y += 20
            if snap["task_active"]:
                dots = "." * (1 + int(t * 2) % 3)
                self._text("PROCESSING" + dots, (x, r.bottom - 26), 11, color, mono=True)
        else:
            # neural core idle view
            self._text("AWAITING DIRECTIVE", (x, y), 14, color, bold=True)
            y += 26
            self._text("BOSS // SAY OR TYPE A COMMAND", (x, y), 10, TEXT_DIM, mono=True, max_w=w)
            y += 26
            caps = ["AUTONOMOUS BUILDER", "SCREEN VISION", "GHOST PILOT", "CEREBRO MEMORY",
                    "PROMETHEUS SKILLS", "LOCKDOWN SENTRY", "PHONE BRIDGE", "REMOTE UPLINK"]
            for c in caps:
                self._text("▸ " + c, (x, y), 11, TEXT_MUTED, mono=True)
                y += 21
            y += 8
            pygame.draw.line(self.screen, _scale(color, 0.22), (x, y), (x + w, y), 1)
            y += 12
            self._text("RECENT", (x, y), 10, TEXT_DIM, mono=True)
            y += 18
            hist = snap["assistant_history"][-3:] or []
            for line in hist:
                for chunk in self._wrap(truncate(line, 110), self._font(11, mono=True), w - 4, 2):
                    self._text(chunk, (x, y), 11, TEXT_MUTED, mono=True)
                    y += 16
                y += 4

    @staticmethod
    def _wrap(text, font, max_w, max_lines=3):
        words = str(text).split()
        lines, cur = [], ""
        for word in words:
            cand = (cur + " " + word).strip()
            if font.size(cand)[0] <= max_w:
                cur = cand
            else:
                if cur:
                    lines.append(cur)
                cur = word
                if len(lines) >= max_lines:
                    break
        if cur and len(lines) < max_lines:
            lines.append(cur)
        if len(lines) == max_lines and len(" ".join(words)) > len(" ".join(lines)):
            lines[-1] = lines[-1][:-1] + "…"
        return lines

    def _draw_top(self, t, color):
        W, H = self.W, self.H
        snap = self.state.snapshot()
        # brand
        brand = get_persona(self.config.get("persona")).display_name.upper()
        self._text(brand, (30, 22), 26, TEXT_MAIN, bold=True)
        w0 = self._font(26, bold=True).size(brand)[0]
        self._text(f"// {APP_NAME.upper()}", (30 + w0 + 10, 32), 12, _scale(color, 0.9), mono=True)
        self._text("PROMETHEUS · CEREBRO · SENTRY", (30, 54), 10, TEXT_DIM, mono=True)

        # central mode banner
        mode = snap["mode"]
        mode_surf = self._font(30 if not self.small else 24, bold=True).render(mode, True, color)
        mx = int(self.face_cx - mode_surf.get_width() / 2)
        self.screen.blit(mode_surf, (mx, 16))
        label = MODE_LABELS.get(mode, "")
        mood = self.state.get_emotion()
        if mood and mood != "neutral":
            label = f"{label} · MOOD: {mood.upper()}"
        self._text(label, (self.face_cx, 52), 11, TEXT_MUTED, mono=True, anchor="midtop")
        # mode pills
        n = len(MODES)
        pw = 26
        total = n * pw
        x0 = int(self.face_cx - total / 2)
        for i, m in enumerate(MODES):
            active = m == mode
            mxp = x0 + i * pw
            if active:
                pygame.draw.rect(self.screen, color, (mxp, 68, pw - 4, 3))
            else:
                pygame.draw.rect(self.screen, (30, 48, 62), (mxp, 69, pw - 4, 1))

        # clock + fps
        clock = time.strftime("%H:%M:%S")
        date = time.strftime("%a %d %b %Y").upper()
        self._text(clock, (W - 30, 20), 24, TEXT_MAIN, mono=True, anchor="topright")
        self._text(date, (W - 30, 50), 10, TEXT_MUTED, mono=True, anchor="topright")
        fps_col = color if self.fps_now >= 55 else (255, 170, 60)
        self._text(f"{self.fps_now:4.0f} FPS", (W - 30, 66), 10, fps_col, mono=True, anchor="topright")
        locked = snap["locked"]
        status = "LOCKDOWN ARMED" if locked else snap["status"]
        scol = (255, 90, 60) if locked else _scale(color, 0.85)
        self._text(f"◉ {status}", (W - 130, 66), 10, scol, mono=True, anchor="topright")

    def _draw_bottom(self, t, color):
        r = self.bottom_rect
        self._draw_panel(r, "", color, alpha=190)
        snap = self.state.snapshot()
        x = r.left + 18
        w = r.width - 36
        if self.input_active:
            self._text("BOSS ▸", (x, r.top + 12), 14, color, bold=True, mono=True)
            prompt_x = x + 78
            cursor = "█" if int(t * 2.5) % 2 == 0 else " "
            typed = self.input_text + cursor
            self._text(typed, (prompt_x, r.top + 12), 15, TEXT_MAIN, mono=True, max_w=w - 100)
            self._text("ENTER: TRANSMIT   ·   ESC: CANCEL", (r.right - 18, r.top + 14), 10, TEXT_DIM,
                       mono=True, anchor="topright")
        else:
            self._text("BOSS ▸", (x, r.top + 12), 14, _scale(color, 0.75), bold=True, mono=True)
            self._text(snap["user_line"] or "—", (x + 78, r.top + 12), 14, TEXT_MUTED, mono=True, max_w=w - 100)
        self._text(f"{get_persona(self.config.get('persona')).display_name.upper()} ▸", (x, r.top + 44), 14, color, bold=True, mono=True)
        line = snap["assistant_line"] or "All systems online, Boss. Awaiting your command."
        self._text(line, (x + 96, r.top + 44), 15, TEXT_MAIN, max_w=w - 120)
        hint = "ENTER / T : COMMAND   ·   SPACE : BARGE-IN   ·   1-8 : MODE   ·   F1 : HELP   ·   F2 : SETTINGS   ·   ESC : EXIT"
        self._text(hint, (x, r.top + 80), 10, TEXT_DIM, mono=True, max_w=w)

    def _draw_help(self, color):
        W, H = self.W, self.H
        w, h = min(760, W - 80), min(520, H - 100)
        rect = pygame.Rect((W - w) // 2, (H - h) // 2, w, h)
        dim = pygame.Surface((W, H), pygame.SRCALPHA)
        dim.fill((0, 0, 0, 150))
        self.screen.blit(dim, (0, 0))
        self._draw_panel(rect, "COMMAND MATRIX // HELP", color, alpha=240)
        lines = [
            ("SAY / TYPE", ""),
            ("Chikki, screen dekho aur samjhao", "screen vision analysis"),
            ("Chikki, ek game banao", "autonomous project builder"),
            ("Chikki, ek Android/web app banao", "web / PWA app builder"),
            ("Chikki, I want to code today", "coding workspace + focus music"),
            ("Chikki, learn how to <skill>", "Prometheus hot-load skill"),
            ("Chikki, initiate lockdown protocol", "sentry lockdown + webcam alert"),
            ("Chikki, remote access qr", "phone remote over LAN"),
            ("Chikki, dictation on / band", "voice typing to keyboard"),
            ("Chikki, remember ... / recall ...", "Cerebro memory graph"),
            ("Chikki, gesture control on", "touchless gestures"),
        ]
        y = rect.top + 46
        for left, right in lines:
            if right:
                self._text(left, (rect.left + 20, y), 12, TEXT_MAIN, mono=True, max_w=int(w * 0.58))
                self._text(right, (rect.right - 20, y), 11, TEXT_MUTED, mono=True, anchor="topright")
                y += 25
            else:
                self._text(left, (rect.left + 20, y), 11, color, bold=True, mono=True)
                y += 22
        y += 6
        self._text("MODE HOTKEYS (1-8)", (rect.left + 20, y), 11, color, bold=True, mono=True)
        y += 24
        for i, m in enumerate(MODES):
            col = i % 4
            row = i // 4
            self._text(f"{i + 1} · {m}", (rect.left + 20 + col * (w - 40) // 4, y + row * 24), 12, TEXT_MAIN, mono=True)
        self._text("F1 / ESC : close help", (rect.right - 20, rect.bottom - 26), 10, TEXT_DIM, mono=True, anchor="topright")

    def _poll_updater(self, now):
        if now < self._update_next:
            return
        self._update_next = now + 2.0
        self._apply_config_window()
        updater = getattr(self.core, "updater", None) if self.core is not None else None
        if updater is None:
            return
        try:
            snap = updater.snapshot()
        except Exception:
            return
        if snap.get("available"):
            self.update_notice = snap
            state = str(snap.get("download_state") or "idle")
            if (state == "idle" and not snap.get("downloaded")
                    and bool(self.config.get("auto_update", True))):
                updater.download()
        elif snap.get("checked"):
            self.update_notice = None

    def _apply_config_window(self):
        if self.fullscreen:
            return
        try:
            w = int(self.config.get("hud_width") or self.W)
            h = int(self.config.get("hud_height") or self.H)
        except (TypeError, ValueError):
            return
        if (w, h) == (self.W, self.H):
            return
        try:
            self.screen = pygame.display.set_mode((w, h), pygame.RESIZABLE)
            self.W, self.H = self.screen.get_size()
            self._pre_render()
        except Exception as exc:
            if self.log:
                self.log.warning("Window resize failed: %s", exc)

    def _draw_update_popup(self, color):
        notice = self.update_notice
        if not notice:
            return
        W, H = self.W, self.H
        w, h = min(560, W - 120), 70
        rect = pygame.Rect((W - w) // 2, H - h - 100, w, h)
        self._draw_panel(rect, "UPDATE AVAILABLE", color, alpha=234)
        self._text(f"v{notice.get('current')}  ->  v{notice.get('latest')}", (rect.left + 16, rect.top + 30),
                   15, TEXT_MAIN, bold=True, mono=True)
        state = str(notice.get("download_state") or "idle")
        if state == "downloading":
            hint = "DOWNLOADING... please wait"
        elif state == "ready" or notice.get("downloaded"):
            hint = "Y : INSTALL UPDATE    ·    U : RE-DOWNLOAD"
        elif state == "error":
            hint = f"download failed: {str(notice.get('download_error'))[:46]}    ·    U : RETRY"
        else:
            hint = "U : DOWNLOAD UPDATE"
        self._text(hint, (rect.left + 16, rect.top + 48), 10, TEXT_MUTED, mono=True)

    def _draw_intro(self, t):
        elapsed = t
        total = 2.2
        if elapsed >= total or self.skip_intro:
            return
        p = elapsed / total
        ov = pygame.Surface((self.W, self.H), pygame.SRCALPHA)
        ov.fill((2, 5, 9, int(255 * max(0.0, 1.0 - p) ** 0.6)))
        self.screen.blit(ov, (0, 0))
        color = self._get_display_color()
        cx, cy = self.W // 2, self.H // 2
        radius = int(self.R * (0.3 + 2.2 * p))
        for k in range(3):
            rr = max(10, radius - k * 16)
            pygame.draw.circle(self.screen, _scale(color, 0.25 + 0.2 * k), (cx, cy), rr, 1)
        boot = ["INDIAYA CORE // BOOT", "CEREBRO MEMORY LINK", "PROMETHEUS RUNTIME", "HOLOGRAPHIC INTERFACE"]
        lines = boot[: max(1, int(p * 4) + 1)]
        self._text(APP_NAME.upper(), (cx, cy - 54), 46, TEXT_MAIN, bold=True, anchor="midtop")
        self._text("ULTRA PERSONAL AI // VANI + CHIKKI", (cx, cy + 4), 13, color, mono=True, anchor="midtop")
        for i, line in enumerate(lines):
            self._text(f"[ OK ] {line}", (cx - 140, cy + 44 + i * 20), 11, TEXT_MUTED, mono=True)
        bar_w = 320
        pygame.draw.rect(self.screen, (20, 36, 48), (cx - bar_w // 2, cy + 146, bar_w, 4))
        pygame.draw.rect(self.screen, color, (cx - bar_w // 2, cy + 146, int(bar_w * p), 4))

    # ================================================================== cycle
    def _get_display_color(self):
        mode = self.state.get_mode()
        target = MODE_COLORS.get(mode, MODE_COLORS["COGNITION"])
        dt = min(0.1, max(0.001, time.monotonic() - self._last_frame))
        k = clamp(dt * 8.0, 0.0, 1.0)
        for i in range(3):
            self.display_color[i] += (target[i] - self.display_color[i]) * k
        return tuple(int(c) for c in self.display_color)

    def _update_audio_label(self):
        try:
            self.state.set_voice_label(self.audio.gender, self.audio.rate)
        except Exception:
            pass

    def _render(self, t):
        color = self._get_display_color()
        mode = self.state.get_mode()
        if mode != self._last_mode:
            self._last_mode = mode
            self.flash = 1.0
        amp = float(self.audio.amplitude) if self.audio is not None else 0.0
        if amp < 0.015:
            amp = 0.0

        self.screen.blit(self.bg, (0, 0))
        self._draw_mode_bg(t, color, amp)
        self._draw_face_dynamic(t, color, amp)
        self.screen.blit(self.scanlines, (0, 0))
        # vignette corners
        self._draw_top(t, color)
        self._draw_left_panel(t, color)
        self._draw_right_panel(t, color)
        self._draw_bottom(t, color)
        if self.show_help:
            self._draw_help(color)
        self._draw_update_popup(color)
        if not self.skip_intro:
            self._draw_intro(t - (self.boot_time - self.start_time))
        # mode-change flash
        if self.flash > 0.01:
            fl = pygame.Surface((self.W, self.H), pygame.SRCALPHA)
            fl.fill((*color, int(60 * self.flash)))
            self.screen.blit(fl, (0, 0))
            self.flash *= 0.86

    def _on_submit(self, text):
        text = (text or "").strip()
        self.input_text = ""
        self.input_active = False
        if not text:
            return
        self.state.set_user(text)
        self._busy_text = "PROCESSING"

        def worker():
            try:
                if self.core is not None:
                    result = self.core.handle_command(text, source="hud")
                    if isinstance(result, dict) and result.get("intent") == "settings":
                        self.settings.open = True
            except Exception as exc:
                if self.log:
                    self.log.exception("HUD submit failed: %s", exc)
            finally:
                self._busy_text = ""

        self.submit_thread = threading.Thread(target=worker, name="ChikkiHudSubmit", daemon=True)
        self.submit_thread.start()

    def _handle_event(self, event):
        if event.type == pygame.QUIT:
            self.running = False
            return
        if event.type == pygame.VIDEORESIZE:
            w = max(760, min(3840, event.w))
            h = max(520, min(2160, event.h))
            try:
                self.screen = pygame.display.set_mode((w, h), pygame.RESIZABLE)
                self.W, self.H = self.screen.get_size()
                self._pre_render()
                self.config.set("hud_width", self.W, persist=False)
                self.config.set("hud_height", self.H, persist=False)
            except Exception:
                pass
            return
        if self.settings.open:
            if event.type == pygame.KEYDOWN:
                self.settings.handle_key(event)
            return
        if event.type == pygame.KEYDOWN:
            if self.input_active:
                if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self._on_submit(self.input_text)
                elif event.key == pygame.K_ESCAPE:
                    self.input_active = False
                    self.input_text = ""
                elif event.key == pygame.K_BACKSPACE:
                    self.input_text = self.input_text[:-1]
                elif event.unicode and event.unicode.isprintable() and len(self.input_text) < 400:
                    if event.key != pygame.K_TAB:
                        self.input_text += event.unicode
                return
            if event.key == pygame.K_ESCAPE:
                if self.show_help:
                    self.show_help = False
                else:
                    self.running = False
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SLASH, pygame.K_t):
                self.input_active = True
                self.input_text = ""
                self.show_help = False
                if self.audio is not None and self.audio.is_speaking:
                    self.audio.stop()
            elif event.key == pygame.K_F1:
                self.show_help = not self.show_help
            elif event.key == pygame.K_F2:
                self.settings.toggle()
            elif event.key == pygame.K_F11:
                self._toggle_fullscreen()
            elif event.key == pygame.K_SPACE:
                if self.audio is not None and self.audio.is_speaking:
                    self.audio.stop()
            elif pygame.K_1 <= event.key <= pygame.K_8:
                mode = MODES[event.key - pygame.K_1]
                if self.core is not None and hasattr(self.core, "set_mode"):
                    self.core.set_mode(mode)
                else:
                    self.state.set_mode(mode)
                self.flash = 0.8
            elif event.key == pygame.K_m:
                if self.audio is not None:
                    self.audio.set_enabled(not self.audio.enabled)
                    self.state.set_status("AUDIO " + ("ON" if self.audio.enabled else "MUTED"))
            elif event.key == pygame.K_u and self.update_notice:
                updater = getattr(self.core, "updater", None) if self.core is not None else None
                if updater is not None:
                    updater.download()
            elif event.key == pygame.K_y and self.update_notice:
                updater = getattr(self.core, "updater", None) if self.core is not None else None
                if updater is not None and (self.update_notice.get("downloaded")
                                            or self.update_notice.get("download_state") == "ready"):
                    updater.install()
            elif event.key == pygame.K_F5:
                self._update_audio_label()

    def _toggle_fullscreen(self):
        try:
            self.fullscreen = not self.fullscreen
            if self.fullscreen:
                self.screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
            else:
                self.screen = pygame.display.set_mode(
                    (int(self.config.hud_width or 1280), int(self.config.hud_height or 800)), pygame.RESIZABLE)
            self.W, self.H = self.screen.get_size()
            self._pre_render()
        except Exception:
            pass

    def capture(self, path):
        try:
            directory = os.path.dirname(os.path.abspath(path))
            if directory:
                os.makedirs(directory, exist_ok=True)
            pygame.image.save(self.screen, str(path))
            return True
        except Exception:
            return False

    def run(self, max_frames: int | None = None, screenshot_path: str | None = None, quit_event=None):
        frame = 0
        while self.running:
            for event in pygame.event.get():
                self._handle_event(event)
            if not self.running:
                break
            if quit_event is not None and quit_event.is_set():
                self.running = False
                break
            now = time.monotonic()
            t = now - self.start_time
            self._update_stats(now)
            self._poll_updater(now)
            try:
                self._render(t)
            except Exception as exc:
                self.render_errors += 1
                if self.log:
                    self.log.exception("HUD render error: %s", exc)
            if self.settings.open:
                try:
                    self.settings.tick(1.0 / max(1, self.fps_limit))
                    self.settings.draw(self)
                except Exception as exc:
                    self.render_errors += 1
                    if self.log:
                        self.log.exception("Settings render error: %s", exc)
            pygame.display.flip()
            elapsed_frame = now - self._last_frame
            self._last_frame = now
            if elapsed_frame > 0:
                inst = 1.0 / elapsed_frame
                self.fps_now = 0.9 * self.fps_now + 0.1 * inst if frame > 2 else inst
            self.clock.tick(self.fps_limit)
            frame += 1
            if max_frames is not None and frame >= max_frames:
                break
        if screenshot_path:
            self.capture(screenshot_path)
        return frame

    def close(self):
        try:
            self.config.save()
        except Exception:
            pass
        try:
            updater = getattr(self.core, "updater", None) if self.core is not None else None
            if (updater is not None and bool(self.config.get("auto_install_update", True))
                    and updater.download_state == "ready" and updater.download_path):
                updater.install()
        except Exception as exc:
            if self.log:
                self.log.warning("Could not launch the downloaded update: %s", exc)
        try:
            pygame.quit()
        except Exception:
            pass
