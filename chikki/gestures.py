"""Touchless spatial gesture control (OpenCV hand tracking, no mediapipe required)."""
from __future__ import annotations

import math
import threading
import time
from collections import deque
from dataclasses import dataclass

from .utils import clamp


@dataclass
class HandSample:
    fingers: int = 0
    cx: float = 0.0
    cy: float = 0.0
    frame_w: int = 640
    frame_h: int = 480
    present: bool = False
    area: float = 0.0


class GestureInterpreter:
    """Pure gesture state machine (unit-testable without a camera)."""

    def __init__(self, wake_hold=1.4, lock_hold=1.6, swipe_distance=0.18, swipe_window=0.50,
                 volume_step=0.055, wake_cooldown=4.0, lock_cooldown=5.0, swipe_cooldown=1.0,
                 volume_cooldown=0.22):
        self.wake_hold = wake_hold
        self.lock_hold = lock_hold
        self.swipe_distance = swipe_distance
        self.swipe_window = swipe_window
        self.volume_step = volume_step
        self.wake_cooldown = wake_cooldown
        self.lock_cooldown = lock_cooldown
        self.swipe_cooldown = swipe_cooldown
        self.volume_cooldown = volume_cooldown
        self._history = deque(maxlen=120)
        self._wake_since = None
        self._wake_anchor = None
        self._fist_since = None
        self._last_wake = -999.0
        self._last_lock = -999.0
        self._last_swipe = -999.0
        self._last_volume = -999.0
        self._vol_ref_y = None
        self._clear_hold()

    def _clear_hold(self):
        self._wake_since = None
        self._wake_anchor = None
        self._fist_since = None

    def reset(self):
        self._history.clear()
        self._clear_hold()
        self._vol_ref_y = None

    def feed(self, sample: HandSample | None, now: float | None = None):
        now = time.monotonic() if now is None else float(now)
        events = []
        if sample is None or not sample.present:
            self._history.clear()
            self._clear_hold()
            self._vol_ref_y = None
            return events

        x, y, fingers = clamp(sample.cx, 0.0, 1.0), clamp(sample.cy, 0.0, 1.0), int(sample.fingers)
        self._history.append((now, x, y, fingers))

        # ---------------- wake: open palm held still ----------------
        if fingers >= 4:
            if self._wake_since is None:
                self._wake_since = now
                self._wake_anchor = (x, y)
            else:
                ax, ay = self._wake_anchor
                if abs(x - ax) > 0.10 or abs(y - ay) > 0.12:
                    self._wake_since = now
                    self._wake_anchor = (x, y)
            if (now - self._wake_since) >= self.wake_hold and (now - self._last_wake) >= self.wake_cooldown:
                events.append("wake")
                self._last_wake = now
                self._wake_since = now
                self._wake_anchor = (x, y)
        else:
            self._wake_since = None
            self._wake_anchor = None

        # ---------------- lock: closed fist held ----------------
        if fingers <= 1:
            if self._fist_since is None:
                self._fist_since = now
            if (now - self._fist_since) >= self.lock_hold and (now - self._last_lock) >= self.lock_cooldown:
                events.append("lock")
                self._last_lock = now
                self._fist_since = now
        else:
            self._fist_since = None

        # ---------------- volume: two fingers moved up / down ----------------
        if fingers == 2:
            if self._vol_ref_y is None:
                self._vol_ref_y = y
            else:
                dy = y - self._vol_ref_y
                if abs(dy) >= self.volume_step and (now - self._last_volume) >= self.volume_cooldown:
                    if dy < 0:
                        events.append("volume_up")
                    else:
                        events.append("volume_down")
                    self._last_volume = now
                    self._vol_ref_y = y
        else:
            self._vol_ref_y = None

        # ---------------- swipe: horizontal hand travel ----------------
        if fingers >= 1 and (now - self._last_swipe) >= self.swipe_cooldown:
            recent = [h for h in self._history if (now - h[0]) <= self.swipe_window]
            if len(recent) >= 2:
                t0, x0, y0, _ = recent[0]
                dx = x - x0
                dy_total = abs(y - y0)
                if abs(dx) >= self.swipe_distance and dy_total <= 0.16 and (now - t0) >= 0.06:
                    events.append("next" if dx > 0 else "prev")
                    self._last_swipe = now
                    self._history.clear()
                    self._clear_hold()
                    self._vol_ref_y = None
        return events


class SkinHandDetector:
    """OpenCV skin-segmentation + convexity-defect finger counter."""

    def __init__(self):
        try:
            import cv2  # type: ignore
            import numpy as np  # type: ignore
        except Exception as exc:
            raise RuntimeError(f"OpenCV not available: {exc}")
        self.cv2 = cv2
        self.np = np

    def detect(self, frame) -> HandSample:
        cv2, np = self.cv2, self.np
        try:
            if frame is None:
                return HandSample(present=False)
            h, w = frame.shape[:2]
            small = cv2.resize(frame, (320, 240))
            small = cv2.flip(small, 1)
            blurred = cv2.GaussianBlur(small, (7, 7), 0)
            ycrcb = cv2.cvtColor(blurred, cv2.COLOR_BGR2YCrCb)
            mask = cv2.inRange(ycrcb, np.array([0, 133, 77], dtype=np.uint8),
                               np.array([255, 173, 127], dtype=np.uint8))
            kernel = np.ones((5, 5), np.uint8)
            mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel, iterations=2)
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
            mask = cv2.dilate(mask, kernel, iterations=1)
            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if not contours:
                return HandSample(present=False)
            contour = max(contours, key=cv2.contourArea)
            area = float(cv2.contourArea(contour))
            if area < 1800:
                return HandSample(present=False)
            m = cv2.moments(contour)
            if m["m00"] <= 0:
                return HandSample(present=False)
            cx = (m["m10"] / m["m00"]) / 320.0
            cy = (m["m01"] / m["m00"]) / 240.0
            fingers = 1
            try:
                hull_idx = cv2.convexHull(contour, returnPoints=False)
                if hull_idx is not None and len(hull_idx) > 3:
                    defects = cv2.convexityDefects(contour, hull_idx)
                    far = 0
                    if defects is not None:
                        for i in range(defects.shape[0]):
                            s, e, f, d = defects[i, 0]
                            depth = d / 256.0
                            if depth < 16:
                                continue
                            start = contour[s][0]
                            end = contour[e][0]
                            far_pt = contour[f][0]
                            a = math.hypot(end[0] - start[0], end[1] - start[1])
                            b = math.hypot(far_pt[0] - start[0], far_pt[1] - start[1])
                            c = math.hypot(end[0] - far_pt[0], end[1] - far_pt[1])
                            if b * c == 0:
                                continue
                            cos_angle = (b * b + c * c - a * a) / (2 * b * c)
                            angle = math.acos(clamp(cos_angle, -1.0, 1.0))
                            if angle <= math.radians(88) and depth > 20:
                                far += 1
                    fingers = int(clamp(far + 1, 1, 5))
            except Exception:
                fingers = 1
            return HandSample(fingers=fingers, cx=cx, cy=cy, frame_w=w, frame_h=h, present=True, area=area)
        except Exception:
            return HandSample(present=False)

    def draw_overlay(self, frame, sample: HandSample, label: str = ""):
        cv2 = self.cv2
        try:
            if sample.present:
                h, w = frame.shape[:2]
                px, py = int(sample.cx * w), int(sample.cy * h)
                cv2.circle(frame, (px, py), 10, (0, 230, 200), 2)
                cv2.putText(frame, f"FINGERS {sample.fingers}", (12, 30), cv2.FONT_HERSHEY_SIMPLEX,
                            0.7, (0, 230, 200), 2)
            if label:
                cv2.putText(frame, f"GESTURE: {label}", (12, 62), cv2.FONT_HERSHEY_SIMPLEX,
                            0.7, (255, 180, 40), 2)
        except Exception:
            pass
        return frame


class GestureController:
    """Background camera thread dispatching spatial gestures to the core."""

    def __init__(self, config, core=None, logger=None, camera_factory=None):
        self.config = config
        self.core = core
        self.log = logger
        self.camera_factory = camera_factory
        self.active = False
        self.last_error = ""
        self.last_gesture = ""
        self._stop_evt = threading.Event()
        self._thread = None
        self._cap = None
        self.interpreter = GestureInterpreter()
        self._show_preview = False

    def _open_camera(self):
        index = int(self.config.get("gesture_camera_index") or 0)
        if self.camera_factory is not None:
            try:
                return self.camera_factory(index)
            except Exception as exc:
                self.last_error = f"camera factory failed: {exc}"
                return None
        try:
            import cv2  # type: ignore
        except Exception as exc:
            self.last_error = f"OpenCV not installed: {exc}"
            return None
        try:
            cap = cv2.VideoCapture(index)
            if not cap or not cap.isOpened():
                try:
                    cap.release()
                except Exception:
                    pass
                self.last_error = "No camera detected for gesture control"
                return None
            try:
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                cap.set(cv2.CAP_PROP_FPS, 15)
            except Exception:
                pass
            return cap
        except Exception as exc:
            self.last_error = f"Could not open camera: {exc}"
            return None

    def start(self):
        if self.active:
            return {"ok": True, "output": "Gesture control is already active, Boss."}
        try:
            import cv2  # noqa: F401
        except Exception as exc:
            self.last_error = f"OpenCV not installed: {exc}"
            return {"ok": False, "output": "", "error": self.last_error}
        self.last_error = ""
        cap = self._open_camera()
        if cap is None:
            return {"ok": False, "output": "", "error": self.last_error or "No camera available"}
        try:
            self.detector = SkinHandDetector()
        except Exception as exc:
            try:
                cap.release()
            except Exception:
                pass
            self.last_error = str(exc)
            return {"ok": False, "output": "", "error": self.last_error}
        self._cap = cap
        self._stop_evt.clear()
        self.interpreter.reset()
        self.active = True
        self._thread = threading.Thread(target=self._loop, name="ChikkiGestures", daemon=True)
        self._thread.start()
        return {"ok": True, "output": "Spatial gesture control online, Boss. Open palm wakes me, fist locks the PC, "
                                      "swipes switch tracks, and two fingers adjust volume."}

    def stop(self):
        self._stop_evt.set()
        self.active = False
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None
        self._release()
        return {"ok": True, "output": "Gesture control offline, Boss."}

    def _release(self):
        cap, self._cap = self._cap, None
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass

    def _loop(self):
        cap = self._cap
        preview = bool(self.config.get("gesture_preview", False))
        try:
            while not self._stop_evt.is_set():
                try:
                    ok, frame = cap.read()
                except Exception as exc:
                    self.last_error = f"camera read failed: {exc}"
                    break
                if not ok or frame is None:
                    time.sleep(0.05)
                    continue
                sample = self.detector.detect(frame)
                events = self.interpreter.feed(sample, time.monotonic())
                for ev in events:
                    self.last_gesture = ev
                    self._dispatch(ev)
                if preview:
                    try:
                        import cv2  # type: ignore
                        self.detector.draw_overlay(frame, sample, self.last_gesture)
                        cv2.imshow("Chikki Gesture Vision", frame)
                        if cv2.waitKey(1) & 0xFF == 27:
                            break
                    except Exception:
                        preview = False
                else:
                    time.sleep(0.02)
        finally:
            self._release()
            self.active = False
            if preview:
                try:
                    import cv2  # type: ignore
                    cv2.destroyAllWindows()
                except Exception:
                    pass

    def _dispatch(self, event: str):
        if self.log:
            self.log.info("Gesture event: %s", event)
        if self.core is not None and hasattr(self.core, "on_gesture"):
            try:
                self.core.on_gesture(event)
            except Exception as exc:
                if self.log:
                    self.log.debug("Gesture dispatch error: %s", exc)

    def status(self):
        return {"active": self.active, "last_gesture": self.last_gesture, "error": self.last_error}
