# Embedded by package.py. Windows PowerShell 5.1, x64, current user only.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$mode = $env:ADSB45_MODE
if (-not $mode) { $mode = 'setup' }
Write-Host 'ADS-B Platform | Beta 4.5 | Cloudflare monitor' -ForegroundColor Cyan
if (@('setup','upgrade','check','trial','open','verify','pair','remove') -notcontains $mode) {
    Write-Host 'Use setup, upgrade, open, verify, pair, remove, check or trial.'
    return
}
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
Add-Type -AssemblyName System.Security
$utf8 = New-Object System.Text.UTF8Encoding($false)
$base = Join-Path $env:LOCALAPPDATA 'ADSBPlatform\Monitor45'
if ($mode -in 'check','trial') {
    $base = Join-Path ([IO.Path]::GetTempPath()) ('ADS-B Test ' + [guid]::NewGuid().ToString('N'))
}
$app = Join-Path $base 'worker'
$identity = Join-Path $base 'monitor.dpapi'
$urlFile = Join-Path $base 'address.txt'
$wranglerVersion = '4.177.0'
$nodeBuild = 'node-v24.24.0-win-x64'
$nodeHash = '97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc'
$runtime = Join-Path $base $nodeBuild
$node = Join-Path $runtime 'node.exe'
$cli = Join-Path $base 'tools\node_modules\wrangler\bin\wrangler.js'

function New-RandomHex([int]$bytes) {
    $value = New-Object byte[] $bytes
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($value) } finally { $rng.Dispose() }
    return [BitConverter]::ToString($value).Replace('-','').ToLowerInvariant()
}
function Get-Digest([string]$value) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($utf8.GetBytes($value))).Replace('-','').ToLowerInvariant() }
    finally { $sha.Dispose() }
}
function Open-Identity {
    if (-not (Test-Path -LiteralPath $identity)) {
        if ($mode -notin 'setup','trial','check') { throw 'Run setup first on this Windows account.' }
        if (Test-Path -LiteralPath $urlFile) { throw 'The private key file is missing. Keep the saved URL and recover the original Windows profile.' }
        $data = @{tag=New-RandomHex 16; password=New-RandomHex 16; shop=New-RandomHex 32; second=New-RandomHex 32; third=New-RandomHex 32}
        $protected = [Security.Cryptography.ProtectedData]::Protect($utf8.GetBytes(($data | ConvertTo-Json -Compress)), $null, 'CurrentUser')
        $file = [IO.File]::Open($identity,'CreateNew','Write','None')
        try { $file.Write($protected,0,$protected.Length) } finally { $file.Dispose() }
    }
    $clear = [Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes($identity),$null,'CurrentUser')
    $out = $utf8.GetString($clear) | ConvertFrom-Json
    if ($out.tag -cnotmatch '^[0-9a-f]{32}$' -or $out.password -cnotmatch '^[0-9a-f]{32}$') { throw 'Invalid local identity.' }
    foreach ($item in @($out.shop,$out.second,$out.third)) {
        if ($item -cnotmatch '^[0-9a-f]{64}$') { throw 'Invalid receiver key.' }
    }
    # A separate per-profile credential for authenticated roster changes. Keep it
    # independent of all three receiver keys, including on upgrades.
    $syncFile = Join-Path $base 'fleet.dpapi'
    if (-not (Test-Path -LiteralPath $syncFile)) {
        $secret = [Security.Cryptography.ProtectedData]::Protect($utf8.GetBytes((New-RandomHex 32)), $null, 'CurrentUser')
        $file = [IO.File]::Open($syncFile,'CreateNew','Write','None')
        try { $file.Write($secret,0,$secret.Length) } finally { $file.Dispose() }
    }
    $fleetKey=$utf8.GetString([Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes($syncFile),$null,'CurrentUser'))
    if ($fleetKey -cnotmatch '^[0-9a-f]{64}$') { throw 'Invalid local sync credential.' }
    $out | Add-Member -MemberType NoteProperty -Name sync -Value $fleetKey
    return $out
}
function Expand-Payload {
    $data = [Convert]::FromBase64String($parts[2])
    $stream = [IO.MemoryStream]::new($data)
    $gzip = [IO.Compression.GzipStream]::new($stream,[IO.Compression.CompressionMode]::Decompress)
    $reader = [IO.StreamReader]::new($gzip)
    try { $files = $reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
    foreach ($f in 'worker.mjs','history.mjs','assets.mjs','fleet.mjs','sender.py','install_pi.py') {
        $buf = [Convert]::FromBase64String($files.$f)
        if ($buf.Length -lt 200) { throw 'Download incomplete.' }
        [IO.File]::WriteAllBytes((Join-Path $app $f),$buf)
    }
}
function Set-WorkerConfig {
    $configFile = Join-Path $app 'wrangler.json'
    $db = @{binding='DB';database_name=$name}
    # Keep the ID if Wrangler already provisioned D1 on a previous attempt.
    if (Test-Path -LiteralPath $configFile) {
        $old = [IO.File]::ReadAllText($configFile) | ConvertFrom-Json
        if ($old.name -ne $name -or $old.d1_databases[0].database_name -ne $name) { throw 'Saved Worker name does not match this Windows profile.' }
        $id = $old.d1_databases[0].database_id
        if ($id -match '^[0-9a-f-]{36}$') { $db.database_id = $id }
    }
    if ($mode -eq 'upgrade' -and -not $db.database_id) { throw 'Missing the provisioned D1 ID. Restore the original wrangler.json before upgrading.' }
    $config = [ordered]@{
        name=$name; main='worker.mjs'; compatibility_date='2025-11-03'
        workers_dev=$true; preview_urls=$false; send_metrics=$false
        triggers=@{crons=@('* * * * *')}; d1_databases=@($db)
        vars=@{SYNC_SHA256=Get-Digest $keys.sync; OWNER_SHA256=Get-Digest $keys.password; SHOP_SHA256=Get-Digest $keys.shop
               SECOND_SHA256=Get-Digest $keys.second; THIRD_SHA256=Get-Digest $keys.third; INSTALL_TAG=$keys.tag}
    }
    [IO.File]::WriteAllText($configFile,($config | ConvertTo-Json -Depth 8),$utf8)
}
function Get-Tools {
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'Windows x64 is required.' }
    if (-not (Test-Path -LiteralPath $node)) {
        Write-Host 'Downloading portable Node.js 24.24.0 for Windows from nodejs.org ...'
        $zip = Join-Path $base 'node-portable.zip'
        Invoke-WebRequest -UseBasicParsing -Uri "https://nodejs.org/dist/v24.24.0/$nodeBuild.zip" -OutFile $zip -TimeoutSec 240
        if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $nodeHash) { throw 'Node.js archive checksum mismatch. Nothing was extracted.' }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $staging = Join-Path $base ([guid]::NewGuid().ToString('N'))
        [IO.Compression.ZipFile]::ExtractToDirectory($zip,$staging)
        [IO.Directory]::Move((Join-Path $staging $nodeBuild),$runtime)
        [IO.Directory]::Delete($staging)
        Remove-Item -LiteralPath $zip
    }
    if ((Get-FileHash -LiteralPath $node -Algorithm SHA256).Hash -ne '48d1892809ac34d21aed7b21b3fbf6d6a4273b34a6637215e02f2d8fcefcb38e') {
        throw 'Unexpected Node executable. Setup will not run it.'
    }
    $env:PATH = "$runtime;$env:PATH"
    $env:WRANGLER_SEND_METRICS = 'false'
    $tools = Join-Path $base 'tools'
    [void][IO.Directory]::CreateDirectory($tools)
    $metadata = Join-Path $tools 'node_modules\wrangler\package.json'
    if (-not (Test-Path -LiteralPath $cli) -or ([IO.File]::ReadAllText($metadata) | ConvertFrom-Json).version -ne $wranglerVersion) {
        Write-Host "Installing Cloudflare Wrangler $wranglerVersion for this wizard only ..."
        $npm = Join-Path $runtime 'node_modules\npm\bin\npm-cli.js'
        & $node $npm install --registry=https://registry.npmjs.org --prefix $tools --no-audit --no-fund --no-save --no-package-lock "wrangler@$wranglerVersion"
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $cli)) { throw 'Wrangler installation failed. Check the internet connection and retry.' }
    }
}
function Test-Address([string]$address) {
    return $address -cmatch ('^https://' + [regex]::Escape($name) + '\.[a-z0-9][a-z0-9-]{0,62}\.workers\.dev/?$')
}
function Get-Address {
    if (-not (Test-Path -LiteralPath $urlFile)) { throw 'No saved monitor URL. Run setup first.' }
    $address = [IO.File]::ReadAllText($urlFile).Trim().TrimEnd('/')
    if (-not (Test-Address $address)) { throw 'Unexpected saved monitor address.' }
    return $address
}
function Test-Monitor([string]$address) {
    if (-not (Test-Address $address)) { throw 'Unexpected Worker address.' }
    for ($i=0; $i -lt 10; $i++) {
        try {
            $h = Invoke-RestMethod -Method Get -Uri "$address/healthz" -TimeoutSec 8 -MaximumRedirection 0
            if ($h.version -eq '4.5-cf3' -and $h.installation -ceq $keys.tag) { break }
        } catch { }
        if ($i -eq 9) { throw 'Worker identity could not be verified. Allow two minutes for Cloudflare, then run verify.' }
        if ($i -eq 0) { Write-Host 'Waiting for the new address to become available ...' }
        Start-Sleep -Seconds 5
    }
    $code = 0
    try {
        $result = Invoke-WebRequest -UseBasicParsing -Uri "$address/api/status" -TimeoutSec 15 -MaximumRedirection 0
        $code = [int]$result.StatusCode
    } catch { if ($_.Exception.Response) { $code = [int]$_.Exception.Response.StatusCode } }
    if ($code -ne 401) { throw 'Could not verify the signed-out data protection. Run verify once Cloudflare is ready.' }
    Write-Host 'PASS - Worker verified. Private history requires sign-in.' -ForegroundColor Green
    Write-Host "Monitor  $address"
}
function Open-Monitor([string]$address) {
    Write-Host 'This monitor uses its own generated password. Keep it private.'
    $choice = Read-Host 'Type C to copy the password, V to view it privately, or Enter to just open'
    if ($choice -eq 'C') {
        Set-Clipboard -Value $keys.password
        Write-Host 'Paste with Ctrl+V on the monitor sign-in page. Clear the clipboard afterward.'
    } elseif ($choice -eq 'V') { Write-Host $keys.password }
    Start-Process -FilePath "$address/login"
    Write-Host 'Sign in. Start browser test, wait for two readings, then stop it.'
    Write-Host 'After two missed check-ins, the test should go offline on the next refresh.'
    Write-Host 'Use open to sign in again. Use pair only when ready to connect your receiver.'
}
function Start-Deploy {
    Get-Tools
    $report = Join-Path $base ('deploy-' + [guid]::NewGuid().ToString('N') + '.jsonl')
    $env:WRANGLER_OUTPUT_FILE_PATH = $report
    Write-Host "Deploying Worker $name and its D1 database."
    Write-Host 'Use your Free account. Approve Wrangler in the browser if prompted.'
    Write-Host 'If asked for a workers.dev subdomain, choose an available name. No domain purchase is needed.'
    & $node $cli deploy --config wrangler.json
    if ($LASTEXITCODE -ne 0) { throw 'Cloudflare deployment did not finish. Retry setup with the same Windows login.' }
    $address = ''
    if (Test-Path -LiteralPath $report) {
        foreach ($line in [IO.File]::ReadLines($report)) {
            try { $result = $line | ConvertFrom-Json } catch { continue }
            if ($result.type -eq 'deploy') {
                foreach ($candidate in $result.targets) {
                    if (Test-Address $candidate) { $address = $candidate.TrimEnd('/') }
                }
            }
        }
    }
    if ($mode -eq 'upgrade') {
        if ($address -and $address -cne $existing) { throw 'The deployed Worker URL changed. The saved address has not been changed.' }
        $address=$existing
    }
    if (-not $address) { $address = (Read-Host "Paste the https://$name...workers.dev URL printed by Wrangler").Trim().TrimEnd('/') }
    if (-not (Test-Address $address)) { throw 'Address did not match this Worker. Retry setup.' }
    [IO.File]::WriteAllText($urlFile,$address,$utf8)
    Test-Monitor $address
    if ($mode -ne 'upgrade') { Open-Monitor $address }
}
function Get-PairingScript([string]$address,[string]$slot,[bool]$counts) {
    if ($slot -eq 'remove') { $prefix = 'REMOVE = True' }
    else {
        if ($slot -notin 'shop','second','third' -or -not (Test-Address $address)) { throw 'Invalid receiver or monitor.' }
        $config = @{url=$address;token=$keys.$slot}
        if ($counts) { $config.aircraft_path='/run/readsb/aircraft.json' }
        $payload = [Convert]::ToBase64String([IO.File]::ReadAllBytes((Join-Path $app 'sender.py')))
        $prefix = 'CONFIG = ' + ($config | ConvertTo-Json -Compress) + [Environment]::NewLine + "SENDER = __import__('base64').b64decode('$payload')"
    }
    $installer = [Convert]::ToBase64String([IO.File]::ReadAllBytes((Join-Path $app 'install_pi.py')))
    return $prefix + [Environment]::NewLine + "exec(compile(__import__('base64').b64decode('$installer'), 'install_pi.py', 'exec'))"
}
function Invoke-Receiver {
    $address = ''
    $slot = 'remove'
    $counts = $false
    if ($mode -eq 'pair') {
        $address = Get-Address
        Test-Monitor $address
        Write-Host 'Pair only a receiver you administer. Use a different slot for each device.'
        $selection = Read-Host '1 Shop-Pi, 2 Receiver-2, 3 Receiver-3. Press Enter for 1'
        switch ($selection) {
            '' { $slot = 'shop' }
            '1' { $slot = 'shop' }
            '2' { $slot = 'second' }
            '3' { $slot = 'third' }
            default { throw 'Choose 1, 2 or 3.' }
        }
        $counts = (Read-Host 'Include readsb health and aircraft count with latency? [y/N]') -eq 'y'
        Write-Host 'This installs a separate outbound service at boot. It sends one check-in at the interval the monitor assigns.'
        Write-Host 'Cloudflare sees the connecting IP. No raw messages or receiver coordinates are sent.'
    } else {
        Write-Host 'This removes only the ADS-B 4.5 heartbeat service from the selected receiver.'
    }
    $target = (Read-Host 'SSH destination, for example pi@192.168.1.100').Trim()
    if ($target -cnotmatch '^[a-zA-Z_][a-zA-Z0-9_.-]{0,39}@[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}$') { throw 'Use username@hostname or username@IPv4.' }
    $port = (Read-Host 'SSH port [22]').Trim()
    if (-not $port) { $port = '22' }
    if ($port -notmatch '^[0-9]{1,5}$' -or [int]$port -lt 1 -or [int]$port -gt 65535) { throw 'Invalid SSH port.' }
    if ((Read-Host "Type YES to $mode on $target port $port") -ne 'YES') { Write-Host 'Cancelled.'; return }
    $scriptText = Get-PairingScript $address $slot $counts
    $ssh = Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe'
    $scriptText | & $ssh -T -o ServerAliveInterval=20 -p $port $target 'sudo -n /usr/bin/python3 -I -B -u -'
    if ($LASTEXITCODE -ne 0) { throw 'Receiver step failed. Check SSH access, systemd and non-interactive sudo.' }
}
if ($mode -eq 'setup') {
    Write-Host 'Uses portable Node.js and Cloudflare Wrangler under your Windows account.'
    Write-Host 'Creates or updates one Worker, one D1 database and a one-minute schedule on your selected account.'
    Write-Host 'Stay on Workers Free. This step does not change the Pi, router or DuckDNS.'
    if ((Read-Host 'Continue with Cloudflare setup? [y/N]') -ne 'y') { Write-Host 'Cancelled.'; return }
}
[void][IO.Directory]::CreateDirectory($app)
Push-Location -LiteralPath $app
try {
    if ($mode -in 'setup','pair','remove','check','trial') { Expand-Payload }
    if ($mode -ne 'remove') {
        $keys = Open-Identity
        $name = 'adsb-monitor-' + $keys.tag.Substring(0,12)
    }
    if ($mode -eq 'upgrade') {
        $existing = Get-Address
        $current = Invoke-RestMethod -Uri "$existing/healthz" -TimeoutSec 15 -MaximumRedirection 0
        if ($current.installation -cne $keys.tag -or $current.version -notin '4.5-cf2','4.5-cf3') {
            throw 'Worker identity mismatch. Nothing deployed.'
        }
        $saved = Join-Path $app 'wrangler.json'
        if (-not (Test-Path -LiteralPath $saved)) { throw 'Missing saved Worker config. Use the original Windows account.' }
        $previous = [IO.File]::ReadAllText($saved) | ConvertFrom-Json
        if ($previous.vars.INSTALL_TAG -cne $keys.tag -or $previous.vars.OWNER_SHA256 -cne (Get-Digest $keys.password) -or
            $previous.vars.SHOP_SHA256 -cne (Get-Digest $keys.shop) -or $previous.d1_databases[0].binding -ne 'DB' -or
            $previous.d1_databases[0].database_id -notmatch '^[0-9a-f-]{36}$') { throw 'Original Worker config or D1 ID is missing. Nothing deployed.' }
        $backup = Join-Path $base ('before-upgrade-' + [guid]::NewGuid().ToString('N'))
        Copy-Item -LiteralPath $app -Destination $backup -Recurse
        Expand-Payload
    }
    if ($mode -in 'setup','upgrade','check','trial') { Set-WorkerConfig }
    if ($mode -in 'check','trial') {
        $url = "https://$name.sample.workers.dev"
        $probe = Get-PairingScript $url 'shop' $true
        $parsed = [IO.File]::ReadAllText((Join-Path $app 'wrangler.json')) | ConvertFrom-Json
        if ((Open-Identity).password -cne $keys.password -or -not $probe.Contains($keys.shop) -or
            $parsed.vars.SYNC_SHA256 -cne (Get-Digest $keys.sync) -or (Open-Identity).sync -cne $keys.sync -or
            $parsed.vars.OWNER_SHA256 -cne (Get-Digest $keys.password) -or (Test-Address 'https://unrelated.example.org') -or
            $parsed.d1_databases[0].binding -ne 'DB') { throw 'Local self-test failed.' }
        if ($mode -eq 'trial') {
            Get-Tools
            & $node $cli deploy --config wrangler.json --dry-run
            if ($LASTEXITCODE -ne 0) { throw 'Wrangler dry run failed.' }
        }
        Write-Host 'PASS - Windows setup self-test. No Cloudflare account or receiver was changed.'
    } elseif ($mode -in 'setup','upgrade') { Start-Deploy }
    elseif ($mode -in 'verify','open') {
        $address = Get-Address
        Test-Monitor $address
        if ($mode -eq 'open') { Open-Monitor $address }
    } else { Invoke-Receiver }
} finally {
    Pop-Location
    if ($mode -in 'check','trial') { Remove-Item -LiteralPath $base -Recurse -Force }
}
