# Building INDIAYA-Setup.exe

Indiaya is a Python/pygame desktop app. A real Windows executable and installer must be
built **on Windows** - a Linux binary is not a Windows binary and cross-compiling with
PyInstaller is not supported.

## Option A - GitHub Actions (recommended, works from Kali Linux)

1. Push this project to a GitHub repository (`.git` is not required locally; `git init` first).
2. The workflow `.github/workflows/windows-build.yml` runs on a `windows-latest` runner.
3. Trigger it:
   - manually: GitHub -> Actions -> **Build Windows App** -> Run workflow, or
   - push a tag: `git tag v2.1.0 && git push origin v2.1.0`
     (a tagged build is also attached to the GitHub Release automatically).
4. Download the artifacts from the workflow summary page:
   - `INDIAYA-Setup.exe` - the installer
   - `INDIAYA-Portable.zip` - portable version

The workflow runs the test suite, generates the icon, builds `Indiaya.exe` with
PyInstaller (windowed, no console), zips the portable build and compiles the Inno Setup
installer.

## Option B - Build locally on a Windows 10/11 PC

Prerequisites: Python 3.12 (64-bit), [Inno Setup 6](https://jrsoftware.org/isinfo.php).

```powershell
# in the project folder
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt pyinstaller pytest

python -m pytest tests -q
python packaging\make_icon.py
pyinstaller packaging\indiaya.spec --noconfirm

# portable zip
Compress-Archive -Path dist\Indiaya\* -DestinationPath dist\INDIAYA-Portable.zip -Force

# installer (iscc is added by Inno Setup)
& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging\installer.iss
```

## Outputs

| File | Where |
|---|---|
| `Indiaya.exe` (+ `_internal/`) | `dist/Indiaya/` |
| `INDIAYA-Portable.zip` | `dist/` |
| `INDIAYA-Setup.exe` | `dist/` (Inno Setup `OutputDir`) |
| GitHub Actions artifacts | Actions run summary / Releases page |

## Details

- **No console window**: PyInstaller `console=False` in `packaging/indiaya.spec`.
- **Data location**: the installed app stores settings, memory and logs in
  `%APPDATA%\Indiaya\` (not next to the exe), so upgrades never wipe your data.
- **Secrets**: `data/`, `.env` and your `config.json` are excluded from the build. Users
  enter their own API keys via **F2 -> Settings**.
- **Icon**: `python packaging/make_icon.py` regenerates `assets/indiaya.ico` and
  `assets/indiaya_icon.png` (Pillow required).
- **Version metadata**: `packaging/version_info.txt` (shown in the exe file properties).
- **Signing (optional)**: to avoid SmartScreen warnings, sign `Indiaya.exe` and
  `INDIAYA-Setup.exe` with `signtool` using a code-signing certificate.

## Troubleshooting

- `ModuleNotFoundError` at runtime: add the module to `hiddenimports` in the spec.
- Installer build fails: verify `dist/Indiaya/Indiaya.exe` exists and that
  `assets/indiaya.ico` was generated before running `ISCC.exe`.
- Antivirus false positive on an unsigned PyInstaller exe: sign the binary or submit it
  to the vendor; this is common for unsigned one-folder builds.
- Voice input missing: install PyAudio (bundled wheel on Windows) and allow microphone
  access in Windows privacy settings.
