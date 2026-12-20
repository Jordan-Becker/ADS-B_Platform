"""Read-only evidence of local RTL reception, independent of playback and feeds."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
from typing import NamedTuple

DAY = 24 * 3600
MESSAGES = {
    'external': 'Existing decoder. Local USB reception is unverified.',
    'simulated': 'Simulated data. No USB test.',
    'waiting': 'Waiting for fresh local decoder counters.',
    'stale': 'Decoder data stalled. Check the radio and decoder.',
    'unsupported': 'Local SDR counters unavailable.',
    'quiet': 'SDR sampling. Waiting for direct ADS-B traffic.',
    'receiving': 'Local SDR samples and direct ADS-B messages confirmed.',
}


def _read(path):
    try:
        if path.is_file() and not path.is_symlink() and path.stat().st_size <= 8 * 1024 * 1024:
            data = json.loads(path.read_bytes())
            if isinstance(data, dict):
                return data
    except (ValueError, OSError, RecursionError):
        pass
    return {}


def _boot():
    # A transient, application-specific boot marker. No raw ID in the file or report.
    try:
        value = Path('/proc/sys/kernel/random/boot_id').read_text('ascii').strip()
        if re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', value):
            return hashlib.sha256(('adsb-reception:' + value).encode()).hexdigest()[:24]
    except (OSError, ValueError):
        pass
    return ''


def _number(value):
    return type(value) in (float, int) and 0 <= value < 1e11


def _count(value):
    return type(value) is int and 0 <= value < 2**64


def _direct(rows):
    # Keep addresses only in memory to compare the same two aircraft snapshots.
    result = {}
    for row in rows:
        if (isinstance(row, dict) and row.get('type') in ('adsb_icao', 'adsb_icao_nt', 'adsb_other')
                and not row.get('mlat') and not row.get('tisb') and not row.get('simulated')
                and _number(row.get('seen')) and row['seen'] <= 10
                and _count(row.get('messages')) and isinstance(row.get('hex'), str)
                and re.fullmatch('~?[a-fA-F0-9]{6}', row['hex'])):
            result[row['hex'].lower()] = row['messages']
    return result


class Sample(NamedTuple):
    end: float
    stamp: float
    samples: int
    accepted: int
    messages: int
    direct: dict


def _sample(source, now):
    # Pinned readsb 3.16.21 publishes cumulative local counters every ten
    # seconds. Rolling one-minute averages can stay unchanged during reception.
    data = _read(source / 'aircraft.json')
    stats = _read(source / 'stats.json')
    if data.get('simulated') or stats.get('simulated') or _read(source / 'receiver.json').get('simulated'):
        return 'simulated'
    if not data or not stats:
        return 'waiting'
    total = stats.get('total')
    local = total.get('local') if isinstance(total, dict) else None
    if not isinstance(local, dict):
        return 'unsupported'
    stamp, end = data.get('now'), total.get('end')
    for ts, limit in ((stamp, 10), (stats.get('now'), 25), (end, 25)):
        if not _number(ts) or not -2 <= now - ts <= limit:
            return 'stale'
    accepted = local.get('accepted')
    if (not _count(local.get('samples_processed')) or not _count(data.get('messages'))
            or not isinstance(data.get('aircraft'), list) or not isinstance(accepted, list)
            or not accepted or not all(map(_count, accepted))):
        return 'unsupported'
    return Sample(end, stamp, local['samples_processed'], sum(accepted),
                  data['messages'], _direct(data['aircraft']))


class Monitor:
    """One private RTL session. Never combine partial 24-hour runs."""
    def __init__(self, source, profile, mode):
        self.source = Path(source)
        self.path = Path(profile) / 'reception.json'
        self.rtl = mode == 'rtl'
        self.interrupt()
        if not self.rtl:
            self.state = 'external' if mode == 'existing' else 'simulated'
        self.boot = _boot() if self.rtl else ''
        evidence = _read(self.path) if self.rtl else {}
        self.record = {}
        if (evidence.get('version') == 1 and type(evidence.get('day')) is bool
                and type(evidence.get('reboot')) is bool and isinstance(evidence.get('boot'), str)
                and re.fullmatch('(?:[0-9a-f]{24})?', evidence['boot'])):
            self.record = evidence
        self.day = self.record.get('day', False)
        self.reboot = self.record.get('reboot', False)
        self.saved = bool(self.record)

    def interrupt(self):
        self.previous = self.started = self.poll = None
        self.elapsed = 0
        self.state = 'waiting'

    def _retain(self):
        last = self.record.get('boot', '')
        self.reboot |= bool(self.boot and last and last != self.boot)
        self.day |= self.elapsed >= DAY
        record = dict(version=1, boot=self.boot or last, day=self.day, reboot=self.reboot)
        if record == self.record:
            return
        try:
            with tempfile.NamedTemporaryFile('w', dir=self.path.parent, delete=False) as f:
                temp = Path(f.name)
                try:
                    json.dump(record, f)
                    f.flush()
                    os.replace(temp, self.path)
                finally:
                    temp.unlink(missing_ok=True)
            self.record = record
            self.saved = True
        except OSError:
            self.saved = False

    def update(self):
        if not self.rtl:
            return
        # Include time asleep in the gap check. Never credit suspend or an
        # interrupted supervisor based on a jump in the wall clock.
        tick = time.clock_gettime(time.CLOCK_BOOTTIME)
        if self.poll is not None:
            if tick - self.poll < 3:
                return
            if tick - self.poll > 15:
                self.interrupt()
        self.poll = tick
        cur = _sample(self.source, time.time())
        old = self.previous
        if isinstance(cur, str):
            self.interrupt()
            self.state = 'stale' if old and cur == 'waiting' else cur
            self.poll = tick
            return
        if old and cur.end == old.end:
            return
        self.previous = cur
        if not old:
            self.state = 'waiting'
            return
        if (not 0 < cur.end - old.end <= 25 or cur.stamp <= old.stamp
                or cur.samples <= old.samples or cur.messages < old.messages
                or cur.accepted < old.accepted):
            self.started = None
            self.elapsed = 0
            self.state = 'stale'
            return
        heard = (cur.accepted > old.accepted and cur.messages > old.messages
                 and any(key in old.direct and n > old.direct[key] for key, n in cur.direct.items()))
        # Quiet skies do not interrupt continuous sampling. Require direct
        # traffic at both ends before recording a completed 24-hour test.
        if heard and self.started is None:
            self.started = tick
        if self.started is not None:
            self.elapsed = int(tick - self.started)
        self.state = 'receiving' if heard else 'quiet'
        if heard:
            self._retain()

    def status(self):
        return dict(state=self.state, message=MESSAGES[self.state],
                    verified=self.rtl and self.state == 'receiving',
                    continuous_s=self.elapsed, passed_24h=self.day,
                    reboot_verified=self.reboot, saved=self.saved)

    def close(self):
        # Only milestones are written, immediately when observed.
        self.interrupt()
