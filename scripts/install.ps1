# Auralith kurulumu: bağımlılıkları kilit dosyasından kurar, Başlat menüsüne kısayol ekler.
# FL Studio köprüsü için: -Bridge
# Her şeyi kurup ayarlamak için: -Auto (eksikse uv ve loopMIDI'yi winget ile kurar; loopMIDI yönetici onayı isteyebilir)
param([switch]$Auto, [switch]$Bridge, [string]$ShortcutFolder = [Environment]::GetFolderPath('Programs'),
      [string]$StartupFolder = [Environment]::GetFolderPath('Startup'))
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
function Install-Tool($id) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw "winget yok; elle kur: $id" }
    winget install --id $id --exact --source winget --accept-package-agreements --accept-source-agreements --disable-interactivity
    if ($LASTEXITCODE) { throw "$id kurulamadı." }
}
if ($Auto -and -not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Install-Tool 'astral-sh.uv'
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw 'uv bulunamadı: https://docs.astral.sh/uv/' }
uv sync --project $root --frozen --no-dev --extra fl
if ($LASTEXITCODE) { throw 'Bağımlılıklar kurulamadı.' }
$lnk = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $ShortcutFolder 'Auralith.lnk'))
$lnk.TargetPath = Join-Path $root '.venv\Scripts\auralithw.exe'
$lnk.WorkingDirectory = $root
$lnk.Save()
# Bekçi: FL Studio açılınca sohbet balonunu getirir. Ayarlar > Görünüm'den kapatılır.
$pythonw = Join-Path $root '.venv\Scripts\pythonw.exe'
$watch = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $StartupFolder 'Auralith.lnk'))
$watch.TargetPath = $pythonw
$watch.Arguments = '-m auralith.watcher'
$watch.WorkingDirectory = $root
$watch.Save()
if ($Auto) {
    $loop = @(${env:ProgramFiles(x86)}, $env:ProgramFiles) | Where-Object { $_ -and (Test-Path (Join-Path $_ 'Tobias Erichsen\loopMIDI\loopMIDI.exe')) }
    if (-not $loop) { Install-Tool 'TobiasErichsen.loopMIDI' }
    & (Join-Path $root '.venv\Scripts\auralith.exe') --setup
    $code = $LASTEXITCODE
    Start-Process $pythonw -ArgumentList '-m', 'auralith.watcher' -WorkingDirectory $root
    exit $code
}
if ($Bridge) {
    & (Join-Path $root '.venv\Scripts\auralith.exe') --bridge install
    if ($LASTEXITCODE) { throw 'Köprü betikleri kopyalanamadı.' }
}
Write-Output "Kuruldu. Başlat menüsünden 'Auralith' ile aç."
