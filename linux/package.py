"""Build the self-contained Python installer and its Windows WSL launcher."""
import argparse
import base64
import hashlib
import io
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
# Explicit public sources only. Never recurse over a machine's live station or build output.
FILES = """
LICENSE
tools/build.py
tools/region.py
image/contribute.py
image/relay_identity.py
image/relay-public.json
image/receiver/pins.sh
linux/adsb-beta4
linux/receiver.py
linux/web.py
linux/panel.html
linux/map.html
linux/decoder.py
linux/simulate.py
linux/sender.py
linux/startup.py
linux/stress.py
linux/stress.html
linux/wizard.py
source/dashboard/collector.py
source/dashboard/insights_backend.py
source/dashboard/web/app.js
source/dashboard/web/cooling.css
source/dashboard/web/cooling.js
source/dashboard/web/export.js
source/dashboard/web/index.html
source/dashboard/web/links.js
source/dashboard/web/plots.css
source/dashboard/web/plots.js
source/dashboard/web/site-classic.css
source/dashboard/web/style.css
source/events/event_core.py
source/events/event_track.py
source/events/observer.py
source/events/web/aircraft-events.css
source/events/web/aircraft-events.js
source/events/web/event-samples.css
source/events/web/event-samples.js
source/playback/offline-report.html
source/playback/web/aircraft-metadata.js
source/playback/web/flight-download-worker.js
source/playback/web/flight-download.css
source/playback/web/flight-download.js
source/playback/web/plane-icons.js
source/playback/web/radio-view.js
source/playback/web/replay.css
source/playback/web/replay.js
source/receiver/airplanes_status.py
source/receiver/feeders.py
source/receiver/reception_stats.py
source/recording/radio.py
source/recording/recorder.py
source/system/lighttpd.conf
source/system/services/adsb-platform-events.service
source/system/services/adsb-platform-replay.service
source/system/services/adsb-platform.service
""".split()

LAUNCH = r"""@echo off
setlocal EnableExtensions DisableDelayedExpansion
where.exe wsl.exe >nul 2>nul || exit /b 1
set "action=invalid"
set "ADSB_TEST_DIR=%~dp0"
set "WSLENV=ADSB_TEST_DIR/p:%WSLENV%"
if "%~1"=="" set "action=soak"
if /i "%~1"=="quick" set "action=quick"
if /i "%~1"=="soak" set "action=soak"
if /i "%~1"=="demo" set "action=demo"
if /i "%~1"=="wizard" set "action=install"
if /i "%~1"=="stop" set "action=stop"
if /i "%~1"=="status" set "action=status"
if /i "%~1"=="doctor" set "action=doctor"
if /i "%~1"=="install" set "action=install"
if /i "%~1"=="remove" set "action=remove"
if "%action%"=="invalid" (
  echo Use soak, quick, demo, status, stop, wizard, doctor, install or remove.
  exit /b 2
)
echo ADS-B Platform Beta 4 Test 2 in Ubuntu WSL - %action%
wsl.exe -d Ubuntu --exec python3 -I -B -u -c "import sys,base64,hashlib; b=base64.b64decode(sys.stdin.buffer.read().split(b'@@BETA4@@')[-1]); hashlib.sha256(b).hexdigest()=='DIGEST' or sys.exit('Download incomplete.'); exec(compile(b,'beta4','exec'))" %action% < "%~f0"
if errorlevel 1 exit /b 1
if /i "%~1"=="wizard" (
  wsl.exe -d Ubuntu --exec python3 -I -B -c "import os,pathlib; p=str(pathlib.Path.home()/'.local/share/adsb-platform-beta4/current/linux/adsb-beta4'); os.execv(p,[p,'wizard'])"
  if errorlevel 1 exit /b 1
)
exit /b 0
@@BETA4@@
"""


def bundle(offline=None):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as z:
        files = {name: ROOT / name for name in FILES}
        if offline:
            for item in ('readsb', 'source.tar.gz', 'BUILD.txt', 'LICENSE', 'COPYING'):
                files['linux/offline/' + item] = offline / item
        for name, source in sorted(files.items()):
            if source.is_symlink() or not source.resolve().is_relative_to(
                    offline.resolve() if name.startswith('linux/offline/') else ROOT):
                raise ValueError('Invalid source: ' + name)
            raw = source.read_bytes()
            if name.endswith('.py'):
                compile(raw, name, 'exec')
            entry = zipfile.ZipInfo(name, (2026, 12, 17, 0, 0, 0))
            entry.external_attr = 0o100600 << 16
            z.writestr(entry, raw, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return output.getvalue()


def package(folder, offline=None):
    folder.mkdir(parents=True, exist_ok=True)
    archive = bundle(offline)
    stub = (ROOT / 'linux/install.py').read_bytes()
    py = stub.replace(b'PAYLOAD = None', b'PAYLOAD = ' + repr(base64.b64encode(archive)).encode())
    py = py.replace(b'DIGEST = None', b'DIGEST = ' + repr(hashlib.sha256(archive).hexdigest()).encode())
    compile(py, 'ADS-B-Beta4-Test2.py', 'exec')
    launch = LAUNCH if offline else LAUNCH.replace('if "%~1"=="" set "action=soak"', 'if "%~1"=="" set "action=demo"')
    cmd = launch.replace('DIGEST', hashlib.sha256(py).hexdigest()).encode() + base64.encodebytes(py)
    sums = []
    for ext, data in [('py', py), ('cmd', cmd.replace(b'\n', b'\r\n'))]:
        file = folder / ('ADS-B-Beta4-Test2.' + ext)
        file.write_bytes(data)
        sums.append(hashlib.sha256(data).hexdigest() + '  ' + file.name)
    (folder / 'SHA256SUMS').write_text('\n'.join(sums) + '\n')
    print(*sums, sep='\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--offline', type=Path, help='Verified decoder and corresponding source directory')
    args = parser.parse_args()
    package(args.folder, args.offline)
