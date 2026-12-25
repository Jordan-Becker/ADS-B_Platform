"""Cloud sender protocol, privacy and failure tests. No SSH or network access."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('cloud_sender', Path(__file__).with_name('sender.py'))
sender = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sender)


class SenderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'aircraft.json'
        self.stop = threading.Event()

    def test_private_key_and_command(self):
        self.path.write_text('placeholder')
        self.path.chmod(0o600)
        for bad in ('127.0.0.1', 'localhost', '192.168.1.1', '10.0.0.1', '-o', '224.0.0.2'):
            with self.assertRaises(ValueError):
                sender.command(bad, self.path)
        with patch.object(sender.ipaddress.IPv4Address, 'is_global', True):
            cmd = sender.command('192.0.2.1', self.path)
            self.assertEqual(cmd[-3:], [str(self.path), 'ubuntu@192.0.2.1', 'adsb-pulse'])
            for option in ('StrictHostKeyChecking=yes', 'BatchMode=yes', 'ForwardAgent=no',
                           'ClearAllForwardings=yes', 'IdentityAgent=none', '/dev/null'):
                self.assertIn(option, cmd)
            self.path.chmod(0o640)
            with self.assertRaises(ValueError):
                sender.command('192.0.2.1', self.path)
            self.path.chmod(0o600)
            link = self.path.with_name('link')
            link.symlink_to(self.path)
            with self.assertRaises(ValueError):
                sender.command('192.0.2.1', link)

    def test_telemetry_allowlist_and_ages(self):
        now = int(time.time())
        doc = dict(now=now-5, private='REDACT', aircraft=[
            dict(hex='abc123', seen=54, lat=20, lon=30, flight='REDACT'),
            dict(hex='ABC123', seen=4), dict(hex='abc456', seen=56),
            dict(hex='abc457', seen=-1), dict(hex='abc458', seen=True),
            dict(hex='~abc123', seen=0), dict(hex='??', seen=0), None])
        self.path.write_text(json.dumps(doc))
        with patch.object(sender.time, 'time', return_value=now):
            self.assertEqual(sender.packet(self.path, 17),
                             b'{"rtt_ms":17,"healthy":true,"aircraft":2}\n')
            self.assertEqual(sender.packet(None, None),
                             b'{"rtt_ms":null,"healthy":null,"aircraft":null}\n')
        self.assertEqual(sender.decoder(self.path, now+20), (False, None))
        self.assertEqual(sender.decoder(self.path, now-20), (False, None))

    def test_malformed_or_missing_decoder(self):
        self.assertEqual(sender.decoder(self.path, 100), (False, None))
        for corrupt in ('', '[]', 'not json', '{"now":100,"aircraft":{}}',
                        '{"now":NaN,"aircraft":[]}', '{"now":false,"aircraft":[]}'):
            self.path.write_text(corrupt)
            self.assertEqual(sender.decoder(self.path, 100), (False, None))
        self.path.write_text('{"now":100,"aircraft":[]}')
        self.assertEqual(sender.decoder(self.path, 100), (True, 0))
        with patch.object(sender, 'MAX_BYTES', 8):
            self.assertEqual(sender.decoder(self.path, 100), (False, None))

    def test_once_accept_or_reject(self):
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            for answer, expected in [(b'OK\n', 0), (b'', 1), (b'NO\n', 1), (b'O', 1)]:
                cmd = [sys.executable, '-I', '-u', '-c',
                       f'import sys; sys.stdin.readline(); sys.stdout.buffer.write({answer!r})']
                self.assertEqual(sender.run(cmd, None, self.stop, once=True), expected)

    def test_session_reuses_process_and_replies_with_previous_rtt(self):
        # Interrupt a single fake SSH child after three complete round trips.
        program = """
import sys
with open(sys.argv[1], 'w') as output:
    for line in sys.stdin:
        output.write(line)
        output.flush()
        print('OK', flush=True)
"""
        cmd = [sys.executable, '-I', '-u', '-c', program, str(self.path)]
        counter = 0

        def stop_after_three(delay):
            nonlocal counter
            self.assertGreater(delay, 0)
            self.assertLessEqual(delay, 5)
            counter += 1
            if counter == 3:
                self.stop.set()
        with patch.object(self.stop, 'wait', side_effect=stop_after_three), redirect_stdout(StringIO()):
            sender.session(cmd, None, self.stop)
        messages = [json.loads(line) for line in self.path.read_text().splitlines()]
        self.assertEqual(len(messages), 3)
        self.assertIsNone(messages[0]['rtt_ms'])
        self.assertIsNone(messages[1]['rtt_ms'])
        self.assertIsInstance(messages[2]['rtt_ms'], int)

    def test_timeout_and_reap(self):
        child = subprocess.Popen([sys.executable, '-I', '-u', '-c',
                                  "import time; print('O', end=''); time.sleep(30)"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        with patch.object(sender.subprocess, 'Popen', return_value=child):
            with self.assertRaises(TimeoutError):
                sender.acknowledge(child.stdout.fileno(), self.stop, time.monotonic()+.1)
            self.stop.set()
            sender.session([], None, self.stop)
        self.assertIsNotNone(child.returncode)

    def test_retry_limit(self):
        delays = []

        def wait(delay):
            delays.append(delay)
            if len(delays) == 6:
                self.stop.set()
        with patch.object(sender, 'session', side_effect=OSError), redirect_stderr(StringIO()), \
                patch.object(self.stop, 'wait', side_effect=wait):
            sender.run([], None, self.stop)
        self.assertEqual(delays, [5, 10, 20, 40, 60, 60])


if __name__ == '__main__':
    unittest.main()
