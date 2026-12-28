#!/usr/bin/env python3
"""Send a private ADS-B receiver heartbeat at the Cloudflare Worker's requested interval.

Keep the JSON config private (chmod 600 on the Pi). Set url to your Worker's
HTTPS origin, token to the receiver's 64 lowercase hex characters, and optionally
aircraft_path to a local readsb aircraft.json. Python 3.9+, standard library only.
"""
import argparse
from dataclasses import dataclass, field
import http.client
import json
import os
from pathlib import Path
import re
import signal
import stat
import sys
import threading
import time
from typing import Optional


FALLBACK = 5
TIMEOUT = 5
MAX_INTERVAL = 120
MAX_RETRY = 60
MAX_BYTES = 8 * 1024 * 1024
LABEL = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
ORIGIN = re.compile(rf'https://({LABEL}\.{LABEL}\.workers\.dev)/?')


@dataclass(frozen=True)
class Config:
    host: str
    token: str = field(repr=False)
    aircraft_path: Optional[str] = None


def load_config(path):
    # Accept UTF-8 with or without the BOM sometimes written on Windows.
    data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict) or data.keys() - {'url', 'token', 'aircraft_path'}:
        raise ValueError('Unexpected config format.')
    url, token, source = (data.get(key) for key in ('url', 'token', 'aircraft_path'))
    origin = isinstance(url, str) and ORIGIN.fullmatch(url)
    if not origin or not isinstance(token, str) or not re.fullmatch('[0-9a-f]{64}', token):
        raise ValueError('Invalid Worker origin or token.')
    if source is not None and (not isinstance(source, str) or not source.strip() or '\x00' in source):
        raise ValueError('Invalid aircraft_path.')
    return Config(origin.group(1), token, source)


def decoder(path, now):
    """Return readsb health and distinct aircraft heard in the last minute."""
    if path is None:
        return None, None
    try:
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        with os.fdopen(os.open(path, flags), 'rb') as src:
            if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
                return False, None
            data = src.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return False, None
        doc = json.loads(data)
        if not isinstance(doc, dict) or not isinstance(doc.get('aircraft'), list):
            return False, None
        stamp = doc.get('now')
        if type(stamp) not in (float, int) or not now - 15 <= stamp <= now + 5:
            return False, None
        max_age = 60 - max(0, now - stamp)
        fresh = set()
        for row in doc['aircraft']:
            if not isinstance(row, dict):
                continue
            age, code = row.get('seen'), row.get('hex')
            if (type(age) in (float, int) and 0 <= age <= max_age
                    and isinstance(code, str) and re.fullmatch(r'~?[a-fA-F0-9]{6}', code)):
                fresh.add(code.lower())
                if len(fresh) == 100000:
                    break
        return True, len(fresh)
    except (OSError, ValueError, RecursionError):
        return False, None


def interval_seconds(response):
    # An older Worker has no interval header. Reject duplicate, non-integral
    # or out-of-range values before using the reply as a timer.
    value = response.getheader('X-ADSB-Interval', '').strip()
    if re.fullmatch('[1-9][0-9]{0,2}', value) and int(value) <= MAX_INTERVAL:
        return int(value)
    return FALLBACK


def pulse(connection, config, previous_rtt):
    healthy, count = decoder(config.aircraft_path, time.time())
    body = json.dumps(dict(rtt_ms=previous_rtt, healthy=healthy, aircraft=count),
                      separators=(',', ':'), allow_nan=False).encode('ascii')
    headers = {'Authorization': 'Bearer ' + config.token, 'Content-Type': 'application/json',
               'X-ADSB-Adaptive': '1'}
    # Exclude DNS, TCP and TLS setup. HTTPConnection does not follow redirects.
    if connection.sock is None:
        connection.connect()
    started = time.monotonic()
    connection.request('POST', '/api/pulse', body=body, headers=headers)
    with connection.getresponse() as response:
        if response.status != 204:
            return response.status, None, healthy, None, None
        interval = interval_seconds(response)
        if response.read(1):  # Drain the empty reply before reusing the connection.
            raise http.client.HTTPException('Unexpected body in 204 response.')
    rtt = round((time.monotonic() - started) * 1000)
    return 204, rtt if 0 <= rtt <= 60000 else None, healthy, interval, started + interval


def run(config, stop, once=False):
    connection = http.client.HTTPSConnection(config.host, timeout=TIMEOUT)
    retry, rtt, online = FALLBACK, None, False
    try:
        while not stop.is_set():
            try:
                status, rtt, healthy, interval, due = pulse(connection, config, rtt)
            except (OSError, http.client.HTTPException, ValueError):
                # Exceptions and remote response text may contain confidential data.
                status = None
            if status != 204:
                connection.close()
                online, rtt = False, None
                if stop.is_set():
                    break
                reason = f'HTTP {status}' if status else 'connection or TLS error'
                if status in (401, 403):
                    reason += ', check receiver pairing'
                print(f'Heartbeat failed ({reason}).', file=sys.stderr, flush=True)
                if once:
                    return 1
                print(f'Retrying in {retry} seconds.', file=sys.stderr, flush=True)
                stop.wait(retry)
                retry = max(retry, min(MAX_RETRY, 2 * retry))
                continue
            if not online:
                print('PASS - Worker acknowledged the heartbeat.', flush=True)
                if healthy is False:
                    print('Decoder data unavailable or stale. Check the readsb file.', flush=True)
            if once:
                return 0
            # Anchor to each actual POST start. A slow handshake or late
            # response cannot queue up missed sends or compress later periods.
            online, retry = True, max(FALLBACK, interval)
            stop.wait(max(0, due - time.monotonic()))
    finally:
        connection.close()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True, type=Path, help='Private receiver JSON file')
    parser.add_argument('--once', action='store_true', help='Try one heartbeat and exit')
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
    except (OSError, ValueError, RecursionError):
        parser.error('Check the config file, HTTPS Worker URL, receiver token and optional aircraft_path.')
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    return run(config, stop, args.once)


if __name__ == '__main__':
    sys.exit(main())
