"""Keep short, measured flight samples around rare receiver events (Unix UTC seconds)."""
import json
import logging
import math
import os
from pathlib import Path
import re
import tempfile
import time
from collections import deque

STEP, BEFORE, AFTER, FLUSH = 5, 60, 120, 30
MAX_AIRCRAFT, MAX_ACTIVE = 512, 256
LOG = logging.getLogger("adsb-platform-events")
HEX = re.compile(r"~?[0-9a-f]{6}")
KEYS = ("flight","type","category","t","r","squawk","emergency","alt_baro","alt_geom",
        "gs","track","baro_rate","geom_rate","ias","tas","mach","rssi","messages","seen","seen_pos")
POSITION_KEYS = ("lat","lon","alt_baro","alt_geom","gs","track")


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def aircraft_id(row):
    value = row.get("hex")
    return value.lower() if isinstance(value,str) and HEX.fullmatch(value.lower()) else None


def sample(row, timestamp):
    result = {"ts": timestamp}
    for key in KEYS:
        value = row.get(key)
        if number(value):
            result[key] = value
        elif isinstance(value, str) and value.strip():
            result[key] = value.strip()[:64]
    age = row.get("seen_pos")
    lat, lon = row.get("lat"), row.get("lon")
    if number(age) and 0 <= age <= 30 and number(lat) and abs(lat) <= 90 and number(lon) and abs(lon) <= 180:
        result.update(lat=lat, lon=lon)
    for name in ("mlat","tisb"):
        values = row.get(name)
        if isinstance(values,list):
            sources = [key for key in POSITION_KEYS if key in values]
            if sources:
                result[name] = sources
    return result


def store(path, data):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".sample-", suffix=".tmp")
    try:
        with os.fdopen(fd,"w") as writer:
            os.fchmod(writer.fileno(), 0o644)
            json.dump(data, writer, separators=(",",":"), allow_nan=False)
            writer.flush()
            os.fsync(writer.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(name).unlink(missing_ok=True)


def windows(doc):
    first, peak = doc["trigger_ts"], doc.get("peak_ts",doc["trigger_ts"])
    if peak == first:
        return [(first-BEFORE,first+AFTER)]
    return [(first-BEFORE,first+AFTER),(peak-BEFORE,peak+AFTER)]


def in_window(stamp, spans):
    return any(lo <= stamp <= hi for lo,hi in spans)


def update_samples(doc, frames):
    spans = windows(doc)
    doc["start_ts"], doc["end_ts"] = spans[0][0], spans[-1][1]
    doc["windows"] = spans
    checks = {int(t//STEP):t for t in doc["receiver_checks"] if in_window(t,spans)}
    samples = {int(row["ts"]//STEP):row for row in doc["samples"] if in_window(row["ts"],spans)}
    for ts, by_id, capped in frames:
        if not in_window(ts,spans):
            continue
        if capped and doc["hex"] not in by_id:
            doc["limited_pre_roll"] = True
            continue
        key = int(ts//STEP)
        checks[key] = ts
        if doc["hex"] in by_id:
            samples[key] = by_id[doc["hex"]]
    doc["receiver_checks"] = sorted(checks.values())
    doc["samples"] = [samples[key] for key in sorted(samples)]


def full_window(doc):
    for start,end in doc["windows"]:
        seen = [ts for ts in doc["receiver_checks"] if start <= ts <= end]
        if not seen or seen[0]-start > STEP*1.5 or end-seen[-1] > STEP*1.5:
            return False
        if any(b-a > STEP*2 for a,b in zip(seen,seen[1:])):
            return False
    return True


class EventTracks:
    def __init__(self, public_dir):
        self.root = Path(public_dir)/"tracks"
        self.root.mkdir(parents=True, exist_ok=True)
        self.pending = self.root/".pending"
        self.pending.mkdir(mode=0o700,exist_ok=True)
        self.history = deque(maxlen=BEFORE//STEP+4)
        self.active, self.written = {}, {}
        self.last_bucket = None
        # Only unfinished events have a marker. No scan of the public history.
        for marker in self.pending.glob("*.json"):
            if not re.fullmatch(r"[1-9][0-9]*",marker.stem):
                continue
            event_id = int(marker.stem)
            path = self.root/marker.name
            try:
                pending = json.loads(marker.read_text())
                doc = json.loads(path.read_text()) if path.is_file() else pending
                # A range record may reopen long after its first finished window.
                # The pending marker can be newer if power failed before publication.
                if pending.get("peak_ts",0) > doc.get("peak_ts",0):
                    doc = pending
                if (not isinstance(doc,dict) or doc.get("event_id") != event_id or not aircraft_id(doc)
                    or not isinstance(doc.get("samples"),list)
                    or not isinstance(doc.get("receiver_checks"),list)
                    or not number(doc.get("end_ts")) or "status" not in doc):
                    raise ValueError("Invalid flight sample file")
            except (AttributeError, ValueError, OSError):
                LOG.warning("Could not resume flight samples for event %s", event_id)
                continue
            if doc["status"] == "recording":
                doc["service_restarted"] = True
                self.active[event_id] = doc
            else:
                marker.unlink(missing_ok=True)

    def _begin(self, row):
        event_id, code, trigger = row.get("id"), aircraft_id(row), row.get("ts")
        if type(event_id) is not int or event_id < 1 or code is None or not number(trigger):
            return None
        peak = row.get("peak_ts") if row.get("kind") == "range" else None
        peak = max(trigger, peak) if number(peak) else trigger
        path = self.root/f"{event_id}.json"
        doc = self.active.get(event_id)
        if doc is None and path.is_file():
            doc = json.loads(path.read_text())
        if doc:
            if peak <= doc.get("peak_ts",trigger):
                return None
            doc.update(peak_ts=peak,status="recording")
        else:
            doc = dict(version=1, event_id=event_id, kind=row.get("kind"), hex=code,
                       trigger_ts=trigger, peak_ts=peak, status="recording",
                       sample_seconds=STEP, receiver_checks=[], samples=[])
        update_samples(doc,self.history)
        if event_id not in self.active:
            if len(self.active) >= MAX_ACTIVE:
                oldest = min(self.active,key=lambda key:self.active[key]["end_ts"])
                self._finish(oldest,force_partial=True)
            self.active[event_id] = doc
            store(self.pending/path.name,doc)
            self.written.pop(event_id,None)
        return event_id

    def _finish(self, event_id, force_partial=False):
        doc = self.active[event_id]
        result = dict(doc,status="complete" if not force_partial and full_window(doc) else "partial")
        store(self.root/f"{event_id}.json",result)
        (self.pending/f"{event_id}.json").unlink(missing_ok=True)
        del self.active[event_id]
        self.written.pop(event_id,None)

    def tick(self, wall=None):
        wall = time.time() if wall is None else wall
        for key,doc in list(self.active.items()):
            if wall > doc["end_ts"]+STEP:
                self._finish(key)
            elif key not in self.written or wall-self.written[key] >= FLUSH:
                store(self.root/f"{key}.json",doc)
                self.written[key] = wall

    def observe(self, document, event_rows=(), *, wall=None):
        wall = time.time() if wall is None else wall
        ts = document.get("now")
        if not number(ts) or not -5 <= wall-ts <= 20:
            self.tick(wall)
            return
        changed = [key for row in event_rows if (key:=self._begin(row)) is not None]
        bucket = int(ts//STEP)
        regular = self.last_bucket != bucket
        if regular or changed:
            needed = {doc["hex"] for doc in self.active.values()}
            by_id = {}
            capped = False
            for row in document.get("aircraft",()):
                if not isinstance(row,dict):
                    continue
                code = aircraft_id(row)
                if not code or not number(row.get("seen")) or not 0 <= row["seen"] <= 10:
                    continue
                if code in needed or (regular and len(by_id)<MAX_AIRCRAFT):
                    by_id[code] = sample(row,ts)
                elif regular:
                    capped = True
            frame = (ts,by_id,capped)
            if regular:
                self.last_bucket = bucket
                self.history.append(frame)
            for key,doc in self.active.items():
                if regular or key in changed:
                    update_samples(doc,(frame,))
        self.tick(wall)

    def close(self):
        # Leave the markers so systemd can resume the rest of an open window.
        for key,doc in self.active.items():
            store(self.root/f"{key}.json",doc)
