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
from verify import await_ready, get, halt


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
                with subprocess.Popen(args + ['prepare', '--port', '0'], env=env, text=True,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
                    try:
                        proc.stdin.write('40\n-105\n5000\n20\n1\n\n\nHill-7\n1\n')
                        proc.stdin.close()
                        await_ready(proc, (base/'runtime').exists, 18)
                        url = json.loads((base/'runtime').read_text())['url']
                        doc = json.loads(get(url, '/beta4/status.json'))
                        self.assertEqual(doc['mode'], 'waiting')
                        self.assertFalse(doc['processes'] or doc['sharing'] or doc['reception']['verified'])
                        self.assertEqual(json.loads(get(url, '/tar1090/data/aircraft.json'))['aircraft'], [])
                        html = get(url, '/dashboard/')
                        self.assertIn(b'Stop dashboard', html)
                        self.assertNotIn(b'Stop test', html)
                        get(url, '/tar1090/db/A.js', 404)
                        get(url, '/beta4/stop', 403, 'POST')
                        self.assertIn('Waiting for receiver', run(args + ['prepare']))
                        get(url, '/beta4/stop', 204, 'POST', Origin=url.removesuffix('/dashboard/'),
                            **{'X-ADSB-Lab':'stop'})
                        self.assertEqual(proc.wait(8), 0)
                        out = proc.stdout.read()
                    finally:
                        halt(proc)
                self.assertIn('Waiting for receiver', out)
                station = json.loads((base/'station.json').read_text())
                self.assertEqual(station['lon'],-105)
                self.assertEqual(station['tz'],env['ADSB_WINDOWS_TZ'])
                self.assertIn('7  Other',out)
                self.assertFalse((base / 'runtime').exists())
                self.assertFalse((base / 'share-enabled').exists())
                self.assertFalse((base / 'data').exists())
                (base / 'station.json').unlink()

    def test_old_sharing_cannot_enable_public_listing(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(receiver, 'BASE', Path(tmp)), \
                patch.object(receiver, 'SITE', Path(tmp)/'station.json'):
            receiver.SITE.touch()
            for name in ('share-enabled','configured'):
                (Path(tmp)/name).touch()
            self.assertFalse(receiver.sharing('rtl'))
            receiver.consent(True, 'Hill-7')
            self.assertFalse(receiver.sharing('rtl'))
            self.assertFalse((Path(tmp)/'share-full-v2').exists())
            receiver.consent(True, 'Hill-7', listed=True)
            self.assertTrue(receiver.sharing('rtl'))
            for mode in ('existing','waiting','demo','stress'):
                self.assertFalse(receiver.sharing(mode))
            with patch('community._request', return_value=(None,0)):
                receiver.consent(False)
            self.assertFalse(receiver.sharing('rtl'))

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
