#!/usr/bin/python3
"""Capture readsb snapshots in immutable minute-sized gzip files for ADS-B Platform."""
import argparse
import bisect
import datetime as dt
import fcntl
import gzip
import importlib.util
import itertools
import json
import logging
import math
import os
from pathlib import Path
from typing import NamedTuple
import re
import shutil
import signal
import sys
import tempfile
import threading
import time
import zlib

GIB = 1024**3
FIELDS = ["hex", "flight", "lat", "lon", "alt", "gs", "track", "seen", "seen_pos", "source"]
IDENT = re.compile(r"~?[0-9a-f]{6}")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
CHUNK = re.compile(r"(\d{12,14})\.json\.gz")
SIDECAR = re.compile(r"(\d{12,14})\.details\.json\.gz")
RADIO = re.compile(r"(\d{15,17})\.radio\.gz")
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


def normalize(document, wall_seconds, include_details=True):
    """Use the decoder's source time, preserving zero values and unknown positions."""
    if not isinstance(document, dict) or not isinstance(document.get("aircraft"), list):
        return None
    now = numeric(document.get("now"))
    if now is None or now < 1_000_000_000 or not -5 <= wall_seconds - now <= 25:
        return None
    rows = []
    decoded = {}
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
        if include_details:
            decoded[hexid.lower()] = aircraft
        rows.append([hexid.lower(), flight, lat, lon, alt, numeric(aircraft.get("gs")),
                     numeric(aircraft.get("track")), round(seen, 1),
                     round(age, 1) if age is not None else None, source])
    frame = [int(round(now * 1000)), rows]
    return frame + [decoded] if include_details else frame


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


class DayUsage(NamedTuple):
    first: int
    last: int
    charged: int
    payload: int
    seconds: float
    detail_charged: int
    detail_seconds: float
    radio_bytes: int
    radio_count: int
    combined_charged: int
    combined_seconds: float


class Archive:
    def __init__(self, root, byte_limit=None, free_reserve=8*GIB, sample_seconds=10):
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
        self.last_written_day = None
        self.cached_day = None
        self.cached_entries = None
        self.cached_details = {}
        self.cached_radio = {}
        self.radio_status = {"connected": False, "source": "127.0.0.1:30005", "state": "Starting"}
        self.history_cache = self.read_history_cache()
        self.history_dirty = False
        self.clear_partials(self.root)
        for day_dir in sorted(self.root.iterdir()):
            if DAY.fullmatch(day_dir.name) and not day_dir.is_symlink() and day_dir.is_dir():
                if not self.use_history_cache(day_dir):
                    self.reconcile_day(day_dir)
                    self.remember_day(day_dir.name)
        self.save_history_cache()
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
            radio = data.get("radio", {})
            if not isinstance(radio, dict) or not all(
                    RADIO.fullmatch(name) and utc_day(int(name.split(".")[0])//1000) == day and
                    isinstance(pair, list) and len(pair) == 2 and
                    all(type(v) is int and v > 0 for v in pair) for name, pair in radio.items()):
                radio = {}
            details = data.get("details", {})
            if not isinstance(details, dict) or not all(type(size) is int and size > 0 for size in details.values()):
                details = {}
            if (data["version"] != 1 or data["day"] != day or not isinstance(entries, list)
                    or not all(checked_entry(entry, day) for entry in entries)):
                raise ValueError("invalid day manifest")
        except (FileNotFoundError, KeyError, TypeError, ValueError):
            entries, details, radio = [], {}, {}
        self.cached_day, self.cached_entries, self.cached_details, self.cached_radio = day, entries, details, radio
        return entries

    def charge(self, size):
        # Segment blocks plus a conservative per-file directory and index allowance.
        return ((size + self.block - 1) // self.block) * self.block + 256

    def read_history_cache(self):
        try:
            stamp, cache = json.loads((self.root/".recorder-days.json").read_bytes())
            if stamp == [2, self.block, self.sample_seconds] and isinstance(cache, dict):
                return cache
        except (OSError, TypeError, ValueError):
            pass
        return {}

    def history_token(self, folder):
        # Published files are immutable. A directory change (add/remove/replace) or
        # index rewrite invalidates a closed day's summary on the next startup.
        return [folder.stat().st_mtime_ns, (folder/"index.json").stat().st_mtime_ns]

    def use_history_cache(self, folder):
        entry = self.history_cache.get(folder.name)
        if folder.name >= utc_day(time.time()*1000) or not isinstance(entry, list) or len(entry) != 3:
            return False
        token, summary, unreadable = entry
        if (not isinstance(summary, list) or len(summary) != len(DayUsage._fields) or
                any(numeric(v) is None or v < 0 for v in summary) or
                type(unreadable) is not int or unreadable < 0):
            return False
        try:
            if token != self.history_token(folder):
                return False
        except FileNotFoundError:
            return False
        summary = DayUsage(*summary)
        self.days[folder.name] = summary
        self.unreadable[folder.name] = unreadable
        self.unreadable_charge += unreadable
        self.charged += summary.charged
        self.payload_bytes += summary.payload
        return True

    def remember_day(self, day):
        if day < utc_day(time.time()*1000) and day in self.days:
            folder = self.root/day
            self.history_cache[day] = [self.history_token(folder), self.days[day], self.unreadable.get(day, 0)]
            self.history_dirty = True
        elif day in self.history_cache:
            self.history_cache.pop(day)
            self.history_dirty = True

    def save_history_cache(self):
        if self.history_dirty:
            atomic_write(self.root/".recorder-days.json",
                         json_bytes([[2, self.block, self.sample_seconds], self.history_cache]))
            self.history_dirty = False

    def update_summary(self, day, entries, details, radio):
        old = self.days.pop(day, None)
        if old:
            self.charged -= old.charged
            self.payload_bytes -= old.payload
        if entries or radio:
            size = charged = duration = rich_charged = rich_duration = 0
            raw_charge = {}
            radio_size = radio_count = joint_size = joint_duration = 0
            for name, (length, count) in radio.items():
                minute = int(name.split(".")[0])//60000000
                radio_size += length
                radio_count += count
                charge = self.charge(length)
                raw_charge[minute] = raw_charge.get(minute, 0) + charge
            rich_minutes = {}
            for start, end, name, core_size, count in entries:
                seconds = min((end-start)/1000 + self.sample_seconds, count*self.sample_seconds)
                size += core_size
                charge = self.charge(core_size)
                if name in details:
                    size += details[name]
                    charge += self.charge(details[name])
                    rich_charged += charge
                    rich_duration += seconds
                    minute = start//60000
                    if minute in raw_charge:
                        old_size, old_duration = rich_minutes.get(minute, (0, 0))
                        rich_minutes[minute] = (old_size + charge, old_duration + seconds)
                charged += charge
                duration += seconds
            for minute, (nbytes, secs) in rich_minutes.items():
                joint_size += nbytes + raw_charge[minute]
                joint_duration += min(60, secs)
            charged += sum(raw_charge.values())
            size += radio_size
            self.charged += charged
            self.payload_bytes += size
            first = entries[0][0] if entries else 0
            last = entries[-1][1] if entries else 0
            self.days[day] = DayUsage(first, last, charged, size, duration, rich_charged,
                                      rich_duration, radio_size, radio_count, joint_size, joint_duration)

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

    @staticmethod
    def detail_path(folder, start):
        return folder / f"{start}.details.json.gz"

    def valid_detail(self, path, entry):
        # Only decompress exceptional files, e.g. when recovering lost indices.
        with gzip.open(path, "rb") as stream:
            raw = stream.read(MAX_CHUNK + 1)
        if len(raw) > MAX_CHUNK:
            raise ValueError("detail segment too large")
        data = json.loads(raw)
        if data["version"] != 1 or not isinstance(data["frames"], list):
            raise ValueError("unknown detail schema")
        frames = data["frames"]
        if (len(frames) != entry[4] or not frames or frames[0][0] != entry[0] or
                frames[-1][0] != entry[1]):
            raise ValueError("mismatched detail timestamps")
        last = entry[0]-1
        for stamp, rows in frames:
            if type(stamp) is not int or stamp <= last or not isinstance(rows, dict):
                raise ValueError("invalid detail frame")
            last = stamp
            if not all(IDENT.fullmatch(key) and isinstance(row, dict) and
                       isinstance(row.get("hex"), str) and row["hex"].lower() == key for key, row in rows.items()):
                raise ValueError("invalid detail records")

    def reconcile_day(self, folder):
        day = folder.name
        self.clear_partials(folder)
        for pending in folder.glob(".pending-*.details.json.gz"):
            suffix = pending.name.removeprefix(".pending-")
            m = SIDECAR.fullmatch(suffix)
            if not m or pending.is_symlink() or not pending.is_file():
                continue
            core = folder / (m[1]+".json.gz")
            final = folder / suffix
            if core.is_file() and not core.is_symlink() and not os.path.lexists(final):
                pending.rename(final)
                sync_directory(folder)
            else:
                pending.unlink()
        known = {entry[2]: entry for entry in self.load_day(day)}
        valid, detail_sizes, radio = [], {}, {}
        unreadable = 0
        with os.scandir(folder) as items:
            for item in items:
                core, detail = CHUNK.fullmatch(item.name), SIDECAR.fullmatch(item.name)
                raw = RADIO.fullmatch(item.name)
                if (not core and not detail and not raw) or not item.is_file(follow_symlinks=False):
                    continue
                size = item.stat().st_size
                if raw:
                    key = int(raw[1])
                    info = self.cached_radio.get(item.name)
                    if info is None or info[0] != size:
                        try:
                            if utc_day(key//1000) != day:
                                raise ValueError("radio file has wrong date")
                            with gzip.open(item.path, "rb") as src:
                                content = src.read(MAX_CHUNK + 1)
                            if len(content) > MAX_CHUNK:
                                raise ValueError("radio file too large")
                            count, _ = radio_module().inspect_segment(key, content)
                            info = [size, count]
                        except (OSError, ValueError, EOFError, TypeError, zlib.error) as err:
                            log.warning("Skipping unreadable radio data %s: %s", item.path, err)
                            unreadable += self.charge(size)
                            continue
                    radio[item.name] = info
                    continue
                if detail:
                    detail_sizes[f"{detail[1]}.json.gz"] = size
                    continue
                entry = known.get(item.name)
                if entry is None or size != entry[3]:
                    try:
                        entry = self.recover_entry(Path(item.path), day)
                    except (OSError, EOFError, ValueError, KeyError, IndexError, TypeError, zlib.error) as err:
                        log.warning("Skipping unreadable chunk %s: %s", item.path, err)
                        unreadable += self.charge(size)
                        continue
                valid.append(entry)
        valid.sort()
        details = {}
        for entry in valid:
            name = entry[2]
            size = detail_sizes.pop(name, None)
            if size is None:
                continue
            if self.cached_details.get(name) != size:
                path = self.detail_path(folder, entry[0])
                try:
                    self.valid_detail(path, entry)
                except (OSError, EOFError, ValueError, KeyError, IndexError, TypeError, zlib.error) as err:
                    log.warning("Skipping unreadable detail %s: %s", path, err)
                    unreadable += self.charge(size)
                    continue
            details[name] = size
        # Pair-less or corrupt files are preserved; occupancy is still accounted for.
        unreadable += sum(self.charge(size) for size in detail_sizes.values())
        self.unreadable_charge += unreadable - self.unreadable.get(day, 0)
        self.unreadable[day] = unreadable
        if (valid != self.cached_entries or details != self.cached_details or
                radio != self.cached_radio or not (folder/"index.json").exists()):
            self.write_day(day, valid, details, radio)
        else:
            self.update_summary(day, valid, details, radio)

    def write_day(self, day, entries, details, radio):
        folder = self.root / day
        path = folder / "index.json"
        if entries or radio:
            meta = {"version": 1, "day": day, "segments": entries}
            if details:
                meta["details"] = details
            if radio:
                meta["radio"] = radio
            atomic_write(path, json_bytes(meta))
        else:
            path.unlink(missing_ok=True)
            try:
                folder.rmdir()
            except OSError:
                pass  # Preserve unrecognized files in their original location.
        self.cached_day, self.cached_entries, self.cached_details, self.cached_radio = day, entries, details, radio
        self.update_summary(day, entries, details, radio)

    def publish_root(self):
        dates = sorted(day for day, summary in self.days.items() if summary.first)
        radio_days = sorted(day for day, summary in self.days.items() if summary.radio_count)
        duration = sum(summary.seconds for summary in self.days.values())
        combined_size = sum(s.combined_charged for s in self.days.values())
        combined_seconds = sum(s.combined_seconds for s in self.days.values())
        rich_duration = sum(summary.detail_seconds for summary in self.days.values())
        available = shutil.disk_usage(self.root).free
        usable = max(0, self.charged + available - self.free_reserve)
        if self.byte_limit is not None:
            usable = max(0, min(usable, self.byte_limit - self.unreadable_charge))
        estimate = usable / combined_size * combined_seconds / 86400 if combined_seconds >= 86400 and combined_size else None
        info = {
            "version": 1, "sampleSeconds": self.sample_seconds, "days": dates,
            "bytes": self.payload_bytes, "chargedBytes": self.charged + self.unreadable_charge,
            "sampledHours": round(duration/3600, 2), "detailSampledHours": round(rich_duration/3600, 2),
            "estimatedFullDays": round(estimate, 1) if estimate is not None else None,
            "diskFreeBytes": available, "usableArchiveBytes": usable,
            "radioDays": radio_days, "radioMessages": sum(s.radio_count for s in self.days.values()),
            "radioBytes": sum(s.radio_bytes for s in self.days.values()), "radioStatus": self.radio_status,
            "combinedSampledHours": round(combined_seconds/3600, 2),
            "byteLimit": self.byte_limit, "freeReserve": self.free_reserve,
            "first": self.days[dates[0]].first if dates else None,
            "last": self.days[dates[-1]].last if dates else None,
        }
        atomic_write(self.root / "index.json", json_bytes(info))
        self.save_history_cache()

    def make_room(self, required):
        """Reclaim only recorded files, oldest pairs first."""
        while True:
            free = shutil.disk_usage(self.root).free
            # Index replacements can briefly occupy two copies on disk. Preserve the
            # configured floor even on the largest typical multi-stream days.
            index_workspace = 1024**2 if required and self.free_reserve else 0
            deficit = self.free_reserve + required + index_workspace - free
            if self.byte_limit is not None:
                if required + self.unreadable_charge > self.byte_limit:
                    return False
                deficit = max(deficit, self.charged + self.unreadable_charge + required - self.byte_limit)
            if deficit <= 0:
                return True
            if not self.days or deficit > self.charged:
                return False
            day = min(self.days)
            if (self.root/day).is_symlink():
                raise ValueError("archive day unexpectedly became a symbolic link")
            entries = self.load_day(day)
            radio = self.cached_radio.copy()
            if not entries and not radio:
                self.reconcile_day(self.root/day)
                continue
            details = self.cached_details.copy()
            radio_files = iter(sorted(radio, key=lambda name: int(name.split(".")[0])))
            next_raw = next(radio_files, None)
            n = 0
            # Compare absolute timestamps. A minute may contain several segments
            # after a restart, or only one of the recording streams.
            while deficit > 0 and (n < len(entries) or next_raw):
                if next_raw and (n == len(entries) or int(next_raw.split(".")[0]) < entries[n][0]*1000):
                    (self.root/day/next_raw).unlink(missing_ok=True)
                    deficit -= self.charge(radio.pop(next_raw)[0])
                    next_raw = next(radio_files, None)
                else:
                    start, _, name, size, _ = entries[n]
                    if name in details:
                        self.detail_path(self.root/day, start).unlink(missing_ok=True)
                        deficit -= self.charge(details.pop(name))
                    (self.root/day/name).unlink(missing_ok=True)
                    deficit -= self.charge(size)
                    n += 1
            self.write_day(day, entries[n:], details, radio)
            self.remember_day(day)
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
        if any((len(frame) > 2) != (len(fresh[0]) > 2) for frame in fresh):
            wrote = False
            for _, batch in itertools.groupby(fresh, lambda f: len(f) > 2):
                wrote = self.store(list(batch)) or wrote
            return wrote
        core = [frame[:2] for frame in fresh]
        detail_data = None
        if len(fresh[0]) > 2:
            raw = json_bytes({"version": 1, "frames": [[f[0], f[2]] for f in fresh]})
            if len(raw) > MAX_CHUNK:
                if len(fresh) == 1:
                    raise ValueError("individual detail frame too large")
                mid = len(fresh)//2
                first = self.store(fresh[:mid])
                return self.store(fresh[mid:]) or first
            detail_data = gzip.compress(raw, compresslevel=3, mtime=0)
        raw = json_bytes({"version": 1, "fields": FIELDS, "frames": core})
        if len(raw) > MAX_CHUNK:
            raise ValueError("segment too large to archive")
        data = gzip.compress(raw, compresslevel=3, mtime=0)
        required = self.charge(len(data)) + (self.charge(len(detail_data)) if detail_data is not None else 0)
        start, end = fresh[0][0], fresh[-1][0]
        name = f"{start}.json.gz"
        folder = self.root/day
        path = folder/name
        detail = self.detail_path(folder, start)
        if folder.is_symlink() or os.path.lexists(path) or os.path.lexists(detail):
            return False
        if not self.make_room(required):
            log.warning("Recording paused: archive budget or filesystem free-space reserve reached")
            return False
        if not folder.exists():
            folder.mkdir(mode=0o755)
            sync_directory(self.root)
        if detail_data is not None:
            # A complete, durable companion is ready before the compact chunk is
            # visible. Startup finishes the rename after an interrupted commit.
            pending = folder/(".pending-"+detail.name)
            atomic_write(pending, detail_data, durable=True)
        atomic_write(path, data, durable=True)
        if detail_data is not None:
            pending.replace(detail)
            sync_directory(folder)
        current = self.load_day(day).copy()
        details = self.cached_details.copy()
        if detail_data is not None:
            details[name] = len(detail_data)
        bisect.insort(current, [start, end, name, len(data), len(fresh)])
        self.write_day(day, current, details, self.cached_radio)
        self.after_store(day)
        return True

    def after_store(self, day):
        # Build the previous day's restart summary once after UTC midnight.
        if self.last_written_day and self.last_written_day != day:
            self.remember_day(self.last_written_day)
        self.last_written_day = day
        self.publish_root()

    def store_radio(self, first_us, payload):
        count, _ = radio_module().inspect_segment(first_us, payload)
        if len(payload) > MAX_CHUNK:
            raise ValueError("radio segment exceeds size limit")
        day = utc_day(first_us//1000)
        folder = self.root/day
        name = f"{first_us}.radio.gz"
        path = folder/name
        if folder.is_symlink() or os.path.lexists(path):
            return False
        data = gzip.compress(payload, compresslevel=1, mtime=0)
        if not self.make_room(self.charge(len(data))):
            return False
        if not folder.exists():
            folder.mkdir(mode=0o755)
            sync_directory(self.root)
        atomic_write(path, data, durable=True)
        entries = self.load_day(day)
        radio = self.cached_radio.copy()
        radio[name] = [len(data), count]
        self.write_day(day, entries, self.cached_details, radio)
        self.after_store(day)
        return True


def radio_module():
    # Isolated Python (-I) omits the script directory. Load exactly this sibling.
    name = "station_replay_radio"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().with_name("radio.py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[name]


def read_frame(source):
    with source.open("rb") as stream:
        blob = stream.read(MAX_JSON + 1)
    if len(blob) > MAX_JSON:
        raise ValueError("readsb document too large")
    def finite_float(token):
        value = float(token)
        return value if math.isfinite(value) else None

    document = json.loads(blob, parse_constant=lambda _: None, parse_float=finite_float)
    return normalize(document, time.time())


def run(args, stop):
    archive = Archive(args.archive, args.byte_limit, args.free_reserve, args.sample_seconds)
    capture = None
    if not args.once and not args.no_radio:
        capture = radio_module().Capture(port=getattr(args, "beast_port", 30005))
        capture.start()
    lost, write_errors, last_write_error = 0, 0, None

    def drain_radio():
        nonlocal lost, write_errors, last_write_error
        if not capture:
            archive.radio_status = {"connected": False, "state": "Disabled"}
            return
        for first_us, payload in capture.drain():
            count, _ = radio_module().inspect_segment(first_us, payload)
            try:
                recorded = archive.store_radio(first_us, payload)
            except OSError as err:
                # Disk failure may follow the atomic rename. Startup reconciliation
                # can recover that file, so count write errors independently.
                write_errors += 1
                last_write_error = str(err)
                log.warning("Could not publish %d original broadcasts: %s", count, err)
                continue
            if not recorded:
                lost += count
                log.warning("Skipped %d original broadcasts: reserve reached or segment collision", count)
        archive.radio_status = dict(capture.status(), storageDroppedMessages=lost,
                                    storageWriteErrors=write_errors, lastStorageError=last_write_error)

    try:
        return collect(args, stop, archive, drain_radio)
    finally:
        if capture:
            capture.stop()
            drain_radio()
            archive.publish_root()


def collect(args, stop, archive, drain_radio):
    last_published = -math.inf
    pending = []
    last_warning = -math.inf
    while not stop.is_set():
        started = time.monotonic()
        drain_radio()
        if started - last_published >= getattr(args, "publish_seconds", 60):
            archive.publish_root()
            last_published = started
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
    parser.add_argument("--publish-seconds", type=int, default=60, choices=range(1, 61), metavar="SECONDS")
    parser.add_argument("--byte-limit", type=int, default=None, help="optional absolute archive cap in bytes")
    parser.add_argument("--free-reserve", type=int, default=8*GIB)
    parser.add_argument("--once", action="store_true", help="record one fresh snapshot and exit")
    parser.add_argument("--beast-port", type=int, default=30005, help="local readsb Beast port")
    parser.add_argument("--no-radio", action="store_true", help="record decoded aircraft snapshots only")
    args = parser.parse_args()
    if not 1 <= args.beast_port <= 65535:
        parser.error("invalid Beast port")
    if not 1 <= args.sample_seconds <= 60 or (args.byte_limit is not None and args.byte_limit <= 0) or args.free_reserve < 0:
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
