# Called only for an explicit Windows USB setup. Never elevate the installer.
function Get-ReceiverLinuxUsb([string]$Distro) {
    $probe = @'
import pathlib,platform,sys
if 'wsl2' not in platform.release().lower():
    sys.exit('USB passthrough requires WSL 2.')
def read(path):
    try:
        return path.read_text().strip().lower()
    except OSError:
        return ''
found = [read(d / 'idProduct') for d in pathlib.Path('/sys/bus/usb/devices').glob('*') if read(d / 'idVendor') == '0bda' and read(d / 'idProduct') in ('2832','2838')]
print('none' if not found else found[0] if len(found) == 1 else 'many')
'@
    $result = & $script:WslExe -d $Distro --exec python3 -I -B -c ($probe.Replace("`r",''))
    if ($LASTEXITCODE -ne 0 -or $result -notin @('2832','2838','none','many')) {
        throw 'Cannot check USB access. Select a running WSL 2 distribution with Python 3 and retry.'
    }
    if ($result -eq 'many') { throw 'More than one RTL-SDR is in WSL. Leave one connected and retry.' }
    return $result
}

function Get-ReceiverUsbTool {
    # Only elevate the installed executable, never a file in Downloads or PATH.
    $tool = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'usbipd-win\usbipd.exe'
    if (-not (Test-Path -LiteralPath $tool -PathType Leaf)) {
        $sticks = @(Get-PnpDevice -PresentOnly -ErrorAction Stop | Where-Object {
            $_.InstanceId -match '^USB\\VID_0BDA&PID_(2832|2838)\\'
        })
        if ($sticks.Count -ne 1) { throw 'Plug in exactly one RTL-SDR (0bda:2832 or 0bda:2838), then retry USB setup.' }
        Write-Host 'Windows needs usbipd-win to pass this USB receiver to WSL.'
        Write-Host 'It adds a Windows service, driver and firewall rule allowing connections from local subnets.'
        Write-Host 'Use a trusted network. Save your work in case Windows asks you to restart.'
        $winget = Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps\winget.exe'
        if (-not (Test-Path -LiteralPath $winget -PathType Leaf)) {
            throw 'Install the MSI from https://github.com/dorssel/usbipd-win/releases/latest and reopen setup.'
        }
        if ((Read-Host 'Install usbipd-win using Windows Package Manager? [y/N]') -ne 'y') {
            throw 'USB driver installation cancelled.'
        }
        & $winget install --interactive --exact --id dorssel.usbipd-win --source winget | Out-Host
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $tool -PathType Leaf)) {
            throw 'USB tools are not ready. Complete installation, restart if prompted, then reopen setup.'
        }
    }
    $version = & $tool --version
    if ($LASTEXITCODE -ne 0 -or "$version" -notmatch '^([5-9]|[1-9][0-9]+)\.') {
        throw 'Install usbipd-win 5 or later from https://github.com/dorssel/usbipd-win/releases/latest and retry.'
    }
    return $tool
}

function Select-ReceiverStick($State) {
    $found = @($State.Devices | Where-Object {
        $_.BusId -and $_.InstanceId -match '^USB\\VID_0BDA&PID_(2832|2838)\\'
    })
    if ($found.Count -ne 1) {
        throw 'Plug in exactly one RTL-SDR (0bda:2832 or 0bda:2838), then retry USB setup.'
    }
    $stick = $found[0]
    if ($stick.BusId -notmatch '^[0-9]+-[0-9]+$') { throw 'Try a different USB port without a hub.' }
    if ($stick.ClientIPAddress) { throw 'This stick is already in use elsewhere. Disconnect it there and retry.' }
    return $stick
}

function Get-ReceiverStick([string]$Tool) {
    $raw = & $Tool state
    if ($LASTEXITCODE -ne 0) { throw 'Could not read Windows USB devices. Check the USBIP Device Host service and retry.' }
    return Select-ReceiverStick (($raw -join "`n") | ConvertFrom-Json -ErrorAction Stop)
}

function Enable-ReceiverStick([string]$Tool, [string]$Hardware) {
    if ($Hardware -notin @('0bda:2832','0bda:2838')) { throw 'Unsupported USB device.' }
    # Hardware ID is unique in the selection. A different device reusing the port cannot be bound.
    $binding = Start-Process -FilePath $Tool -ArgumentList @('bind','--hardware-id',$Hardware) -Verb RunAs -Wait -PassThru -ErrorAction Stop
    if ($binding.ExitCode -ne 0) { throw 'Windows could not share the stick. Close other receiver software and retry.' }
}

function Invoke-ReceiverAttach([string]$Tool, [string]$Distro, [string]$Hardware) {
    # Keep this WSL 2 instance alive until Linux confirms enumeration.
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $script:WslExe
    $info.Arguments = "-d $Distro --exec /bin/cat"
    $info.UseShellExecute = $false
    $info.RedirectStandardInput = $true
    $holder = [System.Diagnostics.Process]::Start($info)
    try {
        if ((Get-ReceiverLinuxUsb $Distro) -ne 'none') { throw 'USB devices changed. Retry setup.' }
        & $Tool attach --wsl $Distro --hardware-id $Hardware | Out-Host
        if ($LASTEXITCODE -ne 0) {
            throw 'Attach failed. Close apps using the stick, check Windows USB access and retry. USB sharing stays enabled.'
        }
        for ($i=0; $i -lt 10; $i++) {
            Start-Sleep -Milliseconds 400
            if ("0bda:$(Get-ReceiverLinuxUsb $Distro)" -eq $Hardware) { return }
        }
        throw 'The stick is shared but not visible in WSL. Reconnect it and retry the USB step.'
    } finally {
        $holder.StandardInput.Close()
        $holder.Dispose()
    }
}

function Connect-ReceiverUsb([string]$Distro) {
    if ($Distro -notmatch '\A[A-Za-z0-9][A-Za-z0-9_.-]*\z') { throw 'Choose a WSL distribution with a simple name.' }
    if ((Get-ReceiverLinuxUsb $Distro) -ne 'none') {
        Write-Host "WSL already sees one RTL-SDR. Setup will check Linux access in $Distro."
        return
    }
    $tool = Get-ReceiverUsbTool
    $stick = Get-ReceiverStick $tool
    $hardware = if ($stick.InstanceId -match 'PID_2832\\') { '0bda:2832' } else { '0bda:2838' }
    Write-Host "Found one RTL-SDR ($hardware) on Windows USB port $($stick.BusId)."
    Write-Host 'All WSL 2 distributions can see an attached stick. Windows apps cannot use it until detached.'
    if (-not $stick.PersistedGuid) {
        Write-Host 'Sharing this device requires administrator approval and persists across restarts.'
        Write-Host 'Other computers allowed through the USB/IP firewall rule may also connect when the stick is free.'
        Write-Host "To revoke sharing later, use Administrator PowerShell and run usbipd unbind --busid $($stick.BusId) while it is still on that port."
        $prompt = 'Share this stick and attach it to WSL? [y/N]'
    } else {
        $prompt = 'Attach this already shared stick to WSL? [y/N]'
    }
    if ((Read-Host $prompt) -ne 'y') { throw 'USB connection cancelled.' }
    $check = Get-ReceiverStick $tool
    if ($check.InstanceId -ne $stick.InstanceId -or $check.BusId -ne $stick.BusId -or $check.PersistedGuid -ne $stick.PersistedGuid) {
        throw 'USB devices changed. Retry setup.'
    }
    if (-not $stick.PersistedGuid) {
        Enable-ReceiverStick $tool $hardware
        $check = Get-ReceiverStick $tool
        if (-not $check.PersistedGuid -or $check.InstanceId -ne $stick.InstanceId -or $check.BusId -ne $stick.BusId) {
            throw 'Could not verify the shared stick. Check the USB connection and retry.'
        }
    }
    Invoke-ReceiverAttach $tool $Distro $hardware
    Write-Host "RTL-SDR visible in $Distro. Reopen USB setup to reattach after unplugging or restarting WSL."
}
