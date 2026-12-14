"""Watch readsb's local aircraft snapshots and publish durable event history for ADS-B Platform."""
import argparse
import fcntl
import json
import logging
import math
import os
from pathlib import Path
import signal
import tempfile
import threading
import time

from event_core import EventLog
from event_track import EventTracks


LOG = logging.getLogger("adsb-platform-events")
PAGE_SIZE = 50
HEARTBEAT = 10
MAX_JSON_BYTES = 16 * 1024 * 1024


def write_json(path, doc):
    data = json.dumps(doc, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".publishing-")
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o644)
            stream.write(data)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def file_key(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


class SnapshotFile:
    """Avoid parsing the same decoder document at every poll; cope with atomic renames."""
    def __init__(self, path):
        self.path = Path(path)
        self.key = self.value = None

    def read(self):
        key = file_key(self.path.stat())
        if key != self.key:
            with self.path.open("rb") as stream:
                key = file_key(os.fstat(stream.fileno()))
                if key[2] > MAX_JSON_BYTES:
                    raise ValueError("oversize JSON")
                data = stream.read(key[2] + 1)
                if len(data) != key[2]:
                    raise ValueError("incomplete JSON")
            result = json.loads(data)
            if not isinstance(result, dict):
                raise ValueError("expected JSON object")
            self.key, self.value = key, result
        return self.value

    def optional(self):
        try:
            return self.read()
        except (OSError, ValueError, RecursionError):
            return None


class PublicIndex:
    """The database is authoritative. Rebuild derived, numbered pages after a restart."""
    def __init__(self, root, store):
        self.root, self.store = Path(root), store
        (self.root / "pages").mkdir(mode=0o755, parents=True, exist_ok=True)

    def publish(self, now, changed_ids=None):
        summary = self.store.summary()
        newest = summary["last_id"] or 0
        maximum = (newest + PAGE_SIZE - 1) // PAGE_SIZE
        pages = (range(1, maximum + 1) if changed_ids is None else
                 sorted({(number - 1) // PAGE_SIZE + 1 for number in changed_ids}))
        latest = None
        for number in pages:
            ceiling = number * PAGE_SIZE
            rows = [row for row in self.store.page(before_id=ceiling + 1, limit=PAGE_SIZE)
                    if row["id"] > ceiling - PAGE_SIZE]
            output = self.root / "pages" / f"{number}.json"
            doc = {"version": 1, "page": number, "events": rows}
            # Startup recovery also repairs an interrupted publish, while leaving good pages alone.
            if changed_ids is None:
                try:
                    if json.loads(output.read_bytes()) != doc:
                        write_json(output, doc)
                except (FileNotFoundError, ValueError):
                    write_json(output, doc)
            else:
                write_json(output, doc)
            if number == maximum:
                latest = rows
        if latest is None or (len(latest) < PAGE_SIZE and summary["total"] > len(latest)):
            latest = self.store.page(limit=PAGE_SIZE)
        write_json(self.root / "index.json", {
            "version": 1, "updated": int(now), "total": summary["total"],
            "pageSize": PAGE_SIZE, "maxPage": maximum, "summary": summary, "latest": latest
        })


class Observer:
    def __init__(self, source, state_dir, runtime_dir, coverage, receiver):
        self.source, self.coverage, self.receiver = map(SnapshotFile, (source, coverage, receiver))
        self.private = Path(state_dir) / "private"
        self.private.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.runtime = Path(runtime_dir)
        self.runtime.mkdir(mode=0o755, parents=True, exist_ok=True)
        self.lock = (self.private / "observer.lock").open("a")
        fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.store = EventLog(self.private / "events.sqlite3")
        self.public = PublicIndex(Path(state_dir) / "public", self.store)
        self.tracks = EventTracks(self.public.root)
        runtime_status = self.runtime.resolve() / "status.json"
        public_status = self.public.root / "status.json"
        if not public_status.is_symlink():
            public_status.symlink_to(runtime_status)
        elif public_status.readlink() != runtime_status:
            raise RuntimeError("unexpected event monitor status link")
        self.last_sample = self.last_status = None
        self.last_beat = float("-inf")
        self.dirty = set()
        self.needs_publish = False
        self.public.publish(time.time())
        self.report("waiting", "Waiting for a fresh decoder snapshot.", time.time())

    def report(self, state, detail, now):
        message = (state, detail)
        clock = time.monotonic()
        if message != self.last_status or clock - self.last_beat >= HEARTBEAT:
            write_json(self.runtime / "status.json", {
                "version": 1, "updated": int(now), "lastSample": self.last_sample,
                "state": state, "detail": detail
            })
            if message != self.last_status:
                LOG.info("%s: %s", state, detail)
            self.last_beat, self.last_status = clock, message

    def tick(self, now=None):
        wall = time.time() if now is None else now
        try:
            doc = self.source.read()
        except FileNotFoundError:
            state, detail = "waiting", "Waiting for the local readsb aircraft file."
        except PermissionError:
            state, detail = "error", "The event monitor cannot read the local readsb aircraft file."
        except (OSError, ValueError, RecursionError):
            state, detail = "error", "Could not read a complete decoder snapshot."
        else:
            stamp = doc.get("now")
            if type(stamp) not in (int, float) or not math.isfinite(stamp) or not isinstance(doc.get("aircraft"), list):
                state, detail = "error", "The decoder snapshot has an invalid timestamp or aircraft list."
            elif not -2 <= wall - stamp <= 15:
                state, detail = "stale", "Waiting for a decoder snapshot with a current timestamp."
            else:
                new_stamp = self.last_sample is None or stamp > self.last_sample
                if new_stamp:
                    self.accept(doc, wall)
                    self.last_sample = stamp
                elif self.last_sample > wall + 2:
                    # System clock stepped back; wait for the next current readsb sample.
                    self.last_sample = None
                if self.store.site_match is False:
                    state, detail = "monitoring", "Monitoring emergency indications. Range records paused because receiver coordinates differ from the station."
                else:
                    state, detail = "monitoring", "Monitoring local readsb snapshots."
        self.tracks.tick(wall=wall)
        if self.needs_publish:
            self.public.publish(wall, self.dirty)
            self.needs_publish = False
            self.dirty.clear()
        self.report(state, detail, wall)

    def accept(self, document, wall):
        changed = self.store.observe(document, wall=wall, receiver=self.receiver.optional(),
                                     coverage=self.coverage.optional())
        updates = []
        if changed:
            self.needs_publish = True
            ids = self.store.changed_ids
            self.dirty.update(ids)
            for page in sorted({(number - 1) // PAGE_SIZE + 1 for number in ids}):
                rows = self.store.page(before_id=page * PAGE_SIZE + 1, limit=PAGE_SIZE)
                updates.extend(row for row in rows if row["id"] in ids)
        self.tracks.observe(document, updates, wall=wall)

    def close(self):
        try:
            self.tracks.close()
            if self.needs_publish:
                self.public.publish(time.time(), self.dirty)
            self.report("stopped", "The event monitor stopped.", time.time())
        finally:
            self.store.close()
            self.lock.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("/run/readsb/aircraft.json"))
    parser.add_argument("--receiver", type=Path, default=Path("/run/readsb/receiver.json"))
    parser.add_argument("--coverage", type=Path, default=Path("/run/adsb-platform/coverage.json"))
    parser.add_argument("--state-dir", type=Path, default=Path("/var/lib/adsb-platform-events"))
    parser.add_argument("--runtime-dir", type=Path, default=Path("/run/adsb-platform-events"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    monitor = Observer(**vars(args))
    try:
        while not stop.is_set():
            started = time.monotonic()
            monitor.tick()
            stop.wait(max(0, 0.25 - (time.monotonic() - started)))
    finally:
        monitor.close()


if __name__ == "__main__":
    main()
