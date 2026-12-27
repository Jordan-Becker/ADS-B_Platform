"""Run every installer operation against temporary paths and a fake systemd."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import install_pi as pi
else:
    import install_pi as pi


TOKEN = 'ab' * 32
CONFIG = {'url': 'https://test-service.sample.workers.dev', 'token': TOKEN}
SENDER = b'# dummy sender for test only'


class InstallerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        unit = self.work / 'system' / pi.NAME
        link = unit.parent / 'multi-user.target.wants' / pi.NAME
        link.parent.mkdir(parents=True)
        for parent in (unit.parent, link.parent):
            parent.chmod(0o755)
        run = self.work / 'run'
        run.mkdir()
        self.calls = []
        self.failed_action = None
        self.active = False
        self.vendor = False
        self.override = False
        for changes in (patch.multiple(pi, UNIT=unit, LINK=link, ROOT=self.work / 'monitor',
                                       RUN=run, OWNER_UID=os.geteuid()),
                        patch.object(pi.subprocess, 'run', self.command), patch.object(pi.time, 'sleep'),
                        patch('sys.stdout', io.StringIO())):
            changes.start()
            self.addCleanup(changes.stop)

    def command(self, args, **kwargs):
        self.assertTrue(kwargs['check'])
        self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)
        self.assertNotIn(TOKEN, repr(args))
        self.assertNotIn(SENDER.decode(), repr(args))
        args = list(args)
        binary = args.pop(0)
        result = b''
        if binary == '/usr/bin/systemd-run':
            action = 'test'
            self.assertIn('--property=DynamicUser=yes', args)
            self.assertIn('--once', args[-1])
            files = [Path(a.split(':', 1)[1]) for a in args if a.startswith('--property=LoadCredential=')]
            self.assertEqual([p.name for p in files], list(pi.FILES))
            for p in files:
                self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
                self.assertEqual(p.parent.parent, pi.RUN)
            result = b'PASS - Worker acknowledged the heartbeat.\n'
        else:
            self.assertEqual(binary, '/usr/bin/systemctl')
            action = args[2]
            if action != 'daemon-reload':
                self.assertEqual(args[-1], pi.NAME)
            if action == 'show':
                fragment = '/vendor/other.service' if self.vendor else str(pi.UNIT) if pi.UNIT.exists() else ''
                result = (f'LoadState={"loaded" if fragment else "not-found"}\n'
                          f'FragmentPath={fragment}\nActiveState={"active" if self.active else "inactive"}\n'
                          f'DropInPaths={"/etc/other.conf" if self.override else ""}\n').encode()
            elif action == 'restart':
                self.assertTrue(pi.UNIT.is_file())
                self.active = True
            elif action == 'stop':
                self.active = False
            else:
                self.assertIn(action, ('daemon-reload', 'is-active'))
        self.calls.append(action)
        if action == self.failed_action:
            self.failed_action = None
            raise subprocess.CalledProcessError(1, args, stderr=TOKEN.encode())
        return subprocess.CompletedProcess(args, 0, stdout=result)

    def install(self, config=CONFIG):
        pi.apply_change((SENDER, json.dumps(config).encode()))

    def snapshot(self):
        return {p.relative_to(self.work): os.readlink(p) if p.is_symlink() else p.read_bytes()
                for p in self.work.rglob('*') if p.is_file() or p.is_symlink()}

    def test_install_upgrade_and_remove(self):
        other = pi.UNIT.with_name('readsb.service')
        other.write_text('leave this alone')
        original = self.snapshot()
        self.install()
        self.assertEqual(self.calls, ['show', 'test', 'daemon-reload', 'restart', 'is-active'])
        self.assertTrue(self.active)
        self.assertEqual(pi.LINK.resolve(), pi.UNIT)
        unit = pi.UNIT.read_text()
        for directive in ('DynamicUser=yes', 'LoadCredential=receiver.json:', 'ProtectSystem=strict',
                          'SystemCallFilter=~listen accept accept4', '--config %d/receiver.json'):
            self.assertIn(directive, unit)
        self.assertNotIn(TOKEN, unit)
        self.assertNotIn('--once', unit)
        old, = pi.ROOT.iterdir()
        self.assertEqual(json.loads((old / 'receiver.json').read_bytes()), CONFIG)
        self.assertEqual(stat.S_IMODE((old / 'receiver.json').stat().st_mode), 0o600)
        updated = dict(CONFIG, aircraft_path='/run/readsb/aircraft.json')
        self.install(updated)
        new, = pi.ROOT.iterdir()
        self.assertFalse(old.exists())
        self.assertEqual(json.loads((new / 'receiver.json').read_bytes()), updated)
        self.calls.clear()
        pi.apply_change(None)
        self.assertEqual(self.calls, ['show', 'stop', 'daemon-reload'])
        self.assertFalse(self.active)
        self.assertFalse(pi.ROOT.exists())
        self.assertEqual(original, self.snapshot())
        pi.apply_change(None)
        self.assertEqual(original, self.snapshot())

    def test_failed_preflight_changes_nothing(self):
        self.failed_action = 'test'
        with self.assertRaises(pi.Failure) as error:
            self.install()
        self.assertNotIn(TOKEN, str(error.exception))
        self.assertEqual(self.calls, ['show', 'test'])
        self.assertEqual(self.snapshot(), {})
        self.assertFalse(pi.ROOT.exists())

    def test_first_install_rolls_back(self):
        for action in ('daemon-reload', 'restart', 'is-active'):
            with self.subTest(action=action), self.assertRaises(pi.Failure):
                self.failed_action = action
                self.install()
            self.assertFalse(self.active)
            self.assertEqual(self.snapshot(), {})
            self.assertFalse(pi.ROOT.exists())

    def test_update_and_remove_restore_previous_service(self):
        self.install()
        before = self.snapshot()
        for action, remove in (('restart', False), ('is-active', False), ('daemon-reload', True)):
            with self.subTest(action=action, remove=remove), self.assertRaises(pi.Failure):
                self.failed_action = action
                if remove:
                    pi.apply_change(None)
                else:
                    self.install(dict(CONFIG, token='cd' * 32))
            self.assertTrue(self.active)
            self.assertEqual(before, self.snapshot())

    def test_preserve_inactive_disabled_state_on_error(self):
        self.install()
        pi.LINK.unlink()
        self.active = False
        before = self.snapshot()
        self.failed_action = 'restart'
        with self.assertRaises(pi.Failure):
            self.install()
        self.assertFalse(self.active)
        self.assertEqual(self.snapshot(), before)

    def test_interrupted_restart_restores_previous_revision(self):
        self.install()
        before = self.snapshot()
        with patch.object(pi.time, 'sleep', side_effect=KeyboardInterrupt), self.assertRaises(pi.Failure):
            self.install(dict(CONFIG, token='cd' * 32))
        self.assertTrue(self.active)
        self.assertEqual(self.snapshot(), before)

    def test_foreign_unit_and_paths(self):
        self.vendor = True
        with self.assertRaises(pi.Failure):
            self.install()
        self.vendor = False
        for path in (pi.UNIT, pi.LINK, pi.ROOT):
            path.symlink_to(self.work / 'unrelated')
            before = self.snapshot()
            for files in (None, (SENDER, b'{}')):
                with self.assertRaises(pi.Failure):
                    pi.apply_change(files)
            self.assertEqual(before, self.snapshot())
            path.unlink()
        self.assertEqual(set(self.calls), {'show'})

    def test_modified_installation_is_untouched(self):
        self.install()
        self.calls.clear()
        self.override = True
        with self.assertRaises(pi.Failure):
            self.install()
        self.override = False
        old, = pi.ROOT.iterdir()
        for path in (pi.UNIT, old / 'sender.py', old / 'receiver.json', old / 'manifest'):
            original = path.read_bytes()
            path.write_bytes(original + b'edited')
            before = self.snapshot()
            with self.assertRaises(pi.Failure):
                pi.apply_change(None)
            self.assertEqual(before, self.snapshot())
            path.write_bytes(original)
        self.assertEqual(set(self.calls), {'show'})

    def test_driver_does_not_expose_secrets(self):
        out = io.StringIO()
        with patch.object(pi.os, 'geteuid', return_value=0), patch.object(pi.os, 'umask'), \
                patch.multiple(pi, create=True, CONFIG=CONFIG, SENDER=SENDER), redirect_stdout(out):
            self.failed_action = 'test'
            self.assertEqual(pi.main(), 1)
            with patch.object(pi, 'REMOVE', True, create=True):
                self.assertEqual(pi.main(), 0)
        self.assertNotIn(TOKEN, out.getvalue())
        self.assertEqual(self.calls, ['show', 'test', 'show'])


if __name__ == '__main__':
    unittest.main()
