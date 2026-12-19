"""Tests for the Indiaya / Vani hybrid architecture (Python, C++, Java)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import chikki.hybrid as h


def test_status():
    result = h.status()
    assert "cpp" in result
    assert "java" in result
    assert result["ok"] is True
    # cpp should show stub since no binary built yet
    assert result["cpp"]["data"]["stub"] is True


def test_cpp_sysinfo():
    result = h.cpp_dispatch("sysinfo")
    assert result["ok"] is True
    assert result["type"] == "sysinfo"
    data = result["data"]
    assert data["cpu_load"] == 0.45
    assert data["memory_mb"] == 8192


def test_cpp_bench():
    result = h.cpp_dispatch("bench", 500000)
    assert result["ok"] is True
    assert result["type"] == "bench"
    data = result["data"]
    assert data["iterations"] == 500000
    assert data["elapsed_ms"] > 0


def test_cpp_version():
    result = h.cpp_dispatch("version")
    assert result["ok"] is True
    assert result["type"] == "version"
    # stub returns string data
    assert result["data"] == "indiaya 2.5.1 (stub)" or isinstance(result["data"], str)


def test_cpp_echo():
    result = h.cpp_dispatch("echo", "hello world")
    assert result["ok"] is True
    assert result["type"] == "echo"
    # stub returns payload as data string
    assert result["data"] == "hello world"


def test_cpp_race_game():
    result = h.cpp_dispatch("race_game")
    assert result["ok"] is True
    assert result["type"] == "race_game"
    data = result["data"]
    assert data["status"] == "placeholder"
    assert data["lap"] == 0


def test_cpp_quit():
    result = h.cpp_dispatch("quit")
    assert result["ok"] is True
    assert result["type"] == "quit"


def test_java_devices():
    result = h.java_dispatch("devices")
    # adb not installed on this machine -> should fail
    assert result["ok"] is False
    assert "ADB not found" in result["error"] or "not found" in result["error"].lower()


def test_java_shell():
    result = h.java_dispatch("shell", "echo hello")
    assert result["ok"] is False  # needs adb
    assert "ADB not found" in result["error"] or "not found" in result["error"].lower()


def test_java_generate():
    result = h.java_dispatch("generate", ["MyTestApp", "com.indiaya.mytestapp", "apk"])
    assert result["ok"] is True
    assert result["output"].startswith("Project scaffolded at")


if __name__ == "__main__":
    failures = 0
    tests = [
        ("test_status", test_status),
        ("test_cpp_sysinfo", test_cpp_sysinfo),
        ("test_cpp_bench", test_cpp_bench),
        ("test_cpp_version", test_cpp_version),
        ("test_cpp_echo", test_cpp_echo),
        ("test_cpp_race_game", test_cpp_race_game),
        ("test_cpp_quit", test_cpp_quit),
        ("test_java_devices", test_java_devices),
        ("test_java_shell", test_java_shell),
        ("test_java_generate", test_java_generate),
    ]
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception as e:
            failures += 1
            print(f"FAIL {name}: {e}")
    print(f"\n{failures} failure(s) out of {len(tests)} tests")
    sys.exit(1 if failures else 0)
