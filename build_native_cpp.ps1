#!/usr/bin/env pwsh
# PowerShell script: Build native_cpp C++ engine (engine.exe)
# Checks: CMake, g++ (or MinGW), nlohmann/json header

$ProgressPreference = 'SilentlyContinue'
$IndiayaRoot = Resolve-Path . | Select-Object -ExpandProperty Path
$CppRoot = Join-Path $IndiayaRoot "native_cpp"
$BuildDir = Join-Path $CppRoot "build"

# ---- Check C++ compiler ----
Write-Host "`n=== Checking C++ compiler ==="
$hasGcc = (Get-Command g++ -ErrorAction SilentlyContinue) -ne $null
$hasCxx = (Get-Command gcc -ErrorAction SilentlyContinue) -ne $null
if (-not $hasGcc) {
    if (-not $hasCxx) {
        Write-Warning "No C++ compiler (g++/gcc) found on PATH."
        Write-Warning "Install MinGW or MSVC and re-run, or build native_cpp manually."
        return
    }
    Write-Host "Using gcc/g++ from: $(which gcc)"
} else {
    Write-Host "Using g++ from: $(which g++)"
}

# ---- Check CMake ----
Write-Host "`n=== Checking CMake ==="
if (-not (Get-Command cmake -ErrorAction SilentlyContinue)) {
    Write-Warning "CMake not found. Install CMake and re-run."
    return
}
Write-Host "CMake found: $(cmake --version | Select-Object -First 1)"

# ---- Vendor nlohmann/json if missing ----
Write-Host "`n=== Checking nlohmann/json ==="
$JsonHeader = Join-Path $CppRoot "vendor" "json.hpp"
if (-not (Test-Path $JsonHeader)) {
    Write-Host "nlohmann/json header not found in native_cpp/vendor/."
    Write-Host "Downloading from https://github.com/nlohmann/json ..."
    # Simple wget approach; if fails, user must install manually.
    $temp = Join-Path $Env:TEMP "json.zip"
    $url = "https://github.com/nlohmann/json/releases/download/v3.11.3/json.hpp"
    try {
        Invoke-WebRequest -Uri $url -OutFile $temp
        $tempDir = Join-Path $CppRoot "vendor"
        New-Item -ItemType Directory -Path $tempDir -Force | Out-Null
        Move-Item -Path $temp -Destination $tempDir -Force
        Move-Item -Path "$tempDir/json.hpp" -Destination $JsonHeader -Force
        Write-Host "Downloaded nlohmann/json to $JsonHeader"
    } catch {
        Write-Warning "Could not download json.hpp. Please install manually and re-run."
        return
    }
}
Write-Host "nlohmann/json available: $JsonHeader"

# ---- Build ----
Write-Host "`n=== Building engine ==="
New-Item -ItemType Directory -Path $BuildDir -Force | Out-Null
Set-Location $BuildDir
cmake .. -DCMAKE_BUILD_TYPE=Release
cmake --build . --config Release

Write-Host "`n=== Build complete ==="
Write-Host "Engine binary: $(Join-Path $BuildDir engine.exe)"
Write-Host "`nYou can now run: python -m chikki.native_cpp_bridge`n"
