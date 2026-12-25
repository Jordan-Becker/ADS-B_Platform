"""Private ADS-B Platform monitor. Receiver history over an SSH tunnel."""
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import StreamRequestHandler, ThreadingTCPServer
import fcntl
import http.client
import json
import os
import re
import secrets
import signal
import socket
import sqlite3
import stat
import sys
import tempfile
import threading
import time
import zipfile

from history import History

VERSION = '0.1.0-beta.4.5-test1'
BASE = Path.home() / '.local/share/adsb-cloud-45'
PORT = 8745
HOST = '127.0.0.1'
NAME = re.compile('[A-Za-z0-9][A-Za-z0-9_-]{0,31}')
PULSE = frozenset(['rtt_ms','healthy','aircraft'])
DB = 'health.sqlite3'


def asset(name):
    code = Path(__file__).resolve().parent
    if code.is_dir():
        return (code / name).read_bytes()
    with zipfile.ZipFile(code) as z:
        return z.read(name)


def private(folder):
    folder.mkdir(exist_ok=True, mode=0o700, parents=True)
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('Use a private directory owned by your Linux account.')


def encode(value):
    return json.dumps(value, allow_nan=False, separators=(',',':')).encode('ascii')


def sample(now, hours):
    """Deterministic illustration using the same accounting as live traffic."""
    h = History(':memory:')
    try:
        # Illustrate two independent receiver outages and one monitor gap.
        # Keep enough history for the full hour and a day-scale example.
        for age in range(4500, -1, -15):
            if 2370 < age < 2490:
                continue
            t = now - age
            h.pulse('North', t, 21 + (age//15) % 8, True, 47 + (age//30) % 20)
            if not 780 < age < 1170:
                h.pulse('West', t, 46 + (age//30) % 13, age > 240, 32 if age > 240 else None)
            if age >= 390:
                h.pulse('South', t, 67 + (age//15) % 21, True, 12)
        return dict(h.snapshot(now,hours), preview=True, version=VERSION)
    finally:
        h.close()


def request(raw):
    if len(raw) > 256 or not raw.endswith(b'\n'):
        raise ValueError('Invalid pulse size')
    data = json.loads(raw.decode('ascii'))
    if not isinstance(data,dict) or data.keys() != PULSE:
        raise ValueError('Unexpected fields')
    for k, upper in (('rtt_ms',60000), ('aircraft',10000)):
        val = data[k]
        if val is not None and (type(val) is not int or not 0 <= val <= upper):
            raise ValueError('Invalid measurement')
    if data['healthy'] is not None and type(data['healthy']) is not bool:
        raise ValueError('Invalid health')
    return data


def stream(name, base=BASE, source=None, sink=None):
    """Bridge a single restricted SSH key to the local monitor socket."""
    if name.lower() == 'browser-test' or not NAME.fullmatch(name) or os.environ.get('SSH_ORIGINAL_COMMAND') != 'adsb-pulse':
        raise ValueError('This key is for receiver check-ins only.')
    source = source or sys.stdin.buffer
    sink = sink or sys.stdout.buffer
    port, token = (base/'.channel').read_bytes().split()
    with socket.create_connection((HOST,int(port)),timeout=8) as sock:
        with sock.makefile('rb') as replies:
            sock.sendall(token+b' '+name.encode('ascii')+b'\n')
            while True:
                line = source.readline(257)
                if not line:
                    return
                sock.sendall(encode(request(line))+b'\n')
                if replies.readline(4) != b'OK\n':
                    raise OSError('Monitor did not accept the heartbeat.')
                sink.write(b'OK\n')
                sink.flush()


class Ingest(StreamRequestHandler):
    def handle(self):
        self.request.settimeout(25)
        try:
            token, name = self.rfile.readline(100).removesuffix(b'\n').split(b' ',1)
            if not secrets.compare_digest(token,self.server.token):
                return
            name = name.decode('ascii')
            if not NAME.fullmatch(name):
                return
            while True:
                line = self.rfile.readline(257)
                if not line:
                    return
                data = request(line)
                with self.server.guard:
                    now = int(time.time())
                    last = self.server.last.get(name)
                    if last is not None and 0 <= now - last < 2:
                        return
                    self.server.history.pulse(name,now,**data)
                    self.server.last = {k:v for k,v in self.server.last.items() if 0 <= now-v < 2}
                    self.server.last[name] = now
                self.wfile.write(b'OK\n')
        except (OSError, ValueError, sqlite3.Error):
            return


class Inlet(ThreadingTCPServer):
    daemon_threads = True
    request_queue_size = 64


class View(BaseHTTPRequestHandler):
    server_version = 'ADS-B'
    sys_version = ''
    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def log_message(self,*args):
        pass

    def send(self, payload, mime='application/json', status=200):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length',str(len(payload)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'none'; img-src 'self' data:")
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(payload)

    def do_POST(self):
        # Opt-in link checks are the sole browser write. The browser chooses
        # neither a receiver name nor a destination. Never read other fields.
        host = self.headers.get_all('Host') or []
        if (self.path != '/api/browser' or len(host)!=1
                or host[0] not in [f'{h}:{self.server.server_port}' for h in (HOST,'localhost')]
                or self.headers.get('Origin') != 'http://' + host[0]
                or self.headers.get('X-ADSB-Check') != 'browser'
                or self.headers.get_content_type() != 'application/json'
                or self.headers.get('Transfer-Encoding') is not None
                or len(self.headers.get_all('Content-Length') or []) != 1):
            return self.send(b'{}',status=403)
        try:
            size = int(self.headers['Content-Length'])
            if not 1 <= size <= 64:
                raise ValueError()
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict) or data.keys() != {'rtt_ms'}:
                raise ValueError()
            val = data['rtt_ms']
            if val is not None and (type(val) is not int or not 0 <= val <= 60000):
                raise ValueError()
            with self.server.guard:
                now = int(time.time())
                if 0 <= now-self.server.last_test < 2:
                    return self.send(b'{}',status=429)
                self.server.history.pulse('Browser-test',now,val,None,None)
                self.server.last_test = now
            self.send(b'{"ok":true}')
        except (ValueError, OSError, sqlite3.Error):
            self.send(b'{}',status=400)

    def do_GET(self):
        host = self.headers.get_all('Host') or []
        if len(host)!=1 or host[0] not in [f'{h}:{self.server.server_port}' for h in (HOST,'localhost')]:
            return self.send(b'{}',status=403)
        if self.path in self.server.assets:
            return self.send(*self.server.assets[self.path])
        if self.path=='/healthz':
            return self.send(encode({'version': VERSION, 'status':'ok'}))
        match = re.fullmatch(r'/api/(demo|status)\?hours=(1|24|168)',self.path)
        if not match:
            return self.send(b'{}',status=404)
        hours = int(match[2])
        now = int(time.time())
        try:
            if match[1]=='demo':
                with self.server.demo_lock:
                    stamp, payload = self.server.demo.get(hours,(0,b''))
                    if not 0 <= now-stamp < 5:
                        payload = encode(sample(now,hours))
                        self.server.demo[hours] = now,payload
            else:
                payload = encode(dict(self.server.history.snapshot(now,hours),preview=False,version=VERSION))
            self.send(payload)
        except sqlite3.Error:
            self.send(b'{}',status=503)
    do_HEAD=do_GET


@contextmanager
def monitor(base, port=PORT):
    private(base)
    with ExitStack() as stack:
        lock = stack.enter_context((base/'server.lock').open('a'))
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        db = History(base/DB)
        stack.callback(db.close)
        db.tick(int(time.time()))
        http = stack.enter_context(ThreadingHTTPServer((HOST,port),View))
        http.history = db
        http.guard = threading.Lock()
        http.last_test = 0
        http.demo_lock = threading.Lock()
        http.demo = {}
        http.assets = {'/':(asset('web/index.html'),'text/html; charset=utf-8'),
                       '/app.js':(asset('web/app.js'),'text/javascript; charset=utf-8'),
                       '/style.css':(asset('web/style.css'),'text/css; charset=utf-8')}
        http.assets['/demo'] = http.assets['/']
        inlet = stack.enter_context(Inlet((HOST,0),Ingest))
        inlet.token = secrets.token_hex(32).encode('ascii')
        path = base/'.channel'
        with tempfile.NamedTemporaryFile(dir=base,delete=False) as target:
            target.write(str(inlet.server_address[1]).encode('ascii')+b' '+inlet.token)
        os.replace(target.name,path)
        stack.callback(path.unlink,missing_ok=True)
        inlet.history,inlet.guard,inlet.last = db,threading.Lock(),{}
        for server in (inlet,http):
            thread = threading.Thread(target=server.serve_forever,args=(.1,),daemon=True)
            thread.start()
            stack.callback(server.shutdown)
        yield db,http.server_port


def read(port,path):
    client = http.client.HTTPConnection(HOST,port,timeout=5)
    try:
        client.request('GET',path)
        r = client.getresponse()
        if r.status != 200:
            raise ValueError('Monitor returned an error.')
        return r.read()
    finally:
        client.close()


def check(port=PORT):
    health = json.loads(read(port,'/healthz'))
    report = json.loads(read(port,'/api/status?hours=1'))
    if (health != {'version':VERSION,'status':'ok'} or report['preview'] is not False
            or b'app.js' not in read(port,'/') or not read(port,'/app.js') or not read(port,'/style.css')):
        raise RuntimeError('Unexpected server on the monitor port.')
    return report


def self_test():
    import io
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp)
        with monitor(base,0) as (_,port):
            if check(port)['receivers']:
                raise ValueError('Test data isolation failed.')
            reply=io.BytesIO()
            prior = os.environ.get('SSH_ORIGINAL_COMMAND')
            try:
                os.environ['SSH_ORIGINAL_COMMAND']='adsb-pulse'
                stream('Test',base,io.BytesIO(b'{"rtt_ms":24,"healthy":true,"aircraft":7}\n'),reply)
            finally:
                if prior is None:
                    os.environ.pop('SSH_ORIGINAL_COMMAND',None)
                else:
                    os.environ['SSH_ORIGINAL_COMMAND']=prior
            row=check(port)['receivers'][0]
            if reply.getvalue()!=b'OK\n' or row['rtt_ms']!=24 or not row['online']:
                raise ValueError('Heartbeat failed.')
            demo=json.loads(read(port,'/api/demo?hours=1'))
            if not demo['preview'] or not demo['monitor_gaps'] or len(demo['receivers'])!=3:
                raise ValueError('Demo is incomplete.')
        with monitor(base,0) as (_,port):
            if [r['name'] for r in check(port)['receivers']] != ['Test']:
                raise ValueError('Restart or demo isolation failed.')
    print('PASS - local dashboard, heartbeat, restart and separate demo.')


def serve():
    done=threading.Event()
    signal.signal(signal.SIGTERM,lambda *_: done.set())
    signal.signal(signal.SIGINT,lambda *_: done.set())
    with monitor(BASE) as (db,port):
        print('ADS-B Platform Beta 4.5 Test 1 on loopback',port,flush=True)
        while not done.wait(5):
            db.tick(int(time.time()))


def main(argv):
    os.umask(0o077)
    if argv==['serve']:
        serve()
    elif argv==['check']:
        print('PASS - Beta 4.5 monitor is running. Listed receivers:',len(check()['receivers']))
    elif argv==['self-test']:
        self_test()
    elif len(argv)==2 and argv[0]=='stream':
        stream(argv[1])
    elif argv==['install']:
        from installer import install
        self_test()
        install(Path(sys.argv[0]).resolve())
    else:
        raise ValueError('Choose install, check, self-test or serve.')


def entry():
    try:
        main(sys.argv[1:])
    except (ValueError,KeyError,OSError,RuntimeError,sqlite3.Error,IndexError) as exc:
        sys.exit('ADS-B monitor stopped. '+str(exc))
