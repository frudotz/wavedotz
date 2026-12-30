# Auralith kurulumu: bağımlılıkları kilit dosyasından kurar, Başlat menüsüne kısayol ekler.
# FL Studio köprüsü için: -Bridge
# Her şeyi kurup ayarlamak için: -Auto (eksikse uv ve loopMIDI'yi winget ile kurar; loopMIDI yönetici onayı isteyebilir)
# Veri izinleri (sorulup öğrenildiyse): -Allow 'agy,codex,claude' -AllowAudio -AllowReports; verilmezse panel ilk açılışta sorar
param([switch]$Auto, [switch]$Bridge, [string]$Allow, [switch]$AllowAudio, [switch]$AllowReports, [switch]$NoOpen, [string]$ShortcutFolder = [Environment]::GetFolderPath('Programs'),
      [string]$StartupFolder = [Environment]::GetFolderPath('Startup'))
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$clock = [Diagnostics.Stopwatch]::StartNew()
function Start-Tool($id) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw "winget yok; elle kur: $id" }
    $a = "install --id $id --exact --source winget --accept-package-agreements --accept-source-agreements --disable-interactivity"
    $p = Start-Process winget -ArgumentList $a -PassThru -WindowStyle Hidden
    $null = $p.Handle  # çıkış kodu okunabilsin
    $p
}
function Wait-Tool($p, $id) {
    $p.WaitForExit()
    if ($p.ExitCode) {  # iki kurulum aynı anda winget'i beklettiyse tek başına yeniden denenir
        $p = Start-Tool $id
        $p.WaitForExit()
        if ($p.ExitCode) { throw "$id kurulamadı." }
    }
}
# loopMIDI, bağımlılıklar inerken arkada kurulur
$loop = @(${env:ProgramFiles(x86)}, $env:ProgramFiles) | Where-Object { $_ -and (Test-Path (Join-Path $_ 'Tobias Erichsen\loopMIDI\loopMIDI.exe')) }
$loopSetup = if ($Auto -and -not $loop) { Start-Tool 'TobiasErichsen.loopMIDI' }
if ($Auto -and -not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Wait-Tool (Start-Tool 'astral-sh.uv') 'astral-sh.uv'
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw 'uv bulunamadı: https://docs.astral.sh/uv/' }
uv sync --project $root --frozen --no-dev --extra fl --compile-bytecode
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
    if ($loopSetup) { Wait-Tool $loopSetup 'TobiasErichsen.loopMIDI' }
    $grants = @(if ($Allow) { '--allow', $Allow }) + @(if ($AllowAudio) { '--allow-audio' }) + @(if ($AllowReports) { '--allow-reports' })
    & (Join-Path $root '.venv\Scripts\auralith.exe') --setup @grants
    $code = $LASTEXITCODE
    Start-Process $pythonw -ArgumentList '-m', 'auralith.watcher' -WorkingDirectory $root
    if (-not $NoOpen -and $code -in 0, 2) { Start-Process (Join-Path $root '.venv\Scripts\auralithw.exe') -WorkingDirectory $root }
    Write-Output "Süre: $([int]$clock.Elapsed.TotalSeconds) sn"
    exit $code
}
if ($Bridge) {
    & (Join-Path $root '.venv\Scripts\auralith.exe') --bridge install
    if ($LASTEXITCODE) { throw 'Köprü betikleri kopyalanamadı.' }
}
Write-Output "Kuruldu. Başlat menüsünden 'Auralith' ile aç."
