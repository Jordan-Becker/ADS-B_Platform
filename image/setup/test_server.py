"""Local tests for the one-time setup flow. No Pi or external requests."""
import concurrent.futures
import contextlib
import http.client
import io
import json
from pathlib import Path
import re
import secrets
import stat
import sys
import tempfile
import threading
import unittest
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server

CLIENTS = {
    "flightaware": "FlightAware",
    "fr24": "Flightradar24",
    "adsbx": "ADS-B Exchange",
    "radarbox": "AirNav RadarBox",
    "planefinder": "Plane Finder",
    "airplaneslive": "Airplanes.Live",
}


def checked(page):
    return re.findall(r'<input type="checkbox"[^>]*name="([^"]+)"[^>]*\bchecked\b', page)


class TestSetup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.code = secrets.token_hex(8).upper()
        (self.state / "code").write_text(self.code + "\n")
        self.http = server.SetupServer(("127.0.0.1", 0), self.state)
        self.addCleanup(self.http.server_close)
        self.worker = threading.Thread(target=self.http.serve_forever, args=(0.01,), daemon=True)
        self.worker.start()
        self.addCleanup(self.worker.join, 2)
        self.addCleanup(self.http.shutdown)
        self.path = self.state / "station.json"
        self.host = "127.0.0.1:" + str(self.http.server_port)
        self.origin = "http://" + self.host
        self.good = {"lat": "40.025", "lon": "-104.81", "agl_ft": "20",
                     "elev_ft": "5020.5", "tz": "America/Denver", "code": self.code}

    def request(self, method="GET", body=None, path="/", headers=None):
        conn = http.client.HTTPConnection(self.host, timeout=4)
        try:
            conn.request(method, path, body, headers or {})
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read().decode()
        finally:
            conn.close()

    def form(self):
        status, headers, body = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertNotIn(self.code, body)
        self.assertNotIn("{{", body)
        self.assertIn('value="America/Denver"', body)
        csrf = re.search(r'name="csrf" value="([^"]+)"', body)[1]
        return dict(self.good, csrf=csrf)

    def submit(self, fields, headers=None):
        return self.request("POST", urlencode(fields), headers={
            "Content-Type": "application/x-www-form-urlencoded", "Origin": self.origin,
            **(headers or {})})

    def test_single_use(self):
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            form = self.form()
            status, _, page = self.submit(form)
            self.assertEqual(status, 201)
            self.assertIn('href="http://127.0.0.1/dashboard/"', page)
            self.assertNotIn(self.code, page)
            self.assertNotIn(form["csrf"], page)
            self.assertNotIn(form["lon"], page)
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
            settings = json.loads(self.path.read_text())
            self.assertEqual(settings, {"lat": 40.025, "lon": -104.81, "agl_ft": 20,
                                        "elev_ft": 5020.5, "tz": "America/Denver"})
            self.assertEqual(self.request()[0], 409)
            self.assertEqual(self.submit(dict(form, lat=25))[0], 409)
            self.assertEqual(settings, json.loads(self.path.read_text()))
            self.assertEqual(errors.getvalue(), "")

    def test_visible_choice_and_on(self):
        page = self.request()[2]
        self.assertNotIn('type="radio"', page)
        options = re.search(r'<div class="options" role="group"[^>]*>(.*?)</div>', page, re.S)[1]
        self.assertEqual(re.findall(r'<input type="checkbox"[^>]*name="([^"]+)"', options),
                         [*CLIENTS, "share"])
        self.assertNotIn("required", options)
        self.assertEqual(checked(page), ["share"])
        for number, name in enumerate([*CLIENTS.values(), "Community Sharing"], 1):
            self.assertIn(f'{number}. {name}', options)
        for words in ('Save and enable Community Sharing', 'Save and keep local',
                      'private dashboard', 'IP address', 'sudo adsb-sharing off', 'UTC reception times',
                      'adsbplatform.duckdns.org', '48479', 'two raw messages per aircraft every 15 seconds'):
            self.assertIn(words, page)
        self.assertFalse(self.path.exists())
        self.assertIn('name="username"', page)
        self.assertIn('random label', page)
        status, _, page = self.submit(dict(self.form(), share="yes", username="Sky-A_2"))
        self.assertEqual(status, 201)
        self.assertIn('Community Sharing is enabled.', page)
        pending = json.loads(self.path.read_text())
        self.assertIs(pending['share'], True)
        self.assertEqual(pending['username'], 'Sky-A_2')
        self.assertNotIn('providers', pending)
        self.assertNotIn('href="https://', page)

    def test_all_networks_together(self):
        form = dict(self.form(), share="yes", username="7aB", **dict.fromkeys(reversed(CLIENTS), "yes"))
        status, _, page = self.submit(dict(form, lat=91))
        self.assertEqual(status, 400)
        self.assertEqual(checked(page), [*CLIENTS, "share"])
        self.assertIn('value="7aB"', page)
        self.assertFalse(self.path.exists())
        status, _, page = self.submit(form)
        self.assertEqual(status, 201)
        self.assertIn('Community Sharing is enabled.', page)
        pending = json.loads(self.path.read_text())
        self.assertIs(pending['share'], True)
        self.assertEqual(pending['providers'], list(CLIENTS))
        self.assertEqual(page.count('href="https://'), len(CLIENTS))
        self.assertNotIn(self.code, page)
        self.assertNotIn(form['csrf'], page)
        self.assertNotIn(form['lon'], page)

    def test_name_required_only_for_community(self):
        form = dict(self.form(), share="yes")
        self.assertEqual(self.submit(form)[0], 400)
        for value in ("", "ab", "e"*25, "foo bar", "7\r\nX-Header", "ü123", "-test", "_test", '"><script>'):
            status, _, page = self.submit(dict(form, username=value))
            self.assertEqual(status, 400)
            self.assertIn('Choose a Community Sharing username', page)
            self.assertNotIn('"><script>', page)
            self.assertFalse(self.path.exists())
        self.assertEqual(self.submit(list(form.items()) + [("username","One"), ("username","Two")])[0], 400)
        # Even without browser scripting, clearing the option discards a typed name.
        self.assertEqual(self.submit(dict(form, share="no", username="OldName"))[0], 201)
        self.assertNotIn('username', json.loads(self.path.read_text()))

    def test_clients_only_survive_retry_without_enabling_sharing(self):
        form = dict(self.form(), fr24="yes", airplaneslive="yes")
        for changes, expected in ((dict(lat=-100), 400), (dict(tz="bad"), 400),
                                  (dict(code="incorrect"), 403)):
            status, _, page = self.submit(dict(form, **changes))
            self.assertEqual(status, expected)
            self.assertEqual(checked(page), ["fr24", "airplaneslive"])
            self.assertNotIn('href="https://', page)
            self.assertNotIn(self.code, page)
            self.assertFalse(self.path.exists())
        status, _, page = self.submit(form)
        self.assertEqual(status, 201)
        self.assertIn('Community Sharing is off.', page)
        self.assertIn('127.0.0.1:30005', page)
        self.assertIn('adsb-feeders status', page)
        self.assertIn('href="https://www.flightradar24.com/share-your-data"', page)
        self.assertIn('href="https://airplanes.live/how-to-feed/"', page)
        self.assertEqual(page.count('href="https://'), 2)
        pending = json.loads(self.path.read_text())
        self.assertEqual(pending["providers"], ["fr24", "airplaneslive"])
        self.assertNotIn("share", pending)

    def test_invalid_clients(self):
        form = self.form()
        for extra in ([("unknown", "yes")], [("fr24", "yes"), ("fr24", "yes")],
                      [("fr24", "no")], [("fr24", "key")], [("providers", "fr24")],
                      [("community", "yes")], [("share", "yes"), ("flightaware", "")]):
            self.assertEqual(self.submit(list(form.items()) + extra)[0], 400)
        self.assertFalse(self.path.exists())

    def test_keep_local_survives_retry(self):
        form = dict(self.form(), share="no")
        for changes, expected in ((dict(lat=-100), 400), (dict(tz="bad"), 400),
                                  (dict(code="incorrect"), 403)):
            status, _, page = self.submit(dict(form, **changes))
            self.assertEqual(status, expected)
            self.assertEqual(checked(page), [])
            self.assertNotIn(self.code, page)
            self.assertFalse(self.path.exists())
        status, _, page = self.submit(form)
        self.assertEqual(status, 201)
        self.assertIn('Community Sharing is off.', page)
        self.assertNotIn("share", json.loads(self.path.read_text()))
        self.assertEqual(self.submit(dict(form, share="yes"))[0], 409)
        self.assertNotIn("share", json.loads(self.path.read_text()))

    def test_ambiguous_or_invalid_sharing_rejected(self):
        form = self.form()
        for value in ("", "Yes", "YES", "1", "false", "true", " yes"):
            self.assertEqual(self.submit(dict(form, share=value))[0], 400)
        for extra in [[("share", "yes"), ("share", "no")], [("share", "no"), ("share", "yes")]]:
            self.assertEqual(self.submit(list(form.items()) + extra)[0], 400)
        self.assertFalse(self.path.exists())
        status, _, page = self.submit(form)
        self.assertEqual(status, 201)
        self.assertIn('Community Sharing is off.', page)
        self.assertNotIn("share", json.loads(self.path.read_text()))

    def test_invalid_values(self):
        form = self.form()
        for key, value in (("lat", "NaN"), ("lon", 181), ("lat", -95), ("lon", "-inf"),
                           ("elev_ft", -2001), ("agl_ft", -1), ("tz", "../UTC"),
                           ("tz", "localtime"), ("tz", "unknown/zone"), ("tz", '"><script>'),
                           ("lat", '"><script>'), ("remote", "https://example.invalid/")):
            status, _, page = self.submit({**form, key: value})
            self.assertEqual(status, 400)
            self.assertNotIn(self.code, page)
            self.assertNotIn('"><script>', page)
        self.assertEqual(self.submit(list(form.items()) + [("lat", "12")])[0], 400)
        self.assertFalse(self.path.exists())

    def test_code_and_origin(self):
        form = self.form()
        self.assertEqual(self.submit(dict(form, code="not-the-right-code"))[0], 403)
        self.assertEqual(self.submit(dict(form, csrf="wrong"))[0], 403)
        self.assertEqual(self.submit(form, {"Origin": "http://other.local"})[0], 403)
        self.assertEqual(self.submit(form, {"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.submit(form, {"Content-Length": "99999"})[0], 400)
        self.assertEqual(self.submit(form, {"Content-Length": "0"})[0], 400)
        self.assertEqual(self.request(headers={"Host": "example.org:8080"})[0], 400)
        self.assertEqual(self.request(path="/code")[0], 404)
        self.assertFalse(self.path.exists())
        name = "adsb.local:" + str(self.http.server_port)
        status, _, page = self.submit(dict(form, tz="UTC", lat=0, lon=0),
                                      {"Host": name, "Origin": "http://" + name})
        self.assertEqual(status, 201)
        self.assertIn('href="http://adsb.local/dashboard/"', page)

    def test_racing_requests(self):
        form = self.form()
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            result = list(pool.map(lambda lat: self.submit(dict(form, lat=lat))[0], range(4)))
        self.assertEqual(sorted(result), [201, 409, 409, 409])
        self.assertEqual(json.loads(self.path.read_text())["lat"], result.index(201))
        self.assertFalse(list(self.state.glob(".station-*")))

    def test_no_fallback_password(self):
        (self.state / "code").write_text("short")
        with self.assertRaises(ValueError):
            server.SetupServer(("127.0.0.1", 0), self.state)
        self.path.write_text("already saved")
        with self.assertRaises(FileExistsError):
            server.save(self.path, {})
        self.assertEqual(self.path.read_text(), "already saved")

    def test_rate_limit(self):
        form = self.form()
        for _ in range(8):
            self.assertEqual(self.submit(dict(form, code="x"))[0], 403)
        self.assertEqual(self.submit(form)[0], 429)
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
