"""Check the downloadable beta's preview with no local receiver or time zone data."""
import gzip
import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import demo


class TestDemo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch.object(demo.build, "ZoneInfo", side_effect=AssertionError("UTC needs no database")):
            self.root = demo.prepare(Path(tmp.name))

    def test_flight(self):
        web = self.root / "dashboard"
        records=json.loads((web/"spotter-data/records.json").read_bytes())
        self.assertEqual({row["type"] for row in records["aircraft"]},{"B738","A320"})
        self.assertIn("Synthetic data", (web / "index.html").read_text(encoding="utf8"))
        self.assertEqual(len(json.loads((web / "aircraft-events/tracks/1.json").read_bytes())["samples"]), 13)
        day = web / "replay-archive/2026-12-10"
        archive = json.loads((day / "index.json").read_bytes())
        self.assertEqual(len(archive["segments"]), 61)
        start, end = [json.loads(gzip.decompress((day / item[2]).read_bytes()))["frames"][0]
                      for item in (archive["segments"][0], archive["segments"][-1])]
        self.assertEqual(end[0] - start[0], 600000)
        self.assertNotEqual(start[1][0][2:4], end[1][0][2:4])
        name, (size, count) = next(iter(archive["radio"].items()))
        payload = (day / name).read_bytes()
        self.assertEqual(len(payload), size)
        self.assertEqual(len(gzip.decompress(payload)), 16 + 25 * count)

    def test_local_preview(self):
        with demo.serve(self.root) as server:
            self.assertEqual(server.server_address[0], "127.0.0.1")
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                client = http.client.HTTPConnection(*server.server_address, timeout=5)
                for path, status in [("/", 302), ("/dashboard/", 200), ("/dashboard/data/live.json", 200),
                                     ("/source/", 404), ("/stage/runtime-links.json", 404)]:
                    client.request("GET", path)
                    response = client.getresponse()
                    data = response.read()
                    self.assertEqual(response.status, status, path)
                    if path == "/":
                        self.assertEqual(response.getheader("Location"), demo.LANDING)
                    if path.endswith(".json") and status == 200:
                        self.assertEqual(json.loads(data)["radio"]["aircraft"], 2)
                client.close()
            finally:
                server.shutdown()
                worker.join(2)
