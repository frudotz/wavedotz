# Wavedotz'u kaldırır. Kayıtlar, notlar, yedekler ve FL Studio projeleri silinmez.
param([string]$ShortcutFolder = [Environment]::GetFolderPath('Programs'),
      [string]$StartupFolder = [Environment]::GetFolderPath('Startup'))
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$exe = Join-Path $root '.venv\Scripts\wavedotz.exe'
$venv = Join-Path $root '.venv'
$ours = @(Get-CimInstance Win32_Process -Filter "Name like 'python%' or Name like 'wavedotz%'" |
    Where-Object { "$($_.ExecutablePath) $($_.CommandLine)".IndexOf("$venv\", [StringComparison]::OrdinalIgnoreCase) -ge 0 })
$watchers = @($ours | Where-Object { $_.CommandLine -like '*wavedotz.watcher*' })
if ($ours.Count -gt $watchers.Count) { throw "Önce Wavedotz'u kapat." }
foreach ($w in $watchers) {
    Stop-Process -Id $w.ProcessId -Force -ErrorAction SilentlyContinue
    Wait-Process -Id $w.ProcessId -Timeout 10 -ErrorAction SilentlyContinue
    if (Get-Process -Id $w.ProcessId -ErrorAction SilentlyContinue) { throw 'Bekçi kapatılamadı; hiçbir şey silinmedi.' }
}
if (Test-Path $exe) { & $exe --bridge remove }
foreach ($folder in $ShortcutFolder, $StartupFolder) {
    $lnk = Join-Path $folder 'Wavedotz.lnk'
    if (Test-Path $lnk) { Remove-Item $lnk }
}
if (Test-Path $venv) { Remove-Item $venv -Recurse -Force }
Write-Output "Kaldırıldı. Veri klasörü duruyor: $(if ($env:WAVEDOTZ_HOME) { $env:WAVEDOTZ_HOME } else { Join-Path $env:LOCALAPPDATA 'Wavedotz' })"
