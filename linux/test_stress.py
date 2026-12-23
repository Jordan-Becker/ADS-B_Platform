"""Fast clock tests for the endurance monitor. Integration tests use wall time and real readsb."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import os
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stress


class TrialTest(unittest.TestCase):
    def test_usb_rehearsal_never_scans_a_device(self):
        with patch('decoder.usb_devices', side_effect=AssertionError):
            self.assertTrue(stress.usb_practice())

    def test_feeder_output_requires_explicit_plan(self):
        import receiver
        with TemporaryDirectory() as folder, patch('receiver.free_port', side_effect=[30005,41234]), \
                patch('feeders.require_port') as check:
            base = Path(folder)
            self.assertEqual(receiver.output_port(base), 41234)
            check.assert_not_called()
            (base / 'feeder-plan.json').write_text('{"version":1,"providers":["fr24"]}')
            self.assertEqual(receiver.output_port(base), 30005)
            check.assert_called_once_with()
            check.side_effect=ValueError('occupied')
            with self.assertRaisesRegex(ValueError,'occupied'):
                receiver.output_port(base)

    def exercise(self, fault=None):
        moment = 0
        status = {}
        root = {}
        archive = Path('archive')
        files = dict(archive=archive, events=Path('events'), telemetry=Path('telemetry'))

        def read(path):
            if path == archive / 'index.json':
                return root
            if path == archive / 'today/index.json':
                return dict(radio={'100000.radio.gz': [1, 4],  # prior session
                                   '2000000.radio.gz': [1, moment*2000 - int(fault == 'loss')]})
            if path == files['events'] / 'index.json':
                return dict(latest=[dict(hex='abc123',kind='emergency',ts=11,ended_ts=31)])
            return dict(ts=moment + 1)

        with patch.object(stress.time, 'monotonic', side_effect=lambda: moment), \
                patch.object(stress.time, 'time', side_effect=lambda: moment + 1), \
                patch.object(stress, 'memory', side_effect=lambda _: 275 if fault=='growth' and moment>=300 else 110), \
                patch.object(stress, 'stored', return_value=(True, True)), redirect_stdout(StringIO()):
            trial = stress.Trial(500, 3600, dict(status='passed'), True, 1, read)
            for moment in range(0, 3601, 5):
                if fault == 'gap' and 120 < moment < 160:
                    continue
                if moment == 40:
                    trial.reset_at = 41
                    trial.info['restarts'] = 1
                status.update(receivedMessages=moment*2000, bufferDroppedMessages=int(fault=='drop' and moment==100))
                root.update(radioDays=['today'], radioStatus=status, last=moment*1000)
                doc = dict(aircraft=500, sharing=False, processes={'decoder':True}, checks={
                    name:True for name in ('Receiver', 'Collector','Event monitor','Radio archive','Playback')})
                state = trial.update(doc, files, {})
                if moment < 3600:
                    self.assertFalse(state['passed'])
            return trial.finalize(archive)

    def test_saved_report_is_valid_and_never_replaces_another(self):
        doc = dict(passed=False, test=dict(stage='stopped'))
        with TemporaryDirectory() as root, patch.dict(os.environ, {'ADSB_TEST_DIR':root}), redirect_stdout(StringIO()):
            stress.export_windows(doc)
            stress.export_windows(doc)
            copies = list(Path(root).glob('*.json'))
            self.assertEqual(len(copies), 2)
            for copy in copies:
                self.assertEqual(json.loads(copy.read_bytes()), doc)

    def test_one_hour_clock_and_session_boundary(self):
        doc = self.exercise()
        self.assertTrue(doc['passed'])
        self.assertEqual(doc['recorded_messages'], 7200000)
        self.assertEqual(doc['test']['samples'], 721)
        self.assertEqual(len(doc['test']['memory_log']), 61)

    def test_failures_do_not_become_passes(self):
        for fault in ('gap','drop','growth','loss'):
            with self.subTest(fault=fault):
                doc = self.exercise(fault)
                self.assertFalse(doc['passed'])
                self.assertTrue(doc['test']['health_issues'])
                self.assertEqual(doc['test']['stage'], 'failed')


if __name__ == '__main__':
    unittest.main()
