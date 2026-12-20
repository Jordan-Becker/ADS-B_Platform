"""Read local feeder evidence. Published fields are allowlisted; raw logs never leave here."""
import ipaddress
import json
import calendar
import itertools
import math
import os
from pathlib import Path
import re
import subprocess
import threading
import time

import airplanes_status

NETWORKS = (
    ("flightaware", "FlightAware", "piaware"),
    ("fr24", "Flightradar24", "fr24feed"),
    ("adsbx", "ADS-B Exchange", "adsbexchange-feed"),
    ("radarbox", "RadarBox", "rbfeeder"),
    ("planefinder", "Plane Finder", "pi24-planefinder"),
    ("airplaneslive", "Airplanes.Live", "pi24-airplanes-feed"),
)
UNITS = ("readsb", "tar1090", "lighttpd", "ssh", "piaware", "fr24feed",
         "adsbexchange-feed", "adsbexchange-mlat", "rbfeeder",
         "pi24-planefinder", "pfclient", "pi24-airplanes-feed", "pi24-airplanes-mlat",
         "airplanes-feed", "airplanes-mlat")
# mlat-client prints a summary roughly once in 15 minutes on this receiver.
REPORT_WINDOW = 20 * 60
_REFRESH = 45
_lock = threading.Lock()
_pending = False
_last_refresh = -float("inf")
_states = {unit: "Unknown" for unit in UNITS}
_rows = []


def blank_row(network):
    key, name, _ = network
    return dict(id=key, name=name, service="Unknown", link="Unknown", mlat="Unknown",
                peers=None, positions=None, last_activity=None, detail="Awaiting status report.")


def run(args, timeout=4):
    try:
        result = subprocess.run(args, capture_output=True, text=True, errors="replace",
                                timeout=timeout, env={**os.environ, "LC_ALL": "C", "SYSTEMD_COLORS": "0"})
        return result.stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def systemd_units():
    raw = run(["systemctl", "show", "--no-pager", "--property=Id,ActiveState,LoadState,ControlGroup,InvocationID,MainPID",
               *(name + ".service" for name in UNITS)])
    result = {}
    for block in raw.split("\n\n"):
        props = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        unit = props.get("Id", "").removesuffix(".service")
        if unit in UNITS:
            state = props.get("ActiveState", "unknown")
            props["display"] = ("Missing" if props.get("LoadState") == "not-found" else
                                {"active": "Running", "inactive": "Stopped"}.get(state, state.capitalize()))
            result[unit] = props
    return result


def airplanes_unit(meta, suffix):
    names = ["airplanes-" + suffix, "pi24-airplanes-" + suffix]
    for state in ("Running", "Stopped", "Failed"):
        for name in names:
            if meta.get(name, {}).get("display") == state:
                return name
    return next((n for n in names if meta.get(n, {}).get("display") not in (None, "Missing")), names[-1])


def journal_reports(meta, now):
    args = ["journalctl", "--quiet", "--no-pager", "-b", "-o", "json",
            "--output-fields=_SYSTEMD_UNIT,_SYSTEMD_INVOCATION_ID,_PID,MESSAGE",
            "--since", f"@{int(now) - REPORT_WINDOW}"]
    tracked = ("piaware", "adsbexchange-mlat", "adsbexchange-feed", "rbfeeder")
    other_args = args + ["-n", "1000"]
    for name in tracked:
        other_args.extend(["-u", name + ".service"])
    mlat_unit = airplanes_unit(meta, "mlat")
    result = {unit: [] for unit in (*tracked, mlat_unit)}
    # A burst of unrelated feeder logs must not push out the last MLAT summary.
    mlat_lines = (run(args + ["-n", "200", "-u", mlat_unit + ".service"]).splitlines()
                  if meta.get(mlat_unit, {}).get("display") == "Running" else ())
    for line in itertools.chain(run(other_args).splitlines(), mlat_lines):
        try:
            item = json.loads(line)
            unit = item["_SYSTEMD_UNIT"].removesuffix(".service")
            stamp = int(item["__REALTIME_TIMESTAMP"]) // 1_000_000
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        invocation = meta.get(unit, {}).get("InvocationID")
        # These station units are system services on Bookworm. Require the current
        # invocation to avoid carrying a previous process's figures over a restart.
        if unit == mlat_unit and (not invocation or item.get("_SYSTEMD_INVOCATION_ID") != invocation):
            continue
        if invocation and item.get("_SYSTEMD_INVOCATION_ID") and item["_SYSTEMD_INVOCATION_ID"] != invocation:
            continue
        message = item.get("MESSAGE")
        if isinstance(message, str) and unit in result and 0 <= now - stamp <= REPORT_WINDOW:
            result[unit].append((stamp, item.get("_PID", ""), message))
    return result


def tcp_uplinks():
    """Current connections attributable to a systemd service through its kernel cgroup."""
    found = set()
    units = {entry[2] for entry in NETWORKS} | {"pfclient", "pi24-airplanes-mlat", "airplanes-feed", "airplanes-mlat"}
    for line in run(["ss", "-Hnt", "--cgroup", "state", "established"]).splitlines():
        # ss with a state filter prints Recv-Q Send-Q Local Peer cgroup:...
        fields = line.split()
        if fields and fields[0] == "ESTAB":
            fields = fields[1:]
        if len(fields) < 5 or not fields[0].isdigit():
            continue
        host, sep, port = fields[3].rpartition(":")
        if not sep or not port.isdigit():
            continue
        try:
            addr = ipaddress.ip_address(host.strip("[]").split("%")[0])
        except ValueError:
            continue
        if not (getattr(addr, "ipv4_mapped", None) or addr).is_global:
            continue
        match = re.search(r"/([^/\s]+)\.service(?:\s|/|$)", " ".join(fields[4:]))
        if not match or match[1] not in units:
            continue
        unit = match[1]
        if unit in ("airplanes-feed", "pi24-airplanes-feed") and port not in ("30004", "64004"):
            continue
        if unit in ("airplanes-mlat", "pi24-airplanes-mlat") and port != "31090":
            continue
        # AirNav runs its MLAT client in rbfeeder's cgroup; exclude its connection.
        # Ignore inbound clients of this install's public-facing LAN listeners.
        local_port = fields[2].rpartition(":")[2]
        if port == "40900" or local_port in {"8754", "30053", "30054", "32004", "32008", "32088", "32457",
                                              "32458", "32459", "30154", "30157", "31003"}:
            continue
        found.add(unit)
    return found


def mlat_process(props):
    group = props.get("ControlGroup", "").lstrip("/")
    if not group:
        return None
    try:
        pids = (Path("/sys/fs/cgroup") / group / "cgroup.procs").read_text().split()
    except OSError:
        return None
    incomplete = False
    for pid in pids:
        try:
            argv = Path("/proc", pid, "cmdline").read_bytes().split(b"\0")
        except OSError:
            incomplete = True
            continue
        if any(word.rsplit(b"/", 1)[-1] in (b"mlat-client", b"fa-mlat-client", b"fa-mlat-adept")
               for word in argv[:4]):
            return True
    return None if incomplete else False


def mlat_summary(logs, running):
    status = "Unknown"
    peers = positions = last = None
    for stamp, _, line in logs:
        msg = line.lower()
        if "server status:" in msg and any(s in msg for s in ("not connected", "disconnected")):
            status, peers, positions, last = "Disconnected", None, None, stamp
        elif re.search(r"not synchroni[sz]ed|no (?:nearby |synchronized )?(?:peers|receivers)", msg):
            status, peers, last = "Waiting for peers", 0, stamp
        elif m := re.search(r"(?:peer_count:\s*|sync(?:ed|hroni[sz]ed) with\s+)(\d+)", msg):
            peers = int(m[1])
            status, last = ("Synchronized" if peers else "Waiting for peers"), stamp
        elif m := re.search(r"results:\s*(\d+(?:\.\d+)?)\s+positions/minute", msg):
            number = float(m[1])
            positions, last = number if math.isfinite(number) else None, stamp
            if positions and status != "Synchronized":
                status = "Producing positions"
            elif positions == 0 and status == "Producing positions":
                status = "Server connected"
        elif re.search(r"server(?: status)?:\s+(?:connected|ready)\b", msg):
            if status in ("Unknown", "Disconnected"):
                status = "Server connected"
            last = stamp
    if running is False:
        status, peers, positions = "Stopped", None, None
    elif running and status == "Unknown":
        status = "Running"
    return status, peers, positions, last


_NUMBER = r"[0-9]{1,10}(?:\.[0-9]{1,8})?"
_MLAT_LINE = re.compile(r"\b(receiver|server|results|aircraft|peer_count)(?: status)?:\s*(.*)", re.I)
_MLAT_STATE = re.compile(r"(not connected|disconnected|connected|ready|connecting)\b", re.I)


def airplanes_mlat(logs, service, now):
    """Use only the newest local MLAT report, even if it is partial or all zero."""
    last = peers = positions = None
    stats = {}
    if service != "Running":
        return ("Stopped" if service in ("Failed", "Stopped", "Missing") else "Unknown"), peers, positions, stats
    for stamp, _, message in logs:
        if not 0 <= now - stamp <= REPORT_WINDOW:
            continue
        entry = _MLAT_LINE.search(message)
        if not entry:
            # mlat-client also emits connection transitions between summaries.
            if re.search(r"\b(?:lost connection to (?:the )?server|server connection (?:lost|closed))\b", message, re.I):
                last, peers, positions, stats = stamp, None, None, {"server": "Disconnected"}
            continue
        tag, body = entry[1].lower(), entry[2].lower()
        state = _MLAT_STATE.match(body) if tag in ("receiver", "server") else None
        if tag in ("receiver", "server") and not state:
            continue
        if (last is None or stamp - last > 5 or tag == "receiver"
                or (state and (peers is not None or positions is not None))):
            # A summary is printed as adjacent lines starting with Receiver.
            # A disconnect supersedes any previously reported peer count or rate.
            peers = positions = None
            stats = {}
        last = stamp
        if state:
            stats[tag] = "Disconnected" if state[1] == "not connected" else state[1].capitalize()
        if tag == "receiver":
            rates = re.search(rf"({_NUMBER})\s*msg/s received\W+({_NUMBER})\s*msg/s processed\s*\(({_NUMBER})%\)", body)
            if rates:
                stats.update(zip(("received_msg_s", "processed_msg_s", "processed_pct"), map(float, rates.groups())))
        elif tag == "server":
            rates = re.search(rf"({_NUMBER})\s*kb/s from server\W+({_NUMBER})\s*kb/s to server", body)
            if rates:
                stats.update(zip(("from_server_kb_s", "to_server_kb_s"), map(float, rates.groups())))
        elif tag == "results":
            match = re.match(rf"({_NUMBER})\s+positions/minute\b", body)
            if match:
                positions = float(match[1])
        elif tag == "aircraft":
            counts = re.match(r"(\d{1,9}) of (\d{1,9}) mode s,\s*(\d{1,9}) of (\d{1,9}) ads-b used\b", body)
            if counts:
                stats.update(zip(("mode_s_used", "mode_s_total", "adsb_used", "adsb_total"), map(int, counts.groups())))
        elif tag == "peer_count":
            count = re.match(r"(\d{1,9})\b", body)
            if count:
                peers = int(count[1])
            outlier = re.search(rf"\boutlier_percent:\s*({_NUMBER})", body)
            if outlier:
                stats["outlier_pct"] = float(outlier[1])
            timeout = re.search(r"\bbad_sync_timeout:\s*(\d{1,9})\b", body)
            if timeout:
                stats["bad_sync_timeout"] = int(timeout[1])
    if last is not None:
        stats["ts"] = last
    if "Disconnected" in (stats.get("server"), stats.get("receiver")):
        status = "Disconnected"
    elif peers:
        status = "Synchronized"
    elif positions:
        status = "Producing positions"
    elif peers == 0:
        status = "Waiting for peers"
    elif stats.get("server") in ("Ready", "Connected"):
        status = "Server connected"
    else:
        status = "Running"
    return status, peers, positions, stats


def config_flag(filename, key):
    try:
        with open(filename, encoding="utf-8", errors="replace") as config:
            for line in config:
                lhs, sep, rhs = line.partition("=")
                if sep and lhs.strip() == key:
                    value = rhs.strip().strip('"').lower()
                    if value in ("true", "false", "yes", "no"):
                        return value in ("true", "yes")
    except OSError:
        pass
    return None


def uplink_report(unit, reports, meta):
    """Classify only upstream events. Local input and MLAT server links are independent."""
    last = None
    state = "Unknown"
    for at, pid, text in reports:
        message = text.lower()
        if unit == "piaware":
            if "mlat-client" in message:
                continue
            good = ("logged in to flightaware" in message or
                    ("connection with adept server" in message and "established" in message))
            bad = ("lost connection to adept" in message or "lost connection to flightaware" in message)
        elif unit == "adsbexchange-feed":
            if "adsbexchange.com" not in message:
                continue
            good = ("connection established" in message or "connection to" in message and " established" in message)
            bad = ("connection lost" in message or "connection refused" in message or "connection closed" in message)
        else:
            if pid != meta.get("MainPID") or "mlat" in message:
                continue
            good = ("connection with radarbox24 server ok" in message or
                    "key accepted by server" in message)
            bad = ("error authenticating" in message or "could not start connection" in message or
                   ("connection" in message and "server" in message and
                    any(s in message for s in ("closed", "lost", "failed"))))
        if good or bad:
            state, last = ("Disconnected" if bad else "Connected"), at
    return state, last


def build():
    meta = systemd_units()
    now = int(time.time())
    logs = journal_reports(meta, now)
    tcp = tcp_uplinks()
    states = {u: meta.get(u, {}).get("display", "Unknown") for u in UNITS}
    pf_units = ("pi24-planefinder", "pfclient")
    pf_unit = next((u for u in pf_units if states[u] == "Running"),
                   next((u for u in pf_units if states[u] not in ("Missing", "Unknown")), pf_units[0]))
    rows = []
    for network in NETWORKS:
        key, _, unit = network
        row = blank_row(network)
        if key == "planefinder":
            unit = pf_unit
        elif key == "airplaneslive":
            unit = airplanes_unit(meta, "feed")
        if states[unit] == "Missing":
            row.update(service="Not installed", link="Not configured", mlat="Not configured",
                       detail="This optional feeder is not installed.")
            rows.append(row)
            continue
        row["service"] = states[unit]
        detail = []
        link_time = mlat_time = None
        if key == "fr24":
            # Installed package's own read-only monitor query; discard unrelated output.
            info = run(["fr24feed-status"], timeout=5)
            info = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", info)
            status = re.search(r"(?im)^\s*FR24 Link:\s*(connected|disconnected|not connected)\b", info)
            when = re.search(r"(?m)^\s*FR24 Stats Timestamp:\s*(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", info)
            if when:
                try:
                    report_time = time.strptime(when[1], "%Y-%m-%d %H:%M:%S")
                    # Some package builds format UTC, others use the host's local zone.
                    link_time = int(min((time.mktime(report_time), calendar.timegm(report_time)),
                                        key=lambda stamp: abs(now - stamp)))
                except (OverflowError, ValueError):
                    pass
            if link_time is not None and not -5 <= now-link_time <= 180:
                detail.append("Local FR24 statistics are stale.")
            elif status:
                row["link"] = "Connected" if status[1].lower() == "connected" else "Disconnected"
                detail.append("Local FR24 link report.")
                link_time = link_time or now
            flags = [config_flag("/etc/fr24feed.ini", k) for k in ("mlat", "mlat-without-gps")]
            row["mlat"] = "Enabled in config" if any(flags) else ("Off by design" if all(v is False for v in flags)
                                                                  else "Expected off")
        elif key == "planefinder":
            row["mlat"] = "Not reported"
            if unit in tcp:
                row["link"], link_time = "Connected", now
                detail.append("Plane Finder client has an external TCP connection.")
        elif key == "airplaneslive":
            mlat_unit = airplanes_unit(meta, "mlat")
            row["mlat"], row["peers"], row["positions"], stats = airplanes_mlat(logs[mlat_unit], states[mlat_unit], now)
            row["mlat_stats"] = stats
            mlat_time = stats.get("ts")
            if mlat_time:
                detail.append("Local MLAT client report.")
            elif row["mlat"] == "Running":
                detail.append("Awaiting a fresh MLAT client report.")
                if mlat_unit in tcp:
                    row["mlat"] = "Server connected"
            if unit in tcp:
                row["link"], link_time = "Connected", now
                detail.append("ADS-B feed socket connected.")
            online = os.environ.get("ADSB_PLATFORM_FEEDER_PROBES") != "local"
            report = airplanes_status.collect() if online and (states[unit] != "Missing" or states[mlat_unit] != "Missing") else {}
            row["network_report"] = report
            if report.get("adsb") == "confirmed" and row["link"] == "Unknown":
                row["link"], link_time = "Connected", report.get("ts")
                detail.append("Airplanes.Live identified the ADS-B feed.")
        else:
            unit_mlat = "adsbexchange-mlat" if key == "adsbx" else unit
            props = meta.get(unit_mlat, {})
            running = mlat_process(props)
            if states[unit_mlat] in ("Failed", "Stopped", "Missing"):
                running = False
            elif key == "adsbx" and states[unit_mlat] == "Running" and running is None:
                running = True
            # On rbfeeder only its Python child emits MLAT summaries; relevant regexes
            # are restricted to the mlat-client summary format. Systemd tags inherited
            # stdout with the parent PID on some versions, so allow either PID.
            row["mlat"], row["peers"], row["positions"], mlat_time = mlat_summary(logs[unit_mlat], running)
            row["link"], link_time = uplink_report(unit, logs[unit], meta.get(unit, {}))
            if unit in tcp:
                row["link"], link_time = "Connected", now
                detail.append("Upstream TCP connection observed.")
            elif key == "flightaware" and states[unit] == "Running":
                status = run(["piaware-status"], timeout=8)
                if re.search(r"(?im)^piaware is connected to FlightAware\.", status):
                    row["link"], link_time = "Connected", now
                    detail.append("PiAware reports a FlightAware connection.")
                elif re.search(r"(?im)^piaware is not connected to FlightAware", status):
                    row["link"], link_time = "Disconnected", now
                    detail.append("PiAware reports its uplink is down.")
            elif link_time:
                detail.append("Recent feeder link report.")
            if mlat_time:
                detail.append("MLAT client reported in the last 20 min.")
        if row["service"] in ("Failed", "Stopped", "Missing"):
            row["link"] = "Offline"
        if row["link"] == "Unknown":
            detail.append("No recent upstream confirmation.")
        times = [stamp for stamp in (link_time, mlat_time) if stamp is not None]
        row["last_activity"] = max(times, default=None)
        row["detail"] = " ".join(detail)
        rows.append(row)
    # Only readsb and lighttpd are required. The map can be static files.
    states = {unit: state for unit, state in states.items()
              if unit in ("readsb", "lighttpd") or state != "Missing"}
    return states, rows


def _refresh():
    global _states, _rows, _last_refresh, _pending
    try:
        states, rows = build()
    except Exception:
        states, rows = {u: "Unknown" for u in UNITS}, [blank_row(i) for i in NETWORKS]
    with _lock:
        _states, _rows = states, rows
        _last_refresh, _pending = time.monotonic(), False


def collect():
    """Return the latest immutable-by-convention snapshot without blocking sampling."""
    global _pending
    if os.environ.get("ADSB_PLATFORM_FEEDER_PROBES") == "0":
        return []
    with _lock:
        if not _pending and time.monotonic() - _last_refresh >= _REFRESH:
            _pending = True
            threading.Thread(target=_refresh, name="feeder-status", daemon=True).start()
        # Avoid recording a status change for every feeder on the first probe.
        return list(_rows)


def units():
    if os.environ.get("ADSB_PLATFORM_FEEDER_PROBES") == "0":
        return {}
    with _lock:
        return dict(_states)


def has_recent_snapshot():
    """A wedged worker or failed first probe cannot establish a continuing feeder outage."""
    with _lock:
        return 0 <= time.monotonic() - _last_refresh <= 120
