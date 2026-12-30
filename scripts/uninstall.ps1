# Auralith'i kaldırır. Kayıtlar, notlar, yedekler ve FL Studio projeleri silinmez.
param([string]$ShortcutFolder = [Environment]::GetFolderPath('Programs'),
      [string]$StartupFolder = [Environment]::GetFolderPath('Startup'))
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$exe = Join-Path $root '.venv\Scripts\auralith.exe'
$venv = Join-Path $root '.venv'
$ours = @(Get-CimInstance Win32_Process -Filter "Name like 'python%' or Name like 'auralith%'" |
    Where-Object { $_.CommandLine -and $_.CommandLine.Contains($venv) })
$watchers = @($ours | Where-Object { $_.CommandLine -like '*auralith.watcher*' })
if ($ours.Count -gt $watchers.Count) { throw "Önce Auralith'i kapat." }
$watchers | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
if (Test-Path $exe) { & $exe --bridge remove }
foreach ($folder in $ShortcutFolder, $StartupFolder) {
    $lnk = Join-Path $folder 'Auralith.lnk'
    if (Test-Path $lnk) { Remove-Item $lnk }
}
if (Test-Path $venv) { Remove-Item $venv -Recurse -Force }
Write-Output "Kaldırıldı. Veri klasörü duruyor: $(if ($env:AURALITH_HOME) { $env:AURALITH_HOME } else { Join-Path $env:LOCALAPPDATA 'Auralith' })"
