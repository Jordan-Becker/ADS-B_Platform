"""Compare direct-position snapshots over matching half-hours at the receiver."""
from datetime import datetime, timedelta
import json
import statistics


WINDOW_MINUTES = 30
MIN_SAMPLES = 20
DIRECTIONS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def median(values):
    return round(statistics.median(values), 1) if values else None


def matched_start(start, days_ago, zone):
    """Match both ends in local time, including the day boundary and DST changes."""
    if not days_ago:
        return start
    delta = timedelta(days=days_ago)
    first = datetime.fromtimestamp(start, zone)
    last_offset = (WINDOW_MINUTES - 1) * 60
    last = datetime.fromtimestamp(start + last_offset, zone)
    wanted_first = first.replace(tzinfo=None) - delta
    wanted_last = last.replace(tzinfo=None) - delta
    for fold in (first.fold, 1 - first.fold):
        candidate = int(wanted_first.replace(tzinfo=zone, fold=fold).timestamp())
        begin = datetime.fromtimestamp(candidate, zone).replace(tzinfo=None)
        end = datetime.fromtimestamp(candidate + last_offset, zone).replace(tzinfo=None)
        if begin == wanted_first and end == wanted_last:
            return candidate
    return None


def gains_seen(rows):
    gains = {g for row in rows for g in row["gains_db"]}
    return {"gains_db": sorted(gains), "agc": any(r["agc"] for r in rows)}


class Reception:
    def __init__(self, db, zone):
        self.db = db
        self.zone = zone
        self.recorded = None
        self.last_trim = None
        self.cached_end = None
        self.cached_report = None
        db.execute("""CREATE TABLE IF NOT EXISTS reception_minutes_v1 (
            ts INTEGER PRIMARY KEY, counts TEXT NOT NULL, ranges_nm TEXT NOT NULL,
            gain_db REAL, agc INTEGER)""")

    def sample(self, now, radio, points):
        minute = int(now) // 60 * 60
        if minute == self.recorded or not radio.get("fresh") or radio.get("site_match") is False:
            return
        counts = [0] * len(DIRECTIONS)
        ranges = [None] * len(DIRECTIONS)
        for point in points:
            index = int((point["bearing"] + 22.5) // 45) % len(DIRECTIONS)
            counts[index] += 1
            distance = point["nm"]
            if ranges[index] is None or distance > ranges[index]:
                ranges[index] = distance
        # Use at most one fresh snapshot per minute, including across restarts.
        self.db.execute("INSERT OR IGNORE INTO reception_minutes_v1 VALUES(?,?,?,?,?)",
                        (minute, json.dumps(counts), json.dumps(ranges),
                         radio.get("gain_db"), radio.get("rtl_agc_pct") == 100))
        self.recorded = minute
        hour = minute // 3600
        if hour != self.last_trim:
            self.db.execute("DELETE FROM reception_minutes_v1 WHERE ts < ?", (minute - 8 * 86400,))
            self.last_trim = hour

    def window(self, start):
        rows = self.db.execute("""SELECT counts, ranges_nm, gain_db, agc
            FROM reception_minutes_v1 WHERE ts >= ? AND ts < ? ORDER BY ts""",
            (start, start + WINDOW_MINUTES * 60)).fetchall()
        result = {"start": start, "samples": len(rows), "counts": None, "ranges_nm": None,
                  "gains_db": sorted({g for _, _, g, _ in rows if g is not None}),
                  "agc": any(agc for _, _, _, agc in rows)}
        if not rows:
            return result
        counts = [json.loads(c) for c, _, _, _ in rows]
        ranges = [json.loads(r) for _, r, _, _ in rows]
        result["counts"] = [median(column) for column in zip(*counts)]
        result["ranges_nm"] = [median([r for r in column if r is not None])
                               for column in zip(*ranges)]
        return result

    def report(self, now):
        end = int(now) // 60 * 60
        if self.cached_end == end:
            return self.cached_report
        start = end - WINDOW_MINUTES * 60
        current = self.window(start)
        days = []
        for offset in range(1, 8):
            stamp = matched_start(start, offset, self.zone)
            if stamp is not None:
                window = self.window(stamp)
                if window["counts"] is not None:
                    days.append(window)
        eligible = [d for d in days if d["samples"] >= MIN_SAMPLES]
        typical = {"n_days": len(eligible), "counts": None, "ranges_nm": None, **gains_seen(eligible)}
        if eligible:
            typical["counts"] = [median([d["counts"][i] for d in eligible]) for i in range(8)]
            typical["ranges_nm"] = [median([d["ranges_nm"][i] for d in eligible
                                             if d["ranges_nm"][i] is not None]) for i in range(8)]
        self.cached_report = {"end": end, "minutes": WINDOW_MINUTES, "minimum": MIN_SAMPLES,
                              "current": current, "days": days, "typical": typical}
        self.cached_end = end
        return self.cached_report
