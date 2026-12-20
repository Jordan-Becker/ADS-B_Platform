"""Exercise USB detection and rule lifecycle in a fake filesystem, never using sudo."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import decoder
import usb_setup


class UsbSetupTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.usb = self.root/'usb'
        self.device = self.usb/'1-2.4'
        self.device.mkdir(parents=True)
        for key, value in dict(idVendor='0bda', idProduct='2838', busnum='1', devnum='9').items():
            (self.device/key).write_text(value)
        self.driver = self.device/'1-2.4:1.0'/'driver'
        self.driver.parent.mkdir()
        self.node = self.root/'dev/001/009'
        self.node.parent.mkdir(parents=True)
        self.rule = self.root/usb_setup.RULE.name
        for mock in (patch.multiple(decoder, USB=self.usb, NODES=self.root/'dev',
                                    PROC=self.root/'proc', RUN=self.root, UNIT_DIRS=[]),
                     patch.multiple(usb_setup, RULE=self.rule, CONTROL=self.root,
                                    UDEV='/bin/true', SUDO='/bin/false'),
                     patch('decoder.os_release', return_value={'ID':'debian'}),
                     patch('platform.release', return_value='6.1-test'),
                     patch.dict(os.environ, {'WSL_INTEROP':'', 'WSL_DISTRO_NAME':''}),
                     patch('os.geteuid', return_value=1000)):
            mock.start()
            self.addCleanup(mock.stop)

    def test_permission_and_interface_claim(self):
        self.assertTrue(decoder.probe()['usb_can_fix'])
        self.node.touch()
        self.assertTrue(decoder.probe()['usb_ready'])
        for name in ('dvb_usb_rtl28xxu', 'usbfs', 'unexpected-driver'):
            self.driver.symlink_to(Path('/mock')/name)
            report = decoder.probe()
            self.assertEqual(report['rtl_bound'], 1)
            self.assertFalse(report['usb_ready'])
            self.assertEqual(report['usb_can_fix'], name == 'dvb_usb_rtl28xxu')
            self.assertNotIn(name, report['usb_advice'])
            self.driver.unlink()

    def test_no_action_without_confirmation_or_with_conflict(self):
        with patch('usb_setup._sudo') as sudo, redirect_stdout(io.StringIO()):
            self.assertFalse(usb_setup.run('status'))
            for reply in ('yes', '', 'REMOVE', EOFError()):
                with patch('builtins.input', side_effect=[reply]):
                    self.assertFalse(usb_setup.run('on'))
            for obstruction in ('readsb/aircraft.json', 'dump1090-fa/aircraft.json'):
                target = self.root/obstruction
                target.parent.mkdir()
                target.touch()
                self.assertFalse(usb_setup.run('on'))
                target.unlink()
            self.driver.symlink_to('/mock/usbfs')
            self.assertFalse(usb_setup.run('on'))
            self.driver.unlink()
            (self.usb/'1-3').symlink_to(self.device)
            self.assertFalse(usb_setup.run('on'))
            (self.usb/'1-3').unlink()
            with patch.dict(os.environ, {'WSL_DISTRO_NAME':'private-name'}):
                self.assertFalse(usb_setup.run('on'))
                (self.device/'idProduct').write_text('abcd')
                report = decoder.probe()
                self.assertIn('usbipd-win', report['usb_advice'])
                self.assertNotIn('private-name', str(report))
                self.assertFalse(usb_setup.run('on'))
            sudo.assert_not_called()

    def test_recheck_and_no_system_commands_on_cancel(self):
        with patch('usb_setup._sudo') as sudo, redirect_stdout(io.StringIO()):
            with patch('builtins.input', side_effect=lambda _: self.node.touch() or 'USB'):
                with self.assertRaisesRegex(ValueError, 'changed'):
                    usb_setup.run('on')
            sudo.assert_not_called()
            self.node.unlink()
            with patch('builtins.input', return_value='USB'):
                self.assertTrue(usb_setup.run('on'))
            self.assertEqual(sudo.call_args_list[0].args, ('/usr/bin/python3', '-I', '-S', '-B',
                                                          '-c', usb_setup._HELPER, 'on', '1-2.4', '2838'))
            self.assertEqual(sudo.call_args_list[1].args, (usb_setup.UDEV, 'control', '--reload-rules'))
            self.assertEqual(sudo.call_count, 2)
            sudo.reset_mock()
            self.rule.touch()
            with patch('builtins.input', return_value='USB'):
                self.assertFalse(usb_setup.run('off'))
            sudo.assert_not_called()

    @patch('platform.release', return_value='6.6-microsoft-standard-WSL2')
    def test_wsl_access_checks(self, _release):
        self.assertFalse(decoder.probe()['usb_can_fix'])  # Missing node
        info = SimpleNamespace(st_mode=stat.S_IFCHR | 0o664, st_uid=0,
                               st_rdev=os.makedev(189, 8), st_ino=4242)
        (self.device/'dev').write_text('189:8')
        target = ['1-2.4', '2838', '1', '9', '4242']
        with patch.object(Path, 'lstat', return_value=info), patch('os.access', side_effect=lambda p, m: p == '/usr/bin/sudo'):
            self.assertTrue(decoder.probe()['usb_temporary'])
            self.assertEqual(decoder.wsl_target(), target)
            self.driver.symlink_to('/mock/dvb_usb_rtl28xxu')
            self.assertFalse(decoder.probe()['usb_can_fix'])
            self.driver.unlink()
            info.st_uid = 1001
            self.assertFalse(decoder.probe()['usb_can_fix'])
            info.st_uid = 0
            info.st_rdev = os.makedev(189, 10)
            self.assertFalse(decoder.probe()['usb_can_fix'])

    @patch('platform.release', return_value='6.6-microsoft-standard-WSL2')
    def test_wsl_one_attachment_must_be_confirmed(self, _release):
        target = ['1-2.4', '2838', '1', '9', '4242']
        def access(path, mode):
            return path == '/usr/bin/sudo' or self.node.exists()
        with patch('usb_setup._sudo') as sudo, redirect_stdout(io.StringIO()), \
                patch('os.access', side_effect=access), patch('decoder.wsl_target', return_value=target):
            for reply in ('', 'REMOVE', EOFError()):
                with patch('builtins.input', side_effect=[reply]):
                    self.assertFalse(usb_setup.run('on'))
            with patch('builtins.input', return_value='USB'), \
                    patch('decoder.wsl_target', side_effect=[target, target, target, None]):
                with self.assertRaisesRegex(ValueError, 'changed'):
                    usb_setup.run('on')
            sudo.assert_not_called()
            sudo.side_effect = lambda *args: self.node.touch()
            with patch('builtins.input', return_value='USB'):
                self.assertTrue(usb_setup.run('on'))
            sudo.assert_called_once_with('/usr/bin/python3', '-I', '-S', '-B', '-c',
                                         usb_setup._WSL_HELPER, *target)
            self.assertFalse(self.rule.exists())

    def test_wsl_helper_rechecks_attachment_and_pins_node(self):
        # Run the helper with a stand-in node, no ownership changes or device I/O.
        (self.device/'dev').write_text('189:8')
        node = self.root/'mockdev/bus/usb/001/009'
        node.parent.mkdir(parents=True)
        node.touch()
        code = (usb_setup._WSL_HELPER.replace('os.uname().release.lower()', "'wsl2'")
                .replace("'/dev'", repr(str(self.root/'mockdev')))
                .replace('/sys/bus/usb/devices', str(self.usb))
                .replace('stat.S_ISCHR', 'stat.S_ISREG')
                .replace('info.st_uid != 0', 'info.st_uid != os.getuid()')
                .replace('os.major(info.st_rdev)', '189').replace('os.minor(info.st_rdev)', '8')
                .replace('os.chown(', 'print('))
        self.assertNotIn('chown', code)
        inode = str(node.stat().st_ino)
        def attempt(number=inode, good=False):
            result = subprocess.run([sys.executable, '-I', '-S', '-B', '-c', code,
                                     '1-2.4', '2838', '1', '9', number],
                                    env={**os.environ, 'SUDO_UID':'1000'}, capture_output=True, text=True)
            self.assertEqual(result.returncode == 0, good, result.stderr)
            if good:
                self.assertRegex(result.stdout, r'^/proc/self/fd/[0-9]+ 1000 -1')
        attempt(good=True)
        attempt('0')
        self.driver.symlink_to('/mock/usbfs')
        attempt()
        self.driver.unlink()
        (self.device/'idProduct').write_text('2832')
        attempt()
        (self.device/'idProduct').write_text('2838')
        node.rename(node.with_suffix('.old'))
        node.symlink_to(node.with_suffix('.old'))
        attempt()

    def helper(self, *arguments, uid='1000', good=False):
        # Explicitly limit writes to a throwaway directory. Use a regular subprocess.
        script = (usb_setup._HELPER.replace('/etc/udev/rules.d', str(self.root))
                  .replace('/sys/bus/usb/devices', str(self.usb))
                  .replace('info.st_uid != 0', 'info.st_uid != os.getuid()'))
        self.assertNotIn('/etc/', script)
        self.assertNotIn('/sys/', script)
        result = subprocess.run([sys.executable, '-I', '-S', '-B', '-c', script, *arguments],
                                env={**os.environ, 'SUDO_UID':uid}, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, good, result.stderr)

    def test_private_rule_and_safe_removal(self):
        self.helper('on', '1-2.4', '2838', good=True)
        original = self.rule.read_text()
        for marker in ('OWNER:="1000"', 'MODE:="0600"', 'KERNEL=="1-2.4"', 'KERNEL=="1-2.4:1.0"',
                       'DRIVER=="dvb_usb_rtl28xxu"', 'ATTR{driver/unbind}="%k"'):
            self.assertIn(marker, original)
        for forbidden in ('blacklist', 'RUN+=', '0666', 'sudo'):
            self.assertNotIn(forbidden, original)
        self.helper('on', '1-2.4', '2838')
        self.helper('off', uid='1001')
        self.assertEqual(self.rule.read_text(), original)
        self.rule.write_text(original + '# edited locally')
        self.helper('off')
        self.assertTrue(self.rule.is_file())
        self.rule.write_text(original)
        self.helper('off', good=True)
        self.assertFalse(self.rule.exists())

    def test_invalid_device_and_uid(self):
        for port, pid in (('../a', '2838'), ('1-2.4', '2832'), ('*', '2838'), ('1-2.4', '0000')):
            self.helper('on', port, pid)
        self.helper('on', '1-2.4', '2838', uid='0')
        self.helper('on', '1-2.4', '2838', uid='1000\n')
        self.assertFalse(self.rule.exists())
        self.rule.symlink_to(self.device/'idProduct')
        self.helper('on', '1-2.4', '2838')
        self.helper('off')
        self.assertEqual((self.device/'idProduct').read_text(), '2838')


if __name__ == '__main__':
    unittest.main()
