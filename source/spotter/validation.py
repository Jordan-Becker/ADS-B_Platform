"""Confirm records with adjacent direct observations, without interpolating values."""
from collections import namedtuple
import math
import re


_DIRECT = ('adsb', 'adsb_icao', 'adsb_icao_nt', 'adsb_other')
_HEX = re.compile('[a-f0-9]{6}')
_MAX_GAP = 25_000
_NM_DEG = 3440.065 * math.pi / 180
_Sample = namedtuple('_Sample', 'time fix lat lon alt gs call')


def _valid(value, low, high):
    # Comparisons also exclude NaN and both infinities. Reject JSON booleans.
    return type(value) in (int, float) and low <= value <= high


def _leg(a, b, direction):
    """Movement between distinct position reports, using their actual ages."""
    dt = direction * (b.fix - a.fix) / 1000
    if not 2 <= dt <= 25:
        return None
    # Equirectangular distance is sufficient for two local fixes seconds apart.
    y = (b.lat - a.lat) * _NM_DEG
    x = math.remainder(b.lon - a.lon, 360) * _NM_DEG * math.cos(math.radians((a.lat + b.lat) / 2))
    kt = math.hypot(x, y) * 3600 / dt
    if not 5 <= kt <= 1600:
        return None
    return dt, x, y, kt


def _confirmed(out, h, a, b, c, first, second):
    ldt, lx, ly, lv = first
    rdt, rx, ry, rv = second
    if min(lv, rv) > 100 and lx * rx + ly * ry < 0:
        return  # The position jumped out and back.
    # Bound vertical rates on BOTH legs. Also reject short-lived reversals
    # even if the instantaneous climb/descent alone would be plausible.
    alt = b.alt
    if (abs(alt - a.alt) <= 100 + 200 * ldt and abs(alt - c.alt) <= 100 + 200 * rdt
            and min(a.alt, c.alt) - 100 <= alt <= max(a.alt, c.alt) + 100):
        out.append(('highest', b.time, h, b.call, alt))
        out.append(('lowest', b.time, h, b.call, alt))
    v = b.gs
    if v is None or a.gs is None or c.gs is None:
        return
    if (abs(v - a.gs) > 5 + 3 * ldt or abs(v - c.gs) > 5 + 3 * rdt
            or v > max(a.gs, c.gs) + 8):
        return
    # Both legs must support the reported speeds. Over the entire interval
    # use a tighter margin to reduce the effect of position timing jitter.
    if (abs(lv - (v + a.gs) / 2) <= max(15, v * .18)
            and abs(rv - (v + c.gs) / 2) <= max(15, v * .18)
            and abs((lv * ldt + rv * rdt) / (ldt + rdt) - v) <= max(10, v * .10)):
        out.append(('fastest', b.time, h, b.call, v))


class Validator:
    """Use one instance per ordered stream. State holds at most two frames."""

    def __init__(self, origin, state=None):
        self._lat = math.radians(origin[0])
        self._lon = origin[1]
        self._cos = math.cos(self._lat)
        self._limit = math.sin(400 / (2 * 3440.065)) ** 2
        self._time = None
        self._reverse = False
        self._tail = {}
        if state and state.get('version') == 1:
            self._time = state['time']
            self._reverse = state['reverse']
            for h, (a, b, leg) in state['tail'].items():
                self._tail[h] = (_Sample(*a) if a else None, _Sample(*b), leg)

    def snapshot(self):
        """JSON-safe state for the same transaction as the archive cursor."""
        return dict(version=1, time=self._time, reverse=self._reverse, tail=self._tail)

    def _near(self, lat, lon):
        lat = math.radians(lat)
        return (math.sin((lat - self._lat) / 2) ** 2 +
                self._cos * math.cos(lat) * math.sin(math.radians(lon - self._lon) / 2) ** 2
                <= self._limit)

    def feed(self, ms, rows, reverse=False):
        """Return (metric, middle frame ms, hex, callsign, recorded value) tuples."""
        if type(ms) is not int or not isinstance(rows, (tuple, list)):
            self._time, self._tail = None, {}
            return []
        direction = -1 if reverse else 1
        old = self._tail
        if self._time is not None:
            gap = direction * (ms - self._time)
            if self._reverse != reverse or gap < 0 or gap > _MAX_GAP:
                old = {}
            elif gap == 0:
                return []
        out = []
        tail = {}
        # Ambiguous duplicate addresses cannot provide independent support.
        seen = set()
        duplicates = set()
        for row in rows:
            if isinstance(row, (tuple, list)) and len(row) == 10 and isinstance(row[0], str):
                h = row[0].lower()
                if h in seen:
                    duplicates.add(h)
                seen.add(h)
        for row in rows:
            if not isinstance(row, (tuple, list)) or len(row) != 10:
                continue
            h, call, lat, lon, alt, gs, _, age, pos, src = row
            if src not in _DIRECT or not isinstance(h, str):
                continue
            h = h.lower()
            if (h in duplicates or not _HEX.fullmatch(h) or h in ('000000', 'ffffff')
                    or not _valid(age, 0, 5) or not _valid(pos, 0, 5)
                    or not _valid(alt, 1, 70000) or not _valid(lat, -90, 90)
                    or not _valid(lon, -180, 180) or not self._near(lat, lon)):
                continue
            c = _Sample(ms, ms - round(pos * 1000), lat, lon, alt,
                        gs if _valid(gs, 1, 1500) else None,
                        call.strip().upper()[:16] if isinstance(call, str) else '')
            prev = old.get(h)
            if prev:
                a, b, first = prev
                second = _leg(b, c, direction)
                if second:
                    if first:
                        _confirmed(out, h, a, b, c, first, second)
                    tail[h] = (b, c, second)
                    continue
            tail[h] = (None, c, None)
        self._time, self._reverse, self._tail = ms, reverse, tail
        return out
