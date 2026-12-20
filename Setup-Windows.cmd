@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "ADSB_SETUP_FILE=%~dp0linux\install.py"
set "ADSB_SETUP_ROOT=%~dp0"
if not exist "%ADSB_SETUP_FILE%" (
  echo Choose Extract All on the ZIP, then open Setup-Windows in the extracted folder.
  pause
  exit /b 1
)
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -Command "$ErrorActionPreference='Stop'; try { $src = [IO.File]::ReadAllText($env:ADSB_SETUP_ROOT+'linux\windows_usb.ps1') + [Environment]::NewLine + [IO.File]::ReadAllText($env:ADSB_SETUP_ROOT+'linux\windows_setup.ps1'); & ([scriptblock]::Create($src + [Environment]::NewLine + 'Start-ReceiverSetup')) } catch { Write-Host $_.Exception.Message -ForegroundColor Yellow; exit 1 }"
set "setup_result=%errorlevel%"
echo.
pause
exit /b %setup_result%
