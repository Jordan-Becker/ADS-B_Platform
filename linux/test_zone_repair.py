"""Use temporary zone files and stand-ins. Never run sudo or contact a repository."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch
import zoneinfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import zone_repair as repair


ZONE = 'America/Indiana/Indianapolis'


class ZoneChecks(unittest.TestCase):
    def test_common_and_fractional_zones(self):
        for key in ('UTC', ZONE, 'Australia/Adelaide', 'Asia/Kathmandu', 'Pacific/Kiritimati'):
            with self.subTest(key=key):
                self.assertTrue(repair.works(key))

    def test_fresh_rules_even_with_cache(self):
        # A local file takes priority over any optional Python tzdata package.
        with TemporaryDirectory() as tmp:
            name = 'Test/Cache'
            target = Path(tmp) / name
            target.parent.mkdir()
            shutil.copy('/usr/share/zoneinfo/UTC', target)
            self.addCleanup(zoneinfo.reset_tzpath, zoneinfo.TZPATH)
            self.addCleanup(zoneinfo.ZoneInfo.clear_cache, only_keys=[name])
            zoneinfo.reset_tzpath([tmp])
            cached = zoneinfo.ZoneInfo(name)
            self.assertTrue(repair.works(name))
            target.write_bytes(b'TZif2')
            self.assertIs(zoneinfo.ZoneInfo(name), cached)
            self.assertFalse(repair.works(name))
            self.assertFalse(repair.works('Test/Missing'))

    def test_bad_key_never_prompts(self):
        ask = Mock(side_effect=AssertionError)
        for invalid in (None, '', '../../etc/localtime', '/UTC', 'A//B', '--bad;cmd', 'a\nb'):
            self.assertFalse(repair.works(invalid))
            self.assertFalse(repair.offer(invalid, ask, print))


class TestRepair(unittest.TestCase):
    def setUp(self):
        self.output = []
        self.ask = Mock(return_value='Y')
        run = patch.object(repair.subprocess, 'run')
        self.run = run.start()
        self.addCleanup(run.stop)
        self.run.return_value.returncode = 0
        for target, value in [('platform.freedesktop_os_release', {'ID': 'ubuntu'}),
                              ('os.geteuid', 1000), ('os.access', True),
                              ('zone_repair.works', False)]:
            scope = patch(target, return_value=value)
            scope.start()
            self.addCleanup(scope.stop)

    def offer(self):
        return repair.offer(ZONE, self.ask, self.output.append)

    def test_verified_install_never_prompts_or_runs_apt(self):
        repair.works.return_value = True
        self.assertTrue(self.offer())
        self.ask.assert_not_called()
        self.run.assert_not_called()

    def test_unsupported(self):
        for target, value in [('platform.freedesktop_os_release', {'ID':'fedora'}),
                              ('os.access', False), ('os.geteuid', 0)]:
            with patch(target, return_value=value):
                self.assertFalse(self.offer())
        self.ask.assert_not_called()
        self.run.assert_not_called()

    def test_refusal_and_cancel(self):
        for reply in ('', 'n', 'no', 'sure'):
            self.ask.return_value = reply
            self.assertFalse(self.offer())
        self.ask.side_effect = EOFError
        with self.assertRaises(EOFError):
            self.offer()
        self.run.assert_not_called()

    def test_success(self):
        repair.works.side_effect = [False, True]
        with patch.object(repair, 'ZoneInfo') as zone:
            self.assertTrue(self.offer())
            zone.clear_cache.assert_called_once_with(only_keys=[ZONE])
        self.assertEqual(repair.works.call_args_list, [call(ZONE),call(ZONE)])
        self.assertEqual(self.run.call_args_list, [
            call(['/usr/bin/sudo', '--', '/usr/bin/apt-get', 'update'], cwd='/'),
            call(['/usr/bin/sudo', '--', '/usr/bin/env', 'DEBIAN_FRONTEND=noninteractive',
                  '/usr/bin/apt-get', 'install', '--no-remove', '--no-install-recommends',
                  '--reinstall', '-y', 'tzdata'], cwd='/')])

    def test_installed_but_unavailable(self):
        self.assertFalse(self.offer())
        self.assertEqual(self.run.call_count, 2)
        self.assertIn('still cannot load', self.output[-1])

    def test_update_failure_stops_install(self):
        self.run.return_value.returncode = 1
        self.assertFalse(self.offer())
        self.run.assert_called_once()
        self.run.side_effect = FileNotFoundError('sensitive path')
        self.assertFalse(self.offer())
        self.assertNotIn('sensitive path', self.output[-1])

    def test_failed_reinstall(self):
        self.run.side_effect = [subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 1)]
        self.assertFalse(self.offer())
        self.assertEqual(self.run.call_count, 2)


if __name__ == '__main__':
    unittest.main()
