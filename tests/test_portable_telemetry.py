"""Exercise the dashboard collector on different virtual Linux hosts."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
import build


class PortableTelemetry(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        app = build.stage(dict(lat=40, lon=-105, tz="UTC", agl_ft=10, elev_ft=20), self.tmp/'stage')
        with patch.object(sys, 'path', [str(app), *sys.path]), patch.dict(sys.modules):
            import collector
        self.c = collector
        self.c.RUN = self.c.STATE = self.tmp

    def put(self, name, text):
        p = self.tmp/name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def test_sensor_sources(self):
        c = self.c
        def temp():
            return c.cpu_temperature(c.temperature_inputs(self.tmp))
        self.put('thermal/thermal_zone0/type', 'acpitz')
        self.put('thermal/thermal_zone0/temp', '78000')
        self.put('hwmon/hwmon0/name', 'nvme')
        self.put('hwmon/hwmon0/temp1_input', '91000')
        self.assertIsNone(temp())
        self.put('thermal/thermal_zone2/type', 'cpu-thermal')
        self.put('thermal/thermal_zone2/temp', '47350')
        self.assertEqual(temp(), 47.35)
        self.put('thermal/thermal_zone2/temp', '-273150')
        self.assertIsNone(temp())
        self.put('hwmon/hwmon3/name', 'k10temp')
        self.put('hwmon/hwmon3/temp1_label', 'Tctl')
        self.put('hwmon/hwmon3/temp1_input', '81100')
        self.put('hwmon/hwmon3/temp2_label', 'Tdie')
        self.put('hwmon/hwmon3/temp2_input', '60300')
        self.assertEqual(temp(), 60.3)
        self.put('hwmon/hwmon1/name', 'coretemp')
        self.put('hwmon/hwmon1/temp1_label', 'Package id 0')
        self.put('hwmon/hwmon1/temp1_input', '70400')
        self.assertEqual(temp(), 70.4)

    def test_simulation_without_sensors(self):
        c = self.c
        now = 1797292800
        # /proc/stat includes all logical processors. Total and idle counters
        # advance proportionally in a second reading.
        def proc(t):
            return '\n'.join(f"cpu{i} {t} 0 0 {t*3}" for i in ['', *range(32)])
        with (patch.dict(os.environ, ADSB_PLATFORM_EXPECT_USB='0'),
              patch.object(c, 'read_file', return_value='') as read,
              patch.object(c, 'temperature_inputs', return_value=[]),
              patch.object(c, 'fan_reading', side_effect=AssertionError),
              patch.object(c, 'throttle_flags', side_effect=AssertionError),
              patch.object(c, 'rtl_present', side_effect=AssertionError)):
            host = c.Health()
            for t in (1, 2):
                read.side_effect = lambda name: proc(t) if name == '/proc/stat' else ''
                info = host.sample(now + t)
        self.assertEqual(len(info['cores']), 32)
        self.assertEqual(info['cores'][-1], dict(id=31, pct=25, ghz=None))
        for key in ['temp_c', 'throttle', 'fan', 'usb']:
            self.assertIsNone(info[key])
        db = c.create_db()
        self.addCleanup(db.close)
        archive = c.Archive(db, now)
        for t in (0, 360):
            report = archive.insights.sample(now+t, info, dict(fresh=True), [])
            for name in ('unknown', 'pending', 'active'):
                self.assertFalse(report[name])

    def test_pi_probes_enabled(self):
        c = self.c
        with (patch.dict(os.environ, ADSB_PLATFORM_EXPECT_USB='1'),
              patch.object(c, 'read_file', side_effect=lambda p: 'Raspberry Pi 3 Model B Plus' if str(p).endswith('/model') else ''),
              patch.object(c, 'dt_fan_spec', return_value={}),
              patch.object(c, 'fan_reading', return_value={'state':'commanded_on'}),
              patch.object(c, 'throttle_flags', return_value={'current':[]}),
              patch.object(c, 'rtl_present', return_value=True)):
            info = c.Health().sample(1797292800)
        self.assertTrue(info['usb'])
        self.assertEqual(info['fan']['state'], 'commanded_on')
        self.assertEqual(info['throttle']['current'], [])

    def test_extra_cpu_history_survives_changes(self):
        c = self.c
        now = 1797292800
        db = c.create_db()
        self.addCleanup(db.close)
        def minute(archive, t, core):
            archive.record(t, {'cores':[dict(id=core, pct=20., ghz=1.5)]},
                           {'farthest':None, 'rtl_agc_pct':0, 'gain_db':37.2})
            archive.close_bucket(t+60)
        minute(c.Archive(db, now), now, 0)
        minute(c.Archive(db, now+60), now+60, 31)
        minute(c.Archive(db, now+120), now+120, 7)
        doc = json.loads((self.tmp/'history.json').read_text())
        columns = doc['fields']
        self.assertEqual(columns[:len(c.FIELDS)], [*c.public_columns(c.FIELDS),c.DROP_FIELD])
        self.assertEqual(len(columns), len(c.FIELDS)+4)
        self.assertTrue(all(len(row)==len(columns) for row in doc['rows']))
        rows = [dict(zip(columns,row)) for row in doc['rows']]
        self.assertEqual([r['gain_db'] for r in rows], [37.2]*3)
        self.assertEqual([r['core31_pct'] for r in rows], [None,20,None])
        self.assertEqual([r['core7_ghz'] for r in rows], [None,None,1.5])


if __name__ == '__main__':
    unittest.main()
