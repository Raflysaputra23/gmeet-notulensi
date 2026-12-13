$ErrorActionPreference = "Stop"
$rootDir = Split-Path -Parent $PSScriptRoot
$pythonwExe = Join-Path $rootDir "venv\Scripts\pythonw.exe"
$healthUrl = "http://127.0.0.1:8765/api/health"
$logFile = Join-Path $rootDir "data\app.log"

if (-not (Test-Path $pythonwExe)) {
    Write-Error "pythonw.exe tidak ditemukan di venv. Jalankan scripts\setup.ps1 terlebih dahulu."
}

$startupDir = [Environment]::GetFolderPath("Startup")
$shortcutPath = Join-Path $startupDir "GMeetNotulen.lnk"

$wsh = New-Object -ComObject WScript.Shell
$shortcut = $wsh.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $pythonwExe
$shortcut.Arguments = "-m backend.main"
$shortcut.WorkingDirectory = $rootDir
$shortcut.WindowStyle = 7
$shortcut.Description = "Notulen Google Meet Otomatis"
$shortcut.Save()

Write-Host "Auto-start Windows berhasil dipasang di: $shortcutPath"

function CekLayananAktif {
    try {
        $resp = Invoke-WebRequest -Uri $healthUrl -UseBasicParsing -TimeoutSec 2
        return ($resp.StatusCode -eq 200)
    } catch {
        return $false
    }
}

if (-not (CekLayananAktif)) {
    Start-Process -FilePath $pythonwExe -ArgumentList "-m backend.main" -WorkingDirectory $rootDir
}

# tunggu hingga server lokal benar-benar merespons
$aktif = $false
for ($i = 0; $i -lt 20; $i++) {
    if (CekLayananAktif) {
        $aktif = $true
        break
    }
    Start-Sleep -Milliseconds 500
}

if ($aktif) {
    Write-Host "Layanan Notulen GMeet aktif di http://127.0.0.1:8765 (ikon di System Tray)."
} else {
    Write-Error "Layanan gagal merespons di $healthUrl dalam 10 detik."
    if (Test-Path $logFile) {
        Write-Host "Isi terakhir log ($logFile):"
        Get-Content $logFile -Tail 20
    }
    exit 1
}
