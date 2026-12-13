$ErrorActionPreference = "Stop"
$rootDir = Split-Path -Parent $PSScriptRoot
Set-Location $rootDir

$pythonExe = Join-Path $rootDir "venv\Scripts\python.exe"
if (-not (Test-Path $pythonExe)) {
    Write-Error "Virtual environment belum ada. Jalankan scripts\setup.ps1 terlebih dahulu."
}

& $pythonExe -m backend.main --no-tray
