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
import feeders


class TestWizard(unittest.TestCase):
    coordinates = ['40', '-105', '5000', '20', '7', '1']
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
                                 locked=lock, save=save, consent=Mock(), sharing=Mock(return_value=False), build=build,
                                 launch=Mock(), wait_for_receiver=Mock(), RUNTIME=base/'runtime', open_dashboard=Mock(),
                                 read=lambda p: json.loads(p.read_text()),
                                 startup=Mock(), decoder=Mock(PACKAGES=('git', 'make')))
        self.r.decoder.probe.return_value = self.hw
        self.r.startup.available.return_value = True
        self.r.startup.boot_available.return_value = True
        self.url = 'http://127.0.0.1:8764/dashboard/'
        self.r.startup.configure.side_effect = self.start_service

    def start_service(self, r, enabled, mode):
        self.assertFalse(self.locked)
        self.assertTrue(enabled)
        r.RUNTIME.write_text(json.dumps(dict(url=self.url, mode='rtl' if mode == 'live' else mode)))

    def setup_inputs(self, *answers, **options):
        with patch('builtins.input', side_effect=answers), redirect_stdout(io.StringIO()):
            return wizard.run(self.r, **options)

    def test_usb_menu_is_scoped_to_repairable_devices(self):
        self.r.usb_setup = Mock()
        self.assertTrue(self.setup_inputs('4', ''))
        self.r.usb_setup.run.assert_called_once_with('status')
        self.hw.update(usb_can_fix=True)
        self.r.usb_setup.run.reset_mock()
        self.setup_inputs('4', '')
        self.assertEqual([c.args[0] for c in self.r.usb_setup.run.call_args_list], ['status', 'on'])
        self.assertFalse(self.r.SITE.exists())
        self.r.consent.assert_not_called()

    def test_bound_radio_cannot_select_autostart(self):
        self.hw.update(rtl_bound=1, usb_advice='Check the driver.')
        self.assertTrue(self.setup_inputs('1', '', *self.coordinates, 'BUILD', '', 'Hill-7', 'APPLY'))
        self.r.startup.configure.assert_not_called()

    def test_feeder_menu_leaves_station_unchanged(self):
        self.r.feeders = Mock()
        self.assertTrue(self.setup_inputs('5', ''))
        self.r.feeders.run.assert_called_once_with(self.r.BASE, receiver=self.r)
        self.assertFalse(self.r.SITE.exists())
        self.r.consent.assert_not_called()

    def test_automated_practice_only_needs_validation(self):
        with patch('builtins.input', side_effect=AssertionError):
            self.assertTrue(wizard.run(SimpleNamespace(build=build), practice=True))

    def test_manual_practice_cannot_apply_or_probe(self):
        self.assertTrue(self.setup_inputs('3', *self.coordinates, 'APT', '1,2,7', 'Hill-7', 'START', 'APPLY'))
        self.assertFalse(self.r.SITE.exists())
        self.r.decoder.probe.assert_not_called()
        self.r.decoder.build_decoder.assert_not_called()
        self.r.consent.assert_not_called()
        self.r.startup.configure.assert_not_called()

    def test_cancel_after_all_choices(self):
        self.assertFalse(self.setup_inputs('1', *self.coordinates, 'APT', '1,2,7', 'Hill-7', 'START', ''))
        self.assertFalse(self.setup_inputs('1', 'Q'))
        self.assertFalse(self.r.SITE.exists())
        self.r.decoder.build_decoder.assert_not_called()
        self.r.consent.assert_not_called()
        self.r.startup.configure.assert_not_called()

    def test_no_hardware_save_only_validation(self):
        self.hw['rtl_count'] = self.hw['rtl_accessible'] = 0
        self.assertTrue(self.setup_inputs('1', '', 'nan', '-91', '40', '-181', '-105', 'inf',
                                          '5000', '-1', '20', 'Bogus_Zone', '7', '1', '', '', 'Hill-7', 'APPLY'))
        self.assertEqual(self.r.read(self.r.SITE), self.station)
        self.r.wait_for_receiver.assert_called_once_with(None)
        self.r.decoder.build_decoder.assert_not_called()
        self.r.consent.assert_not_called()
        self.r.startup.configure.assert_not_called()

    def test_build_and_start_requires_final_confirmation(self):
        def enable(r, enabled, mode):
            self.assertFalse(self.locked)
            self.assertTrue(enabled)
            self.assertEqual(mode, 'live')
            self.assertEqual(r.read(r.SITE), self.station)
            self.start_service(r, enabled, mode)

        self.r.startup.configure.side_effect = enable
        self.assertTrue(self.setup_inputs('1', *self.coordinates, 'BUILD', '1,2,7', 'Hill-7', 'START', 'APPLY'))
        self.r.decoder.build_decoder.assert_called_once_with(self.r.BASE, False)
        self.r.consent.assert_called_once_with(True, 'Hill-7', listed=False)
        self.assertEqual(feeders._read(self.r.BASE), ['flightaware', 'fr24'])
        self.r.startup.configure.assert_called_once()

    def test_build_failure_leaves_station_untouched(self):
        self.r.decoder.build_decoder.side_effect = RuntimeError('Build error')
        with self.assertRaisesRegex(RuntimeError, 'Build error'):
            self.setup_inputs('1', *self.coordinates, 'APT', '1,2,7', 'Hill-7', 'START', 'APPLY')
        self.r.decoder.build_decoder.assert_called_once_with(self.r.BASE, True)
        self.assertFalse(self.r.SITE.exists())
        self.r.consent.assert_not_called()
        self.r.startup.configure.assert_not_called()

    def test_manual_dependencies_when_apt_is_unavailable(self):
        self.r.decoder.apt_supported.return_value = False
        self.assertTrue(self.setup_inputs('1', *self.coordinates, 'APT', 'BUILD', '', 'Hill-7', '2', 'APPLY'))
        self.r.decoder.build_decoder.assert_called_once_with(self.r.BASE, False)
        self.r.startup.configure.assert_not_called()

    def test_existing_decoder_preserves_station_and_uses_no_usb(self):
        self.hw['readsb_json'] = True
        self.r.SITE.write_text(json.dumps(self.station))
        self.assertTrue(self.setup_inputs('1', '2', '', '', 'START', 'APPLY'))
        self.r.decoder.build_decoder.assert_not_called()
        self.r.consent.assert_not_called()
        self.r.startup.configure.assert_called_once_with(self.r, True, mode='existing')

    def test_existing_decoder_without_user_manager(self):
        self.hw['readsb_json'] = True
        self.r.startup.available.return_value = False
        self.assertTrue(self.setup_inputs('2', *self.coordinates, '', '', 'APPLY'))
        self.r.startup.configure.assert_not_called()
        self.r.decoder.build_decoder.assert_not_called()
        self.r.consent.assert_not_called()

    def test_explicit_boot_requires_apply(self):
        self.hw['readsb_json'] = True
        self.assertFalse(self.setup_inputs('2', *self.coordinates, '', 'BOOT', ''))
        self.r.startup.before_login.assert_not_called()
        self.assertTrue(self.setup_inputs('2', *self.coordinates, '', 'BOOT', 'APPLY'))
        self.r.startup.configure.assert_called_once_with(self.r, True, mode='existing')
        self.r.startup.before_login.assert_called_once_with()
        self.r.open_dashboard.assert_called_once_with(self.url)

    def test_startup_menu_matches_enter_and_recommendation(self):
        for wsl, service, boot, default in [
                (False, True, True, '4'), (True, True, True, '1'),
                (False, True, False, '1'), (False, False, False, '1'),
                (True, False, False, '1')]:
            with self.subTest(wsl=wsl, service=service, boot=boot), patch('decoder.is_wsl', return_value=wsl):
                ask = Mock(return_value='')
                menu = []
                actual = wizard._startup(ask, menu.append, service, boot)
                self.assertEqual(actual, 'BOOT' if default == '4' else 'NOW')
                self.assertTrue(ask.call_args.args[0].endswith('[' + default + ']'))
                self.assertEqual([s[0] for s in menu if '(recommended)' in s], [default])
                self.assertEqual(any(s.startswith('4   ') for s in menu), boot)

    @patch('decoder.is_wsl', return_value=False)
    def test_native_usb_enter_offers_boot_before_apply(self, _):
        answers = ('1', *self.coordinates, 'BUILD', '2', '')
        self.assertFalse(self.setup_inputs(*answers, ''))
        self.r.startup.configure.assert_not_called()
        self.r.startup.before_login.assert_not_called()
        self.r.decoder.build_decoder.assert_not_called()
        self.assertTrue(self.setup_inputs(*answers, '1'))
        self.r.startup.configure.assert_called_once_with(self.r, True, mode='live')
        self.r.startup.before_login.assert_called_once_with()
        self.r.consent.assert_called_once_with(False)
        self.r.launch.assert_not_called()

    @patch('decoder.is_wsl', return_value=False)
    def test_existing_decoder_defaults_to_boot(self, _):
        self.hw['readsb_json'] = True
        self.assertTrue(self.setup_inputs('2', *self.coordinates, '', '', 'APPLY'))
        self.r.startup.configure.assert_called_once_with(self.r, True, mode='existing')
        self.r.startup.before_login.assert_called_once_with()
        self.r.launch.assert_not_called()

    @patch('decoder.is_wsl', return_value=True)
    def test_wsl_enter_stays_foreground_even_with_systemd(self, _):
        self.assertTrue(self.setup_inputs(*self.coordinates, 'BUILD', '2', '', '1', source='1'))
        self.r.launch.assert_called_once_with('rtl', None)
        self.r.startup.configure.assert_not_called()
        self.r.startup.before_login.assert_not_called()

    @patch('decoder.is_wsl', return_value=False)
    def test_unavailable_boot_falls_back_to_foreground(self, _):
        self.r.startup.boot_available.return_value = False
        self.hw['readsb_json'] = True
        self.assertTrue(self.setup_inputs('2', *self.coordinates, '', '', '1'))
        self.r.launch.assert_called_once_with('existing', None)
        self.r.startup.configure.assert_not_called()
        self.r.startup.before_login.assert_not_called()

    def test_foreground_without_systemd_or_extra_command(self):
        self.r.startup.available.return_value = False
        def foreground(mode, port):
            self.assertTrue(self.locked)
            self.assertEqual((mode, port), ('rtl', 4567))
            self.assertEqual(self.r.read(self.r.SITE), self.station)
        self.r.launch.side_effect = foreground
        self.assertTrue(self.setup_inputs('1', *self.coordinates, '1', '', 'Hill-7', '', '1', port=4567))
        self.r.decoder.build_decoder.assert_called_once_with(self.r.BASE, True)
        self.r.launch.assert_called_once()
        self.r.startup.boot_available.assert_not_called()
        self.r.wait_for_receiver.assert_not_called()
        self.r.consent.assert_called_once_with(True, 'Hill-7', listed=False)
        self.r.startup.configure.assert_not_called()

    def test_windows_source_live_retry_and_reuse(self):
        self.r.SITE.write_text(json.dumps(self.station))
        exe = self.r.BASE / 'bin/readsb'
        exe.parent.mkdir()
        exe.touch(mode=0o700)
        missing = dict(self.hw, rtl_count=0, rtl_accessible=0)
        self.r.decoder.probe.side_effect = [missing, self.hw]
        self.assertTrue(self.setup_inputs('r', '', '', '1', '1', source='1'))
        self.r.decoder.build_decoder.assert_not_called()
        self.r.launch.assert_called_once_with('rtl', None)
        self.r.startup.configure.assert_not_called()

    def test_missing_usb_never_starts(self):
        self.hw['rtl_count'] = self.hw['rtl_accessible'] = 0
        self.assertTrue(self.setup_inputs('', *self.coordinates, '1', '', 'Hill-7', '1', source='1'))
        self.r.decoder.build_decoder.assert_called_once_with(self.r.BASE, True)
        self.r.consent.assert_not_called()
        self.r.launch.assert_not_called()
        self.r.startup.configure.assert_not_called()

    def test_prepare_ignores_ready_radio_and_preserves_sharing(self):
        enabled = self.r.BASE / 'share-enabled'
        enabled.touch()
        self.assertTrue(self.setup_inputs(*self.coordinates, '1', '7', 'Hill-7', '1', source='prepare'))
        self.assertTrue(enabled.exists())
        self.assertEqual(self.r.read(self.r.SITE), self.station)
        self.r.decoder.build_decoder.assert_called_once_with(self.r.BASE, True)
        self.r.decoder.probe.assert_not_called()
        self.r.consent.assert_not_called()
        self.r.launch.assert_not_called()
        self.r.startup.available.assert_not_called()
        self.r.startup.configure.assert_not_called()

    def test_prepare_with_existing_decoder_cannot_enable_sharing_or_start(self):
        self.r.SITE.write_text(json.dumps(self.station))
        exe = self.r.BASE / 'bin/readsb'
        exe.parent.mkdir()
        exe.touch(mode=0o700)
        self.assertTrue(self.setup_inputs('', '1,2,7', 'Hill-7', 'START', 'APPLY', source='prepare'))
        self.r.decoder.build_decoder.assert_not_called()
        self.r.decoder.probe.assert_not_called()
        self.r.consent.assert_not_called()
        self.r.launch.assert_not_called()
        self.r.startup.configure.assert_not_called()

    def test_missing_local_readsb_can_retry_or_prepare(self):
        self.assertTrue(self.setup_inputs('', *self.coordinates, '', '1', source='2'))
        self.r.launch.assert_not_called()
        self.r.startup.configure.assert_not_called()
        self.r.decoder.probe.side_effect = [self.hw, dict(self.hw, readsb_json=True)]
        self.assertTrue(self.setup_inputs('r', '', '', '1', '1', source='2'))
        self.r.launch.assert_called_once_with('existing', None)
        self.r.decoder.build_decoder.assert_not_called()

    def test_no_decoder_no_launch(self):
        self.assertTrue(self.setup_inputs('1', *self.coordinates, '', '', 'Hill-7', '1'))
        self.r.launch.assert_not_called()
        self.r.decoder.build_decoder.assert_not_called()
        self.r.startup.configure.assert_not_called()

    def test_waiting_default_cannot_enable_uploads(self):
        self.assertTrue(self.setup_inputs('6', *self.coordinates, '', '', 'Hill-7', '1', port=0))
        self.r.wait_for_receiver.assert_called_once_with(0)
        self.r.consent.assert_not_called()
        self.assertEqual(self.r.read(self.r.BASE/'sharing-choice.json'), dict(yes=True, username='Hill-7'))
        self.assertFalse((self.r.BASE/'share-full-v2').exists())
        self.r.decoder.probe.assert_not_called()
        self.r.launch.assert_not_called()

    def test_waiting_opt_out_is_remembered(self):
        self.assertTrue(self.setup_inputs('6', *self.coordinates, '', '0', '1'))
        self.r.consent.assert_called_once_with(False)
        (self.r.BASE/'sharing-choice.json').write_text(json.dumps(dict(yes=False)))
        self.r.consent.reset_mock()
        self.assertTrue(self.setup_inputs('1', '', 'BUILD', '', '2', '1'))
        self.r.consent.assert_called_once_with(False)

    def test_old_station_needs_new_approval(self):
        self.r.SITE.write_text(json.dumps(self.station))
        (self.r.BASE/'share-enabled').touch()
        self.assertTrue(self.setup_inputs('1', '', 'BUILD', '', '2', '1'))
        self.r.consent.assert_called_once_with(False)

    def test_unified_menu_preselection_and_explicit_replacement(self):
        for answer, expected in [('', True), ('0', False), ('1,2', False), ('1,7', True)]:
            with self.subTest(answer=answer):
                inputs = iter([*self.coordinates, 'BUILD', answer, *(['Hill-7'] if expected else []), '2', '1'])
                lines = []
                plan = wizard._plan(self.r, 'live', lambda _: next(inputs), lines.append)
                self.assertIn('7  [x] Community Sharing (built in, live USB only)', lines)
                self.assertIn('1  [ ] FlightAware', lines)
                self.assertEqual(feeders.COMMUNITY in plan.networks, expected)
                self.assertEqual(any('signal level' in text for text in lines), expected)
                self.assertFalse(any('Yes, share' in text for text in lines))
                self.assertEqual(list(self.r.BASE.iterdir()), [])

    def test_listing_requires_separate_approval(self):
        inputs = iter([*self.coordinates, 'BUILD', '7', 'Hill-7', '2', '2'])
        lines = []
        plan = wizard._plan(self.r, 'live', lambda _: next(inputs), lines.append)
        self.assertTrue(plan.listed)
        summary = '\n'.join(lines)
        for term in ('nickname', 'decoder health', 'aircraft count', 'heartbeat timing',
                     'Cloudflare', 'no coordinates or raw messages', 'while listed'):
            self.assertLess(summary.index(term), summary.index('2   Save and list'))
        self.assertTrue(self.setup_inputs('1', *self.coordinates, 'BUILD', '7', 'Hill-7', '2', '2'))
        self.r.consent.assert_called_once_with(True, 'Hill-7', listed=True)

    def test_upgrade_keeps_external_and_approved_community_selections(self):
        self.r.SITE.write_text(json.dumps(self.station))
        feeders.apply(self.r.BASE, ['fr24'])
        self.r.sharing.return_value = True
        self.assertTrue(self.setup_inputs('1', '', 'BUILD', '', 'Hill-7', '2', '1'))
        self.assertEqual(feeders._read(self.r.BASE), ['fr24'])
        self.r.consent.assert_called_once_with(True, 'Hill-7', listed=False)

    def test_stale_wizard_cannot_overwrite_a_new_decline(self):
        self.r.decoder.build_decoder.side_effect = lambda *_: (self.r.BASE / 'sharing-choice.json').write_text(json.dumps(dict(yes=False)))
        with self.assertRaisesRegex(ValueError, 'Feeder settings changed'):
            self.setup_inputs('1', *self.coordinates, 'BUILD', '1,7', 'Hill-7', '2', 'APPLY')
        self.assertFalse(self.r.SITE.exists())
        self.r.consent.assert_not_called()
        self.assertFalse(self.r.read(self.r.BASE / 'sharing-choice.json')['yes'])

    def test_cancel_default_never_simulates(self):
        self.assertFalse(self.setup_inputs(''))
        self.assertFalse(self.setup_inputs('1', *self.coordinates, '1', '', 'Hill-7', '', ''))
        self.assertFalse(self.r.SITE.exists())
        self.r.decoder.build_decoder.assert_not_called()
        self.r.launch.assert_not_called()
        self.r.consent.assert_not_called()

    def test_wizard_fix_and_retry(self):
        blocked = dict(self.hw, rtl_accessible=0, usb_can_fix=True)
        self.r.usb_setup = Mock()
        self.r.decoder.probe.side_effect = [blocked, blocked, self.hw]
        self.assertTrue(self.setup_inputs('1', '4', *self.coordinates, '2', '', 'Hill-7', '1', '1'))
        self.assertEqual([c.args[0] for c in self.r.usb_setup.run.call_args_list], ['status', 'on'])
        self.r.launch.assert_called_once_with('rtl', None)

    def test_service_ignores_old_or_wrong_sessions(self):
        for url, mode, old in ((self.url, 'rtl', True), (self.url, 'demo', False),
                               ('https://example.com', 'rtl', False)):
            self.r.RUNTIME.write_text(json.dumps(dict(url=url, mode=mode)))
            previous = self.r.RUNTIME.stat().st_ino if old else None
            with patch('wizard.time.monotonic', side_effect=[0, 1, 35]), patch('wizard.time.sleep'), redirect_stdout(io.StringIO()):
                wizard._service_dashboard(self.r, 'rtl', previous)
            self.r.open_dashboard.assert_not_called()

    def test_change_prepared_zone_with_backup_and_confirmation(self):
        self.r.SITE.write_text(json.dumps(self.station))
        old = self.r.SITE.read_bytes()
        self.assertFalse(self.setup_inputs('7','3','','7','Hill-7','',source='prepare'))
        self.assertEqual(self.r.SITE.read_bytes(),old)
        self.assertFalse(list(self.r.BASE.glob('before-time-zone-*')))
        self.assertTrue(self.setup_inputs('7','3','','7','Hill-7','1',source='prepare'))
        new = dict(self.station,tz='America/Indiana/Indianapolis')
        self.assertEqual(self.r.read(self.r.SITE),new)
        self.assertEqual([p.read_bytes() for p in self.r.BASE.glob('before-time-zone-*')],[old])
        self.r.launch.assert_not_called()
        self.r.consent.assert_not_called()

    def test_recorded_profile_keeps_zone(self):
        self.r.SITE.write_text(json.dumps(self.station))
        (self.r.BASE/'data/rtl').mkdir(parents=True)
        self.assertTrue(self.setup_inputs('','1','1',source='prepare'))
        self.assertEqual(self.r.read(self.r.SITE),self.station)
        self.assertFalse(list(self.r.BASE.glob('before-time-zone-*')))

    def test_changed_during_build_is_preserved(self):
        self.r.SITE.write_text(json.dumps(self.station))
        changed = dict(self.station, lat=41.0)
        self.r.decoder.build_decoder.side_effect = lambda *_: self.r.SITE.write_text(json.dumps(changed))
        with self.assertRaisesRegex(ValueError,'changed'):
            self.setup_inputs('7','3','1','1','1',source='prepare')
        self.assertEqual(self.r.read(self.r.SITE),changed)
        self.assertFalse(list(self.r.BASE.glob('before-time-zone-*')))

    def test_corrupt_settings_never_overwritten(self):
        self.r.SITE.write_text('{}')
        with self.assertRaises(ValueError):
            self.setup_inputs('2')
        self.assertEqual(self.r.SITE.read_text(), '{}')


if __name__ == '__main__':
    unittest.main()
