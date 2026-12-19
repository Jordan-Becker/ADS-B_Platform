"""Decode the generated Beast frames using the built executable, without USB."""
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import decoder
import simulate


def run(binary, root):
    out, state = root / 'data', root / 'state'
    out.mkdir()
    state.mkdir()
    with socket.socket() as one, socket.socket() as two:
        one.bind(('127.0.0.1', 0))
        two.bind(('127.0.0.1', 0))
        inbound = one.getsockname()[1]
        outbound = two.getsockname()[1]
    command = decoder.live_command(binary, dict(lat=simulate.LAT, lon=simulate.LON),
                                   out, state, outbound, net_only=True)
    command[command.index('--net-bi-port') + 1] = str(inbound)
    proc = subprocess.Popen(command)
    try:
        path = out / 'aircraft.json'
        deadline = time.monotonic() + 25
        while not path.is_file():
            if proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError('readsb failed to produce aircraft.json')
            time.sleep(.1)
        count = getattr(simulate, 'MAX_AIRCRAFT', 8)
        with socket.create_connection(('127.0.0.1', inbound), timeout=4) as feed:
            for tick in range(12):
                rows = simulate.aircraft(tick, tick, count) if count > 8 else simulate.aircraft(tick, tick)
                feed.sendall(simulate.beast(rows, tick))
                time.sleep(1)
                decoded = json.loads(path.read_bytes())['aircraft']
                expected = {row['hex'] for row in rows}
                actual = {row['hex'] for row in decoded}
                if expected == actual and any(row.get('flight', '').strip() == 'TEST124'
                                              and 'lat' in row for row in decoded):
                    print(f'PASS - readsb decoded {len(actual)} aircraft and positioned TEST124.')
                    return
            raise RuntimeError(f'readsb decoded {len(decoded)} rows but failed the {count} aircraft test')
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as temp:
        run(Path(sys.argv[1]).resolve(), Path(temp))
