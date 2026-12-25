"""Receiver availability, monitoring gaps and latency on a synthetic UTC clock."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest

if __package__:
    from .history import History, WEEK
else:
    from history import History, WEEK

T = 1_800_000_000


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / 'test.sqlite'
        self.h = History(self.path)

    def tearDown(self):
        self.h.close()
        self.folder.cleanup()

    def tick_until(self, start, end):
        for t in range(start+5, end+1, 5):
            self.h.tick(T+t)

    def pulse(self, t, name='Shop', ms=11, healthy=True, aircraft=15):
        self.h.pulse(name, T+t, ms, healthy, aircraft)

    def row(self, t, hours=24):
        return self.h.snapshot(T+t, hours)['receivers'][0]

    def test_enrollment_and_grace(self):
        self.h.tick(T)
        self.assertEqual(self.h.snapshot(T, 1)['receivers'], [])
        self.tick_until(0, 20)
        self.pulse(20, ms=None, aircraft=None, healthy=None)
        initial = self.row(20)
        self.assertIsNone(initial['uptime'])
        self.assertTrue(initial['online'])
        self.assertIsNone(initial['healthy'])
        self.assertEqual(initial['monitored_s'], 0)
        self.tick_until(20, 40)
        self.assertTrue(self.row(49)['online'])
        self.assertFalse(self.row(50)['online'])
        row = self.row(55)
        self.assertEqual(row['down_s'], 5)
        self.assertEqual(row['monitored_s'], 35)
        self.assertEqual(row['outages'], [[T+50, None]])
        self.assertEqual(row['uptime'], 85.71)
        self.pulse(60, ms=0, healthy=False, aircraft=0)
        row = self.row(60)
        self.assertTrue(row['online'])
        self.assertFalse(row['healthy'])
        self.assertEqual(row['aircraft'], 0)
        self.assertEqual(row['outages'], [[T+50, T+60]])
        self.assertEqual(row['uptime'], 75.0)

    def test_resumed_monitor_does_not_assign_downtime(self):
        self.pulse(0)
        self.tick_until(0, 20)
        self.h.close()
        self.h = History(self.path)
        self.h.tick(T+7200)
        doc = self.h.snapshot(T+7200)
        self.assertEqual(doc['monitor_gaps'], [[T+20, T+7200]])
        row = doc['receivers'][0]
        self.assertTrue(row['awaiting'])
        self.assertEqual(row['unknown_s'], 7180)
        self.assertIsNone(row['uptime'])
        self.assertIsNone(row['rtt_ms'])
        self.pulse(7205)
        row = self.row(7210)
        self.assertFalse(row['awaiting'])
        self.assertEqual(row['unknown_s'], 7185)
        self.assertEqual(row['monitored_s'], 25)
        self.assertEqual(row['outages'], [])
        self.assertIsNone(row['uptime'])
        self.assertEqual(row['down_s'], 0)
        # Do not attribute the old gap to a new station.
        self.pulse(7215, name='Another')
        other = self.row(7220)
        self.assertEqual(other['name'], 'Another')
        self.assertEqual(other['unknown_s'], 0)
        self.assertEqual(other['uptime'], 100.0)

    def test_down_before_and_after_gap(self):
        self.pulse(0)
        self.tick_until(0, 90)
        self.h.tick(T+106)
        self.tick_until(106, 151)
        row = self.row(151)
        self.assertEqual(row['outages'], [[T+136, None],[T+30,T+90]])
        self.assertEqual(row['down_s'], 75)
        self.assertEqual(row['unknown_s'], 46)
        self.assertIsNone(row['uptime'])
        self.pulse(152)
        self.assertEqual(self.row(152)['down_s'], 76)

    def test_bucket_sizes_and_values(self):
        self.pulse(0, ms=0)
        self.pulse(5, ms=31)
        self.tick_until(5, 40)
        row = self.row(40, 1)
        self.assertEqual(row['series'], [
            [T, 15.5, 100], [T+10, None, 100], [T+20, None, 100],
            [T+30, None, 50], [T+40, None, None]])
        self.h.tick(T+90)
        self.pulse(90, ms=11)
        row = self.row(95, 1)
        self.assertEqual(row['series'][4], [T+40, None, None])
        self.assertEqual(row['series'][-1], [T+90, 11, 100])
        for hours, step in [(1, 10), (24, 240), (168, 1800)]:
            doc = self.h.snapshot(T+95, hours)
            self.assertEqual(doc['bucket_s'], step)
            first = doc['receivers'][0]['series'][0]
            self.assertEqual(first[0], T-T%step)
            if hours > 1:
                self.assertEqual(first[1], 14.0)
                self.assertIsNone(first[2])

    def test_window_boundaries_and_retention(self):
        self.pulse(0)
        self.h.tick(T+WEEK-45)
        self.pulse(WEEK-40)
        self.tick_until(WEEK-40, WEEK+5)
        for hours in (1, 24, 168):
            row = self.row(WEEK+5, hours)
            self.assertLessEqual(len(row['series']), 361)
            self.assertEqual(row['down_s'], 15)
            self.assertEqual(row['monitored_s'], 45)
            self.assertEqual(row['unknown_s'], 3600*hours-45)
        self.assertEqual(self.h.snapshot(T+2*WEEK)['receivers'], [])
        self.h.tick(T+2*WEEK+1000)
        self.assertEqual(self.h._db.execute('SELECT count(*) FROM latency').fetchone()[0], 0)
        self.assertEqual(self.h._db.execute('SELECT count(*) FROM stations').fetchone()[0], 0)

    def test_minor_race_and_backward_clock(self):
        self.pulse(0)
        self.tick_until(0, 45)
        self.pulse(44)
        self.assertEqual(self.row(45)['last'], T+45)
        self.tick_until(45, 95)
        self.pulse(95)
        self.h.tick(T+50)
        row = self.row(50)
        self.assertTrue(row['awaiting'])
        self.assertEqual(row['outages'], [[T+30, T+45]])
        self.assertEqual(row['down_s'], 15)
        self.assertLessEqual(row['last'], T+50)
        self.pulse(55)
        self.assertEqual(self.row(60)['unknown_s'], 5)

    def test_parallel_receivers_and_limit(self):
        names = ['Test-%02d' % i for i in range(64)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            for offset in (0, 5, 10):
                list(pool.map(lambda name:self.pulse(offset, name), names))
        self.assertEqual([r['name'] for r in self.h.snapshot(T+15)['receivers']], names)
        with self.assertRaises(ValueError):
            self.pulse(20)
        self.pulse(20, name=names[-1])
        for r in self.h.snapshot(T+20)['receivers']:
            self.assertEqual(r['uptime'], 100)

    def test_invalid_values(self):
        for kwargs in [dict(name=''),dict(name='with spaces'),dict(ms=True),dict(ms=-1),
                       dict(healthy='true'),dict(aircraft=-5),dict(aircraft=9.5)]:
            with self.assertRaises(ValueError):
                self.pulse(0, **kwargs)
        for hours in (-1, 2, True, None):
            with self.assertRaises(ValueError):
                self.h.snapshot(T, hours)
        with self.assertRaises(ValueError):
            self.h.tick(-1)
        self.assertEqual(self.h.snapshot(T)['receivers'], [])


if __name__ == '__main__':
    unittest.main()
