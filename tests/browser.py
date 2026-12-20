"""Test a local dashboard copy in a browser using synthetic data."""
import errno
import time
import functools
import http.server
import threading
import argparse
import subprocess
import secrets
import re
import base64
import csv
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import demo
from sample_data import fixture, telemetry


def verify(data,directory,interactive=False):
    count = 61 if interactive else 2
    station_file=directory/'station.js'
    expected=None
    if station_file.exists():
        expected=json.loads(re.search(r'Object.freeze\((.*)\);',station_file.read_text(encoding="utf8"))[1])
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert not z.testzip()
        assert set(z.namelist())=={'report.html','radio.csv','observations.json','track.csv'}
        d=json.loads(z.read('observations.json'))
        assert d['icao']=='ABC123' and len(d['samples'])==count and not d['warnings']
        assert d['end_utc_exclusive']==('2026-12-10T02:41:00.000Z' if interactive else '2026-12-10T03:20:00.000Z')
        assert d['radio']['frames']==1 and d['radio']['crc_rejected']==(0 if interactive else 1)
        rows=list(csv.DictReader(io.StringIO(z.read('track.csv').decode('utf-8-sig'))))
        if interactive:
            assert len(rows)==61 and all(row['detail.squawk']=='1200' for row in rows)
        else:
            assert rows[0]['detail.squawk']=='' and rows[1]['detail.squawk']=='7700'
        assert not any(b'OTHER78' in z.read(k) for k in z.namelist())
        html=z.read('report.html')
        assert b'%%SNAPSHOTS%%' not in html and b'%%TIME_ZONE%%' not in html
        data=json.loads(re.search(rb'id="flightdata">(.+?)</script>',html,re.S)[1])
        assert data['icao']=='ABC123' and len(data['rows'])==count
        assert data['map'].startswith('data:image/svg+xml;base64,')
        assert base64.b64decode(data['map'].split(',',1)[1]).startswith(b'<svg')
        if expected:
            assert data['receiver']==[expected['lat'],expected['lon']]
            assert d['timezone']==expected['tz']
            assert base64.b64decode(data['map'].split(',',1)[1])==(directory/'replay-region.svg').read_bytes()
        print('PASS flight ZIP, CSV, mixed playback formats, correct time window, radio CRC and address isolation',flush=True)

def run(source, chrome=None):
    interactive = source is None
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)
        if interactive:
            root=demo.prepare(root)
            web=root/'dashboard'
            url=demo.LANDING.replace('&','&amp;')
        else:
            url='/dashboard/?flight=TEST124#overview'
            web=root/'dashboard'
            if any(p.is_symlink() for p in source.rglob('*')) or source.is_symlink():
                raise ValueError('Use the offline staging folder without runtime links')
            web.mkdir()
            for p in source.iterdir():
                if p.is_file() and p.suffix in ('.html','.js','.css','.svg','.png'):
                    shutil.copyfile(p,web/p.name)
            fixture(web,telemetry)
            (root/'tar1090').mkdir()
            (root/'tar1090/index.html').write_text('<title>tar1090</title>Local map placeholder')
            (root/'tar1090/version.json').write_text('{"databaseVersion":"demo"}')
        token=secrets.token_hex(16)
        (root/'index.html').write_text('<title>UI checks</title><p id="out">Testing...</p><iframe style="width:1280px;height:820px;border:0" src="'+url+'"></iframe>')
        page=web/'index.html'
        page.write_text(page.read_text(encoding='utf-8').replace('</head>','<script src="test-ui.js" defer></script></head>'),encoding='utf-8')
        script=Path(__file__).with_name('test-ui.js').read_text(encoding='utf8').replace('RESULT_TOKEN',token)
        (web/'test-ui.js').write_text(script,encoding='utf-8')
        done=threading.Event()
        results=[]
        base = demo.DemoHandler if interactive else http.server.SimpleHTTPRequestHandler
        class Handler(base):
            def log_message(self,*args):pass
            def do_POST(self):
                n=int(self.headers.get('Content-Length',0))
                if self.path!='/'+token or not 0<n<3*1024**2:
                    self.send_error(400);return
                results.append((self.headers.get('X-Result'),self.rfile.read(n)))
                self.send_response(200);self.end_headers()
                done.set()
        with http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=str(root))) as server:
            t=threading.Thread(target=server.serve_forever,daemon=True)
            t.start()
            profile = tempfile.TemporaryDirectory(prefix='test-browser-')
            browser = None
            try:
                url = 'http://127.0.0.1:'+str(server.server_port)+'/index.html'
                print('Open '+url,flush=True)
                if chrome:
                    browser = subprocess.Popen([chrome, '--headless', '--disable-background-networking',
                        '--disable-gpu', '--no-first-run', '--disable-dev-shm-usage',
                        '--user-data-dir='+profile.name,
                        '--window-size=1450,980', url])
                if not done.wait(120):sys.exit('No test result in 120 seconds')
                outcome,data=results[0]
                if outcome!='ok':sys.exit('Browser check failed. '+data.decode(errors='replace')[:1200])
                verify(data,web,interactive)
                print('PASS all twelve pages at 1280 and 390 pixels, replay and events, offline report, track-only export, no result and cancel')
            finally:
                if browser:
                    browser.terminate()
                    try: browser.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        browser.kill()
                        browser.wait()
                # A Chromium helper can finish a cache write just after the main
                # process exits. Retry only this race, never browser assertions.
                for attempt in range(6):
                    try:
                        profile.cleanup()
                        break
                    except OSError as e:
                        if e.errno != errno.ENOTEMPTY or attempt == 5:
                            raise
                        time.sleep(.1 * (attempt + 1))
                server.shutdown()
                t.join(2)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('web',type=Path,nargs='?',help='Staged dashboard directory')
    group.add_argument('--demo',action='store_true',help='Exercise the interactive sample flight')
    parser.add_argument('--chrome',help='Launch an installed Chrome executable in headless mode')
    args=parser.parse_args()
    run(args.web,args.chrome)
