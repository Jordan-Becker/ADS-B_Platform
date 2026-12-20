# Exercise the generated CMD in Windows PowerShell without starting a Linux VM.
param([Parameter(Mandatory = $true)][string]$Dist)
$ErrorActionPreference = 'Stop'
$launcher = 'ADS-B-Beta4-RC1.cmd'
$work = Join-Path ([IO.Path]::GetTempPath()) ('ADS-B New User ' + [guid]::NewGuid())
$log = Join-Path $work 'calls.txt'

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
    $start.EnvironmentVariables['FAIL_CALL'] = $Fail
    $start.RedirectStandardInput = $true
    $start.RedirectStandardOutput = $true
    $proc = [Diagnostics.Process]::Start($start)
    try {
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
        if (String.Join(" ", a) == "--list --verbose") return "list";
        if (a.Length < 8 || a[0] != "-d" || String.Join(" ", a, 2, 4) != "--exec python3 -I -B")
            return "unexpected command";
        string dir = Directory.GetCurrentDirectory() + @"\";
        if (!String.Equals(Environment.GetEnvironmentVariable("ADSB_TEST_DIR"), dir, StringComparison.OrdinalIgnoreCase)
            || Environment.GetEnvironmentVariable("WSLENV") != "ADSB_TEST_DIR/p:KEEP_ME")
            return "bad report environment";
        if (a.Length == 8 && a[6] == "-c") {
            if (a[7].Contains("sqlite3")) return "check:" + a[1];
            if (a[7].Contains("wizard")) return "wizard:" + a[1];
        }
        if (a.Length < 10 || a[6] != "-u" || a[7] != "-c" || !a[8].Contains("@@BETA4@@"))
            return "unexpected bootstrap";
        using (var input = new MemoryStream()) {
            Console.OpenStandardInput().CopyTo(input);
            byte[] expected = File.ReadAllBytes("ADS-B-Beta4-RC1.cmd");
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
        return call == Environment.GetEnvironmentVariable("FAIL_CALL") ? 7 : 0;
    }
}
'@
    # Use Windows PowerShell's .NET Framework compiler without loading or locking the EXE.
    $compiler = Join-Path ([Runtime.InteropServices.RuntimeEnvironment]::GetRuntimeDirectory()) 'csc.exe'
    [IO.File]::WriteAllText("$work\stub.cs", $source)
    & $compiler /nologo /target:exe "/out:$work\wsl.exe" "$work\stub.cs"
    if ($LASTEXITCODE -ne 0) { throw 'Could not compile WSL stub' }
    $pair = 'check:Ubuntu,check:Debian,quick --batch:Ubuntu,quick --batch:Debian'
    Test-Route '' 'demo:Ubuntu'
    Test-Route 'list' 'list'
    Test-Route 'quick Debian' 'quick:Debian'
    Test-Route 'wizard Ubuntu-24.04' 'install:Ubuntu-24.04,wizard:Ubuntu-24.04'
    Test-Route 'compare' $pair
    Test-Route 'compare Ubuntu-24.04 "My Debian"' 'check:Ubuntu-24.04,check:My Debian,quick --batch:Ubuntu-24.04,quick --batch:My Debian'
    Test-Route 'compare' 'check:Ubuntu' 1 'check:Ubuntu'
    Test-Route 'compare' 'check:Ubuntu,check:Debian' 1 'check:Debian'
    Test-Route 'compare' $pair 1 'quick --batch:Ubuntu'
    Test-Route 'compare' $pair 1 'quick --batch:Debian'
    Test-Route 'compare Debian debian' '' 2
    Write-Host 'PASS - Windows CMD routing, stdin payload, report folder and failure handling.'
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force
}
