# Unit tests only. No real USB tools, WSL calls, installation, or administrator prompts.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2
. "$PSScriptRoot/windows_usb.ps1"

function Assert-ReceiverFailure([scriptblock]$Code, [string]$Text) {
    try { & $Code }
    catch {
        if ($_.Exception.Message -notlike "*$Text*") { throw }
        return
    }
    throw "Expected failure containing $Text"
}

$other = [pscustomobject]@{ BusId='1-2'; InstanceId='USB\VID_1234&PID_5678\1'; PersistedGuid=$null; ClientIPAddress=$null }
$rtl = [pscustomobject]@{ BusId='2-3'; InstanceId='USB\VID_0BDA&PID_2838\abc'; PersistedGuid=$null; ClientIPAddress=$null }
$stale = $rtl.psobject.Copy()
$stale.BusId = $null
if ((Select-ReceiverStick @{ Devices=@($other,$stale,$rtl) }).BusId -ne '2-3') { throw 'Wrong device' }
Assert-ReceiverFailure { Select-ReceiverStick @{ Devices=@($other,$stale) } } 'exactly one'
Assert-ReceiverFailure { Select-ReceiverStick @{ Devices=@($rtl,$rtl) } } 'exactly one'
$claimed = $rtl.psobject.Copy()
$claimed.ClientIPAddress = '192.0.2.1'
Assert-ReceiverFailure { Select-ReceiverStick @{ Devices=@($claimed) } } 'already in use'
Assert-ReceiverFailure { Connect-ReceiverUsb '-d' } 'simple name'
Assert-ReceiverFailure { Enable-ReceiverStick 'never' '0bda:2838 --force' } 'Unsupported'

function Get-ReceiverLinuxUsb([string]$Distro) { return $script:visible }
function Get-ReceiverUsbTool { $script:log += 'tool'; return 'tool' }
function Get-ReceiverStick([string]$Tool) {
    $script:log += 'state'
    $current = $script:rtl.psobject.Copy()
    if ($script:change -and $script:log.Length -gt 9) { $current.InstanceId = 'USB\VID_0BDA&PID_2838\changed' }
    return $current
}
function Read-Host([string]$Prompt) { $script:log += 'ask'; return $script:answer }
function Start-Process($FilePath, $ArgumentList, $Verb, [switch]$Wait, [switch]$PassThru, $ErrorAction) {
    if ($FilePath -ne 'tool' -or $Verb -ne 'RunAs' -or -not $Wait -or -not $PassThru -or
        ($ArgumentList -join ' ') -ne 'bind --hardware-id 0bda:2838') { throw 'Unexpected elevated command' }
    $script:log += 'bind'
    if ($script:bindWorks) { $script:rtl.PersistedGuid = 'bound' }
    return [pscustomobject]@{ ExitCode=0 }
}
function Invoke-ReceiverAttach([string]$Tool, [string]$Distro, [string]$Hardware) {
    if ($Distro -ne 'Ubuntu-24.04' -or $Tool -ne 'tool') { throw 'Wrong target' }
    $script:log += "attach$Hardware"
}

$visible = '2838'
$log = ''
Connect-ReceiverUsb 'Ubuntu-24.04'
if ($log) { throw 'Touched existing attachment' }
$visible = 'none'
$change = $false
$answer = ''
Assert-ReceiverFailure { Connect-ReceiverUsb 'Ubuntu-24.04' } 'cancelled'
if ($log -ne 'toolstateask') { throw 'Unexpected action on cancel' }
$log = ''
$change = $true
$answer = 'y'
Assert-ReceiverFailure { Connect-ReceiverUsb 'Ubuntu-24.04' } 'changed'
if ($log -ne 'toolstateaskstate') { throw 'Touched changed device' }
$log = ''
$change = $false
$bindWorks = $false
Assert-ReceiverFailure { Connect-ReceiverUsb 'Ubuntu-24.04' } 'verify'
if ($log -ne 'toolstateaskstatebindstate') { throw 'Attached despite incomplete binding' }
$log = ''
$bindWorks = $true
Connect-ReceiverUsb 'Ubuntu-24.04'
if ($log -ne 'toolstateaskstatebindstateattach0bda:2838') { throw 'New binding failed' }
$log = ''
$rtl.InstanceId = 'USB\vid_0bda&pid_2832\abc'
Connect-ReceiverUsb 'Ubuntu-24.04'
if ($log -ne 'toolstateaskstateattach0bda:2832') { throw 'Expected an existing binding without UAC' }
Write-Host 'PASS - USB selection, cancellation, identity checks, scoped bind and reattach.'
