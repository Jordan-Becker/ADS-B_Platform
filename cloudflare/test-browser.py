"""Optional end-to-end test. Run node build.mjs then python3 test-browser.py.

Requires Node with node:sqlite, OpenSSL and Python Playwright. Install Chromium
to include the desktop and mobile layout test.
The local HTTPS listener uses a fresh certificate and a disposable in-memory DB.
"""
from contextlib import ExitStack
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

from playwright.sync_api import Error, expect, sync_playwright


class MonitorBrowser(unittest.TestCase):
    def setUp(self):
        resources = ExitStack()
        self.addCleanup(resources.close)
        folder = resources.enter_context(tempfile.TemporaryDirectory())
        key, cert = [Path(folder) / name for name in ('key.pem', 'cert.pem')]
        subprocess.run([
            'openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
            '-subj', '/CN=127.0.0.1', '-keyout', key, '-out', cert
        ], check=True, capture_output=True)
        bridge = resources.enter_context(subprocess.Popen(
            ['node', Path(__file__).with_name('browser-bridge.mjs'), key, cert],
            stdout=subprocess.PIPE, text=True
        ))
        resources.callback(bridge.terminate)
        self.config = json.loads(bridge.stdout.readline())
        self.pw = resources.enter_context(sync_playwright())

    def test_https(self):
        """Exercise redirects, real cookie handling and the Worker without a rendering engine."""
        origin = self.config['origin']
        client = self.pw.request.new_context(base_url=origin, ignore_https_errors=True,
                                             extra_http_headers={'Origin':origin})
        self.addCleanup(client.dispose)
        login = client.get('/')
        self.assertEqual(login.url, origin + '/login')
        self.assertIn("form-action 'self'", login.headers['content-security-policy'])
        self.assertEqual(login.headers['referrer-policy'], 'same-origin')
        self.assertEqual(client.post('/login', form={'password':'wrong'}).url, origin + '/login?error=1')
        self.assertEqual(client.get('/api/status').status, 401)
        response = client.post('/login', form={'password':self.config['password'], 'remember':'yes'})
        self.assertEqual(response.url, origin + '/')
        self.assertIn('Receiver health', response.text())
        cookie, = client.storage_state()['cookies']
        self.assertTrue(cookie['httpOnly'] and cookie['secure'])
        self.assertGreater(cookie['expires'], time.time() + 29*86400)
        for path in ['/app.js', '/style.css', '/login.js']:
            self.assertEqual(client.get(path).status, 200)
        for hours in (1, 24, 168):
            demo = client.get('/api/demo?hours=' + str(hours)).json()
            self.assertTrue(demo['preview'] and demo['monitor_gaps'])
            self.assertTrue(all(row['series'] for row in demo['receivers']))
        self.assertEqual(client.get('/api/status').json()['receivers'], [])
        pulse = client.post('/api/browser', headers={'X-ADSB-Check':'browser', 'X-ADSB-Adaptive':'1'},
                            data={'rtt_ms':None})
        self.assertEqual(pulse.json(), {'ok':True, 'interval_s':1})
        row, = client.get('/api/status').json()['receivers']
        self.assertEqual(row['name'], 'Browser-test')
        self.assertEqual(row['interval_s'], 1)
        self.assertEqual(row['missed'], 0)
        self.assertEqual(row['pulses_today'], 1)
        self.assertEqual(row['deadline'], row['last'] + 2)
        self.assertEqual(client.post('/logout', form={}).url, origin + '/login')
        self.assertEqual(client.storage_state()['cookies'], [])
        self.assertEqual(client.get('/api/status').status, 401)

    def test_monitor(self):
        executable = shutil.which('chromium') or shutil.which('google-chrome')
        if executable and subprocess.run([executable, '--version'], capture_output=True).returncode:
            executable = None  # Some environments ship a launcher without Chromium.
        try:
            browser = self.pw.chromium.launch(
                executable_path=executable,
                args=['--disable-background-networking',
                      '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']
            )
        except Error as error:
            if executable is None and "Executable doesn't exist" in str(error):
                self.skipTest('Chromium is not installed')
            raise
        self.addCleanup(browser.close)
        self.check_dashboard(browser, **self.config)

    def check_dashboard(self, browser, origin, password):
        context = browser.new_context(ignore_https_errors=True, viewport={'width':1280, 'height':900})
        context.route('**/*', lambda route: route.continue_() if route.request.url.startswith(origin + '/')
                      else route.abort())
        page = context.new_page()
        page.set_default_timeout(10000)
        errors, checks = [], []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('console', lambda msg: errors.append(msg.text) if 'Content Security Policy' in msg.text else None)
        page.on('request', lambda req: checks.append(req.post_data_json)
                if req.url == origin + '/api/browser' else None)
        get = page.locator

        def click(name):
            page.get_by_role('button', name=name, exact=True).click()

        def fits():
            self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'))

        page.goto(origin + '/')
        expect(page).to_have_url(origin + '/login')
        get('#password').fill('wrong')
        click('Sign in')
        expect(page).to_have_url(origin + '/login?error=1')
        expect(get('#login-error')).to_be_visible()
        get('#password').fill(password)
        expect(get('#login-error')).to_be_hidden()
        page.get_by_role('checkbox').check()
        click('Sign in')
        expect(page).to_have_url(origin + '/')
        expect(get('#notice')).to_contain_text('No receiver')
        cookie, = context.cookies()
        self.assertTrue(cookie['secure'] and cookie['httpOnly'])
        self.assertGreater(cookie['expires'], time.time() + 29*86400)
        self.assertEqual(checks, [])
        fits()

        click('Start browser test')
        expect(get('#receivers')).to_contain_text('Browser-test')
        expect(get('#receivers')).to_contain_text('0 / 2')
        expect(get('#receivers')).to_contain_text('1s')
        with page.expect_response(lambda r: r.url == origin + '/api/browser'
                                  and r.request.post_data_json['rtt_ms'] is not None) as result:
            expect(get('#browser-result')).to_contain_text('Running · 1s interval')
        self.assertEqual(result.value.status, 200)
        self.assertEqual(result.value.request.headers['x-adsb-adaptive'], '1')
        self.assertEqual(result.value.json()['interval_s'], 1)
        click('Stop browser test')
        expect(get('#browser-result')).to_contain_text('Stopped')
        self.assertEqual(checks[0], {'rtt_ms':None})
        self.assertIsInstance(checks[1]['rtt_ms'], int)
        count = len(checks)
        expect(get('#receivers')).to_contain_text('Offline')
        expect(get('#receivers')).to_contain_text('2 / 2')
        expect(get('#events')).to_contain_text('Ongoing')
        click('Refresh now')
        expect(get('.plot svg')).to_have_count(2)
        fits()

        page.set_viewport_size({'width':390, 'height':844})
        get('#switch').click()
        expect(page).to_have_url(origin + '/demo')
        expect(get('#connection')).to_have_text('Simulated')
        expect(get('#browser-test')).to_be_hidden()
        expect(get('.plot svg')).to_have_count(2)
        expect(get('#events')).to_contain_text('Monitor gap')
        expect(get('#uptime')).to_contain_text('100.00%')
        expect(get('#receivers tbody tr')).to_have_count(3)
        get('#receiver').select_option('South')
        expect(get('#summary')).to_contain_text('Offline')
        click('Show all')
        for label, interval in [('1 hour','10s'), ('7 days','30m')]:
            click(label)
            expect(get('#interval')).to_contain_text(interval)
            expect(get('#readings')).to_be_visible()
            fits()
        get('#bucket').press('Home')
        click('Latest')
        expect(get('#latest')).to_be_disabled()
        get('#switch').click()
        expect(get('#receivers tbody tr')).to_have_count(1)
        expect(get('#receivers')).to_contain_text('Browser-test')
        self.assertEqual(len(checks), count)
        fits()

        click('Sign out')
        expect(page).to_have_url(origin + '/login')
        self.assertEqual(context.cookies(), [])
        page.goto(origin + '/demo')
        expect(page).to_have_url(origin + '/login')
        fits()
        get('#password').fill(password)
        click('Sign in')
        expect(get('#connection')).to_have_text('Connected')
        self.assertEqual(context.cookies()[0]['expires'], -1)
        context.clear_cookies()
        click('Refresh now')
        expect(page).to_have_url(origin + '/login')
        self.assertEqual(errors, [])


if __name__ == '__main__':
    unittest.main()
