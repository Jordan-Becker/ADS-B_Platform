"""Read receiver health and feeder availability from atomic collector snapshots."""
from collections import defaultdict
from datetime import datetime, time, timedelta
import json
import math
from pathlib import Path
import re

DAY = 86400
MINUTES = ('msg_s', 'aircraft', 'range_nm', 'strong_pct', 'gain_db', 'rtl_agc_pct',
           'temp_c', 'cpu_pct', 'sdr_dropped_per_min')
VALID_ID = re.compile(r'[a-zA-Z0-9_.-]{1,48}')


def schema(db):
    """Do not commit here. The service owns the connection and transaction."""
    for query in (
        'CREATE TABLE IF NOT EXISTS sky_hmeta (id INTEGER PRIMARY KEY, revision TEXT)',
        '''CREATE TABLE IF NOT EXISTS sky_hminute (
            ts INTEGER PRIMARY KEY, day TEXT NOT NULL, hr INTEGER NOT NULL,
            rate REAL, aircraft REAL, nm REAL, strong REAL, gain REAL,
            agc REAL, temp REAL, cpu REAL, drops REAL)''',
        'CREATE INDEX IF NOT EXISTS sky_hday ON sky_hminute(day)',
        '''CREATE TABLE IF NOT EXISTS sky_hlink (
            id TEXT, a INTEGER, b INTEGER, state INTEGER, name TEXT,
            lost INTEGER, PRIMARY KEY (id,a)) WITHOUT ROWID''',
        'CREATE INDEX IF NOT EXISTS sky_hend ON sky_hlink(b)',
    ):
        db.execute(query)


def _read(path, limit):
    try:
        if path.is_symlink() or not path.is_file():
            return {}
        with path.open('rb') as f:
            buf = f.read(limit + 1)
        if len(buf) <= limit:
            doc = json.loads(buf)
            if isinstance(doc, dict):
                return doc
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def _midnight(day, zone):
    return int(datetime.combine(day, time(), zone).timestamp())


def _num(v):
    return v if type(v) in (float, int) and -1e20 < v < 1e20 and math.isfinite(v) else None


def _minutes(db, path, now, zone):
    try:
        meta = path.stat()
    except OSError:
        return
    rev = f'{meta.st_mtime_ns}:{meta.st_size}:{meta.st_ino}'
    prior = db.execute('SELECT revision FROM sky_hmeta WHERE id=1').fetchone()
    if prior and prior[0] == rev:
        return
    hist = _read(path, 12 << 20)
    fields, rows = hist.get('fields'), hist.get('rows')
    if not isinstance(fields, list) or 'ts' not in fields or not isinstance(rows, list):
        return
    ti = fields.index('ts')
    keys = [fields.index(k) if k in fields else -1 for k in MINUTES]
    last = db.execute('SELECT MAX(ts) FROM sky_hminute WHERE ts <= ?', (now,)).fetchone()[0]
    # Revisit the last few rows, since the collector can amend recent SDR counters.
    cutoff = max(now - 31*DAY, (last or 0) - 360)
    def incoming():
        for row in rows[-11000:]:
            if not isinstance(row, list) or len(row) <= ti:
                continue
            ts = row[ti]
            if type(ts) is not int or ts % 60 or not cutoff <= ts <= now:
                continue
            local = datetime.fromtimestamp(ts, zone)
            yield (ts, local.date().isoformat(), local.hour,
                   *(_num(row[k]) if 0 <= k < len(row) else None for k in keys))
    db.executemany('''INSERT OR REPLACE INTO sky_hminute VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''', incoming())
    db.execute('INSERT OR REPLACE INTO sky_hmeta VALUES(1, ?)', (rev,))


def _links(db, path, now):
    doc = _read(path, 2 << 20)
    stamp = _num(doc.get('ts'))
    if stamp is None or not 0 <= now-stamp <= 20 or not isinstance(doc.get('feeders'), list):
        return
    ts = int(stamp)
    alerts = doc.get('alerts') or {}
    # A stale worker can leave the last status visible in a fresh live.json.
    # The collector explicitly marks its unverified readings in the alert summary.
    unknown = set()
    for key in ('active', 'unknown'):
        items = alerts.get(key) if isinstance(alerts, dict) else None
        for item in items if isinstance(items, list) else ():
            if isinstance(item, dict) and (key == 'unknown' or not item.get('verified')):
                unknown.add(str(item.get('key')))
    for row in doc['feeders'][:64]:
        if not isinstance(row, dict):
            continue
        fid = row.get('id')
        if not isinstance(fid, str) or not VALID_ID.fullmatch(fid):
            continue
        name = str(row.get('name') or fid)[:64]
        link, service = row.get('link'), row.get('service')
        state = -1
        if 'feeder-' + fid not in unknown:
            if service in ('Stopped', 'Failed', 'Missing') or link in ('Offline', 'Disconnected'):
                state = 0
            elif service == 'Running' and link == 'Connected':
                state = 1
        prior = db.execute('SELECT a,b,state FROM sky_hlink WHERE id=? ORDER BY a DESC LIMIT 1',
                           (fid,)).fetchone()
        if prior and prior[1] >= ts:
            continue
        # Only intervals bracketed by two recent, known readings are credited.
        # A transition is timed at the new sample. Unobserved gaps split runs.
        joined = bool(prior and ts-prior[1] <= 55)
        repeated = joined and prior[2] == state
        if repeated or (joined and prior[2] >= 0 and state >= 0):
            db.execute('UPDATE sky_hlink SET b=? WHERE id=? AND a=?', (ts, fid, prior[0]))
        if not repeated:
            lost = int(bool(joined and prior[2] == 1 and state == 0))
            db.execute('INSERT INTO sky_hlink VALUES (?,?,?,?,?,?)', (fid, ts, ts, state, name, lost))


def sample(db, now_s, telemetry_dir_path, zone):
    now = int(now_s)
    root = Path(telemetry_dir_path)
    _links(db, root / 'live.json', now)
    _minutes(db, root / 'history.json', now, zone)
    db.execute('DELETE FROM sky_hlink WHERE b < ?', (now-30*DAY,))
    db.execute('DELETE FROM sky_hminute WHERE ts < ?', (_midnight(datetime.fromtimestamp(now, zone).date()-timedelta(days=29), zone),))


def _daily(db, now, zone):
    keys = ('minutes', 'avg_msg_s', 'peak_msg_s', 'avg_aircraft', 'max_range_nm',
            'peak_temp_c', 'avg_strong_pct', 'drop_minutes', 'drop_checked', 'avg_cpu_pct',
            'rate_minutes', 'peak_aircraft')
    result = {}
    for row in db.execute('''SELECT day,COUNT(*),ROUND(AVG(rate),2),ROUND(MAX(rate),2),
            ROUND(AVG(aircraft),1),ROUND(MAX(nm),2),ROUND(MAX(temp),1),
            ROUND(AVG(strong),3),SUM(CASE WHEN drops>0 THEN 1 ELSE 0 END),
            COUNT(drops),ROUND(AVG(cpu),1),COUNT(rate),ROUND(MAX(aircraft),1)
            FROM sky_hminute WHERE ts<=? GROUP BY day ORDER BY day DESC''', (now,)):
        date = datetime.fromisoformat(row[0]).date()
        start = _midnight(date, zone)
        end = min(_midnight(date + timedelta(days=1), zone), now)
        result[row[0]] = dict(zip(keys, row[1:]), expected=math.ceil((end-start)/60))
    return result


def _gains(db, now):
    # A recorded gain is the last tuner setting in each minute. Exclude startup,
    # minute boundaries with a changed gain, AGC and missing decoder statistics.
    # Equalize traffic mix in pairwise comparisons using shared local-hour/load bins.
    rows = db.execute('''SELECT m.gain,m.hr,CAST(m.aircraft/25 AS INTEGER),
            COUNT(*),AVG(m.rate),AVG(m.aircraft),AVG(m.strong),AVG(m.nm),COUNT(m.nm)
        FROM sky_hminute m
        JOIN sky_hminute p ON p.ts=m.ts-60 AND p.gain=m.gain
        JOIN sky_hminute q ON q.ts=m.ts-120 AND q.gain=m.gain
        WHERE m.ts BETWEEN ? AND ? AND m.gain>=0 AND m.gain<59
          AND m.agc=0 AND p.agc=0 AND q.agc=0 AND m.aircraft>=1
          AND m.strong BETWEEN 0 AND 100 AND m.rate>0
        GROUP BY 1,2,3''', (now-7*DAY, now))
    groups = defaultdict(dict)
    for gain, hour, load, n, rate, ac, strong, nm, n_nm in rows:
        groups[gain][hour, load] = (n, rate, ac, strong, nm, n_nm)
    summary = []
    for gain, slots in groups.items():
        minutes = sum(v[0] for v in slots.values())
        reach = sum(v[5] for v in slots.values())
        item = dict(gain=gain, minutes=minutes,
                    nm=round(sum(v[5]*(v[4] or 0) for v in slots.values())/reach, 1) if reach else None)
        for index, field in enumerate(('rate','aircraft','strong'), 1):
            item[field] = round(sum(v[0]*v[index] for v in slots.values())/minutes, 3)
        summary.append(item)
    summary.sort(key=lambda r: (-r['minutes'], r['gain']))
    # Limit the number of comparisons even if a driver reports continuously varying gain.
    summary = summary[:32]
    pairs = []
    for i, first in enumerate(summary):
        a = first['gain']
        left = groups[a]
        for second in summary[i+1:]:
            b = second['gain']
            right = groups[b]
            keys = left.keys() & right.keys()
            if not keys:
                continue
            weights = {k:min(left[k][0], right[k][0]) for k in keys}
            minutes = sum(weights.values())
            def values(side):
                return [round(sum(side[k][idx]*w for k,w in weights.items())/minutes, 3)
                        for idx in (1,2,3)]
            pairs.append(dict(a=a,b=b,minutes=minutes,hours=len({k[0] for k in keys}),
                              left=values(left),right=values(right)))
    return dict(steps=summary, pairs=pairs, days=7)


def _feeders(db, now):
    # Stream the intervals instead of retaining a full month of transitions in memory.
    windows = (1, 7, 30)
    output = {str(days): {} for days in windows}
    for fid, a, b, state, name, lost in db.execute(
            'SELECT id,a,b,state,name,lost FROM sky_hlink WHERE b>=? AND a<=? ORDER BY id,a',
            (now-30*DAY, now)):
        b = min(b, now)
        for days in windows:
            start = now-days*DAY
            if b < start:
                continue
            rows = output[str(days)]
            if fid not in rows:
                rows[fid] = dict(id=fid, up=0, down=0, losses=0, longest=0,
                                 bins=[[0,0] for _ in range(24)])
            row = rows[fid]
            row.update(name=name, current=state if now-b <= 55 else -1, last=b)
            if state < 0:
                continue
            row['losses'] += int(a >= start and lost)
            cursor = max(a,start)
            if state == 1:
                row['up'] += b-cursor
            else:
                row['down'] += b-cursor
                row['longest'] = max(row['longest'], b-cursor)
            bucket = days*3600
            while cursor < b:
                idx = (cursor-start)//bucket
                stop = min(start+(idx+1)*bucket,b)
                row['bins'][idx][state] += stop-cursor
                cursor = stop
    return {key:sorted(rows.values(), key=lambda x:x['name'].lower())
            for key,rows in output.items()}


def report(db, now_s, zone):
    now = int(now_s)
    return dict(ts=now, today=datetime.fromtimestamp(now, zone).date().isoformat(), daily=_daily(db, now, zone),
                gains=_gains(db, now), feeders=_feeders(db, now))
