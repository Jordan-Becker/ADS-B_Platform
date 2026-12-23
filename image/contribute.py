"""Opt-out at setup or run sudo adsb-sharing off to stop.

One 15-second sample at a time. The HTTPS body is a stream of 22-byte
records: unsigned 64-bit big-endian UTC microseconds at local socket read,
then the actual 14-byte aircraft frame. Labeled senders include the chosen
username and a temporary session value in the headers of both requests.
"""
import hashlib
import http.client
import os
from pathlib import Path
import re
import secrets
import socket
import struct
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "source" / "recording"))
from radio import BeastFrames

sys.path.insert(0, str(Path(__file__).resolve().parent))
from relay_identity import RelayConnection, load, valid_username
HOST, CERTIFICATE = load()
PATH = '/v1/submit'
CONFIG = Path('/etc/adsb-platform')
SOURCE = ('127.0.0.1', 30005)
PERIOD = 15
LIMIT = 1024
RECORD = struct.Struct('>Q14s')
SESSION = secrets.token_hex(8)


def username_at(folder):
    flag = folder / 'share-enabled'
    if flag.is_symlink() or not flag.is_file():
        raise ValueError('Missing Community Sharing setting')
    with flag.open('rb') as stream:
        value = stream.read(26)
    # Previously approved cards have an empty flag or a single 1.
    if value in (b'', b'1', b'1\n'):
        return None
    username = value.removesuffix(b'\n').decode('ascii')
    if not valid_username(username):
        raise ValueError('Invalid Community Sharing username')
    return username


def enabled():
    return all((CONFIG / name).is_file() and not (CONFIG / name).is_symlink()
               for name in ('configured', 'share-enabled'))


def available():
    return bool(HOST and CERTIFICATE) and not HOST.endswith('.invalid')


def crc_entry(byte):
    value = byte << 16
    for _ in range(8):
        value = (value << 1) ^ (0x1fff409 if value & 0x800000 else 0)
    return value


CRC = tuple(map(crc_entry, range(256)))


def direct(frame):
    df, cf = frame[0] >> 3, frame[0] & 7
    if not (df == 17 or (df == 18 and cf in (0, 1))):
        return False
    check = 0
    for byte in frame:
        check = ((check << 8) & 0xffffff) ^ CRC[(check >> 16) ^ byte]
    return check == 0


class Sampler:
    def __init__(self):
        # This parser also removes marked MLAT and handles split Beast escapes.
        self.stream = BeastFrames()
        self.planes = {}

    def read(self, chunk, timestamp):
        for raw in self.stream.feed(chunk):
            frame = bytes(raw[7:])  # drop the hardware counter and signal level
            if not direct(frame):
                continue
            # DF18 CF1 uses a separate, non-ICAO address space.
            address = (frame[0] == 0x91, frame[1:4])
            if address not in self.planes:
                if len(self.planes) >= LIMIT:
                    continue
                self.planes[address] = [None, None]
            identification = 1 <= (frame[4] >> 3) <= 4
            self.planes[address][0 if identification else 1] = (timestamp, frame)

    def take(self):
        # Cover each address before adding second samples in a busy window.
        first, extra = [], []
        for identity, other in self.planes.values():
            first.append(identity or other)
            if identity and other:
                extra.append(other)
        self.planes.clear()
        selected = sorted(first + extra[:LIMIT-len(first)])
        return b''.join(RECORD.pack(*item) for item in selected)


def submit(body):
    if not available() or not enabled() or not body:
        return False
    # Only an explicitly chosen nickname may leave the receiver.
    try:
        username = username_at(Path(os.environ.get('CREDENTIALS_DIRECTORY', CONFIG)))
    except (OSError, ValueError):
        return False
    # No ambient HTTP proxy, authentication, cookies or redirects.
    conn = RelayConnection(HOST, CERTIFICATE, timeout=6)
    try:
        conn.connect()
        if not enabled():
            return False
        headers = {'Content-Type': 'application/octet-stream'}
        if username:
            headers['X-Airspace-Username'] = username
            headers['X-Airspace-Session'] = SESSION
        conn.request('POST', '/v1/ticket', hashlib.sha256(body).digest(), headers)
        with conn.getresponse() as response:
            if response.status != 200:
                return False
            ticket = response.read(65)
            if not re.fullmatch(rb'[a-f0-9]{64}', ticket):
                return False
        if not enabled():
            return False
        if conn.sock is None:
            conn.connect()
        if not enabled():
            return False
        conn.request('POST', PATH, body, {**headers, 'X-Upload-Ticket': ticket.decode('ascii')})
        with conn.getresponse() as response:
            return 200 <= response.status < 300
    finally:
        conn.close()


class Uploader:
    """At most one upload. Never queue or retry a failed sample."""
    def __init__(self):
        self.worker = None
        self.skip_until = 0
        self.delay = PERIOD * 2

    def offer(self, body):
        if (not body or time.monotonic() < self.skip_until or
                (self.worker and self.worker.is_alive()) or not enabled()):
            return
        self.worker = threading.Thread(target=self._send, args=(body,), daemon=True)
        self.worker.start()

    def _send(self, body):
        try:
            ok = submit(body)
        except (OSError, http.client.HTTPException, ValueError):
            ok = False
        if ok:
            if self.skip_until:
                print('Shared traffic link restored.')
            self.delay = PERIOD * 2
            self.skip_until = 0
        else:
            if not self.skip_until:
                print('Shared traffic link unavailable. Dropping missed samples.')
            self.skip_until = time.monotonic() + self.delay
            self.delay = min(300, self.delay * 2)


def capture(source, uploads):
    window = Sampler()
    source.settimeout(1)
    end = time.monotonic() + PERIOD
    check = 0
    while True:
        tick = time.monotonic()
        if tick >= check:
            if not enabled():
                return
            check = tick + 1
        if tick >= end:
            uploads.offer(window.take())
            end = tick + PERIOD
        try:
            chunk = source.recv(16384)
        except socket.timeout:
            continue
        if not chunk:
            return
        window.read(chunk, time.time_ns() // 1000)


def main():
    if not available():
        return
    uploads = Uploader()
    delay = 1
    while enabled():
        start = time.monotonic()
        try:
            with socket.create_connection(SOURCE, timeout=3) as source:
                capture(source, uploads)
        except OSError:
            pass
        if time.monotonic() - start >= PERIOD:
            delay = 1
        if enabled():
            time.sleep(delay)
            delay = min(delay * 2, 30)


if __name__ == '__main__':
    main()
