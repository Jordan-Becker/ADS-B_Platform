"""Test feeder guidance, local services and the real loopback wire format."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import feeders


class FeederTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.path = self.base / feeders.PLAN

    def run_menu(self, *answers, setting=None, pi=False):
        def ask(_):
            return next(replies)
        replies = iter(answers)
        lines = []
        feeders.run(self.base, setting, ask=ask, say=lines.append, pi=pi)
        self.assertIsNone(next(replies, None))
        return '\n'.join(lines)

    def test_choice_is_local_reviewable_and_private(self):
        with patch('socket.create_connection') as tcp, patch('subprocess.run') as cmd:
            self.assertTrue(feeders.exercise())
            self.assertFalse(feeders.enabled(self.base))
            self.run_menu('1,2', '')
            self.assertFalse(self.path.exists())
            out = self.run_menu('1,private-key', '1 2,1', 'SAVE')
            self.assertNotIn('private-key', out)
            self.assertIn('127.0.0.1:30005', out)
            self.assertIn('MLAT', out)
            self.assertIn('automatically', out)
            self.assertTrue(feeders.enabled(self.base))
            self.assertEqual(json.loads(self.path.read_bytes()),
                             {'version': 1, 'providers': ['flightaware', 'fr24']})
            self.assertEqual(self.path.stat().st_mode & 0o077, 0)
            self.run_menu('4', 'cancel')
            self.assertEqual(feeders._read(self.base), ['flightaware', 'fr24'])
            self.run_menu('', setting='off')
            self.assertTrue(self.path.exists())
            self.run_menu('CLEAR', setting='off')
            self.assertFalse(self.path.exists())
            self.assertIn('No feeder plan', self.run_menu(setting='status'))
            tcp.assert_not_called()
            cmd.assert_not_called()

    def test_only_known_providers_and_complete_plans(self):
        for value in ('{}', 'not json', '{"providers":[1]}', '[]',
                      '{"version":1,"providers":["fr24","fr24"]}',
                      '{"version":1,"providers":["wrong"]}',
                      '{"version":1,"providers":["fr24"],"host":"bad"}'):
            self.path.write_text(value)
            with self.assertRaisesRegex(ValueError, 'Invalid feeder'):
                feeders.enabled(self.base)
        self.run_menu('CLEAR', setting='off')
        other = self.base / 'unrelated'
        other.write_text('untouched')
        self.path.symlink_to(other)
        with self.assertRaisesRegex(ValueError, 'linked'):
            self.run_menu('1', 'SAVE')
        self.run_menu('CLEAR', setting='off')
        self.assertEqual(other.read_text(), 'untouched')

    def test_port_conflict_is_reported(self):
        with socket.socket() as occupied:
            occupied.bind(('127.0.0.1', 0))
            occupied.listen()
            with patch.object(feeders, 'PORT', occupied.getsockname()[1]):
                with self.assertRaisesRegex(ValueError, 'unavailable'):
                    feeders.require_port()

    def test_beast_requires_a_complete_message(self):
        def check(data):
            with socket.socket() as server:
                server.bind(('127.0.0.1', 0))
                server.listen()
                server.settimeout(3)
                def serve():
                    conn, _ = server.accept()
                    with conn:
                        conn.sendall(data)
                thread = Thread(target=serve, daemon=True)
                thread.start()
                with patch.object(feeders, 'PORT', server.getsockname()[1]):
                    result = feeders._stream()
                thread.join(4)
                self.assertFalse(thread.is_alive())
                return result

        frame = b'\x1a3' + bytes(6) + b'\x1a\x1a\x8d' + bytes(13)
        self.assertIn('no complete', check(frame[:-1]))
        self.assertIn('no complete', check(b'non-Beast local service'))
        self.assertIn('no complete', check(frame[:2] + bytes.fromhex('ff004d4c4154') + frame[8:]))
        self.assertIn('frame observed', check(frame))

    def test_status_uses_local_service_metadata_without_log_output(self):
        out = self.run_menu('1 2 3 4 5 6', 'SAVE')
        for name, _, hint, url in feeders.GUIDES.values():
            self.assertIn(name, out)
            self.assertIn(hint, out)
            self.assertIn(url, out)
            self.assertTrue(url.startswith('https://'))
        before = self.path.read_bytes()
        rows = ('Id=airplanes-feed.service\nActiveState=active\nLoadState=loaded\nUser=private\n\n'
                'Id=fr24feed.service\nActiveState=inactive\nLoadState=not-found\n')
        with patch.object(feeders, '_stream', return_value='test source'), \
             patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0, rows)) as cmd:
            text = self.run_menu(setting='status')
            self.assertIn('airplanes-feed active', text)
            self.assertIn('fr24feed missing', text)
            self.assertIn('piaware unknown', text)
            self.assertNotIn('private', text)
            self.assertEqual(cmd.call_args.args[0][:2], ['systemctl', 'show'])
            cmd.side_effect = FileNotFoundError
            self.assertIn('airplanes-feed unknown', self.run_menu(setting='status'))
        self.assertEqual(self.path.read_bytes(), before)

    def test_pi_uses_initial_choices_until_overridden_and_does_not_run_sudo(self):
        conf = self.base / 'system'
        conf.mkdir()
        flag = conf / 'share-enabled'
        flag.touch()
        feeders.apply(conf, ['fr24', 'radarbox'])
        with patch.object(feeders, 'PI_CONFIG', conf), patch('subprocess.run') as cmd:
            out = self.run_menu('1,7', '', pi=True)
            self.assertIn('[x] Flightradar24', out)
            self.assertIn('[x] Community Sharing', out)
            self.assertFalse(self.path.exists())
            self.assertIn('sudo adsb-sharing off', self.run_menu('2', 'SAVE', pi=True))
            self.assertTrue(flag.exists())
            self.assertEqual(feeders._pi_selection(self.base), ('fr24', 'community'))
            self.run_menu('CLEAR', setting='off', pi=True)
            self.assertEqual(feeders._pi_selection(self.base), ('community',))
            self.assertEqual(feeders._read(conf), ['fr24', 'radarbox'])
            flag.unlink()
            self.assertIn('sudo adsb-sharing on', self.run_menu('7', 'SAVE', pi=True))
            self.assertFalse(flag.exists())
            cmd.assert_not_called()

    def test_pi_guide_uses_separate_private_plan(self):
        script = HERE / 'feeders.py'
        args = [sys.executable, '-I', '-B', script]
        env = dict(os.environ, HOME=str(self.base))
        if os.geteuid() == 0:
            self.skipTest('Pi guide runs as a regular user')
        text = subprocess.check_output(args, input=b'3,4\nSAVE\n', env=env).decode()
        self.assertIn('adsb-feeders status', text)
        self.assertNotIn('next live USB', text)
        plan = self.base / '.local/share/adsb-platform-feeders'
        self.assertEqual(feeders._read(plan), ['adsbx', 'radarbox'])
        subprocess.check_output(args + ['off'], input=b'CLEAR\n', env=env)
        self.assertFalse(feeders.enabled(plan))


if __name__ == '__main__':
    unittest.main()
