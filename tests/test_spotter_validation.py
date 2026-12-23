"""Record candidates must be corroborated by adjacent aircraft reports."""
from pathlib import Path
import sys
import json
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'source/spotter'))
from validation import Validator
sys.path.pop(0)
ORIGIN = (40.0, -105.0)


T = 1797738000000
H = 'a1200b'
ALL = {'highest', 'lowest', 'fastest'}


def sample(i, *, speed=450, alt=34000, call=' test123 ', h=H, pos=.2, **kw):
    lat = ORIGIN[0] + (10 * i - pos) * speed / (3600 * 60.04)
    return [h, call, kw.get('lat', lat), kw.get('lon', ORIGIN[1]), alt,
            kw.get('gs', speed), 0, kw.get('age', .1), pos, kw.get('src', 'adsb')]


def scan(rows, reverse=False, restore=False, interval=10000):
    validator = Validator(ORIGIN)
    out = []
    for i in (reversed(range(len(rows))) if reverse else range(len(rows))):
        out.extend(validator.feed(T + i * interval, [rows[i]], reverse))
        if restore:
            validator = Validator(ORIGIN, json.loads(json.dumps(validator.snapshot())))
    return out


def metrics(rows):
    return {x[0] for x in scan(rows)}


class TestValidator(unittest.TestCase):
    def test_center_evidence_forward_and_reverse_restart(self):
        rows = [sample(0, alt=33900, pos=4), sample(1, alt=34025, gs=451),
                sample(2, alt=34150, pos=3.7)]
        expected = [('highest', T + 10000, H, 'TEST123', 34025),
                    ('lowest', T + 10000, H, 'TEST123', 34025),
                    ('fastest', T + 10000, H, 'TEST123', 451)]
        for rev in (True, False):
            self.assertEqual(scan(rows, reverse=rev, restore=True), expected)

    def test_credible_unusual_tracks(self):
        self.assertEqual(metrics([sample(i, speed=1190, alt=64000) for i in range(3)]), ALL)
        self.assertEqual(metrics([sample(i, speed=35, alt=175) for i in range(3)]), ALL)

    def test_spikes_and_flattening(self):
        for bad in (125, 33000, 34500, 69200):
            r = [sample(0), sample(1, alt=bad), sample(2)]
            self.assertEqual(metrics(r), {'fastest'})
        for bad in (469, 615, 1405):
            r = [sample(0), sample(1, gs=bad), sample(2)]
            self.assertEqual(metrics(r), {'highest', 'lowest'})
        # Two bad values surviving a real jump cannot confirm one another.
        r = [sample(i, alt=500 if i in (1, 2) else 34000) for i in range(4)]
        self.assertEqual(metrics(r), {'fastest'})

    def test_same_repeated_wrong_speed(self):
        for claimed in (520, 950):
            self.assertEqual(metrics([sample(i, gs=claimed) for i in range(3)]),
                             {'highest', 'lowest'})

    def test_displacement_each_leg_and_age(self):
        # Ends imply 450 kt, but the intermediate position is too far along.
        r = [sample(0), sample(1, lat=sample(1.5)[2]), sample(2)]
        self.assertNotIn('fastest', metrics(r))
        # Correcting for position age restores agreement with reported speed.
        r = [sample(0, pos=4.8), sample(1, pos=0), sample(2, pos=4.5)]
        self.assertIn('fastest', metrics(r))
        # A middle point that jumps out and back cannot earn any record.
        self.assertFalse(metrics([sample(0), sample(1), sample(0)]))
        self.assertFalse(metrics([sample(0), sample(1, lat=42.3), sample(2)]))

    def test_stale_propagation(self):
        rows = [sample(0), sample(1, gs=1450, alt=68000)]
        for i in (2, 3):
            held = list(rows[1])
            held[7] = held[8] = 10 * (i - 1)
            rows.append(held)
        rows.extend([sample(4), sample(5)])
        for rev in (True, False):
            self.assertFalse(scan(rows, reverse=rev, restore=True))
        # Frozen coordinates cannot count even if age fields appear fresh.
        for i in (2, 3):
            rows[i][7] = rows[i][8] = .1
        self.assertFalse(metrics(rows))

    def test_age_source_ground_invalid_numbers_and_range(self):
        for opts in (dict(src='mlat'), dict(src='tisb'), dict(src='adsr'),
                     dict(src='other'), dict(src=None), dict(src='unknown'),
                     dict(alt='ground'), dict(alt=-100), dict(alt=0), dict(alt=70100),
                     dict(age=9), dict(age=-1), dict(age=None), dict(pos=5.1),
                     dict(lon=-115), dict(lon=None), dict(lat=float('inf')),
                     dict(lon=float('nan')), dict(alt=True), dict(age=False),
                     dict(h='~a12345'), dict(h='000000'), dict(h='ffffff')):
            with self.subTest(opts=opts):
                self.assertFalse(metrics([sample(0), sample(1, **opts), sample(2)]))
        self.assertFalse(metrics([sample(i, lon=-115) for i in range(3)]))
        self.assertFalse(metrics([sample(i, h='~123abc') for i in range(3)]))
        self.assertEqual(metrics([sample(i, src='adsb_icao') for i in range(3)]), ALL)

    def test_no_speed_in_one_neighbor(self):
        for i in range(3):
            rows = [sample(j, gs=450 if i != j else None) for j in range(3)]
            self.assertEqual(metrics(rows), {'highest', 'lowest'})

    def test_duplicate_and_short_sequences(self):
        v = Validator(ORIGIN)
        self.assertFalse(v.feed(T, [sample(0)]))
        self.assertFalse(v.feed(T + 10000, [sample(1), sample(1)]))
        self.assertFalse(v.feed(T + 20000, [sample(2)]))
        self.assertFalse(v.feed(T + 20000, [sample(2)]))
        self.assertFalse(v.feed(T + 30000, [sample(3)]))
        self.assertTrue(v.feed(T + 40000, [sample(4)]))
        self.assertFalse(v.feed(T + 70000, [sample(7)]))

    def test_stream_separation_and_restart(self):
        v = Validator(ORIGIN)
        v.feed(T, [sample(0), sample(0, h='b12345')])
        v.feed(T + 10000, [sample(1)])
        found = v.feed(T + 20000, [sample(2), sample(2, h='b12345')])
        self.assertEqual(len(found), 3)
        self.assertTrue(all(x[2] == H for x in found))
        v = Validator(ORIGIN, json.loads(json.dumps(v.snapshot())))
        self.assertFalse(v.feed(T + 10000, [sample(1)], reverse=False))
        self.assertFalse(v.feed(T, [sample(0)], reverse=True))
        self.assertFalse(v.feed(T - 10000, [sample(-1)], reverse=True))
        self.assertEqual(len(v.feed(T - 20000, [sample(-2)], reverse=True)), 3)

    def test_bounded_state_and_malformed_rows(self):
        v = Validator(ORIGIN)
        for i in range(100):
            v.feed(T + i * 10000, [sample(i, h='%06x' % (i + 1)), None, {}, [], [1]*10])
        self.assertLess(len(json.dumps(v.snapshot())), 500)
        v.feed(T + 1000000, [])
        self.assertFalse(v.snapshot()['tail'])


if __name__ == '__main__':
    unittest.main()
