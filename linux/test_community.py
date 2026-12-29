"""Exercise the opt-in v3 client. No network, hardware or saved station required."""
import copy
import hashlib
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
    origin = 'https://example.test-account.workers.dev'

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
        https = patch.object(c.http.client, 'HTTPSConnection')
        self.addCleanup(https.stop)
        self.https = https.start()
        self.cloud = self.https.return_value
        self.cloud.sock = None
        self.ack = self.cloud.getresponse.return_value.__enter__.return_value
        self.ack.status = 204
        self.ack.read.return_value = b''
        self.ack.getheader.return_value = '5'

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

    def pair(self):
        client = self.client()
        packet = dict(self.reply_for(client), cloud_url=self.origin)
        self.reply.read.return_value = json.dumps(packet).encode()
        client.refresh()
        return client

    def test_private_upload_preferences_never_enroll(self):
        for name in ('share-enabled', 'share-full-v2', 'configured', 'sharing-choice.json'):
            (self.base / name).write_text('{"yes":true,"username":"OldName"}')
        self.assertEqual(c.username(self.base), '')
        self.assertTrue(c.configure(self.base))
        get = c.start(self.base, 'rtl', self.base, self.stop)
        self.assertEqual(get()['state'], 'off')
        self.relay.assert_not_called()

    def test_demo_stress_existing_waiting_and_test_mode_always_local(self):
        self.pair()
        self.relay.reset_mock()
        with patch.object(threading.Thread, 'start', side_effect=AssertionError):
            for mode in ('waiting', 'demo', 'stress', 'existing'):
                state = c.start(self.base, mode, self.base, self.stop)()
                self.assertEqual(state['state'], 'off')
                self.assertNotIn('localTrend', state)
            for mode in ('rtl', 'stress', 'demo', 'waiting'):
                doc = c.start(self.base, mode, self.base, self.stop, test=True)()
                self.assertEqual(doc['state'], 'test')
                self.assertEqual(len(doc['receivers']), 3)
        self.assertTrue(all(c.self_test().values()))
        self.relay.assert_not_called()
        self.connections.assert_not_called()
        self.https.assert_not_called()

    def test_existing_listing_needs_reconfirmation_even_if_relay_sends_url(self):
        c._save(self.base, 'WingNorth', 'a'*64)
        with patch.object(threading, 'Thread') as thread:
            legacy = c.start(self.base, 'rtl', self.base, self.stop)
            self.assertEqual([x.kwargs['name'] for x in thread.call_args_list], ['community-listing'])
        packet = dict(self.reply_for(legacy), cloud_url=self.origin)
        self.reply.read.return_value = json.dumps(packet).encode()
        legacy.refresh()
        self.assertNotIn('X-ADSB-Monitor', self.conn.request.call_args.args[3])
        self.assertEqual(legacy()['state'], 'live')
        self.assertNotIn('localTrend', legacy())
        self.assertFalse((self.base / c.MONITOR).exists())
        self.assertFalse(c.monitoring(self.base))
        client = self.pair()
        self.assertEqual(client.own, legacy.own)
        self.assertTrue(c.monitoring(self.base))
        with patch.object(threading, 'Thread') as thread:
            c.start(self.base, 'rtl', self.base, self.stop)
            self.assertEqual({x.kwargs['name'] for x in thread.call_args_list},
                             {'community-listing', 'community-monitor'})

    def test_old_relay_still_serves_maps_without_monitor_endpoint(self):
        client = self.client()
        self.reply_for(client)
        client.refresh()
        self.assertIn('X-ADSB-Monitor', self.conn.request.call_args.args[3])
        self.assertEqual(len(client()['receivers'][0]['rows']), 3)
        self.assertNotIn('cloud', client())
        with patch.object(self.stop, 'wait', side_effect=lambda _: self.stop.set()):
            client.run_monitor()
        self.https.assert_not_called()

    def test_pairing_is_private_and_uses_separate_keys(self):
        client = self.pair()
        path = self.base / c.MONITOR
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        record = json.loads(path.read_text())
        self.assertEqual(record['url'], self.origin)
        self.assertRegex(record['token'], '^[a-f0-9]{64}$')
        self.assertNotEqual(record['token'], client.identity[1])
        self.assertNotIn(client.identity[1], path.read_text())
        headers = self.conn.request.call_args.args[3]
        digest = hashlib.sha256(record['token'].encode('ascii')).hexdigest()
        self.assertEqual(headers['X-ADSB-Monitor'], digest)
        self.assertNotIn(record['token'], str(self.conn.request.call_args))
        for private in (self.origin, record['token'], digest, client.identity[1]):
            self.assertNotIn(private, json.dumps(client()))
        c.configure(self.base, 'Renamed')
        self.assertEqual(c._monitor(self.base, c._consent(self.base)), (record['token'], self.origin))
        self.assertEqual(c._monitor(self.base, client.identity), ('', ''))
        path.chmod(0o644)
        self.assertFalse(c.monitoring(self.base))
        path.chmod(0o600)
        backup = self.base / 'old'
        path.rename(backup)
        path.symlink_to(backup)
        self.assertFalse(c.monitoring(self.base))
        path.unlink()
        path.hardlink_to(backup)
        self.assertFalse(c.monitoring(self.base))
        path.unlink()
        for invalid in (dict(record, name='Other'), dict(record, name='Renamed', token=client.identity[1]),
                        dict(record, name='Renamed', listing='d'*64),
                        dict(record, name='Renamed', url='https://example.org')):
            c._write_private(self.base, c.MONITOR, invalid)
            self.assertFalse(c.monitoring(self.base))

    def test_origin_only_from_valid_pinned_response(self):
        client = self.client()
        packet = self.reply_for(client)
        bad = dict(packet, cloud_url=self.origin, generated=self.now-31)
        self.reply.read.return_value = json.dumps(bad).encode()
        with self.assertRaises(ValueError):
            client.refresh()
        self.assertEqual(c._monitor(self.base, client.identity)[1], '')
        for url in [self.origin.replace('https:', 'http:'), self.origin + '.evil.invalid',
                    self.origin + ':443', self.origin + '/go', self.origin + '?other',
                    self.origin + '#other', self.origin.replace('example', 'user@example'),
                    self.origin.replace('example.', ''), 'https://127.0.0.1', {}, None]:
            self.reply.read.return_value = json.dumps(dict(packet, cloud_url=url)).encode()
            client.refresh()
            self.assertEqual(c._monitor(self.base, client.identity)[1], '')
            self.assertEqual(client()['state'], 'live')
        self.https.assert_not_called()

    def test_cached_endpoint_works_during_relay_outage_and_adapts_start_to_start(self):
        self.pair()
        client = c._Client(self.base, self.base, self.stop, c._consent(self.base))
        self.conn.connect.side_effect = OSError('offline')
        with self.assertRaises(OSError):
            client.refresh()
        stamp, sends = [0.0], []
        def send(*args):
            sends.append(stamp[0])
            stamp[0] += .125
        def wait(seconds):
            stamp[0] += seconds
            if len(sends) == 3:
                self.stop.set()
        self.cloud.request.side_effect = send
        self.ack.getheader.side_effect = ['5', '1', '120']
        with patch.object(c.time, 'monotonic', side_effect=lambda: stamp[0]), \
                patch.object(self.stop, 'wait', side_effect=wait):
            client.run_monitor()
        self.assertEqual(sends, [0, 5, 6])
        self.assertEqual(stamp[0], 126)
        self.https.assert_called_once_with(self.origin[8:], timeout=5)
        self.ack.getheader.assert_called_with('X-ADSB-Interval')
        for i, call in enumerate(self.cloud.request.call_args_list):
            method, path, body, headers = call.args
            self.assertEqual((method, path), ('POST', '/api/pulse'))
            self.assertEqual(headers, {'Authorization': 'Bearer '+client.cloud_token,
                                       'X-ADSB-Adaptive': '1', 'Content-Type': 'application/json'})
            self.assertEqual(json.loads(body), dict(healthy=True, aircraft=3, rtt_ms=125 if i else None))
        self.assertEqual(json.loads(c._cloud_body(self.doc, self.now+31, None)),
                         dict(healthy=False, aircraft=0, rtt_ms=None))

    def test_monitor_stops_when_listing_revoked_during_tls_even_if_relay_down(self):
        client = self.pair()
        self.reply.status = 503
        self.cloud.connect.side_effect = lambda: self.assertFalse(c.configure(self.base))
        with self.assertRaises(ValueError):
            client._check_in(self.cloud, self.origin, 77)
        client.run_monitor()
        self.cloud.request.assert_not_called()
        self.assertFalse((self.base / c.MONITOR).exists())
        self.assertNotIn('X-ADSB-Monitor', self.conn.request.call_args.args[3])
        self.assertEqual(client()['state'], 'off')
        self.assertNotEqual(self.client().cloud_token, client.cloud_token)

    def test_monitor_rejects_redirects_bad_intervals_and_backs_off(self):
        client = self.pair()
        for value in ('', None, '0', '-1', '121', '10.0', '5, 5', '1200'):
            self.ack.getheader.return_value = value
            with self.assertRaises(ValueError):
                client._check_in(self.cloud, self.origin, None)
        self.ack.status = 302
        self.cloud.reset_mock()
        waits = []
        def wait(seconds):
            waits.append(seconds)
            if len(waits) == 6:
                self.stop.set()
        with patch.object(self.stop, 'wait', side_effect=wait):
            client.run_monitor()
        self.assertEqual(waits, [5, 10, 20, 40, 60, 60])
        self.assertEqual(self.https.call_count, len(waits))
        self.assertEqual({x.args[0] for x in self.https.call_args_list}, {self.origin[8:]})
        self.ack.getheader.assert_not_called()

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

    def test_cloud_history_is_bounded_and_filtered_without_changing_map(self):
        client = self.client()
        packet = self.reply_for(client)
        at = self.now - .25
        row = dict(id=client.own, name='WingNorth', online=True, awaiting=False, healthy=True,
                   last=at-1, since=at-3600, interval_s=5, deadline=at+9, missed=0,
                   aircraft=3, rtt_ms=42, pulses_today=299, uptime1=99.99, uptime24=99.99, uptime7=None,
                   down1=.25, down24=.25, down7=.25, unknown1=0, unknown24=0, unknown7=12.5,
                   outages=[[at-19.25, at-19]], series=[[at-60, 42.6, 99.9], [at, None, None]])
        monitor = dict(unknown1=0, unknown24=0, unknown7=12.5, gaps=[[at-90000, at-89987.5]])
        cloud = dict(generated=at, receivers=[dict(row, details='private'), dict(row, id='f'*12),
                                             dict(row, id='222222222222', name='Private')],
                     monitor=dict(monitor, service='private'), token='private')
        self.reply.read.return_value = json.dumps(dict(packet, cloud=cloud, cloud_url=self.origin)).encode()
        client.refresh()
        doc = client()
        self.assertEqual(doc['cloud'], dict(generated=at, receivers=[row], monitor=monitor))
        self.assertNotIn('private', json.dumps(doc))
        self.assertNotIn(self.origin, json.dumps(doc))
        self.assertEqual(doc['receivers'][0]['aircraft'], 3)
        self.assertEqual(len(doc['receivers'][0]['rows']), 3)
        self.assertEqual(doc['receivers'][0]['uptime24'], 100)
        for bad in (dict(cloud, generated=self.now-121), dict(cloud, receivers=[row]*21),
                    dict(cloud, monitor=dict(monitor, gaps=[[at-20, None]])), None, 'secret',
                    *(dict(cloud, receivers=[dict(row, **change)]) for change in [
                        dict(healthy=1), dict(last=True), dict(aircraft=100001), dict(missed=3),
                        dict(rtt_ms=float('nan')), dict(uptime24=101), dict(pulses_today=-1),
                        dict(series=[[at, 1, 1]]*61), dict(series=[[at, 'private', 3]]),
                        dict(outages=[[at-20, at]]*13)])):
            self.reply.read.return_value = json.dumps(dict(packet, cloud=bad)).encode()
            client.refresh()
            self.assertNotIn('cloud', client())
            self.assertEqual(len(client()['receivers'][0]['rows']), 3)
        self.assertEqual(self.demo['state'], 'test')
        preview = self.demo['cloud']['receivers'][0]
        self.assertEqual((preview['uptime1'], preview['uptime24'], preview['uptime7']), (100, 100, None))
        self.assertEqual(self.demo['localTrend']['id'], self.demo['self'])
        for window in self.demo['localTrend']['windows'].values():
            self.assertGreater(sum(n for total, n in window['bins']), 100)

    def test_local_bins_weight_by_count_and_omit_partial_start(self):
        trips = c._RoundTrips('1'*12)
        now = 1800000000
        for offset, ms in ((-3600, 999), (-25, 0), (-24, 15), (-23, 15), (-2, 90)):
            trips.record(now + offset, ms)
        windows = trips.snapshot(now)['windows']
        self.assertEqual(windows['1'], dict(step=10, start=now-30,
                                           bins=[[30, 3], [0, 0], [90, 1], [0, 0]]))
        for h, step in [('24', 240), ('168', 1800)]:
            self.assertEqual(windows[h]['step'], step)
            self.assertEqual([sum(v) for v in zip(*windows[h]['bins'])], [1119, 5])
        windows['1']['bins'][0] = [999, 1]
        self.assertEqual(trips.snapshot(now)['windows']['1']['bins'][0], [30, 3])
        self.assertFalse(any(w['bins'] for w in trips.snapshot(now + c.WEEK)['windows'].values()))
        for step in c.RTT_STEPS.values():
            for i in range(400):
                trips.record(now + i*step, 0)
        for h, step in c.RTT_STEPS.items():
            bins = trips.snapshot(now + 399*1800)['windows'][h]['bins']
            self.assertLessEqual(len(trips.samples[h]), int(h)*3600 // step)
            self.assertEqual(bins[-1], [0, 1])

    def test_successful_times_only_and_private_restart_during_relay_outage(self):
        client = self.pair()
        stamp = [0.0]
        def send(*args):
            stamp[0] += .125
        self.cloud.request.side_effect = send
        with patch.object(c.time, 'monotonic', side_effect=lambda: stamp[0]):
            with patch.object(c, '_write_private', wraps=c._write_private) as save:
                self.assertEqual(client._check_in(self.cloud, self.origin, None), (5, 125))
                self.assertEqual(client._check_in(self.cloud, self.origin, 125), (5, 125))
                self.assertEqual(save.call_count, 1)
                self.ack.status = 503
                with self.assertRaises(ValueError):
                    client._check_in(self.cloud, self.origin, 125)
                self.assertEqual(save.call_count, 1)
                client._save_trips()
                self.assertEqual(save.call_count, 2)
        path = self.base / c.RTT_CACHE
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertLess(path.stat().st_size, 32768)
        previous = json.loads(path.read_text())
        client = c._Client(self.base, self.base, self.stop, c._consent(self.base))
        client.doc = c._empty('unavailable')
        data = client('2'*12)
        self.assertEqual(data['state'], 'unavailable')
        self.assertNotIn('cloud', data)
        self.assertEqual(data['self'], client.own)
        self.assertEqual(data['localTrend']['id'], client.own)
        for w in data['localTrend']['windows'].values():
            self.assertEqual([sum(v) for v in zip(*w['bins'])], [250, 2])
        for private in (self.origin, client.cloud_token, client.identity[1], 'LAB443'):
            self.assertNotIn(private, path.read_text())
            self.assertNotIn(private, json.dumps(data))
        self.assertNotIn(previous['binding'], json.dumps(data))
        self.assertNotIn('localTrend', str(self.cloud.request.call_args_list))
        self.assertNotIn('localTrend', str(self.conn.request.call_args_list))
        self.assertEqual(self.cloud.request.call_count, 3)

    def test_bad_or_foreign_history_and_private_opt_out(self):
        client = self.pair()
        client._check_in(self.cloud, self.origin, None)
        path = self.base / c.RTT_CACHE
        good = json.loads(path.read_text())
        malformed = copy.deepcopy(good)
        malformed['windows']['1']['bins'][-1] = [500000, 1]
        for record in [malformed, dict(good, binding='0'*64), dict(good, id='f'*12),
                       dict(good, generated=self.now-c.WEEK-1), dict(good, pad='x'*32768)]:
            c._write_private(self.base, c.RTT_CACHE, record)
            new = c._Client(self.base, self.base, self.stop, client.identity)
            self.assertFalse(any(w['bins'] for w in new()['localTrend']['windows'].values()))
        packet = dict(self.reply_for(client), localTrend=dict(id='2'*12, secret='private'))
        self.reply.read.return_value = json.dumps(packet).encode()
        client.refresh()
        self.assertNotIn('private', json.dumps(client()))
        self.assertEqual(client()['localTrend']['id'], client.own)
        c._save_monitor(self.base, client.identity, client.cloud_token, self.origin.replace('example', 'other'))
        self.assertFalse(client()['localTrend']['windows']['1']['bins'])
        self.reply.status = 503
        self.assertFalse(c.configure(self.base))
        client.dirty = True
        client._save_trips()
        self.assertFalse(path.exists())
        self.assertNotIn('localTrend', client())
        self.assertNotEqual(self.client().cloud_token, client.cloud_token)
        self.assertEqual(client()['state'], 'off')

    def test_unwritable_history_keeps_checking_and_can_leave(self):
        client = self.pair()
        (self.base / c.RTT_CACHE).mkdir()
        self.assertEqual(client._check_in(self.cloud, self.origin, None)[0], 5)
        self.assertEqual(sum(n for _, n in client()['localTrend']['windows']['1']['bins']), 1)
        self.reply.status = 204
        self.assertTrue(c.configure(self.base))
        self.assertEqual(client()['state'], 'off')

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
