<#
  Utilidades compartidas por install.ps1 y uninstall.ps1.

  Las apps empaquetadas (MSIX), como algunas apps de escritorio con terminal integrada, hacen
  que Windows redirija AppData a una copia privada de esa app. Si el instalador se ejecuta
  ahi, PhoneController quedaria "instalado" solo dentro de esa app: fuera no existe, no
  arranca al iniciar sesion y se cierra cuando esa app se cierra.
  Estas funciones lo detectan y vuelven a lanzar el script en la sesion normal del usuario.
#>

function Test-AppDataVirtualized {
    $name = 'phonecontroller-probe-' + [guid]::NewGuid().ToString('N') + '.tmp'
    $probe = Join-Path $env:LOCALAPPDATA $name
    try { Set-Content -Path $probe -Value 'x' -ErrorAction Stop } catch { return $false }
    $packages = Join-Path $env:LOCALAPPDATA 'Packages'
    $found = $false
    if (Test-Path $packages) {
        foreach ($dir in Get-ChildItem $packages -Directory -ErrorAction SilentlyContinue) {
            if (Test-Path (Join-Path $dir.FullName "LocalCache\Local\$name")) { $found = $true; break }
        }
    }
    Remove-Item $probe -Force -ErrorAction SilentlyContinue
    return $found
}

function Invoke-Outside([string]$ScriptPath, [string[]]$Arguments) {
    # Una tarea programada de un solo uso se ejecuta fuera de la app empaquetada
    $log = Join-Path $env:USERPROFILE ('phonecontroller-' + [guid]::NewGuid().ToString('N').Substring(0, 8) + '.log')
    $argLine = ($Arguments | ForEach-Object { $_ }) -join ' '
    $inner = "Start-Transcript -Path '$log' -Force | Out-Null; & '$ScriptPath' -Outside $argLine; Stop-Transcript | Out-Null"
    $taskName = 'PhoneController-Instalador'
    $user = "$env:USERDOMAIN\$env:USERNAME"
    $action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" `
        -Argument "-NoProfile -ExecutionPolicy Bypass -Command `"$inner`""
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
    Register-ScheduledTask -TaskName $taskName -Action $action -Principal $principal -Settings $settings -Force | Out-Null
    try {
        Start-ScheduledTask -TaskName $taskName
        Start-Sleep -Seconds 2
        for ($i = 0; $i -lt 300; $i++) {
            if ((Get-ScheduledTask -TaskName $taskName).State -ne 'Running') { break }
            Start-Sleep -Seconds 1
        }
    } finally {
        Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
    }
    if (Test-Path $log) {
        Get-Content $log | Where-Object { $_ -match '^(==>|    |PhoneController)' } | ForEach-Object { Write-Host $_ }
        Remove-Item $log -Force -ErrorAction SilentlyContinue
    }
}
