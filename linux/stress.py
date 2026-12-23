"""A local, timed readsb receiver trial with a bounded memory log."""
from collections import deque
import gzip
import json
import os
from pathlib import Path
import re
import socket
import selectors
import sys
from contextlib import ExitStack
import statistics
import time

import decoder


def command(binary, station, source, state):
    with socket.socket() as a, socket.socket() as b:
        a.bind(('127.0.0.1', 0))
        b.bind(('127.0.0.1', 0))
        incoming, outgoing = a.getsockname()[1], b.getsockname()[1]
    args = decoder.live_command(binary, station, source, state, outgoing, net_only=True)
    args[args.index('--net-bi-port') + 1] = str(incoming)
    # Every test must start with an empty decoder, even after an earlier run.
    for option in ('--write-state', '--write-state-every'):
        index = args.index(option)
        del args[index:index+2]
    return args, incoming, outgoing


def decode_fixture(binary):
    """Check readsb's sample converter and demodulator in a file-only process."""
    # 2.4 MS/s UC8 test fixture from TEST124 at simulator tick 1. Four
    # messages in silence, independent of the decoder network connection.
    from base64 import b64decode
    import subprocess
    import tempfile
    import zlib
    fixture = zlib.decompress(b64decode(
        'eNrtmdERgyAQBVunBVqgBVughesnkIzGFzhQv+K4m5kMuSHnE392zhAAAADgaViIYSmflbqOparkkMr3'
        'p17XqaxM6vs+9de+HmR/Kt9hq+ddhrW/bX1q3d579L+2rTXPN79eN0gf7b907mu03yR/b3/vfNq6l9/r'
        'r/eVnfz55/w1v/dcvOu2OXPzXAAAAAB/vJc/ap+5V7Ye5HmZTbxp7JVenrH3xZOeOPJfPc849VAb+qzv'
        '3QAAAIA/3s8fl44fzfzxulce87h/qY88UeeSyTlnb46ZmD8CAADgj7f0x7Me1M4He/nn77WPvV/2/Evn'
        'ldfPrc3fmzPqvXj9j+WMzVwSAAAAnsYLGiA6WA=='))
    expected = {b'*8dabc123255054d4c72d202556e1;', b'*8dabc123990110a66004004644a8;',
                b'*8dabc123e108080000000008ac4b;', b'*8dabc12358a582d249d5e5cf593d;'}
    args = [str(binary), '--device-type', 'ifile', '--ifile', '-', '--iformat', 'UC8',
            '--no-interactive', '--raw', '--throttle']
    with tempfile.TemporaryFile() as samples, selectors.DefaultSelector() as events:
        # Readsb 3.16.21 can flag EOF as an unexpected worker exit.
        # Add sparse padding and stop the process explicitly after decoding.
        samples.write(fixture * 128)
        samples.truncate(48_000_000)
        samples.seek(0)
        with subprocess.Popen(args, stdin=samples, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as proc:
            received = bytearray()
            try:
                events.register(proc.stdout, selectors.EVENT_READ)
                until = time.monotonic() + 5
                while time.monotonic() < until and len(received) < 32768:
                    if not events.select(.25):
                        continue
                    block = os.read(proc.stdout.fileno(), 4096)
                    if not block:
                        break
                    received.extend(block)
                    if expected.issubset(bytes(received).splitlines()):
                        break
            finally:
                proc.terminate()
                try:
                    proc.communicate(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
            return proc.returncode == 0 and expected.issubset(bytes(received).splitlines())


def usb_practice():
    """Run the same selection logic with fixtures. Never enumerate a physical device."""
    hw = dict(readsb_json=False,readsb_service=False,readsb_active=False,
              dump1090_active=False,dump1090_json=False,usb_visible=True,
              rtl_count=1,rtl_accessible=1,rtl_bound=0,rtl_dvb=0)
    cases = (({},True), (dict(rtl_count=0, rtl_accessible=0),False),
             (dict(rtl_count=2),False), (dict(rtl_accessible=0),False),
             (dict(rtl_bound=1, rtl_dvb=1),False), (dict(readsb_active=True),False))
    for changes, expected in cases:
        case = {**hw, **changes}
        decoder._usb_status(case)
        if case['usb_ready'] is not expected:
            return False
    return True


def two_clients(port, timeout=6):
    """Check that two local consumers can read the same live Beast output."""
    sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'source/recording'))
    try:
        from radio import BeastFrames
    finally:
        sys.path.pop(0)
    seen = [set(), set()]
    parsers = [BeastFrames(), BeastFrames()]
    deadline = time.monotonic() + timeout
    try:
        with ExitStack() as stack:
            reads = stack.enter_context(selectors.DefaultSelector())
            for i in range(2):
                sock = stack.enter_context(socket.create_connection(('127.0.0.1', port), timeout=timeout))
                sock.setblocking(False)
                reads.register(sock, selectors.EVENT_READ, i)
            while time.monotonic() < deadline:
                for key, _ in reads.select(max(0, deadline - time.monotonic())):
                    i = key.data
                    data = key.fileobj.recv(16384)
                    if not data:
                        return False
                    for frame in parsers[i].feed(data):
                        seen[i].add(bytes(frame))
                    if len(seen[0] & seen[1]) >= 4:
                        return True
                    if len(seen[i]) > 15000:
                        return False
    except OSError:
        pass
    return False


def memory(children):
    """Approximate total RSS in MiB. Shared pages can count more than once."""
    kb = 0
    for pid in [os.getpid(), *(p.pid for p in children.values())]:
        try:
            for line in Path(f'/proc/{pid}/status').read_text().splitlines():
                if line.startswith('VmRSS:'):
                    kb += int(line.split()[1])
                    break
            else:
                return None
        except (OSError, ValueError):
            return None
    return round(kb / 1024, 1)


def stored(read, archive, started):
    """Open actual current-session files. An old archive index alone cannot pass."""
    root = read(archive / 'index.json')
    track, radio = False, False
    for day in sorted(set(root.get('days', []) + root.get('radioDays', [])), reverse=True)[:2]:
        folder = archive / day
        index = read(folder / 'index.json')
        for first, last, name, *_ in reversed(index.get('segments', [])):
            if last < started * 1000:
                break
            if track:
                break
            with gzip.open(folder / name) as f:
                frames = json.load(f)['frames']
            track = any(ts >= started*1000 and len(rows) >= 8 for ts, rows in frames)
        for name in sorted(index.get('radio', {}), reverse=True):
            if radio or int(name.split('.')[0]) < started * 1e6:
                break
            with gzip.open(folder / name) as f:
                data = f.read()
            radio = data[:8] == b'SWRADIO1' and len(data) >= 41 and (len(data)-16) % 25 == 0
        if track and radio:
            break
    return track, radio


class Trial:
    def __init__(self, count, duration, service, wizard, started, read):
        self.origin = time.monotonic()
        self.started = started
        self.read = read
        self.sample_due = 0
        self.last_sample = 0
        self.last_received = 0
        self.last_change = 0
        self.first = []
        self.recent = deque(maxlen=6)
        self.reset_at = None
        self.recovered = False
        self.event = False
        self.tracks = self.frames = False
        self.written = 0
        self.issues = []
        self.info = dict(count=count, duration_s=duration, elapsed_s=0, stage='warming',
                         memory_mib=None, peak_mib=0, baseline_mib=None, growth_mib=None,
                         samples=0, restarts=0, drops=0, received=0, service=service,
                         wizard=wizard, health_issues=self.issues, checkpoint=False,
                         longest_gap_s=0, memory_log=[], simulated=True)
        self.result = None
        self.done = False

    def issue(self, text):
        if text not in self.issues:
            self.issues.append(text)
            print('Check failed - ' + text, flush=True)

    def crash_due(self):
        return self.reset_at is None and time.monotonic() - self.origin >= 40

    def crash(self, process):
        # Only the collector child started by this test can be targeted.
        if process.poll() is not None:
            raise RuntimeError('Collector exited before the recovery check.')
        self.reset_at = time.time()
        print('Testing recovery by stopping the simulated receiver collector once.', flush=True)
        process.kill()
        process.wait(timeout=5)

    def sample(self, files, children, doc, elapsed):
        t = self.info
        t['longest_gap_s'] = max(t['longest_gap_s'], elapsed - self.last_sample)
        self.last_sample = elapsed
        if t['longest_gap_s'] > 20:
            self.issue('A gap longer than 20 seconds interrupted monitoring.')
        rss = memory(children)
        if rss is not None:
            t['memory_mib'] = rss
            t['peak_mib'] = max(t['peak_mib'], rss)
            t['samples'] += 1
            if elapsed >= 55:
                if len(self.first) < 6:
                    self.first.append(rss)
                self.recent.append(rss)
                t['baseline_mib'] = round(statistics.median(self.first), 1)
                t['growth_mib'] = round(statistics.median(self.recent) - t['baseline_mib'], 1)
                if elapsed >= 180 and t['growth_mib'] > 128:
                    self.issue('Sustained process memory grew by more than 128 MiB after warmup.')
            if not t['memory_log'] or elapsed - t['memory_log'][-1][0] >= 60:
                t['memory_log'].append([elapsed, rss])
        archive = self.read(files['archive'] / 'index.json')
        status = archive.get('radioStatus') or {}
        received = int(status.get('receivedMessages', 0))
        t['received'] = received
        if received > self.last_received:
            self.last_change = elapsed
        self.last_received = received
        if elapsed - self.last_change > 25:
            self.issue('The decoder output stopped advancing.')
        t['drops'] = int(status.get('bufferDroppedMessages', 0)) + int(status.get('storageDroppedMessages', 0))
        if t['drops'] or status.get('storageWriteErrors'):
            self.issue('The recorder reported dropped messages or storage errors.')
        if elapsed > 25 and status.get('disconnects', 0):
            self.issue('The recorder lost its decoder connection.')
        if elapsed > 30:
            if doc['aircraft'] != t['count']:
                self.issue('The dashboard lost simulated aircraft after warmup.')
            if not doc['checks']['Event monitor']:
                self.issue('The event monitor stopped updating.')
            if not doc['checks']['Receiver'] or not doc['checks']['Collector']:
                self.issue('Receiver snapshots stopped updating.')
        if not (self.tracks and self.frames) or elapsed >= t['duration_s']:
            try:
                self.tracks, self.frames = stored(self.read, files['archive'], self.started)
            except (OSError, KeyError, ValueError, EOFError):
                self.issue('Recorded files could not be verified.')
        if elapsed >= 110 and time.time() * 1000 - (archive.get('last') or 0) > 95_000:
            self.issue('No recent playback recording was committed.')

    def published(self, archive):
        # Count only this run, excluding any previously retained test recordings.
        index = self.read(archive / 'index.json')
        days = index.get('radioDays', [])[-2:]
        return sum(values[1] for day in days
                   for name, values in self.read(archive / day / 'index.json').get('radio', {}).items()
                   if name.split('.')[0].isdigit() and int(name.split('.')[0]) >= self.started * 1e6)

    def finalize(self, archive):
        # Read the last partial minute after the recorder has finished its clean shutdown.
        doc = self.ending
        t = self.info
        status = self.read(archive / 'index.json').get('radioStatus') or {}
        t['received'] = int(status.get('receivedMessages', 0))
        t['drops'] = int(status.get('bufferDroppedMessages', 0)) + int(status.get('storageDroppedMessages', 0))
        self.written = self.published(archive)
        doc['recorded_messages'] = self.written
        if t['drops'] or status.get('storageWriteErrors'):
            self.issue('Message loss or a storage error occurred during recording.')
        if t['duration_s'] <= 3600 and self.written != t['received']:
            self.issue('The final saved count did not match the recorder input.')
        if t['received'] < t['count'] * 4 * t['duration_s'] * 0.90:
            self.issue('Recorded throughput fell below 90 percent of the simulated target.')
        if self.issues:
            doc['checks']['Timed run'] = False
            doc['passed'] = False
            t['stage'] = 'failed'
        doc['test'] = json.loads(json.dumps(t))
        self.result = doc
        return doc

    def update(self, doc, files, children):
        if self.done:
            return self.result
        t = self.info
        elapsed = int(time.monotonic() - self.origin)
        t['elapsed_s'] = elapsed
        finished = elapsed >= t['duration_s']
        if self.reset_at and t['restarts'] and not self.recovered:
            live = self.read(files['telemetry'] / 'live.json')
            if live.get('ts', 0) > self.reset_at and doc['aircraft'] == t['count'] and doc['checks']['Receiver']:
                self.recovered = True
                t['recovery_s'] = round(max(0, time.time() - self.reset_at), 1)
                print('Collector recovered and published fresh aircraft data.', flush=True)
            elif time.time() - self.reset_at > 18:
                self.issue('Collector took longer than 18 seconds to recover.')
        if elapsed >= self.sample_due or finished:
            self.sample(files, children, doc, elapsed)
            self.sample_due = elapsed + 5
            self.written = self.published(files['archive'])
        doc['recorded_messages'] = self.written
        events = self.read(files['events'] / 'index.json').get('latest', [])
        self.event |= any(e.get('hex') == 'abc123' and e.get('kind') == 'emergency'
                          and e.get('ended_ts') and e['ts'] >= int(self.started) for e in events)
        checks = doc['checks']
        checks['Playback'] &= self.tracks
        checks['Radio archive'] &= self.frames
        checks['Decoded aircraft'] = doc['aircraft'] == t['count'] and doc['processes'].get('decoder', False)
        checks['Simulated event'] = self.event
        checks['Local only'] = not doc['sharing'] and 'sender' not in children
        checks['Setup practice'] = t['wizard']
        if 'feeder_setup' in t:
            checks['Simulated signal decoding'] = t['sample_decode']
            checks['USB setup practice'] = t['usb_practice']
            checks['Feeder setup practice'] = t['feeder_setup']
            checks['Two local Beast readers'] = t['two_clients']
        checks['Collector recovery'] = self.recovered
        if t['service']['status'] != 'skipped':
            checks['User service restart'] = t['service']['status'] == 'passed'
        checks['Storage and memory'] = t['samples'] >= 10 and not self.issues
        current_ok = all(checks.values()) and all(doc['processes'].values())
        if current_ok and not t['checkpoint']:
            t['checkpoint'] = True
            print('PASS - initial receiver checks. Leave this window open for the timed test.', flush=True)
        checks['Timed run'] = finished and not self.issues and t['samples'] >= int(t['duration_s'] / 6)
        doc['passed'] = current_ok and checks['Timed run']
        t['stage'] = ('complete' if doc['passed'] else 'failed') if finished else ('warming' if elapsed < 45 else 'running')
        self.done = finished
        # HTTP workers read the last published snapshot without changing monitor state.
        if not finished:
            self.result = dict(doc, test=json.loads(json.dumps(t)))
        else:
            self.ending = dict(doc, test=json.loads(json.dumps(t)))
            return self.ending
        return self.result


def export_windows(doc):
    # The launcher passes its own folder via WSLENV. Never replace a previous report.
    directory = os.getenv('ADSB_TEST_DIR', '')
    if not directory or not Path(directory).is_absolute():
        return
    # OS and release identify each result without recording a custom WSL name.
    parts = [str(doc.get(key,'unknown')) for key in ('os','release')]
    system = '-'.join(re.sub(r'[^a-zA-Z0-9.-]', '_', part)[:32] for part in parts)
    try:
        for n in range(1000):
            suffix = f'-{n}' if n else ''
            path = Path(directory) / ('ADS-B-Beta4-3-' + system + '-check' + suffix + '.json')
            try:
                with path.open('x', encoding='utf-8') as f:
                    print(json.dumps(doc, indent=2), file=f)
            except FileExistsError:
                continue
            print('Report beside your Windows launcher - ' + path.name, flush=True)
            return True
    except OSError:
        pass
    print('Could not write the report beside the launcher. Check folder permissions.', flush=True)
    return False
