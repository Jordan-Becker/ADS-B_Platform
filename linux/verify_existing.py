"""Exercise the packaged existing-receiver path with a disposable local readsb substitute."""
import argparse
import gzip
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import PY, await_ready, get, halt

# Change only the input directory and port in the test process. The installer's
# existing mode never accepts a server or a directory from a browser or a feed.
DRIVER = """
from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
import receiver
assert receiver.EXISTING_SOURCE == Path('/run/readsb')
assert receiver.EXISTING_PORT == receiver.feeders.PORT == 30005
receiver.EXISTING_SOURCE = Path(sys.argv[2])
receiver.decoder.RUN = receiver.EXISTING_SOURCE.parent
receiver.EXISTING_PORT = receiver.feeders.PORT = int(sys.argv[3])
sys.argv = ['adsb-beta4', *sys.argv[4:]]
receiver.main()
"""


def subscribers(port, decoder):
    """Two independent readers must receive the same timestamped DF17 messages."""
    endpoint = ('127.0.0.1', port)
    with socket.create_connection(endpoint, 6) as first, socket.create_connection(endpoint, 6) as second:
        def frames(client):
            stream = decoder()
            seen = set()
            deadline = time.monotonic() + 8
            while len(seen) < 64 and time.monotonic() < deadline:
                data = client.recv(8192)
                if not data:
                    raise RuntimeError('Beast stream closed')
                seen.update(bytes(frame) for frame in stream.feed(data))
            return seen
        shared = frames(first) & frames(second)
        assert len(shared) >= 32 and any(f[7:11] == bytes.fromhex('8dabc123') for f in shared)
        return shared


def test_existing(folder, home):
    # All workers use absolute paths to Python. Keep systemctl, feeder tools and
    # the caller's session environment out of the test.
    env = dict(HOME=str(home), PATH=str(home/'no-host-tools'), TMPDIR=str(home), LANG='C.UTF-8')
    base = home / '.local/share/adsb-platform-beta4'
    package = base / 'current'
    app = package / 'linux'
    source = home / 'readsb'
    runtime = base / 'runtime'
    subprocess.run([*PY, folder / 'ADS-B-Beta4.py', 'install'], env=env, check=True, timeout=30)
    sys.path.insert(0, str(package / 'source/recording'))
    from radio import BeastFrames, inspect_segment

    station = dict(lat=40, lon=-105, elev_ft=5000, agl_ft=20, tz='UTC')
    (base / 'station.json').write_text(json.dumps(station))
    sim = subprocess.Popen([*PY, app/'simulate.py', '--output', source], env=env)
    try:
        ready = source / 'beast.port'
        await_ready(sim, ready.exists, 10)
        port = int(ready.read_text())
        command = [*PY, '-c', DRIVER, app, source, str(port)]
        def feeders(*args, replies=''):
            return subprocess.check_output([*command, 'feeders', *args], text=True,
                                           input=replies, timeout=12, env=env)
        plan = base / 'feeder-plan.json'
        feeders(replies='1,2\nSAVE\n')
        assert json.loads(plan.read_text())['providers'] == ['flightaware', 'fr24']
        # Choose foreground explicitly, including on a host that supports boot startup.
        proc = subprocess.Popen([*command, 'wizard', '--source', '2', '--port', '0'],
                                env=env, stdin=subprocess.PIPE)
        proc.stdin.write(b'\n\n1\n1\n')
        proc.stdin.close()
        try:
            await_ready(proc, runtime.exists, 50)
            url = json.loads(runtime.read_text())['url']
            assert b'Local readsb' in get(url, '/dashboard/')
            repeated = subprocess.check_output([*PY, folder / 'ADS-B-Beta4.py'], input=b'',
                                               timeout=12, env=env)
            assert b'already running' in repeated and url.encode() in repeated
            assert b'TEST124' in get(url, '/tar1090/data/aircraft.json')
            get(url, '/beta4/stop', 403, 'POST', Origin=url.removesuffix('/dashboard/'),
                **{'X-ADSB-Lab': 'stop'})
            status = feeders('status')
            assert all(item in status for item in ('FlightAware', 'Flightradar24', 'Beast ADS-B frame observed'))
            shared = subscribers(port, BeastFrames)

            def recorded():
                report = json.loads(get(url, '/beta4/status.json'))
                assert report['mode'] == 'existing' and not report['sharing']
                assert report['networks'] == ['FlightAware', 'Flightradar24']
                assert not {'decoder', 'simulator', 'sender'} & report['processes'].keys()
                rx = report['reception']
                assert rx['state'] == 'external'
                assert not any(rx[k] for k in ('verified', 'passed_24h', 'reboot_verified'))
                return (report['aircraft'] == 8 and report['recorded_messages'] > 0 and
                        all(report['checks'][k] for k in ('Receiver', 'Playback', 'Radio archive',
                                                        'Spotting and records')))
            await_ready(proc, recorded, 105)
            archive = '/dashboard/replay-archive/'
            index = json.loads(get(url, archive + 'index.json'))
            day = archive + index['days'][0] + '/'
            segment = json.loads(get(url, day + 'index.json'))['segments'][0][2]
            assert b'TEST124' in gzip.decompress(get(url, day + segment))
            assert not (base / 'data/rtl').exists()
        finally:
            halt(proc)
        assert proc.returncode == 0 and not runtime.exists() and sim.poll() is None
        feeders('off', replies='CLEAR\n')
        assert not plan.exists()
    finally:
        halt(sim)

    # Graceful shutdown also flushes a partial minute. Match bytes including the
    # 48-bit receiver counter so a repeated callsign alone cannot satisfy this.
    recorded_frames = set()
    for path in (base / 'data/existing/archive').glob('*/*.radio.gz'):
        payload = gzip.decompress(path.read_bytes())
        inspect_segment(int(path.name.split('.')[0]), payload)
        recorded_frames.update(payload[i+4:i+25] for i in range(16, len(payload), 25))
    assert len(shared & recorded_frames) >= 32
    print('PASS - existing source, feeder setup, two local Beast clients, matching radio archive and Playback.')
    print('Simulated input only. No USB or upstream feeder verification.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    args = parser.parse_args()
    if not __debug__ or os.geteuid() == 0:
        sys.exit('Run with assertions enabled as a regular user.')
    with tempfile.TemporaryDirectory(prefix='beta4 existing ') as tmp:
        test_existing(args.folder.resolve(), Path(tmp))
