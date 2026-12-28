"""Build a self-contained source payload for Windows PowerShell 5.1."""
import base64
import gzip
import json
import pathlib
import subprocess
import sys
import textwrap

root = pathlib.Path(__file__).resolve().parent
subprocess.run(['node', 'build.mjs'], cwd=root, check=True)
files = {n:base64.b64encode((root/n).read_bytes()).decode('ascii')
         for n in ('worker.mjs','assets.mjs','history.mjs','fleet.mjs','sender.py','install_pi.py')}
encoded = base64.b64encode(gzip.compress(json.dumps(files).encode(),mtime=0)).decode()
body = (root/'setup.ps1').read_text(encoding='ascii')
header = r'''@echo off
setlocal DisableDelayedExpansion
set "ADSB45_SELF=%~f0"
set "ADSB45_MODE=%~1"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -Command "$ErrorActionPreference='Stop'; try { $parts=[IO.File]::ReadAllText($env:ADSB45_SELF) -split '(?m)^@@ADSB45@@\r?$',3; if ($parts.Count -ne 3) { throw 'Incomplete file. Download the launcher again.' }; & ([scriptblock]::Create($parts[1])) } catch { Write-Host ('Setup stopped. ' + $_.Exception.Message) -ForegroundColor Yellow; exit 1 }"
exit /b %errorlevel%
@@ADSB45@@
'''
out = pathlib.Path(sys.argv[1] if len(sys.argv)>1 else 'ADS-B-Cloudflare-45.cmd')
kit = header + body + '\n@@ADSB45@@\n' + '\n'.join(textwrap.wrap(encoded,96))+'\n'
out.write_bytes(kit.replace('\n','\r\n').encode('ascii'))
assert json.loads(gzip.decompress(base64.b64decode(out.read_bytes().split(b'\r\n@@ADSB45@@\r\n')[2]))) == files
print('Packaged',out.name,out.stat().st_size,'bytes')
