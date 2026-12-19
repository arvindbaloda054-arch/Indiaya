# Indiaya Ultra

**Vani + Chikki** - a futuristic, voice-controlled personal AI assistant for Windows.

Indiaya is a desktop application with an animated holographic HUD, two Indian AI personas,
real PC automation, persistent memory and a built-in coding agent.

| | |
|---|---|
| **Product** | Indiaya Ultra |
| **Version** | 2.5.1 |
| **Personas** | **Vani** (female, default) and **Chikki** (male) - switch with *"switch to chikki"* / *"vani mode"* |
| **AI backend** | Vercel serverless (Gemini) - optional, all AI keys stay on Vercel |
| **Platform** | Windows 10 / 11 (x64) |
| **Installer** | `INDIAYA-Setup.exe` (Inno Setup wizard) |
| **Portable** | `INDIAYA-Portable.zip` (no installation needed) |

---

## Install (end users)

1. Download `INDIAYA-Setup.exe`.
2. Double-click it and follow the wizard (Next -> Install).
3. Launch **Indiaya** from the Start Menu or the desktop shortcut.

No Python, terminal, Ubuntu, Kali or development tools are required - the runtime is bundled.
The portable zip works the same way: extract it and run `Indiaya.exe`.

> The installer is not code-signed, so Windows SmartScreen may show
> "Windows protected your PC". Click **More info -> Run anyway**.
> This disappears entirely if you sign the build with a code-signing certificate.

## First run

- The holographic HUD opens automatically (no terminal window).
- Press **F2** to open the graphical **Settings** screen.
- Paste your **Vercel backend URL** (see `backend/README.md`). The Gemini API key lives
  **only on Vercel** - the desktop app never asks for or stores any AI API key.
  `BRAIN LINK` shows `ONLINE // VERCEL` once connected.

### Online vs offline

| Feature | Internet | Notes |
|---|---|---|
| AI conversation / reasoning | Required | Through your Vercel backend (key stays on Vercel) |
| Web search / research | Required | |
| Voice output (TTS) | Neural voice needs internet | Gemini TTS via backend; Windows SAPI fallback works offline |
| Voice input (STT) | Depends | Windows speech or Google STT (online) |
| HUD, personas, settings | Offline | |
| PC control (apps, files, screenshots, OCR, volume, windows) | Offline | Windows PowerShell automation |
| Python execution / coding agent / project builder | Offline | Uses the bundled interpreter |
| Memory (Cerebro) | Offline | SQLite database |

## Updates

Indiaya checks GitHub Releases at startup. When a new version exists, a popup appears in
the HUD: **U** downloads `INDIAYA-Setup.exe`, **Y** launches the installer. You can also
type *"update check"* in the command bar. The check can be disabled in Settings.

## Backend (Vercel)

The AI brain and the natural neural voice are served by a small Vercel backend in
`backend/` (`api/agent.js`, `api/chat.js`, `api/tts.js`). Deploy it once, set
`GEMINI_API_KEY` in Vercel Environment Variables, and paste the URL in Settings.
Full instructions: `backend/README.md`.

## Keyboard shortcuts

| Key | Action |
|---|---|
| `Enter` / `T` | Type a command |
| `Space` | Barge-in (stop speaking) |
| `1-8` | HUD modes |
| `F1` | Help |
| `U` / `Y` | Download / install update (when popup is shown) |
| **`F2`** | **Settings** |
| `F11` | Fullscreen |
| `Esc` | Exit |

## Voice

Both wake words work: **"Vani"** and **"Chikki"** (also "Indiaya", "hey Indiaya").
Switch voice gender with *"female voice"* / *"male voice"*, or by switching persona.

---

## Development

```bash
python3 main.py              # HUD
python3 main.py --headless   # console mode
python3 -m pytest tests -q   # test suite (165 tests)
cd backend && npm test      # backend smoke tests (mocked Gemini)
```

Requirements: see `requirements.txt` (`python setup.py` installs and diagnoses them).

## Building the Windows app

A genuine Windows `.exe` cannot be produced on Linux - the recommended path is the
included GitHub Actions workflow, which builds the real executable and installer on a
Windows runner. See `packaging/BUILD.md` for full details.

```
.github/workflows/windows-build.yml   -> dist/INDIAYA-Setup.exe + dist/INDIAYA-Portable.zip
packaging/indiaya.spec                -> PyInstaller (windowed, no console)
packaging/installer.iss               -> Inno Setup installer
packaging/version_info.txt            -> Windows version metadata
packaging/make_icon.py                -> assets/indiaya.ico + assets/indiaya_icon.png
```

## Project structure

```
main.py                  entry point (HUD on the main thread, console fallback)
chikki/
  personas.py            Vani + Chikki dual-persona system
  hud.py                 animated holographic interface (pygame, 60 FPS)
  settings_screen.py     in-HUD graphical settings (F2)
  brain.py               LLM router (Vercel backend first, then OpenAI-compatible/Gemini/OpenRouter)
  backend_client.py      client for the Vercel backend (chat + neural TTS)
  updater.py             GitHub Releases update check, download and install
  voice.py               wake-word voice loop (Vani/Chikki/Indiaya)
  audio.py               TTS engine + lip-sync envelope
  control.py             PC automation (native Windows + WSL bridges)
  core.py                intent routing, persona switching, command engine
  memory.py              Cerebro persistent memory (SQLite)
  builder.py             autonomous project builder
  vision.py              screen capture + OCR
  sentry.py              lockdown security
  skills.py / tools.py   tool registry (111 tools)
  prometheus.py          runtime skill learning
  remote.py / phone.py   LAN remote + phone bridge
  telegram_bot.py        Telegram control
  studio/                code studio UI
backend/                 Vercel serverless backend (Gemini chat + neural TTS)
packaging/               Windows build assets
tests/                   pytest suite
native_cpp/              C++ engine (high-speed PC control, 3D/game builder)
android_java/            Java / Android bridge (APK/AAB scaffolding, ADB control)
```

## Hybrid Architecture (Python + C++ + Java)

Indiaya is a hybrid architecture combining three languages, each running its own
module, connected through the unified launcher `chikki/hybrid.py`.

| Module | Role | Responsibilities | Bridge |
|--------|------|------------------|--------|
| **Python Core** (`chikki/`) | AI Brain & Orchestration | Vercel + Gemini/OpenAI/OpenRouter brain, Hindi/Hinglish/English voice commands, HUD, GitHub auto-updater | Main controller |
| **C++ Engine** (`native_cpp/`) | High-Speed PC Control & 3D/Game Builder | Low-latency system/hardware tasks, audio/command processing, 3D/car-racing mini-games | `native_cpp_bridge.py` |
| **Java / Android Bridge** (`android_java/`) | Phone Control & App Builder | APK/AAB project generation, ADB/Wi-Fi PC-to-Android communication | `android_java_bridge.py` |

### Unified CLI launcher

All modules connect through `chikki/hybrid.py`:

```bash
# Show status of all three modules
python hybrid.py status

# C++ engine commands
python hybrid.py cpp sysinfo
python hybrid.py cpp bench
python hybrid.py cpp version
python hybrid.py cpp echo hello
python hybrid.py cpp race_game
python hybrid.py cpp quit

# Java / Android commands
python hybrid.py java devices
python hybrid.py java shell echo hello
python hybrid.py java generate MyTestApp com.indiaya.mytestapp apk
```

### C++ Engine (`native_cpp/`)

The C++ engine (`native_cpp/`) exposes ultra-fast native capabilities to Python
via a JSON-lines protocol over stdin/stdout:

- `sysinfo` — platform telemetry snapshot
- `bench` — compute benchmark
- `echo` — echo payload back
- `version` — engine version string
- `quit` — shutdown
- `race_game` — lightweight car-racing mini-game

Build it with:

```powershell
.\build_native_cpp.ps1
```

Checks for CMake and g++/gcc, vendors the nlohmann/json header, then compiles
`engine.exe` into `native_cpp/build/`. If a compiler is missing, Python keeps
running in stub mode so the assistant stays operational.

### Java / Android Bridge (`android_java/`)

The Java module (`android_java/`) provides Android app project generation
and PC-to-Android communication over ADB/Wi-Fi sockets:

- `devices` — list connected Android phones via ADB
- `connect <host>` — wireless ADB connection (e.g. `192.168.1.50:5555`)
- `shell <cmd>` — run adb shell command on device
- `tap <x> <y>` / `swipe` — touch input
- `push` / `pull` — file transfer
- `install <apk>` / `launch_app <pkg>` — app control
- `generate <app> <package> <kind>` — scaffold APK/AAB project from templates

Build/run:

```powershell
.\build_android_java.ps1
```

Checks for adb on PATH and a JDK (`javac`), then scaffolds an Android project.

### Integration & Tests

All three modules connect through `chikki/hybrid.py`. Run the hybrid test
suite:

```bash
python tests/test_hybrid.py
```

### Project structure (updated)

```
main.py                  entry point (HUD on the main thread, console fallback)
chikki/
  hybrid.py              unified launcher (Python <-> C++ <-> Java)
  native_cpp_bridge.py   Python bridge to the C++ engine
  android_java_bridge.py Python bridge to Android/Java
  ...
native_cpp/              C++ engine (source, headers, CMakeLists)
android_java/            Java bridge (templates, source, ProjectGenerator)
tests/
  test_hybrid.py         hybrid architecture tests
backend/                 Vercel serverless backend
packaging/               Windows build assets
tests/                   pytest suite
```


## Privacy and security

- AI API keys live only on your Vercel backend - the Windows app never stores or asks for them.
- Settings and memory live locally in `%APPDATA%\Indiaya\` and are never included in
  distributed builds.
- The uninstaller removes the application but keeps your personal data folder.
- Destructive PC actions ask for confirmation.
