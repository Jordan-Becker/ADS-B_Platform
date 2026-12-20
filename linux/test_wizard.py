"""Exercise receiver setup without touching local hardware or a systemd user manager."""
from contextlib import contextmanager, redirect_stdout
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'tools')]
import build
import wizard


class TestWizard(unittest.TestCase):
    coordinates = ['40', '-105', '5000', '20', '']
    station = dict(lat=40, lon=-105, elev_ft=5000, agl_ft=20, tz='UTC')

    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        base = Path(home.name)
        self.locked = False

        @contextmanager
        def lock():
            self.assertFalse(self.locked)
            self.locked = True
            try:
                yield
            finally:
                self.locked = False

        def save(path, data):
            self.assertTrue(self.locked)
            path.write_text(json.dumps(data))

        self.hw = dict(rtl_count=1, rtl_accessible=1, readsb_service=False, readsb_json=False,
                       readsb_active=False, dump1090_json=False, dump1090_active=False)
        self.r = SimpleNamespace(BASE=base, SITE=base / 'station.json', UNIT=base / 'unit',
                                 locked=lock, save=save, consent=Mock(), build=build,
                                 read=lambda p: json.loads(p.read_text()),
                                 startup=Mock(), decoder=Mock(PACKAGES=('git', 'make')))
        self.r.decoder.probe.return_value = self.hw

    def setup_inputs(self, *answers):
        with patch('builtins.input', side_effect=answers), redirect_stdout(io.StringIO()):
            return wizard.run(self.r)

    def test_usb_menu_is_scoped_to_repairable_devices(self):
        self.r.usb_setup = Mock()
        self.assertTrue(self.setup_inputs('4'))
        self.r.usb_setup.run.assert_called_once_with('status')
        self.hw.update(usb_can_fix=True)
        self.r.usb_setup.run.reset_mock()
        self.setup_inputs('4')
        self.assertEqual([c.args[0] for c in self.r.usb_setup.run.call_args_list], ['status', 'on'])
        self.assertFalse(self.r.SITE.exists())
        self.r.consent.assert_not_called()

    def test_bound_radio_cannot_select_autostart(self):
        self.hw.update(rtl_bound=1, usb_advice='Check the driver.')
        self.assertTrue(self.setup_inputs('1', *self.coordinates, 'BUILD', '', 'APPLY'))
        self.r.startup.configure.assert_not_called()

    def test_feeder_menu_leaves_station_unchanged(self):
        self.r.feeders = Mock()
        self.assertTrue(self.setup_inputs('5'))
        self.r.feeders.run.assert_called_once_with(self.r.BASE)
        self.assertFalse(self.r.SITE.exists())
        self.r.consent.assert_not_called()

    def test_automated_practice_only_needs_validation(self):
        with patch('builtins.input', side_effect=AssertionError):
            self.assertTrue(wizard.run(SimpleNamespace(build=build), practice=True))

    def test_manual_practice_cannot_apply_or_probe(self):
        self.assertTrue(self.setup_inputs('3', *self.coordinates, 'APT', 'SHARE', 'START', 'APPLY'))
        self.assertFalse(self.r.SITE.exists())
        self.r.decoder.probe.assert_not_called()
        self.r.decoder.build_decoder.assert_not_called()
        self.r.consent.assert_not_called()
        self.r.startup.configure.assert_not_called()

    def test_cancel_after_all_choices(self):
        self.assertFalse(self.setup_inputs('1', *self.coordinates, 'APT', 'SHARE', 'START', ''))
        self.assertFalse(self.setup_inputs('1', 'Q'))
        self.assertFalse(self.r.SITE.exists())
        self.r.decoder.build_decoder.assert_not_called()
        self.r.consent.assert_not_called()
        self.r.startup.configure.assert_not_called()

    def test_no_hardware_save_only_validation(self):
        self.hw['rtl_count'] = self.hw['rtl_accessible'] = 0
        self.assertTrue(self.setup_inputs('1', 'nan', '-91', '40', '-181', '-105', 'inf',
                                          '5000', '-1', '20', 'Bogus_Zone', '', '', '', 'APPLY'))
        self.assertEqual(self.r.read(self.r.SITE), self.station)
        self.r.decoder.build_decoder.assert_not_called()
        self.r.consent.assert_called_once_with(False)
        self.r.startup.configure.assert_not_called()

    def test_build_and_start_requires_final_confirmation(self):
        def enable(r, enabled, mode):
            self.assertFalse(self.locked)
            self.assertTrue(enabled)
            self.assertEqual(mode, 'live')
            self.assertEqual(r.read(r.SITE), self.station)

        self.r.startup.configure.side_effect = enable
        self.assertTrue(self.setup_inputs('1', *self.coordinates, 'BUILD', 'SHARE', 'START', 'APPLY'))
        self.r.decoder.build_decoder.assert_called_once_with(self.r.BASE, False)
        self.r.consent.assert_called_once_with(True)
        self.r.startup.configure.assert_called_once()

    def test_build_failure_leaves_station_untouched(self):
        self.r.decoder.build_decoder.side_effect = RuntimeError('Build error')
        with self.assertRaisesRegex(RuntimeError, 'Build error'):
            self.setup_inputs('1', *self.coordinates, 'APT', 'SHARE', 'START', 'APPLY')
        self.r.decoder.build_decoder.assert_called_once_with(self.r.BASE, True)
        self.assertFalse(self.r.SITE.exists())
        self.r.consent.assert_not_called()
        self.r.startup.configure.assert_not_called()

    def test_manual_dependencies_when_apt_is_unavailable(self):
        self.r.decoder.apt_supported.return_value = False
        self.assertTrue(self.setup_inputs('1', *self.coordinates, 'APT', 'BUILD', '', '', 'APPLY'))
        self.r.decoder.build_decoder.assert_called_once_with(self.r.BASE, False)
        self.r.startup.configure.assert_not_called()

    def test_existing_decoder_preserves_station_and_uses_no_usb(self):
        self.hw['readsb_json'] = True
        self.r.SITE.write_text(json.dumps(self.station))
        with self.assertRaisesRegex(ValueError, 'Another decoder'):
            self.setup_inputs('1')
        self.assertTrue(self.setup_inputs('2', 'START', 'APPLY'))
        self.r.decoder.build_decoder.assert_not_called()
        self.r.consent.assert_called_once_with(False)
        self.r.startup.configure.assert_called_once_with(self.r, True, mode='existing')

    def test_existing_decoder_without_user_manager(self):
        self.hw['readsb_json'] = True
        self.r.startup.available.return_value = False
        self.assertTrue(self.setup_inputs('2', *self.coordinates, 'APPLY'))
        self.r.startup.configure.assert_not_called()
        self.r.decoder.build_decoder.assert_not_called()
        self.r.consent.assert_called_once_with(False)

    def test_boot_requires_explicit_selection_and_apply(self):
        self.hw['readsb_json'] = True
        self.assertFalse(self.setup_inputs('2', *self.coordinates, 'BOOT', ''))
        self.r.startup.before_login.assert_not_called()
        self.assertTrue(self.setup_inputs('2', *self.coordinates, 'BOOT', 'APPLY'))
        self.r.startup.configure.assert_called_once_with(self.r, True, mode='existing')
        self.r.startup.before_login.assert_called_once_with()

    def test_corrupt_settings_never_overwritten(self):
        self.r.SITE.write_text('{}')
        with self.assertRaises(ValueError):
            self.setup_inputs('2')
        self.assertEqual(self.r.SITE.read_text(), '{}')


if __name__ == '__main__':
    unittest.main()
