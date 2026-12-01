@echo off
rem PhoneController - instalar (doble clic). Opciones: -NoAutostart -NoStart
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1" %*
echo.
pause
