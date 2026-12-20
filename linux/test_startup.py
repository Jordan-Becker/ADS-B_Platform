"""Exercise unit lifecycles and the two real worker invocations without a systemd session."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import startup


class StartupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='b4 test ')
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.app = SimpleNamespace(BASE=base, UNIT=base / 'services' / startup.NAME,
                                   SITE=base / 'station.json')
        self.app.SITE.touch()
        self.exe = base / 'current/linux/adsb-beta4'
        self.exe.parent.mkdir(parents=True)
        self.exe.touch(mode=0o700)
        self.unit = self.app.UNIT
        self.calls = []

    def ctl(self, *args, **opts):
        self.calls.append(args)
        if args[0] == 'show':
            return str(self.unit)
        return ''

    def test_boot_availability_only_reads_the_account(self):
        for state in ('no', 'yes', '', 'other'):
            with patch('startup._run', return_value=state) as run:
                self.assertEqual(startup.boot_available(), state in ('no', 'yes'))
                self.assertEqual(run.call_count, 1)
                self.assertEqual(run.call_args.args[0][:2], ['loginctl', 'show-user'])
        for error in (FileNotFoundError(), PermissionError(), subprocess.TimeoutExpired('loginctl', 3),
                      subprocess.CalledProcessError(1, 'loginctl')):
            with patch('startup._run', side_effect=error):
                self.assertFalse(startup.boot_available())

    def test_boot_preserves_existing_account_settings(self):
        with patch('startup._run', return_value='yes') as run, redirect_stdout(StringIO()):
            startup.before_login()
        self.assertEqual(run.call_count, 1)
        self.assertIn('show-user', run.call_args.args[0])

    def test_boot_verifies_linger_and_handles_denial(self):
        with patch('startup._run', side_effect=['no', '', 'yes']) as run, redirect_stdout(StringIO()):
            startup.before_login()
        self.assertIn('enable-linger', run.call_args_list[1].args[0])
        with patch('startup._run', side_effect=['no', PermissionError()]):
            with self.assertRaisesRegex(RuntimeError, 'Login startup is enabled'):
                startup.before_login()

    def test_login_and_disable_existing(self):
        with patch('startup.available', return_value=True), patch('startup._ctl', self.ctl), redirect_stdout(StringIO()):
            startup.configure(self.app, True, 'existing')
            unit = self.unit.read_text()
            self.assertTrue(unit.startswith(startup.HEADER))
            self.assertIn('adsb-beta4" existing\n', unit)
            self.assertIn('Restart=on-failure', unit)
            self.assertIn('WantedBy=default.target', unit)
            self.assertIn(('enable', '--now', startup.NAME), self.calls)
            startup.configure(self.app, False)
            self.assertFalse(self.unit.exists())
            self.assertIn(('disable', '--now', startup.NAME), self.calls)
            self.calls.clear()
            startup.configure(self.app, False)
            self.assertFalse(self.calls)

    def test_live_upgrade_and_prerequisites(self):
        with patch('startup.available', return_value=True), patch('startup._ctl', self.ctl), redirect_stdout(StringIO()):
            with self.assertRaises(ValueError):
                startup.configure(self.app, True, 'demo')
            with self.assertRaises(ValueError):
                startup.configure(self.app, True)
            self.assertFalse(self.unit.exists())
            decoder = self.app.BASE / 'bin/readsb'
            decoder.parent.mkdir()
            decoder.touch(mode=0o700)
            self.unit.parent.mkdir()
            self.unit.write_text(startup.HEADER + '[Service]\nExecStart="/prior" live\n')
            startup.configure(self.app, True)
            self.assertIn('adsb-beta4" live\n', self.unit.read_text())
            with self.assertRaises(ValueError):
                startup.configure(self.app, True, 'existing')

    def test_unmanaged_or_linked_unit(self):
        self.unit.parent.mkdir()
        self.unit.write_text('another service')
        with patch('startup._ctl') as ctl:
            for link in (False, True):
                if link:
                    self.unit.unlink()
                    self.unit.symlink_to(self.app.SITE)
                for enable in (True, False):
                    with self.assertRaises(ValueError):
                        startup.configure(self.app, enable, 'existing')
                ctl.assert_not_called()
                self.assertTrue(self.unit.exists())

    def test_manager_missing_and_conflicting_unit(self):
        with patch('startup.available', return_value=False):
            with self.assertRaises(RuntimeError):
                startup.configure(self.app, True, 'existing')
            self.assertFalse(self.unit.exists())
        with patch('startup.available', return_value=True), patch('startup._ctl', return_value='/other') as ctl:
            with self.assertRaises(RuntimeError):
                startup.configure(self.app, True, 'existing')
            self.assertFalse(self.unit.exists())
            self.assertFalse(any(c.args[0] in ('disable', 'enable', 'stop') for c in ctl.call_args_list))

    def test_failed_enable_rolls_back(self):
        def failed(*args, **opts):
            output = self.ctl(*args, **opts)
            if args[0] == 'enable':
                raise subprocess.CalledProcessError(1, 'systemctl')
            return output

        with patch('startup.available', return_value=True), patch('startup._ctl', failed):
            with self.assertRaises(subprocess.CalledProcessError):
                startup.configure(self.app, True, 'existing')
            self.assertFalse(self.unit.exists())
            self.assertIn(('disable', '--now', startup.NAME), self.calls)

    def test_probe_requires_both_invocations(self):
        def fake_manager(argv, **opts):
            self.assertEqual(argv[:2], ['systemd-run', '--user'])
            self.assertIn('--collect', argv)
            self.assertIn('Restart=on-failure', argv)
            self.assertIn('StartLimitBurst=2', argv)
            worker = argv[argv.index(sys.executable):]
            marker = Path(worker[-1])
            self.assertEqual(subprocess.run(worker).returncode, 9)
            self.assertTrue(marker.exists())
            self.assertFalse(marker.with_suffix('.ok').exists())
            self.assertEqual(subprocess.run(worker).returncode, 0)
            self.assertTrue(marker.with_suffix('.ok').exists())
            self.marker = marker

        with patch('startup.available', return_value=True), patch('startup.shutil.which', return_value='present'), \
                patch('startup._run', fake_manager):
            report = startup.probe()
            self.assertEqual(report['status'], 'passed')
            self.assertEqual(report['restarts'], 1)
            self.assertFalse(self.marker.parent.exists())

    def test_probe_no_manager_or_creation_failed(self):
        with patch('startup.available', return_value=False), patch('startup._run') as run:
            self.assertEqual(startup.probe()['status'], 'skipped')
            run.assert_not_called()
        with patch('startup.available', return_value=True), patch('startup.shutil.which', return_value=None), \
                patch('startup._run') as run:
            result = startup.probe()
            self.assertEqual(result['status'], 'skipped')
            self.assertIn('systemd-run', result['reason'])
            run.assert_not_called()
        with patch('startup.available', return_value=True), patch('startup.shutil.which', return_value='present'), \
                patch('startup._run', side_effect=OSError('/private-path')), patch('startup._ctl') as ctl:
            report = startup.probe()
            self.assertEqual(report['status'], 'failed')
            self.assertNotIn('private', str(report))
            ctl.assert_not_called()

    def test_probe_deadline_stops_only_the_new_unit(self):
        with patch('startup.available', return_value=True), patch('startup.shutil.which', return_value='present'), \
                patch('startup._run') as run, patch('startup._ctl') as ctl, \
                patch('startup.time.monotonic', side_effect=[0, 9]):
            self.assertEqual(startup.probe()['status'], 'failed')
            name = next(arg[7:] for arg in run.call_args.args[0] if arg.startswith('--unit='))
            self.assertRegex(name, r'^adsb-beta4-check-[a-f0-9]{24}\.service$')
            ctl.assert_called_once_with('stop', name, timeout=3)

    def test_user_scope_and_timeout(self):
        with patch('startup.subprocess.run', return_value=SimpleNamespace(stdout='  ok \n')) as run:
            self.assertEqual(startup._ctl('show', timeout=3), 'ok')
            self.assertEqual(run.call_args.args[0][:2], ['systemctl', '--user'])
            self.assertEqual(run.call_args.kwargs['timeout'], 3)
            self.assertTrue(run.call_args.kwargs['check'])


if __name__ == '__main__':
    unittest.main()
