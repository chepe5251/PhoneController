<#
  PhoneController - instalador.
  Se instala solo para tu usuario (sin administrador) en %LOCALAPPDATA%\PhoneController\app.
  No descarga nada: copia los archivos de esta carpeta y usa tu Python (firmado), asi que
  Smart App Control no tiene nada que bloquear.

  Opciones:
    -NoAutostart   no arrancar PhoneController al iniciar sesion en Windows
    -NoStart       no arrancarlo ahora ni abrir la configuracion
#>
[CmdletBinding()]
param(
    [switch]$NoAutostart,
    [switch]$NoStart
)
$ErrorActionPreference = 'Stop'

function Step($text) { Write-Host ""; Write-Host "==> $text" -ForegroundColor Cyan }
function Ok($text) { Write-Host "    OK  $text" -ForegroundColor Green }
function Warn($text) { Write-Host "    !   $text" -ForegroundColor Yellow }
function Fail($text) { Write-Host "    X   $text" -ForegroundColor Red }

$src = Split-Path -Parent $PSScriptRoot
$base = Join-Path $env:LOCALAPPDATA 'PhoneController'
$appDir = Join-Path $base 'app'
$programs = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
$startup = Join-Path $programs 'Startup'

Write-Host ""
Write-Host "PhoneController - instalacion" -ForegroundColor White

# --- Python -------------------------------------------------------------------
Step 'Buscando Python 3.10 o superior'
function Find-Python {
    $candidates = New-Object System.Collections.Generic.List[string]
    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($launcher) {
        try {
            $exe = & $launcher.Source -3 -c "import sys; print(sys.executable)" 2>$null
            if ($exe) { $candidates.Add($exe.Trim()) }
        } catch { }
    }
    foreach ($name in @('python.exe', 'python3.exe')) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source -notlike '*\WindowsApps\*') { $candidates.Add($cmd.Source) }
    }
    foreach ($exe in $candidates) {
        try {
            $ver = & $exe -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        } catch { continue }
        if (-not $ver) { continue }
        if ([version]$ver.Trim() -lt [version]'3.10') { continue }
        $pythonw = Join-Path (Split-Path -Parent $exe) 'pythonw.exe'
        if (Test-Path $pythonw) {
            return [pscustomobject]@{ Python = $exe; Pythonw = $pythonw; Version = $ver.Trim() }
        }
    }
    return $null
}
$py = Find-Python
if (-not $py) {
    Fail 'No se encontro Python 3.10+ (con pythonw.exe).'
    Write-Host '    Instala Python desde https://www.python.org/downloads/ o con:'
    Write-Host '        winget install Python.Python.3.13'
    Write-Host '    y vuelve a ejecutar este instalador.'
    exit 1
}
Ok "Python $($py.Version) en $($py.Python)"

# --- adb ------------------------------------------------------------------------
Step 'Buscando adb (Android Platform Tools)'
$adb = $null
$adbCmd = Get-Command adb.exe -ErrorAction SilentlyContinue
if ($adbCmd) { $adb = $adbCmd.Source }
if (-not $adb) {
    $found = Get-ChildItem -Path (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages') -Filter adb.exe -Recurse -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -like '*Google.PlatformTools*' } | Select-Object -First 1
    if ($found) { $adb = $found.FullName }
}
if (-not $adb -and (Test-Path (Join-Path $env:LOCALAPPDATA 'Android\Sdk\platform-tools\adb.exe'))) {
    $adb = Join-Path $env:LOCALAPPDATA 'Android\Sdk\platform-tools\adb.exe'
}
if ($adb) { Ok "adb en $adb" }
else {
    Warn 'No se encontro adb. Sin adb el movil no puede conectarse por USB.'
    Write-Host '        winget install Google.PlatformTools'
}

# --- detener una version anterior -----------------------------------------------------
Step 'Deteniendo PhoneController si estaba en marcha'
try {
    & $py.Python -I (Join-Path $src 'launcher.pyw') stop | ForEach-Object { Write-Host "    $_" }
} catch {
    Warn "No se pudo detener: $($_.Exception.Message)"
}

# --- copiar archivos --------------------------------------------------------------------
Step "Copiando la aplicacion a $appDir"
$sameDir = (Resolve-Path $src).Path.TrimEnd('\') -ieq $appDir.TrimEnd('\')
if ($sameDir) {
    Ok 'Ya se esta ejecutando desde la carpeta instalada; no hace falta copiar'
} else {
    New-Item -ItemType Directory -Force -Path $appDir | Out-Null
    foreach ($folder in @('phonecontroller', 'web')) {
        $target = Join-Path $appDir $folder
        if (Test-Path $target) { Remove-Item -Recurse -Force $target }
        Copy-Item -Recurse -Path (Join-Path $src $folder) -Destination $target
    }
    foreach ($file in @('launcher.pyw', 'README.md', 'LICENSE')) {
        $path = Join-Path $src $file
        if (Test-Path $path) { Copy-Item -Force $path $appDir }
    }
    Copy-Item -Recurse -Force (Join-Path $src 'scripts') $appDir
    Get-ChildItem -Path $appDir -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force
    Ok 'Archivos copiados'
}

# --- icono y accesos directos ------------------------------------------------------------
Step 'Creando accesos directos'
$icon = Join-Path $appDir 'PhoneController.ico'
& $py.Python -I (Join-Path $appDir 'launcher.pyw') make-icon $icon
$launcherPath = Join-Path $appDir 'launcher.pyw'
$shell = New-Object -ComObject WScript.Shell

function New-Shortcut($path, $arguments, $description) {
    $lnk = $shell.CreateShortcut($path)
    $lnk.TargetPath = $py.Pythonw
    $lnk.Arguments = "-I `"$launcherPath`" $arguments"
    $lnk.WorkingDirectory = $appDir
    $lnk.IconLocation = "$icon,0"
    $lnk.Description = $description
    $lnk.Save()
}

New-Shortcut (Join-Path $programs 'PhoneController.lnk') 'run' 'Arranca PhoneController'
New-Shortcut (Join-Path $programs 'PhoneController - Configuracion.lnk') 'settings' 'Configuracion de PhoneController'
Ok 'Menu Inicio: "PhoneController" y "PhoneController - Configuracion"'

$autostart = Join-Path $startup 'PhoneController.lnk'
if ($NoAutostart) {
    if (Test-Path $autostart) { Remove-Item -Force $autostart }
    Ok 'Sin arranque automatico (-NoAutostart)'
} else {
    New-Shortcut $autostart 'run' 'Arranca PhoneController al iniciar sesion'
    Ok 'Arrancara al iniciar sesion (puedes quitarlo en Administrador de tareas > Aplicaciones de inicio)'
}

# --- arrancar ---------------------------------------------------------------------------------
if ($NoStart) {
    Step 'Listo'
    Ok 'Instalado. Arrancalo desde el menu Inicio cuando quieras.'
    exit 0
}

Step 'Arrancando PhoneController'
Start-Process -FilePath $py.Pythonw -ArgumentList @('-I', "`"$launcherPath`"", 'run') -WorkingDirectory $appDir
$running = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 400
    try {
        $ping = Invoke-RestMethod -Uri 'http://127.0.0.1:8790/api/ping' -TimeoutSec 1
        if ($ping.app -eq 'PhoneController') { $running = $true; break }
    } catch { }
}
if ($running) {
    Ok 'Agente en marcha en http://127.0.0.1:8790 (solo este equipo)'
    & $py.Pythonw -I $launcherPath settings
    Ok 'Abriendo la configuracion en el navegador'
} else {
    Warn "El agente no respondio. Mira el registro: $base\logs\agent.log"
    Warn 'Si cambiaste el puerto en la configuracion, el agente puede estar en otro puerto.'
}

Step 'Movil'
Write-Host '    1. Activa "Depuracion USB" en Opciones de desarrollador del movil.'
Write-Host '    2. Conectalo por cable y acepta el aviso "Permitir depuracion USB".'
Write-Host '    3. El panel se abre solo en el movil. Para pantalla completa permanente:'
Write-Host '       pulsa "Instalar" en el panel (o en Chrome: menu > Anadir a pantalla de inicio).'
Write-Host ""
