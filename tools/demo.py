"""Run the synthetic dashboard on this computer. No receiver or installation required."""
import functools
import http.server
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

import build
import sample_data

LANDING = ("/dashboard/?flight=TEST124&start=2026-12-10T02:30&end=2026-12-10T02:41"
           f"#replay?at={sample_data.START//1000}&aircraft=abc123")


def prepare(folder):
    # All rendered pages live in a separate root. Never serve the checkout or stage.
    settings = dict(lat=40.0, lon=-105.0, elev_ft=5000, agl_ft=20, tz="UTC")
    staged = build.stage(settings, folder / "stage", simulated=True)
    public = folder / "public"
    web = public / "dashboard"
    shutil.copytree(staged / "web", web)
    sample_data.fixture(web, sample_data.telemetry, demo=True)
    # Keep the index outside the served tree, just like a normal receiver.
    config = folder / 'station.json'
    config.write_text(json.dumps(settings),encoding='utf-8')
    registry = public / 'tar1090/db-demo'
    registry.mkdir(parents=True)
    for name, table in [('A',{'BC123':{'t':'B738','r':'SIM-001'}}),
                        ('B',{'CA987':{'t':'A320','r':'SIM-002'}}),
                        ('icao_aircraft_types2',{})]:
        (registry/(name+'.js')).write_text(json.dumps(table),encoding='ascii')
    subprocess.run([sys.executable, '-I', '-B', str(staged/'spotter/spotter.py'),
                    '--station', str(config), '--demo', '--once', '--registry', str(registry),
                    '--telemetry', str(web/'data'), '--state', str(folder/'index'),
                    '--public', str(web/'spotter-data'), '--archive', str(web/'replay-archive')],
                   check=True)
    page = web / "index.html"
    html = page.read_text(encoding="utf-8").replace(
        "1090 MHz ADS-B receiver", "Beta demo · Synthetic data"
    ).replace("Live airspace", "Sample station")
    notice = ('<p style="padding:.6em 1em;margin:0;background:var(--control);color:var(--accent);text-align:center">'
              'Simulated flight TEST124 · Press Play or try the prefilled flight ZIP on Export.</p>')
    page.write_text(html.replace("<main ", notice + "<main "), encoding="utf-8")
    # Some layouts hide the station subtitle. Label the refresh badge in the demo too.
    app = web / "app.js"
    app.write_text(app.read_text(encoding="utf-8").replace("'Delayed':'Live'", "'Paused':'Demo'"),
                   encoding="utf-8")
    tar = public / "tar1090"
    tar.mkdir(exist_ok=True)
    (tar / "index.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>tar1090 demo</title>'
        '<body style="background:#1b1d37;color:#f3f2ff;font:16px/1.6 Arial;margin:10%">'
        '<strong>Live map requires tar1090.</strong><p>The demo includes two simulated aircraft. '
        'Use Playback to follow them for ten minutes, or open Events to see the recorded samples.</p>'
        '<a style="color:#c4b8ff" href="' + LANDING.replace("&", "&amp;") +
        '" target="_top">Open the sample flight</a></body>', encoding="utf-8")
    (tar / "version.json").write_text('{"databaseVersion":"demo"}')
    return public


class DemoHandler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                      ".js": "text/javascript", ".gz": "application/gzip"}

    def log_message(self, *args):
        pass

    def list_directory(self, path):
        self.send_error(404)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/":
            self.send_response(302)
            self.send_header("Location", LANDING)
            self.end_headers()
            return
        if path in ("/dashboard/data/live.json", "/dashboard/aircraft-events/status.json"):
            data = json.loads(Path(self.translate_path(path)).read_bytes())
            now = int(time.time())
            if "ts" in data:
                data["ts"] = now
            else:
                data.update(updated=now, lastSample=now)
            body = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()


def serve(root):
    handler = functools.partial(DemoHandler, directory=str(root))
    return http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)


def main():
    if sys.version_info < (3, 11):
        sys.exit("Use Python 3.11 or newer.")
    with tempfile.TemporaryDirectory() as temp:
        with serve(prepare(Path(temp))) as server:
            print(f"Open http://127.0.0.1:{server.server_port}/", flush=True)
            print("Synthetic aircraft only. Press Ctrl+C here to stop.", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
