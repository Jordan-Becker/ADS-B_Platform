"""Station-matched, cached Airplanes.Live API evidence collected from the station WAN."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import threading
import time
import uuid


ENDPOINT = "https://api.airplanes.live/feed-status"
IDENTITY = Path(__file__).with_name("airplanes-id.sha256")
from station_settings import MLAT_NAME as STATION_NAME
INTERVAL = 300
MAX_BYTES = 262144


def _empty(state, stamp=None):
    return {"state": state, "ts": stamp, "adsb": "unknown", "mlat": "unknown",
            "adsb_msg_s": None, "mlat_peers": None}


def _uuid_digest(value):
    if isinstance(value, str):
        try:
            normalized = str(uuid.UUID(value.strip()))
            return hashlib.sha256(normalized.encode("ascii")).hexdigest()
        except ValueError:
            pass
    return None


def _match(rows, identity, allow_mlat_name=False):
    if not isinstance(rows, list):
        return "unknown", []
    exact = []
    named = []
    incomplete = False
    for row in rows:
        if not isinstance(row, dict):
            incomplete = True
            continue
        digest = _uuid_digest(row.get("uuid"))
        if digest == identity and digest is not None:
            exact.append(row)
        if allow_mlat_name and STATION_NAME and row.get("user") == STATION_NAME:
            named.append(row)
        if digest is None and not (allow_mlat_name and row.get("user")):
            incomplete = True
    if exact:
        return "confirmed", exact
    # Older MLAT clients generate a separate UUID. The configured name must
    # occur exactly once among clients on the station WAN for this fallback.
    if len(named) == 1:
        return "confirmed", named
    if incomplete or named:
        return "unknown", []
    return "unlisted", []


def _metric(matches, key, integer=False):
    # Multiple simultaneous connections may have different rates. Only publish
    # a value if the upstream figure for this receiver is unambiguous.
    values = []
    for row in matches:
        value = row.get(key)
        numeric = type(value) is int if integer else type(value) in (int, float)
        if not numeric or not 0 <= value <= 10**12:
            return None
        values.append(value)
    return values[0] if values and all(v == values[0] for v in values) else None


def _summarize(report, identity, stamp):
    if not isinstance(report, dict) or report.get("error"):
        return _empty("unavailable", stamp)
    if not any(isinstance(report.get(k), list) for k in ("beast_clients", "mlat_clients")):
        return _empty("unavailable", stamp)
    summary = _empty("checked", stamp)
    summary["adsb"], beast = _match(report.get("beast_clients"), identity)
    summary["mlat"], mlat = _match(report.get("mlat_clients"), identity, allow_mlat_name=True)
    summary["adsb_msg_s"] = _metric(beast, "msgs_s")
    summary["mlat_peers"] = _metric(mlat, "peer_count", integer=True)
    return summary


def _probe():
    try:
        identity = IDENTITY.read_text(encoding="ascii").strip()
        if not re.fullmatch(r"[0-9a-f]{64}", identity):
            raise ValueError
    except (OSError, ValueError):
        return _empty("identity-unavailable", int(time.time()))

    # The endpoint identifies the station by its IPv4 egress. --disable as the
    # first flag bypasses curlrc, and the request contains no station secret.
    cmd = ["/usr/bin/curl", "--disable", "-4fsS", "--noproxy", "*",
           "--connect-timeout", "3", "--max-time", "7", "--max-filesize", str(MAX_BYTES),
           ENDPOINT]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as request:
        try:
            body = request.stdout.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES or request.wait(timeout=2) != 0:
                raise ValueError("Bad feed-status response")
        finally:
            if request.poll() is None:
                request.kill()
    return _summarize(json.loads(body), identity, int(time.time()))


_lock = threading.Lock()
_latest = _empty("checking")
_due = 0.0
_pending = False


def _refresh():
    global _latest, _due, _pending
    try:
        result = _probe()
    except (ValueError, OSError, subprocess.SubprocessError, RecursionError):
        result = _empty("unavailable", int(time.time()))
    with _lock:
        _latest = result
        _due = time.monotonic() + INTERVAL
        _pending = False


def collect():
    """Return a copy immediately. At most one worker checks the upstream report."""
    global _pending
    with _lock:
        if time.monotonic() >= _due and not _pending:
            _pending = True
            threading.Thread(target=_refresh, name="airplanes-api", daemon=True).start()
        return _latest.copy()
