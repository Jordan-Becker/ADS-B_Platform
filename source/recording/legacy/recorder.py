#!/usr/bin/python3
"""Capture readsb snapshots in immutable minute-sized gzip files for ADS-B Platform."""
import argparse
import bisect
import datetime as dt
import fcntl
import gzip
import itertools
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import signal
import tempfile
import threading
import time
import zlib

GIB = 1024**3
FIELDS = ["hex", "flight", "lat", "lon", "alt", "gs", "track", "seen", "seen_pos", "source"]
IDENT = re.compile(r"~?[0-9a-f]{6}")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
CHUNK = re.compile(r"(\d{12,14})\.json\.gz")
MAX_JSON = 16 * 1024**2
MAX_CHUNK = 96 * 1024**2
log = logging.getLogger("adsb-platform-replay")


def numeric(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


def within(value, lo, hi):
    value = numeric(value)
    return value if value is not None and lo <= value <= hi else None


def source_of_position(aircraft):
    for key in ("mlat", "tisb"):
        fields = aircraft.get(key)
        if isinstance(fields, list) and ("lat" in fields or "lon" in fields):
            return key
    kind = aircraft.get("type")
    if isinstance(kind, str):
        for src in ("adsb", "adsr", "mlat", "tisb"):
            if kind == src or kind.startswith(src + "_"):
                return src
        return "other"
    return "unknown"


def normalize(document, wall_seconds):
    """Use the decoder's source time, preserving zero values and unknown positions."""
    if not isinstance(document, dict) or not isinstance(document.get("aircraft"), list):
        return None
    now = numeric(document.get("now"))
    if now is None or now < 1_000_000_000 or not -5 <= wall_seconds - now <= 25:
        return None
    rows = []
    for aircraft in document["aircraft"]:
        if not isinstance(aircraft, dict):
            continue
        hexid = aircraft.get("hex")
        if not isinstance(hexid, str) or not IDENT.fullmatch(hexid.lower()):
            continue
        seen = within(aircraft.get("seen"), 0, 30)
        if seen is None:
            continue
        age = within(aircraft.get("seen_pos"), 0, 86400)
        lat = within(aircraft.get("lat"), -90, 90)
        lon = within(aircraft.get("lon"), -180, 180)
        source = None
        if age is None or age > 30 or lat is None or lon is None:
            lat = lon = None
        else:
            lat, lon = round(lat, 5), round(lon, 5)
            source = source_of_position(aircraft)
        flight = aircraft.get("flight")
        flight = (flight.strip()[:16] or None) if isinstance(flight, str) else None
        alt = aircraft.get("alt_baro")
        if alt != "ground":
            alt = numeric(alt)
        rows.append([hexid.lower(), flight, lat, lon, alt, numeric(aircraft.get("gs")),
                     numeric(aircraft.get("track")), round(seen, 1),
                     round(age, 1) if age is not None else None, source])
    return [int(round(now * 1000)), rows]


def json_bytes(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def sync_directory(folder):
    directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def atomic_write(path, data, durable=False):
    """Unique temp + atomic rename. Sync immutable payloads; indices can be rebuilt."""
    fd, name = tempfile.mkstemp(prefix=".record-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o644)
            stream.write(data)
            if durable:
                stream.flush()
                os.fsync(stream.fileno())
        os.replace(name, path)
        if durable:
            sync_directory(path.parent)
    finally:
        Path(name).unlink(missing_ok=True)


def utc_day(ms):
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).date().isoformat()


def checked_entry(entry, day):
    if not isinstance(entry, list) or len(entry) != 5:
        return False
    start, end, name, size, count = entry
    if not all(type(v) is int for v in (start, end, size, count)):
        return False
    if not 10**11 <= start <= end < 10**14 or min(size, count) < 1:
        return False
    return name == f"{start}.json.gz" and utc_day(start) == day == utc_day(end)


class Archive:
    def __init__(self, root, byte_limit=8*GIB, free_reserve=4*GIB, sample_seconds=10):
        self.root = Path(root)
        self.root.mkdir(mode=0o755, parents=True, exist_ok=True)
        self.byte_limit = byte_limit
        self.free_reserve = free_reserve
        self.sample_seconds = sample_seconds
        self.block = max(4096, os.statvfs(self.root).f_frsize)
        self.days = {}
        self.charged = 0
        self.payload_bytes = 0
        self.unreadable = {}
        self.unreadable_charge = 0
        self.cached_day = None
        self.cached_entries = None
        self.clear_partials(self.root)
        for day_dir in sorted(self.root.iterdir()):
            if DAY.fullmatch(day_dir.name) and not day_dir.is_symlink() and day_dir.is_dir():
                self.reconcile_day(day_dir)
        self.make_room(0)
        self.publish_root()

    @staticmethod
    def clear_partials(folder):
        for partial in folder.glob(".record-*.tmp"):
            if partial.is_file() and not partial.is_symlink():
                partial.unlink()

    def load_day(self, day):
        if self.cached_day == day:
            return self.cached_entries
        try:
            data = json.loads((self.root / day / "index.json").read_bytes())
            entries = data["segments"]
            if (data["version"] != 1 or data["day"] != day or not isinstance(entries, list)
                    or not all(checked_entry(entry, day) for entry in entries)):
                raise ValueError("invalid day manifest")
        except (FileNotFoundError, KeyError, TypeError, ValueError):
            entries = []
        self.cached_day, self.cached_entries = day, entries
        return entries

    def charge(self, size):
        # Segment blocks plus a conservative per-file directory and index allowance.
        return ((size + self.block - 1) // self.block) * self.block + 256

    def update_summary(self, day, entries):
        old = self.days.pop(day, None)
        if old:
            self.charged -= old[2]
            self.payload_bytes -= old[3]
        if entries:
            size = sum(entry[3] for entry in entries)
            charged = sum(self.charge(entry[3]) for entry in entries)
            # Gaps in data do not imply hours of recording at zero bytes/hour.
            duration = sum(min((end-start)/1000 + self.sample_seconds, count*self.sample_seconds)
                           for start, end, _, _, count in entries)
            self.charged += charged
            self.payload_bytes += size
            self.days[day] = (entries[0][0], entries[-1][1], charged, size, duration)

    def recover_entry(self, path, day):
        with gzip.open(path, "rb") as src:
            payload = src.read(MAX_CHUNK + 1)
        if len(payload) > MAX_CHUNK:
            raise ValueError("segment too large")
        data = json.loads(payload)
        frames = data["frames"]
        if data["version"] != 1 or data["fields"] != FIELDS or not frames:
            raise ValueError("unknown segment schema")
        times = [frame[0] for frame in frames]
        entry = [times[0], times[-1], path.name, path.stat().st_size, len(frames)]
        if (not checked_entry(entry, day) or
                any(type(t) is not int or t <= p for p, t in zip(times, times[1:]))):
            raise ValueError("invalid segment times")
        return entry

    def reconcile_day(self, folder):
        day = folder.name
        self.clear_partials(folder)
        known = {entry[2]: entry for entry in self.load_day(day)}
        valid = []
        unreadable = 0
        with os.scandir(folder) as items:
            for item in items:
                if not CHUNK.fullmatch(item.name) or not item.is_file(follow_symlinks=False):
                    continue
                entry = known.get(item.name)
                if entry is None or item.stat().st_size != entry[3]:
                    try:
                        entry = self.recover_entry(Path(item.path), day)
                    except (OSError, EOFError, ValueError, KeyError, IndexError, TypeError, zlib.error) as err:
                        log.warning("Skipping unreadable chunk %s: %s", item.path, err)
                        unreadable += self.charge(item.stat().st_size)
                        continue
                valid.append(entry)
        valid.sort()
        self.unreadable_charge += unreadable - self.unreadable.get(day, 0)
        self.unreadable[day] = unreadable
        index = folder / "index.json"
        if valid != self.cached_entries or not index.exists():
            self.write_day(day, valid)
        else:
            self.update_summary(day, valid)

    def write_day(self, day, entries):
        folder = self.root / day
        path = folder / "index.json"
        if entries:
            atomic_write(path, json_bytes({"version": 1, "day": day, "segments": entries}))
        else:
            path.unlink(missing_ok=True)
            try:
                folder.rmdir()
            except OSError:
                pass  # Unrelated or unreadable files are deliberately preserved.
        self.cached_day, self.cached_entries = day, entries
        self.update_summary(day, entries)

    def publish_root(self):
        dates = sorted(self.days)
        duration = sum(summary[4] for summary in self.days.values())
        available = shutil.disk_usage(self.root).free
        budget = max(0, min(self.byte_limit - self.unreadable_charge,
                            self.charged + available - self.free_reserve))
        estimate = budget / self.charged * duration / 86400 if duration >= 86400 and self.charged else None
        info = {
            "version": 1, "sampleSeconds": self.sample_seconds, "days": dates,
            "bytes": self.payload_bytes, "chargedBytes": self.charged + self.unreadable_charge,
            "sampledHours": round(duration/3600, 2),
            "estimatedFullDays": round(estimate, 1) if estimate is not None else None,
            "byteLimit": self.byte_limit, "freeReserve": self.free_reserve,
            "first": self.days[dates[0]][0] if dates else None,
            "last": self.days[dates[-1]][1] if dates else None,
        }
        atomic_write(self.root / "index.json", json_bytes(info))

    def make_room(self, required):
        """Reclaim the oldest completed chunks. Never touch other applications' data."""
        while True:
            free = shutil.disk_usage(self.root).free
            deficit = max(self.charged + self.unreadable_charge + required - self.byte_limit,
                          self.free_reserve + required - free)
            if deficit <= 0:
                return True
            if not self.days or required + self.unreadable_charge > self.byte_limit:
                return False
            day = min(self.days)
            entries = self.load_day(day)
            if not entries:
                # A manifest was removed during runtime. Rediscover owned chunks first.
                self.reconcile_day(self.root / day)
                continue
            count = 0
            for entry in entries:
                (self.root / day / entry[2]).unlink(missing_ok=True)
                count += 1
                deficit -= self.charge(entry[3])
                if deficit <= 0:
                    break
            self.write_day(day, entries[count:])
            self.publish_root()

    def store(self, frames):
        """Publish one ordered batch. A daemon flush occurs at each minute boundary."""
        if not frames:
            return False
        frames = sorted(frames, key=lambda frame: frame[0])
        # Never duplicate an existing archived span after a restart or backward clock step.
        day = utc_day(frames[0][0])
        if utc_day(frames[-1][0]) != day:
            wrote = False
            for _, batch in itertools.groupby(frames, lambda frame: utc_day(frame[0])):
                wrote = self.store(list(batch)) or wrote
            return wrote
        existing = self.load_day(day)
        starts = [entry[0] for entry in existing]
        fresh = []
        for frame in frames:
            stamp = frame[0]
            pos = bisect.bisect_right(starts, stamp)
            if pos and existing[pos-1][1] >= stamp:
                continue
            if not fresh or stamp > fresh[-1][0]:
                fresh.append(frame)
        if not fresh:
            return False
        # A backwards step can leave holes on either side of an existing segment.
        if any(fresh[0][0] < start < fresh[-1][0] for start in starts):
            wrote = False
            for _, batch in itertools.groupby(fresh, lambda f: bisect.bisect_right(starts, f[0])):
                wrote = self.store(list(batch)) or wrote
            return wrote
        raw = json_bytes({"version": 1, "fields": FIELDS, "frames": fresh})
        if len(raw) > MAX_CHUNK:
            raise ValueError("segment too large to archive")
        data = gzip.compress(raw, compresslevel=3, mtime=0)
        if not self.make_room(self.charge(len(data))):
            log.warning("Recording paused: archive budget or filesystem free-space reserve reached")
            return False
        folder = self.root / day
        if not folder.exists():
            folder.mkdir(mode=0o755)
            sync_directory(self.root)
        start, end = fresh[0][0], fresh[-1][0]
        name = f"{start}.json.gz"
        path = folder / name
        if path.exists():
            return False  # Even an unreadable chunk is kept for possible recovery.
        atomic_write(path, data, durable=True)
        current = self.load_day(day).copy()
        bisect.insort(current, [start, end, name, len(data), len(fresh)])
        self.write_day(day, current)
        self.publish_root()
        return True


def read_frame(source):
    with source.open("rb") as stream:
        blob = stream.read(MAX_JSON + 1)
    if len(blob) > MAX_JSON:
        raise ValueError("readsb document too large")
    return normalize(json.loads(blob), time.time())


def run(args, stop):
    archive = Archive(args.archive, args.byte_limit, args.free_reserve, args.sample_seconds)
    pending = []
    last_warning = -math.inf
    while not stop.is_set():
        started = time.monotonic()
        frame = None
        try:
            frame = read_frame(args.source)
            if frame is None:
                raise ValueError("stale or malformed decoder snapshot")
        except (OSError, ValueError) as err:
            if args.once or started - last_warning >= 300:
                log.warning("Waiting for %s: %s", args.source, err)
                last_warning = started
        stamp = frame[0] if frame else int(time.time() * 1000)
        if pending and stamp // 60000 != pending[0][0] // 60000:
            archive.store(pending)
            pending = []
        if frame and (not pending or frame[0] > pending[-1][0]):
            pending.append(frame)
        if args.once:
            if not pending:
                return 1
            if archive.store(pending):
                return 0
            # Repeating a one-shot read of the same decoder frame is idempotent.
            day = utc_day(stamp)
            return 0 if any(start <= stamp <= end for start, end, *_ in archive.load_day(day)) else 1
        stop.wait(max(0, args.sample_seconds - (time.monotonic() - started)))
    archive.store(pending)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("/run/readsb/aircraft.json"))
    parser.add_argument("--archive", type=Path, default=Path("/var/lib/adsb-platform-replay/archive"))
    parser.add_argument("--sample-seconds", type=int, default=10)
    parser.add_argument("--byte-limit", type=int, default=8*GIB)
    parser.add_argument("--free-reserve", type=int, default=4*GIB)
    parser.add_argument("--once", action="store_true", help="record one fresh snapshot and exit")
    args = parser.parse_args()
    if not 1 <= args.sample_seconds <= 60 or args.byte_limit <= 0 or args.free_reserve < 0:
        parser.error("invalid sampling interval, budget or free-space reserve")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args.archive.mkdir(parents=True, mode=0o755, exist_ok=True)
    with (args.archive / ".recorder.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log.error("Another recorder owns this archive")
            return 1
        stop = threading.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda signum, frame: stop.set())
        return run(args, stop)


if __name__ == "__main__":
    raise SystemExit(main())
