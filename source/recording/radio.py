"""Archive individual 1090 MHz DF17 and DF18 frames from the local readsb Beast output.

Files <first_host_epoch_us>.radio.gz contain a gzip stream. Its binary contents:
  bytes 0..7   ASCII SWRADIO1
  bytes 8..15  unsigned big-endian UTC minute start in epoch milliseconds
  remainder    repeated 25-byte records, in TCP input order:
               u32be microseconds into that minute at readout on this host,
               6 original Beast clock bytes, 1 Beast signal-level byte,
               and the original 14 Mode S message bytes.
All frames received in one socket read may share a host timestamp. The hardware
timestamp is the receiver's own counter; it is not a UTC epoch. No duplicate
suppression, resampling or aircraft lookup is performed.
"""
from collections import deque
import logging
import socket
import struct
import threading
import time

MAGIC = b"SWRADIO1"
HEADER = struct.Struct(">8sQ")
OFFSET = struct.Struct(">I")
RECORD_SIZE = 25
MINUTE_US = 60_000_000
MLAT_TIMESTAMP = bytes.fromhex("ff004d4c4154")
log = logging.getLogger("adsb-platform-replay.radio")


def inspect_segment(first_us, payload):
    """Validate envelope and timing, returning (message_count, observed_seconds)."""
    if len(payload) <= HEADER.size or (len(payload) - HEADER.size) % RECORD_SIZE:
        raise ValueError("incomplete raw ADS-B segment")
    magic, minute_ms = HEADER.unpack_from(payload)
    if magic != MAGIC or minute_ms % 60_000 or first_us // MINUTE_US != minute_ms // 60_000:
        raise ValueError("unknown or inconsistent raw ADS-B header")
    first = OFFSET.unpack_from(payload, HEADER.size)[0]
    last = OFFSET.unpack_from(payload, len(payload) - RECORD_SIZE)[0]
    if first_us % MINUTE_US != first or not first <= last < MINUTE_US:
        raise ValueError("raw ADS-B segment has inconsistent timestamps")
    return (len(payload) - HEADER.size) // RECORD_SIZE, (last - first) / 1_000_000


class BeastFrames:
    """Decode escaped 0x33 frames, recovering synchronization at the next marker."""
    def __init__(self):
        self.frame = None
        self.escape = False

    def feed(self, data):
        for byte in data:
            if self.escape:
                self.escape = False
                if byte != 0x1a:
                    self.frame = bytearray() if byte == 0x33 else None
                    continue
            elif byte == 0x1a:
                self.escape = True
                continue
            if self.frame is None:
                continue
            self.frame.append(byte)
            if len(self.frame) == 21:
                frame = self.frame
                self.frame = None
                # Keep the DF18 control bits to distinguish airborne ADS-B (CF0/1)
                # from TIS-B, ADS-R, and other messages on the same channel.
                if frame[7] >> 3 in (17, 18) and frame[:6] != MLAT_TIMESTAMP:
                    yield frame


class Capture:
    def __init__(self, port=30005, segment_limit=4*1024**2, queue_limit=16*1024**2, retry_s=1):
        self.port = port
        self.segment_limit = segment_limit
        self.queue_limit = queue_limit
        self.retry_s = retry_s
        self.stop_requested = threading.Event()
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self._run, name="beast-adsb", daemon=True)
        self.queue = deque()
        self.queue_bytes = 0
        self.partial = bytearray()
        self.first_us = self.last_us = 0
        self.stats = dict(connected=False, source=f"127.0.0.1:{port}", connectedSince=None,
                          lastMessageAt=None, receivedMessages=0, bufferDroppedMessages=0,
                          disconnects=0, lastError=None)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_requested.set()
        self.thread.join()

    def status(self):
        with self.lock:
            return self.stats.copy()

    def drain(self):
        """Detach all complete chunks for the single archive writer."""
        with self.lock:
            ready = list(self.queue)
            self.queue.clear()
            self.queue_bytes = 0
            return ready

    def _flush(self):
        if not self.partial:
            return
        raw = self.partial
        self.partial = bytearray()
        with self.lock:
            if self.queue_bytes + len(raw) <= self.queue_limit:
                self.queue.append((self.first_us, raw))
                self.queue_bytes += len(raw)
            else:
                self.stats["bufferDroppedMessages"] += (len(raw)-HEADER.size)//RECORD_SIZE

    def _consume(self, stream, chunk, stamp):
        minute = stamp // MINUTE_US
        if self.partial and (self.last_us // MINUTE_US != minute or self.last_us > stamp or
                             (stamp > self.last_us and len(self.partial) >= self.segment_limit)):
            self._flush()
        offset = OFFSET.pack(stamp % MINUTE_US)
        count = 0
        for frame in stream.feed(chunk):
            if not self.partial:
                self.partial = bytearray(HEADER.pack(MAGIC, minute * 60_000))
                self.first_us = stamp
            self.partial.extend(offset)
            self.partial.extend(frame)
            count += 1
        if count:
            self.last_us = stamp
            with self.lock:
                self.stats["receivedMessages"] += count
                self.stats["lastMessageAt"] = stamp // 1000

    def _run(self):
        retry = self.retry_s
        while not self.stop_requested.is_set():
            connected = False
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=2) as client:
                    client.settimeout(0.5)
                    connected = True
                    with self.lock:
                        self.stats.update(connected=True, connectedSince=time.time_ns()//1_000_000, lastError=None)
                    stream = BeastFrames()
                    while not self.stop_requested.is_set():
                        try:
                            data = client.recv(65536)
                            if not data:
                                raise ConnectionError("local Beast output closed")
                            retry = self.retry_s
                        except socket.timeout:
                            data = b""
                        self._consume(stream, data, time.time_ns()//1000)
            except OSError as exc:
                with self.lock:
                    changed = self.stats["lastError"] != str(exc)
                    self.stats.update(connected=False, connectedSince=None, lastError=str(exc))
                    if connected:
                        self.stats["disconnects"] += 1
                if changed:
                    log.warning("Local Beast raw capture: %s", exc)
            finally:
                self._flush()
            if self.stop_requested.wait(retry):
                break
            retry = min(15, retry*2)
        with self.lock:
            self.stats.update(connected=False, connectedSince=None)
