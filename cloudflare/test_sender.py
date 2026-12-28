"""Offline sender tests. Exercise the HTTP client with an in-memory socket."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import sender
else:
    import sender


HOST = 'test-service.account-1.workers.dev'
URL = 'https://' + HOST
TOKEN = 'ab' * 32


class SenderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = Path(folder.name) / 'receiver.json'
        self.source = Path(folder.name) / 'aircraft.json'
        self.settings = {'url': URL, 'token': TOKEN}
        self.write_config()

    def write_config(self, **updates):
        self.config.write_text(json.dumps({**self.settings, **updates}), encoding='utf-8-sig')

    def test_config(self):
        config = sender.load_config(self.config)
        self.assertEqual(config.host, HOST)
        self.assertIsNone(config.aircraft_path)
        self.assertNotIn(TOKEN, repr(config))
        self.write_config(aircraft_path=str(self.source), url=URL + '/')
        self.assertEqual(sender.load_config(self.config).aircraft_path, str(self.source))

    def test_reject_invalid_origins(self):
        for url in (None, 'http://' + HOST, 'https://workers.dev', 'https://one.workers.dev',
                    'https://a.b.c.workers.dev', 'https://user@' + HOST, URL + '@example.org',
                    URL + '.example.org', URL + ':443', URL + '/api/pulse', URL + '?x', URL + '#x',
                    URL + '\n', 'https://-bad.a.workers.dev', 'https://' + 'a'*64 + '.a.workers.dev'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.write_config(url=url)
                sender.load_config(self.config)

    def test_bad_settings(self):
        for update in ({'token': None}, {'token': TOKEN.upper()}, {'token': TOKEN[:-1]},
                       {'token': 'g' * 64}, {'token': TOKEN + '\n'}, {'name': 'North'},
                       {'aircraft_path': ''}, {'aircraft_path': 7}):
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.write_config(**update)
                sender.load_config(self.config)

    def test_bad_config_never_echoed(self):
        self.config.write_text(TOKEN, encoding='utf-8')
        output = io.StringIO()
        with redirect_stderr(output), self.assertRaises(SystemExit) as error:
            sender.main(['--config', str(self.config), '--once'])
        self.assertEqual(error.exception.code, 2)
        self.assertNotIn(TOKEN, output.getvalue())

    def test_decoder_health(self):
        self.assertEqual(sender.decoder(None, 100), (None, None))
        self.assertEqual(sender.decoder(self.source, 100), (False, None))
        for data in ('{', 'null', '{"now":100}', '{"now":true,"aircraft":[]}',
                     '{"now":84,"aircraft":[]}', '{"now":106,"aircraft":[]}'):
            self.source.write_text(data)
            self.assertEqual(sender.decoder(self.source, 100), (False, None))
        self.source.write_text('{"now":100,"aircraft":[]}')
        self.assertEqual(sender.decoder(self.source, 100), (True, 0))
        with patch.object(sender, 'MAX_BYTES', 5):
            self.assertEqual(sender.decoder(self.source, 100), (False, None))

    @unittest.skipUnless(hasattr(os, 'O_NOFOLLOW'), 'Requires O_NOFOLLOW')
    def test_decoder_rejects_link(self):
        link = self.source.with_suffix('.link')
        self.source.write_text('{"now":100,"aircraft":[]}')
        link.symlink_to(self.source)
        self.assertEqual(sender.decoder(link, 100), (False, None))

    def exercise(self, replies, once=False, durations=None):
        # The real http.client writes HTTP/1.1 requests to this fake TLS socket.
        # Advance a fake clock by one second per handshake and 125 ms per POST.
        self.requests, self.hosts, self.waits, self.starts = [], [], [], []
        self.clock = 0
        statuses = iter(replies)
        test = self

        class BrokenStream(io.BytesIO):
            def __init__(self, failure):
                super().__init__()
                self.failure = failure

            def readline(self, *args):
                raise self.failure

        class Socket:
            data = b''

            def sendall(self, data):
                self.data += data

            def makefile(self, mode):
                test.requests.append(self.data)
                self.data = b''
                test.starts.append(test.clock)
                test.clock += durations[len(test.starts)-1] if durations else .125
                status = next(statuses)
                if isinstance(status, Exception):
                    return BrokenStream(status)
                headers = ''
                if isinstance(status, tuple):
                    status, interval = status
                    headers = f'X-ADSB-Interval: {interval}\r\n'
                return io.BytesIO((f'HTTP/1.1 {status} {TOKEN}\r\n'
                                   f'{headers}'
                                   'Location: https://example.org/\r\n\r\n').encode())

            def close(self):
                pass

        def connect(connection):
            self.hosts.append((connection.host, connection.port))
            self.clock += 1
            connection.sock = Socket()

        class Stop:
            def wait(self, delay):
                test.waits.append(delay)
                test.clock += delay

            def is_set(self):
                return len(test.waits) >= len(replies)

        log = io.StringIO()
        with patch.object(sender.http.client.HTTPSConnection, 'connect', connect), \
                patch.object(sender.time, 'monotonic', lambda: self.clock), \
                patch.object(sender.time, 'time', lambda: 100), \
                patch.object(sender.signal, 'signal'), redirect_stdout(log), redirect_stderr(log):
            if once:
                result = sender.main(['--config', str(self.config), '--once'])
            else:
                result = sender.run(sender.load_config(self.config), Stop())
        self.assertNotIn(TOKEN, log.getvalue())
        return result

    def test_payload_cadence_and_connection_reuse(self):
        self.write_config(aircraft_path=str(self.source))
        rows = [{'hex': 'ab1234', 'seen': 50, 'lat': 50, 'flight': 'EXAMPLE'},
                {'hex': 'AB1234', 'seen': 2}, {'hex': '~cdef00', 'seen': 5.5},
                {'hex': '12ffff', 'seen': 50.1}, {'hex': 'bad', 'seen': 0},
                {'hex': 'aa0000', 'seen': True}, {'hex': '123456', 'seen': -1}, None]
        self.source.write_text(json.dumps({'now': 90, 'aircraft': rows}))
        self.assertEqual(self.exercise([204, 204]), 0)
        self.assertEqual(self.hosts, [(HOST, 443)])
        self.assertEqual(self.waits, [4.875, 4.875])
        for raw, rtt in zip(self.requests, (None, 125)):
            headers, body = raw.split(b'\r\n\r\n')
            lines = headers.decode().split('\r\n')
            self.assertEqual(lines[0], 'POST /api/pulse HTTP/1.1')
            self.assertIn('Authorization: Bearer ' + TOKEN, lines)
            self.assertIn('Content-Type: application/json', lines)
            self.assertIn('X-ADSB-Adaptive: 1', lines)
            self.assertEqual(json.loads(body), dict(rtt_ms=rtt, healthy=True, aircraft=2))

    def test_adaptive_cadence_no_extra_requests(self):
        self.assertEqual(self.exercise([(204, n) for n in (1, 2, 3, 4, 120, 1)]), 0)
        self.assertEqual(self.hosts, [(HOST, 443)])
        self.assertEqual(self.starts, [1, 2, 4, 7, 11, 131])
        self.assertEqual(self.waits, [.875, 1.875, 2.875, 3.875, 119.875, .875])

    def test_slow_reply_does_not_replay_missed_periods(self):
        self.assertEqual(self.exercise([(204, 1)] * 4, durations=[.125, 3.5, .25, .125]), 0)
        self.assertEqual(self.starts, [1, 2, 5.5, 6.5])
        self.assertEqual(json.loads(self.requests[2].split(b'\r\n\r\n')[1])['rtt_ms'], 3500)

    def test_invalid_interval_falls_back(self):
        replies = [(204, x) for x in ('', 0, -2, '1.5', '1, 2', 121, '1e2', '9'*5000)]
        self.assertEqual(self.exercise(replies), 0)
        self.assertEqual(self.waits, [4.875] * len(replies))

    def test_overload_does_not_shorten_long_promised_interval(self):
        self.assertEqual(self.exercise([(204, 120), 429, 503, (204, 1), TimeoutError(TOKEN)]), 0)
        self.assertEqual(self.waits, [119.875, 120, 120, .875, 5])

    def test_once_without_decoder(self):
        self.assertEqual(self.exercise([204], once=True), 0)
        self.assertEqual(len(self.requests), 1)
        body = json.loads(self.requests[0].split(b'\r\n\r\n')[1])
        self.assertEqual(body, dict(rtt_ms=None, healthy=None, aircraft=None))

    def test_once_fails_closed(self):
        for status in (200, 301, 307, 308, 401, 403, 500, OSError(TOKEN)):
            with self.subTest(status=status):
                self.assertEqual(self.exercise([status], once=True), 1)
                self.assertEqual(self.hosts, [(HOST, 443)])
                self.assertEqual(len(self.requests), 1)

    def test_retry_backoff_and_reset(self):
        self.assertEqual(self.exercise([503] * 6 + [204, TimeoutError(TOKEN), 204]), 0)
        self.assertEqual(self.waits, [5, 10, 20, 40, 60, 60, 4.875, 5, 4.875])
        self.assertEqual(len(self.hosts), 8)
        self.assertIsNone(json.loads(self.requests[-1].split(b'\r\n\r\n')[1])['rtt_ms'])


if __name__ == '__main__':
    unittest.main()
