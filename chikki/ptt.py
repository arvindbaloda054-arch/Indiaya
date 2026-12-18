"""Global push-to-talk hotkey (hold to speak from any app)."""
from __future__ import annotations
import threading, time

class PushToTalk:
    def __init__(self, config, core, logger=None):
        self.config=config; self.core=core; self.log=logger
        self._thread=None; self._stop=threading.Event(); self._held=False
        self.available=False; self.last_error=""

    def _parse(self):
        hk=str(self.config.get("ptt_hotkey") or "ctrl+space").lower()
        parts=[p.strip() for p in hk.replace('+',' ').split() if p.strip()]
        mods=set(parts[:-1]) if len(parts)>1 else set()
        key=parts[-1] if parts else 'space'
        return mods, key

    def start(self):
        if not bool(self.config.get("ptt_enabled", True)):
            return {"ok": False, "error": "disabled"}
        if self._thread and self._thread.is_alive():
            return {"ok": True, "already": True}
        self._stop.clear()
        try:
            from pynput import keyboard
        except Exception as exc:
            self.available=False; self.last_error=str(exc)
            return {"ok": False, "error": f"pynput unavailable: {exc}"}
        mods_need, main = self._parse()
        pressed=set()
        def norm(k):
            try:
                if hasattr(k,'char') and k.char: return k.char.lower()
                name=str(k).split('.')[-1].lower().replace('_l','').replace('_r','')
                return {'ctrl':'ctrl','control':'ctrl','alt':'alt','shift':'shift','cmd':'cmd','win':'cmd','space':'space'}.get(name,name)
            except Exception:
                return ''
        def is_mods():
            return mods_need.issubset(pressed)
        def on_press(k):
            name=norm(k); 
            if name: pressed.add(name)
            if name==main and is_mods() and not self._held:
                self._held=True
                try:
                    # start listening: use voice loop one-shot if available
                    vl=getattr(self.core,'voiceloop',None)
                    if vl and hasattr(vl,'listen_once_and_handle'):
                        threading.Thread(target=vl.listen_once_and_handle, kwargs={'source':'ptt'}, daemon=True).start()
                    else:
                        # fallback: prompt user
                        self.core.state.set_status('PTT: HOLD & SPEAK')
                except Exception as e:
                    if self.log: self.log.debug('PTT start failed: %s', e)
        def on_release(k):
            name=norm(k)
            if name in pressed: pressed.discard(name)
            if name==main:
                self._held=False
        def run():
            self.available=True
            with keyboard.Listener(on_press=on_press, on_release=on_release) as listener:
                while not self._stop.is_set():
                    time.sleep(0.1)
                try: listener.stop()
                except Exception: pass
        self._thread=threading.Thread(target=run, daemon=True, name='indiaya-ptt')
        self._thread.start()
        return {"ok": True}

    def stop(self):
        self._stop.set(); return {"ok": True}
