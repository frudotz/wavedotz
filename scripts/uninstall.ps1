# Auralith'i kaldırır. Kayıtlar, notlar, yedekler ve FL Studio projeleri silinmez.
param([string]$ShortcutFolder = [Environment]::GetFolderPath('Programs'))
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$exe = Join-Path $root '.venv\Scripts\auralith.exe'
$venv = Join-Path $root '.venv'
if (Get-Process auralith, auralithw -ErrorAction SilentlyContinue) { throw "Önce Auralith'i kapat." }
if (Test-Path $exe) { & $exe --bridge remove }
$lnk = Join-Path $ShortcutFolder 'Auralith.lnk'
if (Test-Path $lnk) { Remove-Item $lnk }
if (Test-Path $venv) { Remove-Item $venv -Recurse -Force }
Write-Output "Kaldırıldı. Veri klasörü duruyor: $(if ($env:AURALITH_HOME) { $env:AURALITH_HOME } else { Join-Path $env:LOCALAPPDATA 'Auralith' })"
