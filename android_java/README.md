# android_java — Java / Android Bridge

The Java module for Indiaya / Vani: Android app project generation (APK/AAB
scaffolding) and PC-to-Android communication over ADB / Wi-Fi sockets.

## Components

| File                              | Role                                       |
|-----------------------------------|--------------------------------------------|
| `src/com/indiaya/AndroidBridge.java`   | ADB wrapper: devices, shell, tap, swipe, install, launch_app, push/pull |
| `src/com/indiaya/ProjectGenerator.java`| Scaffold APK/AAB project from templates    |
| `AndroidManifest.xml` / `build.gradle` | Android project templates                  |
| `activity_main.xml` / `strings.xml` / `MainActivity.java` | App source templates |
| `out/`                             | Generated project output dir               |

## Python Bridge (`chikki/android_java_bridge.py`)

Python calls `adb` via subprocess through `chikki.phone.PhoneBridge`, and
scaffolds projects from the templates in `android_java/`.

### CLI commands

```bash
python hybrid.py java devices
python hybrid.py java connect 192.168.1.50:5555
python hybrid.py java shell echo hello
python hybrid.py java tap 500 1000
python hybrid.py java swipe 100 200 500 600 300
python hybrid.py java install app.apk
python hybrid.py java launch_app com.whatsapp
python hybrid.py java generate MyTestApp com.indiaya.mytestapp apk
```

## Build

Windows PowerShell (checks for adb + JDK):

```powershell
.\build_android_java.ps1
```

Checks for `adb` on PATH and a JDK (`javac`), then scaffolds a project.

## Ready to commit

All template files are included so the module works standalone once `adb` and a
JDK are present on the system. Android devices are controlled through standard
ADB commands over USB or Wi-Fi debugging.
