"""Exercise the published release format and the real per-user update path offline."""
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import package
import receiver
import updater as u

CURRENT = receiver.VERSION
FUTURE = '0.1.0-beta.4.' + str(u.rank(CURRENT)[0] + 1)


def document(data, version=FUTURE):
    release = u.Release(version, len(data), hashlib.sha256(data).hexdigest())
    return dict(tag_name='v' + version, draft=False, prerelease=True, assets=[dict(
        state='uploaded', name=release.prefix + '-Setup.zip', browser_download_url=release.url,
        size=release.size, digest='sha256:' + release.digest)])


def bundle(prefixed=True, update_version=True):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        top = u.Release(FUTURE, 0, '').prefix + '/' if prefixed else ''
        if top:
            archive.writestr(top, '')
        archive.write(HERE / 'package.py', top + 'linux/package.py')
        for name in package.FILES:
            body = (package.ROOT / name).read_bytes()
            if name == 'linux/receiver.py' and update_version:
                body = body.replace(CURRENT.encode(), FUTURE.encode(), 1)
            archive.writestr(top + name, body)
    return buf.getvalue()


class ReleaseTests(unittest.TestCase):
    def test_selects_newest_eligible_release(self):
        self.assertLess(u.rank('0.1.0-beta.4.4-test2'), u.rank('0.1.0-beta.4.4'))
        self.assertLess(u.rank('0.1.0-beta.4.9'), u.rank('0.1.0-beta.4.10'))
        wrong = document(b'test')
        wrong['draft'] = True
        self.assertIsNone(u._choose([wrong, document(b'old', '0.1.0-beta.4.3'),
                                     dict(tag_name='v0.1.0-beta.5.1', draft=False)], CURRENT))
        candidates = [document(b'older', '0.1.0-beta.4.9'), document(b'newer', '0.1.0-beta.4.10')]
        self.assertEqual(u._choose(candidates, '0.1.0-beta.4.4').version, '0.1.0-beta.4.10')

    def test_rejects_other_sources_unverified_assets_and_malformed_metadata(self):
        for key, bad in [('browser_download_url', 'https://example.com/' + u.REPO),
                         ('state', 'new'), ('digest', None), ('digest', 'sha256:' + 'x' * 64),
                         ('size', 100 * u.MIB), ('size', True), ('name', 'installer.py')]:
            with self.subTest(key):
                item = document(b'test')
                item['assets'][0][key] = bad
                with self.assertRaises(ValueError):
                    u._choose([item], CURRENT)
        req = urllib.request.Request(u.Release(FUTURE, 0, '').url)
        for url in ('http://release-assets.githubusercontent.com/x', 'https://example.org/file'):
            with self.assertRaises(ValueError):
                u._Redirect().redirect_request(req, None, 302, '', {}, url)

    def test_bad_paths_damaged_zip_links_and_version(self):
        link = zipfile.ZipInfo('x')
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for member in ('../file', '/tmp/linked', 'linux/../temp', r'..\x', link):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w') as z:
                z.writestr(member, b'data')
            data = buf.getvalue()
            with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(ValueError, 'Unsafe'):
                u._extract(data, u._choose([document(data)], CURRENT), Path(tmp))
        for body in (b'broken zip', bundle(update_version=False)):
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
                u._extract(body, u._choose([document(body)], CURRENT), Path(tmp))

    def test_flat_layout(self):
        data = bundle(prefixed=False)
        with tempfile.TemporaryDirectory() as tmp:
            u._extract(data, u._choose([document(data)], CURRENT), Path(tmp))
            self.assertEqual(u.version(Path(tmp)), FUTURE)

    def test_manifest_is_data(self):
        with self.assertRaises(ValueError):
            u._files(b'FILES = __import__("os").getcwd().split()')

    def test_packaged_offline_rehearsal(self):
        with patch.object(u, '_fetch', side_effect=AssertionError('network')):
            self.assertEqual(u.self_test(receiver), dict(verified_update=True,
                             damaged_update_rejected=True, rollback=True, settings_and_recordings=True))


class UpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = bundle()
        cls.index = json.dumps([document(cls.data)]).encode()
        cls.release = u._choose([document(cls.data)], CURRENT)
        cls.package = package.bundle()

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='test updates ')
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name) / '.local/share/adsb-platform-beta4'
        self.root = self.base / 'releases' / hashlib.sha256(self.package).hexdigest()
        with zipfile.ZipFile(io.BytesIO(self.package)) as z:
            z.extractall(self.root)
        (self.root / 'linux/adsb-beta4').chmod(0o700)
        (self.base / 'current').symlink_to(self.root.relative_to(self.base))
        (self.base / '.beta4').touch()
        self.station = self.base / 'station.json'
        self.station.write_text('{}')
        replace = patch.object(receiver, 'BASE', self.base)
        replace.start()
        self.addCleanup(replace.stop)

    def invoke(self, setting, *answers):
        out = io.StringIO()
        with patch.object(u, '_fetch', side_effect=[self.index, self.data]) as fetch, \
                patch('builtins.input', side_effect=answers), redirect_stdout(out):
            u.run(receiver, setting)
        return fetch.call_count, out.getvalue()

    def test_check_and_decline_with_no_download(self):
        self.assertEqual(self.invoke('check')[0], 1)
        self.assertEqual(self.invoke('install', '')[0], 1)
        self.assertEqual(self.invoke(None, '')[0], 0)
        self.assertFalse((self.base / 'previous').is_symlink())
        self.assertEqual(u._link(self.base, 'current'), self.root)

    def test_held_lock_or_bad_candidate_preserves_current(self):
        with receiver.locked(), self.assertRaisesRegex(ValueError, 'running'):
            self.invoke('install', 'UPDATE')
        with patch.object(u, '_check', side_effect=RuntimeError('preflight')), \
                self.assertRaisesRegex(RuntimeError, 'preflight'):
            self.invoke('install', 'UPDATE')
        self.assertEqual(u._link(self.base, 'current'), self.root)
        self.assertEqual(list(self.root.parent.iterdir()), [self.root])

    def test_switch_restore_and_offline_decoder(self):
        offline = self.root / 'linux/offline'
        offline.mkdir()
        for file in u.OFFLINE:
            (offline / file).write_text(file)
        (offline / 'readsb').chmod(0o700)
        self.assertEqual(self.invoke('install', 'UPDATE')[0], 2)
        active = u._link(self.base, 'current')
        self.assertEqual(u.version(active), FUTURE)
        self.assertTrue(os.access(active / 'linux/offline/readsb', os.X_OK))
        self.assertEqual((active / 'linux/offline/LICENSE').read_text(), 'LICENSE')
        self.assertFalse((active / 'linux/package.py').exists())
        with self.assertRaisesRegex(ValueError, 'newer'):
            u._apply(self.base, self.release, self.data)
        self.assertEqual(self.invoke('rollback', '')[0], 0)
        self.assertEqual(u._link(self.base, 'current'), active)
        self.assertEqual(self.invoke(None, '3', 'ROLLBACK')[0], 0)
        self.assertEqual(u._link(self.base, 'current'), self.root)
        self.assertEqual(self.station.read_text(), '{}')
        # The cached copy must be checked on reinstallation.
        (active / 'linux/unexpected.py').touch()
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.invoke('install', 'UPDATE')
        self.assertEqual(u._link(self.base, 'current'), self.root)

    def test_previous_release_mutation_blocks_restore(self):
        self.invoke('install', 'UPDATE')
        (self.root / 'linux/receiver.py').write_text('pass')
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.invoke('rollback', 'ROLLBACK')
        self.assertEqual(u.version(u._link(self.base, 'current')), FUTURE)

    @unittest.skipIf(os.geteuid() == 0, 'regular Linux user required for installation')
    def test_reopening_setup_after_update_keeps_rollback_and_offline_decoder(self):
        old = self.root / 'linux/receiver.py'
        old.write_text(old.read_text().replace(CURRENT, '0.1.0-beta.4.3', 1))
        offline = self.root / 'linux/offline'
        offline.mkdir()
        for name in u.OFFLINE:
            (offline / name).write_text(name)
        (offline / 'readsb').chmod(0o700)
        data = bundle(prefixed=False, update_version=False)
        release = u.Release(CURRENT, len(data), hashlib.sha256(data).hexdigest())
        u._apply(self.base, release, data)
        active = u._link(self.base, 'current')
        subprocess.run([sys.executable, '-I', '-B', HERE / 'install.py', 'wizard'],
                       env=dict(HOME=str(self.base.parents[2]), PATH='/usr/bin:/bin', LANG='C.UTF-8'),
                       input='q\n', text=True, capture_output=True, timeout=30, check=True)
        self.assertEqual(u._previous(self.base), (active, self.root))
        self.assertTrue(os.access(active / 'linux/offline/readsb', os.X_OK))
        self.invoke('rollback', 'ROLLBACK')
        self.assertEqual(u._link(self.base, 'current'), self.root)

    def test_rejects_external_or_missing_release(self):
        link = self.base / 'current'
        link.unlink()
        link.symlink_to(self.base.parent)
        with self.assertRaisesRegex(ValueError, 'unexpected'):
            self.invoke('install', 'UPDATE')

    def test_interrupted_switch_keeps_both_links(self):
        old_link = self.base / 'previous'
        old_link.symlink_to('releases/' + 'f' * 64)
        replace = os.replace

        def fail_current(source, dest):
            if dest == self.base / 'current':
                raise OSError('interrupted')
            return replace(source, dest)
        with patch.object(os, 'replace', side_effect=fail_current), self.assertRaises(OSError):
            self.invoke('install', 'UPDATE')
        self.assertEqual(u._link(self.base, 'current'), self.root)
        self.assertEqual(str(old_link.readlink()), 'releases/' + 'f' * 64)

    def test_installer_receipt_allows_pre_updater_release(self):
        newer = self.root.parent / ('2' * 64)
        shutil.copytree(self.root, newer)
        u.remember_previous(self.base, newer)
        u._switch(self.base, self.root, newer)
        self.assertEqual(u._previous(self.base), (newer, self.root))


if __name__ == '__main__':
    unittest.main()
