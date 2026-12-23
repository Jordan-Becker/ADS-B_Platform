#!/usr/bin/env python3
"""Incrementally index one local receiver. Serve only the five generated JSON reports."""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta

sys.path.insert(0,str(Path(__file__).resolve().parent))
import health
import indexer as ix

def connect(root):
    db=sqlite3.connect(root/'observations.sqlite3')
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA synchronous=NORMAL')
    db.execute('PRAGMA cache_size=-8192')
    db.execute('PRAGMA temp_store=FILE')
    ix.schema(db)
    health.schema(db)
    return db

def compact(obj):
    return json.dumps(obj,separators=(',',':'),allow_nan=False).encode('ascii')

def emit(out,file,body,stream=None):
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=out,delete=False) as f:
            tmp=Path(f.name)
            if stream is None:
                f.write(compact(body))
            else:
                f.write(compact(body)[:-1]+b',"rows":[')
                for i,row in enumerate(stream):
                    if i:f.write(b',')
                    f.write(compact(tuple(row)))
                f.write(b']}')
            os.fchmod(f.fileno(),0o644)
        tmp.replace(out/(file+'.json'))
    finally:
        if tmp:tmp.unlink(missing_ok=True)

def report(db,out,now,station):
    s=ix.state(db)
    today=datetime.fromtimestamp(now,station.local).date()
    aircraft='SELECT hex,type,reg,flight,first,last,visits,CAST(seen_ms/1000 AS INTEGER) seconds,days FROM planes'
    # Keep the preview small. The full list already ships in cards.json, which
    # the Records page fetches only when someone opens the aircraft list.
    leaders=[dict(row) for row in db.execute(aircraft+' WHERE visits>0 ORDER BY visits DESC,days DESC,last DESC,hex LIMIT 5')]
    total=db.execute('SELECT count(*) FROM planes WHERE visits>0').fetchone()[0]
    ranking=dict(version=1,aircraft=total,revision=int(now*1000))
    lines=[dict(row) for row in db.execute('SELECT code,visits FROM lines WHERE visits>0 ORDER BY visits DESC,code')]
    days=[dict(row) for row in db.execute('SELECT * FROM days ORDER BY date')]
    records,validation=ix.verified_report(db,s['records'])
    # Stream the address list rather than building one Python object per aircraft.
    emit(out,'cards',dict(now=ranking['revision']),db.execute(aircraft.replace(' FROM planes',',history FROM planes')+' ORDER BY last DESC,hex'))
    emit(out,'records',dict(aircraft=leaders,airlines=lines,ranking=ranking,days=days,today=today.isoformat(),
                            peaks=s['peaks'],records=records,validation=validation))
    # Each cell appears once with three independent time-window counts.
    fmt=lambda n:(today-timedelta(days=n-1)).isoformat()
    rows=db.execute("""SELECT x,y,band,SUM(CASE WHEN date=? THEN n ELSE 0 END),
           SUM(CASE WHEN date>=? THEN n ELSE 0 END),SUM(n) FROM heat
           WHERE +date BETWEEN ? AND ? GROUP BY x,y,band""",
           (fmt(1),fmt(7),fmt(30),fmt(1)))
    emit(out,'heat',dict(size=4,today=fmt(1)),rows)

def advance_index(db,registry,now,archive,limit,seconds,station):
    before=ix.state(db)
    newer,older,more=ix.pending(archive,before,limit)
    if not (newer or older):
        if before['bad_days']!=ix.state(db)['bad_days']:
            with db:db.execute('INSERT OR REPLACE INTO state VALUES (1,?)',(json.dumps(before),))
        return False,False
    batch=ix.Batch(db,registry,now,station)
    batch.s['bad_days']=before['bad_days']
    deadline=time.monotonic()+seconds
    for reverse,items in [(False,newer),(True,older)]:
        for i,entry in enumerate(items):
            batch.ingest(entry,reverse)
            if time.monotonic()>deadline:
                more=True
                break
        if time.monotonic()>deadline:break
    with db:batch.save()
    return True,more

def advance_records(db,archive,limit,deadline,station):
    batch=ix.Verified(db,station)
    s=batch.s
    count=len(s['bad_days'])
    # Retain one lookbehind for the rare case where the newest segment
    # contains a single frame. It will be counted only on its own turn.
    newer,older,more=ix.pending(archive,s,limit+int(batch.initial))
    if not (newer or older):
        if not s['ready'] or s['building'] or len(s['bad_days'])!=count:
            with db:batch.save(False)
            return True,False
        return False,False
    # Always process the most recent arrivals before the historical pass.
    for reverse,items in [(False,newer),(True,older)]:
        for i,entry in enumerate(items):
            batch.ingest(entry,reverse)
            if time.monotonic()>=deadline or i+1>=limit:
                prior=items[i+1] if reverse and i+1<len(items) else None
                with db:batch.save(True,prior)
                return True,True
    with db:batch.save(more)
    return True,more

def advance(db,registry,now,archive,station,limit=120,seconds=7):
    deadline=time.monotonic()+seconds
    changed,more=advance_index(db,registry,now,archive,limit,seconds*.45,station)
    checked,pending=advance_records(db,archive,limit,deadline,station)
    return changed or checked,more or pending

def run(args, db, station, stop):
    # Demo and stress must never identify simulated addresses with real aircraft.
    roots = args.registry
    if args.demo and not roots:
        roots = []
    registry = ix.Registry(roots)
    check = publish = telemetry = 0
    refresh = time.monotonic() + 86400
    issue = ''
    more = True
    dirty = False
    revision = 0
    last_day = None
    while True:
        # The supervisor stops the recorder first. Collect the final flushed
        # segment once, then leave any unfinished backfill for the next run.
        final = stop.is_set()
        now = int(time.time())
        tick = time.monotonic()
        today = datetime.fromtimestamp(now, station.local).date()
        if tick >= refresh:
            registry.refresh()
            refresh = tick + 86400
        if final or tick >= telemetry or today != last_day:
            with db:
                health.sample(db, now, args.telemetry, station.local)
            emit(args.public, 'health', health.report(db, now, station.local))
            telemetry = tick + 29
        if final or tick >= check:
            try:
                if shutil.disk_usage(args.state).free < (256 if args.demo else 384) * 1024**2:
                    issue = 'Index paused · low disk space'
                    more = False
                else:
                    changed, more = advance(db, registry, now, args.archive, station,
                                            limit=16 if final or not revision else 120,
                                            seconds=1 if final else 2 if not revision else 4)
                    dirty |= changed
                    issue = ''
            except ix.BAD as exc:
                if not issue:
                    print('Playback index unavailable:', type(exc).__name__, flush=True)
                issue = 'Waiting for Playback archive'
                more = False
            check = time.monotonic() + (0.3 if more else 4 if args.demo else 14)
        if today != last_day or (dirty and (final or tick >= publish or not more)) or now - revision >= 600:
            report(db, args.public, now, station)
            dirty = False
            last_day = today
            revision = now
            publish = tick + 45
        s = ix.state(db)
        emit(args.public, 'status', dict(
            ts=now, version=1, revision=revision, first=s['first'], last=s['last'],
            segments=s['segments'], skipped=s['skipped'], bad_days=len(s['bad_days']),
            building=more, issue=issue))
        if final:
            return
        if args.once and not more:
            if issue:
                raise RuntimeError(issue)
            return
        stop.wait(max(.12, min(8, check - time.monotonic(), telemetry - time.monotonic())))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('state', 'public', 'archive', 'telemetry', 'station'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--registry', type=Path, action='append',
                        help='Local tar1090 shard directory. Repeat for additional roots.')
    parser.add_argument('--demo', action='store_true', help='Use only explicit synthetic metadata')
    parser.add_argument('--once', action='store_true', help='Index available recordings and exit')
    args = parser.parse_args()
    settings = ix.read(args.station, 1 << 20)
    station = ix.Station(settings['lat'], settings['lon'], settings['tz'])
    for folder, mode in ((args.state, 0o700), (args.public, 0o755)):
        if folder.is_symlink():
            parser.error('Use real folders for index state and reports.')
        folder.mkdir(mode=mode, parents=True, exist_ok=True)
    if args.public.resolve() == args.state.resolve():
        parser.error('Keep the private index separate from published reports.')
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    db = connect(args.state)
    try:
        run(args, db, station, stop)
    finally:
        db.close()


if __name__ == '__main__':
    main()
