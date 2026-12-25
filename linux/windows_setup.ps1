# The same console runs from an extracted source ZIP and a single packaged CMD.
# The installed WSL application owns station settings and the receiver.
$script:WslExe = Join-Path $env:SystemRoot 'System32\wsl.exe'

function Resolve-ReceiverTimeZone([string]$Iana, [string]$WindowsId) {
    # Some Windows releases use aliases that Linux distributions ship separately.
    $aliases = @{
        'America/Indianapolis' = 'America/Indiana/Indianapolis'
        'America/Louisville' = 'America/Kentucky/Louisville'
        'America/Godthab' = 'America/Nuuk'
        'Asia/Calcutta' = 'Asia/Kolkata'
        'Asia/Katmandu' = 'Asia/Kathmandu'
        'Asia/Rangoon' = 'Asia/Yangon'
        'Europe/Kiev' = 'Europe/Kyiv'
        'Etc/UTC' = 'UTC'
    }
    if ($aliases.ContainsKey($Iana)) { return $aliases[$Iana] }
    if ($Iana -ceq 'UTC' -or $Iana -cmatch '\A[A-Za-z]+(?:/[A-Za-z0-9_+-]+)+\z') {
        return $Iana
    }
    # Fallback for systems that cannot load Windows.Globalization. Do not guess
    # a region from the current UTC offset or send the station position anywhere.
    $fallback = @{
        'US Eastern Standard Time' = 'America/Indiana/Indianapolis'
        'Eastern Standard Time' = 'America/New_York'
        'Central Standard Time' = 'America/Chicago'
        'Mountain Standard Time' = 'America/Denver'
        'US Mountain Standard Time' = 'America/Phoenix'
        'Pacific Standard Time' = 'America/Los_Angeles'
        'Alaskan Standard Time' = 'America/Anchorage'
        'Hawaiian Standard Time' = 'Pacific/Honolulu'
        'UTC' = 'UTC'
    }
    return $fallback[$WindowsId]
}

function Get-ReceiverTimeZone {
    $iana = ''
    try {
        $iana = [Windows.Globalization.Calendar,Windows.Globalization,ContentType=WindowsRuntime]::new().GetTimeZone()
    } catch { } # Some Windows Server installations lack WinRT.
    $id = ''
    try { $id = [TimeZoneInfo]::Local.Id } catch { }
    return Resolve-ReceiverTimeZone $iana $id
}

function Read-SetupChoice([string]$Label) {
    $answer = Read-Host $Label
    if ($null -eq $answer) { return '' }
    return $answer.Trim()
}

function Get-LinuxSystems {
    # wsl.exe list output is UTF-16LE even through some older Windows consoles.
    # Accept a complete WSL 2 row only. Ignore headings and WSL 1 or tool VMs.
    try { $rows = @(& $script:WslExe --list --verbose 2>$null) }
    catch { return }
    if ($LASTEXITCODE -ne 0) { return }
    foreach ($row in $rows) {
        $line = $row -replace '[\x00\uFEFF]', ''
        if ($line -match '^\s*\*?\s*([a-zA-Z0-9][a-zA-Z0-9_.-]*)\s+.+?\s+2\s*$') {
            $name = $Matches[1]
            if ($name -notmatch '^(docker-desktop|podman-machine|rancher-desktop)(-|$)') {
                $name
            }
        }
    }
}

function Install-SetupUbuntu {
    Write-Host 'Ubuntu 24.04 LTS runs alongside your other Linux installations.'
    Write-Host 'This needs internet. Windows may ask for administrator approval or a restart.'
    Write-Host 'After a restart, open this same file again. Create a regular Linux account when asked.'
    if ((Read-SetupChoice 'Install Ubuntu 24.04 now? [y/N]') -ne 'y') { return }
    & $script:WslExe --install -d Ubuntu-24.04 --no-launch | Out-Host
    if ($LASTEXITCODE -ne 0 -or 'Ubuntu-24.04' -notin @(Get-LinuxSystems)) {
        Write-Host 'Follow the Windows message above, then reopen this file.'
        Write-Host 'If WSL is unavailable, see https://learn.microsoft.com/windows/wsl/install'
        return
    }
    return 'Ubuntu-24.04'
}

function Select-SetupSystem {
    $names = @(Get-LinuxSystems)
    if (!$names.Count) {
        Write-Host 'No compatible WSL 2 installation was found.'
        return Install-SetupUbuntu
    }
    Write-Host 'Choose a WSL 2 installation. Ubuntu or Debian is recommended.'
    Write-Host 'Only the one you choose will receive the app.'
    for ($i = 0; $i -lt $names.Count; $i++) {
        Write-Host ('  {0}  {1}' -f ($i+1), $names[$i])
    }
    $fresh = 'Ubuntu-24.04' -notin $names
    if ($fresh) { Write-Host '  N  Install a separate Ubuntu 24.04 LTS' }
    while ($true) {
        $choice = Read-SetupChoice 'Choose a number or Q to quit'
        if (!$choice -or $choice -eq 'q') { return }
        if ($fresh -and $choice -eq 'n') { return Install-SetupUbuntu }
        if ($choice -match '^[1-9][0-9]{0,3}$' -and [int]$choice -le $names.Count) {
            return $names[([int]$choice - 1)]
        }
        Write-Host 'Choose one of the listed options.'
    }
}

function Test-SetupLibraries([string]$Distro) {
    # The wizard verifies and repairs the selected zone and UTC together.
    try { & $script:WslExe -d $Distro --exec python3 -I -B -c "import sys,sqlite3,zlib,zoneinfo; sys.exit(int(sys.version_info < (3,10)))" *> $null }
    catch { return $false }
    return ($LASTEXITCODE -eq 0)
}

function Initialize-ReceiverLinux([string]$Distro) {
    Write-Host "Starting $Distro. If this is the first start, create a Linux username and password."
    # Keep stdin and stdout connected for first-boot account creation.
    & $script:WslExe -d $Distro --exec true
    if ($LASTEXITCODE -ne 0) { throw 'Linux startup failed. Finish setting up this distribution in Windows and reopen the installer.' }
    $uid = & $script:WslExe -d $Distro --exec id -u
    if ($LASTEXITCODE -ne 0 -or "$uid".Trim() -notmatch '^[1-9][0-9]*$') {
        throw 'Open this Linux distribution from Start and finish setting up a regular user. Setup cannot run as root.'
    }
    if (Test-SetupLibraries $Distro) { return }
    & $script:WslExe -d $Distro --exec sh -c '. /etc/os-release && case $ID in debian|ubuntu) exit 0;; *) exit 1;; esac'
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.10+, SQLite, zlib and time zone data are needed. Choose a recent Ubuntu or Debian installation for guided setup.' }
    Write-Host "Missing Linux prerequisites in $Distro. APT can install Python 3, time zone data, zlib and Zstandard."
    if ((Read-SetupChoice 'Update package lists and install these packages as Linux root? [y/N]') -ne 'y') {
        throw 'Setup stopped before installing packages.'
    }
    & $script:WslExe -d $Distro -u root --exec apt-get update
    if ($LASTEXITCODE -ne 0) { throw 'Package lists could not be refreshed. Check the Linux internet connection and retry.' }
    & $script:WslExe -d $Distro -u root --exec env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3 tzdata zlib1g libzstd1
    if ($LASTEXITCODE -ne 0 -or !(Test-SetupLibraries $Distro)) {
        throw 'Linux prerequisites are still missing. Choose Ubuntu 24.04 or a current Debian release.'
    }
}

function Start-ReceiverSetup {
    Write-Host ''
    Write-Host 'ADS-B Platform   |   Beta 4.4 Test 1   |   Receiver setup' -ForegroundColor Cyan
    Write-Host 'Set up real reception on this PC. No sample traffic will start.'
    Write-Host ''
    if (!(Test-Path -LiteralPath $script:WslExe -PathType Leaf)) {
        Write-Host 'This installer needs Windows Subsystem for Linux (WSL 2).'
        if ((Read-SetupChoice 'Open the Microsoft installation guide? [y/N]') -eq 'y') {
            Start-Process 'https://learn.microsoft.com/windows/wsl/install'
        }
        return
    }
    $distro = Select-SetupSystem
    if (!$distro) { return }
    if ($distro -cnotmatch '^[a-zA-Z0-9][a-zA-Z0-9_.-]*$') { throw 'Unsupported distribution name.' }
    Write-Host ''
    Write-Host "Install ADS-B Platform for your Linux account in $distro."
    Write-Host '  1  Connect a USB RTL-SDR and antenna to this PC'
    Write-Host '  2  Use readsb already running in this Linux installation'
    Write-Host '  3  Open the dashboard without a receiver'
    Write-Host '  4  More options, including feeder setup and USB checks'
    Write-Host '  5  Installed app updates and rollback'
    do { $mode = Read-SetupChoice 'Choose 1-5, or Q to quit' } until ($mode -in @('1','2','3','4','5','','q'))
    if (!$mode -or $mode -eq 'q') { return }
    Initialize-ReceiverLinux $distro
    while ($mode -eq '1') {
        try {
            Connect-ReceiverUsb $distro
            break
        } catch {
            Write-Host $_.Exception.Message -ForegroundColor Yellow
            $reply = Read-SetupChoice 'R to retry, P to open the dashboard without a receiver, or Enter to quit'
            if ($reply -eq 'p') { $mode = '3'; break }
            if ($reply -ne 'r') { return }
        }
    }
    $step = @('wizard')
    if ($mode -eq '5') { $step = @('update') }
    if ($mode -eq '1') { $step += @('--source','1') }
    if ($mode -eq '3') { $step += @('--source','prepare') }
    if ($mode -eq '2') { $step += @('--source','2') }
    # Pass the file as a translated WSL path, never inside a shell command.
    # The wizard, sudo, and first-run prompts all keep a real interactive stdin.
    $env:ADSB_WIN_BROWSER = Join-Path $env:SystemRoot 'explorer.exe'
    $env:WSLENV = 'ADSB_SETUP_FILE/p:ADSB_WIN_BROWSER/p:' + $env:WSLENV
    # A new WSL installation may still use UTC. Send the local Windows zone as
    # a suggestion for this launch. The wizard checks Linux data before saving.
    $env:ADSB_WINDOWS_TZ = Get-ReceiverTimeZone
    if ($env:ADSB_WINDOWS_TZ) { $env:WSLENV = 'ADSB_WINDOWS_TZ/u:' + $env:WSLENV }
    $entry = "import os,sys,runpy; p=os.environ.get('ADSB_SETUP_FILE'); p and os.path.isfile(p) or sys.exit('Extract the whole ZIP to a local Windows folder first.'); runpy.run_path(p,run_name='__main__')"
    & $script:WslExe -d $distro --exec python3 -I -B -u -c $entry @step
    if ($LASTEXITCODE -ne 0) { throw 'Receiver setup stopped. Check the message above and open this file again to retry.' }
}
