@echo off
setlocal EnableExtensions DisableDelayedExpansion
title ADS-B Platform - Prepare the boot card
echo ADS-B Platform - First boot
echo.
echo Insert just one freshly imaged ADS-B Platform card in this computer.
echo If Windows asks to format a drive, select Cancel.
echo.
echo This tool creates adsb-code.txt on the matching boot partition.
echo It leaves existing files alone. Keep the code private.
echo.
pause
echo.
if not exist "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" goto missing
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -Command ^
  "$ErrorActionPreference='Stop';" ^
  "try {" ^
  "  $cards = @(foreach ($drive in [System.IO.DriveInfo]::GetDrives()) {" ^
  "    if ($drive.DriveType.ToString() -notin @('Removable','Fixed')) { continue };" ^
  "    if (-not $drive.IsReady) { continue };" ^
  "    $root = $drive.RootDirectory.FullName;" ^
  "    if (-not [System.IO.File]::Exists($root + 'ADSB-PI3.TXT')) { continue };" ^
  "    if (-not [System.IO.File]::Exists($root + 'config.txt')) { continue };" ^
  "    if (-not [System.IO.File]::Exists($root + 'cmdline.txt')) { continue };" ^
  "    if ($drive.DriveFormat -in @('FAT','FAT16','FAT32')) { $root };" ^
  "  });" ^
  "  if ($cards.Count -eq 0) { throw 'No ADS-B Platform boot drive found. Reinsert the card and check that Windows assigned a drive letter.' };" ^
  "  if ($cards.Count -ne 1) { throw 'Multiple ADS-B Platform cards found. Leave only the new card connected and run this again.' };" ^
  "  $path = [System.IO.Path]::Combine($cards[0], 'adsb-code.txt');" ^
  "  if ([System.IO.File]::Exists($path)) { throw ('A code file already exists at ' + $path + '. Read it privately and keep the existing code.') };" ^
  "  $bytes = New-Object byte[] 8;" ^
  "  $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create();" ^
  "  try { $rng.GetBytes($bytes) } finally { $rng.Dispose() };" ^
  "  $code = [System.BitConverter]::ToString($bytes).Replace('-','');" ^
  "  if ($code -cnotmatch '^[0-9A-F]{16}$') { throw 'Could not generate a valid code.' };" ^
  "  $ascii = [System.Text.Encoding]::ASCII.GetBytes($code);" ^
  "  $file = [System.IO.File]::Open($path, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None);" ^
  "  try { $file.Write($ascii, 0, $ascii.Length); $file.Flush($true) } finally { $file.Dispose() };" ^
  "  if ([System.IO.File]::ReadAllText($path, [System.Text.Encoding]::ASCII) -cne $code) { throw 'Code verification failed. Check the card before booting.' };" ^
  "  Write-Host ('Verified code file on ' + $cards[0]);" ^
  "  Write-Host ('Your one-time setup code is ' + $code) -ForegroundColor Yellow;" ^
  "  Write-Host 'Save this code privately, then safely eject the card.';" ^
  "  exit 0;" ^
  "} catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }"
if errorlevel 1 goto failed
echo.
pause
exit /b 0
:missing
echo Windows PowerShell is unavailable. See the console option in First-boot.txt.
:failed
echo.
echo Preparation was not confirmed. See First-boot.txt for help.
pause
exit /b 1
