"""Local clock selection, independent of timezone of build worker or simulated traffic."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
import zoneinfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import zone_menu as menu
import zone_repair as repair

INDY = 'America/Indiana/Indianapolis'


class Selection(unittest.TestCase):
    def select(self, *replies, **kwargs):
        answers = iter(replies)
        self.lines = []
        def ask(prompt):
            value = next(answers)
            if value == 'Q':
                raise EOFError
            return value
        result = menu.choose(ask, self.lines.append, **kwargs)
        self.assertIsNone(next(answers, None))
        return result

    def test_windows_first_and_saved_precedence(self):
        with patch.dict(os.environ, {'ADSB_WINDOWS_TZ': INDY, 'TZ': 'Etc/UTC'}):
            self.assertEqual(self.select(''), INDY)
            self.assertEqual(self.select('', saved='UTC'), 'UTC')
            self.assertEqual(self.select('D', saved='UTC'), INDY)
            self.assertEqual(self.select('est'), INDY)
            self.assertEqual(self.select('4'), 'America/Los_Angeles')
            self.assertEqual(self.select('', practice=True), 'UTC')
            self.assertEqual(self.select(saved='UTC', locked=True), 'UTC')

    def test_native_default_and_no_hint(self):
        with patch.dict(os.environ, {'ADSB_WINDOWS_TZ':'../bad','TZ':':Asia/Kathmandu'}):
            self.assertEqual(self.select(''), 'Asia/Kathmandu')
        with patch.dict(os.environ, {}, clear=True), patch.object(menu,'_linux_candidates',return_value=['unknown']):
            self.assertEqual(self.select(''), 'UTC')
            self.assertIn('No local zone', ' '.join(self.lines))

    def test_quick_choices_and_names(self):
        for num, key in menu.QUICK.items():
            self.assertEqual(self.select(num), key)
        for value in [INDY, 'indianapolis', 'america/indiana/indianapolis']:
            self.assertEqual(self.select(value), INDY)
        self.assertEqual(self.select('australia/lord howe'), 'Australia/Lord_Howe')
        self.assertEqual(self.select('Chatham'), 'Pacific/Chatham')

    def test_world_pages_and_back(self):
        asia = str(menu.REGIONS.index('Asia') + 1)
        target = 'Asia/Kathmandu'
        ix = [s for s in menu.CITIES if s.startswith('Asia/')].index(target)
        pages = ['N'] * (ix//12)
        self.assertEqual(self.select('9', '999', asia, 'N', 'P', *pages, str(ix+1)), target)
        self.assertIn('Kathmandu', ' '.join(self.lines))
        self.assertEqual(self.select('9', asia, '', '', '0'), 'UTC')

    def test_unknown_never_triggers_package_install(self):
        with patch.object(repair,'offer',side_effect=AssertionError):
            self.assertEqual(self.select('999','Unknown/Time', 'America/../UTC', '0'), 'UTC')

    def test_selection_detects_missing_even_when_utc_works(self):
        # A damaged file wins over any Python tzdata installation. Simulate
        # a repaired system with a copy of real, known working rules.
        with tempfile.TemporaryDirectory() as tmp:
            zone = Path(tmp)/INDY
            zone.parent.mkdir(parents=True)
            zone.write_bytes(b'TZif2')
            shutil.copy('/usr/share/zoneinfo/UTC', Path(tmp)/'UTC')
            self.addCleanup(zoneinfo.reset_tzpath, zoneinfo.TZPATH)
            self.addCleanup(zoneinfo.ZoneInfo.clear_cache)
            zoneinfo.reset_tzpath([tmp])
            def install(args, cwd):
                if 'install' in args:
                    shutil.copy(Path('/usr/share/zoneinfo')/INDY,zone)
                return type('Result', (), {'returncode':0})()
            with patch.dict(os.environ,{'ADSB_WINDOWS_TZ':INDY}), \
                    patch.object(repair,'_supported',return_value=True), \
                    patch.object(repair.subprocess,'run',side_effect=install) as apt:
                self.assertEqual(self.select('', 'n', '0'), 'UTC')
                self.assertEqual(self.select('5', '0', practice=True), 'UTC')
                with self.assertRaises(EOFError):
                    self.select('5','Q')
                apt.assert_not_called()
                self.assertEqual(self.select('', 'y'), INDY)
                self.assertEqual(apt.call_count,2)
                self.assertTrue(repair.works(INDY))
                self.assertIn('Repair complete', ' '.join(self.lines))

    def test_recorded_zone_cannot_be_replaced_after_failure(self):
        with patch.object(repair,'works',side_effect=lambda s: s=='UTC'), \
                patch.object(repair,'offer',return_value=False) as fix:
            with self.assertRaisesRegex(ValueError,'recordings left unchanged'):
                self.select(saved=INDY,locked=True)
            self.assertEqual(fix.call_args.args[0], INDY)
