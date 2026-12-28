"""Test the packaged Ubuntu payload and Python installer in a disposable, isolated HOME."""
import argparse
import gzip
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import decoder
import simulate

PY = [sys.executable, '-I', '-B', '-u']


def await_ready(process, check, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f'Unexpected exit {process.returncode}')
        if check():
            return
        time.sleep(.5)
    raise TimeoutError('Receiver check timed out')


def halt(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(20)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def get(url, path, status=200, method='GET', **headers):
    port = urlsplit(url).port
    assert url == f'http://127.0.0.1:{port}/dashboard/'
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        conn.request(method, path, headers=headers)
        result = conn.getresponse()
        body = result.read()
        assert result.status == status, (method, path, result.status)
        if path == '/beta4/report.json':
            name = 'ADS-B-Beta4-check.json'
            assert name in result.getheader('Content-Disposition')
        return body
    finally:
        conn.close()


def check_dashboard(url, report, count):
    """Check the real, packaged reports, not only a running Python worker."""
    assert report['version'] == '0.1.0-beta.4.5-test4'
    assert report['processes']['spotter'] and report['checks']['Spotting and records']
    html = get(url, '/dashboard/')
    for asset in ('airspace-jet.svg', 'airspace-jet.png', 'spotter.js', 'trails.js',
                  'health.js', 'cards.js', 'heat.js', 'records.js', 'community-land.js', 'community.js', 'community.css'):
        assert asset.encode() in html and get(url, '/dashboard/' + asset), asset
    assert json.loads(get(url, '/tar1090/db/A.js'))['BC123']['t'] == 'B748'
    def read(name):
        return json.loads(get(url, '/dashboard/spotter-data/' + name + '.json'))
    community = json.loads(get(url,'/dashboard/community.json'))
    if report['mode']=='stress':
        assert community['state']=='test' and len(community['receivers'])==3
        assert community['localTrend']['id']==community['self']
        own = next(row for row in community['cloud']['receivers'] if row['id']==community['self'])
        assert own['uptime1']==own['uptime24']==100 and own['uptime7'] is None
        for window in ('1','24','168'):
            bins = community['localTrend']['windows'][window]['bins']
            assert sum(n for _, n in bins) > 0
        assert len({a['hex'] for r in community['receivers'] for a in r['rows']})==5
        assert all(report['test']['updater'].values()) and all(report['test']['community'].values())
        assert report['checks']['Local radio samples']
    else:
        assert community['state']=='off' and not community['receivers']
        assert 'localTrend' not in community and 'cloud' not in community
    shared = json.loads(get(url, '/dashboard/shared-data/recent.json'))
    assert shared['version'] == 1 and shared['state'] in ('listening', 'connected', 'offline')
    assert isinstance(shared['aircraft'], list) and bool(shared['aircraft']) == (shared['state'] == 'connected')
    if report['mode']=='demo':
        # A quiet interval between simulated frames can outlast the first HTTP request.
        for _ in range(15):
            if shared['aircraft']:
                break
            time.sleep(.2)
            shared = json.loads(get(url, '/dashboard/shared-data/recent.json'))
        assert shared['own'] and shared['state']=='connected'
        stamp, level, payload = shared['aircraft'][0]['rows'][0]
        assert stamp > 10**15 and 0 <= level <= 255 and len(bytes.fromhex(payload)) == 14
    status = read('status')
    assert status['segments'] > 0 and not status['issue']
    cards = read('cards')['rows']
    assert len(cards) == count
    assert any(row[:3] == ['abc123', 'B748', 'SIM-001'] for row in cards)
    assert read('heat')['rows']
    assert {'gains', 'feeders', 'daily'} <= read('health').keys()
    records = read('records')
    assert records['days'] and records['peaks']['day']['count'] >= count
    assert records['validation']['ready'] and records['validation']['segments'] > 0
    assert 'closest' in records['records']
    for path in ('spotter-data/observations.sqlite3', 'spotter-data/other.json',
                 'shared-data/credentials.json', 'shared-data/../station.json'):
        get(url, '/dashboard/' + path, 404)
    get(url, '/tar1090/db/other.js', 404)


def test_package(folder, base):
    program = folder / 'ADS-B-Beta4.py'
    windows = (folder / 'ADS-B-Beta4.cmd').read_bytes()
    command = windows.split(b' -c "')[1].split(b'"')[0].decode()
    assert b'\n' not in windows.replace(b'\r\n', b'')
    launcher = PY + ['-c', command]
    runtime = base / 'runtime'
    storage = base / 'data/demo'
    exe = base / 'current/linux/adsb-beta4'

    def call(*args, **options):
        return subprocess.check_output([*PY, program, *args], **options)

    def session():
        await_ready(process, runtime.exists, 35)
        return json.loads(runtime.read_text())['url']

    # Refuse to take ownership of an unrelated directory.
    base.mkdir(parents=True)
    assert subprocess.run([*PY, program, 'install'], capture_output=True).returncode != 0
    base.rmdir()
    call('install')
    call('install')
    assert exe.is_file() and os.access(exe, os.X_OK)
    assert base.stat().st_mode & 0o077 == 0
    assert len(list((base / 'releases').iterdir())) == 1
    assert 'hardware' in json.loads(call('doctor'))
    assert not (base / 'station.json').exists()

    with socket.socket() as reserved:
        try:
            reserved.bind(('127.0.0.1', 8764))
            reserved.listen()
        except OSError:
            pass
        # Execute exactly the Python command and stdin stream embedded by the Windows launcher.
        with (folder / 'ADS-B-Beta4.cmd').open('rb') as stream:
            process = subprocess.Popen(launcher + ['demo'], stdin=stream)
        try:
            url = session()
            assert urlsplit(url).port != 8764
            assert b'Simulated traffic' in get(url, '/dashboard/')
            assert b'TEST124' in get(url, '/tar1090/data/aircraft.json')
            assert b'<canvas' in get(url, '/tar1090/')
            get(url, '/dashboard/data/live.json')
            get(url, '/dashboard/../station.json', 404)
            get(url, '/dashboard/data/station.json', 404)
            get(url, '/dashboard/', 403, Host='elsewhere.invalid')
            get(url, '/beta4/stop', 403, 'POST', Origin='http://elsewhere.invalid', **{'X-ADSB-Lab':'stop'})
            assert subprocess.run([*PY, program, 'install'], capture_output=True).returncode != 0
            assert json.loads(call('status'))['mode'] == 'demo'

            def passed():
                return json.loads(get(url, '/beta4/status.json'))['passed']

            try:
                await_ready(process, passed, 100)
            finally:
                doc = get(url, '/beta4/report.json')
                print(doc.decode(), flush=True)
            report = json.loads(doc)
            assert b'127.0.0.1' not in doc and b'abc123' not in doc and b'TEST124' not in doc
            assert str(base).encode() not in doc and b'lat"' not in doc and b'lon"' not in doc
            assert report['aircraft'] == 8 and report['recorded_messages'] > 0
            assert not report['sharing'] and 'sender' not in report['processes']
            assert all(report['checks'].values())
            check_dashboard(url, report, 8)
            events = json.loads(get(url, '/dashboard/aircraft-events/index.json'))
            event = next(e for e in events['latest'] if e.get('flight') == 'TEST124')
            assert event['ended_ts'] > event['ts']
            get(url, '/dashboard/aircraft-events/tracks/' + str(event['id']) + '.json')
            archive = '/dashboard/replay-archive/'
            index = json.loads(get(url, archive + 'index.json'))
            day = archive + index['days'][0] + '/'
            segment = json.loads(get(url, day + 'index.json'))['segments'][0][2]
            frames = json.loads(gzip.decompress(get(url, day + segment)))['frames']
            assert frames
            assert b'TEST124' in gzip.decompress(get(url, day + segment.replace('.json', '.details.json')))
            radio_day = archive + index['radioDays'][0] + '/'
            radio_file = next(iter(json.loads(get(url, radio_day + 'index.json'))['radio']))
            radio = gzip.decompress(get(url, radio_day + radio_file))
            assert radio.startswith(b'SWRADIO1') and len(radio) >= 41 and (len(radio)-16) % 25 == 0
            get(url, '/beta4/stop', 204, 'POST', Origin=urlsplit(url)._replace(path='').geturl(),
                **{'X-ADSB-Lab':'stop'})
            assert process.wait(timeout=25) == 0
        finally:
            halt(process)

    assert not runtime.exists() and not (base / 'share-enabled').exists()
    saved = list((storage / 'archive').glob('*/*.radio.gz'))
    assert (storage / 'spotter/observations.sqlite3').is_file()
    assert saved
    process = subprocess.Popen([exe, 'demo', '--port', '0'])
    try:
        url = session()
        assert json.loads(call('status'))['aircraft'] == 8
        assert get(url, radio_day + radio_file)
        assert len(json.loads(get(url, '/dashboard/spotter-data/cards.json'))['rows']) == 8
        assert not json.loads(call('status'))['checks']['Simulated event']
        subprocess.run(launcher + ['stop'], input=windows, check=True)
        assert process.wait(timeout=25) == 0
    finally:
        halt(process)
    call('remove')
    assert not exe.exists() and all(f.exists() for f in saved)
    assert (storage / 'spotter/observations.sqlite3').is_file()
    print('PASS - startup, privacy, alerts, recording, playback, restart and removal.')


def test_native(folder, base):
    """Build pinned readsb for this CPU and decode simulated Beast traffic over loopback."""
    subprocess.run([*PY, folder / 'ADS-B-Beta4.py', 'build-decoder'], check=True)
    out, state = base / 'json', base / 'state'
    out.mkdir()
    state.mkdir()
    with socket.socket() as s, socket.socket() as t:
        s.bind(('127.0.0.1', 0))
        t.bind(('127.0.0.1', 0))
        inbound, outbound = s.getsockname()[1], t.getsockname()[1]
    argv = decoder.live_command(base / 'bin/readsb', dict(lat=40, lon=-105), out, state,
                                outbound, net_only=True)
    argv[argv.index('--net-bi-port')+1] = str(inbound)
    proc = subprocess.Popen(argv)
    try:
        path = out / 'aircraft.json'
        await_ready(proc, path.is_file, 25)
        with socket.create_connection(('127.0.0.1', inbound), timeout=5) as feed:
            for tick in range(1, 13):
                feed.sendall(simulate.beast(simulate.aircraft(tick, tick), tick))
                time.sleep(.8)
                rows = json.loads(path.read_text())['aircraft']
                if len(rows) == 8 and any(x.get('flight', '').strip() == 'TEST124' and 'lat' in x for x in rows):
                    print('PASS - native readsb decoded all eight simulated aircraft and positioned TEST124.')
                    return
        raise RuntimeError('Native decode failed. Last simulated rows: ' + str(rows)[:450])
    finally:
        halt(proc)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--native', action='store_true')
    args = parser.parse_args()
    if not __debug__:
        sys.exit('Do not disable assertions for these checks.')
    with tempfile.TemporaryDirectory(prefix='beta4-native-' if args.native else 'beta 4 test ') as home:
        os.environ['HOME'] = home
        base = Path(home) / '.local/share/adsb-platform-beta4'
        (test_native if args.native else test_package)(args.folder.resolve(), base)
