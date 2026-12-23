"""USB sharing tests with synthetic Beast input and a mock relay. No sockets."""
import hashlib
import json
from pathlib import Path
import socket
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sender

STAMP = 1_797_000_000_123_456
ID = bytes.fromhex('8d4840d6202cc371c32ce0576098')
POSITION = bytes.fromhex('8d40621d58c382d690c8ac2863a7')
CF0 = bytes.fromhex('9040621d58c382d690c8ac556f52')
CF1 = bytes.fromhex('9140621d58c382d690c8ac0d1e2a')
BODY = struct.pack('>QB14s', STAMP, 26, ID)


def beast(frame, signal=26, counter=b'\x1aABCDE'):
    return b'\x1a3' + (counter + bytes([signal]) + frame).replace(b'\x1a', b'\x1a\x1a')


class Sharing(unittest.TestCase):
    def replace(self, obj, key, *args, **kwargs):
        change = patch.object(obj, key, *args, **kwargs)
        self.addCleanup(change.stop)
        return change.start()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        self.flags = [base / name for name in ('configured', 'share-enabled', 'share-full-v2')]
        for flag in self.flags:
            flag.touch()
        self.replace(sender, 'BASE', base)
        self.replace(sender, 'HOST', 'relay.example.com')
        self.replace(sender, 'CERTIFICATE', 'fixture')
        self.connect = self.replace(socket, 'create_connection', side_effect=AssertionError)
        self.relay = self.replace(sender, 'RelayConnection')
        self.conn = self.relay.return_value
        self.reply = self.conn.getresponse.return_value.__enter__.return_value
        self.reply.status = 200
        self.reply.read.return_value = b'09af' * 16
        self.clock = self.replace(sender, 'time')
        self.clock.monotonic.return_value = 10
        self.clock.time_ns.return_value = STAMP * 1000 + 999

    def capture(self, chunks):
        source, uploads = Mock(), Mock()
        source.recv.side_effect = chunks
        sender.capture(source, uploads)
        return [args.args[0] for args in uploads.offer.call_args_list]

    def test_full_stream_exact_payload_even_for_repeated_messages(self):
        frames = (ID, ID, POSITION, CF0, CF1)
        data = b''.join(beast(frames[i % 5], i % 256) for i in range(12_000))
        packets = self.capture([data[i:i+32767] for i in range(0, len(data), 32767)] + [b''])
        self.assertEqual([len(b) for b in packets], [4096 * 23, 4096 * 23, 3808 * 23])
        self.assertEqual(b''.join(packets), b''.join(
            struct.pack('>QB14s', STAMP, i % 256, frames[i % 5]) for i in range(12_000)))

    def test_drop_bad_crc_mlat_tisb_adsr_non_adsb_and_incomplete(self):
        data = (beast(ID, counter=bytes.fromhex('ff004d4c4154')) +
                beast(ID[:-1] + b'\x99') + beast(bytes.fromhex('9240621d58c382d690c8ace58da2')) +
                beast(bytes.fromhex('9640621d58c382d690c8ac7bbc4b')) +
                beast(bytes.fromhex('7940621d58c382d690c8ac1a9190')) +
                b'\x1a2short' + beast(ID) + beast(POSITION)[:-1])
        self.assertEqual(self.capture([bytes([v]) for v in data] + [b'']), [BODY])

    def test_idle_flush_and_stamp_of_completing_read(self):
        def reads():
            yield beast(ID)[:-1]
            self.clock.time_ns.return_value += 1000
            yield beast(ID)[-1:]
            self.clock.monotonic.return_value += 3
            yield socket.timeout()
            yield beast(CF0)
            yield b''
        self.assertEqual(self.capture(reads()), [
            struct.pack('>QB14s', STAMP+1, 26, ID), struct.pack('>QB14s', STAMP+1, 26, CF0)])

    def test_old_consent_missing_or_linked_markers_disable_all_connections(self):
        for flag in self.flags:
            flag.unlink()
            sender.main(30005)
            self.assertFalse(sender.submit(BODY))
            flag.symlink_to(self.flags[(self.flags.index(flag)+1) % 3])
            self.assertFalse(sender.submit(BODY))
            flag.unlink()
            flag.hardlink_to(self.flags[(self.flags.index(flag)+1) % 3])
            self.assertFalse(sender.submit(BODY))
            flag.unlink()
            flag.touch()
        self.assertFalse(sender.submit(b''))
        self.assertFalse(sender.submit(BODY * 4097))
        self.assertFalse(sender.submit(BODY[:-1]))
        self.connect.assert_not_called()
        self.relay.assert_not_called()

    def test_ticket_and_submission_on_pinned_connection(self):
        self.conn.sock = None
        self.assertTrue(sender.submit(BODY))
        self.relay.assert_called_once_with('relay.example.com', 'fixture', timeout=6)
        self.assertEqual(self.conn.connect.call_count, 2)
        headers = {'Content-Type': 'application/octet-stream'}
        self.assertEqual(self.conn.request.call_args_list, [
            call('POST', '/v2/ticket', hashlib.sha256(BODY).digest(), headers),
            call('POST', '/v2/submit', BODY, {**headers, 'X-Upload-Ticket': '09af' * 16})])
        self.reply.read.assert_called_once_with(65)
        self.conn.close.assert_called_once()

    def test_no_fallback_redirect_or_invalid_ticket(self):
        for status, token in [(404, b''), (307, b''), (200, b'A'*64), (200, b'1'*65)]:
            self.reply.status, self.reply.read.return_value = status, token
            self.assertFalse(sender.submit(BODY))
        self.assertEqual([a.args[1] for a in self.conn.request.call_args_list], ['/v2/ticket'] * 4)

    def test_name_and_session_are_on_both_requests_without_changing_the_body(self):
        approved = {'username': 'Hill_7-ABC'}
        self.flags[-1].write_text(json.dumps(approved))
        (sender.BASE/'sharing-choice.json').write_text(json.dumps({'yes': True, 'username': 'Pending'}))
        self.assertRegex(sender.SESSION, r'^[a-f0-9]{16}$')
        for _ in range(2):
            self.assertTrue(sender.submit(BODY))
            request, upload = self.conn.request.call_args_list[-2:]
            self.assertEqual(request.args[2], hashlib.sha256(BODY).digest())
            self.assertEqual(upload.args[2], BODY)
            for headers in (request.args[3], upload.args[3]):
                self.assertEqual(headers['X-Airspace-Session'], sender.SESSION)
                self.assertEqual(headers['X-Airspace-Username'], approved['username'])

    def test_bad_label_cannot_open_a_connection_or_inject_headers(self):
        for name in [None, False, '-aB', 'A'*25, 'bad\r\nHeader', 'βeta', '']:
            self.flags[-1].write_text(json.dumps({'username': name}))
            self.assertFalse(sender.submit(BODY))
        self.relay.assert_not_called()

    def test_legacy_marker_stays_unlabeled_even_with_a_pending_name(self):
        self.flags[-1].write_text('{}')
        (sender.BASE/'sharing-choice.json').write_text(json.dumps({'yes': True, 'username': 'Pending'}))
        self.assertTrue(sender.submit(BODY))
        for request in self.conn.request.call_args_list:
            self.assertNotIn('X-Airspace-Username', request.args[3])
            self.assertNotIn('X-Airspace-Session', request.args[3])

    def test_name_change_after_ticket_aborts_upload(self):
        self.flags[-1].write_text(json.dumps({'username': 'First'}))
        def rename(limit):
            self.flags[-1].write_text(json.dumps({'username': 'Second'}))
            return b'aa' * 32
        self.reply.read.side_effect = rename
        self.assertFalse(sender.submit(BODY))
        self.assertEqual(self.conn.request.call_count, 1)

    def test_withdraw_consent_after_connect_and_after_ticket(self):
        flag = self.flags[-1]
        self.conn.connect.side_effect = flag.unlink
        self.assertFalse(sender.submit(BODY))
        self.conn.request.assert_not_called()
        flag.touch()
        self.conn.connect.side_effect = None
        self.reply.read.side_effect = lambda _: flag.unlink() or b'a' * 64
        self.assertFalse(sender.submit(BODY))
        self.assertEqual(self.conn.request.call_count, 1)

    def test_expired_during_reconnect(self):
        self.conn.sock = None
        def reconnect():
            if self.conn.connect.call_count == 2:
                self.clock.monotonic.return_value += 10
        self.conn.connect.side_effect = reconnect
        self.assertFalse(sender.submit(BODY, deadline=19))
        self.assertEqual(self.conn.request.call_count, 1)

    def test_resume_does_not_upload_stale_data(self):
        self.clock.time_ns.return_value += 60_000_000_000
        self.assertFalse(sender.submit(BODY, deadline=19))
        self.relay.assert_not_called()

    @patch('builtins.print')
    def test_slow_relay_bounds_queue_and_discards_expired_batches(self, log):
        busy, release, resumed = threading.Event(), threading.Event(), threading.Event()
        sent = []
        def send(body, deadline):
            sent.append(body)
            if len(sent) == 1:
                busy.set()
                release.wait(3)
            else:
                resumed.set()
            return True
        self.replace(sender, 'submit', send)
        uploads = sender.Uploader()
        try:
            uploads.offer(BODY)
            self.assertTrue(busy.wait(2))
            for _ in range(12):
                uploads.offer(BODY)
            self.assertEqual(len(uploads.pending), 4)
            self.assertEqual(uploads.dropped, 8)
            self.clock.monotonic.return_value += 10
            uploads.offer(BODY * 2)
            release.set()
            self.assertTrue(resumed.wait(2))
            self.assertEqual(sent, [BODY, BODY * 2])
            log.assert_called_once()
            self.assertIn('12 messages', log.call_args.args[0])
        finally:
            release.set()
            uploads.close()
            uploads.worker.join(3)
        self.assertFalse(uploads.worker.is_alive())

    @patch('builtins.print')
    def test_offline_backoff_and_recovery_never_retry(self, log):
        failed, restored = threading.Event(), threading.Event()
        def announce(line):
            if 'failed' in line:
                failed.set()
            if 'restored' in line:
                restored.set()
        log.side_effect = announce
        send = self.replace(sender, 'submit', side_effect=[OSError(), False, True])
        uploads = sender.Uploader()
        try:
            for count, delay in [(1, 6), (2, 12)]:
                uploads.offer(BODY * count)
                self.assertTrue(failed.wait(2))
                failed.clear()
                self.assertEqual(uploads.skip_until, self.clock.monotonic() + delay)
                uploads.offer(BODY * 4)
                self.clock.monotonic.return_value += delay
            uploads.offer(BODY * 3)
            self.assertTrue(restored.wait(2))
            self.assertEqual([c.args[0] for c in send.call_args_list], [BODY, BODY*2, BODY*3])
        finally:
            uploads.close()
            uploads.worker.join(3)


if __name__ == '__main__':
    unittest.main()
