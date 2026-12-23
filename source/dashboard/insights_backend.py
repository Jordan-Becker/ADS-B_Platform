"""Local cooling history and sustained station alerts for ADS-B Platform."""
import math

WEEK = 7 * 86400
MAX_SAMPLE_GAP = 15  # Collector normally samples every two seconds.
HIGH_DUTY = 95
COOLING_MARGIN = 2


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def controller_settings(command):
    """Only call after verifying this controller snapshot's age and duty."""
    result = {}
    for key, low, high in (("target_c", 0, 120), ("pwm_hz", 0, 1000000)):
        value = command.get(key)
        if finite(value) and low < value <= high:
            result[key] = value
    return result


class Insights:
    def __init__(self, db, record_event):
        self.db = db
        self.record_event = record_event
        # These are additive tables in the dashboard's existing database.
        db.executescript("""
            CREATE TABLE IF NOT EXISTS station_insight_setting (
                name TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS station_cooling_event (
                id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS station_cooling_event_ts ON station_cooling_event(ts);
            CREATE TABLE IF NOT EXISTS station_open_alert (
                name TEXT PRIMARY KEY, title TEXT NOT NULL, detail TEXT NOT NULL, since INTEGER NOT NULL);
        """)
        self.settings = dict(db.execute("SELECT name,value FROM station_insight_setting"))
        self.open = {key: dict(key=key, title=title, detail=detail, since=since, verified=False)
                     for key, title, detail, since in db.execute("SELECT name,title,detail,since FROM station_open_alert")}
        self.waiting = {}
        self.previous = None
        self.duration = {}

    def track(self, now, key, value, kind, describe):
        if value is None:
            return
        previous = self.settings.get(key)
        if previous == value:
            return
        self.settings[key] = value
        self.db.execute("INSERT OR REPLACE INTO station_insight_setting VALUES (?,?)", (key, value))
        if previous is None:
            return  # Record a baseline, not a change, on the first observation.
        text = describe(previous, value)
        self.db.execute("INSERT INTO station_cooling_event(ts,kind,text) VALUES (?,?,?)", (int(now), kind, text))
        self.record_event(now, kind, text)

    def duration_until(self, now, duty):
        """Measure sample intervals. Split at wall-clock minute boundaries."""
        previous = self.previous
        self.previous = (now, duty)
        if previous is None:
            return
        earlier, earlier_duty = previous
        if not 0 < now - earlier <= MAX_SAMPLE_GAP:
            self.waiting.clear()  # A blind interval cannot establish a continuous incident.
            return
        if not finite(earlier_duty) or not finite(duty):
            return
        while earlier < now:
            minute = int(earlier // 60) * 60
            stop = min(now, minute + 60)
            seconds = stop - earlier
            totals = self.duration.setdefault(minute, [0., 0.])
            totals[1] += seconds
            if earlier_duty >= HIGH_DUTY:
                totals[0] += seconds
            earlier = stop

    def take_minute(self, bucket):
        totals = self.duration.pop(bucket, (None, None))
        # Bound leftovers on corrections to the system clock.
        if bucket is not None:
            self.duration = {ts: v for ts, v in self.duration.items() if bucket <= ts <= bucket + 60}
        return {key: round(min(60, val), 3) if val is not None else None
                for key, val in zip(("fan_high_s", "fan_observed_s"), totals)}

    def prune_markers(self, now):
        self.db.execute("DELETE FROM station_cooling_event WHERE ts < ?", (int(now) - WEEK - 60,))

    def markers(self, now):
        return [dict(ts=ts, kind=kind, text=text) for ts, kind, text in
                self.db.execute("SELECT ts,kind,text FROM station_cooling_event WHERE ts<=? ORDER BY ts,id", (int(now),))]

    def alert(self, now, key, title, detail, bad, delay, unknown):
        current = self.open.get(key)
        if bad is None:
            self.waiting.pop(key, None)
            if current:
                current["verified"] = False
            else:
                unknown.append(dict(key=key, title=title))
            return
        if not bad:
            self.waiting.pop(key, None)
            if current:
                del self.open[key]
                self.db.execute("DELETE FROM station_open_alert WHERE name=?", (key,))
                self.record_event(now, "recovery", f"Recovered · {title}")
            return
        if current:
            current["verified"] = True
            if current["detail"] != detail:
                current["detail"] = detail
                self.db.execute("UPDATE station_open_alert SET detail=? WHERE name=?", (detail, key))
            return
        item = self.waiting.setdefault(key, dict(key=key, title=title, detail=detail, since=int(now)))
        item["detail"] = detail
        if now - item["since"] < delay:
            return
        current = self.waiting.pop(key)
        current["verified"] = True
        self.open[key] = current
        self.db.execute("INSERT OR REPLACE INTO station_open_alert VALUES(?,?,?,?)",
                        (key, title, detail, current["since"]))
        self.record_event(now, "alert", f"Alert · {title} · {detail}")

    def sample(self, now, system, radio, rows, feeder_evidence=True):
        fan = system.get("fan") or {}
        duty = fan.get("duty_pct")
        target = fan.get("target_c")
        pwm = fan.get("pwm_hz")
        temp = system.get("temp_c")
        self.duration_until(now, duty)
        for key, value, label, unit in (("target_c", target, "Fan target", "°C"), ("pwm_hz", pwm, "PWM frequency", "Hz")):
            if finite(value):
                self.track(now, key, f"{value:g}", "fan",
                           lambda old, new: f"{label} changed from {old} to {new} {unit}")
        unknown = []
        fresh = radio.get("fresh")
        self.alert(now, "radio", "Aircraft data", "Decoder data is stale or unavailable",
                   not fresh if isinstance(fresh, bool) else None, 180, unknown)
        usb = system.get("usb")
        if system.get("usb_expected", True):
            self.alert(now, "usb", "RTL-SDR USB", "Receiver USB device is missing",
                       not usb if isinstance(usb, bool) else None, 180, unknown)
        else:
            self.disable_check("usb")

        cooling = None
        if all(finite(v) for v in (duty, temp, target)):
            cooling = duty >= HIGH_DUTY and temp >= target + COOLING_MARGIN
        if system.get("fan") is not None:
            self.alert(now, "cooling", "Cooling headroom", "Fan command ≥95% and CPU ≥2 °C above target",
                       cooling, 300, unknown)
        else:
            self.disable_check("cooling")
        for row in rows:
            key = "feeder-" + row["id"]
            service, link = row.get("service"), row.get("link")
            bad, detail = None, "Uplink status unconfirmed"
            if feeder_evidence:
                if service == "Not installed":
                    bad = False
                elif service in ("Failed", "Stopped", "Missing"):
                    bad, detail = True, f"Feeder service {service.lower()}"
                elif link in ("Offline", "Disconnected"):
                    bad, detail = True, f"Uplink {link.lower()}"
                elif service == "Running" and link == "Connected":
                    bad = False
            self.alert(now, key, row["name"], detail, bad, 300, unknown)
        return dict(ts=int(now), active=[dict(row) for row in self.open.values()],
                    pending=[dict(row) for row in self.waiting.values()], unknown=unknown)

    def disable_check(self, key):
        """An unsupported device does not represent a fault or a recovery."""
        self.waiting.pop(key, None)
        if self.open.pop(key, None) is not None:
            self.db.execute("DELETE FROM station_open_alert WHERE name=?", (key,))
