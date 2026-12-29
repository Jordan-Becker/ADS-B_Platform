"""Receiver-independent shared traffic. No network listener or upstream requests."""
import json
import math
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
import time

# The single active receiver session registers its own folder. Never accept a
# client-supplied file name, sender ID, IP address or receiver coordinates.
_lock = threading.Lock()
_inputs = {}
_LIMIT = 8 * 1024 * 1024


def prepare(tmp, profile, mode):
    out = tmp / 'shared'
    out.mkdir(mode=0o700)
    source = None if mode in ('stress', 'demo') else profile / 'shared' / 'feed.json'
    _inputs[out] = source
    refresh(out)
    return out


def sanitize(raw):
    if not isinstance(raw, dict) or raw.get('version') != 1:
        raise ValueError('Invalid feed version')
    stamp = raw['generated']
    state = raw['state']
    if (type(stamp) not in (int, float) or not math.isfinite(stamp)
            or not 946684800 <= stamp < 9_000_000_000
            or state not in ('connected', 'listening', 'offline', 'clock')):
        raise ValueError('Invalid timestamp or state')
    planes = raw['aircraft']
    if not isinstance(planes, list) or len(planes) > 8192:
        raise ValueError('Invalid aircraft list')
    public = []
    for aircraft in planes:
        address, flight = aircraft['hex'], aircraft['flight']
        rows = aircraft['rows']
        first, last, count = (aircraft[k] for k in ('first', 'last', 'count'))
        if (not re.fullmatch(r'~?[A-F0-9]{6}', address) or not re.fullmatch(r'[A-Z0-9 ]{0,8}', flight)
                or not isinstance(rows, list) or not 0 < len(rows) <= 20
                or not all(type(x) is int for x in (first, last, count))
                or not 946684800000000 <= first <= last < 9_000_000_000_000_000
                or not len(rows) <= count < 2**53):
            raise ValueError('Invalid aircraft')
        for row in rows:
            if not isinstance(row, list) or len(row) != 3:
                raise ValueError('Invalid message')
            us, level, msg = row
            if (type(us) is not int or not first <= us <= last
                    or level is not None and (type(level) is not int or not 0 <= level <= 255)
                    or not re.fullmatch('[A-F0-9]{28}', msg) or msg[2:8] != address.lstrip('~')):
                raise ValueError('Invalid sample')
            byte = int(msg[:2], 16)
            if not (byte >> 3 == 17 or byte in (144, 145)) or (byte == 145) != address.startswith('~'):
                raise ValueError('Invalid source')
        public.append(dict(hex=address, flight=flight, first=first, last=last, count=count, rows=rows))
    return dict(version=1, generated=stamp, state=state, aircraft=public if state=='connected' else [])


def _read(p):
    if p is None or not p.exists():
        return dict(version=1, generated=int(time.time()), state='listening', aircraft=[])
    if p.parent.is_symlink() or not p.is_file():
        raise ValueError('A local regular file is required')
    with os.fdopen(os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError('Expected a regular file')
        data = stream.read(_LIMIT+1)
    if len(data)>_LIMIT:
        raise ValueError('Feed too large')
    return sanitize(json.loads(data))


def refresh(out):
    if out not in _inputs:
        return
    with _lock:
        try:
            data = _read(_inputs[out])
        except (OSError, TypeError, ValueError, KeyError, OverflowError, RecursionError):
            data = dict(version=1, generated=int(time.time()), state='offline', aircraft=[])
        with tempfile.NamedTemporaryFile(mode='w', dir=out, delete=False) as stream:
            json.dump(data, stream, separators=(',', ':'), allow_nan=False)
        os.replace(stream.name, out / 'recent.json')


def has_source(out):
    # Preserve an explicitly configured local feed in preference to the built-in radio pane.
    source = _inputs.get(out)
    return source is not None and (source.exists() or source.is_symlink())
