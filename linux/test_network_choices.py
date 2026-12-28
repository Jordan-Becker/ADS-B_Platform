"""Exercise the network menu against a temporary receiver profile."""
from contextlib import ExitStack, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import feeders
import receiver


class NetworkChoiceTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        home = stack.enter_context(TemporaryDirectory())
        stack.enter_context(patch.dict(os.environ, HOME=home))
        self.base = Path(home) / 'receiver'
        self.base.mkdir()
        self.choice = self.base / 'sharing-choice.json'
        stack.enter_context(patch.multiple(receiver, BASE=self.base, SITE=self.base / 'station.json'))
        self.leave = stack.enter_context(patch('community._request', return_value=(None, 0)))
        for target in ('socket.socket', 'subprocess.Popen', 'decoder.probe'):
            stack.enter_context(patch(target, side_effect=AssertionError(target)))

    def menu(self, *answers, setting=None):
        replies = iter(answers)
        output = StringIO()
        with redirect_stdout(output):
            feeders.run(self.base, setting, ask=lambda _: next(replies), say=print, receiver=receiver)
        self.assertEqual(list(replies), [])
        return output.getvalue()

    def test_mixed_selection_keeps_consent_separate_from_external_clients(self):
        receiver.save(receiver.SITE, receiver.DEMO)
        self.menu('1,2,7', 'Hill-7', 'JOIN')
        self.assertEqual(feeders._read(self.base), ['flightaware', 'fr24'])
        self.assertTrue(receiver.sharing('rtl'))
        for mode in ('existing', 'waiting', 'demo', 'stress'):
            self.assertFalse(receiver.sharing(mode), mode)
        with patch.object(feeders, '_stream', return_value='test source'), \
                patch.object(feeders, '_services', return_value={}) as services:
            status = self.menu(setting='status')
        services.assert_called_once_with(['flightaware', 'fr24'])
        for name in ('FlightAware', 'Flightradar24', 'Community Sharing'):
            self.assertIn(name, status)
        self.assertIn('enabled for live USB', status)
        self.menu('1 2', 'SAVE')
        self.assertEqual(feeders._read(self.base), ['flightaware', 'fr24'])
        self.assertFalse(receiver.sharing('rtl'))
        self.assertFalse(receiver.read(self.choice).get('yes'))

    def test_community_only_needs_no_external_port_or_client_checks(self):
        receiver.save(receiver.SITE, receiver.DEMO)
        self.menu('1', 'SAVE')
        self.menu('7', 'Hill-7', 'JOIN')
        self.assertTrue(receiver.sharing('rtl'))
        self.assertFalse(feeders.enabled(self.base))
        with patch.object(receiver, 'free_port', return_value=41234):
            self.assertEqual(receiver.output_port(self.base), 41234)
        with patch.object(feeders, '_stream') as stream, patch.object(feeders, '_services') as services:
            self.assertIn('Community Sharing', self.menu(setting='status'))
        stream.assert_not_called()
        services.assert_not_called()

    def test_choice_before_station_setup_is_only_a_preference(self):
        self.menu('7', 'Hill-7', 'SAVE')
        self.assertEqual(list(self.base.iterdir()), [self.choice])
        self.assertEqual(receiver.read(self.choice), {'yes': True, 'username': 'Hill-7'})
        self.assertFalse(receiver.sharing('rtl'))
        receiver.save(receiver.SITE, receiver.DEMO)
        status = self.menu(setting='status')
        self.assertIn('Community Sharing', status)
        self.assertIn('pending', status)
        self.assertFalse(receiver.sharing('rtl'))

    def test_cancel_preserves_both_choices(self):
        receiver.save(receiver.SITE, receiver.DEMO)
        self.menu('1 7', 'Hill-7', '')
        self.assertEqual(list(self.base.iterdir()), [receiver.SITE])
        self.menu('1 7', 'Hill-7', 'JOIN')
        before = {p: p.read_bytes() for p in self.base.iterdir()}
        self.menu('2', '')
        self.menu('', setting='off')
        self.assertEqual({p: p.read_bytes() for p in self.base.iterdir()}, before)

    def test_saved_name_is_not_public_and_grants_no_legacy_permissions(self):
        receiver.save(receiver.SITE, receiver.DEMO)
        self.menu('7','Hill-7','SAVE')
        self.assertEqual(feeders.saved_username(self.base), 'Hill-7')
        self.assertFalse(receiver.sharing('rtl'))
        self.assertFalse(receiver.community.monitoring(self.base))
        self.assertIn('Cloudflare', self.menu('7','','JOIN'))
        self.assertTrue(receiver.sharing('rtl'))
        self.assertTrue(receiver.community.monitoring(self.base))
        self.assertIn('Cloudflare monitoring approved', self.menu(setting='status'))
        self.assertFalse((self.base/'share-full-v2').exists())
        self.leave.assert_not_called()
        self.menu('7','','SAVE')
        self.leave.assert_called_once()
        self.assertFalse(receiver.sharing('rtl'))
        self.assertFalse(receiver.community.monitoring(self.base))

    def test_username_is_reviewed_and_saved_only_on_approval(self):
        receiver.save(receiver.SITE, receiver.DEMO)
        self.menu('7', 'Q')
        self.assertFalse(self.choice.exists())
        invalid = ['', 'ab', '-radio', '_radio', 'a' * 25, 'with space', '汉字abc', 'a\r\nheader']
        out = self.menu('7', *invalid, '7A_b-c', 'JOIN')
        self.assertEqual(out.count('Enter 3–24 characters.'), len(invalid))
        self.assertIn('7A_b-c', out)
        self.assertIn('operator', out)
        self.assertEqual(receiver.community.username(self.base), '7A_b-c')
        self.assertEqual(feeders.saved_username(self.base), '7A_b-c')
        self.assertIn('7A_b-c', self.menu(setting='status'))
        for file in (self.choice, self.base / receiver.community.CONSENT):
            self.assertFalse(file.stat().st_mode & 0o077)
        self.menu('7', 'New-Name', '')
        self.menu('7', '', 'JOIN')
        self.assertEqual(receiver.community.username(self.base), '7A_b-c')
        self.menu('7', 'New-Name', 'JOIN')
        self.assertEqual(receiver.community.username(self.base), 'New-Name')
        self.menu('0', 'SAVE')
        self.assertFalse((self.base / 'share-full-v2').exists())
        self.assertEqual(feeders.saved_username(self.base), '')

    def test_waiting_preference_never_changes_an_active_upload_label(self):
        receiver.save(receiver.SITE, receiver.DEMO)
        self.menu('7', 'Hill-7', 'JOIN')
        feeders.apply(self.base, ['community'], receiver, pending=True, username='Second-Name')
        self.assertEqual(receiver.community.username(self.base), 'Hill-7')
        self.assertEqual(feeders.saved_username(self.base), 'Second-Name')
        self.assertIn('Pending username', self.menu(setting='status'))
        self.menu('7', '', 'JOIN')
        self.assertEqual(receiver.community.username(self.base), 'Second-Name')

    def test_none_and_off_revoke_both_choices(self):
        receiver.save(receiver.SITE, receiver.DEMO)
        for setting, answers in ((None, ('0', 'SAVE')), ('off', ('CLEAR',))):
            with self.subTest(answers=answers):
                self.menu('1 7', 'Hill-7', 'JOIN')
                self.assertTrue(receiver.sharing('rtl'))
                self.menu(*answers, setting=setting)
                self.assertFalse(feeders.enabled(self.base))
                self.assertFalse(receiver.sharing('rtl'))
                self.assertFalse(receiver.read(self.choice).get('yes'))
                self.assertEqual(receiver.read(receiver.SITE), receiver.DEMO)

    def test_external_plan_cannot_grant_community_permission(self):
        receiver.save(receiver.SITE, receiver.DEMO)
        receiver.save(self.base / feeders.PLAN, {'version': 1, 'providers': ['fr24', 'community']})
        with self.assertRaises(ValueError):
            self.menu(setting='status')
        self.assertFalse(receiver.sharing('rtl'))
        self.assertFalse(self.choice.exists())


if __name__ == '__main__':
    unittest.main()
