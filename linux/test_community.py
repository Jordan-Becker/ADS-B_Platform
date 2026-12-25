"""Exercise the opt-in v3 client. No network, hardware or saved station required."""
import copy
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import community as c


class Community(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.stop = threading.Event()
        self.addCleanup(self.stop.set)
        self.now = int(time.time())
        self.demo = c.scenario(self.now)
        self.doc = dict(now=self.now, aircraft=self.demo['receivers'][0]['rows'])
        (self.base / 'aircraft.json').write_text(json.dumps(self.doc))
        no_connections = patch.object(socket, 'create_connection', side_effect=AssertionError)
        self.addCleanup(no_connections.stop)
        self.connections = no_connections.start()
        fake = patch.object(c.relay_identity, 'RelayConnection')
        self.addCleanup(fake.stop)
        self.relay = fake.start()
        self.conn = self.relay.return_value
        self.reply = self.conn.getresponse.return_value.__enter__.return_value

    def client(self):
        self.assertTrue(c.configure(self.base, 'WingNorth'))
        return c._Client(self.base, self.base, self.stop, c._consent(self.base))

    def reply_for(self, client, include=False):
        roster = copy.deepcopy(self.demo['receivers'])
        roster[0]['id'] = client.own
        packet = dict(version=1, generated=self.now, self=client.own, monitor=self.demo['monitor'],
                      receivers=roster, hidden='private')
        if include:
            packet['selected'] = dict(version=1, id=roster[1]['id'], generated=self.now,
                                      aircraft=roster[1]['rows'], offline=False)
        for row in roster:
            row.pop('rows')
            row.pop('map_at')
        self.reply.status = 200
        self.reply.read.return_value = json.dumps(packet).encode()
        return packet

    def test_private_upload_preferences_never_enroll(self):
        for name in ('share-enabled', 'share-full-v2', 'configured', 'sharing-choice.json'):
            (self.base / name).write_text('{"yes":true,"username":"OldName"}')
        self.assertEqual(c.username(self.base), '')
        self.assertTrue(c.configure(self.base))
        get = c.start(self.base, 'rtl', self.base, self.stop)
        self.assertEqual(get()['state'], 'off')
        self.relay.assert_not_called()

    def test_demo_stress_existing_waiting_and_test_mode_always_local(self):
        self.client()
        with patch.object(threading.Thread, 'start', side_effect=AssertionError):
            for mode in ('waiting', 'demo', 'stress', 'existing'):
                self.assertEqual(c.start(self.base, mode, self.base, self.stop)()['state'], 'off')
            for mode in ('rtl', 'stress', 'demo', 'waiting'):
                doc = c.start(self.base, mode, self.base, self.stop, test=True)()
                self.assertEqual(doc['state'], 'test')
                self.assertEqual(len(doc['receivers']), 3)
        self.assertTrue(all(c.self_test().values()))
        self.relay.assert_not_called()
        self.connections.assert_not_called()

    def test_invalid_consent_fails_closed(self):
        self.client()
        marker = self.base / c.CONSENT
        self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
        marker.chmod(0o644)
        self.assertEqual(c.username(self.base), '')
        marker.chmod(0o600)
        backup = self.base / 'backup'
        marker.rename(backup)
        marker.symlink_to(backup)
        self.assertEqual(c.username(self.base), '')
        marker.unlink()
        marker.hardlink_to(backup)
        self.assertEqual(c.username(self.base), '')
        marker.unlink()
        marker.write_text('{')
        marker.chmod(0o600)
        self.assertEqual(c.username(self.base), '')
        self.assertEqual(c.start(self.base, 'rtl', self.base, self.stop)()['state'], 'unavailable')
        self.relay.assert_not_called()

    def test_disable_removes_listing_and_failed_leave_is_retryable(self):
        client = self.client()
        self.assertEqual(c.username(self.base), 'WingNorth')
        self.reply.status = 429
        self.assertFalse(c.configure(self.base, ''))
        self.assertEqual(c.username(self.base), '')
        self.assertEqual(client()['state'], 'off')
        self.assertTrue((self.base / c.CONSENT).exists())
        self.reply.status = 204
        self.assertTrue(c.configure(self.base, ''))
        self.assertFalse((self.base / c.CONSENT).exists())
        method, route, raw, headers = self.conn.request.call_args.args
        self.assertEqual((method, route, raw), ('POST', '/v3/leave', b'{}'))
        self.assertEqual(headers['Authorization'], 'Bearer ' + client.identity[1])
        self.assertEqual(self.conn.request.call_count, 2)
        self.assertTrue(c.configure(self.base, ''))
        self.assertEqual(self.conn.request.call_count, 2)

    def test_recheck_after_tls(self):
        client = self.client()
        self.conn.connect.side_effect = lambda: (self.base / c.CONSENT).unlink()
        with self.assertRaises(ValueError):
            client.refresh()
        self.conn.request.assert_not_called()
        self.conn.close.assert_called_once()

    def test_summary_limits_reject_bad_positions_and_never_forward_fields(self):
        sample = dict(hex='abC123', flight='  xy123 ', lat=44.123456, lon=-115.123456, track=359.999,
                      alt_baro='ground', seen=2, signal=-28, messages=888, rssi=-1, token='private')
        doc = dict(now=self.now-2, lat=42, lon=11, aircraft=[
            sample, dict(sample, seen=4), dict(sample, hex='ffffff'), dict(sample, hex='000000'),
            dict(sample, hex='ab0012', seen=59), dict(sample, hex='ab0013', seen=True),
            dict(sample, hex='ab0014', seen_pos=59, flight='<script>', alt_baro=True),
            dict(sample, hex='ab0015', lat=float('nan'), gs=float('inf')),
        ])
        packet = c._pulse('North', doc, self.now)
        self.assertEqual(packet['aircraft'], 3)
        self.assertNotIn('private', json.dumps(packet, allow_nan=False))
        self.assertNotIn('lat', packet)
        self.assertNotIn('lon', packet)
        rows = {r['hex']: r for r in packet['rows']}
        self.assertEqual(rows['abc123'], dict(hex='abc123', flight='XY123', seen=4, lat=44.1235,
                                              lon=-115.1235, track=0, alt_baro='ground'))
        self.assertEqual(rows['ab0014'], dict(hex='ab0014', seen=4, track=0))
        self.assertNotIn('lon', rows['ab0015'])
        self.assertNotIn('gs', rows['ab0015'])
        doc['aircraft'] = [dict(sample, hex=f'{i:06X}', seen=1 if i > 180 else 4) for i in range(1, 201)]
        capped = c._pulse('North', doc, self.now)
        self.assertEqual(capped['aircraft'], 200)
        self.assertEqual(len(capped['rows']), 150)
        self.assertEqual(capped['rows'][0]['seen'], 3)
        self.assertLess(len(json.dumps(capped)), 32768)
        for bad in (None, [], dict(doc, now=self.now-16), dict(doc, now=self.now+6)):
            packet = c._pulse('North', bad, self.now)
            self.assertFalse(packet['healthy'])
            self.assertEqual(packet['rows'], [])

    def test_pinned_transport_roster_refresh_and_safe_peer_map(self):
        client = self.client()
        packet = self.reply_for(client)
        self.assertEqual(client.refresh(), 5)
        self.assertTrue(client()['partial'])
        self.assertEqual(client()['state'], 'live')
        self.assertEqual(client()['self'], client.own)
        self.relay.assert_called_once_with(*c.relay_identity.load(), timeout=5)
        method, route, raw, headers = self.conn.request.call_args.args
        self.assertEqual((method, route), ('POST', '/v3/pulse'))
        self.assertEqual(headers['Content-Type'], 'application/octet-stream')
        self.assertEqual(headers['Authorization'], 'Bearer ' + client.identity[1])
        first = json.loads(raw)
        self.assertEqual(set(first), {'name', 'aircraft', 'healthy', 'rtt', 'view', 'rows'})
        self.assertIsNone(first['rtt'])
        self.assertTrue(first['healthy'])
        self.assertTrue(first['view'])
        self.assertEqual(first['aircraft'], 3)
        peer = packet['receivers'][1]['id']
        for _ in range(10):
            client(peer)
        self.assertEqual(self.conn.request.call_count, 1)
        packet = self.reply_for(client, include=True)
        packet['selected']['aircraft'][0]['samples'] = ['private']
        packet['receivers'][1]['password'] = 'private'
        packet['monitor']['ip'] = 'private'
        self.reply.read.return_value = json.dumps(packet).encode()
        client.refresh()
        outgoing = json.loads(self.conn.request.call_args.args[2])
        self.assertEqual(outgoing['pick'], peer)
        self.assertIsInstance(outgoing['rtt'], int)
        doc = client()
        self.assertFalse(doc['partial'])
        self.assertEqual(len(doc['receivers'][1]['rows']), 3)
        self.assertEqual(len(doc['receivers'][2]['rows']), 0)
        self.assertNotIn('private', json.dumps(doc))
        self.assertNotIn(client.identity[1], json.dumps(doc))
        with patch.object(c.time, 'time', return_value=self.now+31):
            self.assertEqual(client()['state'], 'unavailable')

    def test_timing_gaps_and_cache_invalidation(self):
        client = self.client()
        packet = self.reply_for(client)
        peer = packet['receivers'][1]
        key = peer['id']
        pulse = c._pulse('WingNorth', self.doc, self.now)
        cache = {key: (self.now-31, self.demo['receivers'][1]['rows'])}
        peer.update(uptime7=100, down24=1)
        view = c._snapshot(packet, client.own, pulse, cache, self.now)
        remote = view['receivers'][1]
        self.assertIsNone(remote['uptime7'])
        self.assertEqual(remote['uptime24'], 99.99)
        self.assertIsNone(remote['map_at'])
        self.assertTrue(view['partial'])
        self.assertNotIn(key, cache)
        cache[key] = (self.now-1, self.demo['receivers'][1]['rows'])
        peer['healthy'] = False
        view = c._snapshot(packet, client.own, pulse, cache, self.now)
        self.assertFalse(view['receivers'][1]['rows'])
        self.assertNotIn(key, cache)

    def test_wrong_identity_stale_oversized_and_redirected_responses_rejected(self):
        client = self.client()
        packet = self.reply_for(client)
        for change in (dict(self='0'*12), dict(storage_error=True), dict(generated=self.now-31),
                       dict(receivers=packet['receivers']*2), dict(selected={'id':'f'*12}),
                       dict(monitor={'since': self.now+3})):
            self.reply.read.return_value = json.dumps(dict(packet, **change)).encode()
            with self.assertRaises(ValueError):
                client.refresh()
        for status, payload in [(302, b''), (429, b''), (200, b'0'*(c.MAX_REPLY+1))]:
            self.reply.status, self.reply.read.return_value = status, payload
            with self.assertRaises(ValueError):
                client.refresh()
        self.assertFalse(client()['receivers'])

    def test_selection_is_fair_even_when_same_peer_keeps_priority(self):
        peers = ['a'*12, 'b'*12, 'c'*12]
        maps = {}
        last = None
        order = []
        for tick in range(6):
            last = c._choose(peers, maps, peers[0], last)
            maps[last] = (tick+1, [])
            order.append(last)
        self.assertEqual(order[::2], [peers[0]]*3)
        self.assertEqual(set(order), set(peers))


if __name__ == '__main__':
    unittest.main()
