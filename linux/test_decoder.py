"""Hardware-free tests. Neither apt nor readsb is actually executed."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import decoder
import receiver


class TestDecoder(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_wsl_kernel_and_environment_indicators(self):
        with patch.dict(os.environ, {}, clear=True):
            for release in ('6.6-microsoft-standard-WSL2', '5.10-Microsoft', '6.1-custom-wsl2'):
                with patch('platform.release', return_value=release):
                    self.assertTrue(decoder.is_wsl())
            with patch('platform.release', return_value='6.12.1+rpt-rpi-v8'):
                self.assertFalse(decoder.is_wsl())
                for flag in ('WSL_INTEROP', 'WSL_DISTRO_NAME', 'ADSB_WIN_BROWSER'):
                    with patch.dict(os.environ, {flag:'present'}):
                        self.assertTrue(decoder.is_wsl())

    def test_probe(self):
        usb = self.root / 'usb'
        device = usb / '1-7'
        device.mkdir(parents=True)
        for k, v in dict(idVendor='0bda', idProduct='2838', serial='private-text',
                         busnum='1', devnum='4').items():
            (device / k).write_text(v)
        for f in ('proc/12/comm', 'proc/13/comm', 'units/readsb.service', 'run/readsb/aircraft.json'):
            name = self.root / f
            name.parent.mkdir(parents=True, exist_ok=True)
            name.write_text({'proc/12/comm': 'readsb', 'proc/13/comm': 'dump1090-fa'}.get(f, 'private-text'))
        with patch.multiple(decoder, USB=usb, NODES=self.root/'dev', PROC=self.root/'proc',
                            RUN=self.root/'run', UNIT_DIRS=[self.root/'units']):
            data = decoder.probe()
            self.assertEqual((data['rtl_count'], data['rtl_accessible']), (1, 0))
            self.assertTrue(all(data[k] for k in ('readsb_active', 'readsb_json',
                                                   'dump1090_active', 'readsb_service')))
            self.assertNotIn('private-text', json.dumps(data))
            (self.root/'dev/001').mkdir(parents=True)
            (self.root/'dev/001/004').touch()
            self.assertEqual(decoder.probe()['rtl_accessible'], 1)
            (device/'idProduct').write_text('ffff')
            self.assertEqual(decoder.probe()['rtl_count'], 0)
            with patch.object(decoder, 'USB', self.root/'missing'):
                self.assertFalse(decoder.probe()['usb_visible'])

    def test_ports_and_no_hardware(self):
        for net in (True, False):
            argv = decoder.live_command(Path('/bin/example'), dict(lat=40, lon=-105),
                                        self.root/'folder space', self.root/'state', 39005, net_only=net)
            self.assertEqual('--net-only' in argv, net)
            self.assertEqual('rtlsdr' in argv, not net)
            self.assertEqual(argv[argv.index('--net-bind-address')+1], '127.0.0.1')
            self.assertEqual(argv[argv.index('--net-bo-port')+1], '39005')
            for name in ('bi', 'ri', 'ro', 'sbs'):
                self.assertEqual(argv[argv.index('--net-'+name+'-port')+1], '0')
            self.assertIn('--lon=-105.00000000', argv)
            self.assertIn(str(self.root/'folder space'), argv)

    def test_invalid_input(self):
        for port, lat in ((80, 0), (65536, 0), ('30005,80', 0), (38005, 91), (38005, float('nan'))):
            with self.assertRaises(ValueError):
                decoder.live_command(Path('unused'), dict(lat=lat, lon=1), self.root, self.root, port)

    def test_distro_metadata_and_wsl_without_instance_name(self):
        with patch.dict(os.environ, {'WSL_DISTRO_NAME': 'personal-test-machine'}), \
                patch('platform.release', return_value='6.1-custom'), \
                patch('platform.freedesktop_os_release', return_value={'ID': 'fedora', 'VERSION_ID': '43'}), \
                patch('startup.available', return_value=False):
            data = receiver.system()
            self.assertTrue(data['wsl'])
            self.assertEqual((data['os'], data['release']), ('fedora', '43'))
            self.assertFalse(data['systemd_user'])
            self.assertNotIn('personal-test-machine', json.dumps(data))
        with patch('platform.freedesktop_os_release', side_effect=FileNotFoundError):
            self.assertEqual(decoder.os_release(), {})

    def test_missing_runtime(self):
        with patch.dict(sys.modules, {'sqlite3': None}), self.assertRaisesRegex(RuntimeError, 'SQLite'):
            receiver.check_runtime()
        with patch('receiver.ZoneInfo', side_effect=receiver.ZoneInfoNotFoundError('UTC')), \
                self.assertRaisesRegex(RuntimeError, 'tzdata'):
            receiver.check_runtime()

    def test_preflight_checks_cpu_and_loader(self):
        binary = self.root / 'readsb'
        binary.write_bytes(b'\x7fELF\x02\x01' + bytes(12) + b'\x3e\x00')
        with patch('decoder.platform.machine', return_value='aarch64'), patch('decoder.subprocess.run') as run:
            with self.assertRaisesRegex(ValueError, 'ARM64'):
                decoder.preflight(binary)
            run.assert_not_called()
        with patch('decoder.platform.machine', return_value='x86_64'):
            for result, expected in (
                    (FileNotFoundError(), 'loader'),
                    (PermissionError(), 'execute permission'),
                    (subprocess.CompletedProcess([], 127, stderr=b'libzstd.so.1: missing'), 'Zstandard'),
                    (subprocess.CompletedProcess([], 127, stderr=b'libz.so.1: missing'), 'zlib'),
                    (subprocess.CompletedProcess([], 1, stderr=b'GLIBC_2.38 not found'), 'glibc')):
                with self.subTest(expected=expected), patch('decoder.subprocess.run', side_effect=[result]), \
                        self.assertRaisesRegex(RuntimeError, expected):
                    decoder.preflight(binary)
            with patch('decoder.subprocess.run', return_value=subprocess.CompletedProcess([], 0)) as run:
                decoder.preflight(binary)
                self.assertEqual(run.call_args.args[0], [str(binary), '--version'])

    def test_apt_is_distro_specific(self):
        with patch('decoder.shutil.which', return_value='available'):
            for distro in ('debian', 'ubuntu', 'fedora', 'opensuse-tumbleweed', 'arch', 'unknown'):
                with self.subTest(distro=distro), patch('decoder.os_release', return_value={'ID': distro}):
                    self.assertEqual(decoder.apt_supported(), distro in ('debian', 'ubuntu'))
        with patch('decoder.os_release', return_value={'ID':'debian'}), patch('decoder.shutil.which', return_value=None):
            self.assertFalse(decoder.apt_supported())

    @patch('decoder.os.geteuid', return_value=0)
    @patch('decoder.subprocess.run')
    def test_no_privileged_build(self, run, _uid):
        with self.assertRaises(RuntimeError):
            decoder.build_decoder(self.root, True)
        run.assert_not_called()

    @patch('decoder.os_release', return_value={'ID': 'ubuntu'})
    @patch('decoder.platform.machine', return_value='x86_64')
    @patch('decoder.os.geteuid', return_value=1000)
    @patch('decoder.shutil.which', return_value='/usr/bin/tool')
    def test_atomic_build_and_pin(self, *_):
        log = []
        rev = 'a'*40

        def fake(argv, **opts):
            log.append(list(argv))
            if argv[0] == 'make':
                (Path(opts['cwd'])/'readsb').write_text('new')
            return subprocess.CompletedProcess(argv, 0, stdout=rev)

        target = self.root/'bin/readsb'
        target.parent.mkdir()
        target.write_text('old')
        pin = self.root/'pins.sh'
        with patch('decoder.PINS', pin), patch('decoder.subprocess.run', side_effect=fake):
            pin.write_text('readsb_commit='+'b'*40)
            with self.assertRaises(RuntimeError):
                decoder.build_decoder(self.root)
            self.assertEqual(target.read_text(), 'old')
            self.assertFalse(any(c[0] in ('make', 'sudo') for c in log))
            pin.write_text('readsb_commit='+rev)
            self.assertEqual(decoder.build_decoder(self.root), target)
            self.assertEqual(target.read_text(), 'new')
            self.assertFalse(any(c[0] == 'sudo' for c in log))
            log.clear()
            decoder.build_decoder(self.root, install_deps=True)
            self.assertEqual([x[:3] for x in log if x[0]=='sudo'],
                             [['sudo','apt-get','update'], ['sudo','apt-get','install']])


if __name__ == '__main__':
    unittest.main()
