param([string]$Path)
$ErrorActionPreference = 'Stop'
$work = Join-Path $env:TEMP ('New User ' + [guid]::NewGuid())
$old = $env:USERPROFILE
try {
    [void][IO.Directory]::CreateDirectory($work)
    $env:USERPROFILE = $work
    $cmd = Join-Path $work 'ADS-B-Cloud-45.cmd'
    Copy-Item -LiteralPath $Path -Destination $cmd
    $result = & $cmd verify
    if ($LASTEXITCODE -ne 0 -or !($result -match 'PASS - Beta 4.5')) { throw 'CMD package check failed' }
    $env:ADSB45_FILE = $cmd
    $env:ADSB45_MODE = 'verify'
    $body = [IO.File]::ReadAllText($cmd) -split '(?m)^@@PS45@@\r?$',3
    . ([scriptblock]::Create($body[1]))
    $source = $body[1].Replace("Join-Path `$env:SystemRoot 'System32\OpenSSH\ssh.exe'", "'Write-FakeSsh'")
    $source = $source.Replace('if (!(Test-Path -LiteralPath $ssh) -or !(Test-Path -LiteralPath $gen))', 'if ($false)')
    if ($source.Contains('ssh.exe')) { throw 'Unable to isolate SSH.' }
    $script:seen = @()
    function Read-Host([string]$Prompt) {
        if ($Prompt.Contains('clipboard')) { return 'n' }
        if ($Prompt.Contains('IPv4')) { return '192.0.2.10' }
        if ($Prompt.Contains('INSTALL')) { return 'INSTALL' }
        throw "Unexpected prompt $Prompt"
    }
    function Write-FakeSsh {
        $script:seen += @($args -join '|')
        if (($args -join '|').Contains('mktemp')) {
            $sent = $input | Out-String
            if ([Convert]::FromBase64String($sent).Length -lt 2000) { throw 'Missing archive.' }
        }
        $global:LASTEXITCODE = 0
    }
    [void][IO.Directory]::CreateDirectory((Join-Path $work '.ssh'))
    Set-Content (Join-Path $work '.ssh\adsb-oracle') 'stand-in'
    Set-Content (Join-Path $work '.ssh\adsb-oracle.pub') 'ssh-rsa ZHVtbXk= adsb-oracle'
    . ([scriptblock]::Create($source))
    Invoke-CloudSetup 'key'
    Invoke-CloudSetup 'install'
    Invoke-CloudSetup 'status'
    if ($script:seen.Count -ne 3 -or !$script:seen[0].Contains('sha256sum -c -') -or
        !$script:seen[1].Contains('127.0.0.1:8745:127.0.0.1:8745') -or
        !$script:seen[2].Contains('app.pyz check')) { throw 'Launcher routing failed.' }
    Write-Host 'PASS - Windows menu, upload, tunnel and status with simulated SSH.'
} finally {
    $env:USERPROFILE = $old
    Remove-Item -LiteralPath $work -Recurse -Force
}
