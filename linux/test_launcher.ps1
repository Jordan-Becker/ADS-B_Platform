# Exercise the generated CMD in Windows PowerShell without starting a Linux VM.
param([Parameter(Mandatory = $true)][string]$Dist, [switch]$Offline)
$ErrorActionPreference = 'Stop'
$launcher = 'ADS-B-Beta4.cmd'
$work = Join-Path ([IO.Path]::GetTempPath()) ('ADS-B New User ' + [guid]::NewGuid())
$log = Join-Path $work 'calls.txt'

. "$PSScriptRoot/windows_setup.ps1"
$zoneCases = @(
    @('America/Indianapolis','US Eastern Standard Time','America/Indiana/Indianapolis'),
    @('','US Eastern Standard Time','America/Indiana/Indianapolis'),
    @('','Eastern Standard Time','America/New_York'),
    @('','US Mountain Standard Time','America/Phoenix'),
    @('Asia/Katmandu','Nepal Standard Time','Asia/Kathmandu'),
    @('Australia/Lord_Howe','Unknown','Australia/Lord_Howe'),
    @('Etc/UTC','UTC','UTC'),
    @('','UTC','UTC'),
    @('Etc/../../etc/passwd','Unknown',$null),
    @('No/Such:VAR/p','Unknown',$null),
    @('','Unknown',$null)
)
foreach ($case in $zoneCases) {
    if ((Resolve-ReceiverTimeZone $case[0] $case[1]) -cne $case[2]) {
        throw "Incorrect Windows zone conversion for $($case[0]) and $($case[1])."
    }
}
$script:windowsZone = Get-ReceiverTimeZone
if (!$script:windowsZone) { throw 'Windows runner time zone was not detected.' }

function Test-Route([string]$Options, [string]$Calls, [int]$Exit = 0, [string]$Fail = '') {
    [IO.File]::WriteAllText($log, '')
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = "$env:SystemRoot\System32\cmd.exe"
    $start.Arguments = "/d /q /c .\$launcher $Options"
    $start.WorkingDirectory = $work
    $start.UseShellExecute = $false
    # Resolve only the local test executable and where.exe, even on real WSL hosts.
    $start.EnvironmentVariables['PATH'] = $work
    $start.EnvironmentVariables['WSLENV'] = 'KEEP_ME'
    $start.EnvironmentVariables['ADSB_WINDOWS_TZ'] = 'Ignore/Inherited'
    $start.EnvironmentVariables['EXPECTED_SETUP_ZONE'] = $script:windowsZone
    $start.EnvironmentVariables['FAIL_CALL'] = $Fail
    $start.RedirectStandardInput = $true
    $start.RedirectStandardOutput = $true
    $proc = [Diagnostics.Process]::Start($start)
    try {
        if (!$Options -and $script:responses) { $proc.StandardInput.WriteLine($script:responses) }
        $proc.StandardInput.Close()
        $output = $proc.StandardOutput.ReadToEndAsync()
        if (-not $proc.WaitForExit(30000)) {
            $proc.Kill()
            throw "Launcher timed out on '$Options'"
        }
        $actual = [IO.File]::ReadAllLines($log) -join ','
        if ($actual -cne $Calls -or $proc.ExitCode -ne $Exit) {
            throw "Failed '$Options' (exit $($proc.ExitCode)). Expected [$Calls], got [$actual]. $($output.Result)"
        }
    } finally { $proc.Dispose() }
}

[void][IO.Directory]::CreateDirectory($work)
try {
    Copy-Item -LiteralPath (Join-Path $Dist $launcher) -Destination $work
    Copy-Item -LiteralPath "$env:SystemRoot\System32\where.exe" -Destination $work
    $source = @'
using System;
using System.IO;

public static class WslStub {
    static string Route(string[] a) {
        if (String.Join(" ", a) == "--list --verbose") {
            Console.OutputEncoding = System.Text.Encoding.Unicode;
            Console.WriteLine("  NAME      STATE   VERSION");
            Console.WriteLine("* Ubuntu    Stopped   2");
            Console.WriteLine("  Legacy    Stopped   1");
            Console.WriteLine("  docker-desktop  Running  2");
            Console.WriteLine("  Debian    Stopped   2");
            return "list";
        }
        // Check raw spelling, since Windows argument parsing would strip literal quotes.
        if (a.Length < 2 || !Environment.CommandLine.Contains(" -d " + a[1] + " "))
            return "invalid raw distribution argument";
        string tail = String.Join(" ", a, 2, a.Length - 2);
        if (tail == "--exec true") return "first:" + a[1];
        if (tail == "--exec id -u") { Console.WriteLine("1000"); return "probe:" + a[1]; }
        if (tail.Contains("ADSB_SETUP_FILE") && tail.Contains("wizard")) {
            string setup = Environment.GetEnvironmentVariable("ADSB_SETUP_FILE");
            string bridge = Environment.GetEnvironmentVariable("WSLENV");
            if (!File.Exists(setup) || !bridge.Contains("ADSB_SETUP_FILE/p") || !bridge.Contains("ADSB_WIN_BROWSER/p") || !bridge.Contains("KEEP_ME"))
                return "wrong setup env";
            if (!bridge.Contains("ADSB_WINDOWS_TZ/u:") || Environment.GetEnvironmentVariable("ADSB_WINDOWS_TZ") != Environment.GetEnvironmentVariable("EXPECTED_SETUP_ZONE"))
                return "wrong Windows time zone";
            if (setup.EndsWith("install.py") != tail.Contains("runpy")) return "wrong installer";
            return String.Join(" ", a, 9, a.Length - 9) + ":" + a[1];
        }
        if (tail.Contains("zoneinfo") && tail.Contains("sys.exit(int(")) {
            if (tail.Contains("ZoneInfo(")) return "premature zone check";
            return "libraries:" + a[1];
        }
        if (tail.Contains("pathlib,platform,sys")) { Console.WriteLine("2838"); return "stick:" + a[1]; }
        if (tail.StartsWith("--exec sh -c . /etc/os-release")) return "os:" + a[1];
        if (tail == "-u root --exec apt-get update") return "update:" + a[1];
        if (tail == "-u root --exec env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3 tzdata zlib1g libzstd1") return "deps:" + a[1];
        if (a.Length < 8 || a[0] != "-d" || String.Join(" ", a, 2, 4) != "--exec python3 -I -B")
            return "unexpected command";
        string dir = Directory.GetCurrentDirectory() + @"\";
        if (!String.Equals(Environment.GetEnvironmentVariable("ADSB_TEST_DIR"), dir, StringComparison.OrdinalIgnoreCase)
            || Environment.GetEnvironmentVariable("WSLENV") != "ADSB_TEST_DIR/p:KEEP_ME")
            return "bad report environment";
        if (a.Length == 8 && a[6] == "-c") {
            if (a[7].StartsWith("import sqlite3")) return "libs:" + a[1];
            if (a[7].Contains("sqlite3")) return "check:" + a[1];
            if (a[7].Contains("updater.py")) return "updater:" + a[1];
            if (a[7].Contains("wizard")) return "wizard:" + a[1];
        }
        if (a.Length < 10 || a[6] != "-u" || a[7] != "-c" || !a[8].Contains("@@BETA4@@"))
            return "unexpected bootstrap";
        using (var input = new MemoryStream()) {
            Console.OpenStandardInput().CopyTo(input);
            byte[] expected = File.ReadAllBytes("ADS-B-Beta4.cmd");
            byte[] got = input.ToArray();
            if (got.Length != expected.Length) return "missing or truncated launcher on stdin";
            for (int i = 0; i < expected.Length; i++)
                if (got[i] != expected[i]) return "wrong bytes on stdin";
        }
        return String.Join(" ", a, 9, a.Length - 9) + ":" + a[1];
    }
    public static int Main(string[] args) {
        string call = Route(args);
        File.AppendAllText("calls.txt", call + Environment.NewLine);
        return Array.IndexOf((Environment.GetEnvironmentVariable("FAIL_CALL") ?? "").Split(','), call) >= 0 ? 7 : 0;
    }
}
'@
    # Use Windows PowerShell's .NET Framework compiler without loading or locking the EXE.
    $compiler = Join-Path ([Runtime.InteropServices.RuntimeEnvironment]::GetRuntimeDirectory()) 'csc.exe'
    [IO.File]::WriteAllText("$work\stub.cs", $source)
    & $compiler /nologo /target:exe "/out:$work\wsl.exe" "$work\stub.cs"
    if ($LASTEXITCODE -ne 0) { throw 'Could not compile WSL stub' }
    $pre = 'probe:Ubuntu,check:Ubuntu,probe:Debian'
    $runs = 'quick --batch:Ubuntu,quick --batch:Debian'
    $pair = "$pre,check:Debian,$runs"
    $libs = "$pre,libs:Debian"
    $install = 'os:Debian,update:Debian,deps:Debian'
    # Exercise both double-click routes. Redirect only the WSL executable
    # in the test copy so no installed distributions or hardware are used.
    $saved = $launcher
    $folder = Join-Path $work 'linux'
    [void][IO.Directory]::CreateDirectory($folder)
    Copy-Item -LiteralPath "$PSScriptRoot/../Setup-Windows.cmd" -Destination $work
    foreach ($file in @('install.py','windows_usb.ps1','windows_setup.ps1')) {
        Copy-Item -LiteralPath "$PSScriptRoot/$file" -Destination $folder
    }
    foreach ($file in @("$work\$launcher","$folder\windows_setup.ps1")) {
        $body = [IO.File]::ReadAllText($file)
        $from = "Join-Path `$env:SystemRoot 'System32\wsl.exe'"
        if (!$body.Contains($from)) { throw 'Cannot isolate Windows setup from real WSL.' }
        $body = $body.Replace($from, "Join-Path `$env:ADSB_SETUP_ROOT 'wsl.exe'")
        [IO.File]::WriteAllText($file, $body, [Text.Encoding]::ASCII)
    }
    foreach ($launcher in @($saved,'Setup-Windows.cmd')) {
        $script:responses = 'q'
        Test-Route '' 'list'
        $script:responses = "2`r`n3"
        $ready = 'list,first:Debian,probe:Debian,libraries:Debian'
        Test-Route '' "$ready,wizard --source prepare:Debian"
        $script:responses = "2`r`n2"
        Test-Route '' "$ready,wizard --source 2:Debian"
        $script:responses = "2`r`n1"
        Test-Route '' "$ready,stick:Debian,wizard --source 1:Debian"
        $script:responses = "2`r`n3`r`ny"
        Test-Route '' "$ready,$install,libraries:Debian" 1 'libraries:Debian'
        $script:responses = "2`r`n3`r`nn"
        Test-Route '' "$ready,os:Debian" 1 'libraries:Debian'
    }
    $launcher = $saved
    $script:responses = ''
    & "$PSScriptRoot/test_windows_usb.ps1"
    Test-Route 'list' 'list'
    Test-Route 'preview' 'probe:Ubuntu,check:Ubuntu,preview:Ubuntu'
    Test-Route 'preview Debian' 'probe:Debian,check:Debian,preview:Debian'
    Test-Route 'both' "$pre,check:Debian,preview:Ubuntu,preview:Debian"
    Test-Route 'update Debian' 'updater:Debian'
    Test-Route 'quick Debian' 'quick:Debian'
    Test-Route 'wizard Ubuntu-24.04' 'install:Ubuntu-24.04,wizard:Ubuntu-24.04'
    Test-Route 'compare' $pair
    Test-Route 'compare "Ubuntu-24.04" Debian' 'probe:Ubuntu-24.04,check:Ubuntu-24.04,probe:Debian,check:Debian,quick --batch:Ubuntu-24.04,quick --batch:Debian'
    Test-Route 'compare Ubuntu "My Debian"' '' 2
    Test-Route 'quick "bad&name"' '' 2
    Test-Route 'quick "-d"' '' 2
    Test-Route 'compare' 'probe:Ubuntu,check:Ubuntu' 1 'check:Ubuntu'
    Test-Route 'compare' "$pre,check:Debian" 1 'check:Debian'
    Test-Route 'compare' $pair 1 'quick --batch:Ubuntu'
    Test-Route 'compare' $pair 1 'quick --batch:Debian'
    Test-Route 'compare Debian debian' '' 2
    Test-Route 'deps Debian' "probe:Debian,$install"
    Test-Route 'test' "$pre,list" 1 'probe:Debian'
    Test-Route 'test' "$libs,probe:Debian,check:Debian,$runs"
    Test-Route 'test' "$libs,$install,probe:Debian,check:Debian,$runs" 0 'libs:Debian'
    Test-Route 'test' "$libs,os:Debian" 1 'libs:Debian,os:Debian'
    Test-Route 'test' "$libs,os:Debian,update:Debian" 1 'libs:Debian,update:Debian'
    Test-Route 'test' "$libs,$install" 1 'libs:Debian,deps:Debian'
    Test-Route 'test' "$libs,$install,probe:Debian,check:Debian" 1 'libs:Debian,check:Debian'
    Write-Host 'PASS - Windows time zone detection, WSL environment, CMD routing, stdin payload and failure handling.'
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force
}
