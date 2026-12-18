"""Project Lockdown Sentry: workstation lock, webcam intrusion detection and alerts."""
from __future__ import annotations

import os
import threading
import time
from collections import deque
from pathlib import Path

FORBIDDEN = object()


class LockdownSentry:
    """Armed security mode: locks the workstation and watches the webcam for intruders."""

    def __init__(self, config, control=None, telegram=None, audio=None, state=None,
                 memory=None, logger=None, camera_factory=None, clock=None):
        self.config = config
        self.control = control
        self.telegram = telegram
        self.audio = audio
        self.state = state
        self.memory = memory
        self.log = logger
        self.camera_factory = camera_factory
        self._clock = clock or time.time

        self.armed = False
        self.started_at = 0.0
        self.intruder_count = 0
        self.last_alert_at = 0.0
        self.last_photo = None
        self.last_reason = ""
        self.last_motion_score = 0.0
        self.last_face_count = 0
        self.events = deque(maxlen=20)

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread = None
        self._camera = None
        self._prev_gray = None
        self._cascade = None
        self._cascade_checked = False

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _ok(output, data=None):
        return {"ok": True, "output": output, "error": "", "data": data or {}}

    @staticmethod
    def _err(error, data=None):
        return {"ok": False, "output": "", "error": error, "data": data or {}}

    @property
    def pin_required(self) -> bool:
        return bool(str(self.config.get("lockdown_pin") or "").strip())

    @property
    def interval(self) -> float:
        try:
            return max(0.05, float(self.config.get("lockdown_interval") or 0.35))
        except Exception:
            return 0.35

    @property
    def motion_threshold(self) -> float:
        try:
            return max(0.0, float(self.config.get("lockdown_motion_threshold") or 8.0))
        except Exception:
            return 8.0

    @property
    def cooldown(self) -> float:
        try:
            return max(0.0, float(self.config.get("lockdown_cooldown") or 20.0))
        except Exception:
            return 20.0

    @property
    def running(self) -> bool:
        return bool(self._thread is not None and self._thread.is_alive())

    def _fire_event(self, kind: str, payload: dict):
        if self.state is not None:
            try:
                self.state.add_task_line(f"SENTRY · {kind}: {payload.get('reason', '')}")
            except Exception:
                pass
        self.events.append({"at": self._clock(), "kind": kind, **payload})
        if self.memory is not None:
            try:
                self.memory.remember("event", f"{kind}_{int(self._clock() * 1000)}",
                                     f"{kind}: {payload.get('reason', '')}",
                                     meta=payload, links=[("Boss", "security_alert")])
            except Exception:
                pass

    def _open_camera(self):
        if self.camera_factory is not None:
            try:
                return self.camera_factory() if callable(self.camera_factory) else self.camera_factory
            except Exception as exc:
                if self.log:
                    self.log.debug("Sentry camera factory failed: %s", exc)
                return None
        try:
            import cv2
            index = int(self.config.get("lockdown_camera_index") or 0)
            cap = cv2.VideoCapture(index)
            if not cap.isOpened():
                try:
                    cap.release()
                except Exception:
                    pass
                return None
            try:
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            except Exception:
                pass
            return cap
        except Exception:
            return None

    def _release_camera(self):
        cam = self._camera
        self._camera = None
        if cam is not None:
            try:
                cam.release()
            except Exception:
                pass

    def _read_frame(self, camera):
        try:
            if hasattr(camera, "read"):
                ok, frame = camera.read()
                return frame if ok and frame is not None else None
            if hasattr(camera, "capture"):
                frame = camera.capture()
                return frame
        except Exception:
            return None
        return None

    def _motion_score(self, gray) -> float:
        import cv2
        if self._prev_gray is None:
            self._prev_gray = gray
            return 0.0
        prev = self._prev_gray
        if getattr(prev, "shape", None) != getattr(gray, "shape", None):
            self._prev_gray = gray
            return 0.0
        self._prev_gray = gray
        diff = cv2.absdiff(prev, gray)
        try:
            blur = cv2.GaussianBlur(diff, (5, 5), 0)
        except Exception:
            blur = diff
        _, thresh = cv2.threshold(blur, 20, 255, cv2.THRESH_BINARY)
        try:
            thresh = cv2.dilate(thresh, None, iterations=1)
        except Exception:
            pass
        changed = float(cv2.countNonZero(thresh))
        size = float(thresh.shape[0] * thresh.shape[1]) if hasattr(thresh, "shape") else float(thresh.size)
        return round(100.0 * changed / max(1.0, size), 2)

    def _detect_faces(self, gray) -> int:
        if self._cascade is None and not self._cascade_checked:
            self._cascade_checked = True
            try:
                import cv2
                data = getattr(cv2, "data", None)
                xml = getattr(data, "haarcascades", "") if data is not None else ""
                path = os.path.join(xml, "haarcascade_frontalface_default.xml") if xml else ""
                if path and os.path.exists(path):
                    clf = cv2.CascadeClassifier(path)
                    if not clf.empty():
                        self._cascade = clf
            except Exception:
                self._cascade = None
        if self._cascade is None:
            return 0
        try:
            faces = self._cascade.detectMultiScale(gray, 1.2, 4, minSize=(40, 40))
            return int(len(faces))
        except Exception:
            return 0

    def _save_intruder_photo(self, frame):
        if frame is None:
            return None
        try:
            import cv2
            captures = Path(self.config.captures_dir)
            captures.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(self._clock()))
            path = captures / f"intruder_{stamp}_{int(self._clock() * 1000) % 1000:03d}.jpg"
            if cv2.imwrite(str(path), frame):
                return str(path)
        except Exception as exc:
            if self.log:
                self.log.debug("Could not save intruder photo: %s", exc)
        return None

    def _announce(self, text: str):
        if self.audio is not None:
            try:
                self.audio.speak(text, interrupt=True)
            except Exception:
                pass

    def _send_telegram_alert(self, text: str, photo_path: str | None = None):
        if self.telegram is None:
            return {"ok": False, "error": "telegram unavailable"}
        try:
            if photo_path:
                try:
                    return self.telegram.send_photo(photo_path, caption=text)
                except TypeError:
                    return self.telegram.send_photo(photo_path)
            return self.telegram.send_message(text)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # -------------------------------------------------------------- actions
    def arm(self, reason: str = "manual"):
        """Lock the workstation and start webcam monitoring."""
        with self._lock:
            if self.armed:
                return self._ok("Lockdown sentry is already armed, Boss.", self.status())
            self.armed = True
            self.started_at = self._clock()
            self._prev_gray = None
            self._stop_event.clear()
            lock_result = {"ok": False, "output": "", "error": "no control layer"}
            if self.control is not None:
                try:
                    lock_result = self.control.lock_workstation()
                except Exception as exc:
                    lock_result = {"ok": False, "output": "", "error": str(exc)}
            if self.state is not None:
                try:
                    self.state.set_mode("SENTRY")
                    self.state.set_status("LOCKDOWN ARMED")
                    self.state.locked = True
                    self.state.set_context("LOCKDOWN")
                except Exception:
                    pass
            self._fire_event("lockdown_armed", {"reason": reason, "locked": bool(lock_result.get("ok")),
                                               "detail": lock_result.get("output") or lock_result.get("error", "")})
            self._thread = threading.Thread(target=self._monitor_loop, name="chikki-sentry", daemon=True)
            self._thread.start()
        self._announce("Lockdown protocol engaged, Boss. Sentry is watching the camera.")
        return self._ok(
            "Lockdown protocol engaged, Boss. Workstation secured and webcam sentry is live.",
            {"armed": True, "locked": bool(lock_result.get("ok")), "lock_detail": lock_result,
             "monitor": self.running, "pin_required": self.pin_required},
        )

    def disarm(self, pin=None, reason: str = "manual"):
        """Lift lockdown. Requires the configured PIN when one is set."""
        configured = str(self.config.get("lockdown_pin") or "").strip()
        if configured:
            supplied = str(pin or "").strip()
            if not supplied:
                return self._err("PIN required to lift lockdown, Boss.")
            if supplied != configured:
                self._fire_event("lockdown_denied", {"reason": "invalid_pin", "source": reason})
                return self._err("Invalid lockdown PIN, Boss. Sentry stays armed.")
        with self._lock:
            if not self.armed and not self.running:
                if self.state is not None:
                    try:
                        self.state.locked = False
                    except Exception:
                        pass
                return self._ok("Sentry was not armed, Boss.", self.status())
            self._stop_monitor()
            self.armed = False
            unlocked = None
            note = ""
            unlock_fn = getattr(self.control, "unlock_workstation", None) if self.control is not None else None
            if callable(unlock_fn):
                try:
                    res = unlock_fn()
                    unlocked = bool(res.get("ok")) if isinstance(res, dict) else bool(res)
                    if isinstance(res, dict) and res.get("output"):
                        note = str(res.get("output"))
                except Exception as exc:
                    unlocked = False
                    note = str(exc)
            else:
                note = "Disarmed. If the workstation is still locked, sign in at the console."
            if self.state is not None:
                try:
                    self.state.locked = False
                    self.state.set_mode("COGNITION")
                    self.state.set_status("ONLINE")
                    self.state.set_context("MONITORING")
                except Exception:
                    pass
            self._fire_event("lockdown_disarmed", {"reason": reason, "pin_used": bool(configured)})
        self._announce("Lockdown lifted, Boss. Sentry standing down.")
        return self._ok("Lockdown lifted, Boss. Sentry standing down.",
                        {"armed": False, "unlocked": unlocked, "note": note,
                         "intruders": self.intruder_count, "pin_required": self.pin_required})

    def _stop_monitor(self):
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            try:
                thread.join(timeout=max(1.0, self.interval * 4))
            except Exception:
                pass
        self._thread = None
        self._release_camera()
        self._prev_gray = None

    def shutdown(self):
        self._stop_monitor()
        self.armed = False

    def stop(self):
        self._stop_monitor()

    def _monitor_loop(self):
        while not self._stop_event.is_set() and self.armed:
            try:
                self.scan_once()
            except Exception as exc:
                if self.log:
                    self.log.debug("Sentry scan error: %s", exc)
            self._stop_event.wait(self.interval)

    # ---------------------------------------------------------------- scans
    def scan_once(self, frame=None, now=None):
        """Process one camera frame (or grab one) and alert on intrusion."""
        now = self._clock() if now is None else now
        with self._lock:
            if not self.armed:
                return {"alert": False, "reason": "disarmed", "motion_score": 0.0, "faces": 0, "photo": None}
            provided = frame is not None
            camera = None
            if not provided:
                camera = self._camera
                if camera is None:
                    camera = self._open_camera()
                    self._camera = camera
                if camera is None:
                    return self._fallback_alert(now, "camera unavailable")
                frame = self._read_frame(camera)
                if frame is None:
                    self._release_camera()
                    return self._fallback_alert(now, "camera unavailable")
            try:
                import cv2
            except Exception:
                return self._fallback_alert(now, "opencv unavailable")
            try:
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if getattr(frame, "ndim", 2) == 3 else frame
                try:
                    gray = cv2.GaussianBlur(gray, (7, 7), 0)
                except Exception:
                    pass
                score = self._motion_score(gray)
                faces = self._detect_faces(gray)
            except Exception as exc:
                if self.log:
                    self.log.debug("Sentry frame processing error: %s", exc)
                return self._fallback_alert(now, "frame processing failed")
            self.last_motion_score = score
            self.last_face_count = faces
            require_face = bool(self.config.get("lockdown_require_face", False))
            if require_face:
                alert = faces > 0
                reason = "face detected" if alert else ""
            else:
                motion_hit = score >= self.motion_threshold
                alert = motion_hit or faces > 0
                if faces > 0 and motion_hit:
                    reason = f"motion {score:.1f}% and {faces} face(s)"
                elif motion_hit:
                    reason = f"motion {score:.1f}%"
                elif faces > 0:
                    reason = f"{faces} face(s) detected"
                else:
                    reason = ""
            if not alert:
                return {"alert": False, "reason": "", "motion_score": score, "faces": faces, "photo": None}
            if self.last_alert_at and (now - self.last_alert_at) < self.cooldown:
                return {"alert": False, "reason": "cooldown", "motion_score": score, "faces": faces,
                        "photo": self.last_photo}
            photo = self._save_intruder_photo(frame)
            result = self.trigger_alert(frame=frame, photo_path=photo, reason=reason, now=now,
                                        motion_score=score, face_count=faces)
            return {"alert": True, "reason": reason, "motion_score": score, "faces": faces,
                    "photo": photo, "result": result}

    def _fallback_alert(self, now, reason: str):
        if not bool(self.config.get("sentry_fallback_screen_alert", True)):
            return {"alert": False, "reason": reason, "motion_score": 0.0, "faces": 0, "photo": None}
        if self.last_alert_at and (now - self.last_alert_at) < self.cooldown:
            return {"alert": False, "reason": reason, "motion_score": 0.0, "faces": 0, "photo": None,
                    "cooldown": True}
        result = self.trigger_alert(frame=None, photo_path=None, reason=f"{reason} (fallback alert)",
                                    now=now, motion_score=0.0, face_count=0)
        return {"alert": True, "reason": f"{reason} (fallback alert)", "motion_score": 0.0, "faces": 0,
                "photo": None, "result": result, "fallback": True}

    def trigger_alert(self, frame=None, photo_path=None, reason="intrusion", now=None,
                      motion_score=0.0, face_count=0):
        now = self._clock() if now is None else now
        with self._lock:
            self.last_alert_at = now
            self.last_reason = reason
            self.last_motion_score = motion_score
            self.last_face_count = face_count
            self.intruder_count += 1
            if photo_path is None and frame is not None:
                photo_path = self._save_intruder_photo(frame)
            if photo_path:
                self.last_photo = photo_path
            message = (f"SENTRY ALERT #{self.intruder_count}: {reason}. "
                       f"Motion {motion_score:.1f}%, faces {face_count}.")
            if self.state is not None:
                try:
                    self.state.set_status("INTRUDER DETECTED")
                    self.state.set_assistant("Warning Boss — intruder detected at the workstation.")
                    self.state.add_task_line(f"SENTRY · ALERT #{self.intruder_count} · {reason}")
                except Exception:
                    pass
            self._fire_event("intruder_alert", {"reason": reason, "photo": photo_path,
                                               "motion_score": motion_score, "faces": face_count,
                                               "count": self.intruder_count})
            self._announce("Warning! Intruder detected at the workstation, Boss. Lockdown remains active.")
            telegram_result = self._send_telegram_alert(
                f"🚨 {message}" + (f"\nPhoto: {photo_path}" if photo_path else ""), photo_path)
            return {"ok": True, "alert": True, "reason": reason, "photo": photo_path,
                    "motion_score": motion_score, "faces": face_count,
                    "intruder_count": self.intruder_count, "notified": bool(telegram_result.get("ok")),
                    "telegram": telegram_result, "at": now}

    def status(self):
        return {
            "armed": bool(self.armed),
            "running": self.running,
            "intruder_count": self.intruder_count,
            "last_alert_at": self.last_alert_at,
            "last_photo": self.last_photo,
            "last_reason": self.last_reason,
            "last_motion_score": self.last_motion_score,
            "last_face_count": self.last_face_count,
            "pin_required": self.pin_required,
            "started_at": self.started_at,
            "cooldown": self.cooldown,
            "motion_threshold": self.motion_threshold,
            "interval": self.interval,
        }
