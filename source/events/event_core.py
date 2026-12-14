"""Keep a local ledger of directly observed receiver events. All times are UTC Unix seconds."""
import json
import math
import re
import sqlite3
import time

from station_settings import SITE

STATION_LAT = SITE["lat"]
STATION_LON = SITE["lon"]
DIRECT = frozenset(("adsb_icao", "adsb_icao_nt", "adsb_other"))
OBSERVED = (*DIRECT, "mode_s")
IDENT = re.compile(r"~?[0-9a-f]{6}")
MAX_RANGE = 450  # readsb limit at this site, in nautical miles
PAIR_SECONDS = 120
EPISODE_GAP = 300
CLEAR_SECONDS = 10
HEARTBEAT = 60
LEARN_SECONDS = 60
SQUAWKS = {"7500": "Unlawful interference", "7600": "Radio communications failure", "7700": "General emergency"}
STATES = {"general": "General emergency", "lifeguard": "Lifeguard / medical",
          "minfuel": "Minimum fuel", "nordo": "Radio communications failure",
          "unlawful": "Unlawful interference", "downed": "Downed aircraft indication"}


def number(value, low=-math.inf, high=math.inf):
    if type(value) in (int, float) and math.isfinite(value) and low <= value <= high:
        return value
    return None


def range_bearing(lat1, lon1, lat2, lon2):
    orig, dest = math.radians(lat1), math.radians(lat2)
    delta = math.radians(lon2-lon1)
    east = math.sin(delta)*math.cos(dest)
    north = math.cos(orig)*math.sin(dest)-math.sin(orig)*math.cos(dest)*math.cos(delta)
    dot = math.sin(orig)*math.sin(dest)+math.cos(orig)*math.cos(dest)*math.cos(delta)
    return (round(3440.065*math.atan2(math.hypot(east, north), dot), 2),
            round(math.degrees(math.atan2(east, north)) % 360, 2) % 360)


def direct_fields(ac, *fields):
    for origin in ("mlat", "tisb"):
        other = ac.get(origin, [])
        if not isinstance(other, list) or any(field in other for field in fields):
            return False
    return True


def snapshot(ac, ident, stamp, origin):
    lat = number(ac.get("lat"), -90, 90)
    lon = number(ac.get("lon"), -180, 180)
    age = number(ac.get("seen_pos"), 0, 15)
    nm = bearing = pos_time = None
    if (origin and ac.get("type") in DIRECT and lat is not None and lon is not None and age is not None
            and direct_fields(ac, "lat", "lon")):
        nm, bearing = range_bearing(*origin, lat, lon)
        if nm <= MAX_RANGE:
            pos_time = stamp-age
    if pos_time is None:
        lat = lon = nm = bearing = None
    alt = ac.get("alt_baro")
    alt = 0 if alt == "ground" else number(alt, -2000, 150000)
    if alt is None:
        alt = number(ac.get("alt_geom"), -2000, 150000)
    flight = ac.get("flight")
    return {"hex":ident, "flight":flight.strip()[:24] if isinstance(flight,str) else "",
            "lat":lat, "lon":lon, "pos_ts":pos_time, "alt_ft":alt,
            "ground_speed_kt":number(ac.get("gs"), 0, 4000), "track_deg":number(ac.get("track"), 0, 360),
            "rssi_dbfs":number(ac.get("rssi"), -120, 0), "source":ac.get("type"),
            "range_nm":nm, "bearing":bearing}


def indicators(ac):
    code = ac.get("squawk")
    code = str(code) if isinstance(code, (str, int)) else ""
    if not re.fullmatch(r"[0-7]{4}", code) or not direct_fields(ac, "squawk"):
        code = None
    state = ac.get("emergency")
    if not isinstance(state,str) or (state != "none" and state not in STATES) or not direct_fields(ac,"emergency"):
        state = None
    label = []
    if code in SQUAWKS:
        label.append(SQUAWKS[code])
    if state in STATES and STATES[state] not in label:
        label.append(STATES[state])
    return code, state, " / ".join(label)


class EventLog:
    def __init__(self, db_path, lat=STATION_LAT, lon=STATION_LON):
        if number(lat,-90,90) is None or number(lon,-180,180) is None:
            raise ValueError("Invalid receiver coordinates")
        self.origin = (lat, lon)
        self.site = f"{lat:.6f},{lon:.6f}"
        self.db = sqlite3.connect(db_path, timeout=5)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS air_site(site TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS air_event(id INTEGER PRIMARY KEY, site TEXT NOT NULL,
                kind TEXT NOT NULL, ended_ts INTEGER, data TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS air_page ON air_event(site,id DESC);
            CREATE INDEX IF NOT EXISTS air_open ON air_event(site,kind) WHERE ended_ts IS NULL;
            CREATE INDEX IF NOT EXISTS air_kind ON air_event(site,kind);
        """)
        self.site_match = None
        self.changed_ids = set()
        self._recover()

    def _recover(self):
        data = self.db.execute("SELECT data FROM air_site WHERE site=?", (self.site,)).fetchone()
        self.meta = json.loads(data[0]) if data else dict(since=None, record_nm=None, baseline_source=None)
        self.fixes = {}
        self.alerts = {}
        self.range_event = None
        self.last_stamp = self.next_prune = 0
        self.published_at = {}
        self.clear_at = {}
        self.last_heard = {}
        for row in self.db.execute("SELECT id,data FROM air_event WHERE site=? AND ended_ts IS NULL",(self.site,)):
            event = self._decode(row)
            if event["kind"] == "range":
                self.range_event = event
            else:
                ident = event["hex"]
                self.alerts[ident] = event
                self.last_heard[ident] = self.published_at[ident] = event["last_ts"]

    @staticmethod
    def _decode(row):
        return dict(json.loads(row[1]), id=row[0])

    def _save(self, record):
        data = json.dumps(record, separators=(",",":"), allow_nan=False)
        if "id" in record:
            self.db.execute("UPDATE air_event SET ended_ts=?,data=? WHERE id=? AND site=?",
                            (record["ended_ts"],data,record["id"],self.site))
        else:
            cur = self.db.execute("INSERT INTO air_event(site,kind,ended_ts,data) VALUES(?,?,?,?)",
                                  (self.site,record["kind"],record["ended_ts"],data))
            record["id"] = cur.lastrowid
        self.changed_ids.add(record["id"])

    def summary(self):
        counts = dict(self.db.execute("SELECT kind,COUNT(*) FROM air_event WHERE site=? GROUP BY kind",(self.site,)))
        last_id = self.db.execute("SELECT MAX(id) FROM air_event WHERE site=?",(self.site,)).fetchone()[0]
        return {**self.meta,"total":sum(counts.values()),"range_count":counts.get("range",0),
                "emergency_count":counts.get("emergency",0),"last_id":last_id or 0}

    def page(self, before_id=None, limit=100):
        query = "SELECT id,data FROM air_event WHERE site=?"
        args = [self.site]
        if before_id is not None:
            query += " AND id<?"
            args.append(before_id)
        rows = self.db.execute(query+" ORDER BY id DESC LIMIT ?", (*args,max(0,min(1000,int(limit)))))
        return [self._decode(row) for row in rows]

    def latest(self, limit=100):
        return self.page(limit=limit)

    def get(self, event_id):
        row = self.db.execute("SELECT id,data FROM air_event WHERE site=? AND id=?",
                              (self.site,event_id)).fetchone()
        return self._decode(row) if row else None

    def close(self):
        self.db.close()

    def _seed(self, coverage, now):
        # Import the pre-existing station baseline once. A concurrently refreshed coverage
        # sample may already contain the very position whose event we're validating.
        if self.meta["baseline_source"] == "coverage" or not isinstance(coverage,dict):
            return
        best = coverage.get("site_best")
        since = number(coverage.get("site_since"), 1e9, now)
        if not isinstance(best,dict) or since is None:
            return
        nm = number(best.get("nm"), 0.01, MAX_RANGE)
        ts = number(best.get("ts"), since, now+2)
        if nm is None or ts is None or ts > self.meta["since"]:
            return
        # This dashboard uses a fixed station location. Never import its record for a
        # database opened with a different receiver location.
        if abs(self.origin[0]-STATION_LAT)>.001 or abs(self.origin[1]-STATION_LON)>.001:
            return
        self.meta["baseline_source"] = "coverage"
        self.meta["record_nm"] = max(round(nm,2), self.meta["record_nm"] or 0)

    def _close_alert(self, ident, at, reason):
        event = self.alerts.pop(ident)
        event.update(last_ts=int(self.last_heard.pop(ident)), ended_ts=int(at), end_reason=reason)
        self.published_at.pop(ident,None)
        self.clear_at.pop(ident,None)
        self._save(event)

    def _alert(self, ac, sample, seen_at):
        ident = sample["hex"]
        code,state,label = indicators(ac)
        event = self.alerts.get(ident)
        if label:
            self.clear_at.pop(ident,None)
            if event is None:
                event = {**sample, "kind":"emergency", "ts":int(seen_at), "peak_ts":int(seen_at),
                         "last_ts":int(seen_at), "ended_ts":None, "end_reason":None,
                         "squawk":code,"emergency":state,"label":label, "previous_nm":None,
                         "squawks_seen":[],"states_seen":[]}
                self.alerts[ident] = event
            self.last_heard[ident] = max(seen_at,self.last_heard.get(ident,0))
            changed = "id" not in event
            for value,valid,key in ((code,SQUAWKS,"squawks_seen"),(state,STATES,"states_seen")):
                if value in valid and value not in event[key]:
                    event[key].append(value)
            changed |= event["label"] != label or (code in SQUAWKS and event["squawk"] != code)
            if changed:
                event["peak_ts"] = int(seen_at)
            if changed or seen_at >= self.published_at.get(ident,0)+HEARTBEAT:
                # Keep the original event position for replay, even when the alert
                # continues for many minutes. Add a callsign if one arrives later.
                if not event["flight"] and sample["flight"]:
                    event["flight"] = sample["flight"]
                if code is not None:
                    event["squawk"] = code
                if state is not None:
                    event["emergency"] = state
                event.update(label=label,last_ts=int(self.last_heard[ident]))
                self._save(event)
                self.published_at[ident] = seen_at
        elif event is not None:
            known_clear = ((event["squawk"] not in SQUAWKS or code is not None)
                           and (event["emergency"] not in STATES or state == "none")
                           and (code is not None or state == "none"))
            if known_clear:
                first = self.clear_at.setdefault(ident,seen_at)
                if seen_at >= first+CLEAR_SECONDS:
                    self._close_alert(ident,seen_at,"cleared")
            else:
                self.clear_at.pop(ident,None)

    def _range_candidates(self, sample):
        if sample["pos_ts"] is None:
            return ()
        ident = sample["hex"]
        prev = self.fixes.get(ident)
        if prev:
            old, confirmed = prev
            dt = sample["pos_ts"]-old["pos_ts"]
            if dt <= 0 or (sample["lat"],sample["lon"]) == (old["lat"],old["lon"]):
                return ()
            if dt <= PAIR_SECONDS:
                travelled, _ = range_bearing(old["lat"],old["lon"],sample["lat"],sample["lon"])
                if travelled <= .25 + 1800*dt/3600:
                    self.fixes[ident] = (sample,True)
                    return (sample,) if confirmed else (old,sample)
        self.fixes[ident] = (sample,False)
        return ()

    def _record_range(self, sample, now):
        nm = sample["range_nm"]
        prev = self.meta["record_nm"]
        if prev is not None and nm <= prev:
            return
        self.meta["record_nm"] = nm
        if self.meta["baseline_source"] is None:
            self.meta["baseline_source"] = "first_observations"
        if prev is None or (self.meta["baseline_source"] == "first_observations"
                            and now < self.meta["since"]+LEARN_SECONDS):
            return
        ts = int(sample["pos_ts"])
        event = self.range_event
        if event and event["hex"] != sample["hex"]:
            event.update(ended_ts=event["last_ts"],end_reason="superseded")
            self._save(event)
            event = None
        if event is None:
            event = {"kind":"range","ts":ts,"ended_ts":None,"end_reason":None,"squawk":None,
                     "emergency":None, "label":"New maximum direct range", "previous_nm":prev,
                     "baseline_source":self.meta["baseline_source"]}
        flight = sample["flight"] or event.get("flight","")
        event.update(sample,flight=flight,peak_ts=ts,last_ts=ts)
        self.range_event = event
        self._save(event)

    def observe(self, document, *, wall=None, receiver=None, coverage=None):
        self.changed_ids.clear()
        now = time.time() if wall is None else wall
        if not isinstance(document,dict) or not isinstance(document.get("aircraft"),list):
            return False
        stamp = number(document.get("now"),1e9)
        if stamp is None or not -2 <= now-stamp <= 15:
            return False
        if self.last_stamp > now+2:
            self.fixes.clear()
            self.clear_at.clear()
            self.last_stamp = self.next_prune = 0
        if stamp <= self.last_stamp:
            return False
        self.site_match = None
        if isinstance(receiver,dict):
            lat,lon = number(receiver.get("lat"),-90,90),number(receiver.get("lon"),-180,180)
            if lat is not None and lon is not None:
                self.site_match = abs(lat-self.origin[0])<=.01 and abs(lon-self.origin[1])<=.01
        prior = self.meta.copy()
        try:
            with self.db:
                if self.meta["since"] is None or self.meta["since"] > now+2:
                    self.meta["since"] = int(stamp)
                if self.site_match is not False:
                    self._seed(coverage,now)
                else:
                    self.fixes.clear()
                for ident in list(self.alerts):
                    if self.last_heard[ident] > stamp+EPISODE_GAP:
                        self._close_alert(ident,self.last_heard[ident],"clock_adjusted")
                    elif stamp > self.last_heard[ident]+EPISODE_GAP:
                        self._close_alert(ident,self.last_heard[ident]+EPISODE_GAP,"signal_timeout")
                if self.range_event and abs(stamp-self.range_event["last_ts"]) > EPISODE_GAP:
                    reason = "clock_adjusted" if stamp<self.range_event["last_ts"] else "record_pass_complete"
                    self.range_event.update(ended_ts=self.range_event["last_ts"],end_reason=reason)
                    self._save(self.range_event)
                    self.range_event = None
                farthest = None
                origin = self.origin if self.site_match is not False else None
                for ac in document["aircraft"]:
                    if not isinstance(ac,dict) or ac.get("type") not in OBSERVED:
                        continue
                    ident = ac.get("hex")
                    if not isinstance(ident,str) or not IDENT.fullmatch(ident.lower()):
                        continue
                    age = number(ac.get("seen"),0,15)
                    if age is None:
                        continue
                    sample = snapshot(ac,ident.lower(),stamp,origin)
                    self._alert(ac,sample,stamp-age)
                    for candidate in self._range_candidates(sample):
                        if farthest is None or candidate["range_nm"]>farthest["range_nm"]:
                            farthest = candidate
                if farthest is not None:
                    self._record_range(farthest,stamp)
                if self.meta != prior:
                    self.db.execute("INSERT OR REPLACE INTO air_site VALUES(?,?)",
                                    (self.site,json.dumps(self.meta,allow_nan=False)))
        except Exception:
            self._recover()
            self.changed_ids.clear()
            raise
        if stamp >= self.next_prune:
            self.fixes = {key:pair for key,pair in self.fixes.items() if stamp-pair[0]["pos_ts"]<=PAIR_SECONDS}
            self.next_prune = stamp + PAIR_SECONDS
        self.last_stamp = stamp
        return bool(self.changed_ids) or self.meta != prior
