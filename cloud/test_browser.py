"""Run the actual private dashboard with synthetic data and a local Chrome."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app


CHECK = b"""
;(async () => {
  const get=id=>document.getElementById(id);
  async function wait(label,fn) {
    for(let i=0;i<140;i++){
      if(fn()) return;
      await new Promise(resolve=>setTimeout(resolve,50));
    }
    throw Error('Timed out checking '+label);
  }
  let result='pass';
  try {
    if(location.pathname==='/demo'){
      await wait('demo',()=>get('connection').textContent==='Simulated');
      await wait('charts',()=>document.querySelectorAll('.plot svg').length===2);
      if(!get('browser-test').hidden || !get('events').textContent.includes('Monitor gap'))
        throw Error('Demo is not isolated or does not explain missing time');
      get('receiver').value='South';
      get('receiver').dispatchEvent(new Event('change'));
      await wait('offline',()=>get('summary').textContent.includes('Offline'));
      get('reset').click();
      get('period').querySelector('[data-hours="1"]').click();
      await wait('range',()=>get('interval').textContent.includes('10s'));
      if(document.documentElement.scrollWidth>innerWidth+1) throw Error('Horizontal overflow');
    } else {
      await wait('empty',()=>get('notice').textContent.includes('No receiver'));
      if(get('browser-test').hidden) throw Error('Test missing');
      get('browser-action').click();
      await wait('new receiver',()=>get('receivers').textContent.includes('Browser-test'));
      get('browser-action').click();
      if(!get('browser-result').textContent.includes('Stopped')) throw Error('Did not stop');
    }
  } catch(e) {result=String(e.stack||e);}
  await fetch('/test-result',{method:'POST',body:result});
})();
"""


@unittest.skipUnless(shutil.which('google-chrome') and os.geteuid()!=0, 'Requires non-root Chrome')
class Browser(unittest.TestCase):
    def test_demo_and_live(self):
        for route,width in (('/demo',390),('/',1280)):
            with self.subTest(route=route), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                done, results = threading.Event(), []
                class Handler(app.View):
                    def do_POST(self):
                        if self.path!='/test-result':
                            return super().do_POST()
                        results.append(self.rfile.read(min(4096,int(self.headers['Content-Length']))).decode('utf8'))
                        self.send(b'{}')
                        done.set()

                original = app.asset
                def asset(name):
                    return original(name) + (CHECK if name=='web/app.js' else b'')
                with patch.object(app,'asset',asset), patch.object(app,'View',Handler), \
                        app.monitor(Path(tmp)/'state',0) as (_,port):
                    chrome=subprocess.Popen(['google-chrome','--headless','--disable-gpu','--no-first-run',
                        '--disable-background-networking','--disable-dev-shm-usage',f'--window-size={width},900',
                        f'--user-data-dir={tmp}/profile',f'http://127.0.0.1:{port}{route}'])
                    try:
                        self.assertTrue(done.wait(30),'No browser report')
                        self.assertEqual(results,['pass'])
                    finally:
                        chrome.terminate()
                        try:
                            chrome.wait(4)
                        except subprocess.TimeoutExpired:
                            chrome.kill()
                            chrome.wait()
