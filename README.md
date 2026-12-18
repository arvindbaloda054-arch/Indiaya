# Indiaya Ultra

**Vani + Chikki** - a futuristic, voice-controlled personal AI assistant for Windows.

Indiaya is a desktop application with an animated holographic HUD, two Indian AI personas,
real PC automation, persistent memory and a built-in coding agent.

| | |
|---|---|
| **Product** | Indiaya Ultra |
| **Version** | 2.3.0 |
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
```

## Privacy and security

- AI API keys live only on your Vercel backend - the Windows app never stores or asks for them.
- Settings and memory live locally in `%APPDATA%\Indiaya\` and are never included in
  distributed builds.
- The uninstaller removes the application but keeps your personal data folder.
- Destructive PC actions ask for confirmation.
