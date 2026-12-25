"""Opt-in v3 receiver listing. The browser only sees sanitized snapshots.

This client does not read Beast frames, station coordinates or recordings.
The relay accepts one peer map per heartbeat. A viewer can prioritize a
receiver but cannot trigger extra requests or provide an address to fetch.
"""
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
WEEK = 7 * 86400
MAX_ROWS = 150
MAX_REPLY = 128 * 1024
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


def _consent(base):
    """Fail closed. A legacy private upload preference is never a public listing."""
    if base.is_symlink():
        raise ValueError('Use the private installation directory.')
    try:
        fd = os.open(base / CONSENT, os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDONLY)
    except FileNotFoundError:
        return '', ''
    with os.fdopen(fd, 'rb') as f:
        _private(f)
        obj = json.loads(f.read(1025))
        _require(os.fstat(fd).st_size <= 1024)
    _require(isinstance(obj, dict) and set(obj) == {'name', 'token'}
             and (obj['name'] == '' or relay_identity.valid_username(obj['name']))
             and isinstance(obj['token'], str) and re.fullmatch('[a-f0-9]{64}', obj['token']))
    return obj['name'], obj['token']


def username(base):
    try:
        return _consent(base)[0]
    except FAILURES:
        return ''


def _save(base, name, token):
    with tempfile.NamedTemporaryFile(dir=base, mode='w', delete=False) as f:
        try:
            json.dump(dict(name=name, token=token), f)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, base / CONSENT)
        finally:
            Path(f.name).unlink(missing_ok=True)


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
        lock = os.open(base / 'community-v3.lock', os.O_NOFOLLOW | os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(lock, 'rb') as f:
            _private(f)
            fcntl.flock(f, fcntl.LOCK_EX)
            if stop.is_set() or _consent(base) != identity:
                raise ValueError('Listing changed.')
            started = time.monotonic()
            conn.request('POST', '/v3/leave' if leave else '/v3/pulse', body,
                         {'Content-Type': 'application/octet-stream', 'Authorization': 'Bearer ' + token})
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
    _, token = _consent(base)
    if username:
        _save(base, username, token or secrets.token_hex(32))
        return True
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
    if removed.is_set() and _consent(base) == ('', token):
        (base / CONSENT).unlink()
        return True
    return False


def _number(v, low, high):
    return type(v) in (int, float) and low <= v <= high


def _int(v, low, high):
    _require(type(v) is int and low <= v <= high)
    return v


def _rows(aircraft, delay=0):
    """A positive field list in both directions. 'seen' is age in seconds."""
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


def _pulse(name, source, now, rtt=None, pick=None):
    _require(relay_identity.valid_username(name))
    healthy = (isinstance(source, dict) and isinstance(source.get('aircraft'), list)
               and _number(source.get('now'), now - 15, now + 5))
    count, rows = _rows(source['aircraft'], max(0, now - source['now'])) if healthy else (0, [])
    obj = dict(name=name, healthy=healthy, aircraft=count, rows=rows, rtt=rtt, view=True)
    if pick:
        _require(isinstance(pick, str) and KEY.fullmatch(pick))
        obj['pick'] = pick
    return obj


def _intervals(rows, earliest, now, allow_open):
    _require(isinstance(rows, list) and len(rows) <= 8)
    result = []
    limit = now
    for pair in rows:
        _require(isinstance(pair, list) and len(pair) == 2)
        a, b = pair
        _int(a, earliest, limit)
        if b is None:
            _require(allow_open and not result)
        else:
            _int(b, a, limit)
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
    return dict(version=1, generated=at, state='test' if test else 'live', self=own,
                monitor=status, receivers=stations, partial=partial)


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


class _Client:
    def __init__(self, base, source, stop, identity):
        self.base, self.source, self.stop, self.identity = base, source, stop, identity
        self.own = hashlib.sha256(identity[1].encode('ascii')).hexdigest()[:12]
        self.rtt = self.preferred = self.last_pick = None
        self.until = 0
        self.maps = {}
        self.doc = _empty('connecting')

    def __call__(self, pick_id=None):
        if self.stop.is_set() or username(self.base) != self.identity[0]:
            return _empty('off')
        doc = self.doc
        if doc['state'] == 'live' and not -5 <= time.time() - doc['generated'] < 30:
            return _empty('unavailable')
        if isinstance(pick_id, str) and KEY.fullmatch(pick_id):
            self.preferred, self.until = pick_id, time.monotonic() + 12
        return doc

    def refresh(self):
        peers = [r['id'] for r in self.doc['receivers'] if r['id'] != self.own and r['healthy']]
        target = self.preferred if time.monotonic() < self.until else None
        pick = _choose(peers, self.maps, target, self.last_pick)
        packet = _pulse(self.identity[0], _read(self.source), time.time(), self.rtt, pick)
        data, self.rtt = _request(self.base, self.identity, packet, self.stop)
        self.doc = _snapshot(data, self.own, packet, self.maps, int(time.time()))
        self.last_pick = pick
        return 5 if len(self.doc['receivers']) > 1 else 10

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
    return _snapshot(reply, own, pulse, maps, now, test=True)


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
        'Community privacy': set(packet) == {'name', 'healthy', 'aircraft', 'rows', 'rtt', 'view'}
                             and set(packet['rows'][0]) == {'hex', 'flight', 'lat', 'lon', 'seen',
                                                            'gs', 'track', 'alt_baro'}
                             and 'private' not in json.dumps(packet)
                             and not _pulse('WingNorth', dict(now=now-45, aircraft=[sample]), now)['rows'],
    }
