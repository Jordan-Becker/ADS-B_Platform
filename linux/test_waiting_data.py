"""A receiver-free page should never invent a measurement or change live data."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import waiting_data
import web


class WaitingData(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.files = {key: Path(folder.name) / key for key in
                      ('web', 'source', 'telemetry', 'monitor', 'events', 'archive', 'spotter', 'shared')}
        self.station = dict(lat=10, lon=0, elev_ft=100, agl_ft=20, tz='UTC')

    def test_empty_snapshots(self):
        with patch.object(waiting_data.time, 'time', return_value=1735689600):
            waiting_data.prepare(self.files, self.station)

        def snapshot(route):
            data = json.loads(web.page(self.files, '/' + route + '.json').read_text())
            self.assertIs(data['waiting'], True)
            self.assertNotIn('simulated', data)
            return data

        for key in ('aircraft', 'stats', 'receiver'):
            self.assertFalse(snapshot('tar1090/data/' + key).get('aircraft'))
        live = snapshot('dashboard/data/live')
        self.assertEqual(live['site'], self.station)
        self.assertEqual(live['radio'], {})
        self.assertFalse(live['feeders'])
        self.assertFalse(snapshot('dashboard/data/history')['rows'])
        self.assertFalse(snapshot('dashboard/data/events')['events'])
        self.assertEqual(snapshot('dashboard/data/coverage')['today'], [None] * 36)
        self.assertFalse(snapshot('dashboard/replay-archive/index')['days'])
        self.assertFalse(snapshot('dashboard/aircraft-events/index')['latest'])
        self.assertEqual(snapshot('dashboard/aircraft-events/status')['state'], 'waiting')
        self.assertFalse(snapshot('dashboard/shared-data/recent')['aircraft'])
        self.assertFalse(snapshot('dashboard/spotter-data/status')['segments'])
        self.assertFalse(snapshot('dashboard/spotter-data/health')['daily'])
        for key in ('heat', 'cards'):
            self.assertFalse(snapshot('dashboard/spotter-data/' + key)['rows'])
        records = snapshot('dashboard/spotter-data/records')
        self.assertEqual(records['today'], '2025-01-01')
        for key in ('airlines', 'aircraft', 'days', 'records', 'peaks'):
            self.assertFalse(records[key])

    def test_refuses_to_overwrite(self):
        self.files['source'].mkdir()
        existing = self.files['source'] / 'receiver.json'
        existing.write_text('original')
        with self.assertRaises(FileExistsError):
            waiting_data.prepare(self.files, self.station)
        self.assertEqual(existing.read_text(), 'original')


if __name__ == '__main__':
    unittest.main()
