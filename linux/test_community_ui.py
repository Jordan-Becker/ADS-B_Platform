"""Exercise the receiver picker and map with the local three-receiver test."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'tools')]
import build
import community
import waiting_data
import web


CHECK = r"""
<script>
(() => {
  const get = id => document.getElementById(id);
  const errors = [];
  addEventListener('error', e => errors.push(e.message+' line '+e.lineno));
  addEventListener('unhandledrejection', e => errors.push(String(e.reason)));
  async function until(label, ready) {
    for (let i=0; i<100; i++) {
      if (errors.length) throw Error(errors.join(' / '));
      if (ready()) return;
      await new Promise(resolve=>setTimeout(resolve,50));
    }
    throw Error('Timed out waiting for '+label);
  }
  function pick(value) {
    get('cm-picker').value = value;
    get('cm-picker').dispatchEvent(new Event('change'));
  }
  document.addEventListener('DOMContentLoaded', async ()=>{
    try {
      const uptime = () => Array.from(document.querySelectorAll('#receiver-uptime .su-stat strong'), n=>n.textContent);
      await until('own uptime on first load', ()=>get('receiver-uptime')?.getClientRects().length && uptime().length===4);
      const [hour,day,week,latency] = uptime();
      if (hour!=='100.00%' || day!=='100.00%' || week!=='Unknown' || !latency.endsWith(' ms') ||
          !get('receiver-uptime').textContent.includes('Simulated')) throw Error('Incorrect local readings '+uptime());
      if (document.documentElement.scrollWidth > innerWidth+1) throw Error('Overview overflow');
      document.querySelector('#receiver-uptime .su-link').click();
      await until('latency', ()=>!get('page-trends').hidden && get('metric').value==='receiver_rtt');
      if (document.querySelector('#trend-stats strong').textContent!==latency) throw Error('Different daily averages');
      for(const h of [1,168,24]) {
        document.querySelector('#window [data-hours="'+h+'"]').click();
        if (!document.querySelector('#trend-plot svg path') || get('metric-title').textContent!=='Average round trip'
            || !get('trend-stats').textContent.includes('Timed checks')) throw Error('Missing latency graph at '+h);
        if (document.documentElement.scrollWidth > innerWidth+1) throw Error('Trends overflow');
      }
      pick('all');
      await until('network', ()=>get('cm-count')?.textContent==='5');
      await until('land', ()=>get('cm-credit').textContent==='Natural Earth');
      if (!get('cm-caption').textContent.includes('5 in view')) throw Error('Missing plotted aircraft');
      if (document.documentElement.scrollWidth > innerWidth+1) throw Error('Horizontal overflow');
      if (get('sh-open').getClientRects().length) throw Error('Private controls appeared');
      get('cm-week').click();
      if (document.querySelectorAll('#cm-health .warn').length<3 || !get('cm-history').textContent.includes('Relay gap'))
        throw Error('Missing monitoring gaps');
      get('cm-overlap').click();
      const flights = document.querySelectorAll('#cm-list button');
      if (flights.length!==1 || !flights[0].textContent.includes('LAB443')) throw Error('Expected one overlap');
      flights[0].click();
      if (!get('cm-detail').textContent.includes('WingNorth') || !get('cm-detail').textContent.includes('WingWest'))
        throw Error('Missing receiver labels');
      get('cm-plus').click(); get('cm-fit').click();
      pick('222222222222');
      await until('individual', ()=>get('cm-count').textContent==='3' && get('cm-counters').textContent.includes('48 ms'));
      pick('333333333333');
      await until('offline', ()=>get('cm-mapnote').textContent==='Receiver offline' && !get('cm-mapnote').hidden);
      get('cm-local').click();
      await until('local', ()=>get('sh-open').getClientRects().length && !get('cm-map').getClientRects().length);
      pick('all');
      await until('all', ()=>get('cm-map').getClientRects().length && get('cm-count').textContent==='5');
      pick('');
      await until('my receiver', ()=>!get('page-overview').hidden && get('cm-panel').hidden);
      if (uptime()[1]!==day || uptime()[2]!==week) throw Error('Peer replaced own uptime');
      get('stop-waiting').click();
    } catch (e) {
      await fetch('/test-error',{method:'POST',body:String(e.stack || e)});
    }
  });
})();
</script>
"""


def stage(folder):
    root = Path(folder)
    station = dict(lat=10, lon=0, elev_ft=100, agl_ft=20, tz='UTC')
    files = {key: root / key for key in ('source', 'telemetry', 'monitor', 'events', 'archive', 'spotter', 'shared')}
    files['web'] = build.stage(station, root / 'stage', simulated=False) / 'web'
    web.enhance(files['web'], 'waiting')
    waiting_data.prepare(files, station)
    files['community'] = lambda pick_id=None: community.scenario(int(time.time()))
    return files


@unittest.skipUnless(shutil.which('google-chrome') and os.geteuid() != 0, 'Requires non-root Chrome')
class CommunityBrowser(unittest.TestCase):
    def test_desktop_and_mobile(self):
        for width in (390, 1360):
            with self.subTest(width=width), tempfile.TemporaryDirectory() as folder:
                files = stage(folder)
                page = files['web'] / 'index.html'
                page.write_text(page.read_text(encoding='utf8').replace('</head>', CHECK + '</head>'), encoding='utf8')
                done, errors = threading.Event(), []
                with web.viewer(0, files=files, diagnostics=dict, stop=done, demo=False, waiting=True) as server:
                    class Handler(server.RequestHandlerClass):
                        def do_POST(self):
                            if self.path != '/test-error':
                                return super().do_POST()
                            errors.append(self.rfile.read(min(int(self.headers['Content-Length']),4096)).decode(errors='replace'))
                            self.send_response(204)
                            self.end_headers()
                            done.set()

                    server.RequestHandlerClass = Handler
                    thread = threading.Thread(target=server.serve_forever, daemon=True)
                    thread.start()
                    try:
                        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
                            chrome = subprocess.Popen(['google-chrome', '--headless', '--disable-background-networking',
                                '--disable-gpu', '--no-first-run', '--disable-dev-shm-usage', f'--window-size={width},900',
                                '--user-data-dir='+profile, f'http://127.0.0.1:{server.server_port}/dashboard/#overview'])
                            try:
                                self.assertTrue(done.wait(35), 'Community browser test timed out')
                                self.assertFalse(errors, errors)
                            finally:
                                chrome.terminate()
                                try:
                                    chrome.wait(timeout=5)
                                except subprocess.TimeoutExpired:
                                    chrome.kill()
                                    chrome.wait()
                    finally:
                        server.shutdown()
                        thread.join(2)


if __name__ == '__main__':
    unittest.main()
