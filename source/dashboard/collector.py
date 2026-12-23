#!/usr/bin/env python3
"""ADS-B Platform telemetry. Public output is a set of atomic JSON snapshots."""
import argparse
from collections import deque
from datetime import datetime
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
import statistics
import subprocess
import time
from zoneinfo import ZoneInfo

import feeders
from reception_stats import Reception
from insights_backend import Insights, controller_settings


from station_settings import SITE
LOCAL = ZoneInfo(SITE["tz"])
RUN = Path(os.getenv("ADSB_PLATFORM_RUN", "/run/adsb-platform"))
STATE = Path(os.getenv("ADSB_PLATFORM_STATE", "/var/lib/adsb-platform"))
READSB = Path(os.getenv("ADSB_PLATFORM_READSB", "/run/readsb"))
TICK = 2
WEEK = 7 * 86400
BIN_SIZE = 10
BIN_COUNT = 360 // BIN_SIZE
LOW_ALT = 5000
FIELDS = ["ts", "aircraft", "positioned", "msg_s", "signal_dbfs", "range_nm",
          "temp_c", "cpu_pct", "ghz", "ram_used_mb", "disk_used_gb"]
# These four slots are part of the original on-disk format, not a host limit.
LEGACY_CORES = 4
for i in range(LEGACY_CORES):
    FIELDS.extend([f"core{i}_pct", f"core{i}_ghz"])
# SQLite stores ordered arrays of minute values. Append new fields after all
# previous columns so an upgrade can read the existing station history in place.
RF_FIELDS = ("gain_db", "rtl_agc_pct", "peak_signal_dbfs", "noise_dbfs",
             "snr_db", "strong_pct", "corrected_pct")
FIELDS.extend(RF_FIELDS)
FIELDS.append("fan_duty_pct")

RESERVED_INDEX = len(FIELDS)
FIELDS.append("_reserved_27")
FIELDS.extend(("fan_high_s", "fan_observed_s"))
DROP_FIELD = "sdr_dropped_per_min"


def public_columns(values):
    return [*values[:RESERVED_INDEX], *values[RESERVED_INDEX+1:len(FIELDS)]]


def compact(data):
    return json.dumps(data, separators=(",", ":"), allow_nan=False)


def publish(name, value):
    target = RUN / (name + ".json")
    tmp = target.with_suffix(".tmp")
    tmp.write_text(compact(value), encoding="utf-8")
    tmp.chmod(0o644)
    tmp.replace(target)


def read_file(path):
    try:
        return Path(path).read_text().strip()
    except (OSError, UnicodeError):
        return ""


def read_json(path):
    try:
        value = json.loads(path.read_bytes())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return value
    return None


def sysnum(path, divisor=1):
    try:
        return round(int(read_file(path)) / divisor, 3)
    except ValueError:
        return None


def day_key(ts):
    return datetime.fromtimestamp(ts, LOCAL).date().isoformat()


def throttle_flags():
    binary = shutil.which("vcgencmd")
    if not binary:
        return None
    try:
        res = subprocess.run([binary, "get_throttled"], timeout=2, capture_output=True, text=True)
        if res.returncode or not re.fullmatch(r"throttled=0[xX][0-9a-fA-F]+", res.stdout.strip()):
            return None
        raw = int(res.stdout.strip().split("=")[1], 16)
        flags = ["Undervoltage", "Frequency capped", "Throttling", "Soft temperature limit"]
        return {"raw": raw, "current": [v for bit, v in enumerate(flags) if raw & (1 << bit)],
                "past": [v for bit, v in enumerate(flags) if raw & (1 << (bit + 16))]}
    except (OSError, subprocess.TimeoutExpired):
        return None


def rtl_present():
    usb_root = Path("/sys/bus/usb/devices")
    if not usb_root.is_dir():
        return None
    for device in usb_root.glob("*/idVendor"):
        if read_file(device) == "0bda" and read_file(device.parent / "idProduct") in ("2832", "2838"):
            return True
    return False


def temperature_inputs(sys_class=Path("/sys/class")):
    """Select CPU sensors by driver or zone type. The first zone can be a GPU or SSD."""
    paths = []
    for zone in (sys_class/"thermal").glob("thermal_zone*"):
        kind = read_file(zone/"type").lower().replace("-", "_")
        if re.fullmatch(r"(?:cpu|soc)\d*(?:_?thermal|_temp)?|x86_pkg_temp", kind):
            paths.append(zone/"temp")
    for hw in (sys_class/"hwmon").glob("hwmon*"):
        driver = read_file(hw/"name")
        if driver in ("coretemp", "k10temp", "zenpower"):
            labels = {read_file(p): p.with_name(p.name.replace("_label", "_input"))
                      for p in hw.glob("temp*_label")}
            # Some AMD processors add a control offset to Tctl. Prefer the actual die reading.
            if "Tdie" in labels:
                paths.append(labels["Tdie"])
            else:
                paths.extend(p for label, p in labels.items()
                             if label.startswith(("Package id ", "Core ")) or label == "Tctl")
    return paths


def cpu_temperature(paths):
    readings = (sysnum(path, 1000) for path in paths)
    return max((t for t in readings if t is not None and -40 <= t <= 150), default=None)


FAN_GPIO = 26


def uint_cells(path):
    """Decode device-tree u32 properties (always big-endian)."""
    try:
        data = path.read_bytes()
    except OSError:
        return ()
    if len(data) % 4 or len(data) > 4096:
        return ()
    return tuple(int.from_bytes(data[i:i+4], "big") for i in range(0, len(data), 4))


def dt_fan_spec(tree):
    """Resolve the running tree's BCM controller and the fan driven by its GPIO line."""
    spec = {"node": None, "active_low": None,
            "speeds": {}, "other_gpiofans": 0}
    if not tree.is_dir():
        return spec
    # Broadcom's GPIO namespace starts at line zero on these Pi 3 controllers.
    # Avoid interpreting expander line 26 as BCM GPIO 26.
    soc = set()
    gpiofans = []
    for path in tree.rglob("compatible"):
        node = path.parent
        compatible = set(read_file(path).rstrip("\0").split("\0"))
        if read_file(node/"status").rstrip("\0") not in ("", "ok", "okay"):
            continue
        if compatible.intersection({"brcm,bcm2835-gpio", "brcm,bcm2711-gpio"}):
            soc.update(uint_cells(node/"phandle") or uint_cells(node/"linux,phandle"))
        if "gpio-fan" in compatible:
            gpiofans.append(node)
    matches = []
    for node in gpiofans:
        pins = uint_cells(node/"gpios")
        if len(pins) == 3 and pins[0] in soc and pins[1] == FAN_GPIO:
            matches.append((node,pins[2]))
    spec["other_gpiofans"] = len(gpiofans) - len(matches)
    if len(matches) != 1:
        return spec
    node, flags = matches[0]
    values = uint_cells(node/"gpio-fan,speed-map")
    speeds = {value:rpm for rpm,value in zip(values[::2],values[1::2])} if len(values)%2==0 else {}
    spec.update(node=node.resolve(), active_low=bool(flags & 1), speeds=speeds)
    return spec


def parse_gpio_status(tool, output):
    """Read the observed level only after confirming BCM 26 is an output."""
    if tool == "pinctrl":
        match = re.search(r"(?im)^\s*26:\s*op\b[^|\r\n]*\|\s*(hi|lo)\b", output)
        return (match[1].lower() == "hi") if match else None
    for line in output.splitlines():
        if re.match(r"(?i)^\s*GPIO\s+26\s*:",line) and re.search(r"(?i)\bfunc=OUTPUT\b", line):
            match = re.search(r"\blevel=([01])\b", line)
            if match:
                return match[1] == "1"
    return None


def gpio_level():
    for tool in ("pinctrl", "raspi-gpio"):
        binary = shutil.which(tool)
        if not binary:
            continue
        try:
            output = subprocess.run([binary,"get",str(FAN_GPIO)], capture_output=True, text=True, timeout=1)
        except (OSError,subprocess.TimeoutExpired):
            continue
        if output.returncode == 0:
            high = parse_gpio_status(tool, output.stdout)
            if high is not None:
                return high
    return None


def fan_reading(sys_class=Path("/sys/class"), spec=None, line_reader=gpio_level):
    """Prefer evidence for this fan. Read-only line telemetry never proves rotation."""
    if spec is None:
        spec = dt_fan_spec(Path("/sys/firmware/devicetree/base"))
    def integer(path):
        value = read_file(path)
        return int(value) if re.fullmatch(r"[0-9]{1,9}",value) else None

    def same_node(device):
        return spec["node"] and any(p.is_dir() and p.resolve() == spec["node"]
                                    for p in (device/"of_node",device/"device/of_node"))

    measured = []
    modes = []
    for hw in sorted((sys_class / "hwmon").glob("hwmon*")):
        name = read_file(hw/"name")
        driver = name.lower().replace("-", "").replace("_","")
        for pin in sorted(hw.glob("fan*_input")):
            match = re.fullmatch(r"fan(\d+)_input",pin.name)
            if not match or not driver or driver == "gpiofan":
                # Linux gpio-fan reports the configured RPM for the requested
                # GPIO level. It has no measured rotation input.
                continue
            channel = "fan"+match[1]
            if integer(hw/(channel+"_enable")) == 0 or integer(hw/(channel+"_fault")) == 1:
                continue
            label = read_file(hw/(channel+"_label"))
            associated = same_node(hw) or re.search(r"\b(?:bcm(?:\s*gpio)?|gpio)[\s_-]*26\b",label,re.I)
            if associated:
                rpm = integer(pin)
                if rpm is not None:
                    measured.append(rpm)
        if same_node(hw) and driver in ("gpiofan", "pwmfan"):
            duty = integer(hw/"pwm1")
            if duty is not None and duty <= 255:
                modes.append(duty > 0 and not (driver == "pwmfan" and integer(hw/"pwm1_enable") == 0))
    if len(measured) == 1:
        return {"state": "spinning" if measured[0] else "stopped"}
    command = read_json(Path("/run/pi24-fan-control/status.json"))
    duty, updated = command.get("duty_pct"), number(command.get("monotonic"))
    if type(duty) is int and 0 <= duty <= 100 and updated is not None and 0 <= time.monotonic() - updated < 4:
        fan = {"state": "commanded_on" if duty else "commanded_off", "duty_pct": duty}
        fan.update(controller_settings(command))
        if isinstance(command.get("starts"), list) and command["starts"]:
            fan["starts"] = command["starts"]
        return fan
    # A direct GPIO override can leave the thermal driver's requested level
    # unchanged. Prefer the observed output when the overlay identifies the fan.
    if spec["active_low"] is not None:
        high = line_reader()
        if high is not None:
            logical = int(high != spec["active_low"])
            speeds = spec["speeds"]
            if not speeds or logical in speeds:
                on = speeds[logical] > 0 if speeds else bool(logical)
                return {"state": "commanded_on" if on else "commanded_off"}
    # Thermal cooling class devices don't always link back to their DT node.
    # Only use the name fallback for one live gpio-fan and one gpio-fan device.
    thermal = []
    for dev in sorted((sys_class/"thermal").glob("cooling_device*")):
        name = read_file(dev/"type")
        if name.lower().replace("-","").replace("_","") == "gpiofan":
            thermal.append(dev)
    for dev in thermal:
        if not (same_node(dev) or (spec["node"] and not spec["other_gpiofans"] and len(thermal)==1)):
            continue
        state, highest = integer(dev/"cur_state"), integer(dev/"max_state")
        if highest is not None and state is not None and 0 < highest and state <= highest:
            speeds=sorted(spec["speeds"].values())
            on = speeds[state] > 0 if len(speeds)==highest+1 else state > 0
            return {"state": "commanded_on" if on else "commanded_off"}
    if len(modes) == 1:
        return {"state": "commanded_on" if modes[0] else "commanded_off"}
    return {"state": "unknown"}


class Health:
    def __init__(self):
        self.ticks = {}
        self.flags = None
        self.usb = None
        self.probed = -1000
        tree = Path("/sys/firmware/devicetree/base")
        self.pi = read_file(tree/"model").startswith("Raspberry Pi")
        self.fan_spec = dt_fan_spec(tree) if self.pi else None
        self.temperature_paths = temperature_inputs()
        self.expect_usb = os.getenv("ADSB_PLATFORM_EXPECT_USB", "1") != "0"

    def sample(self, now):
        cpus = {}
        for row in read_file("/proc/stat").splitlines():
            fields = row.split()
            if not fields or not re.fullmatch(r"cpu\d*", fields[0]):
                continue
            counters = [int(x) for x in fields[1:9]]  # guest time is included in user/nice
            idle = sum(counters[3:5])
            total = sum(counters)
            old_total, old_idle = self.ticks.get(fields[0], (total, idle))
            self.ticks[fields[0]] = (total, idle)
            delta = total - old_total
            cpus[fields[0]] = round(100 * min(1, max(0, 1 - (idle-old_idle)/delta)), 1) if delta > 0 else None
        cores = []
        for key in sorted((k for k in cpus if k != "cpu"), key=lambda k: int(k[3:])):
            clock = Path("/sys/devices/system/cpu") / key / "cpufreq"
            ghz = sysnum(clock / "scaling_cur_freq", 1e6)
            if ghz is None:
                ghz = sysnum(clock / "cpuinfo_cur_freq", 1e6)
            cores.append({"id": int(key[3:]), "pct": cpus[key], "ghz": ghz})
        mem = {}
        for row in read_file("/proc/meminfo").splitlines():
            key, _, val = row.partition(":")
            if key in ("MemTotal", "MemAvailable"):
                mem[key] = int(val.split()[0]) / 1024
        disk = shutil.disk_usage(STATE if STATE.is_dir() else "/")
        uptime_raw = read_file("/proc/uptime").split()
        uptime = int(float(uptime_raw[0])) if uptime_raw else None
        if time.monotonic() - self.probed >= 30:
            self.flags = throttle_flags() if self.pi else None
            self.usb = rtl_present() if self.expect_usb else None
            self.probed = time.monotonic()
        return {"cpu_pct": cpus.get("cpu"), "cores": cores,
                "temp_c": cpu_temperature(self.temperature_paths),
                "ghz": max((c["ghz"] for c in cores if c["ghz"] is not None), default=None),
                "ram_total_mb": round(mem["MemTotal"], 1) if "MemTotal" in mem else None,
                "ram_used_mb": round(mem["MemTotal"] - mem["MemAvailable"], 1) if len(mem) == 2 else None,
                "disk_used_gb": round(disk.used / 2**30, 3), "disk_total_gb": round(disk.total / 2**30, 3),
                "uptime_s": uptime, "boot_ts": int(now) - uptime if uptime is not None else None,
                "usb": self.usb, "usb_expected": self.expect_usb, "throttle": self.flags,
                "fan": fan_reading(spec=self.fan_spec) if self.pi else None}


def range_bearing(lat, lon):
    """Great-circle distance in nautical miles and initial true bearing."""
    origin, target = math.radians(SITE["lat"]), math.radians(lat)
    dlon = math.radians(lon - SITE["lon"])
    a = math.sin((target-origin)/2)**2 + math.cos(origin)*math.cos(target)*math.sin(dlon/2)**2
    dist = 2 * 3440.065 * math.asin(math.sqrt(min(1, max(0, a))))
    y = math.sin(dlon) * math.cos(target)
    x = math.cos(origin)*math.sin(target) - math.sin(origin)*math.cos(target)*math.cos(dlon)
    return round(dist, 2), round(math.degrees(math.atan2(y,x)) % 360, 2) % 360


def direct_position(ac):
    if ac.get("type") not in ("adsb_icao", "adsb_icao_nt", "adsb_other"):
        return False
    return not any(key in (ac.get(src) or []) for src in ("mlat", "tisb") for key in ("lat", "lon"))


def local_stats(now, since):
    stats = read_json(READSB / "stats.json")
    readings = {}
    stamp = number(stats.get("now"))
    gain = number(stats.get("gain_db"))
    if stamp is not None and stamp >= since and -2 <= now-stamp <= 90 and gain is not None:
        # On this RTL tuner readsb encodes hardware AGC as 59.0. Its actual
        # RF gain in that mode is unknown. --gain auto can select either mode.
        if gain == 59.0:
            readings["rtl_agc_pct"] = 100
        elif 0 <= gain < 59.0:
            readings.update(gain_db=gain, rtl_agc_pct=0)

    period = stats.get("last1min")
    if not isinstance(period, dict) or not isinstance(period.get("local"), dict):
        return readings
    start, end = number(period.get("start")), number(period.get("end"))
    if start is None or end is None or start < since or not 0 < end-start <= 90 or not -2 <= now-end <= 90:
        return readings
    local = period["local"]
    dropped = local.get("samples_dropped")
    processed = local.get("samples_processed")
    # Reject startup fragments, frozen reports and empty SDR windows. A
    # working receiver can report zero drops even when no aircraft are heard.
    has_input = ("samples_processed" not in local or
                 (type(processed) is int and processed >= 0 and (processed > 0 or dropped)))
    if (type(dropped) is int and 0 <= dropped <= 2**64 - 1 and has_input and
            55 <= end - start <= 65 and -2 <= now - end <= 75):
        readings[DROP_FIELD] = round(dropped * 60 / (end - start), 3)
        readings["sdr_drop_window"] = [start, end]
    for source, field in (("signal", "signal_dbfs"), ("noise", "noise_dbfs"), ("peak_signal", "peak_signal_dbfs")):
        dbfs = number(local.get(source))
        if dbfs is not None and -120 < dbfs <= 0:
            readings[field] = dbfs
    if "signal_dbfs" in readings:
        readings["signal_source"] = "local_sdr_1m"
        if "noise_dbfs" in readings:
            readings["snr_db"] = round(readings["signal_dbfs"] - readings["noise_dbfs"], 1)
    counts = local.get("accepted")
    if isinstance(counts, list) and counts and all(type(x) is int and x >= 0 for x in counts):
        accepted = sum(counts)
        readings.update(msg_s=round(accepted/(end-start), 2), msg_source="local_sdr_1m")
        if accepted:
            readings["corrected_pct"] = round(100 * sum(counts[1:]) / accepted, 3)
            strong = local.get("strong_signals")
            if type(strong) is int and 0 <= strong <= accepted:
                readings["strong_pct"] = round(100 * strong / accepted, 3)
    return readings


class Receiver:
    def __init__(self):
        self.previous = None
        self.last_msg = None

    def sample(self, now, since):
        data = read_json(READSB / "aircraft.json")
        stamp = number(data.get("now"))
        age = round(now-stamp, 1) if stamp is not None else None
        fresh = age is not None and -2 <= age <= 15 and isinstance(data.get("aircraft"), list)
        meta = read_json(READSB / "receiver.json")
        loc_lat, loc_lon = number(meta.get("lat")), number(meta.get("lon"))
        site_match = None if loc_lat is None or loc_lon is None else (
            abs(loc_lat - SITE["lat"]) < 0.001 and abs(loc_lon - SITE["lon"]) < 0.001)
        radio = {"fresh": fresh, "age_s": max(0,age) if age is not None else None,
                 "aircraft": None, "positioned": None, "msg_s": None, "decoder_msg_s": None, "signal_dbfs": None,
                 "farthest": None, "last_msg_ts": self.last_msg, "site_match":site_match,
                 "msg_source": None, "signal_source":None}
        radio[DROP_FIELD] = None
        radio.update(dict.fromkeys(RF_FIELDS))
        if not fresh:
            self.previous = None
            return radio, []
        counter = number(data.get("messages"))
        if counter is not None:
            if self.previous:
                old_stamp, old_counter = self.previous
                duration = stamp - old_stamp
                if 0 < duration <= 30 and counter >= old_counter:
                    radio["msg_s"] = round((counter-old_counter) / duration, 2)
                    radio["decoder_msg_s"] = radio["msg_s"]
                    radio["msg_source"] = "decoder_total"
            if self.previous is None or stamp != self.previous[0]:
                self.previous = (stamp, counter)
        points, rssis = [], []
        radio.update(aircraft=0, positioned=0)
        for ac in data["aircraft"]:
            if not isinstance(ac, dict):
                continue
            seen = number(ac.get("seen"))
            if seen is None or not 0 <= seen <= 60:
                continue
            radio["aircraft"] += 1
            last_heard = stamp-seen
            is_direct = direct_position(ac)
            if last_heard >= since and (is_direct or ac.get("type") == "mode_s"):
                self.last_msg = max(self.last_msg or 0, last_heard)
            rssi = number(ac.get("rssi"))
            if last_heard >= since and is_direct and rssi is not None and -49.4 < rssi <= 0:
                rssis.append(rssi)
            lat, lon, posage = (number(ac.get(k)) for k in ("lat","lon","seen_pos"))
            if None in (lat, lon, posage) or abs(lat)>90 or abs(lon)>180 or not 0 <= posage <= 60:
                continue
            radio["positioned"] += 1
            if site_match is False or not is_direct or stamp-posage < since:
                continue
            dist, bearing = range_bearing(lat,lon)
            if dist > 450:  # this receiver's readsb --max-range, NM
                continue
            alt = ac.get("alt_baro")
            if alt == "ground":
                alt = 0
            elif number(alt) is None:
                alt = number(ac.get("alt_geom"))
            flight = str(ac.get("flight") or "").strip() or str(ac.get("hex") or "Unknown")
            points.append({"nm":dist, "bearing":bearing, "flight":flight[:24],
                           "alt_ft":alt, "ts":int(stamp-posage)})
        if rssis:
            radio["signal_dbfs"] = round(statistics.median(rssis), 1)
            radio["signal_source"] = "track_median"
        radio.update(local_stats(now, since))
        radio.update(last_msg_ts=self.last_msg, farthest=max(points,key=lambda p:p["nm"],default=None))
        return radio, points


def create_db():
    STATE.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(STATE / "telemetry.sqlite3", timeout=5)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, val TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS minutes (ts INTEGER PRIMARY KEY, vals TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sdr_drop_minutes (
            ts INTEGER PRIMARY KEY, center_error REAL NOT NULL, rate REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS fan_starts (ts INTEGER PRIMARY KEY, duty INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS coverage (scope TEXT, bin INTEGER, record TEXT NOT NULL,
                                             PRIMARY KEY(scope, bin));
        CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, ts INTEGER, kind TEXT, text TEXT);
        CREATE TABLE IF NOT EXISTS markers (ts INTEGER PRIMARY KEY, label TEXT NOT NULL);
    """)
    return db


class Archive:
    def __init__(self, db, now):
        self.db = db
        self.reception = Reception(db, LOCAL)
        self.started = int(now)
        with db:
            db.execute("INSERT OR IGNORE INTO meta VALUES ('since',?)", (str(self.started),))
        self.since = int(db.execute("SELECT val FROM meta WHERE key='since'").fetchone()[0])
        self.markers = list(db.execute("SELECT ts,label FROM markers ORDER BY ts"))
        self.cache = {}
        for scope, idx, value in db.execute("SELECT scope,bin,record FROM coverage"):
            self.cache.setdefault(scope, {})[idx] = json.loads(value)
        self.dirty = set()
        self.transitions = {}
        self.bucket = None
        self.samples = []
        self.insights = Insights(db, self.event)
        self.last_drop_window = None
        self.last_fan_starts = []
        # Track additional Linux CPU IDs in discovery order. A sparse ID or a
        # different CPU count after reboot must not shift existing measurements.
        saved = db.execute("SELECT val FROM meta WHERE key='extra_cpu_ids'").fetchone()
        self.extra_cores = json.loads(saved[0]) if saved else []
        self.core_ids = set(range(LEGACY_CORES)).union(self.extra_cores)
        self.extra_fields = [f"core{i}_{k}" for i in self.extra_cores for k in ("pct", "ghz")]
        self.minute_rows = deque()
        for ts, vals in db.execute("SELECT ts,vals FROM minutes WHERE ts >= ? ORDER BY ts", (int(now)-WEEK-60,)):
            row = [ts, *json.loads(vals)]
            row.extend([None] * (len(FIELDS) - len(row)))
            self.minute_rows.append(row)
        self.event(now, "station", "Dashboard collector started")

    def event(self, now, kind, text):
        self.db.execute("INSERT INTO events(ts,kind,text) VALUES(?,?,?)",(int(now),kind,text))

    def transition(self, now, key, value, label, kind):
        if key in self.transitions and self.transitions[key] != value:
            self.event(now, kind, f"{label}: {value}")
        self.transitions[key] = value

    def changes(self, now, radio, health, networks):
        self.transition(now,"data","updating" if radio["fresh"] else "stale or unavailable","Aircraft data","radio")
        if health["usb"] is not None:
            self.transition(now,"usb","connected" if health["usb"] else "disconnected","FlightStick","hardware")
        if health["throttle"] is not None:
            self.transition(now,"power",", ".join(health["throttle"]["current"]) or "normal","Power and temperature","hardware")
        for f in networks:
            for key in ("service","link","mlat"):
                self.transition(now,f["id"] + key,f[key],f["name"] + " " + key,"feeder")
            if isinstance(f.get("peers"), int):
                value = f["peers"] > 0
                key = f["id"]+"sync"
                if value and self.transitions.get(key) is not True:
                    self.event(now,"mlat",f"{f['name']} synchronized with {f['peers']} peers")
                elif not value and self.transitions.get(key) is True:
                    self.event(now,"mlat",f"{f['name']} reported zero synchronized peers")
                self.transitions[key] = value

    def ranges(self, points):
        for p in points:
            ts = p["ts"]
            stage = next((m[0] for m in reversed(self.markers) if ts >= m[0]), "original")
            idx = int((p["bearing"] + BIN_SIZE/2) // BIN_SIZE) % BIN_COUNT
            scopes = ["site", "d"+day_key(ts), "e"+str(stage)]
            if p["alt_ft"] is not None and p["alt_ft"] < LOW_ALT:
                scopes.append("l"+str(stage))
            for scope in scopes:
                records = self.cache.setdefault(scope,{})
                if idx not in records or p["nm"] > records[idx]["nm"]:
                    records[idx] = p
                    self.dirty.add((scope,idx))

    def flush_ranges(self):
        self.db.executemany("INSERT OR REPLACE INTO coverage VALUES(?,?,?)",
                            [(s,i,compact(self.cache[s][i])) for s,i in self.dirty])
        self.dirty.clear()

    def coverage(self, now):
        day = day_key(now)
        def bins(scope):
            return [self.cache.get(scope,{}).get(i,{}).get("nm") for i in range(BIN_COUNT)]
        def best(scope):
            return max(self.cache.get(scope,{}).values(),key=lambda p:p["nm"],default=None)
        prev = self.markers[-2][0] if len(self.markers) >= 2 else "original"
        last = self.markers[-1] if self.markers else None
        after = str(last[0]) if last else "none"
        return {"ts":int(now),"bin_deg":BIN_SIZE,"day":day,"site_since":self.since,"low_alt_ft":LOW_ALT,
                "comparison":self.reception.report(now),
                "today":bins("d"+day),"site":bins("site"),"today_best":best("d"+day),"site_best":best("site"),
                "before":bins("e"+str(prev)), "after":bins("e"+after),
                "low_before":bins("l"+str(prev)), "low_after":bins("l"+after),
                "marker":{"ts":last[0],"label":last[1]} if last else None,
                "before_since":self.since if prev == "original" else prev}

    def close_bucket(self, now):
        durations = self.insights.take_minute(self.bucket)
        if self.samples:
            values = []
            for key in FIELDS[1:] + self.extra_fields:
                nums = [row[key] for row in self.samples if row.get(key) is not None]
                if key in durations:
                    value = durations[key]
                elif key == "gain_db":
                    # RTL gain steps are discrete. Use the last known mode;
                    # switching to tuner AGC during the minute leaves a gap.
                    value = next((r.get(key) for r in reversed(self.samples) if r.get("rtl_agc_pct") is not None), None)
                elif key in ("range_nm", "peak_signal_dbfs"):
                    value = max(nums, default=None)
                else:
                    value = round(statistics.mean(nums), 3) if nums else None
                values.append(value)
            # After an in-minute service restart keep the previous partial bucket if already recorded.
            cursor = self.db.execute("INSERT OR IGNORE INTO minutes VALUES(?,?)",(self.bucket,compact(values)))
            if cursor.rowcount:
                self.minute_rows.append([self.bucket,*values])
        self.samples.clear()
        while self.minute_rows and self.minute_rows[0][0] < int(now) - WEEK - 60:
            self.minute_rows.popleft()
        self.db.execute("DELETE FROM minutes WHERE ts < ?", (int(now)-WEEK-60,))
        self.db.execute("DELETE FROM events WHERE id < (SELECT id FROM events ORDER BY id DESC LIMIT 1 OFFSET 999)")
        oldest_day = "d"+day_key(now-WEEK-86400)
        for scope in list(self.cache):
            if scope.startswith("d") and scope < oldest_day:
                self.db.execute("DELETE FROM coverage WHERE scope=?",(scope,))
                del self.cache[scope]
                self.dirty = {(s,i) for s,i in self.dirty if s != scope}
        self.flush_ranges()
        self.db.execute("DELETE FROM fan_starts WHERE ts < ?", (int(now)-WEEK-60,))
        self.insights.prune_markers(now)
        self.db.execute("DELETE FROM sdr_drop_minutes WHERE ts < ?", (int(now)-WEEK-60,))
        self.db.commit()
        rates = dict(self.db.execute("SELECT ts,rate FROM sdr_drop_minutes"))
        # Keep the existing SQLite minute-vector layout. The new counter has
        # its own source timestamps and can arrive after a telemetry row closes.
        width = len(FIELDS) + len(self.extra_fields)
        rows = [[*public_columns(row), rates.get(row[0]), *row[len(FIELDS):width],
                 *([None] * (width - len(row)))] for row in self.minute_rows]
        starts = list(self.db.execute("SELECT ts,duty FROM fan_starts ORDER BY ts"))
        publish("history",{"ts":int(now),"fields":[*public_columns(FIELDS), DROP_FIELD, *self.extra_fields],"rows":rows,"fan_starts":starts,
                           "cooling_events":self.insights.markers(now)})

    def record_drop_window(self, radio):
        """Assign a decoder window to the minute containing its midpoint."""
        window = radio.get("sdr_drop_window")
        if window is None or window == self.last_drop_window:
            return
        start, end = window
        center = (start + end) / 2
        minute = int(center // 60) * 60
        error = abs(center - (minute + 30))
        # An overlapping rolling window can arrive after its chart minute
        # closed. Keep only the best-aligned measurement, including on restart.
        self.db.execute("""
            INSERT INTO sdr_drop_minutes(ts,center_error,rate) VALUES(?,?,?)
            ON CONFLICT(ts) DO UPDATE SET center_error=excluded.center_error, rate=excluded.rate
            WHERE excluded.center_error < sdr_drop_minutes.center_error
        """, (minute, error, radio[DROP_FIELD]))
        self.last_drop_window = window

    def record(self, now, system, radio):
        self.record_drop_window(radio)
        added = sorted({c["id"] for c in system["cores"]} - self.core_ids)
        if added:
            self.core_ids.update(added)
            self.extra_cores.extend(added)
            self.extra_fields.extend(f"core{i}_{k}" for i in added for k in ("pct", "ghz"))
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('extra_cpu_ids', ?)",
                            (compact(self.extra_cores),))
        fan = system.get("fan") or {}
        starts = fan.get("starts", [])
        if starts != self.last_fan_starts:
            # Each start is reported for two minutes, including across a poll or
            # collector restart. Keep its original second on the graph.
            valid = [entry for entry in starts if isinstance(entry, list) and len(entry) == 2
                     and all(type(n) is int for n in entry)
                     and now - WEEK <= entry[0] <= now + 5 and 0 < entry[1] <= 100]
            self.db.executemany("INSERT OR IGNORE INTO fan_starts VALUES (?,?)", valid)
            self.last_fan_starts = starts
        minute = int(now)//60*60
        if minute != self.bucket:
            self.close_bucket(now)
            self.bucket = minute
        sample = {**radio, **system,
                  "fan_duty_pct": fan.get("duty_pct"),
                  "range_nm": radio["farthest"]["nm"] if radio["farthest"] else None}
        for core in system["cores"]:
            sample["core%d_pct"%core["id"]] = core["pct"]
            sample["core%d_ghz"%core["id"]] = core["ghz"]
        self.samples.append(sample)

    def events(self, now):
        records = self.db.execute("SELECT ts,kind,text FROM events ORDER BY id DESC LIMIT 150")
        return {"ts":int(now),"events":[{"ts":ts,"kind":kind,"text":text} for ts,kind,text in records]}


def run(once=False):
    RUN.mkdir(parents=True,exist_ok=True)
    now = time.time()
    db = create_db()
    archive = Archive(db,now)
    health = Health()
    receiver = Receiver()
    next_detail = 0
    stopped = False
    def stop(*_):
        nonlocal stopped
        stopped = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        while not stopped:
            start = time.monotonic()
            now = time.time()
            system = health.sample(now)
            radio, points = receiver.sample(now, archive.since)
            networks = feeders.collect()
            alerts = archive.insights.sample(now, system, radio, networks, feeders.has_recent_snapshot())
            archive.reception.sample(now, radio, points)
            archive.ranges(points)
            archive.changes(now,radio,system,networks)
            archive.record(now,system,radio)
            publish("live",{"ts":int(now),"started_at":archive.started,"site":SITE,
                            "radio":radio,"system":system,"alerts":alerts,"feeders":networks,"units":feeders.units()})
            if start >= next_detail:
                publish("coverage",archive.coverage(now))
                publish("events",archive.events(now))
                next_detail = start + 10
            if once:
                break
            while not stopped and (left := TICK - (time.monotonic()-start)) > 0:
                time.sleep(min(left,0.25))
    finally:
        archive.close_bucket(time.time())
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once",action="store_true",help="Sample once and exit")
    run(parser.parse_args().once)
