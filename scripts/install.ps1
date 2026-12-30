# Auralith kurulumu: bağımlılıkları kilit dosyasından kurar, Başlat menüsüne kısayol ekler.
# Yönetici izni gerekmez. FL Studio köprüsü için: -Bridge
param([switch]$Bridge, [string]$ShortcutFolder = [Environment]::GetFolderPath('Programs'))
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw 'uv bulunamadı: https://docs.astral.sh/uv/' }
uv sync --project $root --frozen --no-dev --extra fl
if ($LASTEXITCODE) { throw 'Bağımlılıklar kurulamadı.' }
$lnk = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $ShortcutFolder 'Auralith.lnk'))
$lnk.TargetPath = Join-Path $root '.venv\Scripts\auralithw.exe'
$lnk.WorkingDirectory = $root
$lnk.Save()
if ($Bridge) {
    & (Join-Path $root '.venv\Scripts\auralith.exe') --bridge install
    if ($LASTEXITCODE) { throw 'Köprü betikleri kopyalanamadı.' }
}
Write-Output "Kuruldu. Başlat menüsünden 'Auralith' ile aç."
