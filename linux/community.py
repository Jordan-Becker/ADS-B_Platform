"""Opt-in v3 receiver listing. The browser only sees sanitized snapshots.

This client does not read Beast frames, station coordinates or recordings.
The relay accepts one peer map per heartbeat. A viewer can prioritize a
receiver but cannot trigger extra requests or provide an address to fetch.
The independent cloud heartbeat carries only health, count and previous RTT.
"""
from contextlib import contextmanager
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'image'))
import relay_identity

CONSENT = 'community-v3.json'
MONITOR = 'community-monitor.json'
RTT_CACHE = 'community-rtt.json'
RTT_STEPS = {'1': 10, '24': 240, '168': 1800}
DNS_LABEL = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
ORIGIN = re.compile(rf'https://({DNS_LABEL}\.{DNS_LABEL}\.workers\.dev)')
WEEK = 7 * 86400
MAX_ROWS = 150
MAX_REPLY = 256 * 1024  # Room for a bounded hour of monitor history plus the peer map.
FAILURES = (OSError, ValueError, TypeError, http.client.HTTPException, RecursionError, OverflowError)
KEY = re.compile('[a-f0-9]{12}')
ADDRESS = re.compile('[a-fA-F0-9]{6}')
CALLSIGN = re.compile('[A-Z0-9]{1,8}')


def _require(ok):
    if not ok:
        raise ValueError('Invalid receiver or community data.')


def _private(file):
    info = os.fstat(file.fileno())
    _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
             and info.st_nlink == 1 and not info.st_mode & 0o077)


def _private_record(base, filename, maximum=1024):
    if base.is_symlink():
        raise ValueError('Use the private installation directory.')
    try:
        fd = os.open(base / filename, os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDONLY)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as f:
        _private(f)
        obj = json.loads(f.read(maximum + 1))
        _require(isinstance(obj, dict) and os.fstat(fd).st_size <= maximum)
        return obj


def _consent(base):
    """Fail closed. A legacy private upload preference is never a public listing."""
    obj = _private_record(base, CONSENT)
    if obj is None:
        return '', ''
    _require(set(obj) == {'name', 'token'}
             and (obj['name'] == '' or relay_identity.valid_username(obj['name']))
             and isinstance(obj['token'], str) and re.fullmatch('[a-f0-9]{64}', obj['token']))
    return obj['name'], obj['token']


def username(base):
    try:
        return _consent(base)[0]
    except FAILURES:
        return ''


def _write_private(base, filename, record):
    with tempfile.NamedTemporaryFile(dir=base, mode='w', delete=False) as f:
        try:
            json.dump(record, f)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, base / filename)
        finally:
            Path(f.name).unlink(missing_ok=True)


def _save(base, name, token):
    # Keep the v3 file readable by the previous installer on rollback.
    _write_private(base, CONSENT, dict(name=name, token=token))


@contextmanager
def _lock(base, filename):
    _require(not base.is_symlink())
    fd = os.open(base / filename, os.O_NOFOLLOW | os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, 'rb') as f:
        _private(f)
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _digest(token):
    return hashlib.sha256(token.encode('ascii')).hexdigest()


def _monitor(base, identity):
    """A pre-existing v3 listing alone never authorizes cloud registration."""
    name, token = identity
    try:
        if name and _consent(base) == identity:
            obj = _private_record(base, MONITOR)
            if (obj and set(obj) == {'name', 'listing', 'token', 'url'} and obj['name'] == name
                    and obj['listing'] == _digest(token) and obj['token'] != token
                    and isinstance(obj['token'], str) and re.fullmatch('[a-f0-9]{64}', obj['token'])
                    and isinstance(obj['url'], str) and (not obj['url'] or ORIGIN.fullmatch(obj['url']))):
                return obj['token'], obj['url']
    except FAILURES:
        pass
    return '', ''


def monitoring(base):
    try:
        return bool(_monitor(base, _consent(base))[0])
    except FAILURES:
        return False


def _save_monitor(base, identity, token, url):
    _require(token and token != identity[1] and (not url or ORIGIN.fullmatch(url)))
    _write_private(base, MONITOR, dict(name=identity[0], listing=_digest(identity[1]), token=token, url=url))


def _request(base, identity, data, stop):
    """Serialize leave with in-flight pulses, checking consent after DNS/TLS."""
    name, token = identity
    leave = not name
    body = json.dumps(data, separators=(',', ':'), allow_nan=False).encode('ascii')
    _require(len(body) <= 32768 and token and (not leave or body == b'{}'))
    host, pem = relay_identity.load()
    _require(host and pem)
    conn = relay_identity.RelayConnection(host, pem, timeout=3 if leave else 5)
    try:
        if stop.is_set() or _consent(base) != identity:
            raise ValueError('Listing changed.')
        conn.connect()
        with _lock(base, 'community-v3.lock'):
            headers = {'Content-Type': 'application/octet-stream', 'Authorization': 'Bearer ' + token}
            cloud_token, _ = _monitor(base, identity)
            if cloud_token:
                headers['X-ADSB-Monitor'] = _digest(cloud_token)
            if stop.is_set() or _consent(base) != identity:
                raise ValueError('Listing changed.')
            started = time.monotonic()
            conn.request('POST', '/v3/leave' if leave else '/v3/pulse', body, headers)
            with conn.getresponse() as reply:
                _require(reply.status == (204 if leave else 200))
                if leave:
                    return
                raw = reply.read(MAX_REPLY + 1)
                elapsed = round(1000 * (time.monotonic() - started))
                _require(len(raw) <= MAX_REPLY and 0 <= elapsed <= 30000)
                return json.loads(raw), elapsed
    finally:
        conn.close()


def configure(base, username=''):
    """Enable by nickname, or stop locally first and request deletion.

    False means stopped locally but the relay did not confirm deletion.
    Keep the private key locally on failure so the owner can retry leave.
    """
    if username != '' and not relay_identity.valid_username(username):
        raise ValueError('Choose a valid Community username.')
    # Keep consent changes independent of the relay's potentially slow TLS/HTTP.
    with _lock(base, 'community-monitor.lock'):
        old = _consent(base)
        token = old[1]
        if username:
            cloud_token, url = _monitor(base, old)
            token = token or secrets.token_hex(32)
            _save(base, username, token)
            _save_monitor(base, (username, token), cloud_token or secrets.token_hex(32), url)
            return True
        (base / MONITOR).unlink(missing_ok=True)
        try:
            (base / RTT_CACHE).unlink(missing_ok=True)
        except OSError:
            # Unreadable history cannot block withdrawal. A new monitor key
            # can never restore the previous key's cache.
            pass
        if not token:
            return True
        _save(base, '', token)
    cancel, removed = threading.Event(), threading.Event()

    def leave():
        try:
            _request(base, ('', token), {}, cancel)
            removed.set()
        except FAILURES:
            pass

    worker = threading.Thread(target=leave, daemon=True)
    worker.start()
    worker.join(timeout=4)
    cancel.set()
    with _lock(base, 'community-monitor.lock'):
        if removed.is_set() and _consent(base) == ('', token):
            (base / CONSENT).unlink()
            return True
    return False


def _number(v, low, high):
    return type(v) in (int, float) and low <= v <= high


def _int(v, low, high):
    _require(type(v) is int and low <= v <= high)
    return v


def _seconds(v, low, high):
    _require(_number(v, low, high))
    return v


def _latest(aircraft, delay):
    latest = {}
    for item in aircraft:
        if not isinstance(item, dict):
            continue
        age = item.get('seen')
        addr = item.get('hex')
        if not (_number(age, 0, 60 - delay) and isinstance(addr, str)
                and ADDRESS.fullmatch(addr) and addr.lower() not in ('ffffff', '000000')):
            continue
        addr = addr.lower()
        if addr in latest and age >= latest[addr]['seen']:
            continue
        latest[addr] = item
    return latest


def _rows(aircraft, delay=0):
    """A positive field list in both directions. 'seen' is age in seconds."""
    latest = _latest(aircraft, delay)
    rows = []
    for addr in sorted(latest, key=lambda key: (latest[key]['seen'], key))[:MAX_ROWS]:
        item = latest[addr]
        row = dict(hex=addr, seen=round(item['seen'] + delay))
        callsign = item.get('flight')
        if isinstance(callsign, str) and callsign.isascii():
            callsign = callsign.strip(' ').upper()
            if CALLSIGN.fullmatch(callsign):
                row['flight'] = callsign
        altitude = item.get('alt_baro')
        if altitude == 'ground' or (type(altitude) is int and -1500 <= altitude <= 100000):
            row['alt_baro'] = altitude
        if _number(item.get('gs'), 0, 1500):
            row['gs'] = round(item['gs'], 2)
        if _number(item.get('track'), 0, 360) and item['track'] < 360:
            row['track'] = round(item['track'], 2) % 360
        if (_number(item.get('lat'), -90, 90) and _number(item.get('lon'), -180, 180)
                and _number(item.get('seen_pos', item['seen']), 0, 60 - delay)):
            row['lat'] = round(item['lat'], 4)
            row['lon'] = round(item['lon'], 4)
        rows.append(row)
    return min(len(latest), 10000), rows


def _read(source):
    try:
        fd = os.open(source / 'aircraft.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as f:
            limit = 8 * 1024 * 1024
            _require(stat.S_ISREG(os.fstat(fd).st_mode))
            raw = f.read(limit + 1)
            _require(len(raw) <= limit)
            return json.loads(raw)
    except FAILURES:
        return None


def _healthy(source, now):
    return (isinstance(source, dict) and isinstance(source.get('aircraft'), list)
            and _number(source.get('now'), now - 15, now + 5))


def _pulse(name, source, now, rtt=None, pick=None):
    _require(relay_identity.valid_username(name))
    healthy = _healthy(source, now)
    count, rows = _rows(source['aircraft'], max(0, now - source['now'])) if healthy else (0, [])
    obj = dict(name=name, healthy=healthy, aircraft=count, rows=rows, rtt=rtt, view=True)
    if pick:
        _require(isinstance(pick, str) and KEY.fullmatch(pick))
        obj['pick'] = pick
    return obj


def _cloud_body(source, now, rtt):
    healthy = _healthy(source, now)
    count = 0
    if healthy:
        count = min(10000, len(_latest(source['aircraft'], max(0, now - source['now']))))
    return json.dumps(dict(rtt_ms=rtt, healthy=healthy, aircraft=count),
                      separators=(',', ':'), allow_nan=False).encode('ascii')


def _intervals(rows, earliest, now, allow_open, *, cloud=False):
    _require(isinstance(rows, list) and len(rows) <= (12 if cloud else 8))
    check = _seconds if cloud else _int
    result = []
    limit = now
    for pair in rows:
        _require(isinstance(pair, list) and len(pair) == 2)
        a, b = pair
        check(a, earliest, limit)
        if b is None:
            _require(allow_open and not result)
        else:
            check(b, a, limit)
        result.append([a, b])
        limit = a
    return result


def _station(obj, now):
    _require(isinstance(obj, dict) and isinstance(obj.get('id'), str)
             and KEY.fullmatch(obj['id']) and relay_identity.valid_username(obj.get('name')))
    since = _int(obj.get('since'), 0, now)
    last = _int(obj.get('last'), max(since, now - WEEK), now)
    _require(type(obj.get('online')) is bool and type(obj.get('healthy')) is bool)
    online = obj['online'] and now - last < 30
    healthy = online and obj['healthy']
    rtt = obj.get('rtt') if online else None
    out = dict(id=obj['id'], name=obj['name'], last=last, since=since,
               online=online, healthy=healthy, rtt=None if rtt is None else _int(rtt, 0, 30000),
               aircraft=_int(obj.get('aircraft'), 0, 10000) if healthy else 0,
               outages=_intervals(obj.get('outages'), max(since, now - WEEK), now, True),
               map_at=None, rows=[])
    # Report availability only for complete observations since enrollment.
    for suffix, window in [('24', 86400), ('7', WEEK)]:
        span = min(window, now - since)
        missing = _int(obj.get('unknown' + suffix), 0, span)
        observed = span - missing
        down = _int(obj.get('down' + suffix), 0, observed)
        out['unknown' + suffix] = missing
        out['down' + suffix] = down
        if suffix == '24':
            out['monitored'] = observed
        percent = None
        if observed and not missing:
            if down in (0, observed):
                percent = 0 if down else 100
            else:
                percent = max(.01, min(99.99, round(100 * (observed - down) / observed, 2)))
        out['uptime' + suffix] = percent
    return out


def _metric(value, maximum):
    _require(value is None or _number(value, 0, maximum))
    return value


def _cloud_station(row, at):
    since = _seconds(row.get('since'), 0, at)
    last = _seconds(row.get('last'), max(since, at - WEEK), at)
    online, awaiting, healthy = row.get('online'), row.get('awaiting'), row.get('healthy')
    _require(type(online) is bool and type(awaiting) is bool and not (online and awaiting)
             and (healthy is None or type(healthy) is bool))
    count = row.get('aircraft')
    series = row.get('series')
    _require(isinstance(series, list) and len(series) <= 60)
    samples = []
    earliest = at - 3660  # The first minute bucket can start before the window.
    for point in series:
        _require(isinstance(point, list) and len(point) == 3)
        earliest = _seconds(point[0], earliest, at)
        samples.append([earliest, _metric(point[1], 60000), _metric(point[2], 100)])
    out = dict(id=row['id'], name=row['name'], since=since, last=last,
               interval_s=_seconds(row.get('interval_s'), 1, 120),
               deadline=_seconds(row.get('deadline'), last, at + 240),
               missed=_int(row.get('missed'), 0, 2), online=online, awaiting=awaiting, healthy=healthy,
               aircraft=None if count is None else _int(count, 0, 100000),
               rtt_ms=_metric(row.get('rtt_ms'), 60000), series=samples,
               outages=_intervals(row.get('outages'), max(since, at-WEEK), at, True, cloud=True))
    if 'pulses_today' in row:
        out['pulses_today'] = _int(row['pulses_today'], 0, 2**53-1)
    for suffix, window in [('1', 3600), ('24', 86400), ('7', WEEK)]:
        out['unknown'+suffix] = _seconds(row.get('unknown'+suffix), 0, window)
        out['down'+suffix] = _seconds(row.get('down'+suffix), 0, window)
        out['uptime'+suffix] = _metric(row.get('uptime'+suffix), 100)
    return out


def _cloud_snapshot(data, listed, now):
    """Allow only current, listed identities and bounded numeric observations."""
    _require(isinstance(data, dict))
    at = _seconds(data.get('generated'), now-120, now+5)
    monitor = data.get('monitor')
    rows = data.get('receivers')
    _require(isinstance(monitor, dict) and isinstance(rows, list) and len(rows) <= 20)
    status = dict(gaps=_intervals(monitor.get('gaps'), at-WEEK, at, False, cloud=True))
    for suffix, window in [('1', 3600), ('24', 86400), ('7', WEEK)]:
        status['unknown'+suffix] = _seconds(monitor.get('unknown'+suffix), 0, window)
    viewers = {row['id']: row['name'] for row in listed}
    receivers = []
    for row in rows:
        _require(isinstance(row, dict) and isinstance(row.get('id'), str))
        if row['id'] in viewers and row.get('name') == viewers[row['id']]:
            receivers.append(_cloud_station(row, at))
            del viewers[row['id']]
    return dict(generated=at, receivers=receivers, monitor=status)


def _snapshot(data, own, pulse, maps, now, test=False):
    """Merge fresh cached maps only for receivers still listed and healthy."""
    _require(isinstance(data, dict) and data.get('version') == 1 and data.get('self') == own
             and not data.get('state') and not data.get('storage_error'))
    at = _int(data.get('generated'), now - 20, now + 5)
    monitor = data.get('monitor')
    _require(isinstance(monitor, dict))
    since = _int(monitor.get('since'), at - WEEK, at)
    status = dict(since=since,
                  unknown24=_int(monitor.get('unknown24'), 0, min(at - since, 86400)),
                  unknown7=_int(monitor.get('unknown7'), 0, at - since),
                  gaps=_intervals(monitor.get('gaps'), since, at, False))
    roster = data.get('receivers')
    _require(isinstance(roster, list) and 1 <= len(roster) <= 64)
    stations = [_station(row, at) for row in roster]
    ids = {row['id'] for row in stations}
    _require(own in ids and len(ids) == len(stations))
    maps[own] = (at, pulse['rows'])
    selected = data.get('selected')
    if selected is not None:
        _require(isinstance(selected, dict) and selected.get('id') == pulse.get('pick')
                 and isinstance(selected.get('id'), str) and KEY.fullmatch(selected['id']))
        key = selected['id']
        if selected.get('offline') is False and key in ids:
            mark = _int(selected.get('generated'), at - 30, at)
            items = selected.get('aircraft')
            _require(isinstance(items, list) and len(items) <= MAX_ROWS)
            maps[key] = mark, _rows(items)[1]
        else:
            maps.pop(key, None)
    partial = False
    fresh = {}
    for row in stations:
        key = row['id']
        if not row['healthy']:
            continue
        if key in maps:
            stamp, rows = maps[key]
            if 0 <= at - stamp < 30:
                row['map_at'] = stamp
                row['rows'] = [a for a in rows if a['seen'] + at - stamp <= 60]
                fresh[key] = stamp, row['rows']
        if row['map_at'] is None or len(row['rows']) < row['aircraft']:
            partial = True
    maps.clear()
    maps.update(fresh)
    doc = dict(version=1, generated=at, state='test' if test else 'live', self=own,
               monitor=status, receivers=stations, partial=partial)
    if 'cloud' in data and not test:
        try:
            doc['cloud'] = _cloud_snapshot(data['cloud'], stations, now)
        except FAILURES:
            pass  # Optional history must never invalidate a fresh aircraft map.
    return doc


def _empty(state):
    now = int(time.time())
    return dict(version=1, state=state, generated=now, self=None, receivers=[], partial=False,
                monitor=dict(since=now, unknown24=0, unknown7=0, gaps=[]))


def _choose(peers, maps, preferred, last_pick):
    """Alternate a selected map with the least recently served peer."""
    if not peers:
        return None
    if preferred in peers and preferred != last_pick:
        return preferred
    return min(peers, key=lambda k: (k == last_pick, maps.get(k, (0,))[0], k))


class _RoundTrips:
    """Local HTTPS timings, never relay timings or an estimate of uptime.

    Keep at most 1,056 sums and counts. The monitor writes them, and HTTP
    viewer threads only see copies. No aircraft or individual checks on disk.
    """
    def __init__(self, own):
        self.own = own
        self.lock = threading.Lock()
        self.samples = {h: {} for h in RTT_STEPS}

    def restore(self, base, binding, now):
        try:
            doc = _private_record(base, RTT_CACHE, 32768)
            if not doc or doc.get('id') != self.own or doc.get('binding') != binding:
                return
            saved = _int(doc.get('generated'), now - WEEK, now)
            windows = doc.get('windows')
            _require(isinstance(windows, dict))
            restored = {}
            for h, step in RTT_STEPS.items():
                w = windows.get(h)
                _require(isinstance(w, dict) and w.get('step') == step)
                first = _int(w.get('start'), saved - int(h)*3600, saved)
                bins = w.get('bins')
                _require(first % step == 0 and isinstance(bins, list)
                         and len(bins) <= int(h)*3600 // step
                         and first + (len(bins)-1)*step <= saved)
                restored[h] = {}
                for i, pair in enumerate(bins):
                    _require(isinstance(pair, list) and len(pair) == 2)
                    count = _int(pair[1], 0, step*3 + 5)
                    total = _int(pair[0], 0, count * 60000)
                    if count:
                        restored[h][first + i*step] = (total, count)
            self.samples = restored
        except FAILURES:
            pass  # An optional damaged cache must not prevent check-ins.

    def record(self, now, elapsed):
        with self.lock:
            for h, step in RTT_STEPS.items():
                stamp = now // step * step
                samples = self.samples[h]
                if stamp not in samples:
                    cutoff = stamp - int(h)*3600
                    self.samples[h] = samples = {k: v for k, v in samples.items() if cutoff < k < stamp}
                total, count = samples.get(stamp, (0, 0))
                if count < step*3 + 5:
                    samples[stamp] = (total + elapsed, count + 1)

    def snapshot(self, now):
        windows = {}
        with self.lock:
            for h, step in RTT_STEPS.items():
                samples = self.samples[h]
                end = now // step * step
                # The oldest straddling bucket may include out-of-window
                # checks. Show only in-range sums, including the open bucket.
                cutoff = end - int(h)*3600
                first = min((k for k in samples if cutoff < k <= end), default=None)
                bins = [] if first is None else [list(samples.get(k, (0, 0)))
                                                for k in range(first, end + 1, step)]
                windows[h] = dict(start=end if first is None else first, step=step, bins=bins)
        return dict(id=self.own, generated=now, windows=windows)


class _Client:
    def __init__(self, base, source, stop, identity):
        self.base, self.source, self.stop, self.identity = base, source, stop, identity
        self.own = _digest(identity[1])[:12]
        self.cloud_token, self.trip_origin = _monitor(base, identity)
        self.trips = _RoundTrips(self.own)
        self.dirty = False
        self.next_save = 0
        if self.cloud_token and self.trip_origin:
            self.trips.restore(base, self._binding(), int(time.time()))
        self.rtt = self.preferred = self.last_pick = None
        self.until = 0
        self.maps = {}
        self.doc = _empty('connecting')

    def __call__(self, pick_id=None):
        try:
            token, url = _monitor(self.base, self.identity)
            if (self.stop.is_set() or (self.cloud_token and token != self.cloud_token)
                    or (not self.cloud_token and _consent(self.base) != self.identity)):
                return _empty('off')
        except FAILURES:
            return _empty('off')
        doc = self.doc
        now = time.time()
        if doc['state'] == 'live' and not -5 <= now - doc['generated'] < 30:
            doc = _empty('unavailable')
        if isinstance(pick_id, str) and KEY.fullmatch(pick_id):
            self.preferred, self.until = pick_id, time.monotonic() + 12
        if 'cloud' in doc and not -5 <= now - doc['cloud']['generated'] <= 120:
            doc = {k: v for k, v in doc.items() if k != 'cloud'}
        if self.cloud_token:
            # Cloud check-ins continue even when the community relay is down.
            trips = self.trips if url == self.trip_origin else _RoundTrips(self.own)
            return dict(doc, self=self.own, localTrend=trips.snapshot(int(now)))
        return doc

    def _binding(self):
        return _digest(self.cloud_token + ':' + self.trip_origin)

    def _save_trips(self):
        if not self.dirty:
            return
        self.next_save = time.monotonic() + 300
        try:
            doc = self.trips.snapshot(int(time.time()))
            with _lock(self.base, 'community-monitor.lock'):
                if self.cloud_token and _monitor(self.base, self.identity) == (self.cloud_token, self.trip_origin):
                    _write_private(self.base, RTT_CACHE, dict(doc, binding=self._binding()))
                    self.dirty = False
        except FAILURES:
            pass  # Keep monitoring in memory on a read-only or full disk.

    def refresh(self):
        peers = [r['id'] for r in self.doc['receivers'] if r['id'] != self.own and r['healthy']]
        target = self.preferred if time.monotonic() < self.until else None
        pick = _choose(peers, self.maps, target, self.last_pick)
        packet = _pulse(self.identity[0], _read(self.source), time.time(), self.rtt, pick)
        data, self.rtt = _request(self.base, self.identity, packet, self.stop)
        self.doc = _snapshot(data, self.own, packet, self.maps, int(time.time()))
        # Only trust an origin supplied in a valid, current pinned relay reply.
        # Never pass the origin to the browser, even if the monitor is disabled.
        url = data.get('cloud_url')
        if self.cloud_token and isinstance(url, str) and ORIGIN.fullmatch(url):
            try:
                with _lock(self.base, 'community-monitor.lock'):
                    token, current = _monitor(self.base, self.identity)
                    if not self.stop.is_set() and token == self.cloud_token and current != url:
                        _save_monitor(self.base, self.identity, token, url)
            except FAILURES:
                pass  # A local cache failure must not take down the map.
        self.last_pick = pick
        return 5 if len(self.doc['receivers']) > 1 else 10

    def _check_in(self, conn, url, rtt):
        body = _cloud_body(_read(self.source), time.time(), rtt)
        headers = {'Content-Type': 'application/json', 'X-ADSB-Adaptive': '1',
                   'Authorization': 'Bearer ' + self.cloud_token}
        if conn.sock is None:
            conn.connect()
        # The listing may have been withdrawn or changed during DNS/TLS.
        with _lock(self.base, 'community-monitor.lock'):
            _require(self.cloud_token and not self.stop.is_set() and
                     _monitor(self.base, self.identity) == (self.cloud_token, url))
            started = time.monotonic()
            conn.request('POST', '/api/pulse', body, headers)
        with conn.getresponse() as response:
            _require(response.status == 204 and not response.read(1))
            interval = response.getheader('X-ADSB-Interval')
            _require(isinstance(interval, str) and re.fullmatch('[1-9][0-9]{0,2}', interval))
            seconds = _int(int(interval), 1, 120)
        elapsed = round((time.monotonic() - started) * 1000)
        if not 0 <= elapsed <= 60000:
            return seconds, None
        if url != self.trip_origin:
            self.trips = _RoundTrips(self.own)
            self.trip_origin = url
            self.next_save = 0
        self.trips.record(int(time.time()), elapsed)
        self.dirty = True
        if time.monotonic() >= self.next_save:
            self._save_trips()
        return seconds, elapsed

    def run_monitor(self):
        """Use the saved pairing during relay outages. Keep a separate clock and RTT."""
        retry, rtt, conn, origin = 5, None, None, ''
        started = False
        try:
            while self.cloud_token and not self.stop.is_set():
                token, url = _monitor(self.base, self.identity)
                if token != self.cloud_token:
                    return
                if not url or (not started and not (self.source / 'aircraft.json').exists()):
                    self.stop.wait(1)
                    continue
                started = True
                start = time.monotonic()
                try:
                    if url != origin or conn is None:
                        if conn is not None:
                            conn.close()
                        conn = http.client.HTTPSConnection(ORIGIN.fullmatch(url).group(1), timeout=5)
                        origin, rtt = url, None
                    seconds, rtt = self._check_in(conn, url, rtt)
                    retry = 5
                    self.stop.wait(max(0, start + seconds - time.monotonic()))
                except FAILURES:
                    # Never print connection details, credentials, or server text.
                    if conn is not None:
                        conn.close()
                    conn, rtt = None, None
                    self.stop.wait(retry)
                    retry = min(60, 2 * retry)
        finally:
            if conn is not None:
                conn.close()
            self._save_trips()

    def run(self):
        delay = 5
        while not self.stop.is_set() and username(self.base) == self.identity[0]:
            if self.doc['state'] == 'connecting' and not (self.source / 'aircraft.json').exists():
                if self.stop.wait(1):
                    break
                continue
            try:
                wait = self.refresh()
                delay = 5
            except FAILURES:
                self.doc = _empty('unavailable')
                self.maps.clear()
                self.rtt = None
                wait = delay
                delay = min(60, delay * 2)
            if self.stop.wait(wait):
                break
        self.doc = _empty('off')


def start(base, mode, source, stop, *, test=False):
    """Return a nonblocking snapshot reader. Test mode never starts a network worker."""
    if test:
        return lambda pick_id=None: scenario(int(time.time()))
    if mode == 'rtl' and source is not None:
        try:
            identity = _consent(base)
        except FAILURES:
            return lambda pick_id=None: _empty('unavailable')
        if identity[0]:
            client = _Client(base, source, stop, identity)
            if client.cloud_token:
                threading.Thread(target=client.run_monitor, name='community-monitor', daemon=True).start()
            threading.Thread(target=client.run, name='community-listing', daemon=True).start()
            return client
    return lambda pick_id=None: _empty('off')


def scenario(now):
    """Two active receivers share one flight. A third lost contact two minutes ago.

    The rolling windows include a one-hour gap yesterday and a separate
    recovered peer outage today. Exercise the live client field filters.
    """
    own, peer, lost = '111111111111', '222222222222', '333333333333'
    drift = ((now % 600) - 300) / 800

    def craft(i, lat, lon, track):
        return dict(hex=f'a4400{i}', flight=f'LAB44{i}', lat=lat, lon=lon + drift,
                    seen=i, gs=340 + i * 20, alt_baro=22000 + i * 2500, track=track)
    both = craft(3, 40.35, -104.91, 90)
    local = [craft(1, 39.80, -105.50, 96), craft(2, 40.28, -105.90, 82), both]
    other = [both, craft(4, 39.62, -104.68, 88), craft(5, 40.11, -104.05, 94)]
    maps = {}
    since = now - 2 * 86400
    monitor = dict(since=since, unknown24=0, unknown7=3600, gaps=[[now-100000, now-96400]])

    def station(key, name, rtt, downtime, outages):
        active = key != lost
        return dict(id=key, name=name, rtt=rtt, aircraft=3 if active else 0,
                    online=active, healthy=active, last=now if active else now-150,
                    since=since, down24=downtime, down7=downtime, unknown24=0, unknown7=3600,
                    outages=outages)

    roster = [station(own, 'WingNorth', 23, 0, []),
              station(peer, 'WingWest', 48, 900, [[now-2700, now-1800]]),
              station(lost, 'WingSouth', None, 120, [[now-120, None]])]
    pulse = _pulse('WingNorth', dict(now=now, aircraft=local), now, 23, peer)
    reply = dict(version=1, generated=now, self=own, receivers=roster, monitor=monitor,
                 selected=dict(version=1, id=peer, generated=now, aircraft=other, offline=False))
    doc = _snapshot(reply, own, pulse, maps, now, test=True)
    # The offline preview runs without enrollment, network traffic or writes.
    cloud = []
    for row in doc['receivers']:
        # Two active receivers share the check-in rate. The third went
        # offline after missing two checks at the previous 3-second rate.
        interval = 2 if row['online'] else 3
        last = now if row['online'] else now - 120 - 2*interval
        cloud.append(dict(row, rtt_ms=row['rtt'], series=[], awaiting=False, interval_s=interval,
                          last=last, deadline=last + 2*interval, missed=0 if row['online'] else 2,
                          unknown1=0, down1=row['down24'], uptime1=round(100*(1-row['down24']/3600), 2)))
    doc['cloud'] = _cloud_snapshot(dict(generated=now, receivers=cloud,
                                        monitor=dict(monitor, unknown1=0)), roster, now)
    trips = _RoundTrips(own)
    for h, step in RTT_STEPS.items():
        end = now // step * step
        for t in range(max(since // step * step, end - int(h)*3600 + step), end + 1, step):
            if now - 100000 <= t < now - 96400:
                continue
            count = min(step // 2, (now - t) // 2 + 1)
            trips.samples[h][t] = ((20 + (t // step) % 7) * count, count)
    doc['localTrend'] = trips.snapshot(now)
    return doc


def self_test():
    """Network-free checks suitable for an exported WSL report."""
    now = 1800000000
    example = scenario(now)
    rows = example['receivers']
    live, recovered, down = rows
    sample = dict(hex='ABCDEF', flight='LAB440', seen=4.2, lat=40.12, lon=-105.22, gs=304,
                  track=92, alt_baro=18000, rssi=-12.3, raw='private', receiver='private')
    packet = _pulse('WingNorth', dict(now=now, station='private', aircraft=[sample]), now)
    return {
        'Community roster': len(rows) == 3 and example['self'] == live['id']
                            and sum(r['online'] for r in rows) == 2,
        'Community overlap': len({a['hex'] for r in rows for a in r['rows']}) == 5,
        'Outages': live['uptime24'] == 100 and recovered['down24'] == 900
                   and 0 < recovered['uptime24'] < 100 and down['outages'] == [[now-120, None]]
                   and not down['online'] and not down['rows'],
        'Monitoring gaps': example['monitor']['unknown7'] == 3600
                           and all(r['uptime7'] is None for r in rows),
        'Receiver trends': example['localTrend']['id'] == example['self']
                           and example['cloud']['receivers'][0]['uptime1'] == 100
                           and all(w['bins'] for w in example['localTrend']['windows'].values()),
        'Community privacy': set(packet) == {'name', 'healthy', 'aircraft', 'rows', 'rtt', 'view'}
                             and set(packet['rows'][0]) == {'hex', 'flight', 'lat', 'lon', 'seen',
                                                            'gs', 'track', 'alt_baro'}
                             and 'private' not in json.dumps(packet)
                             and not _pulse('WingNorth', dict(now=now-45, aircraft=[sample]), now)['rows'],
        'Heartbeat privacy': json.loads(_cloud_body(dict(now=now, aircraft=[sample]), now, 35))
                             == dict(healthy=True, aircraft=1, rtt_ms=35),
    }
