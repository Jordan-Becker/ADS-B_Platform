"""Synthetic frame and mocked connection checks. No network or actual service changes."""
import hashlib
import http.client
import os
from pathlib import Path
import runpy
import ssl
import struct
import sys
import tempfile
import unittest
from unittest.mock import call, patch

IMAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(IMAGE))
import contribute as sender

ID = bytes.fromhex('8D4840D6202CC371C32CE0576098')
OTHER = bytes.fromhex('8D40621D58C382D690C8AC2863A7')
STAMP = 1797000000123456
MLAT = bytes.fromhex('ff004d4c4154')


def beast(frame, ticks=b'\x1aABCDE', signal=b'\x1a'):
    return b'\x1a3' + (ticks + signal + frame).replace(b'\x1a', b'\x1a\x1a')


def synthetic(first, addr=0x4840D6, payload=OTHER[4:11]):
    prefix = bytes([first]) + addr.to_bytes(3, 'big') + payload
    check = 0
    for b in prefix:
        check ^= b << 16
        for _ in range(8):
            check = ((check << 1) ^ (0xfff409 if check & 0x800000 else 0)) & 0xffffff
    return prefix + check.to_bytes(3, 'big')


class Sampling(unittest.TestCase):
    def test_filter_and_privacy(self):
        bad = ID[:-1] + bytes([ID[-1] ^ 1])
        stream = (beast(ID) + beast(ID, MLAT) + beast(bad) + beast(synthetic(0x92)) +
                  beast(synthetic(0x95)) + beast(synthetic(0x79)) + beast(OTHER))
        for fragment in [1, 7, 24, len(stream)]:
            s = sender.Sampler()
            for pos in range(0, len(stream), fragment):
                s.read(stream[pos:pos+fragment], STAMP)
            self.assertEqual(s.take(), struct.pack('>Q14sQ14s', STAMP, OTHER, STAMP, ID))
            self.assertEqual(s.take(), b'')

    def test_last_per_type(self):
        s = sender.Sampler()
        current = synthetic(0x8d)
        non_icao = synthetic(0x91)
        s.read(beast(ID)+beast(current), STAMP)
        s.read(beast(ID), STAMP+1)
        s.read(beast(current), STAMP+2)
        s.read(beast(non_icao), STAMP+3)
        s.read(beast(synthetic(0x90)), STAMP+4)
        self.assertEqual(list(sender.RECORD.iter_unpack(s.take())), [
            (STAMP+1, ID), (STAMP+3, non_icao), (STAMP+4, synthetic(0x90))])

    def test_busy_window(self):
        s = sender.Sampler()
        for a in range(1,sender.LIMIT+60):
            s.read(beast(synthetic(0x8D,a)) + beast(synthetic(0x8D,a,ID[4:11])), STAMP)
        self.assertEqual(len(s.planes), sender.LIMIT)
        data = s.take()
        self.assertEqual(len(data), 1024*22)
        self.assertEqual(len({v[1:4] for _,v in sender.RECORD.iter_unpack(data)}), 1024)


class Outbound(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.config = Path(root.name)
        self.flag = self.config / 'share-enabled'
        self.site = self.config / 'configured'
        self.site.touch()
        self.flag.touch()
        self.body = struct.pack('>Q14s', STAMP, ID)
        self.enterContext(patch.object(sender, 'CONFIG', self.config))
        self.enterContext(patch.dict(os.environ, CREDENTIALS_DIRECTORY=str(self.config)))
        self.enterContext(patch.object(sender, 'HOST', 'relay.example.com'))
        self.enterContext(patch.object(sender, 'CERTIFICATE', 'fixture-pem'))
        self.connection = self.enterContext(patch.object(sender, 'RelayConnection'))
        self.response = self.connection.return_value.getresponse.return_value.__enter__.return_value

    def test_disabled_no_network(self):
        for missing in [self.flag, self.site]:
            missing.unlink()
            with patch.object(sender.socket, 'create_connection') as connect:
                sender.main()
                connect.assert_not_called()
            self.assertFalse(sender.submit(self.body))
            missing.touch()
        with patch.object(sender,'HOST','relay.invalid'):
            self.assertFalse(sender.submit(self.body))
        self.assertFalse(sender.submit(b''))
        self.connection.assert_not_called()

    def test_withdrawal_during_connect(self):
        self.connection.return_value.connect.side_effect = self.flag.unlink
        self.assertFalse(sender.submit(self.body))
        self.connection.return_value.request.assert_not_called()

    def test_https_direct(self):
        self.response.status = 200
        self.response.read.return_value = b'09ad' * 16
        self.assertTrue(sender.submit(self.body))
        args, opts = self.connection.call_args
        self.assertEqual(args, ('relay.example.com','fixture-pem'))
        self.assertEqual(opts['timeout'],6)
        headers = {'Content-Type': 'application/octet-stream'}
        self.assertEqual(self.connection.return_value.request.call_args_list, [
            call('POST', '/v1/ticket', hashlib.sha256(self.body).digest(), headers),
            call('POST', '/v1/submit', self.body, {**headers, 'X-Upload-Ticket': '09ad' * 16})])
        self.response.read.assert_called_once_with(65)
        self.connection.return_value.close.assert_called_once()

    def test_ticket_failure(self):
        for ticket in (b'a'*63, b'a'*65, b'?'*64, b'0'*63+b'\n', b'A'*64):
            self.response.status = 200
            self.response.read.return_value = ticket
            self.assertFalse(sender.submit(self.body))
        self.assertTrue(all(c.args[1] == '/v1/ticket' for c in self.connection.return_value.request.call_args_list))

    def test_named_sender_and_legacy_flags(self):
        self.response.status = 200
        self.response.read.return_value = b'09ad' * 16
        conn = self.connection.return_value
        self.flag.write_text('1\n')
        self.assertTrue(sender.submit(self.body))
        self.assertNotIn('X-Airspace-Username', conn.request.call_args.args[3])
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, CREDENTIALS_DIRECTORY=d):
            flag = Path(d)/'share-enabled'
            self.assertFalse(sender.submit(self.body))
            for bad in (b'user\r\nExtra', b'!', b'e'*25, b'bad name', b'\xff00'):
                flag.write_bytes(bad)
                self.assertFalse(sender.submit(self.body))
            self.assertEqual(conn.request.call_count, 2)
            flag.write_text('9Upper-a_'+'X'*15+'\n')
            for _ in range(2):
                self.assertTrue(sender.submit(self.body))
            self.assertRegex(sender.SESSION, '^[0-9a-f]{16}$')
            for request in conn.request.call_args_list[2:]:
                self.assertEqual(request.args[3]['X-Airspace-Username'], '9Upper-a_'+'X'*15)
                self.assertEqual(request.args[3]['X-Airspace-Session'], sender.SESSION)
            self.assertEqual(conn.request.call_args.args[2], self.body)
            self.flag.unlink()
            self.assertFalse(sender.submit(self.body))

    def test_withdrawal_after_ticket(self):
        self.response.status = 200
        self.response.read.side_effect = lambda n: self.flag.unlink() or b'2'*64
        self.assertFalse(sender.submit(self.body))
        self.assertEqual(self.connection.return_value.request.call_count, 1)

    def test_no_redirect_or_queue(self):
        self.response.status = 307
        uploads = sender.Uploader()
        with patch('builtins.print'):
            uploads.offer(self.body)
            uploads.worker.join(3)
        self.assertFalse(uploads.worker.is_alive())
        self.assertGreater(uploads.skip_until, sender.time.monotonic())
        uploads.offer(self.body)
        self.assertEqual(self.connection.call_count, 1)

    def test_management(self):
        command = runpy.run_path(str(IMAGE / 'adsb-sharing'))['main']
        with patch.dict(command.__globals__, CONFIG=self.config), patch('os.geteuid', return_value=0), \
                patch('os.sync'), patch('subprocess.run') as run, patch('builtins.print'), \
                patch.object(sys.stdin, 'isatty', return_value=True), patch.object(sys, 'path', list(sys.path)):
            run.return_value.returncode = 0
            command('off')
            self.assertFalse(sender.enabled())
            run.assert_called_with(['/usr/bin/systemctl', 'stop', 'adsb-contribute.service'])
            with patch('builtins.input', return_value=''):
                command('on')
            self.assertFalse(sender.enabled())
            with patch('builtins.input', side_effect=['Sky-7','']):
                command('on')
            self.assertFalse(sender.enabled())
            with patch('builtins.input', side_effect=['Sky-7','SHARE']):
                command('on')
            self.assertTrue(sender.enabled())
            self.assertEqual(sender.username_at(self.config),'Sky-7')
            self.assertEqual(self.flag.stat().st_mode & 0o777, 0o600)
            command('status')
            command('off')
            self.assertFalse(sender.enabled())


if __name__ == '__main__':
    unittest.main()
