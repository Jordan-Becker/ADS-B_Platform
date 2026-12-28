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
docs/component-licenses.md
tools/build.py
tools/region.py
image/contribute.py
image/relay_identity.py
image/relay-public.json
image/receiver/pins.sh
linux/adsb-beta4
linux/receiver.py
linux/web.py
linux/waiting.html
linux/waiting_data.py
linux/panel.html
linux/map.html
linux/decoder.py
linux/usb_setup.py
linux/reception.py
linux/feeders.py
docs/feeding.md
linux/simulate.py
linux/updater.py
linux/community.py
linux/updates.html
linux/local_radio.py
linux/shared.py
linux/startup.py
linux/stress.py
linux/stress.html
linux/wizard.py
linux/zone_menu.py
linux/zone_repair.py
linux/zone_names.txt
source/dashboard/collector.py
source/dashboard/insights_backend.py
source/dashboard/web/app.js
source/dashboard/web/airspace-hero.png
source/dashboard/web/airspace-jet.png
source/dashboard/web/airspace-jet.svg
source/dashboard/web/bento.css
source/dashboard/web/bento.js
source/dashboard/web/cards.css
source/dashboard/web/cards.js
source/dashboard/web/health.css
source/dashboard/web/health.js
source/dashboard/web/heat.css
source/dashboard/web/heat.js
source/dashboard/web/records.css
source/dashboard/web/records.js
source/dashboard/web/community.css
source/dashboard/web/community-land.js
source/dashboard/web/community.js
source/dashboard/web/shared.css
source/dashboard/web/shared.js
source/dashboard/web/spotter.css
source/dashboard/web/spotter.js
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
source/playback/web/trails.css
source/playback/web/trails.js
source/receiver/airplanes_status.py
source/receiver/feeders.py
source/receiver/reception_stats.py
source/recording/radio.py
source/recording/recorder.py
source/spotter/health.py
source/spotter/indexer.py
source/spotter/spotter.py
source/spotter/validation.py
source/system/lighttpd.conf
source/system/services/adsb-platform-events.service
source/system/services/adsb-platform-replay.service
source/system/services/adsb-platform.service
""".split()

LAUNCH = r"""@echo off
setlocal EnableExtensions DisableDelayedExpansion
if "%~1"=="" goto interactive
where.exe wsl.exe >nul 2>nul || goto missing
set "launcher=%~f0"
set "ADSB_TEST_DIR=%~dp0"
set "WSLENV=ADSB_TEST_DIR/p:%WSLENV%"
set "action="
set "batch="
set "prepare="
set "target=%~2"
if not defined target set "target=Ubuntu"
if /i "%~1"=="list" goto list
if /i "%~1"=="test" goto test
call :validate
if not "%errorlevel%"=="0" exit /b 2
if /i "%~1"=="both" goto compare
if /i "%~1"=="compare" goto compare
if not "%~3"=="" goto usage
if /i "%~1"=="deps" goto deps
if /i "%~1"=="update" goto updates
if /i "%~1"=="preview" goto preview
for %%G in (quick soak demo install stop status doctor remove) do if /i "%~1"=="%%G" set "action=%%G"
if /i "%~1"=="wizard" set "action=install"
if not defined action goto usage
call :run
if not "%errorlevel%"=="0" exit /b 1
if /i not "%~1"=="wizard" exit /b 0
goto wizard

:run
echo ADS-B Platform Beta 4.5 Test 4 - %action% in "%target%"
wsl.exe -d %target% --exec python3 -I -B -u -c "import sys,base64,hashlib; b=base64.b64decode(sys.stdin.buffer.read().split(b'@@BETA4@@')[-1]); hashlib.sha256(b).hexdigest()=='DIGEST' or sys.exit('Download incomplete.'); exec(compile(b,'beta4','exec'))" %action% %batch% < "%launcher%"
if not "%errorlevel%"=="0" (
  echo Run "%launcher%" list to check installed distributions. Linux needs Python 3.10 or newer.
  exit /b 1
)
exit /b 0

:wizard
wsl.exe -d %target% --exec python3 -I -B -c "import os,pathlib; p=str(pathlib.Path.home()/'.local/share/adsb-platform-beta4/current/linux/adsb-beta4'); os.execv(p,[p,'wizard'])"
exit /b %errorlevel%

:preview
call :precheck
if not "%errorlevel%"=="0" exit /b 1
set "action=preview"
call :run
if not "%errorlevel%"=="0" exit /b 1
echo PASS - Beta 4.5 Test 4 preview finished. The report is beside this file.
exit /b 0

:updates
wsl.exe -d %target% --exec python3 -I -B -c "import os,pathlib,sys; p=pathlib.Path.home()/'.local/share/adsb-platform-beta4/current/linux'; (p/'updater.py').is_file() or sys.exit('Install the receiver first. Preview runs do not replace your current version.'); os.execv(sys.executable,[sys.executable,'-I','-B','-u',str(p/'receiver.py'),'update'])"
exit /b %errorlevel%

:validate
rem WSL can read quotes in the distribution argument literally. Only pass simple names unquoted.
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command "if ($env:target -cmatch '\A[A-Za-z0-9][A-Za-z0-9_.-]*\z') { exit 0 } else { exit 2 }"
if "%errorlevel%"=="0" exit /b 0
echo Use a distribution name with letters, numbers, dots, underscores or hyphens.
exit /b 2

:test
if not "%~2"=="" goto usage
if not "%~3"=="" goto usage
set "prepare=1"
set "target=Ubuntu"
:compare
if not "%~4"=="" goto usage
set "first=%target%"
set "second=%~3"
if not defined second set "second=Debian"
set "target=%second%"
call :validate
if not "%errorlevel%"=="0" exit /b 2
set "target=%first%"
if /i "%first%"=="%second%" goto usage
set "action=quick"
set "batch=--batch"
echo Checking two WSL distributions. Each test runs for three minutes.
if /i "%~1"=="both" set "action=preview"
if /i "%~1"=="both" set "batch="
call :precheck
if not "%errorlevel%"=="0" exit /b 1
set "target=%second%"
if not defined prepare goto checksecond
call :reachable
if not "%errorlevel%"=="0" exit /b 1
wsl.exe -d %target% --exec python3 -I -B -c "import sqlite3,zlib,zoneinfo; zoneinfo.ZoneInfo('UTC')" >nul 2>&1
if "%errorlevel%"=="0" goto checksecond
echo Debian needs test libraries. Checking the distribution before installing packages.
call :installlibs
if not "%errorlevel%"=="0" goto depfailed
:checksecond
call :precheck
if not "%errorlevel%"=="0" exit /b 1
set "target=%first%"
set "one=FAIL"
set "two=FAIL"
call :run
if "%errorlevel%"=="0" set "one=PASS"
set "target=%second%"
call :run
if "%errorlevel%"=="0" set "two=PASS"
echo.
echo "%first%" - %one%
echo "%second%" - %two%
if not "%one%-%two%"=="PASS-PASS" exit /b 1
echo PASS - both receiver tests finished. Review each JSON report for skipped service checks.
exit /b 0

:reachable
echo Checking "%target%" ...
wsl.exe -d %target% --exec id -u >nul
if "%errorlevel%"=="0" exit /b 0
echo WSL could not start this distribution. Check the names below.
wsl.exe --list --verbose
exit /b 1

:precheck
call :reachable
if not "%errorlevel%"=="0" exit /b 1
call :pythoncheck
if "%errorlevel%"=="0" exit /b 0
echo Check the regular Linux account and Python installation in "%target%".
echo If Debian or Ubuntu needs packages, run "%launcher%" deps "%target%"
exit /b 1

:pythoncheck
wsl.exe -d %target% --exec python3 -I -B -c "import sys,os,sqlite3,zlib,zoneinfo; zoneinfo.ZoneInfo('UTC'); sys.version_info>=(3,10) and os.geteuid()!=0 or sys.exit('Use Python 3.10+ as a regular Linux user.'); os.path.isdir(os.getenv('ADSB_TEST_DIR','')) or sys.exit('Cannot open the report folder in WSL.')"
exit /b %errorlevel%

:deps
if "%~2"=="" goto usage
call :reachable
if not "%errorlevel%"=="0" exit /b 1
call :installlibs
if not "%errorlevel%"=="0" goto depfailed
exit /b 0

:installlibs
wsl.exe -d %target% --exec sh -c ". /etc/os-release && case $ID in debian|ubuntu) exit 0;; *) exit 1;; esac"
if not "%errorlevel%"=="0" (
  echo Package setup requires Debian or Ubuntu.
  exit /b 1
)
echo Installing Python and test libraries in "%target%" with apt-get. No receiver drivers.
wsl.exe -d %target% -u root --exec apt-get update
if not "%errorlevel%"=="0" exit /b 1
wsl.exe -d %target% -u root --exec env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3 tzdata zlib1g libzstd1
exit /b %errorlevel%

:depfailed
echo Package setup failed. No tests started.
exit /b 1

:list
wsl.exe --list --verbose
echo Use the installed name exactly. To see additional distributions, run wsl --list --online
exit /b 0
:missing
echo Install WSL 2 first.
exit /b 1
:usage
echo Use preview Ubuntu or both for a temporary offline test. Use update Ubuntu for the installed app.
echo Use quick, soak, demo, status, stop, doctor, wizard, install, remove or deps followed by a distribution name.
echo Use test to prepare Debian and compare Ubuntu with Debian.
echo Use list, or compare with two installed distribution names. Default pair is Ubuntu and Debian.
exit /b 2
:interactive
@@WINDOWS_SETUP@@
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
            entry = zipfile.ZipInfo(name, (2026, 12, 19, 0, 0, 0))
            entry.external_attr = 0o100600 << 16
            z.writestr(entry, raw, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return output.getvalue()


def windows_setup():
    # Use the same PowerShell functions for the public source ZIP and
    # single-file package. The package reads its own data, never a sibling file.
    base = (ROOT / 'Setup-Windows.cmd').read_text('ascii')
    base = base.replace(r'%~dp0linux\install.py', '%~f0')
    start = base.index('$src = ')
    end = base.index('; & ([scriptblock]',start)
    read = r"""$src = ([IO.File]::ReadAllText($env:ADSB_SETUP_FILE) -split '(?m)^@@PS@@\r?$',3)[1]"""
    base = base[:start] + read + base[end:]
    usb, setup = ((ROOT / 'linux' / name).read_text('ascii')
                  for name in ('windows_usb.ps1','windows_setup.ps1'))
    # Python runs with the user's own stdin so sudo and wizard prompts work.
    entry = """    $entry = "import sys,os,base64,hashlib; p=os.getenv('ADSB_SETUP_FILE'); p and os.path.isfile(p) or sys.exit('Extract the installer onto a local Windows drive first.'); b=base64.b64decode(open(p,'rb').read().rsplit(b'@@BETA4@@',1)[-1]); hashlib.sha256(b).hexdigest()=='DIGEST' or sys.exit('Download incomplete.'); exec(compile(b,'beta4','exec'))" """
    lines = [entry if line.startswith('    $entry = ') else line for line in setup.splitlines()]
    assert lines.count(entry) == 1
    return '\n'.join((base,'@@PS@@',usb,*lines,'@@PS@@'))


def package(folder, offline=None):
    folder.mkdir(parents=True, exist_ok=True)
    archive = bundle(offline)
    stub = (ROOT / 'linux/install.py').read_bytes()
    py = stub.replace(b'PAYLOAD = None', b'PAYLOAD = ' + repr(base64.b64encode(archive)).encode())
    py = py.replace(b'DIGEST = None', b'DIGEST = ' + repr(hashlib.sha256(archive).hexdigest()).encode())
    compile(py, 'ADS-B-Beta4.py', 'exec')
    launch = LAUNCH.replace('@@WINDOWS_SETUP@@', windows_setup())
    cmd = launch.replace('DIGEST', hashlib.sha256(py).hexdigest()).encode() + base64.encodebytes(py)
    sums = []
    for ext, data in [('py', py), ('cmd', cmd.replace(b'\n', b'\r\n'))]:
        file = folder / ('ADS-B-Beta4.' + ext)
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
