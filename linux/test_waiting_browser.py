"""Run the receiver-free setup page through the real loopback viewer in CI."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'tools')]
import build
import waiting_data
import web


# Install listeners before deferred dashboard scripts start. Only a successful
# tour clicks Stop, which exercises the real origin-checked shutdown request.
CHECK = r"""
<script>
(() => {
  const byId = id => document.getElementById(id);
  const pause = () => new Promise(resolve => setTimeout(resolve, 40));
  const errors = [];
  window.addEventListener('error', e => errors.push(e.message+' at '+e.filename+':'+e.lineno));
  window.addEventListener('unhandledrejection', e => errors.push(String(e.reason)));
  const until = async (label, ok) => {
    for (let i=0; i<150; i++) {
      if (errors.length) throw Error(errors.join(' / '));
      if (ok()) return;
      await pause();
    }
    throw Error('Timed out waiting for '+label);
  };
  document.addEventListener('DOMContentLoaded', async () => {
    try {
      const waiting = 'Waiting for receiver';
      await until('scope', () => byId('airmap').contentDocument?.getElementById('notice')?.textContent === waiting);
      const checks = {
        replay: () => /first recording/i.test(byId('replay-state').textContent) && byId('replay-play').disabled,
        spotting: () => /0 of \d+ found/.test(byId('sky-cards').textContent),
        shared: () => byId('sh-demo').hidden && byId('sh-state').textContent === waiting,
        events: () => byId('air-events-monitor').textContent === waiting,
        export: () => byId('fx-submit').disabled && byId('export-csv').disabled
      };
      for (const tab of ['overview','trends','cooling','replay','spotting','shared','events','coverage','records','system','export','links']) {
        document.querySelector('nav a[href="#'+tab+'"]').click();
        await until(tab, () => !byId('page-'+tab).hidden && (!checks[tab] || checks[tab]()));
        await pause();
        if (byId('feedbadge').textContent.trim() !== waiting || /TEST124|TEST382|Simulated traffic/.test(document.body.innerText))
          throw Error('Unexpected receiver state on '+tab);
      }
      if (errors.length) throw Error(errors.join(' / '));
      if (byId('receiver-uptime')?.getClientRects().length || document.querySelector('#metric option[value="receiver_rtt"]'))
        throw Error('Cloudflare measurements shown on an unpaired receiver');
      byId('stop-waiting').click();
    } catch (e) {
      await fetch('/test-error', {method:'POST', body:String(e.stack || e)});
    }
  });
})();
</script>
"""


@unittest.skipUnless(shutil.which('google-chrome') and os.geteuid() != 0, 'Requires non-root Chrome')
class WaitingBrowser(unittest.TestCase):
    def test_dashboard_without_receiver(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            station = dict(lat=10, lon=0, elev_ft=100, agl_ft=20, tz='UTC')
            files = {key: root / key for key in
                     ('source', 'telemetry', 'monitor', 'events', 'archive', 'spotter', 'shared')}
            files['web'] = build.stage(station, root / 'stage', simulated=False) / 'web'
            web.enhance(files['web'], 'waiting')
            waiting_data.prepare(files, station)
            page = files['web'] / 'index.html'
            page.write_text(page.read_text(encoding='utf8').replace('</head>', CHECK + '</head>'), encoding='utf8')
            errors = []
            done = threading.Event()
            with web.viewer(0, files=files, diagnostics=dict, stop=done, demo=False, waiting=True) as server:
                class Handler(server.RequestHandlerClass):
                    def do_POST(self):
                        if self.path != '/test-error':
                            return super().do_POST()
                        errors.append(self.rfile.read(min(int(self.headers['Content-Length']), 4096)).decode(errors='replace'))
                        self.send_response(204)
                        self.end_headers()
                        done.set()

                server.RequestHandlerClass = Handler
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
                        chrome = subprocess.Popen(['google-chrome', '--headless', '--disable-background-networking',
                            '--disable-gpu', '--no-first-run', '--disable-dev-shm-usage',
                            '--user-data-dir=' + profile, f'http://127.0.0.1:{server.server_port}/dashboard/'])
                        try:
                            self.assertTrue(done.wait(40), 'Waiting dashboard never stopped')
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
