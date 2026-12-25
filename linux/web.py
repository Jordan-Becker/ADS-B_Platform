"""Loopback-only viewer. Never expose the project, state directories or a file browser."""
import http.server
import json
import os
from pathlib import Path
import re
import shutil
import stat
from urllib.parse import urlsplit

import shared
import updater
import threading
import time

ASSET = re.compile(r"/dashboard/([a-zA-Z0-9_-]+\.(?:css|js|html|svg)|airspace-(?:jet|hero)\.png)")
# Named reports only. Never map the analytics database, live registry or relay state.
SPOTTER = re.compile(r"/dashboard/spotter-data/((?:cards|records|heat|health|status)\.json)")
SHARED = re.compile(r"/dashboard/shared-data/(recent\.json)")
SAMPLES = re.compile(r"/tar1090/db/([ABD]\.js)")
ARCHIVE = re.compile(r"/dashboard/replay-archive/(index\.json|\d{4}-\d{2}-\d{2}/(?:index\.json|\d{12,17}\.(?:(?:details\.)?json|radio)\.gz))")
EVENTS = re.compile(r"/dashboard/aircraft-events/(index\.json|(?:pages|tracks)/\d+\.json)")
TYPES = {'.gz':'application/gzip','.js':'text/javascript', '.json':'application/json',
         '.html':'text/html; charset=utf-8', '.css':'text/css', '.svg':'image/svg+xml', '.png':'image/png'}

def page(files, path):
    if path in ('/dashboard/', '/dashboard'):
        return files['web']/'index.html'
    if path in ('/tar1090/', '/tar1090'):
        return Path(__file__).with_name('map.html')
    if path == '/dashboard/aircraft-events/status.json':
        return files['monitor']/'status.json'
    if path == '/dashboard/data/links.json':
        return files['web']/'data/links.json'
    if re.fullmatch(r'/dashboard/data/(?:history|events|live|coverage)\.json',path):
        return files['telemetry']/path.rsplit('/',1)[-1]
    if re.fullmatch(r'/tar1090/data/(?:aircraft|receiver|stats)\.json',path):
        root=files['source']
        p=root/path.rsplit('/',1)[-1]
        return p if not p.is_symlink() else None
    for pattern,key in ((ASSET,'web'), (ARCHIVE,'archive'), (EVENTS,'events'),
                        (SPOTTER,'spotter'), (SHARED,'shared'), (SAMPLES,'samples')):
        match=pattern.fullmatch(path)
        if match:
            root=files.get(key)
            if root is None or root.is_symlink(): return None
            p=root/match[1]
            if not p.is_symlink() and p.resolve().is_relative_to(root.resolve()):
                return p
    return None

def handlers(files, diagnostics, stop, demo, waiting=False):
    checking = threading.Lock()
    last_check = 0
    cached = None
    class Viewer(http.server.BaseHTTPRequestHandler):
        server_version='ADS-B'
        sys_version=''
        def setup(self):
            super().setup()
            self.connection.settimeout(10)
        def log_message(self,*args):
            pass
        def valid(self):
            return self.headers.get('Host','') in {f'{h}:{self.server.server_port}' for h in ('localhost','127.0.0.1')}
        def end_headers(self):
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Frame-Options','SAMEORIGIN')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',"default-src 'self'; connect-src 'self' blob:; frame-ancestors 'self'; object-src 'none'; base-uri 'none'; img-src 'self' data: blob:; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; worker-src 'self' blob:")
            super().end_headers()
        def reply_json(self, result):
            body=json.dumps(result,allow_nan=False,separators=(',',':')).encode()
            self.send_response(200)
            self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(body)))
            self.end_headers()
            if self.command=='GET' or self.command=='POST':
                self.wfile.write(body)
        def do_POST(self):
            nonlocal last_check, cached
            if self.path=='/beta4/check-update':
                # No browser route to install code, modify setup or specify an upstream URL.
                if (demo or not self.valid() or self.headers.get('Origin')!='http://'+self.headers['Host']
                        or self.headers.get('X-ADSB-Lab')!='check-update'
                        or self.headers.get('Content-Length','0')!='0' or 'Transfer-Encoding' in self.headers):
                    return self.send_error(403)
                if not checking.acquire(False):
                    return self.send_error(429)
                try:
                    if not last_check or time.monotonic()-last_check >= 300:
                        last_check=time.monotonic()
                        cached=None
                        try:
                            latest=updater.check(updater.version(Path(__file__).resolve().parents[1]))
                            cached={'available':latest.version if latest else None}
                        except (OSError,ValueError,RuntimeError):
                            pass
                    if cached is None:
                        return self.send_error(503)
                    return self.reply_json(cached)
                finally:
                    checking.release()
            if (self.path!='/beta4/stop' or not (demo or waiting) or not self.valid()
                    or self.headers.get('Origin')!='http://'+self.headers['Host']
                    or self.headers.get('X-ADSB-Lab')!='stop'):
                return self.send_error(403)
            self.send_response(204)
            self.end_headers()
            stop.set()
        def do_GET(self):
            try:
                if not self.valid(): return self.send_error(403)
                path=urlsplit(self.path).path
                if path in ('/', '/dashboard','/tar1090'):
                    self.send_response(302)
                    self.send_header('Location','/dashboard/' if path=='/' else path+'/')
                    self.end_headers()
                    return
                if path in ('/beta4/status.json','/beta4/report.json'):
                    body=(json.dumps(diagnostics(),indent=2)+'\n').encode()
                    self.send_response(200)
                    self.send_header('Content-Type','application/json')
                    self.send_header('Content-Length',str(len(body)))
                    if path.endswith('report.json'):
                        name='ADS-B-Beta4-check.json'
                        self.send_header('Content-Disposition',f'attachment; filename="{name}"')
                    self.end_headers()
                    if self.command=='GET': self.wfile.write(body)
                    return
                if path=='/dashboard/community.json' and 'community' in files:
                    q=urlsplit(self.path).query
                    if q and not re.fullmatch(r'pick=[a-f0-9]{12}',q):
                        return self.send_error(400)
                    return self.reply_json(files['community'](q[5:] if q else None))
                if SHARED.fullmatch(path) and files.get('shared') is not None:
                    if 'radio' in files and not shared.has_source(files['shared']):
                        return self.reply_json(files['radio'].snapshot())
                    if files['shared'].is_symlink(): return self.send_error(404)
                    shared.refresh(files['shared'])
                target=page(files,path)
                if not target or not target.is_file(): return self.send_error(404)
                # A writer can replace a snapshot between the path check and open.
                with os.fdopen(os.open(target, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as f:
                    s=os.fstat(f.fileno())
                    if not stat.S_ISREG(s.st_mode): return self.send_error(404)
                    self.send_response(200)
                    self.send_header('Content-Type',TYPES[target.suffix])
                    self.send_header('Content-Length',str(s.st_size))
                    self.end_headers()
                    if self.command=='GET': shutil.copyfileobj(f,self.wfile)
            except (BrokenPipeError,ConnectionResetError,TimeoutError):
                return
            except (OSError,ValueError):
                self.send_error(404)
        do_HEAD=do_GET
    return Viewer

def viewer(port, **kw):
    for candidate in ([port] if port is not None else [8764,8766,8767,0]):
        try:
            return http.server.ThreadingHTTPServer(('127.0.0.1',candidate),handlers(**kw))
        except OSError:
            if candidate==port or not candidate: raise

def enhance(web, mode):
    panel={'waiting':'waiting.html','stress':'stress.html'}.get(mode,'panel.html')
    addon=Path(__file__).with_name(panel).read_text(encoding='utf8')
    labels={'waiting':'Local dashboard','stress':'Simulated traffic · readsb','demo':'Simulated traffic','existing':'Local readsb','rtl':'RTL-SDR receiver'}
    addon=addon.replace('%%MODE%%',labels[mode])
    if mode not in ('demo','stress'):
        addon=re.sub(r'<!-- demo -->.*?<!-- end -->','',addon,flags=re.S)
    f=web/'index.html'
    html=f.read_text(encoding='utf8').replace('<main id="content"',addon+'\n<main id="content"')
    html=html.replace('1090 MHz ADS-B receiver','Linux beta 4.4 Test 1 · '+labels[mode]).replace(
        'Interactive tar1090 aircraft map','Local aircraft scope')
    if mode in ('demo','stress'):
        html=html.replace('Live airspace','Simulated airspace')
    if mode=='waiting':
        html=html.replace('<html ', '<html data-waiting ', 1).replace('Live airspace','Airspace')
    if mode != 'waiting':
        html=html.replace('<html ', '<html data-local-radio ', 1)
    if mode != 'demo':
        update=Path(__file__).with_name('updates.html').read_text(encoding='utf8')
        mark='<section id="page-system" class="page" hidden>'
        html=html.replace(mark,mark+update.replace('%%TEST%%','true' if mode=='stress' else 'false'))
    f.write_text(html,encoding='utf8')
    app=web/'app.js'
    code=app.read_text().replace(r'script\.js|tar1090',r'script\.js|Local aircraft scope|tar1090')
    if mode in ('demo','stress'):
        code=code.replace('Waiting for feeder reports.', 'Feeder checks are off for simulated traffic.')
    app.write_text(code)
    links=web/'links.js'
    links.write_text(links.read_text().replace("receiver('tar1090',", "receiver('Aircraft scope',"))
