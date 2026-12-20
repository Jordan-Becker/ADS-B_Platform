"""Exercise the packaged launcher with the included CPU-specific offline decoder."""
import argparse
import json
import os
import platform
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import PY, get, await_ready, halt, check_dashboard


def verify(folder, seconds, require_service):
    launcher = folder / 'ADS-B-Beta4.cmd'
    src = launcher.read_bytes()
    assert b'if "%~1"=="" set "action=soak"' in src
    command = src.split(b' -c "')[1].split(b'"')[0].decode()
    wizard_command = src.split(b' -c "')[2].split(b'"')[0].decode()
    base = Path.home() / '.local/share/adsb-platform-beta4'
    runtime = base / 'runtime'
    out = Path.home() / 'New User' / 'Downloads'
    out.mkdir(parents=True)
    os.environ['ADSB_TEST_DIR'] = str(out)
    osinfo = platform.freedesktop_os_release()
    system = '-'.join(re.sub(r'[^a-zA-Z0-9.-]', '_', osinfo.get(k,'unknown'))[:32] for k in ('ID','VERSION_ID'))
    original = out / f'ADS-B-Beta4-2-{system}-check.json'
    original.write_text('existing file')
    args = PY + ['-c', command, 'soak', '--duration', str(seconds)]
    with launcher.open('rb') as stream:
        process = subprocess.Popen(args, stdin=stream)
    try:
        await_ready(process, runtime.exists, 65)
        url = json.loads(runtime.read_text())['url']
        assert b'Beta 4' in get(url, '/dashboard/')
        assert b'localhost' not in get(url, '/beta4/report.json')
        info = json.loads(get(url, '/beta4/status.json'))
        assert not info['passed'] and not info['sharing']
        assert info['mode'] == 'stress' and info['processes']['decoder']
        assert 'sender' not in info['processes']
        rows = json.loads(get(url, '/tar1090/data/aircraft.json'))['aircraft']
        assert len(rows) == 500 and any(r['hex'] == 'abc123' for r in rows)
        path = original.with_name(original.stem + '-1.json')
        def completed():
            try:
                return bool(json.loads(path.read_bytes()).get('test'))
            except (OSError, ValueError):
                return False
        await_ready(process, completed, seconds + 55)
        raw = get(url, '/beta4/report.json')
        report = json.loads(raw)
        print(json.dumps(report, indent=2), flush=True)
        assert json.loads(path.read_bytes()) == report
        assert original.read_text() == 'existing file'
        assert not any(x in raw for x in (b'127.0.0.1', b'TEST124', b'abc123', b'/home/', b'/tmp/', b'"lat"', b'"lon"'))
        check_dashboard(url, report, 500)
        t = report['test']
        assert t['sample_decode'] and t['physical_usb'] == 'untested' and t['usb_practice']
        assert t['two_clients'] and t['feeder_setup']
        assert not (base / 'feeder-plan.json').exists()
        assert t['wizard'] and t['restarts'] == 1 and t['recovery_s'] <= 18
        assert t['stage'] == 'complete' and t['elapsed_s'] >= seconds
        assert t['service']['status'] in (('passed',) if require_service else ('passed','skipped'))
        assert t['received'] == report['recorded_messages'] >= seconds * 1800
        assert t['drops'] == 0 and len(t['memory_log']) >= 2
        assert report['passed'] and all(report['checks'].values())
        assert not (base / 'station.json').exists() and not (base / 'share-enabled').exists()
        subprocess.run([*PY, '-c', command, 'stop'], input=src, check=True)
        assert process.wait(timeout=25) == 0
    finally:
        halt(process)
    # Check the separate interactive setup path and decline all installation changes.
    p = subprocess.run([*PY, '-c', wizard_command], input=b'\n', capture_output=True, check=True)
    assert b'Linux receiver setup' in p.stdout
    assert not (base / 'station.json').exists()
    assert not (Path.home() / '.config/systemd/user/adsb-platform-beta4.service').exists()
    print('PASS - packaged offline decoding, restart, recorder, memory, report and wizard.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--seconds', type=int, default=100)
    parser.add_argument('--require-service', action='store_true')
    args = parser.parse_args()
    if not __debug__:
        sys.exit('Do not disable assertions.')
    with tempfile.TemporaryDirectory(prefix='rc 1 ') as home:
        os.environ['HOME'] = home
        verify(args.folder.resolve(), args.seconds, args.require_service)
