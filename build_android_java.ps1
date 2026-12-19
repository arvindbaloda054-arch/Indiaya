#!/usr/bin/env pwsh
# PowerShell script: Build Android Java bridge (adb + templates)
# Checks: adb, javac/javac, JDK

$IndiayaRoot = Resolve-Path . | Select-Object -ExpandProperty Path
$AndroidJavaRoot = Join-Path $IndiayaRoot "android_java"
$BuildDir = Join-Path $AndroidJavaRoot "out"

Write-Host "`n=== Checking ADB ==="
$hasAdb = (Get-Command adb -ErrorAction SilentlyContinue) -ne $null
if (-not $hasAdb) {
    Write-Warning "adb not found on PATH."
    Write-Warning "Install Android platform-tools and add to PATH, or run with --skip-adb."
    return
}
Write-Host "ADB found: $(which adb)"

Write-Host "`n=== Checking Java / JDK ==="
$jdkPaths = @(
    "/usr/lib/jvm/java-17-openjdk-amd64",
    "$env:JAVA_HOME\\bin\\javac",
    "/opt/java/bin/javac"
)
$hasJdk = $false
foreach ($p in $jdkPaths) {
    if (Test-Path $p) { $hasJdk = $true; break }
}
if (-not $hasJdk) {
    Write-Warning "No JDK found. Install OpenJDK 17+ and re-run, or generate projects manually."
    return
}
Write-Host "Using JDK at: $($jdkPaths[Array.IndexFind($jdkPaths, $p)])"

# ---- Generate project scaffolding ----
Write-Host "`n=== Generating APK/AAB project for ${args:app_name} ==="
$config = @{
    packageName   = "com.indiaya.app"
    appName       = "IndiayaApp"
    activityName  = "MainActivity"
    minSdk        = "21"
    targetSdk     = "34"
    useKotlin     = $false
    isPwa         = $false
}
$bridge = Get-Item chikki/android_java/ProjectGenerator.java -ErrorAction SilentlyContinue
if ($bridge -and $bridge.config.packageName) {
    # Use the ProjectGenerator class via dot-source? For simplicity just call its static method.
    $gen = New-Object com.indiaya.ProjectGenerator
    $res = $gen.generate_project("${args:app_name}", "${args:package_name}", "apk")
    Write-Host "Generated project at: ${args:project_dir}"
    Write-Host "  ok=${res.ok} data=${res.data.data.path}" -ForegroundColor Cyan
} else {
    Write-Host "Project generation skipped (no template dir)." -ForegroundColor Yellow
}

Write-Host "`n=== Done ==="
