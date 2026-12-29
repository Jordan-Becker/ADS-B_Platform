"""Local read-only community and update routes, independent of WSL or hardware."""
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import local_radio
import web
from verify import get


class LocalPreview(unittest.TestCase):
    def test_radio_bounds_and_age(self):
        recent = local_radio.Recent()
        stamp = 1_800_000_000_000_000
        body = bytes.fromhex("8D40621D58C382D690C8AC2863A7")
        for level in range(25):
            recent.add(bytes(6) + bytes([level]) + body, stamp + level)
        # No stale values on disconnect. The retained window and row count are bounded.
        self.assertFalse(recent.snapshot(False, stamp + 25)['aircraft'])
        rows = recent.snapshot(True, stamp + 25)['aircraft']
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(rows[0]['rows']), 20)
        self.assertEqual(rows[0]['rows'][0], [stamp + 24, 24, body.hex().upper()])
        self.assertFalse(recent.snapshot(True, stamp + 25 + recent.WINDOW)['aircraft'])

    def test_origin_and_selection(self):
        stop = threading.Event()
        doc = {'receivers': [], 'cloud': {'generated': 1800000000.5, 'receivers': []}}
        client = Mock(return_value=doc)
        with web.viewer(0, files={'community': client}, diagnostics=dict, stop=stop, demo=False) as server:
            t = threading.Thread(target=server.serve_forever, args=(.03,), daemon=True)
            t.start()
            try:
                origin = f'http://127.0.0.1:{server.server_port}'
                url = origin + '/dashboard/'
                path = '/dashboard/community.json'
                get(url, path+'?pick=other', 400)
                get(url, path+'?pick=222222222222&key=test', 400)
                client.assert_not_called()
                self.assertEqual(json.loads(get(url, path+'?pick=222222222222')), doc)
                client.assert_called_once_with('222222222222')
                path = '/beta4/check-update'
                header = {'X-ADSB-Lab': 'check-update'}
                with patch.object(web.updater, 'check', return_value=None) as check:
                    get(url, path, 404)
                    get(url, path, 403, 'POST', Origin=origin)
                    get(url, path, 403, 'POST', Origin='https://example.org', **header)
                    get(url, '/beta4/install', 403, 'POST', Origin=origin, **header)
                    check.assert_not_called()
                    for _ in range(2):
                        self.assertEqual(json.loads(get(url, path, 200, 'POST', Origin=origin, **header)),
                                         {'available': None})
                    check.assert_called_once()
                self.assertFalse(stop.is_set())
            finally:
                server.shutdown()
                t.join(3)
