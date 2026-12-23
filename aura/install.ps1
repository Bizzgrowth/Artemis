# Artemis en Windows: todo en un comando, sin permisos de administrador.
#
#   powershell -ExecutionPolicy Bypass -File aura\install.ps1
#   powershell -ExecutionPolicy Bypass -File aura\install.ps1 -Desinstalar   # quita accesos y registros; tus datos se quedan
#
# Prepara el entorno (.venv con uv: oído local, interfaz Qt, APIs de Windows), descarga los modelos que corren en
# este equipo (detección de voz y transcripción), crea el acceso «Artemis» en el menú Inicio y el .env de claves si falta.
# Necesita uv: https://docs.astral.sh/uv/getting-started/installation/
param([switch]$Desinstalar)
$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = Split-Path -Parent $Here
Set-Location $Root
$Models = Join-Path $env:LOCALAPPDATA "Aura\models"

if ($Desinstalar) {
    $Py = Join-Path $Root ".venv\Scripts\python.exe"
    if (Test-Path $Py) {
        & $Py (Join-Path $Here "arrancar.py") parar
        & $Py (Join-Path $Here "browser_install.py") --remove
    }
    foreach ($d in [Environment]::GetFolderPath("Programs"), [Environment]::GetFolderPath("Startup")) {
        foreach ($n in "Artemis.lnk", "Aura.lnk") {  # Aura.lnk: her name until 2.4
            $l = Join-Path $d $n
            if (Test-Path $l) { Remove-Item $l }
        }
    }
    Write-Host "Artemis desinstalada (accesos, arranque y registro del navegador)."
    Write-Host "Tus datos siguen en $(Join-Path $env:APPDATA 'Aura') y $(Join-Path $env:LOCALAPPDATA 'Aura'); bórralos a mano si quieres."
    exit 0
}
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Falta uv: https://docs.astral.sh/uv/getting-started/installation/"
    exit 1
}

Write-Host "==> entorno (.venv)"
uv sync --quiet --python ">=3.12,<3.14"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

function Get-Model($url, $dest) {
    if ((Test-Path $dest) -and ((Get-Item $dest).Length -gt 0)) { return }
    New-Item -ItemType Directory -Force (Split-Path -Parent $dest) | Out-Null
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile "$dest.part"
    Move-Item -Force "$dest.part" $dest
}

Write-Host "==> detección de voz (Silero VAD)"
Get-Model "https://github.com/snakers4/silero-vad/raw/master/src/silero_vad/data/silero_vad.onnx" `
    (Join-Path $Models "silero-vad\silero_vad.onnx")

Write-Host "==> transcripción en este equipo (Canary 180M)"
foreach ($f in "config.json", "vocab.txt", "encoder-model.int8.onnx", "decoder-model.int8.onnx") {
    Get-Model "https://huggingface.co/istupakov/canary-180m-flash-onnx/resolve/main/$f" `
        (Join-Path $Models "canary-180m-flash\$f")
}
# (the multilingual-e5-small embeddings download themselves at first start, ~135 MB)

Write-Host "==> supresor de ruido del micrófono (DeepFilterNet3, modelo oficial)"
& (Join-Path $Root ".venv\Scripts\python.exe") -I (Join-Path $Here "supresor.py") instalar
if ($LASTEXITCODE -ne 0) { Write-Host "No pude bajar el supresor: Artemis oye igual, solo con la puerta de ruido. Reintenta: .venv\Scripts\python.exe aura\supresor.py instalar" }

Write-Host "==> puente con el navegador (Brave, Chrome, Edge, Firefox...)"
& (Join-Path $Root ".venv\Scripts\python.exe") (Join-Path $Here "browser_install.py")

Write-Host "==> menú Inicio"
$Pythonw = Join-Path $Root ".venv\Scripts\pythonw.exe"
$Programs = [Environment]::GetFolderPath("Programs")
$Shell = New-Object -ComObject WScript.Shell
$Viejo = Join-Path $Programs "Aura.lnk"  # her name until 2.4
if (Test-Path $Viejo) { Remove-Item $Viejo }
$Link = $Shell.CreateShortcut((Join-Path $Programs "Artemis.lnk"))
$Link.TargetPath = $Pythonw
$Link.Arguments = "`"$(Join-Path $Here 'arrancar.py')`""
$Link.WorkingDirectory = $Root
$Link.Description = "Artemis: le hablas y ella lo hace en tu computadora"
$Ico = Join-Path $Here "aura.ico"
if (Test-Path $Ico) { $Link.IconLocation = $Ico }
$Link.Save()

if (-not (Test-Path (Join-Path $Root ".env"))) {
    Copy-Item (Join-Path $Root ".env.example") (Join-Path $Root ".env")
    # only this user may read the keys
    icacls (Join-Path $Root ".env") /inheritance:r /grant:r "$($env:USERNAME):(R,W)" | Out-Null
}

Write-Host ""
Write-Host "Listo. Abre «Artemis» desde el menú Inicio, o: $Pythonw $(Join-Path $Here 'arrancar.py')"
Write-Host "Pon tus claves en $(Join-Path $Root '.env') (al menos DEEPSEEK_API_KEY y GEMINI_API_KEY)."
