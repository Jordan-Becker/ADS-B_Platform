"""Public dashboard boundaries, profile isolation and health checks."""
import http.client
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import receiver
import shared
import web


class DashboardRuntime(unittest.TestCase):
    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name)
        self.files = {}
        for key in ('spotter', 'shared', 'samples', 'web', 'telemetry'):
            folder = self.root / key
            folder.mkdir()
            self.files[key] = folder

    def test_only_named_reports_assets_and_examples(self):
        for key, prefix, names in (
            ('spotter', '/dashboard/spotter-data/', ('cards.json', 'heat.json', 'health.json', 'records.json', 'status.json')),
            ('shared', '/dashboard/shared-data/', ('recent.json',)),
            ('samples', '/tar1090/db/', ('A.js', 'B.js', 'D.js')),
            ('web', '/dashboard/', ('airspace-jet.png', 'airspace-hero.png', 'airspace-jet.svg')),
        ):
            for name in names:
                expected = self.files[key] / name
                expected.write_text('{}')
                self.assertEqual(web.page(self.files, prefix + name), expected)
            for name in ('other.json', 'station.json', 'backup.png', 'observations.sqlite3', '../station.json'):
                self.assertIsNone(web.page(self.files, prefix + name))
        self.assertIsNone(web.page(self.files, '/tar1090/db/C.js'))
        self.assertIsNone(web.page({}, '/tar1090/db/A.js'))
        self.assertIsNone(web.page({}, '/dashboard/shared-data/recent.json'))

    def test_linked_directories_and_files_are_not_served(self):
        for key, prefix, name in (
            ('spotter', '/dashboard/spotter-data/', 'records.json'),
            ('shared', '/dashboard/shared-data/', 'recent.json'),
            ('samples', '/tar1090/db/', 'A.js'),
        ):
            folder = self.files[key]
            target = self.root / name
            target.write_text('private')
            (folder / name).symlink_to(target)
            self.assertIsNone(web.page(self.files, prefix + name))
            link = self.root / ('linked-' + key)
            link.symlink_to(self.root)
            self.assertIsNone(web.page({key: link}, prefix + name))

    def test_http_refresh_exposes_only_local_shared_fields(self):
        tmp, profile = self.root / 'session', self.root / 'existing'
        tmp.mkdir()
        feed = profile / 'shared/feed.json'
        feed.parent.mkdir(parents=True)
        self.files['shared'] = shared.prepare(tmp, profile, 'existing')
        server = web.viewer(0, files=self.files, diagnostics=dict, stop=threading.Event(), demo=False)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

        def recent():
            conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
            try:
                conn.request('GET', '/dashboard/shared-data/recent.json')
                result = conn.getresponse()
                self.assertEqual(result.status, 200)
                self.assertEqual(result.getheader('Content-Type'), 'application/json')
                return json.loads(result.read())
            finally:
                conn.close()

        self.assertEqual(recent()['state'], 'listening')
        stamp = 1800000000000000
        row = [stamp, 51, '8DABC123' + '0' * 20]
        aircraft = dict(hex='ABC123', flight='TEST124', first=stamp, last=stamp, count=1,
                        rows=[row], origin='local-only')
        feed.write_text(json.dumps(dict(version=1, state='connected', generated=stamp // 1000000,
                                         aircraft=[aircraft], note='local-only')))
        current = recent()
        self.assertEqual(current['aircraft'][0]['rows'], [row])
        self.assertNotIn('local-only', json.dumps(current))
        feed.unlink()
        self.assertEqual(recent()['aircraft'], [])

    def test_simulation_and_live_profiles_use_separate_inputs(self):
        base = self.root
        (base / 'registry').mkdir()
        with patch.object(receiver, 'BASE', base):
            for mode in ('demo', 'stress', 'rtl', 'existing'):
                profile = base / 'data' / mode
                simulated = mode in ('demo', 'stress')
                files = dict(self.files, archive=profile / 'archive')
                args = receiver.spotter_command(base / 'current', profile, files, simulated)
                self.assertEqual('--demo' in args, simulated)
                self.assertEqual(args[args.index('--state') + 1], profile / 'spotter')
                self.assertEqual(args[args.index('--archive') + 1], profile / 'archive')
                self.assertEqual(args[args.index('--station') + 1], profile / 'station.json')
                self.assertEqual(args[args.index('--registry') + 1], files['samples'] if simulated else base / 'registry')

    @unittest.skipUnless(shutil.which('node'), 'Requires Node to exercise the panel script')
    def test_panel_lists_selections_separately_from_local_output(self):
        # Exercise the inline polling script with no receiver or network access.
        root = self.files['web']
        for name in ('app.js', 'links.js'):
            (root / name).touch()
        harness = """
        const report = JSON.parse(process.argv[1]);
        const nodes = Object.fromEntries([...process.argv[2].matchAll(/id="([^"]+)"/g)]
            .map(match => [match[1], {replaceChildren() {}}]));
        const document = {
          getElementById: id => nodes[id],
          createElement: () => ({})
        };
        const fetch = async () => ({ok:true, json:async () => report});
        const setTimeout = () => console.log(JSON.stringify(nodes));
        """

        def render(mode, names, beast):
            index = root / 'index.html'
            index.write_text('<main id="content"></main>')
            web.enhance(root, mode)
            panel, script = index.read_text(encoding='utf8').split('<script>')
            report = dict(mode=mode, networks=names, local_beast=beast, checks={'Receiver': True},
                          sharing=mode == 'rtl' and 'Community Sharing' in names)
            if mode != 'demo':
                report['reception'] = dict(state='external' if mode == 'existing' else 'direct',
                                           message='Ready', continuous_s=60, verified=True)
            command = ['node', '-e', harness + script.split('</script>')[0], json.dumps(report), panel]
            nodes = json.loads(subprocess.check_output(command, timeout=5))
            self.assertNotIn('Sharing', nodes['progress4']['textContent'])
            self.assertNotIn('offline', nodes['progress4']['textContent'])
            return nodes

        live = render('rtl', ['FlightAware', 'Community Sharing'], True)
        self.assertFalse(live['feeders4']['hidden'])
        self.assertEqual(live['networks4']['textContent'], 'FlightAware, Community Sharing')
        self.assertIn('30005', live['hardware4']['textContent'])
        self.assertIn('confirm delivery', live['hardware4']['textContent'])
        community = render('rtl', ['Community Sharing'], False)
        self.assertEqual(community['networks4']['textContent'], 'Community Sharing')
        self.assertNotIn('30005', community['hardware4']['textContent'])
        self.assertEqual(render('existing', ['FlightAware'], True)['networks4']['textContent'], 'FlightAware')
        self.assertEqual(render('existing', [], True)['networks4']['textContent'], 'None')
        self.assertTrue(render('demo', ['Community Sharing'], False)['feeders4']['hidden'])

    def test_check_needs_new_archive_data_and_current_worker(self):
        status = self.files['spotter'] / 'status.json'
        self.assertFalse(receiver.analytics_ready(self.files, 1000, 1101))
        fresh = dict(version=1, ts=1100, last=1020000, issue='', segments=1)
        for change in ({}, dict(last=950000), dict(last=None), dict(segments=0), dict(ts=1001), dict(issue='paused')):
            status.write_text(json.dumps(dict(fresh, **change)))
            self.assertEqual(receiver.analytics_ready(self.files, 1000, 1101), not change)


if __name__ == '__main__':
    unittest.main()
