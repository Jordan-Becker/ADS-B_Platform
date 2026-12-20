"""Offline receiver for the Linux beta. Emits synthetic readsb JSON and loopback Beast data."""
import argparse
import fcntl
import json
import math
import os
from pathlib import Path
import signal
import socket
import tempfile
import threading
import time

LAT, LON = 40.0, -105.0
RECEIVER = dict(simulated=True, version="ADS-B Platform simulator", lat=LAT, lon=LON,
                refresh=1000, history=0, tz="UTC")
# Address, callsign, altitude (ft), signed speed (kt), radius (NM), initial bearing.
# Opposite signs give clockwise and counterclockwise tracks.
ROUTES = (
    ("abc123", "TEST124", 32000, 409, 21, 48),
    ("bca987", "OTHER78", 29000, -420, 40, 319),
    ("d0a101", "SIM101", 11500, 165, 10, 198),
    ("d0b202", "SIM202", 35000, -472, 71, 135),
    ("d0c303", "SIM303", 24000, 355, 57, 221),
    ("d0d404", "SIM404", 38000, -483, 98, 275),
    ("d0e505", "SIM505", 27000, 401, 84, 13),
    ("d0f606", "SIM606", 33000, -450, 53, 91),
)
FRAMES_PER_AIRCRAFT = 4
MAX_AIRCRAFT = 500


def traffic_route(n):
    """Repeatable routes. Smaller simulations are prefixes of larger ones."""
    # Spread the new flights over the original coverage disk without stacking
    # tracks on shared rings. Each radius is unique and stays under 98 NM.
    radius = math.sqrt(8**2 + (97**2 - 8**2) * ((n * 193) % 503) / 503)
    speed = 160 + (n * 47) % 330
    return (f"{0xa40000 + n:06x}", f"LAB{n:04d}", 4000 + ((n * 17) % 72) * 500,
            speed if n % 2 else -speed, radius, (n * 137.507764) % 360)


TRAFFIC = ROUTES + tuple(traffic_route(n) for n in range(len(ROUTES) + 1, MAX_AIRCRAFT + 1))


# These model assignments and registrations are invented. They describe only
# the simulation, never the real aircraft that might use the same addresses.
DEMO_TYPES = (
    ("B748", "A5"), ("B738", "A3"), ("TB20", "A1"), ("A388", "A5"),
    ("C30J", "A3"), ("B744", "A5"), ("PC24", "A2"), ("MD11", "A5"),
)
JETS = (
    ("A320", "A3"), ("B738", "A3"), ("B77W", "A5"), ("E75L", "A3"),
    ("A321", "A3"), ("B752", "A4"), ("B788", "A5"), ("C750", "A2"),
    ("B763", "A5"), ("A359", "A5"), ("C17", "A5"), ("A346", "A5"),
)


def model(index, altitude, speed):
    if index < len(DEMO_TYPES):
        return DEMO_TYPES[index]
    if altitude <= 15000 and abs(speed) < 200:
        return ("SR22", "A1") if index % 2 else ("BE58", "A1")
    if altitude <= 25000 and abs(speed) < 300:
        return ("C30J", "A3") if index % 2 else ("PC12", "A1")
    return JETS[index % len(JETS)]


def example(index, route):
    designator, category = model(index, route[2], route[3])
    return dict(r=f"SIM-{index + 1:03d}", t=designator, category=category)


EXAMPLES = {route[0]: example(i, route) for i, route in enumerate(TRAFFIC)}


def write_registry(path, count=8):
    """Create local tar1090-format shards only in a new simulator directory."""
    if not len(ROUTES) <= count <= MAX_AIRCRAFT:
        raise ValueError("Choose 8 to 500 simulated aircraft.")
    shards = {}
    for route in TRAFFIC[:count]:
        code = route[0]
        entry = EXAMPLES[code]
        prefix, suffix = code[0].upper(), code[1:].upper()
        shards.setdefault(prefix, {})[suffix] = dict(t=entry["t"], r=entry["r"])
    path.mkdir(mode=0o700)
    for prefix, shard in shards.items():
        publish(path / (prefix + ".js"), shard)
    return path


def position(distance, bearing):
    """Coordinates on a small circle around the simulated antenna."""
    arc = distance / 3440.065
    origin = math.radians(LAT)
    lat = math.asin(math.sin(origin) * math.cos(arc)
                    + math.cos(origin) * math.sin(arc) * math.cos(bearing))
    delta = math.atan2(math.sin(bearing) * math.sin(arc) * math.cos(origin),
                       math.cos(arc) - math.sin(origin) * math.sin(lat))
    # Local track is tangent to the circle, measured relative to true north.
    toward_center = math.atan2(-math.sin(delta) * math.cos(origin),
                               math.cos(lat) * math.sin(origin)
                               - math.sin(lat) * math.cos(origin) * math.cos(delta))
    return round(math.degrees(lat), 6), round(LON + math.degrees(delta), 6), math.degrees(toward_center)


def aircraft(elapsed, tick, count=8, repeat_event=0):
    if not len(ROUTES) <= count <= MAX_AIRCRAFT:
        raise ValueError("Choose 8 to 500 simulated aircraft.")
    if repeat_event and repeat_event < 31:
        raise ValueError("Use 0 for one event or at least 31 seconds between events.")
    event_time = elapsed % repeat_event if repeat_event else elapsed
    rows = []
    for code, flight, altitude, speed, radius, initial in TRAFFIC[:count]:
        bearing = math.radians(initial) + elapsed * speed / (3600 * radius)
        lat, lon, toward = position(radius, bearing)
        medical = flight == "TEST124" and 10 <= event_time < 20
        rows.append(dict(
            hex=code, flight=flight, type="adsb_icao", lat=lat, lon=lon, **EXAMPLES[code],
            alt_baro=altitude, gs=abs(speed), track=round(toward - math.copysign(90, speed), 1) % 360,
            baro_rate=0, squawk="1200", emergency="lifeguard" if medical else "none",
            seen=0.0, seen_pos=0.0, messages=(tick + 1) * FRAMES_PER_AIRCRAFT,
            rssi=round(-6 - radius / 6 + 1.5 * math.sin(bearing + elapsed / 15), 1),
            mlat=[], tisb=[]))
    return rows


def df17(address, message):
    """Return 112 bits including direct 24-bit Mode S parity."""
    body = bytes.fromhex("8d" + address) + message.to_bytes(7, "big")
    remainder = int.from_bytes(body, "big") << 24
    while remainder.bit_length() > 24:
        remainder ^= 0x1fff409 << (remainder.bit_length() - 25)
    return body + remainder.to_bytes(3, "big")


def cpr(lat, lon, odd):
    """Airborne compact position reporting, limited to our midlatitude routes."""
    nl = math.floor(2 * math.pi / math.acos(
        1 - (1 - math.cos(math.pi / 30)) / math.cos(math.radians(lat))**2))
    def fraction(angle, zones):
        return round((angle * zones / 360 % 1) * 131072) % 131072
    return (odd << 34) | (fraction(lat, 60 - odd) << 17) | fraction(lon, nl - odd)


def messages(row, odd):
    # Type 4 identification. Keep the emitter category in sync with the
    # synthetic JSON when the test goes through an actual readsb decoder.
    identity = 0x20 | int(row.get("category", "A3")[1])
    for char in row["flight"].ljust(8):
        identity = (identity << 6) | (ord(char) & 63)
    # Type 19 subtype 1, ground velocity with zero vertical rate.
    angle = math.radians(row["track"])
    def velocity(v):
        component = round(v)
        return ((component < 0) << 10) | (abs(component) + 1)
    east = velocity(row["gs"] * math.sin(angle))
    north = velocity(row["gs"] * math.cos(angle))
    speed = (0x99 << 48) | (east << 32) | (north << 21) | (1 << 10)
    # Type 28 subtype 1, lifeguard priority or clear, squawk 1200 (A1, B2).
    priority = 2 if row["emergency"] == "lifeguard" else 0
    status = (0xe1 << 48) | (priority << 45) | (0x808 << 32)
    # Type 11, 25-foot barometric altitude code (Q=1), alternate even/odd.
    alt = (row["alt_baro"] + 1000) // 25
    ac12 = ((alt >> 4) << 5) | 0x10 | (alt & 15)
    fix = (11 << 51) | (ac12 << 36) | cpr(row["lat"], row["lon"], odd)
    return (df17(row["hex"], me) for me in (identity, speed, status, fix))


def beast(rows, tick):
    data = bytearray()
    ticks = tick * 12_000_000
    for row in rows:
        signal_byte = round(255 * 10**(row["rssi"] / 20))
        for msg in messages(row, tick % 2):
            ticks += 2400
            raw = (ticks % (1 << 48)).to_bytes(6, "big") + bytes([signal_byte]) + msg
            data.extend(b"\x1a3" + raw.replace(b"\x1a", b"\x1a\x1a"))
    return bytes(data)


def publish(path, value):
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(value, separators=(",", ":"), allow_nan=False))
            f.write("\n")
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def snapshots(root, rows, tick, now):
    count = len(rows) * FRAMES_PER_AIRCRAFT
    window = min(tick + 1, 60)
    levels = [row["rssi"] for row in rows]
    local = dict(accepted=[count * window, 0], samples_processed=2400000 * window,
                 samples_dropped=0, noise=-38, peak_signal=max(levels),
                 signal=round(sum(levels) / len(levels), 1), strong_signals=0)
    publish(root / "stats.json", dict(simulated=True, now=now, gain_db=37.2,
                                      last1min=dict(start=now-window, end=now, local=local)))
    publish(root / "aircraft.json", dict(simulated=True, now=now,
                                         messages=count * (tick + 1), aircraft=rows))


def feed_local_decoder(conn, port, data):
    """Push a single second of Beast data. Retry on the next tick after a disconnect."""
    try:
        if conn is None:
            conn = socket.create_connection(("127.0.0.1", port), timeout=.15)
        conn.sendall(data)
        return conn
    except OSError:
        if conn is not None:
            conn.close()
        return None


def run(root, port, stop, count=8, feed_port=None, repeat_event=0):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    ready = root / "beast.port"
    with (root / ".simulator.lock").open("a") as lock, socket.socket() as server:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for name in ("receiver.json", "aircraft.json", "stats.json"):
            path = root / name
            if path.exists() and json.loads(path.read_bytes()).get("simulated") is not True:
                raise SystemExit("Use a separate directory for simulation data.")
        ready.unlink(missing_ok=True)
        server.bind(("127.0.0.1", port))
        server.listen(16)
        server.setblocking(False)
        publish(root / "receiver.json", RECEIVER)
        clients = set()
        feed = None
        started, tick = time.monotonic(), 0
        try:
            while not stop.is_set():
                cycle = time.monotonic()
                rows = aircraft(cycle - started, tick, count, repeat_event)
                snapshots(root, rows, tick, time.time())
                if tick == 0:
                    publish(ready, server.getsockname()[1])
                # The simulator only serves local clients. A stalled reader must
                # never delay the other clients or the next JSON update.
                while len(clients) < 16:
                    try:
                        conn, _ = server.accept()
                    except BlockingIOError:
                        break
                    conn.setblocking(False)
                    clients.add(conn)
                data = beast(rows, tick)
                if feed_port:
                    feed = feed_local_decoder(feed, feed_port, data)
                for conn in tuple(clients):
                    try:
                        conn.sendall(data)
                    except OSError:
                        conn.close()
                        clients.remove(conn)
                tick += 1
                stop.wait(max(0, cycle + 1 - time.monotonic()))
        finally:
            if feed is not None:
                feed.close()
            for conn in clients:
                conn.close()
            ready.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--count", type=int, default=8, help="8 to 500 aircraft, four messages per aircraft per second")
    parser.add_argument("--feed-port", type=int, help="Also send to a dedicated test readsb Beast input on loopback")
    parser.add_argument("--repeat-event", type=int, default=0, help="Repeat TEST124 alert every N seconds, 0 for once")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("Port must be between 0 and 65535")
    if not len(ROUTES) <= args.count <= MAX_AIRCRAFT:
        parser.error("Choose 8 to 500 simulated aircraft")
    if args.feed_port is not None:
        if not 1024 <= args.feed_port <= 65535 or args.feed_port == args.port:
            parser.error("Choose a separate test decoder input port between 1024 and 65535")
    if args.repeat_event and args.repeat_event < 31:
        parser.error("Use 0 for one event or at least 31 seconds between events")
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    run(args.output, args.port, stop, args.count, args.feed_port, args.repeat_event)


if __name__ == "__main__":
    main()
