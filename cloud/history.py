"""Seven days of receiver health. All times are UTC seconds at the server.

A receiver is reachable for 30 seconds after each accepted heartbeat. Detector
health is a separate signal. A break in server observations is unknown for all
stations. After a break, allow a new heartbeat before assigning any downtime.
"""
import re
import sqlite3
import threading


WEEK = 7 * 86400
GRACE = 30
GAP = 15
BUCKETS = {1: 10, 24: 240, 168: 1800}
LIMIT = 64
RECENT = 32


def _time(t):
    if type(t) is not int or not 0 <= t < 253402300800:
        raise ValueError('Use UTC seconds.')
    return t


def _silence(row, now):
    """Unfinished intervals following the last response or monitor restart."""
    wait = row['waiting']
    expiry = (row['last'] if wait is None else wait) + GRACE
    if wait is not None and now > wait:
        yield 1, wait, min(expiry, now)
    if now > expiry:
        yield 0, expiry, now


def _percent(span, down, missing):
    if span <= 0 or missing:
        return None
    if down == 0:
        return 100.0
    if down == span:
        return 0.0
    return min(99.99, max(0.01, round(100 * (span-down) / span, 2)))


def _distribute(totals, start, end, first, step):
    """Spread exact half-open interval durations across UTC buckets."""
    while start < end:
        index = (start-first) // step
        until = min(end, first+(index+1)*step)
        totals[index] += until-start
        start = until


class History:
    """A single relay process may use this instance from several threads."""
    def __init__(self, path):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        # Bound the write-ahead log even on small installations.
        self._db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA wal_autocheckpoint=512;
            CREATE TABLE IF NOT EXISTS monitor(
                id INTEGER PRIMARY KEY CHECK(id=1), stamp INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS stations(
                name TEXT PRIMARY KEY, since INTEGER NOT NULL, last INTEGER NOT NULL,
                rtt INTEGER, healthy INTEGER, aircraft INTEGER, waiting INTEGER);
            CREATE TABLE IF NOT EXISTS periods(
                name TEXT NOT NULL, missing INTEGER NOT NULL,
                start INTEGER NOT NULL, end INTEGER NOT NULL,
                PRIMARY KEY(name, start)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS latency(
                name TEXT, step INTEGER, stamp INTEGER, total INTEGER, n INTEGER,
                PRIMARY KEY(name,step,stamp)) WITHOUT ROWID;
        """)
        self._pruned = None

    def close(self):
        with self._lock:
            self._db.close()

    def _seal(self, row, until):
        for missing, start, end in _silence(row, until):
            self._db.execute('INSERT INTO periods VALUES(?,?,?,?)',
                             (row['name'], missing, start, end))

    def _advance(self, now):
        db = self._db
        previous = db.execute('SELECT stamp FROM monitor').fetchone()
        if previous is not None:
            prior = previous[0]
            if prior-GAP <= now <= prior:
                # Request timestamps captured just before a concurrent tick.
                return prior
            if now < prior:
                # A large clock correction invalidates future observations.
                # Discard affected buckets and wait for fresh heartbeats.
                db.execute('DELETE FROM periods WHERE start>=?', (now,))
                db.execute('UPDATE periods SET end=? WHERE end>?', (now, now))
                db.execute('DELETE FROM latency WHERE stamp+step>?', (now,))
                for row in db.execute('SELECT * FROM stations').fetchall():
                    self._seal(row, now)
                db.execute('UPDATE stations SET since=min(since,?),last=min(last,?),waiting=?',
                           (now, now, now))
            elif now-prior > GAP:
                for row in db.execute('SELECT * FROM stations').fetchall():
                    self._seal(row, prior)
                # Empty name is reserved for intervals with no server observation.
                db.execute("INSERT INTO periods VALUES('',1,?,?)", (prior, now))
                db.execute('UPDATE stations SET waiting=?', (now,))
        db.execute('INSERT OR REPLACE INTO monitor VALUES(1,?)', (now,))
        if self._pruned is None or not 0 <= now-self._pruned < 900:
            db.execute('DELETE FROM periods WHERE end<=?', (now-WEEK,))
            db.execute('DELETE FROM stations WHERE last<=?', (now-WEEK,))
            for hours, step in BUCKETS.items():
                db.execute('DELETE FROM latency WHERE step=? AND stamp+step<=?',
                           (step, now-hours*3600))
            self._pruned = now
        return now

    def tick(self, now):
        """Call every five seconds even with no receivers connected."""
        with self._lock, self._db:
            self._advance(_time(now))

    def pulse(self, name, now, rtt_ms, healthy, aircraft):
        """Record one authenticated heartbeat, using server time."""
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,47}', name):
            raise ValueError('Invalid receiver name.')
        if healthy is not None and type(healthy) is not bool:
            raise ValueError('Invalid decoder state.')
        for value, high in ((rtt_ms, 60000), (aircraft, 100000)):
            if value is not None and (type(value) is not int or not 0 <= value <= high):
                raise ValueError('Invalid receiver reading.')
        with self._lock, self._db as db:
            now = self._advance(_time(now))
            row = db.execute('SELECT * FROM stations WHERE name=?', (name,)).fetchone()
            if row is None:
                if db.execute('SELECT count(*) FROM stations').fetchone()[0] >= LIMIT:
                    raise ValueError('Receiver limit reached.')
            else:
                self._seal(row, now)
            db.execute('INSERT OR REPLACE INTO stations VALUES(?,?,?,?,?,?,NULL)',
                       (name, row['since'] if row else now, now, rtt_ms, healthy, aircraft))
            if rtt_ms is not None:
                db.executemany("""
                    INSERT INTO latency VALUES(?,?,?,?,1)
                    ON CONFLICT(name,step,stamp) DO UPDATE SET
                        total=total+excluded.total,n=n+1
                """, [(name, s, now-now%s, rtt_ms) for s in BUCKETS.values()])

    def _report(self, row, gaps, cut, now, step):
        name, last, wait = row['name'], row['last'], row['waiting']
        lower = max(cut, row['since'])
        first = lower-lower%step
        stamps = range(first, now+1, step)
        down, unknown = [0]*len(stamps), [0]*len(stamps)
        outage = []
        for start, end in gaps:
            _distribute(unknown, max(start,lower), end, first, step)
        for missing, start, end in self._db.execute(
                'SELECT missing,start,end FROM periods WHERE name=? AND end>? ORDER BY start',
                (name, lower)):
            start = max(start, lower)
            _distribute(unknown if missing else down, start, end, first, step)
            if not missing:
                outage.append([start, end])
        for missing, start, end in _silence(row, now):
            _distribute(unknown if missing else down, max(start,lower), end, first, step)
        deadline = (last if wait is None else wait)+GRACE
        if now >= deadline:
            outage.append([max(deadline,lower), None])
        rtts = {stamp:round(total/n, 1) for stamp, total, n in self._db.execute(
            'SELECT stamp,total,n FROM latency WHERE name=? AND step=? AND stamp>=?',
            (name, step, first))}
        series = []
        for i, stamp in enumerate(stamps):
            span = min(stamp+step, now)-max(stamp,lower)
            series.append([stamp, rtts.get(stamp), _percent(span, down[i], unknown[i])])
        missing_s, down_s = sum(unknown), sum(down)
        online = wait is None and now < deadline
        return dict(name=name, since=row['since'], last=last, online=online,
                    awaiting=wait is not None and now < deadline,
                    healthy=bool(row['healthy']) if online and row['healthy'] is not None else None,
                    aircraft=row['aircraft'] if online else None, rtt_ms=row['rtt'] if online else None,
                    uptime=_percent(now-lower, down_s, missing_s),
                    monitored_s=now-lower-missing_s, down_s=down_s, unknown_s=missing_s,
                    outages=outage[:-RECENT-1:-1], series=series)

    def snapshot(self, now, hours=24):
        """Return newest incidents first and time series from oldest to newest."""
        if type(hours) is not int or hours not in BUCKETS:
            raise ValueError('Select 1, 24 or 168 hours.')
        with self._lock, self._db as db:
            now = self._advance(_time(now))
            cut, step = now-hours*3600, BUCKETS[hours]
            gaps = [[max(cut, start), end] for start, end in db.execute(
                "SELECT start,end FROM periods WHERE name='' AND end>? ORDER BY start DESC", (cut,))]
            stations = db.execute('SELECT * FROM stations WHERE last>? ORDER BY name COLLATE NOCASE',
                                  (now-WEEK,)).fetchall()
            return dict(generated=now, hours=hours, bucket_s=step,
                        monitor_gaps=gaps[:RECENT],
                        receivers=[self._report(row, gaps, cut, now, step) for row in stations])
