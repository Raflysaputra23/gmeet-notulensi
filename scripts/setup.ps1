$ErrorActionPreference = "Stop"
$rootDir = Split-Path -Parent $PSScriptRoot
Set-Location $rootDir

# pastikan ffmpeg tersedia di sistem
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Error "FFmpeg tidak ditemukan di PATH. Silakan pasang FFmpeg terlebih dahulu."
}

if (-not (Test-Path (Join-Path $rootDir "venv\Scripts\python.exe"))) {
    Write-Host "Membuat virtual environment Python..."
    python -m venv (Join-Path $rootDir "venv")
}

$venvPython = Join-Path $rootDir "venv\Scripts\python.exe"
Write-Host "Memasang dependensi Python..."
& $venvPython -m pip install --upgrade pip
& $venvPython -m pip install -r (Join-Path $rootDir "requirements.txt")

Write-Host "Setup selesai. Jalankan scripts\run_dev.ps1 atau scripts\install_autostart.ps1."
