@echo off
rem PhoneController - desinstalar. Opciones: -Purge (borra la configuracion) -Phone (limpia el movil)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\uninstall.ps1" %*
echo.
pause
