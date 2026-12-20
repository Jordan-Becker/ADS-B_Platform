"""Synthetic end-to-end checks for the loopback dashboard's observation worker."""
import gzip
import json
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'source/spotter'
sys.path.insert(0, str(SOURCE))
import indexer as ix
import health
sys.path.pop(0)


def write(path, obj, *, compressed=False):
    path.parent.mkdir(exist_ok=True, parents=True)
    data = json.dumps(obj).encode()
    path.write_bytes(gzip.compress(data) if compressed else data)


class TestSpotter(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.public = self.root / 'reports'
        self.state = self.root / 'private'
        self.archive = self.root / 'archive'
        self.telemetry = self.root / 'telemetry'
        self.registry = self.root / 'sample'
        self.settings = self.root / 'station.json'
        write(self.settings, dict(lat=-33.25, lon=179.95, tz='Pacific/Auckland'))
        self.command = [sys.executable, '-I', '-B', SOURCE / 'spotter.py',
                        '--station', self.settings, '--state', self.state,
                        '--public', self.public, '--archive', self.archive,
                        '--telemetry', self.telemetry, '--demo', '--registry', self.registry]

    def read(self, name):
        return json.loads((self.public / (name + '.json')).read_bytes())

    def test_local_lookup(self):
        write(self.registry / 'db2/A.js', {'children': ['AB']})
        write(self.registry / 'db2/AB.js', {'c123': ['SIM-001', 'B748']}, compressed=True)
        write(self.registry / 'db2/D.js.gz', {'0A101': dict(r='sim-003', t='tb20')}, compressed=True)
        reg = ix.Registry([self.registry])
        self.assertEqual(reg.get('abc123'), ('B748', 'SIM-001'))
        self.assertEqual(reg.get('d0a101'), ('TB20', 'SIM-003'))
        self.assertEqual(reg.get('~abc123'), ('', ''))
        self.assertEqual(ix.Registry([]).paths, [])

    def test_report_files_and_final_flush(self):
        # Start empty. The last archive publication must be visible after SIGTERM.
        write(self.archive / 'index.json', dict(version=1, days=[], first=None, last=None))
        write(self.registry / 'A.js', {'BC123': dict(t='B748', r='SIM-001')})
        p = subprocess.Popen(self.command)
        try:
            until = time.monotonic() + 10
            while not (self.public / 'status.json').exists() and time.monotonic() < until:
                self.assertIsNone(p.poll())
                time.sleep(.025)
            self.assertEqual(self.read('status')['segments'], 0)
            day = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
            date = day.date().isoformat()
            start = int(day.timestamp()) * 1000
            frames = []
            for i in range(3):
                rows = [
                    ['abc123', 'LAB101', -33.25 + i/60, -179.95, 32000, 360, 0, 0, 0, 'adsb'],
                    ['d0a101', 'LAB102', -33.30, 179.91, 4000, 120, 180, 0, 0, 'adsb'],
                    ['eee001', 'LAB103', -33.25, 179.95, 15000, 150, 0, 0, 0, 'mlat']]
                frames.append([start + 10000*i, rows])
            name = f'{start}.json.gz'
            end = frames[-1][0]
            write(self.archive / date / name, dict(version=1, fields=ix.F, frames=frames), compressed=True)
            rich = [[start, {'d0a101': dict(typeDesignator='TB20', registration='SIM-003')}]]
            write(self.archive / date / f'{start}.details.json.gz',
                  dict(version=1, frames=rich), compressed=True)
            write(self.archive / date / 'index.json',
                  dict(version=1, day=date, segments=[[start, end, name, 123, 3]], details={name: 99}))
            write(self.archive / 'index.json', dict(version=1, days=[date], first=start, last=end))
            p.terminate()
            self.assertEqual(p.wait(timeout=7), 0)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        self.assertEqual({f.name for f in self.public.iterdir()},
                         {'status.json', 'cards.json', 'heat.json', 'health.json', 'records.json'})
        self.assertEqual(self.read('status')['last'], end)
        cards = {row[0]: row[1:3] for row in self.read('cards')['rows']}
        self.assertEqual(cards['abc123'], ['B748','SIM-001'])
        self.assertEqual(cards['d0a101'], ['TB20','SIM-003'])
        records = self.read('records')['records']
        self.assertEqual(records['fastest']['value'], 360)
        self.assertLess(records['closest']['value'], 6)
        self.assertGreater(records['closest']['value'], 3)
        heat = self.read('heat')['rows']
        self.assertEqual({row[2] for row in heat}, {0, 4})
        self.assertEqual(sum(row[5] for row in heat), 6)
        self.assertTrue((self.state / 'observations.sqlite3').is_file())
        # Restarting, including in the one-shot mode, cannot count sightings twice.
        subprocess.run(self.command + ['--once'], check=True, timeout=10)
        self.assertEqual(self.read('status')['segments'], 1)
        self.assertEqual(sum(row[5] for row in self.read('heat')['rows']), 6)

    def test_uptime_gain_and_daily_health(self):
        t = int(datetime(2026, 1, 1, 12, tzinfo=timezone.utc).timestamp())
        zone = ix.Station(0, 0, 'Europe/Paris').local
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        health.schema(db)
        fields = ['ts', *health.MINUTES]
        rows = [[t + i*60, 800+i, 109, 180, 3, 25 if i<5 else 35, 0, 42, 7, int(i==3)]
                for i in range(10)]
        write(self.telemetry / 'history.json', dict(fields=fields, rows=rows))
        for dt, link in [(0, 'Connected'), (30, 'Disconnected'), (60, 'Connected'),
                         (90, 'Connected'), (210, 'Connected')]:
            now = t+600+dt
            write(self.telemetry / 'live.json', dict(ts=now, feeders=[
                dict(id='example', service='Running', link=link, name='Example')]))
            health.sample(db, now, self.telemetry, zone)
        doc = health.report(db, now, zone)
        daily = doc['daily']['2026-01-01']
        self.assertEqual(daily['minutes'], 10)
        self.assertEqual(daily['peak_msg_s'], 809)
        self.assertEqual(daily['drop_minutes'], 1)
        self.assertEqual(len(doc['gains']['pairs']), 1)
        self.assertEqual(doc['gains']['pairs'][0]['minutes'], 3)
        for window in ('1','7','30'):
            feeder, = doc['feeders'][window]
            self.assertEqual((feeder['up'], feeder['down'], feeder['losses']), (60, 30, 1))
            self.assertEqual(sum(sum(b) for b in feeder['bins']), 90)
        now += 30
        write(self.telemetry / 'live.json', dict(ts=now, feeders=[
            dict(id='example', service='Running', link='Disconnected')],
            alerts=dict(unknown=[dict(key='feeder-example')])))
        health.sample(db, now, self.telemetry, zone)
        unknown = health.report(db, now, zone)['feeders']['1'][0]
        self.assertEqual(unknown['current'], -1)
        self.assertEqual(unknown['losses'], 1)


if __name__ == '__main__':
    unittest.main()
