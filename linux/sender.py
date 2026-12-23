"""Share direct live USB aircraft messages only with explicit full-stream consent.

V2 records hold UTC microseconds at socket read, the original Beast signal byte
and the 14-byte Mode S message. Nothing is saved or replayed from disk.
"""
from collections import deque
import hashlib
import http.client
from pathlib import Path
import re
import secrets
import socket
import stat
import struct
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'image')]
import feeders
import contribute
from relay_identity import RelayConnection

HOST, CERTIFICATE = contribute.HOST, contribute.CERTIFICATE
BASE = None
RECORD = struct.Struct('>QB14s')
PERIOD = 3
LIMIT = 4096
PENDING = 4
MAX_WAIT = 9
SESSION = secrets.token_hex(8)


def enabled():
    try:
        if BASE is None or BASE.is_symlink():
            return False
        for name in ('configured', 'share-enabled', 'share-full-v2'):
            info = (BASE / name).lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                return False
        return True
    except OSError:
        return False


def available():
    return bool(HOST and CERTIFICATE) and not HOST.endswith('.invalid')


def submit(body, deadline=None):
    """Use only the pinned relay. Check consent again after blocking operations."""
    if (not available() or not 0 < len(body) <= LIMIT * RECORD.size
            or len(body) % RECORD.size):
        return False
    # Monotonic time can pause during system suspend. Never send an old
    # batch on wake even if its queue deadline has not elapsed.
    expires = RECORD.unpack_from(body)[0] + (PERIOD + MAX_WAIT) * 1_000_000
    if not enabled():
        return False
    try:
        username = feeders.active_username(BASE)
    except (OSError, ValueError):
        return False

    def allowed():
        try:
            return (enabled() and (deadline is None or time.monotonic() < deadline)
                    and time.time_ns() // 1000 < expires and feeders.active_username(BASE) == username)
        except (OSError, ValueError):
            return False

    if not allowed():
        return False
    conn = RelayConnection(HOST, CERTIFICATE, timeout=6)
    headers = {'Content-Type': 'application/octet-stream'}
    if username:
        headers.update({'X-Airspace-Username': username, 'X-Airspace-Session': SESSION})
    try:
        conn.connect()
        if not allowed():
            return False
        conn.request('POST', '/v2/ticket', hashlib.sha256(body).digest(), headers)
        with conn.getresponse() as response:
            if response.status != 200:
                return False
            ticket = response.read(65)
            if not re.fullmatch(rb'[a-f0-9]{64}', ticket):
                return False
        if not allowed():
            return False
        if conn.sock is None:
            conn.connect()
        if not allowed():
            return False
        conn.request('POST', '/v2/submit', body,
                     {**headers, 'X-Upload-Ticket': ticket.decode('ascii')})
        with conn.getresponse() as response:
            return 200 <= response.status < 300
    finally:
        conn.close()


class Uploader:
    """One worker, four pending batches. The Beast reader never waits for HTTPS."""
    def __init__(self):
        self.pending = deque()
        self.ready = threading.Condition()
        self.closed = False
        self.dropped = 0
        self.skip_until = 0
        self.worker = threading.Thread(target=self._run, daemon=True)
        self.worker.start()

    def offer(self, body):
        with self.ready:
            now = time.monotonic()
            if self.closed or not body:
                return
            if now < self.skip_until:
                self.dropped += len(body) // RECORD.size
                return
            if len(self.pending) == PENDING:
                self.dropped += len(self.pending.popleft()[1]) // RECORD.size
            self.pending.append((now + MAX_WAIT, body))
            self.ready.notify()

    def close(self):
        with self.ready:
            self.closed = True
            self.pending.clear()
            self.ready.notify()

    def _run(self):
        delay = PERIOD * 2
        while True:
            with self.ready:
                self.ready.wait_for(lambda: self.closed or self.pending)
                if self.closed:
                    return
                deadline, body = self.pending.popleft()
                if time.monotonic() >= deadline:
                    self.dropped += len(body) // RECORD.size
                    continue
                dropped, self.dropped = self.dropped, 0
            if dropped:
                print(f'Live sharing skipped {dropped} messages while busy or offline.')
            try:
                ok = submit(body, deadline)
            except (OSError, http.client.HTTPException, ValueError):
                ok = False
            if ok:
                with self.ready:
                    recovered = self.skip_until
                    self.skip_until = 0
                if recovered:
                    print('Live sharing restored.')
                delay = PERIOD * 2
            else:
                with self.ready:
                    self.skip_until = time.monotonic() + delay
                    self.dropped += sum(len(data) // RECORD.size for _, data in self.pending)
                    self.pending.clear()
                print(f'Live sharing failed. Discarding the batch and skipping uploads for {delay}s.')
                delay = min(300, delay * 2)


def capture(source, uploads):
    stream = contribute.BeastFrames()
    batch = bytearray()
    end = time.monotonic() + PERIOD
    check = previous = 0

    def flush():
        if batch:
            uploads.offer(bytes(batch))
            batch.clear()

    try:
        while True:
            tick = time.monotonic()
            if tick >= check:
                if not enabled():
                    return
                check = tick + 1
            if tick >= end:
                flush()
                end = tick + PERIOD
            source.settimeout(min(1, end - tick))
            try:
                chunk = source.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                return
            timestamp = time.time_ns() // 1000
            # A wall-clock adjustment must not create a decreasing batch.
            if timestamp < previous:
                flush()
            previous = timestamp
            for raw in stream.feed(chunk):
                frame = bytes(raw[7:])
                if contribute.direct(frame):
                    batch.extend(RECORD.pack(timestamp, raw[6], frame))
                    if len(batch) == LIMIT * RECORD.size:
                        flush()
                        end = time.monotonic() + PERIOD
    finally:
        if enabled():
            flush()


def main(port):
    if not available() or not enabled():
        return
    uploads = Uploader()
    delay = 1
    try:
        while enabled():
            start = time.monotonic()
            try:
                with socket.create_connection(('127.0.0.1', port), timeout=3) as source:
                    capture(source, uploads)
            except OSError:
                pass
            if time.monotonic() - start >= PERIOD:
                delay = 1
            if enabled():
                time.sleep(delay)
                delay = min(30, delay * 2)
    finally:
        uploads.close()


if __name__ == '__main__':
    BASE = Path(sys.argv[1])
    main(int(sys.argv[2]))
