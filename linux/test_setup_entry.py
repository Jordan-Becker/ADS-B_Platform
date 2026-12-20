"""Exercise the bootstrap commands with interactive input and a clean Linux home."""
from pathlib import Path
import os
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import package
import receiver


class TestStart(unittest.TestCase):
    @unittest.skipIf(os.geteuid() == 0, 'regular Linux user required for installation')
    def test_ready_for_later(self):
        with tempfile.TemporaryDirectory(prefix='New User (1) ') as tmp:
            work = Path(tmp)
            env = dict(HOME=tmp, PATH='/usr/bin:/bin', LANG='C.UTF-8')
            package.package(work)
            cmd = work / 'ADS-B-Beta4.cmd'
            setup = (HERE / 'windows_setup.ps1').read_text()
            source = HERE / 'install.py'
            prog = work / 'ADS-B-Beta4.py'
            base = work / '.local/share/adsb-platform-beta4'
            installed = base / 'current/linux/adsb-beta4'
            def run(args, answers='q\n'):
                return subprocess.run(args, env=env, text=True, input=answers, timeout=18,
                                      check=True, stdout=subprocess.PIPE).stdout
            py = [sys.executable,'-I','-B','-u']
            for script in (prog, source, installed):
                out = run(py + [script] if script != installed else [script])
                self.assertIn('Linux receiver setup',out)
                self.assertFalse((base / 'station.json').exists())
            env['ADSB_WINDOWS_TZ'] = 'America/Indiana/Indianapolis'
            for file, body in ((source, setup), (cmd, cmd.read_text('ascii'))):
                env['ADSB_SETUP_FILE'] = str(file)
                command = body.split('    $entry = "',1)[1].split('"',1)[0]
                args = py + ['-c',command,'wizard','--source']
                self.assertIn('Linux receiver setup',run(args + ['2']))
                self.assertFalse((base / 'station.json').exists())
                out = run(args + ['prepare'], '40\n-105\n5000\n20\n\n\n1\n')
                self.assertIn('Preparation complete', out)
                station = json.loads((base/'station.json').read_text())
                self.assertEqual(station['lon'],-105)
                self.assertEqual(station['tz'],env['ADSB_WINDOWS_TZ'])
                self.assertIn('Browse world cities',out)
                self.assertFalse((base / 'runtime').exists())
                self.assertFalse((base / 'share-enabled').exists())
                self.assertFalse((base / 'data').exists())
                (base / 'station.json').unlink()

    @patch.object(receiver.subprocess, 'Popen')
    def test_local_urls_only(self, start):
        with patch.dict(os.environ, {'DISPLAY': ':0'}, clear=True), patch.object(receiver.shutil, 'which',return_value='/usr/bin/xdg-open'):
            for url in ('http://example.com/', 'file:///tmp/untrusted', 'http://127.0.0.1:23/dashboard/',
                        'http://127.0.0.1:8764/dashboard/?x=1'):
                self.assertFalse(receiver.open_dashboard(url))
            start.assert_not_called()
            url = 'http://127.0.0.1:8766/dashboard/'
            self.assertTrue(receiver.open_dashboard(url))
            self.assertEqual(start.call_args.args[0], ['/usr/bin/xdg-open',url])
