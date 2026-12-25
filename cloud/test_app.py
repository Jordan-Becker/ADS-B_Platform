import base64
import http.client
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import app
import package
import sender


class Monitor(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base=Path(folder.name)
        monitor=app.monitor(self.base,0)
        self.addCleanup(monitor.__exit__,None,None,None)
        self.db,self.port=monitor.__enter__()
        self.headers={'Content-Type':'application/json','X-ADSB-Check':'browser',
                      'Origin':f'http://127.0.0.1:{self.port}'}

    def http(self,path,method='GET',body=None,headers=None):
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=4)
        try:
            c.request(method,path,body,headers or {})
            reply=c.getresponse()
            return reply.status,reply.read()
        finally:
            c.close()

    def test_browser(self):
        caller=lambda data,headers:self.http('/api/browser','POST',json.dumps(data),headers)[0]
        self.assertEqual(caller({'rtt_ms':12},{}),403)
        self.assertEqual(caller({'rtt_ms':12},dict(self.headers,Origin='https://example.org')),403)
        self.assertEqual(caller({'rtt_ms':12,'name':'Shop'},self.headers),400)
        self.assertEqual(caller({'rtt_ms':False},self.headers),400)
        self.assertFalse(app.check(self.port)['receivers'])
        self.assertEqual(caller({'rtt_ms':12},self.headers),200)
        self.assertEqual(caller({'rtt_ms':12},self.headers),429)
        self.assertEqual(app.check(self.port)['receivers'][0]['name'],'Browser-test')

    def test_routes(self):
        self.assertEqual(self.http('/api/status?hours=24',headers={'Host':'example.org'})[0],403)
        for path in ('/../history.py','/history.py','/.channel','/health.sqlite3','/api/status?hours=55'):
            self.assertEqual(self.http(path)[0],404)
        for hours in (1,24,168):
            sample=json.loads(self.http(f'/api/demo?hours={hours}')[1])
            self.assertTrue(sample['preview'])
            self.assertEqual(len(sample['receivers']),3)
        self.assertFalse(app.check(self.port)['receivers'])

    def test_ssh_identity_and_protocol(self):
        def push(name,packet):
            out=io.BytesIO()
            app.stream(name,self.base,io.BytesIO(packet),out)
            return out.getvalue()
        heartbeat=sender.packet(None,17)
        with patch.dict(os.environ,SSH_ORIGINAL_COMMAND='wrong'):
            with self.assertRaises(ValueError):
                push('Shop',heartbeat)
        with patch.dict(os.environ,SSH_ORIGINAL_COMMAND='adsb-pulse'):
            for name in ['Browser-test','bad name','x/../y']:
                with self.assertRaises(ValueError):
                    push(name,heartbeat)
            with self.assertRaises(ValueError):
                push('Shop',b'{"rtt_ms":12,"aircraft":1,"healthy":true,"lat":1}\n')
            self.assertEqual(push('Shop',heartbeat),b'OK\n')
        self.assertEqual(app.check(self.port)['receivers'][0]['rtt_ms'],17)


class Build(unittest.TestCase):
    def test_cmd_embeds_exact_program(self):
        with tempfile.TemporaryDirectory(prefix='New User ') as tmp:
            root=Path(tmp)
            package.package(root)
            cmd=(root/'ADS-B-Cloud-45.cmd').read_text('ascii')
            buf=base64.b64decode(cmd.split('\n@@APP45@@\n')[1])
            self.assertEqual(buf,(root/'app.pyz').read_bytes())
            remote=re.search(r"^        \$remote = '(.*)'$",cmd,re.M)[1].replace("''","'")
            self.assertTrue(remote.endswith('$p install'))
            test=remote.removesuffix(' install')+' self-test'
            for data in (buf,buf+b'damage'):
                out=subprocess.run(['sh','-c',test],input=base64.b64encode(data)+b'\r\n',
                                   capture_output=True,timeout=15)
                self.assertEqual(out.returncode==0,data==buf,out.stderr)
                self.assertEqual(b'PASS - local dashboard' in out.stdout, data==buf)
