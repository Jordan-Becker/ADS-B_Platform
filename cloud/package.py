"""Build a Windows wrapper with a self-contained, reproducible Python zipapp."""
import base64
import hashlib
import io
from pathlib import Path
import sys
import zipfile

HERE = Path(__file__).resolve().parent
FILES = ('__main__.py','app.py','installer.py','history.py','web/index.html','web/app.js','web/style.css')
CMD = r'''@echo off
setlocal DisableDelayedExpansion
set "ADSB45_FILE=%~f0"
set "ADSB45_MODE=%~1"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -Command "$ErrorActionPreference='Stop'; $src = [IO.File]::ReadAllText($env:ADSB45_FILE) -split '(?m)^@@PS45@@\r?$',3; & ([scriptblock]::Create($src[1]))"
set "exitcode=%errorlevel%"
if "%~1"=="" pause
exit /b %exitcode%
@@PS45@@
'''


def package(out):
    out.mkdir(parents=True,exist_ok=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf,'w') as z:
        for name in FILES:
            data = (HERE/name).read_bytes()
            if name.endswith('.py'):
                compile(data,name,'exec')
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            z.writestr(info,data,compress_type=zipfile.ZIP_DEFLATED)
    data = buf.getvalue()
    tag = hashlib.sha256(data).hexdigest()
    (out/'app.pyz').write_bytes(data)
    ps = (HERE/'launch.ps1').read_text('ascii').replace('@@SHA@@',tag)
    cmd = (CMD + ps + '\n@@PS45@@\n@@APP45@@\n').encode('ascii') + base64.encodebytes(data)
    (out/'ADS-B-Cloud-45.cmd').write_bytes(cmd.replace(b'\n',b'\r\n'))


if __name__=='__main__':
    package(Path(sys.argv[1]))
