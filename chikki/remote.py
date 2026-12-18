"""Remote control dashboard: LAN HTTP server with token auth, mobile page and QR pairing."""
from __future__ import annotations

import hmac
import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .utils import get_local_ip, truncate

MAX_BODY = 1 << 20

PAGE_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CHIKKI // REMOTE UPLINK</title>
<style>
  :root { --bg:#04070d; --panel:#0a1220; --line:#12324a; --cyan:#00e5ff; --teal:#00e0cc; --amber:#ffb000; --red:#ff3848; --muted:#5d7c93; --text:#d7f6ff; }
  * { box-sizing:border-box; }
  body { margin:0; background:radial-gradient(circle at 50% -10%, #0a2233 0%, var(--bg) 55%); color:var(--text); font-family:'Segoe UI',Roboto,monospace; min-height:100vh; padding:14px; }
  .wrap { max-width:720px; margin:0 auto; }
  header { display:flex; justify-content:space-between; align-items:center; border:1px solid var(--line); background:linear-gradient(90deg,#071522,#0a1220); padding:12px 14px; border-radius:10px; box-shadow:0 0 24px rgba(0,229,255,.12); }
  header h1 { margin:0; font-size:18px; letter-spacing:3px; color:var(--cyan); }
  header h1 span { color:var(--muted); font-size:11px; letter-spacing:2px; display:block; }
  #pill { font-size:11px; padding:4px 10px; border:1px solid var(--teal); color:var(--teal); border-radius:999px; letter-spacing:1px; }
  #pill.off { border-color:var(--red); color:var(--red); }
  .card { border:1px solid var(--line); background:var(--panel); border-radius:10px; padding:12px; margin-top:12px; }
  label { font-size:11px; color:var(--muted); letter-spacing:1.5px; display:block; margin-bottom:6px; }
  .row { display:flex; gap:8px; }
  input[type=text], input[type=password] { flex:1; background:#040b13; color:var(--text); border:1px solid var(--line); border-radius:8px; padding:11px 12px; font-family:inherit; font-size:14px; outline:none; }
  input:focus { border-color:var(--cyan); box-shadow:0 0 0 2px rgba(0,229,255,.15); }
  button { background:#062234; color:var(--cyan); border:1px solid var(--cyan); border-radius:8px; padding:11px 14px; font-family:inherit; font-weight:600; letter-spacing:1px; cursor:pointer; }
  button:active { transform:scale(.97); }
  button.alt { color:var(--amber); border-color:var(--amber); background:#1c1404; }
  button.danger { color:var(--red); border-color:var(--red); background:#1e0609; }
  .grid { display:grid; grid-template-columns:repeat(2,1fr); gap:8px; }
  .cell { border:1px solid var(--line); border-radius:8px; padding:9px 10px; background:#060e18; }
  .cell .k { font-size:10px; color:var(--muted); letter-spacing:1.5px; }
  .cell .v { font-size:15px; color:var(--cyan); margin-top:3px; word-break:break-word; }
  .cell .v.red { color:var(--red); }
  .cell .v.green { color:var(--teal); }
  #log { height:190px; overflow-y:auto; border:1px solid var(--line); border-radius:8px; background:#040a12; padding:10px; font-size:13px; line-height:1.45; margin-bottom:10px; }
  .line { margin-bottom:7px; }
  .who { color:var(--muted); font-size:10px; letter-spacing:1px; display:block; }
  .boss { color:#ffd479; }
  .chikki { color:var(--cyan); }
  .buttons { display:flex; flex-wrap:wrap; gap:8px; margin-top:10px; }
  .buttons button { flex:1 1 30%; padding:10px 8px; font-size:12px; }
  #shot { width:100%; border:1px solid var(--line); border-radius:8px; margin-top:10px; display:none; }
  footer { color:var(--muted); font-size:10px; letter-spacing:1.5px; text-align:center; margin:14px 0 4px; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>CHIKKI<span>REMOTE UPLINK · BOSS ONLY</span></h1>
    <div id="pill" class="off">OFFLINE</div>
  </header>

  <div class="card">
    <label>ACCESS TOKEN</label>
    <div class="row">
      <input id="token" type="password" placeholder="Paste remote token" autocomplete="off">
      <button id="save">SAVE</button>
    </div>
  </div>

  <div class="card">
    <label>WORKSTATION TELEMETRY</label>
    <div class="grid">
      <div class="cell"><div class="k">MODE</div><div class="v" id="mode">—</div></div>
      <div class="cell"><div class="k">STATUS</div><div class="v" id="status">—</div></div>
      <div class="cell"><div class="k">CONTEXT</div><div class="v" id="context">—</div></div>
      <div class="cell"><div class="k">WORKSTATION</div><div class="v" id="locked">—</div></div>
      <div class="cell"><div class="k">SENTRY</div><div class="v" id="sentry">—</div></div>
      <div class="cell"><div class="k">COGNITION</div><div class="v" id="cognition">—</div></div>
    </div>
  </div>

  <div class="card">
    <label>COMMAND CHANNEL</label>
    <div id="log"><div class="line"><span class="who">SYSTEM</span><span class="chikki">Uplink ready. Enter token and send a command, Boss.</span></div></div>
    <div class="row">
      <input id="cmd" type="text" placeholder="Chikki, laptop lock karo" autocomplete="off">
      <button id="send">SEND</button>
    </div>
    <div class="buttons">
      <button data-cmd="Chikki, status batao">STATUS</button>
      <button data-action="shot" class="alt">SCREENSHOT</button>
      <button data-cmd="Chikki, laptop lock karo" class="alt">LOCK PC</button>
      <button data-cmd="Chikki, initiate lockdown protocol" class="danger">LOCKDOWN</button>
      <button data-action="unlock" class="alt">UNLOCK</button>
      <button data-cmd="Chikki, system matrix dikhao" class="alt">MATRIX</button>
    </div>
    <img id="shot" alt="Workstation screenshot">
  </div>

  <footer>CHIKKI AI ASSISTANT · AES-GRADE TOKEN CHANNEL · LAN ONLY</footer>
</div>
<script>
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var params = new URLSearchParams(window.location.search);
  var token = params.get('token') || localStorage.getItem('chikki_token') || '';
  $('token').value = token;

  function setPill(on, text) {
    var pill = $('pill');
    pill.textContent = text || (on ? 'ONLINE' : 'OFFLINE');
    pill.className = on ? '' : 'off';
  }
  function addLine(who, text, cls) {
    var div = document.createElement('div');
    div.className = 'line';
    var w = document.createElement('span');
    w.className = 'who';
    w.textContent = who;
    var b = document.createElement('span');
    b.className = cls || 'chikki';
    b.textContent = String(text);
    div.appendChild(w);
    div.appendChild(b);
    $('log').appendChild(div);
    $('log').scrollTop = $('log').scrollHeight;
  }
  function headers() {
    return { 'X-Chikki-Token': token, 'Content-Type': 'application/json' };
  }
  async function readError(res) {
    try {
      var data = await res.json();
      return data.error || data.reply || ('HTTP ' + res.status);
    } catch (e) {
      return 'HTTP ' + res.status;
    }
  }
  function cell(id, text, cls) {
    var el = $(id);
    el.textContent = text;
    el.className = 'v' + (cls ? ' ' + cls : '');
  }
  async function refresh() {
    if (!token) { setPill(false, 'NO TOKEN'); return; }
    try {
      var res = await fetch('/api/state', { headers: headers(), cache: 'no-store' });
      if (!res.ok) { setPill(false, 'AUTH FAIL'); return; }
      var data = await res.json();
      var st = data.state || {};
      cell('mode', st.mode || '—');
      cell('status', st.status || '—');
      cell('context', st.context_text || '—');
      cell('locked', st.locked ? 'LOCKED' : 'UNLOCKED', st.locked ? 'red' : 'green');
      var sen = data.sentry || {};
      cell('sentry', sen.armed ? ('ARMED · ' + (sen.intruder_count || 0) + ' ALERTS') : 'STANDBY',
           sen.armed ? 'red' : 'green');
      cell('cognition', st.offline ? 'OFFLINE FALLBACK' : 'CLOUD ONLINE',
           st.offline ? '' : 'green');
      setPill(true, 'ONLINE');
    } catch (e) {
      setPill(false, 'UNREACHABLE');
    }
  }
  async function send(text) {
    text = String(text || '').trim();
    if (!text) { return; }
    if (!token) { addLine('SYSTEM', 'Enter the access token first, Boss.'); return; }
    addLine('BOSS', text, 'boss');
    try {
      var res = await fetch('/api/command', {
        method: 'POST', headers: headers(), body: JSON.stringify({ text: text })
      });
      var data = await res.json();
      if (!res.ok) { addLine('CHIKKI', await Promise.resolve(data.error || data.reply || ('HTTP ' + res.status))); }
      else { addLine('CHIKKI', data.reply || data.error || 'Done, Boss.'); }
    } catch (e) {
      addLine('CHIKKI', 'Uplink error: ' + e.message);
    }
    refresh();
  }
  async function screenshot() {
    if (!token) { addLine('SYSTEM', 'Enter the access token first, Boss.'); return; }
    addLine('SYSTEM', 'Requesting screen capture...');
    try {
      var res = await fetch('/api/screenshot', { headers: { 'X-Chikki-Token': token }, cache: 'no-store' });
      if (!res.ok) { addLine('CHIKKI', await readError(res)); return; }
      var blob = await res.blob();
      var img = $('shot');
      img.src = URL.createObjectURL(blob);
      img.style.display = 'block';
      addLine('SYSTEM', 'Screenshot received (' + Math.round(blob.size / 1024) + ' KB).');
    } catch (e) {
      addLine('CHIKKI', 'Screenshot failed: ' + e.message);
    }
  }

  $('save').addEventListener('click', function () {
    token = $('token').value.trim();
    localStorage.setItem('chikki_token', token);
    addLine('SYSTEM', token ? 'Token saved.' : 'Token cleared.');
    refresh();
  });
  $('token').addEventListener('change', function () {
    token = $('token').value.trim();
    localStorage.setItem('chikki_token', token);
    refresh();
  });
  $('send').addEventListener('click', function () { send($('cmd').value); $('cmd').value = ''; });
  $('cmd').addEventListener('keydown', function (ev) {
    if (ev.key === 'Enter') { send($('cmd').value); $('cmd').value = ''; }
  });
  document.querySelectorAll('[data-cmd]').forEach(function (btn) {
    btn.addEventListener('click', function () { send(btn.getAttribute('data-cmd')); });
  });
  document.querySelector('[data-action="shot"]').addEventListener('click', screenshot);
  document.querySelector('[data-action="unlock"]').addEventListener('click', function () {
    var pin = window.prompt('Lockdown PIN (leave blank if none was set):') || '';
    send(pin ? ('Chikki, unlock lockdown ' + pin) : 'Chikki, unlock lockdown');
  });
  refresh();
  setInterval(refresh, 6000);
})();
</script>
</body>
</html>
"""


class _RemoteHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 16

    def __init__(self, address, app):
        super().__init__(address, _RemoteHandler)
        self.app = app


class _RemoteHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ChikkiRemote/2.0"

    def log_message(self, fmt, *args):
        app = getattr(self.server, "app", None)
        if app is not None and app.log is not None:
            try:
                app.log.debug("remote %s - %s", self.address_string(), fmt % args)
            except Exception:
                pass

    @property
    def app(self):
        return self.server.app

    def _send_bytes(self, body: bytes, content_type: str, status: int = 200):
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if body:
                self.wfile.write(body)
        except Exception:
            pass

    def _send_json(self, payload: dict, status: int = 200):
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status)

    def _body_token(self):
        return ""

    def _extract_token(self, body_token: str = "") -> str:
        token = self.headers.get("X-Chikki-Token") or ""
        if not token:
            auth = self.headers.get("Authorization") or ""
            if auth.lower().startswith("bearer "):
                token = auth[7:].strip()
        if not token:
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            token = (qs.get("token") or [""])[0]
        if not token and body_token:
            token = body_token
        return str(token or "")

    def _authorized(self, body_token: str = "") -> bool:
        expected = str(self.app.config.get("remote_token") or "")
        supplied = self._extract_token(body_token)
        if not expected or not supplied:
            return False
        return hmac.compare_digest(supplied, expected)

    def _read_body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except Exception:
            length = 0
        if length < 0 or length > MAX_BODY:
            return None, "request body too large"
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}, ""
        ctype = (self.headers.get("Content-Type") or "").lower()
        text = raw.decode("utf-8", "replace")
        if "application/json" in ctype or text.lstrip().startswith("{"):
            try:
                data = json.loads(text)
            except Exception:
                return None, "invalid JSON body"
            if not isinstance(data, dict):
                return None, "JSON body must be an object"
            return data, ""
        try:
            qs = urllib.parse.parse_qs(text, keep_blank_values=True)
            return {k: v[0] if v else "" for k, v in qs.items()}, ""
        except Exception:
            return None, "invalid form body"

    # ------------------------------------------------------------------ GET
    def do_GET(self):
        app = self.app
        app._count_request()
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path or "/"
        try:
            if path in ("/", "/index.html"):
                self._send_bytes(PAGE_HTML.encode("utf-8"), "text/html; charset=utf-8")
                return
            if path == "/favicon.ico":
                self._send_bytes(b"", "image/x-icon", 204)
                return
            if path == "/api/state":
                if not self._authorized():
                    self._send_json({"ok": False, "error": "Unauthorized. Valid token required, Boss."}, 401)
                    return
                app._note_client(self.client_address[0])
                self._send_json(app._state_payload())
                return
            if path == "/api/screenshot":
                if not self._authorized():
                    self._send_json({"ok": False, "error": "Unauthorized. Valid token required, Boss."}, 401)
                    return
                app._note_client(self.client_address[0])
                ok, payload, status = app._screenshot()
                if not ok:
                    self._send_json(payload, status)
                    return
                self._send_bytes(payload, "image/png", 200)
                return
            if path == "/api/qr.png":
                if not self._authorized():
                    self._send_json({"ok": False, "error": "Unauthorized. Valid token required, Boss."}, 401)
                    return
                app._note_client(self.client_address[0])
                qr = Path(app.qr_path) if app.qr_path else None
                if qr is None or not qr.is_file():
                    app._generate_qr()
                    qr = Path(app.qr_path) if app.qr_path else None
                if qr is None or not qr.is_file():
                    self._send_json({"ok": False, "error": "QR code not available."}, 404)
                    return
                try:
                    self._send_bytes(qr.read_bytes(), "image/png")
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, 500)
                return
            if path == "/api/health":
                self._send_json({"ok": True, "service": "chikki-remote", "auth_required": True})
                return
            self._send_json({"ok": False, "error": "Not found"}, 404)
        except Exception as exc:
            app._log_error("GET %s: %s" % (path, exc))
            self._send_json({"ok": False, "error": "Server error"}, 500)

    # ----------------------------------------------------------------- POST
    def do_POST(self):
        app = self.app
        app._count_request()
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path or "/"
        if path != "/api/command":
            self._send_json({"ok": False, "error": "Not found"}, 404)
            return
        data, err = self._read_body()
        if data is None:
            self._send_json({"ok": False, "error": err or "bad request"}, 400)
            return
        if not self._authorized(body_token=str(data.get("token") or "")):
            self._send_json({"ok": False, "error": "Unauthorized. Valid token required, Boss."}, 401)
            return
        app._note_client(self.client_address[0])
        text = str(data.get("text") or data.get("command") or "").strip()
        if not text:
            self._send_json({"ok": False, "error": "No command text provided, Boss."}, 400)
            return
        text = truncate(text, 2000)
        if app.core is None:
            self._send_json({"ok": False, "error": "Core is not attached, Boss."}, 503)
            return
        speak = data.get("speak")
        if speak is None:
            speak = True if bool(app.config.get("speak_remote", False)) else None
        else:
            speak = bool(speak)
        try:
            result = app.core.handle_command(text, source="remote", speak=speak)
        except Exception as exc:
            app._log_error("command error: %s" % exc)
            self._send_json({"ok": False, "error": f"Core error, Boss: {exc}", "reply": ""}, 500)
            return
        if isinstance(result, str):
            result = {"ok": True, "reply": result}
        if not isinstance(result, dict):
            result = {"ok": True, "reply": str(result)}
        reply = str(result.get("reply") or result.get("output") or result.get("error") or "Done, Boss.")
        payload = {
            "ok": bool(result.get("ok", True)),
            "reply": reply,
            "tool": result.get("tool"),
            "mode": result.get("mode"),
            "offline": result.get("offline"),
            "error": "" if result.get("ok", True) else str(result.get("error") or reply),
        }
        self._send_json(payload, 200)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Allow", "GET, POST, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()


class RemoteServer:
    def __init__(self, config, core=None, state=None, memory=None, logger=None):
        self.config = config
        self.core = core
        self.state = state
        self.memory = memory
        self.log = logger

        self._server = None
        self._thread = None
        self._lock = threading.RLock()
        self.port = None
        self.url = ""
        self.local_url = ""
        self.qr_path = Path(self.config.db_path).parent / "remote_qr.png"
        self.qr_ascii = ""
        self.qr_error = ""
        self._clients = {}
        self.requests = 0

    @property
    def running(self) -> bool:
        return bool(self._server is not None and self._thread is not None and self._thread.is_alive())

    def _log_error(self, msg: str):
        if self.log is not None:
            try:
                self.log.warning("Remote: %s", msg)
            except Exception:
                pass

    def _count_request(self):
        self.requests += 1

    def _note_client(self, ip: str):
        now = time.time()
        with self._lock:
            self._clients[str(ip)] = now
            cutoff = now - 60.0
            for key in [k for k, v in self._clients.items() if v < cutoff]:
                self._clients.pop(key, None)
            count = len(self._clients)
        if self.state is not None:
            try:
                self.state.remote_clients = count
            except Exception:
                pass

    def active_clients(self) -> int:
        now = time.time()
        with self._lock:
            cutoff = now - 60.0
            for key in [k for k, v in self._clients.items() if v < cutoff]:
                self._clients.pop(key, None)
            return len(self._clients)

    # ------------------------------------------------------------------ QR
    def _page_url(self, host: str) -> str:
        token = str(self.config.get("remote_token") or "")
        base = f"http://{host}:{self.port}/"
        return f"{base}?token={urllib.parse.quote(token)}" if token else base

    def _generate_qr(self):
        self.qr_error = ""
        url = self.url or self._page_url(get_local_ip())
        try:
            import qrcode
            qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M,
                               box_size=8, border=2)
            qr.add_data(url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white")
            path = Path(self.qr_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            img.save(str(path))
            self.qr_path = path
            try:
                matrix = qr.get_matrix()
                self.qr_ascii = "\n".join(
                    "".join("██" if cell else "  " for cell in row) for row in matrix)
            except Exception:
                self.qr_ascii = ""
            return True
        except Exception as exc:
            self.qr_error = str(exc)
            self._log_error(f"QR generation failed: {exc}")
            return False

    def qr_image_bytes(self):
        path = Path(self.qr_path) if self.qr_path else None
        if path is None or not path.is_file():
            self._generate_qr()
            path = Path(self.qr_path) if self.qr_path else None
        if path is None or not path.is_file():
            return None
        try:
            return path.read_bytes()
        except Exception:
            return None

    # ------------------------------------------------------------ lifecycle
    def start(self):
        with self._lock:
            if self.running:
                return {"ok": True, "output": "Remote server already running, Boss.", "error": "",
                        "data": self.status()}
            host = "0.0.0.0"
            try:
                requested = int(self.config.get("remote_port") if self.config.get("remote_port") is not None else 8765)
            except Exception:
                requested = 8765
            try:
                server = _RemoteHTTPServer((host, requested), self)
            except OSError as exc:
                self._log_error(f"Could not bind port {requested}: {exc}")
                return {"ok": False, "output": "",
                        "error": f"Could not bind remote port {requested}, Boss: {exc}", "data": {}}
            self._server = server
            self.port = int(server.server_address[1])
            lan_ip = get_local_ip()
            self.url = self._page_url(lan_ip)
            self.local_url = self._page_url("127.0.0.1")
            self._thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2},
                                            name="chikki-remote", daemon=True)
            self._thread.start()
            self._generate_qr()
            if self.state is not None:
                try:
                    self.state.remote_clients = self.active_clients()
                except Exception:
                    pass
            return {
                "ok": True,
                "output": f"Remote uplink live at {self.url} — scan the QR or open the link, Boss.",
                "error": "",
                "data": {"url": self.url, "local_url": self.local_url, "port": self.port,
                         "qr_path": str(self.qr_path), "qr_ascii": self.qr_ascii,
                         "qr_error": self.qr_error},
            }

    def stop(self):
        with self._lock:
            server = self._server
            thread = self._thread
            self._server = None
            self._thread = None
            if server is not None:
                try:
                    server.shutdown()
                except Exception:
                    pass
                try:
                    server.server_close()
                except Exception:
                    pass
            if thread is not None and thread.is_alive() and thread is not threading.current_thread():
                try:
                    thread.join(timeout=2.0)
                except Exception:
                    pass
            with self._lock:
                self._clients.clear()
            if self.state is not None:
                try:
                    self.state.remote_clients = 0
                except Exception:
                    pass
        return {"ok": True, "output": "Remote uplink stopped, Boss.", "error": "", "data": {}}

    # ------------------------------------------------------------- payloads
    def _state_payload(self):
        payload = {"ok": True, "state": {}, "sentry": None, "brain": None,
                   "remote": {"port": self.port, "clients": self.active_clients()}}
        if self.state is not None:
            try:
                payload["state"] = self.state.snapshot()
            except Exception:
                payload["state"] = {}
        core = self.core
        if core is not None:
            sentry = getattr(core, "sentry", None)
            if sentry is not None:
                try:
                    payload["sentry"] = sentry.status()
                except Exception:
                    pass
            brain = getattr(core, "brain", None)
            if brain is not None:
                try:
                    payload["brain"] = brain.status()
                except Exception:
                    pass
        return payload

    def _screenshot(self):
        core = self.core
        vision = getattr(core, "vision", None) if core is not None else None
        if vision is None:
            return False, {"ok": False, "error": "Screen vision is not available, Boss."}, 503
        try:
            cap = vision.capture()
        except Exception as exc:
            return False, {"ok": False, "error": f"Capture failed, Boss: {exc}"}, 500
        if not cap.get("ok"):
            return False, {"ok": False, "error": cap.get("error") or "Capture failed, Boss."}, 502
        try:
            data = Path(cap["path"]).read_bytes()
        except Exception as exc:
            return False, {"ok": False, "error": f"Could not read capture: {exc}"}, 500
        return True, data, 200

    def status(self):
        token = str(self.config.get("remote_token") or "")
        tail = token[-4:] if len(token) > 4 else ("set" if token else "missing")
        return {
            "running": self.running,
            "port": self.port,
            "url": self.url,
            "local_url": self.local_url,
            "qr_path": str(self.qr_path),
            "qr_available": bool(self.qr_path and Path(self.qr_path).is_file()),
            "qr_error": self.qr_error,
            "clients": self.active_clients(),
            "requests": self.requests,
            "token": f"***{tail}",
            "token_set": bool(token),
        }
