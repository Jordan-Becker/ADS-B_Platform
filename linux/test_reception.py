"""Hardware verification from pinned readsb JSON without touching USB."""
import json
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import reception


class ReceptionTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.t = 0
        for name, func in [('time', lambda: self.now), ('clock_gettime', lambda _: self.t)]:
            fake = patch.object(reception.time, name, func)
            fake.start()
            self.addCleanup(fake.stop)
        self.boot = '1' * 24
        fake = patch.object(reception, '_boot', lambda: self.boot)
        fake.start()
        self.addCleanup(fake.stop)
        self.mon = self.new()

    def new(self, mode='rtl'):
        return reception.Monitor(self.path, self.path, mode)

    @property
    def now(self):
        return 1800000000 + self.t

    def write(self, *, row=None, stats=None, data=None, local=None, total=None):
        plane = dict(hex='abcdef', type='adsb_icao', messages=self.t + 3, seen=0.4,
                     flight='EXAMPLE', mlat=[], tisb=[])
        plane.update(row or {})
        air = dict(now=self.now, messages=1000 + self.t, aircraft=[plane])
        air.update(data or {})
        usb = dict(samples_processed=2400000 * (self.t + 1), accepted=[self.t + 100, 1])
        usb.update(local or {})
        totals = dict(start=1800000000, end=self.now, local=usb)
        totals.update(total or {})
        report = dict(now=self.now, total=totals)
        report.update(stats or {})
        (self.path / 'aircraft.json').write_text(json.dumps(air))
        (self.path / 'stats.json').write_text(json.dumps(report))

    def sample(self, **kwargs):
        self.t += 10
        self.write(**kwargs)
        self.mon.update()
        return self.mon.status()

    def test_fresh_local_growth_and_private_marker(self):
        self.assertFalse(self.sample()['verified'])
        status = self.sample()
        self.assertTrue(status['verified'])
        self.assertTrue(status['saved'])
        self.assertEqual(self.sample()['continuous_s'], 10)
        saved = self.mon.path.read_text()
        self.assertEqual(stat.S_IMODE(self.mon.path.stat().st_mode), 0o600)
        self.assertEqual(set(json.loads(saved)), {'version', 'boot', 'day', 'reboot'})
        for field in ('abcdef', 'EXAMPLE', '18000000'):
            self.assertNotIn(field, saved)
        self.assertNotIn(self.boot, json.dumps(status))

    def test_requires_both_direct_and_local_counter_growth(self):
        for case in (dict(row={'type': 'mlat'}), dict(row={'mlat': ['lat']}),
                     dict(row={'tisb': ['alt_baro']}), dict(row={'seen': 11}),
                     dict(row={'hex': None}), dict(row={'messages': 2}),
                     dict(row={'type': 'adsr_icao'}), dict(row={'simulated': True}),
                     dict(local={'accepted': [1, 0]}), dict(data={'messages': 10}),
                     dict(data={'aircraft': []})):
            with self.subTest(case=case):
                self.mon = self.new()
                self.sample(**case)
                state = self.sample(**case)
                self.assertFalse(state['verified'])
                self.assertEqual(state['state'], 'quiet')
        self.assertFalse(self.mon.path.exists())

    def test_simulated_or_existing_never_scores_even_with_old_marker(self):
        self.sample()
        self.sample()
        for mode in ('existing', 'demo', 'stress', 'unknown'):
            self.mon = self.new(mode)
            self.sample()
            result = self.sample()
            self.assertFalse(result['verified'] or result['saved'])
            self.assertEqual(result['state'], 'external' if mode == 'existing' else 'simulated')
        self.mon = self.new()
        for name in ('data', 'stats'):
            self.assertEqual(self.sample(**{name: {'simulated': True}})['state'], 'simulated')
        (self.path / 'receiver.json').write_text('{"simulated":true}')
        self.assertEqual(self.sample()['state'], 'simulated')

    def test_missing_frozen_bad_or_stale_reports(self):
        self.mon.update()
        self.assertEqual(self.mon.status()['state'], 'waiting')
        self.sample()
        self.assertTrue(self.sample()['verified'])
        (self.path / 'aircraft.json').write_text('{')
        self.t += 5
        self.mon.update()
        self.assertFalse(self.mon.status()['verified'])
        for case in (dict(local={'samples_processed': False}), dict(local={'accepted': [-1]}),
                     dict(total={'local': None}), dict(data={'aircraft': None}),
                     dict(data={'now': float('nan')}), dict(stats={'now': self.now - 60}),
                     dict(total={'end': self.now + 600})):
            self.assertIn(self.sample(**case)['state'], ('unsupported', 'stale'))
        self.sample()
        self.assertEqual(self.sample(local={'samples_processed': 0})['state'], 'stale')
        self.sample()
        self.t += 12
        self.mon.update()
        self.assertEqual(self.mon.status()['state'], 'stale')
        self.assertEqual(self.mon.status()['continuous_s'], 0)

    def test_no_credit_for_stops_resume_or_repeated_samples(self):
        for _ in range(4):
            self.sample()
        self.assertEqual(self.mon.status()['continuous_s'], 20)
        self.t += 3
        self.mon.update()
        self.assertEqual(self.mon.status()['continuous_s'], 20)
        self.t += reception.DAY
        self.assertFalse(self.sample()['verified'])
        self.assertFalse(self.sample()['passed_24h'])
        self.assertEqual(self.sample()['continuous_s'], 10)
        self.mon.interrupt()
        self.assertFalse(self.sample()['verified'])
        self.assertEqual(self.sample()['continuous_s'], 0)
        self.mon = self.new()
        self.assertFalse(self.sample()['verified'])
        self.assertFalse(self.sample()['reboot_verified'])
        self.assertEqual(self.mon.status()['continuous_s'], 0)

    def test_day_and_reboot_are_separate_milestones(self):
        def sample(_source, now):
            n = int(now)
            return reception.Sample(now, now, n, n, n, {'abc123': n} if active else {})

        active = True
        with patch.object(reception, '_sample', sample):
            for _ in range(2 + reception.DAY // 10):
                self.t += 10
                if self.t == 20 + reception.DAY:
                    active = False
                self.mon.update()
            # A full day, but no evidence of reception at the end yet.
            self.assertFalse(self.mon.status()['passed_24h'])
            self.assertEqual(self.mon.status()['continuous_s'], reception.DAY)
            active = True
            for _ in range(2):
                self.t += 10
                self.mon.update()
            self.assertTrue(self.mon.status()['passed_24h'])
            self.assertFalse(self.mon.status()['reboot_verified'])
        self.boot = '2' * 24
        self.mon = self.new()
        self.assertTrue(self.sample()['passed_24h'])
        self.assertFalse(self.mon.status()['reboot_verified'])
        self.assertTrue(self.sample()['reboot_verified'])
        self.assertEqual(self.mon.status()['continuous_s'], 0)
        self.assertTrue(self.new().status()['reboot_verified'])

    def test_unknown_boot_and_broken_marker_cannot_pass(self):
        self.mon.path.write_text('{"version":1,"boot":"bad","day":true,"reboot":true}')
        self.boot = ''
        self.mon = self.new()
        self.sample()
        state = self.sample()
        self.assertFalse(state['reboot_verified'] or state['passed_24h'])
        self.boot = 'a' * 24
        self.mon = self.new()
        self.sample()
        with patch.object(reception.os, 'replace', side_effect=OSError):
            state = self.sample()
        self.assertTrue(state['verified'])
        self.assertFalse(state['reboot_verified'] or state['saved'])


if __name__ == '__main__':
    unittest.main()
