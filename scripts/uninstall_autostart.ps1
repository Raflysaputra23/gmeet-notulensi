$ErrorActionPreference = "Stop"
$rootDir = Split-Path -Parent $PSScriptRoot
$venvDir = Join-Path $rootDir "venv"
$startupDir = [Environment]::GetFolderPath("Startup")
$shortcutPath = Join-Path $startupDir "GMeetNotulen.lnk"

if (Test-Path $shortcutPath) {
    Remove-Item $shortcutPath -Force
    Write-Host "Shortcut auto-start dihapus: $shortcutPath"
} else {
    Write-Host "Shortcut auto-start tidak ditemukan."
}

# hentikan proses backend milik folder project ini secara spesifik
Get-CimInstance Win32_Process | Where-Object {
    $_.ExecutablePath -and
    $_.ExecutablePath.StartsWith($venvDir, [System.StringComparison]::OrdinalIgnoreCase) -and
    $_.CommandLine -and
    $_.CommandLine -like "*backend.main*"
} | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    Write-Host "Menghentikan proses PID $($_.ProcessId)"
}
