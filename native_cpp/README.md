# native_cpp — High-Speed C++ Engine

The C++ engine for Indiaya / Vani: ultra-fast system/hardware tasks,
low-latency audio/command processing, and lightweight 3D / car-racing mini-games,
exposed cleanly to Python over a JSON-lines protocol on stdin/stdout.

## Commands

| Command      | Description                              |
|--------------|------------------------------------------|
| `sysinfo`    | Platform telemetry snapshot (CPU/RAM/disk) |
| `bench`      | Compute benchmark (iterations)           |
| `echo`       | Echo payload back                        |
| `version`    | Engine version string                    |
| `race_game`  | Lightweight car-racing mini-game        |
| `quit`       | Shutdown the engine                     |

Python sends one JSON line per request: `{"cmd": "sysinfo"}` (bare commands also work).
The engine replies with one JSON line: `{"ok": true, "type": "sysinfo", "data": {...}, "error": ""}`.

## Build

Windows PowerShell (checks for CMake + g++/gcc, vendors nlohmann/json):

```powershell
.\build_native_cpp.ps1
```

Or with CMake directly:

```bash
cd native_cpp
cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
```

## Files

- `include/engine.h` — engine interface
- `src/engine.cpp` — command dispatch implementation
- `src/engine_main.cpp` — stdin/stdout REPL entry point
- `CMakeLists.txt` — CMake build
- `vendor/` — vendored nlohmann/json header (downloaded by build script if missing)
- `build/` — output binaries
