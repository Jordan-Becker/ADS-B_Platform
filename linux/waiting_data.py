"""Read-only dashboard snapshots for a new, receiver-free viewer session."""
from datetime import datetime, timezone
import json
import time
from zoneinfo import ZoneInfo


def prepare(files, station):
    """Populate the viewer's fresh scratch directories before serving requests.

    Timestamps mark snapshot creation only. Absent observations stay absent,
    including signal, traffic, CPU and storage readings.
    """
    now = int(time.time())
    zone = timezone.utc if station['tz'] == 'UTC' else ZoneInfo(station['tz'])
    today = datetime.fromtimestamp(now, zone).date().isoformat()

    def emit(folder, name, **data):
        root = files[folder]
        root.mkdir(parents=True, exist_ok=True)
        # An incorrect path must never replace an existing station snapshot.
        with (root / (name + '.json')).open('x', encoding='utf-8') as stream:
            json.dump(dict(waiting=True, **data), stream, allow_nan=False)

    # Station settings and the Links page were staged by build.stage.
    emit('source', 'receiver', lat=station['lat'], lon=station['lon'])
    emit('source', 'aircraft', now=now, aircraft=[])
    emit('source', 'stats')
    emit('telemetry', 'live', ts=now, site=station, radio={}, feeders=[],
         system={'usb_expected': False}, alerts={'active': []})
    emit('telemetry', 'history', ts=now, fields=['ts'], rows=[], fan_starts=[])
    emit('telemetry', 'events', ts=now, events=[])
    empty_bins = [None] * 36
    emit('telemetry', 'coverage', ts=now, day=today, bin_deg=10,
         today=empty_bins, site=empty_bins, today_best=None, site_best=None)

    emit('monitor', 'status', version=1, updated=now, state='waiting', lastSample=None)
    emit('events', 'index', version=1, updated=now, total=0, pageSize=50,
         maxPage=0, latest=[], summary={'range_count': 0, 'emergency_count': 0})
    emit('archive', 'index', version=1, days=[], radioDays=[], bytes=0,
         first=None, last=None)
    emit('shared', 'recent', version=1, generated=now, state='listening', aircraft=[])

    # cards.js owns the catalog. Empty rows leave every type undiscovered.
    emit('spotter', 'cards', now=now * 1000, rows=[])
    emit('spotter', 'heat', today=today, size=4, rows=[])
    emit('spotter', 'status', version=1, ts=now, revision=now, first=None, last=None,
         segments=0, skipped=0, bad_days=0, building=False, issue='')
    emit('spotter', 'records', today=today, aircraft=[], airlines=[], days=[],
         peaks={}, records={}, validation={'version': 1, 'ready': False})
    emit('spotter', 'health', ts=now, today=today, daily={},
         gains={'steps': [], 'pairs': [], 'days': 7},
         feeders={'1': [], '7': [], '30': []})
