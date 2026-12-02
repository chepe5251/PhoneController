<#
  PhoneController - desinstalador.
    -Purge   borra tambien la configuracion, los registros y el tiempo de uso guardado
    -Phone   quita el tunel USB del movil conectado y deja de mantener su pantalla encendida
#>
[CmdletBinding()]
param(
    [switch]$Purge,
    [switch]$Phone,
    [switch]$Outside   # uso interno: ya se esta ejecutando fuera de una app empaquetada
)
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'outside.ps1')
if (-not $Outside -and (Test-AppDataVirtualized)) {
    Write-Host "    !   Ejecutandose dentro de una app empaquetada: se relanza en tu sesion normal..." -ForegroundColor Yellow
    $forward = @()
    if ($Purge) { $forward += '-Purge' }
    if ($Phone) { $forward += '-Phone' }
    Invoke-Outside -ScriptPath $PSCommandPath -Arguments $forward
    exit 0
}

function Step($text) { Write-Host ""; Write-Host "==> $text" -ForegroundColor Cyan }
function Ok($text) { Write-Host "    OK  $text" -ForegroundColor Green }
function Warn($text) { Write-Host "    !   $text" -ForegroundColor Yellow }

$base = Join-Path $env:LOCALAPPDATA 'PhoneController'
$appDir = Join-Path $base 'app'
$configDir = Join-Path $env:APPDATA 'PhoneController'
$programs = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'

# Primero el vigilante, para que no vuelva a arrancar el agente mientras se desinstala
Step 'Quitando el arranque automatico'
Unregister-ScheduledTask -TaskName 'PhoneController' -Confirm:$false -ErrorAction SilentlyContinue
Ok 'Tarea programada eliminada'

Step 'Deteniendo PhoneController'
$port = 8790
$configFile = Join-Path $configDir 'config.json'
if (Test-Path $configFile) {
    try {
        $cfg = Get-Content $configFile -Raw | ConvertFrom-Json
        if ($cfg.port) { $port = [int]$cfg.port }
        Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$port/api/shutdown" -Headers @{ 'X-PC-Token' = $cfg.admin_token } `
            -ContentType 'application/json' -Body '{}' -TimeoutSec 3 | Out-Null
        Start-Sleep -Seconds 1
        Ok 'Detenido'
    } catch {
        Ok 'No estaba en marcha'
    }
}

Step 'Desconectando Claude Code'
$launcher = Join-Path $appDir 'launcher.pyw'
$python = $null
$pyLauncher = Get-Command py.exe -ErrorAction SilentlyContinue
if ($pyLauncher) {
    try { $python = (& $pyLauncher.Source -3 -c "import sys; print(sys.executable)" 2>$null).Trim() } catch { }
}
if (-not $python) {
    $cmd = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike '*\WindowsApps\*') { $python = $cmd.Source }
}
if ($python -and (Test-Path $launcher)) {
    & $python -I $launcher claude-hooks uninstall | ForEach-Object { Write-Host "    $_" }
} else {
    Warn 'No se pudo comprobar Claude Code. Si lo conectaste, quita las entradas de claude_hook.py de ~/.claude/settings.json'
}

if ($Phone) {
    Step 'Limpiando el movil'
    $adb = (Get-Command adb.exe -ErrorAction SilentlyContinue).Source
    if (-not $adb) {
        $found = Get-ChildItem -Path (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages') -Filter adb.exe -Recurse -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($found) { $adb = $found.FullName }
    }
    if ($adb) {
        & $adb reverse --remove "tcp:$port" 2>$null | Out-Null
        & $adb shell svc power stayon false 2>$null | Out-Null
        Ok 'Tunel USB quitado y pantalla con su comportamiento normal'
    } else {
        Warn 'adb no encontrado; nada que limpiar en el movil'
    }
}

Step 'Quitando accesos directos'
foreach ($lnk in @((Join-Path $programs 'PhoneController.lnk'),
                   (Join-Path $programs 'PhoneController - Configuracion.lnk'),
                   (Join-Path $programs 'Startup\PhoneController.lnk'))) {
    if (Test-Path $lnk) { Remove-Item -Force $lnk }
}
Ok 'Accesos directos eliminados'

Step 'Quitando la aplicacion'
if (Test-Path $appDir) { Remove-Item -Recurse -Force $appDir }
Ok "Eliminado $appDir"

if ($Purge) {
    Step 'Borrando configuracion y datos'
    if (Test-Path $configDir) { Remove-Item -Recurse -Force $configDir }
    if (Test-Path $base) { Remove-Item -Recurse -Force $base }
    Ok 'Configuracion, registros y tiempo de uso eliminados'
} else {
    Write-Host ""
    Write-Host "    La configuracion queda en $configDir (usa -Purge para borrarla)."
}
Write-Host ""
