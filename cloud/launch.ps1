$ErrorActionPreference = 'Stop'
function Invoke-CloudSetup {
    param([string]$Mode)
    if (-not $Mode) { $Mode = 'menu' }
    if ($Mode -notin @('menu','key','install','open','status','verify')) {
        throw 'Choose key, install, open, status or verify.'
    }
    $lines = [IO.File]::ReadAllText($env:ADSB45_FILE) -split '(?m)^@@APP45@@\r?$', 2
    $payload = [Convert]::FromBase64String($lines[1])
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $hash = [BitConverter]::ToString($sha.ComputeHash($payload)).Replace('-','').ToLowerInvariant() }
    finally { $sha.Dispose() }
    if ($hash -cne '@@SHA@@') { throw 'The download is incomplete. Download the file again.' }
    if ($Mode -eq 'verify') { Write-Host 'PASS - Beta 4.5 package verified.'; return }
    $ssh = Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe'
    $gen = Join-Path $env:SystemRoot 'System32\OpenSSH\ssh-keygen.exe'
    if (!(Test-Path -LiteralPath $ssh) -or !(Test-Path -LiteralPath $gen)) {
        throw 'Install OpenSSH Client under Windows Optional Features.'
    }
    $folder = Join-Path $env:USERPROFILE '.ssh'
    $key = Join-Path $folder 'adsb-oracle'
    Write-Host ''
    Write-Host 'ADS-B Platform | Beta 4.5 Test 1 | Private cloud monitor'
    if ($Mode -eq 'menu') {
        Write-Host '1  Prepare the SSH key for Oracle'
        Write-Host '2  Install on the new Ubuntu VM and open the dashboard'
        Write-Host '3  Open the dashboard'
        Write-Host '4  Check the cloud service'
        $pick = Read-Host 'Choose 1-4, or Enter to exit'
        if (!$pick) { return }
        if ($pick -notmatch '^[1-4]$') { throw 'Choose a number from 1 to 4.' }
        $Mode = @('','key','install','open','status')[[int]$pick]
    }
    if ($Mode -eq 'key') {
        if (!(Test-Path -LiteralPath $folder)) { [void][IO.Directory]::CreateDirectory($folder) }
        if (!(Test-Path -LiteralPath $key) -and !(Test-Path -LiteralPath "$key.pub")) {
            Write-Host 'Creating a new SSH key on this PC. Choose and keep a passphrase.'
            & $gen -q -t rsa -b 3072 -C adsb-oracle -f $key
            if ($LASTEXITCODE -ne 0) { throw 'Key creation stopped.' }
        }
        if (!(Test-Path -LiteralPath $key) -or !(Test-Path -LiteralPath "$key.pub")) {
            throw 'Only half of the key pair exists. No existing file was replaced.'
        }
        $pub = [IO.File]::ReadAllText("$key.pub").Trim()
        if ($pub -cnotmatch '^ssh-rsa [A-Za-z0-9+/]+=*( adsb-oracle)?$') { throw 'Unexpected public key file.' }
        Write-Host "In Oracle, select Upload public key files and use $key.pub"
        Write-Host 'You can also select Paste public keys and use this single line.'
        Write-Host ''
        Write-Host $pub
        Write-Host ''
        Write-Host 'Keep the private file without .pub on this PC. Never send it to anyone.'
        if ((Read-Host 'Copy the public key to the clipboard? [Y/n]') -notmatch '^[nN]') {
            Set-Clipboard -Value $pub
            Write-Host 'Public key copied. Paste it into the Oracle SSH keys box.'
        }
        Write-Host 'When the VM is Running, run this file again with install.'
        return
    }
    if (!(Test-Path -LiteralPath $key -PathType Leaf)) { throw 'Run the key step before creating the VM.' }
    $addr = (Read-Host 'Public IPv4 address of your new Oracle Ubuntu VM').Trim()
    $ip = $null
    if ($addr -notmatch '^([0-9]{1,3}\.){3}[0-9]{1,3}$' -or
        ![Net.IPAddress]::TryParse($addr,[ref]$ip) -or $ip.ToString() -ne $addr) {
        throw 'Use the four-part IPv4 address from the instance page.'
    }
    $oct = $ip.GetAddressBytes()
    if ($oct[0] -in @(0,10,127) -or $oct[0] -ge 224 -or
        ($oct[0] -eq 192 -and $oct[1] -eq 168) -or
        ($oct[0] -eq 169 -and $oct[1] -eq 254) -or
        ($oct[0] -eq 172 -and $oct[1] -ge 16 -and $oct[1] -le 31)) {
        throw 'Enter the public IPv4 address from Oracle.'
    }
    $options = @('-T','-i',$key,'-o','IdentitiesOnly=yes','-o','ForwardAgent=no',
        '-o','ConnectTimeout=15','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=3',
        '-o','StrictHostKeyChecking=ask','-o','PasswordAuthentication=no',
        '-o','KbdInteractiveAuthentication=no','-o','HostKeyAlgorithms=ssh-ed25519')
    $target = "ubuntu@$addr"
    $check = 'python3 -I -B .local/share/adsb-cloud-45/app.pyz check'
    Write-Host 'On first connection compare the ED25519 SHA256 fingerprint with the Oracle boot console.'
    Write-Host 'Only accept it if it matches. If a passphrase is requested, use your local SSH key passphrase.'
    if ($Mode -eq 'status') {
        & $ssh @options $target $check
        if ($LASTEXITCODE -ne 0) { throw 'Service check failed. Review the SSH message above.' }
        return
    }
    if ($Mode -eq 'install') {
        Write-Host "Install the private monitor on $target and enable the ubuntu user service at boot."
        Write-Host 'This enables lingering for this account. No router, firewall or DNS changes.'
        if ((Read-Host 'Type INSTALL to proceed, or Enter to cancel') -cne 'INSTALL') {
            Write-Host 'Cancelled. No upload.'; return
        }
        $remote = 'set -eu; umask 077; p=$(mktemp); trap ''rm -f $p'' EXIT; base64 -di > $p; printf ''@@SHA@@  %s\n'' $p | sha256sum -c -; python3 -I -B $p install'
        [Convert]::ToBase64String($payload) | & $ssh @options $target $remote
        if ($LASTEXITCODE -ne 0) { throw 'Installation stopped. Read the first error above. Do not change the shop router.' }
    }
    Write-Host 'Keep this window open while viewing. Closing it leaves monitoring running on the VM.'
    Write-Host 'After the check passes, open http://127.0.0.1:8745/ in your browser.'
    $hold = $check + ' && echo Dashboard-ready && exec sleep infinity'
    & $ssh @options -o ExitOnForwardFailure=yes -L '127.0.0.1:8745:127.0.0.1:8745' $target $hold
    if ($LASTEXITCODE -ne 0) { throw 'The SSH viewer closed. Run open to reconnect.' }
}

try {
    Invoke-CloudSetup $env:ADSB45_MODE
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
