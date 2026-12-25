"""Bounded, on-demand local radio monitor. Never passed to the community client."""
from collections import OrderedDict, deque
from pathlib import Path
import socket
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'source/recording'))
from radio import BeastFrames


class Recent:
    """Local dashboard only. Independent of the archive and optional community feed."""
    WINDOW = 90_000_000
    CAP = 512

    def __init__(self):
        self.planes = OrderedDict()
        self.lock = threading.Lock()

    @staticmethod
    def callsign(data):
        if 1 <= (data[4] >> 3) <= 4:
            code = int.from_bytes(data[5:11], "big")
            letters = ((code >> shift) & 63 for shift in range(42, -1, -6))
            return "".join(chr(64+x) if 1 <= x <= 26 else chr(x) if 48 <= x <= 57
                           else " " for x in letters).strip()
        return ""

    def add(self, frame, stamp):
        # Direct DF17 and DF18 CF0/1 only. The complete capture still keeps
        # all other DF18 control fields for archive inspection.
        data = frame[7:]
        if data[0] >> 3 != 17 and data[0] not in (144, 145):
            return
        address = ("~" if data[0] == 145 else "") + data[1:4].hex().upper()
        flight = self.callsign(data)
        row = [stamp, frame[6], data.hex().upper()]
        with self.lock:
            plane = self.planes.pop(address, None)
            if not plane or not 0 <= stamp - plane["last"] <= self.WINDOW:
                plane = dict(hex=address, flight="", first=stamp, count=0, rows=deque(maxlen=20))
            plane["last"] = stamp
            plane["count"] += 1
            plane["flight"] = flight or plane["flight"]
            plane["rows"].appendleft(row)
            self.planes[address] = plane
            if len(self.planes) > self.CAP:
                self.planes.popitem(last=False)

    def snapshot(self, connected, now):
        result = []
        with self.lock:
            for key, plane in list(self.planes.items()):
                if plane["last"] < now - self.WINDOW or plane["last"] > now + 5_000_000:
                    del self.planes[key]
                elif connected:
                    result.append(dict(plane, rows=[row for row in plane["rows"]
                                                   if row[0] >= now - self.WINDOW]))
        return dict(version=1, own=True, generated=now//1_000_000, aircraft=result,
                    state=("connected" if result else "listening") if connected else "offline")


class Reader:
    """One local connection per receiver, idle when the radio pane isn't being read."""
    def __init__(self, port, stop):
        self.port = port
        self.stop = stop
        self.data = Recent()
        self.until = 0
        self.observed = False
        self.data_ready = threading.Event()
        self.connected = False
        self.worker = None
        self.lock = threading.Lock()

    def snapshot(self):
        with self.lock:
            self.until = time.monotonic() + 24
            if not self.worker or not self.worker.is_alive():
                self.data_ready.clear()
                self.worker = threading.Thread(target=self._run, name='owner-radio', daemon=True)
                self.worker.start()
        self.data_ready.wait(.45)
        return self.data.snapshot(self.connected, time.time_ns() // 1000)

    def _run(self):
        while not self.stop.is_set() and self.until > time.monotonic():
            frames = BeastFrames()
            try:
                with socket.create_connection(('127.0.0.1', self.port), timeout=2) as source:
                    source.settimeout(1)
                    self.connected = True
                    while not self.stop.is_set() and self.until > time.monotonic():
                        try:
                            chunk = source.recv(65536)
                        except socket.timeout:
                            continue
                        if not chunk:
                            break
                        stamp = time.time_ns() // 1000
                        for frame in frames.feed(chunk):
                            if frame[7] >> 3 == 17 or frame[7] in (144, 145):
                                self.data.add(frame, stamp)
                                if not self.data_ready.is_set():
                                    self.observed = True
                                    self.data_ready.set()
            except OSError:
                pass
            finally:
                self.connected = False
            self.stop.wait(1)
