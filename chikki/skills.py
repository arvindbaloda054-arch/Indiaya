"""Built-in tool registry for Chikki: 100+ native tools across every subsystem."""
from __future__ import annotations

import json
import time
from pathlib import Path

from .tools import ToolRegistry
from .utils import calculate_expression, truncate


def _i(value, default=0):
    try:
        return int(float(value))
    except Exception:
        return default


def _f(value, default=0.0):
    try:
        return float(value)
    except Exception:
        return default


def _norm(res, ok_text="Done, Boss."):
    if isinstance(res, dict):
        ok = bool(res.get("ok", True))
        if "output" in res or "error" in res:
            out = str(res.get("output") or "")
            err = str(res.get("error") or "")
            if ok and not out:
                out = ok_text
            if not ok and not out:
                out = err or "Command failed, Boss."
            if not ok and not err:
                err = out
            return {"ok": ok, "output": out, "error": "" if ok else err, "data": res.get("data", res)}
        if ok:
            out = ok_text
            if res.get("path"):
                out = f"{out} {res['path']}".strip()
            elif res.get("error"):
                out = str(res["error"])
            return {"ok": True, "output": out, "error": "", "data": res}
        msg = str(res.get("error") or "Command failed, Boss.")
        return {"ok": False, "output": "", "error": msg, "data": res}
    if res is None:
        return {"ok": True, "output": ok_text, "error": "", "data": None}
    return {"ok": True, "output": str(res) if str(res) else ok_text, "error": "", "data": res}


def _guard(module, label):
    if module is None:
        return {"ok": False, "output": "", "error": f"{label} module is not available, Boss.", "data": None}
    return None


def register_builtin_tools(core, registry=None):
    registry = registry if registry is not None else getattr(core, "registry", None)
    if registry is None:
        registry = ToolRegistry()

    def reg(name, description, handler, category="general", mode=None, params=None):
        registry.register(name, description, handler, category=category, mode=mode,
                          params=params or {})

    def p(desc="", type_="str", required=False, default=None):
        return {"type": type_, "description": desc, "required": required, "default": default}

    control = getattr(core, "control", None)
    vision = getattr(core, "vision", None)
    memory = getattr(core, "memory", None)
    audio = getattr(core, "audio", None)
    phone = getattr(core, "phone", None)
    builder = getattr(core, "builder", None)
    prometheus = getattr(core, "prometheus", None)
    sentry = getattr(core, "sentry", None)
    telegram = getattr(core, "telegram", None)
    remote = getattr(core, "remote", None)
    gestures = getattr(core, "gestures", None)
    watchdog = getattr(core, "watchdog", None)

    # ------------------------------------------------------------ vision / screen
    def screen_capture(monitor=1, **kw):
        miss = _guard(vision, "Vision")
        if miss:
            return miss
        return _norm(vision.capture(_i(monitor, 1)), "Screen captured, Boss.")

    def screen_analyze(prompt="", image_path="", window="", **kw):
        miss = _guard(vision, "Vision")
        if miss:
            return miss
        return _norm(vision.analyze(prompt or None, str(image_path) or None, str(window) or None),
                     "Screen analyzed, Boss.")

    def scan_screen_errors(**kw):
        miss = _guard(vision, "Vision")
        if miss:
            return miss
        return _norm(vision.analyze("Find and explain every error message, warning or crash visible on the screen. "
                                    "If none are visible, say the screen looks clean."),
                     "Screen scanned for errors, Boss.")

    def ocr_screen(**kw):
        miss = _guard(vision, "Vision")
        if miss:
            return miss
        cap = vision.capture()
        if not cap.get("ok"):
            return _norm(cap, "OCR failed, Boss.")
        try:
            from PIL import Image
            with Image.open(cap["path"]) as im:
                text = vision.ocr(im.convert("RGB"))
        except Exception as exc:
            return {"ok": False, "output": "", "error": f"OCR failed, Boss: {exc}", "data": None}
        text = str(text or "").strip()
        if not text:
            return {"ok": True, "output": "No readable text detected on screen, Boss.", "error": "",
                    "data": {"path": cap.get("path")}}
        return {"ok": True, "output": "Screen text, Boss:\n" + truncate(text, 3500), "error": "",
                "data": {"path": cap.get("path"), "chars": len(text)}}

    reg("screen_capture", "Capture a screenshot of Boss's screen", screen_capture, "vision", "SEARCH",
        {"monitor": p("Monitor number (default 1)", "int")})
    reg("screen_analyze", "Look at Boss's screen and describe what is open, what Boss is doing and any errors",
        screen_analyze, "vision", "SEARCH",
        {"prompt": p("Specific question about the screen"), "image_path": p("Optional image path"),
         "window": p("Optional window title override")})
    reg("scan_screen_errors", "Scan the current screen for visible errors, warnings or crashes",
        scan_screen_errors, "vision", "SEARCH")
    reg("ocr_screen", "Extract readable text from the current screen with OCR", ocr_screen, "vision", "SEARCH")

    # ------------------------------------------------------------ input
    def mouse_move(x=0, y=0, **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.mouse_move(x, y), "Mouse moved, Boss.")

    def mouse_click(x=None, y=None, button="left", clicks=1, **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.mouse_click(x, y, button, _i(clicks, 1)), "Clicked, Boss.")

    def mouse_double_click(x=None, y=None, **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.mouse_double_click(x, y), "Double clicked, Boss.")

    def mouse_right_click(x=None, y=None, **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.mouse_right_click(x, y), "Right clicked, Boss.")

    def mouse_scroll(clicks=1, **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.mouse_scroll(_i(clicks, 1)), "Scrolled, Boss.")

    def mouse_drag(x1=0, y1=0, x2=0, y2=0, **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.mouse_drag(x1, y1, x2, y2), "Dragged, Boss.")

    def keyboard_type(text="", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.keyboard_type(str(text)), "Typed, Boss.")

    def keyboard_press(key="", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.keyboard_press(str(key)), f"Pressed {key}, Boss.")

    def keyboard_hotkey(keys="", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.keyboard_hotkey(keys), f"Sent hotkey {keys}, Boss.")

    def clipboard_get(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.clipboard_get(), "Clipboard read, Boss.")

    def clipboard_set(text="", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.clipboard_set(str(text)), "Clipboard updated, Boss.")

    reg("mouse_move", "Move the mouse pointer to x,y", mouse_move, "input", "GHOST",
        {"x": p("X coordinate", "int", True), "y": p("Y coordinate", "int", True)})
    reg("mouse_click", "Click the mouse (optionally at x,y)", mouse_click, "input", "GHOST",
        {"x": p("X coordinate", "int"), "y": p("Y coordinate", "int"),
         "button": p("left/right/middle", "str"), "clicks": p("Click count", "int")})
    reg("mouse_double_click", "Double-click the mouse", mouse_double_click, "input", "GHOST",
        {"x": p("X coordinate", "int"), "y": p("Y coordinate", "int")})
    reg("mouse_right_click", "Right-click the mouse", mouse_right_click, "input", "GHOST",
        {"x": p("X coordinate", "int"), "y": p("Y coordinate", "int")})
    reg("mouse_scroll", "Scroll the mouse wheel (positive=up)", mouse_scroll, "input", "GHOST",
        {"clicks": p("Scroll clicks", "int")})
    reg("mouse_drag", "Drag the mouse from x1,y1 to x2,y2", mouse_drag, "input", "GHOST",
        {"x1": p("Start X", "int", True), "y1": p("Start Y", "int", True),
         "x2": p("End X", "int", True), "y2": p("End Y", "int", True)})
    reg("keyboard_type", "Type text into the active window", keyboard_type, "input", "GHOST",
        {"text": p("Text to type", "str", True)})
    reg("keyboard_press", "Press a single key (e.g. enter, esc, f5)", keyboard_press, "input", "GHOST",
        {"key": p("Key name", "str", True)})
    reg("keyboard_hotkey", "Press a key combination (e.g. ctrl+c, alt+tab)", keyboard_hotkey, "input", "GHOST",
        {"keys": p("Keys separated by + or space", "str", True)})
    reg("clipboard_get", "Read the clipboard", clipboard_get, "input", "GHOST")
    reg("clipboard_set", "Copy text to the clipboard", clipboard_set, "input", "GHOST",
        {"text": p("Text to copy", "str", True)})

    # ------------------------------------------------------------ audio / media
    def media_play_pause(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.media_key("play"), "Toggled playback, Boss.")

    def media_next(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.media_key("next"), "Next track, Boss.")

    def media_previous(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.media_key("prev"), "Previous track, Boss.")

    def volume_up(steps=2, **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.volume_up(_i(steps, 2)), "Volume up, Boss.")

    def volume_down(steps=2, **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.volume_down(_i(steps, 2)), "Volume down, Boss.")

    def volume_set(value=50, **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.volume_set(_i(value, 50)), "Volume set, Boss.")

    def mute_toggle(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.mute_toggle(), "Toggled mute, Boss.")

    def brightness_set(value=50, **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.brightness_set(_i(value, 50)), "Brightness set, Boss.")

    def brightness_up(step=10, **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.brightness_up(_i(step, 10)), "Brightness up, Boss.")

    def brightness_down(step=10, **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.brightness_down(_i(step, 10)), "Brightness down, Boss.")

    reg("media_play_pause", "Play or pause the current media", media_play_pause, "audio", "SONIC")
    reg("media_next", "Skip to the next media track", media_next, "audio", "SONIC")
    reg("media_previous", "Go back to the previous media track", media_previous, "audio", "SONIC")
    reg("volume_up", "Increase system volume", volume_up, "audio", "SONIC",
        {"steps": p("Number of steps", "int")})
    reg("volume_down", "Decrease system volume", volume_down, "audio", "SONIC",
        {"steps": p("Number of steps", "int")})
    reg("volume_set", "Set system volume to a percentage (0-100)", volume_set, "audio", "SONIC",
        {"value": p("Volume percent", "int", True)})
    reg("mute_toggle", "Mute or unmute system audio", mute_toggle, "audio", "SONIC")
    reg("brightness_set", "Set screen brightness to a percentage (0-100)", brightness_set, "audio", "SONIC",
        {"value": p("Brightness percent", "int", True)})
    reg("brightness_up", "Increase screen brightness", brightness_up, "audio", "SONIC",
        {"step": p("Step percent", "int")})
    reg("brightness_down", "Decrease screen brightness", brightness_down, "audio", "SONIC",
        {"step": p("Step percent", "int")})

    # ------------------------------------------------------------ apps / windows
    def open_app(name="", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.open_app(str(name)), f"Opening {name}, Boss.")

    def close_app(name="", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.close_app(str(name)), f"Closed {name}, Boss.")

    def window_list(**kw):
        miss = _guard(control, "Control")
        if miss:
            return miss
        res = control.window_list()
        if isinstance(res, dict) and "ok" in res:
            return _norm(res, "Windows listed, Boss.")
        return _norm({"ok": True, "windows": res}, "Windows listed, Boss.")

    def active_window(**kw):
        miss = _guard(control, "Control")
        if miss:
            return miss
        res = control.active_window()
        if isinstance(res, dict) and "ok" in res:
            return _norm(res, "Active window checked, Boss.")
        return {"ok": True, "output": f"Active window: {res or 'unknown'}, Boss.", "error": "",
                "data": {"window": res}}

    def focus_window(title="", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.focus_window(str(title)), f"Focused {title}, Boss.")

    def minimize_all(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.minimize_all(), "Minimized all windows, Boss.")

    def launch_url(url="", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.launch_url(str(url)), f"Opened {url}, Boss.")

    def open_folder(path="~", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.open_folder(str(path)), "Folder opened, Boss.")

    reg("open_app", "Open an installed application by name (e.g. chrome, notepad, calculator)",
        open_app, "apps", "GHOST", {"name": p("Application name", "str", True)})
    reg("close_app", "Close a running application by name", close_app, "apps", "GHOST",
        {"name": p("Application name", "str", True)})
    reg("window_list", "List open windows on the workstation", window_list, "apps", "GHOST")
    reg("active_window", "Get the title of the currently focused window", active_window, "apps", "GHOST")
    reg("focus_window", "Bring a window to the front by title", focus_window, "apps", "GHOST",
        {"title": p("Window title (partial match)", "str", True)})
    reg("minimize_all", "Minimize all open windows (show desktop)", minimize_all, "apps", "GHOST")
    reg("launch_url", "Open a URL or website name in the default browser", launch_url, "apps", "GHOST",
        {"url": p("URL or site name", "str", True)})
    reg("open_folder", "Open a folder in the file manager", open_folder, "apps", "GHOST",
        {"path": p("Folder path", "str")})

    # ------------------------------------------------------------ power
    def lock_pc(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.lock_workstation(), "Workstation locked, Boss.")

    def sleep_pc(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.sleep_pc(), "Sleeping, Boss.")

    def shutdown_pc(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.shutdown_pc(), "Shutting down, Boss.")

    def restart_pc(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.restart_pc(), "Restarting, Boss.")

    def is_locked(**kw):
        miss = _guard(control, "Control")
        if miss:
            return miss
        try:
            locked = bool(control.is_locked())
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return {"ok": True, "output": "The workstation is locked, Boss." if locked else
                "The workstation is unlocked, Boss.", "error": "", "data": {"locked": locked}}

    def focus_music(on=True, **kw):
        miss = _guard(control, "Control")
        if isinstance(on, str):
            on = on.strip().lower() not in ("0", "false", "off", "no", "stop", "band")
        return miss or _norm(control.focus_music(bool(on)), "Focus music updated, Boss.")

    reg("lock_pc", "Lock the workstation", lock_pc, "power", "GHOST")
    reg("sleep_pc", "Put the workstation to sleep", sleep_pc, "power", "GHOST")
    reg("shutdown_pc", "Shut down the workstation", shutdown_pc, "power", "GHOST")
    reg("restart_pc", "Restart the workstation", restart_pc, "power", "GHOST")
    reg("is_locked", "Check whether the workstation is locked", is_locked, "power", "GHOST")
    reg("focus_music", "Start or stop calm focus music", focus_music, "audio", "SONIC",
        {"on": p("True to start, False to stop", "bool", False, True)})

    # ------------------------------------------------------------ files
    def list_files(path=".", show_hidden=False, **kw):
        miss = _guard(control, "Control")
        if miss:
            return miss
        res = control.file_list(str(path or "."), show_hidden=bool(show_hidden))
        if isinstance(res, dict) and "output" in res:
            return _norm(res)
        return _norm({"ok": True, "output": str(res)}, "Listed files, Boss.")

    def read_file(path="", max_bytes=120000, **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.file_read(str(path), max_bytes=_i(max_bytes, 120000)), "File read, Boss.")

    def write_file(path="", content="", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.file_write(str(path), str(content)), "File written, Boss.")

    def search_files(pattern="", root=".", **kw):
        miss = _guard(control, "Control")
        if miss:
            return miss
        res = control.file_search(str(pattern), str(root or "."))
        if isinstance(res, dict) and "output" in res:
            return _norm(res)
        return _norm({"ok": True, "output": str(res)}, "Search finished, Boss.")

    def copy_file(src="", dst="", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.file_copy(str(src), str(dst)), "File copied, Boss.")

    def move_file(src="", dst="", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.file_move(str(src), str(dst)), "File moved, Boss.")

    def delete_file(path="", permanent=False, **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.file_delete(str(path), permanent=bool(permanent)), "File deleted, Boss.")

    def make_dir(path="", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.file_mkdir(str(path)), "Folder created, Boss.")

    def zip_files(src="", dest="", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.file_zip(str(src), str(dest) or None), "Archive created, Boss.")

    def file_info(path="", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.file_info(str(path)), "File info ready, Boss.")

    reg("list_files", "List files and folders at a path", list_files, "files",
        params={"path": p("Directory path", "str"), "show_hidden": p("Include hidden files", "bool")})
    reg("read_file", "Read a text file", read_file, "files",
        {"path": p("File path", "str", True), "max_bytes": p("Byte limit", "int")})
    reg("write_file", "Write text content to a file", write_file, "files",
        {"path": p("File path", "str", True), "content": p("File content", "str", True)})
    reg("search_files", "Search for files by glob pattern under a root folder", search_files, "files",
        {"pattern": p("Glob pattern e.g. *.py", "str", True), "root": p("Root folder", "str")})
    reg("copy_file", "Copy a file or folder", copy_file, "files",
        {"src": p("Source path", "str", True), "dst": p("Destination path", "str", True)})
    reg("move_file", "Move or rename a file or folder", move_file, "files",
        {"src": p("Source path", "str", True), "dst": p("Destination path", "str", True)})
    reg("delete_file", "Delete a file or folder (moves to trash by default)", delete_file, "files",
        {"path": p("Path to delete", "str", True), "permanent": p("Bypass trash", "bool")})
    reg("make_dir", "Create a directory (parents included)", make_dir, "files",
        {"path": p("Directory path", "str", True)})
    reg("zip_files", "Zip a file or folder", zip_files, "files",
        {"src": p("Source path", "str", True), "dest": p("Destination zip path", "str")})
    reg("file_info", "Show size, type and modified time for a path", file_info, "files",
        {"path": p("Path", "str", True)})

    # ------------------------------------------------------------ system / network
    def system_health(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.system_health(), "System telemetry ready, Boss.")

    def cpu_usage(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.cpu_usage(), "CPU telemetry ready, Boss.")

    def memory_usage(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.memory_usage(), "Memory telemetry ready, Boss.")

    def disk_usage(path="/", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.disk_usage(str(path or "/")), "Disk telemetry ready, Boss.")

    def battery_status(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.battery_status(), "Battery telemetry ready, Boss.")

    def processes_list(limit=12, sort="memory", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.processes_list(limit=_i(limit, 12), sort=str(sort or "memory")),
                             "Process list ready, Boss.")

    def kill_process(pid=None, name="", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.kill_process(pid=_i(pid, 0) if pid not in (None, "") else None,
                                                   name=str(name) or None), "Process handled, Boss.")

    def network_status(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.network_status(), "Network status ready, Boss.")

    def ping_host(host="1.1.1.1", count=2, **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.ping_host(str(host or "1.1.1.1"), count=_i(count, 2)), "Ping finished, Boss.")

    def port_scan(host="127.0.0.1", ports="22,80,443,8000,8080,8765,3000,5000", **kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.port_scan(str(host or "127.0.0.1"), str(ports or "")), "Port scan finished, Boss.")

    def wifi_info(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.wifi_info(), "WiFi info ready, Boss.")

    def optimize_pc(**kw):
        miss = _guard(control, "Control")
        return miss or _norm(control.optimize_pc(), "Optimization complete, Boss.")

    reg("system_health", "Report CPU, RAM, disk, battery and uptime health", system_health, "system", "MATRIX")
    reg("cpu_usage", "Report current CPU usage", cpu_usage, "system", "MATRIX")
    reg("memory_usage", "Report current RAM usage", memory_usage, "system", "MATRIX")
    reg("disk_usage", "Report disk usage for a path", disk_usage, "system", "MATRIX",
        {"path": p("Path or drive", "str")})
    reg("battery_status", "Report battery percentage and charging state", battery_status, "system", "MATRIX")
    reg("processes_list", "List top processes by memory or CPU", processes_list, "system", "MATRIX",
        {"limit": p("Max rows", "int"), "sort": p("memory or cpu", "str")})
    reg("kill_process", "Terminate a process by name or PID (dangerous; confirm intent)",
        kill_process, "system", "MATRIX", {"pid": p("Process ID", "int"), "name": p("Process name", "str")})
    reg("network_status", "Report IP addresses, interfaces and connectivity", network_status, "network", "MATRIX")
    reg("ping_host", "Ping a host to test connectivity", ping_host, "network", "MATRIX",
        {"host": p("Host or IP", "str"), "count": p("Packet count", "int")})
    reg("port_scan", "Check open TCP ports on a host (comma separated ports)", port_scan, "network", "SEARCH",
        {"host": p("Host", "str"), "ports": p("Comma separated ports", "str")})
    reg("wifi_info", "Show the connected WiFi network details", wifi_info, "network", "MATRIX")
    reg("optimize_pc", "Lower Chikki priority, report heaviest background apps and tune the PC",
        optimize_pc, "system", "PURGE")

    # ------------------------------------------------------------ phone / ADB
    def _phone_call(method, *args, ok_text="Phone task done, Boss.", **kw):
        miss = _guard(phone, "Phone bridge")
        if miss:
            return miss
        fn = getattr(phone, method, None)
        if fn is None:
            return {"ok": False, "output": "", "error": f"Phone action {method} is unavailable, Boss.", "data": None}
        return _norm(fn(*args, **kw) if kw else fn(*args), ok_text)

    reg("phone_devices", "List connected Android phones via ADB",
        lambda **kw: _phone_call("devices", ok_text="Phone devices listed, Boss."), "phone")
    reg("phone_connect", "Connect to an Android phone over wireless ADB (host:port)",
        lambda host="", **kw: _phone_call("connect", str(host) or None), "phone",
        {"host": p("host:port (optional; uses default)", "str")})
    reg("phone_disconnect", "Disconnect wireless ADB",
        lambda host="", **kw: _phone_call("disconnect", str(host) or None), "phone",
        {"host": p("host:port (optional)", "str")})
    reg("phone_launch_app", "Open an app on the Android phone (e.g. youtube, whatsapp)",
        lambda package="", **kw: _phone_call("launch_app", str(package)), "phone",
        {"package": p("App name or package", "str", True)})
    reg("phone_push", "Push a local file to the phone's Download folder",
        lambda local_path="", remote_dir="/sdcard/Download/", **kw: _phone_call("push", str(local_path), str(remote_dir)), "phone",
        {"local_path": p("Local file path", "str", True), "remote_dir": p("Remote folder", "str")})
    reg("phone_pull", "Pull a file from the phone to a local folder",
        lambda remote_path="", local_dir=".", **kw: _phone_call("pull", str(remote_path), str(local_dir)), "phone",
        {"remote_path": p("Remote file path", "str", True), "local_dir": p("Local folder", "str")})
    reg("phone_lock", "Lock the Android phone screen",
        lambda **kw: _phone_call("lock", ok_text="Phone locked, Boss."), "phone")
    reg("phone_power", "Toggle the Android phone power/wake state",
        lambda **kw: _phone_call("power", ok_text="Phone power toggled, Boss."), "phone")
    reg("phone_unlock", "Wake and unlock the Android phone (swipe up)",
        lambda **kw: _phone_call("unlock", ok_text="Phone unlocked, Boss."), "phone")
    reg("phone_screenshot", "Take a screenshot from the Android phone",
        lambda local=None, **kw: _phone_call("screenshot", local), "phone",
        {"local": p("Optional local save path", "str")})
    reg("phone_install", "Install an APK on the Android phone",
        lambda apk_path="", **kw: _phone_call("install", str(apk_path)), "phone",
        {"apk_path": p("APK file path", "str", True)})
    reg("phone_shell", "Run an ADB shell command on the phone",
        lambda command="", **kw: _phone_call("shell", str(command)), "phone",
        {"command": p("Shell command", "str", True)})
    reg("phone_tap", "Tap the phone screen at x,y",
        lambda x=0, y=0, **kw: _phone_call("tap", _i(x), _i(y)), "phone",
        {"x": p("X pixel", "int", True), "y": p("Y pixel", "int", True)})
    reg("phone_swipe", "Swipe on the phone screen",
        lambda x1=0, y1=0, x2=0, y2=0, duration_ms=300, **kw: _phone_call(
            "swipe", _i(x1), _i(y1), _i(x2), _i(y2), _i(duration_ms, 300)), "phone",
        {"x1": p("Start X", "int", True), "y1": p("Start Y", "int", True),
         "x2": p("End X", "int", True), "y2": p("End Y", "int", True), "duration_ms": p("Duration ms", "int")})

    # ------------------------------------------------------------ memory
    def remember_fact(text="", category="general", **kw):
        miss = _guard(memory, "Memory")
        if miss:
            return miss
        text = str(text or "").strip()
        if not text:
            return {"ok": False, "output": "", "error": "Nothing to remember, Boss.", "data": None}
        try:
            node_id = memory.remember_fact(text, category=str(category or "general"))
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return {"ok": True, "output": f"Remembered, Boss: {text}", "error": "", "data": {"id": node_id}}

    def remember_preference(key="", value="", **kw):
        miss = _guard(memory, "Memory")
        if miss:
            return miss
        key = str(key or "").strip()
        if not key:
            return {"ok": False, "output": "", "error": "Preference key missing, Boss.", "data": None}
        try:
            node_id = memory.remember_preference(key, str(value))
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return {"ok": True, "output": f"Noted your preference, Boss: {key} = {value}", "error": "",
                "data": {"id": node_id}}

    def recall_memory(query="", k=5, **kw):
        miss = _guard(memory, "Memory")
        if miss:
            return miss
        try:
            results = memory.recall(str(query or ""), k=_i(k, 5))
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        if not results:
            return {"ok": True, "output": f"I don't have a memory about that yet, Boss.", "error": "",
                    "data": []}
        lines = []
        for item in results[: _i(k, 5)]:
            content = str(item.get("content") or item.get("name") or "").strip().replace("\n", " ")
            if len(content) > 180:
                content = content[:177] + "..."
            lines.append(f"- [{item.get('kind', 'note')}] {item.get('name', '')}: {content}")
        return {"ok": True, "output": "From memory, Boss:\n" + "\n".join(lines), "error": "",
                "data": results}

    def memory_stats(**kw):
        miss = _guard(memory, "Memory")
        if miss:
            return miss
        try:
            stats = memory.stats()
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return {"ok": True, "output": f"Memory graph: {json.dumps(stats, default=str, ensure_ascii=False)}",
                "error": "", "data": stats}

    reg("remember_fact", "Store a durable fact about Boss or the workstation in long-term memory",
        remember_fact, "memory", "COGNITION",
        {"text": p("Fact to remember", "str", True), "category": p("Category", "str")})
    reg("remember_preference", "Store a Boss preference key/value in long-term memory",
        remember_preference, "memory", "COGNITION",
        {"key": p("Preference key", "str", True), "value": p("Preference value", "str", True)})
    reg("recall_memory", "Search long-term memory for facts, preferences, projects and conversations",
        recall_memory, "memory", "COGNITION",
        {"query": p("Search query", "str", True), "k": p("Max results", "int")})
    reg("memory_stats", "Show memory graph statistics", memory_stats, "memory", "COGNITION")

    # ------------------------------------------------------------ builder / prometheus
    def build_project(request="", stack="", title="", **kw):
        miss = _guard(builder, "Builder")
        if miss:
            return miss
        try:
            res = builder.build(str(request), stack=str(stack) or None, title=str(title) or None,
                                launch=None, install=None, run_tests=True)
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return _norm(res, "Build complete, Boss.")

    def build_game(request="", title="", **kw):
        return build_project(request=request, title=title, stack=None, **kw)

    def build_webapp(request="", title="", **kw):
        stack = "webapp" if not str(request).lower().strip().startswith("react") else "react"
        return build_project(request=request, title=title, stack=stack, **kw)

    def build_android_app(request="", title="", **kw):
        return build_project(request=request, title=title, stack="android_pwa", **kw)

    def setup_workspace(project_path="", **kw):
        miss = _guard(builder, "Builder")
        if miss:
            return miss
        try:
            res = builder.setup_workspace(project_path=str(project_path) or None, open_tools=False)
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return _norm(res, "Workspace ready, Boss.")

    reg("build_project", "Autonomously build any project (pygame game, web game, web app, React app, Android PWA); "
                         "writes files, runs tests, auto-fixes errors and remembers the project",
        build_project, "builder", "CODE",
        {"request": p("Full description of what to build", "str", True),
         "stack": p("Optional stack override", "str"), "title": p("Optional project title", "str")})
    reg("build_game", "Build a complete playable game (Python/Pygame or web canvas)", build_game, "builder", "CODE",
        {"request": p("Game description", "str", True), "title": p("Optional title", "str")})
    reg("build_webapp", "Build a complete web app or React/Vite app", build_webapp, "builder", "CODE",
        {"request": p("Web app description", "str", True), "title": p("Optional title", "str")})
    reg("build_android_app", "Build an installable Android PWA app with manifest, service worker and icons",
        build_android_app, "builder", "CODE",
        {"request": p("App description", "str", True), "title": p("Optional title", "str")})
    reg("setup_workspace", "Create a ready code workspace folder and optionally open tools",
        setup_workspace, "builder", "CODE", {"project_path": p("Optional existing project path", "str")})

    def learn_skill(description="", name="", **kw):
        miss = _guard(prometheus, "Project Prometheus")
        if miss:
            return miss
        try:
            res = prometheus.learn(str(description), name=str(name) or None)
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return _norm(res, "Skill learned, Boss.")

    def list_skills(**kw):
        miss = _guard(prometheus, "Project Prometheus")
        if miss:
            return miss
        try:
            skills = prometheus.list_skills()
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        if not skills:
            return {"ok": True, "output": "No learned skills yet, Boss.", "error": "", "data": []}
        lines = [f"- {s.get('name')}: {s.get('description', '')}" for s in skills]
        return {"ok": True, "output": "Learned skills, Boss:\n" + "\n".join(lines), "error": "",
                "data": skills}

    def unload_skill(name="", **kw):
        miss = _guard(prometheus, "Project Prometheus")
        if miss:
            return miss
        try:
            res = prometheus.unload(str(name))
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        if isinstance(res, dict):
            return _norm(res, f"Unloaded skill {name}, Boss.")
        return {"ok": bool(res), "output": f"Unloaded skill {name}, Boss." if res else "",
                "error": "" if res else f"Skill {name} not found, Boss.", "data": {"removed": bool(res)}}

    reg("learn_skill", "Project Prometheus: autonomously write, test and hot-load a new Python skill",
        learn_skill, "prometheus", "COGNITION",
        {"description": p("What the new skill should do", "str", True), "name": p("Optional snake_case name", "str")})
    reg("list_skills", "List all hot-loaded Prometheus skills", list_skills, "prometheus", "COGNITION")
    reg("unload_skill", "Unload a learned Prometheus skill by name", unload_skill, "prometheus", "COGNITION",
        {"name": p("Skill name", "str", True)})

    # ------------------------------------------------------------ modes / assistant
    def set_mode(mode="", **kw):
        try:
            result = core.set_mode(str(mode))
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        if isinstance(result, dict):
            return _norm(result)
        if result:
            return {"ok": True, "output": f"Mode switched to {result}, Boss.", "error": "",
                    "data": {"mode": result}}
        return {"ok": False, "output": "", "error": f"Unknown mode '{mode}', Boss.", "data": None}

    def assistant_status(**kw):
        try:
            text = core.status_report()
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return {"ok": True, "output": str(text), "error": "", "data": getattr(core, "last_status", None)}

    def start_dictation(**kw):
        try:
            res = core.start_dictation() if hasattr(core, "start_dictation") else None
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return _norm(res, "Dictation on, Boss. Speak and I will type it.")

    def stop_dictation(**kw):
        try:
            res = core.stop_dictation() if hasattr(core, "stop_dictation") else None
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return _norm(res, "Dictation off, Boss.")

    reg("set_mode", "Switch Chikki's HUD mode: CODE, SEARCH, PURGE, GHOST, SENTRY, MATRIX, SONIC or COGNITION",
        set_mode, "assistant", None, {"mode": p("Mode name", "str", True)})
    reg("assistant_status", "Report Chikki's full status: mode, brain, voice, memory, sentry, remote, telegram",
        assistant_status, "assistant", "COGNITION")
    reg("start_dictation", "Enable voice dictation so spoken words are typed into the active window",
        start_dictation, "assistant", "SONIC")
    reg("stop_dictation", "Disable voice dictation", stop_dictation, "assistant", "SONIC")

    # ------------------------------------------------------------ sentry / telegram / remote / gestures / watchdog
    def sentry_arm(**kw):
        miss = _guard(sentry, "Sentry")
        return miss or _norm(sentry.arm("boss_command"), "Lockdown armed, Boss.")

    def sentry_disarm(pin="", **kw):
        miss = _guard(sentry, "Sentry")
        return miss or _norm(sentry.disarm(pin=str(pin) or None, reason="boss_command"), "Lockdown disarmed, Boss.")

    def sentry_status(**kw):
        miss = _guard(sentry, "Sentry")
        if miss:
            return miss
        try:
            st = sentry.status()
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        armed = bool(st.get("armed"))
        output = ("Lockdown is ARMED, Boss. Intruders caught: %d." % int(st.get("intruder_count", 0))
                  if armed else "Lockdown is disarmed, Boss. Intruders caught: %d." % int(st.get("intruder_count", 0)))
        return {"ok": True, "output": output, "error": "", "data": st}

    def telegram_status(**kw):
        miss = _guard(telegram, "Telegram")
        if miss:
            return miss
        try:
            st = telegram.status()
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        if not st.get("configured"):
            return {"ok": True, "output": "Telegram is not configured, Boss. Add TELEGRAM_BOT_TOKEN and chat id.",
                    "error": "", "data": st}
        return {"ok": True, "output": f"Telegram {'polling' if st.get('running') else 'configured but idle'}, Boss. "
                                       f"Authorized chats: {st.get('chat_ids')}.", "error": "", "data": st}

    def telegram_test(message="Chikki online, Boss.", **kw):
        miss = _guard(telegram, "Telegram")
        if miss:
            return miss
        try:
            res = telegram.send_message(str(message))
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return _norm(res, "Telegram message sent, Boss.")

    def remote_start(**kw):
        miss = _guard(remote, "Remote")
        return miss or _norm(remote.start(), "Remote uplink online, Boss.")

    def remote_stop(**kw):
        miss = _guard(remote, "Remote")
        return miss or _norm(remote.stop(), "Remote uplink stopped, Boss.")

    def remote_status(**kw):
        miss = _guard(remote, "Remote")
        if miss:
            return miss
        try:
            st = remote.status()
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        if st.get("running"):
            return {"ok": True, "output": f"Remote uplink online at {st.get('url')}, Boss. "
                                           f"Local: {st.get('local_url')}. QR: {st.get('qr_path')}",
                    "error": "", "data": st}
        return {"ok": True, "output": "Remote uplink is offline, Boss.", "error": "", "data": st}

    def gestures_start(**kw):
        miss = _guard(gestures, "Gesture control")
        return miss or _norm(gestures.start(), "Gesture control active, Boss.")

    def gestures_stop(**kw):
        miss = _guard(gestures, "Gesture control")
        return miss or _norm(gestures.stop(), "Gesture control stopped, Boss.")

    def gestures_status(**kw):
        miss = _guard(gestures, "Gesture control")
        if miss:
            return miss
        try:
            st = gestures.status()
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return {"ok": True, "output": "Gesture control is active, Boss." if st.get("active") else
                ("Gesture control is idle: " + str(st.get("error") or "not started") + ", Boss."),
                "error": "", "data": st}

    def watchdog_status(**kw):
        miss = _guard(watchdog, "Watchdog")
        if miss:
            return miss
        try:
            st = watchdog.status()
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return {"ok": True, "output": f"Context is {st.get('context')} (confidence {st.get('confidence')}), "
                                       f"active {st.get('active_minutes')} min, Boss.", "error": "", "data": st}

    def watchdog_toggle(enabled=True, **kw):
        miss = _guard(watchdog, "Watchdog")
        if miss:
            return miss
        if isinstance(enabled, str):
            enabled = enabled.strip().lower() not in ("0", "false", "off", "no", "disable")
        try:
            new = watchdog.set_enabled(bool(enabled))
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return {"ok": True, "output": f"Context watchdog {'enabled' if new else 'disabled'}, Boss.",
                "error": "", "data": {"enabled": new}}

    reg("sentry_arm", "Arm Lockdown Sentry: lock the workstation and monitor the camera for intruders",
        sentry_arm, "sentry", "SENTRY")
    reg("sentry_disarm", "Disarm Lockdown Sentry (PIN required if lockdown_pin is configured)",
        sentry_disarm, "sentry", "SENTRY", {"pin": p("Lockdown PIN if configured", "str")})
    reg("sentry_status", "Report Lockdown Sentry status", sentry_status, "sentry", "SENTRY")
    reg("telegram_status", "Report Telegram bot configuration and polling status",
        telegram_status, "telegram", "COGNITION")
    reg("telegram_test", "Send a test Telegram message to Boss", telegram_test, "telegram", "COGNITION",
        {"message": p("Message text", "str")})
    reg("remote_start", "Start the remote web/phone uplink with QR pairing", remote_start, "remote", "COGNITION")
    reg("remote_stop", "Stop the remote web uplink", remote_stop, "remote", "COGNITION")
    reg("remote_status", "Show remote uplink URL, QR path and connected clients", remote_status, "remote", "COGNITION")
    reg("gestures_start", "Start webcam hand-gesture control (peace=open palm etc.)",
        gestures_start, "gestures", "GHOST")
    reg("gestures_stop", "Stop webcam hand-gesture control", gestures_stop, "gestures", "GHOST")
    reg("gestures_status", "Report hand-gesture control status", gestures_status, "gestures", "GHOST")

    def webcam_capture(camera_index=0, **kw):
        miss = _guard(vision, "Vision")
        if miss:
            return miss
        try:
            return vision.capture_webcam(camera_index=int(camera_index))
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
    reg("webcam_capture", "Capture one photo from webcam camera so Vani can see Boss/environment",
        webcam_capture, "vision", "SEARCH", {"camera_index": p("Camera index (default 0)", "int")})
    reg("watchdog_status", "Report the Predictive Context Watchdog status",
        watchdog_status, "watchdog", "MATRIX")
    reg("watchdog_set_enabled", "Enable or disable the Predictive Context Watchdog",
        watchdog_toggle, "watchdog", "MATRIX", {"enabled": p("True/False", "bool", True)})

    # ------------------------------------------------------------ voice / utility
    def speak(text="", **kw):
        miss = _guard(audio, "Audio")
        if miss:
            return miss
        try:
            audio.speak(str(text), interrupt=True)
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return {"ok": True, "output": str(text), "error": "", "data": {"spoken": True}}

    def stop_speaking(**kw):
        if audio is None:
            return {"ok": True, "output": "Nothing to stop, Boss.", "error": "", "data": None}
        try:
            audio.stop()
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return {"ok": True, "output": "Silence, Boss.", "error": "", "data": None}

    def set_voice(gender="male", **kw):
        try:
            if hasattr(core, "set_voice"):
                res = core.set_voice(str(gender))
            else:
                audio.set_gender(str(gender))
                res = {"ok": True, "output": f"Voice set to {gender}, Boss."}
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return _norm(res, f"Voice set to {gender}, Boss.")

    def set_voice_rate(rate=1.0, **kw):
        try:
            if hasattr(core, "set_voice_rate"):
                res = core.set_voice_rate(_f(rate, 1.0))
            else:
                audio.set_rate(_f(rate, 1.0))
                res = {"ok": True, "output": f"Speech rate set to {rate}, Boss."}
        except Exception as exc:
            return {"ok": False, "output": "", "error": str(exc), "data": None}
        return _norm(res, f"Speech rate set to {rate}, Boss.")

    def calculate(expression="", **kw):
        try:
            value = calculate_expression(str(expression))
        except Exception as exc:
            return {"ok": False, "output": "", "error": f"Cannot calculate: {exc}", "data": None}
        return {"ok": True, "output": f"{expression} = {value}", "error": "", "data": {"value": value}}

    def current_time(**kw):
        now = time.localtime()
        return {"ok": True, "output": time.strftime("%A, %d %B %Y, %I:%M %p", now), "error": "",
                "data": {"epoch": time.time()}}

    def request_shutdown(**kw):
        if hasattr(core, "request_shutdown"):
            try:
                core.request_shutdown()
            except Exception as exc:
                return {"ok": False, "output": "", "error": str(exc), "data": None}
        else:
            event = getattr(core, "shutdown_requested", None)
            if event is not None:
                event.set()
        return {"ok": True, "output": "Powering down core systems, Boss. Goodbye.", "error": "", "data": None}

    reg("speak", "Speak text aloud through Chikki's voice", speak, "voice", "SONIC",
        {"text": p("Text to speak", "str", True)})
    reg("stop_speaking", "Immediately stop Chikki from speaking", stop_speaking, "voice", "SONIC")
    reg("set_voice", "Change Chikki's voice gender (male/female)", set_voice, "voice", "SONIC",
        {"gender": p("male or female", "str", True)})
    reg("set_voice_rate", "Change Chikki's speech rate (0.6 to 1.8)", set_voice_rate, "voice", "SONIC",
        {"rate": p("Rate multiplier", "float", True)})
    reg("calculate", "Evaluate a safe arithmetic expression", calculate, "utility", None,
        {"expression": p("Math expression e.g. 12*(3+4)", "str", True)})
    reg("current_time", "Tell the current date and time", current_time, "utility", None)
    reg("shutdown_assistant", "Politely shut down Chikki and release all subsystems",
        request_shutdown, "assistant", None)

    return registry
