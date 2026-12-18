"""Screen Vision: capture, heuristic analysis, OCR/error detection and LLM vision."""
from __future__ import annotations

import os
import re
import shutil
import time
from pathlib import Path

import numpy as np
from PIL import Image

from .utils import is_wsl, run_cmd, to_windows_path, truncate, which_any, windows_temp_dir

ERROR_PATTERNS = [
    r"Traceback \(most recent call last\)",
    r"\b[A-Za-z_]*(?:Error|Exception)\b:.*",
    r"ModuleNotFoundError:.*",
    r"SyntaxError:.*",
    r"ReferenceError:.*",
    r"TypeError:.*",
    r"\berror\s+(?:TS|CS|E[0-9]+|LNK)\d+.*",
    r"Build failed.*",
    r"FAILED\b.*",
    r"ERR!.*",
    r"Segmentation fault.*",
    r"panic:.*",
    r"fatal:.*",
    r"undefined reference.*",
    r"Cannot find module.*",
    r"command not found.*",
]

CAPTURE_SCRIPT = r"""
param([Parameter(Mandatory=$true)][string]$Out)
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
$bmp.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose()
$bmp.Dispose()
"""


def analyze_image_stats(img) -> dict:
    """Heuristic visual summary of a PIL image (works fully offline)."""
    try:
        small = img.convert("RGB").resize((160, 90))
        arr = np.asarray(small, dtype=np.float32) / 255.0
    except Exception as exc:
        return {"error": str(exc), "description": "The image could not be analyzed."}
    gray = arr[..., 0] * 0.299 + arr[..., 1] * 0.587 + arr[..., 2] * 0.114
    brightness = float(gray.mean())
    contrast = float(gray.std())
    gx = float(np.abs(np.diff(gray, axis=1)).mean())
    gy = float(np.abs(np.diff(gray, axis=0)).mean())
    edge_density = gx + gy
    saturation = float((arr.max(axis=-1) - arr.min(axis=-1)).mean())
    dark_ratio = float((gray < 0.20).mean())
    bright_ratio = float((gray > 0.82).mean())
    row_profile = np.abs(np.diff(gray, axis=0)).mean(axis=1)
    row_texture = float(row_profile.std())
    mean_rgb = arr.reshape(-1, 3).mean(axis=0)
    r, g, b = [float(x) for x in mean_rgb]
    if brightness < 0.22:
        light = "dark-themed"
    elif brightness > 0.62:
        light = "bright, light-themed"
    else:
        light = "mid-tone"
    if saturation > 0.34 and edge_density > 0.10:
        content = "colorful, high-motion content such as a game, video, or design canvas"
    elif brightness < 0.28 and (row_texture > 0.035 or edge_density > 0.055):
        content = "a dark interface with dense text rows, likely a code editor, IDE or terminal"
    elif brightness > 0.55 and row_texture > 0.03:
        content = "a light interface with document or web-page style text rows"
    elif saturation < 0.10 and edge_density < 0.035:
        content = "a mostly empty or uniform screen"
    elif b > r * 1.10 and b > g * 1.02:
        content = "a cool blue-toned desktop or browser window"
    else:
        content = "a mixed desktop interface with windows and text"
    if bright_ratio > 0.35 and dark_ratio < 0.2:
        accent = "mostly light areas"
    elif dark_ratio > 0.5:
        accent = "mostly dark areas"
    else:
        accent = "balanced light and dark areas"
    description = (f"The screen is {light} ({brightness * 100:.0f}% average brightness) with {accent}, "
                   f"saturation {saturation:.2f}, edge activity {edge_density:.2f}; it looks like {content}.")
    return {
        "brightness": round(brightness, 3), "brightness_pct": round(brightness * 100, 1),
        "contrast": round(contrast, 3), "edge_density": round(edge_density, 4),
        "saturation": round(saturation, 3), "dark_ratio": round(dark_ratio, 3),
        "row_texture": round(row_texture, 4), "mean_rgb": [round(r, 3), round(g, 3), round(b, 3)],
        "description": description,
    }


def scan_errors(text: str, limit: int = 6):
    """Find error-like lines in OCR / screen text."""
    found = []
    seen = set()
    if not text:
        return found
    for line in str(text).splitlines():
        line = line.strip()
        if not line or len(line) > 300:
            continue
        for pat in ERROR_PATTERNS:
            try:
                if re.search(pat, line, flags=re.I):
                    key = line[:120]
                    if key not in seen:
                        seen.add(key)
                        found.append(line[:200])
                    break
            except Exception:
                continue
        if len(found) >= limit:
            break
    return found


class ScreenVision:
    def __init__(self, config, state=None, control=None, brain=None, logger=None):
        self.config = config
        self.state = state
        self.control = control
        self.brain = brain
        self.log = logger
        self.last_capture_path = None

    # ------------------------------------------------------------ capture
    def _ps_capture(self):
        if not (is_wsl() or os.name == "nt"):
            return None
        ps = which_any(["powershell.exe", "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"])
        if not ps:
            return None
        tmp = windows_temp_dir()
        script = os.path.join(tmp, "_chikki_capture.ps1")
        out_name = f"chikki_capture_{int(time.time() * 1000)}.png"
        out_path = os.path.join(tmp, out_name)
        try:
            with open(script, "w", encoding="utf-8") as fh:
                fh.write(CAPTURE_SCRIPT)
            script_win = to_windows_path(script)
            out_win = to_windows_path(out_path)
            if not script_win or not out_win:
                return None
            res = run_cmd([ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script_win, "-Out", out_win],
                          timeout=20)
            if res["ok"] and os.path.exists(out_path) and os.path.getsize(out_path) > 100:
                dest = Path(self.config.captures_dir) / f"screen_{time.strftime('%Y%m%d_%H%M%S')}.png"
                shutil.copyfile(out_path, dest)
                try:
                    os.remove(out_path)
                except Exception:
                    pass
                return str(dest)
        except Exception as exc:
            if self.log:
                self.log.debug("PowerShell capture failed: %s", exc)
        return None

    def capture(self, monitor: int = 1):
        """Capture the primary screen. Returns {ok, path, width, height, backend, error}."""
        ts = time.strftime("%Y%m%d_%H%M%S")
        path = str(Path(self.config.captures_dir) / f"screen_{ts}.png")
        errors = []
        # 1) mss
        try:
            import mss  # type: ignore
            with mss.mss() as sct:
                mons = sct.monitors
                if len(mons) <= 1:
                    target = mons[0]
                else:
                    target = mons[monitor] if 0 < monitor < len(mons) else mons[1]
                shot = sct.grab(target)
                img = Image.frombytes("RGB", shot.size, shot.rgb)
                img.save(path)
                self.last_capture_path = path
                return {"ok": True, "path": path, "width": shot.size[0], "height": shot.size[1],
                        "backend": "mss", "error": ""}
        except Exception as exc:
            errors.append(f"mss: {exc}")
        # 2) PIL ImageGrab
        try:
            from PIL import ImageGrab
            img = ImageGrab.grab()
            if img is None:
                raise RuntimeError("no image returned")
            if img.mode != "RGB":
                img = img.convert("RGB")
            img.save(path)
            self.last_capture_path = path
            return {"ok": True, "path": path, "width": img.width, "height": img.height,
                    "backend": "imagegrab", "error": ""}
        except Exception as exc:
            errors.append(f"imagegrab: {exc}")
        # 3) PowerShell GDI capture (Windows / WSL)
        ps_path = self._ps_capture()
        if ps_path:
            self.last_capture_path = ps_path
            try:
                with Image.open(ps_path) as im:
                    w, h = im.size
            except Exception:
                w = h = 0
            return {"ok": True, "path": ps_path, "width": w, "height": h, "backend": "powershell", "error": ""}
        return {"ok": False, "path": "", "error": "; ".join(errors) or "no capture backend available"}

    def capture_webcam(self, camera_index: int = 0):
        """Capture one frame from webcam. Returns {ok, path, width, height, backend, error}."""
        ts = time.strftime("%Y%m%d_%H%M%S")
        path = str(Path(self.config.captures_dir) / f"webcam_{ts}.png")
        try:
            import cv2  # type: ignore
            cap = cv2.VideoCapture(int(camera_index))
            if not cap or not cap.isOpened():
                try: cap.release()
                except Exception: pass
                raise RuntimeError("webcam not available")
            frame = None
            for _ in range(8):
                ok, frame = cap.read()
                if ok and frame is not None:
                    break
                time.sleep(0.05)
            cap.release()
            if frame is None:
                raise RuntimeError("could not read webcam frame")
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            img = Image.fromarray(rgb)
            img.save(path)
            self.last_capture_path = path
            return {"ok": True, "path": path, "width": img.width, "height": img.height, "backend": "opencv", "error": ""}
        except Exception as exc:
            return {"ok": False, "path": "", "error": str(exc)}

    def analyze_image(self, image_path: str, prompt: str = "Describe this image."):
        """Analyze an image file (webcam/screen) with heuristics and optional LLM vision."""
        try:
            img = Image.open(image_path).convert("RGB")
        except Exception as exc:
            return {"ok": False, "output": f"Could not open image, Boss: {exc}", "error": str(exc)}
        stats = analyze_image_stats(img)
        text = self.ocr(img)
        llm = self._llm_vision(image_path, prompt, stats, text)
        parts = [f"Image analyzed, Boss ({os.path.basename(image_path)}).", stats.get("description", "")]
        if llm:
            parts.append(llm)
        elif text:
            parts.append("Visible text: " + truncate(text.replace(chr(10), ' '), 220))
        reply = " ".join([p for p in parts if p]).strip()
        data = {"path": image_path, "stats": stats, "ocr_excerpt": truncate(text, 800), "llm": llm}
        return {"ok": True, "output": reply, "reply": reply, "error": "", "data": data}

    # --------------------------------------------------------------- OCR
    def ocr(self, img) -> str:
        try:
            import pytesseract  # type: ignore
            if not which_any("tesseract") and os.name != "nt":
                return ""
            return str(pytesseract.image_to_string(img))[:6000]
        except Exception:
            return ""

    # ------------------------------------------------------------ analyze
    def analyze(self, prompt: str | None = None, image_path: str | None = None, window: str | None = None):
        cap = {"ok": False, "path": "", "error": ""}
        if image_path:
            cap = {"ok": os.path.exists(image_path), "path": image_path, "error": "" if os.path.exists(image_path) else "image not found"}
        else:
            cap = self.capture()
        if window is None:
            window = ""
            if self.control is not None:
                try:
                    window = self.control.active_window() or ""
                except Exception:
                    window = ""
        if not cap.get("ok"):
            msg = f"Boss, screen capture is unavailable right now ({truncate(cap.get('error', 'unknown error'), 120)})."
            if window:
                msg += f" I can still see the active window: '{window}'."
            return {"ok": False, "output": msg, "error": cap.get("error", ""), "data": {"window": window}}
        path = cap["path"]
        self.last_capture_path = path
        try:
            with Image.open(path) as im:
                im = im.convert("RGB")
                stats = analyze_image_stats(im)
                ocr_text = self.ocr(im)
        except Exception as exc:
            return {"ok": False, "output": f"Boss, I captured the screen but couldn't analyze it: {exc}",
                    "error": str(exc), "data": {"path": path, "window": window}}
        errors = scan_errors(ocr_text)
        if window:
            errors = scan_errors(window + "\n" + ocr_text)
        desc = stats.get("description", "")
        provider = "heuristic"
        # LLM vision
        if self.brain is not None and not getattr(self.brain, "offline", True):
            ask = ("Look at Boss's screen and describe in 1-3 concise sentences what application is open, "
                   "what Boss is doing, and any visible errors or issues. Address Boss directly. "
                   "No markdown. If there is an error, name it and give the fix.")
            if prompt:
                ask += f" Boss's specific question: {prompt}"
            if ocr_text:
                ask += f" OCR text excerpt: {truncate(ocr_text, 900)}"
            res = self.brain.analyze_image(path, ask)
            if res.get("ok") and res.get("text"):
                desc = res["text"]
                provider = res.get("provider", "vision")
        parts = []
        if window:
            parts.append(f"Active window is '{truncate(window, 80)}'.")
        parts.append(desc)
        if errors:
            parts.append("Possible error on screen: " + " | ".join(truncate(e, 100) for e in errors[:3]))
        text = "Boss, " + " ".join(parts)
        if provider == "heuristic":
            text += " (Offline visual analysis — add a Gemini key for deeper screen reasoning.)"
        result = {
            "ok": True, "output": text,
            "data": {"path": path, "window": window, "stats": stats, "errors": errors,
                     "provider": provider, "ocr_chars": len(ocr_text)},
        }
        if self.state is not None:
            try:
                self.state.set_context("SCREEN ANALYSIS")
            except Exception:
                pass
        return result
