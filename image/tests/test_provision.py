"""Run on a temporary filesystem. Never touch a real station."""
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import configure
import partition

class SetupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root/'var/lib/adsb-setup'
        self.config = self.root/'etc/adsb-platform'
        self.code = self.state/'code'
        self.boot = self.root/'boot/firmware/adsb-code.txt'
        self.site = dict(lat=12.5,lon=-1.5,agl_ft=30,elev_ft=10,tz='UTC')
        mock = patch.object(os,'sync')
        mock.start()
        self.addCleanup(mock.stop)
    def prepare(self):
        configure.prepare(self.root, (os.getuid(),os.getgid()))
    def test_new_code(self):
        self.prepare()
        value = self.code.read_text()
        self.assertRegex(value, r'^[0-9A-F]{16}\n$')
        self.assertEqual(self.code.stat().st_mode & 0o777,0o600)
        self.prepare()
        self.assertEqual(self.code.read_text(),value)
    def test_setup(self):
        self.boot.parent.mkdir(parents=True)
        self.boot.write_text('AB1234567890CDEF')
        self.prepare()
        self.assertFalse(self.boot.exists())
        self.assertEqual(self.code.read_text().strip(),'AB1234567890CDEF')
        pending = self.state/'station.json'
        pending.write_text(json.dumps(self.site))
        configure.apply(self.root)
        self.assertFalse(self.code.exists() or pending.exists())
        self.assertTrue((self.config/'configured').exists())
        self.assertFalse((self.config/'share-enabled').exists())
        self.assertFalse((self.config/'feeder-plan.json').exists())
        self.assertEqual((self.config/'readsb.env').read_text(),'LAT=12.50000000\nLON=-1.50000000\n')
        web = self.root/'opt/adsb-platform/current/web'
        self.assertEqual(sum(f.is_symlink() for f in web.rglob('*')),7)
        self.assertEqual((web/'spotter-data').readlink(),Path('/run/adsb-spotter'))
        self.assertTrue((web.parent/'spotter/spotter.py').is_file())
        self.assertFalse((web/'observations.sqlite3').exists())
        self.assertTrue((self.root/'opt/adsb-platform-replay/recorder.py').exists())
        self.assertIn('12.5',(web/'station.js').read_text())
        self.assertNotIn('AB1234567890CDEF',(web/'station.js').read_text())
        self.assertFalse((self.root/'run/issue.d/90-adsb.issue').exists())
    def test_sharing_enabled_separate_from_site(self):
        self.prepare()
        clients = ['flightaware','adsbx','planefinder']
        (self.state/'station.json').write_text(json.dumps(dict(self.site,share=True,username='Sky-A_2',providers=clients)))
        configure.apply(self.root)
        flag = self.config/'share-enabled'
        self.assertEqual(flag.read_text(), 'Sky-A_2\n')
        self.assertEqual(flag.stat().st_mode & 0o777, 0o600)
        plan = self.config/'feeder-plan.json'
        self.assertEqual(json.loads(plan.read_text()), {'version':1, 'providers':clients})
        self.assertEqual(plan.stat().st_mode & 0o777, 0o644)
        self.assertEqual(json.loads((self.config/'station.json').read_text()),self.site)
        web = (self.root/'opt/adsb-platform/current/web/station.js').read_text()
        self.assertNotIn('"share"', web)
        self.assertNotIn('Sky-A_2', web)
        self.assertNotIn('providers', web)
    def test_invalid_names(self):
        self.prepare()
        for invalid in (None, 1, 'A', '_test', 'space x', 'a'*25, {}, [], 'Case\n'):
            (self.state/'station.json').write_text(json.dumps(dict(self.site,share=True,username=invalid)))
            with self.assertRaises(ValueError):
                configure.apply(self.root)
            self.assertFalse((self.config/'share-enabled').exists())
        for choice in (dict(share=True),dict(share=False,username='Accidental')):
            (self.state/'station.json').write_text(json.dumps(dict(self.site,**choice)))
            with self.assertRaises(ValueError):
                configure.apply(self.root)
            self.assertFalse((self.config/'configured').exists())
    def test_providers_without_sharing(self):
        self.prepare()
        clients = ['fr24','radarbox','airplaneslive']
        (self.state/'station.json').write_text(json.dumps(dict(self.site, providers=clients)))
        configure.apply(self.root)
        self.assertEqual(json.loads((self.config/'feeder-plan.json').read_text()),
                         {'version':1, 'providers':clients})
        self.assertFalse((self.config/'share-enabled').exists())
        self.assertTrue((self.config/'configured').exists())
    def test_invalid_providers_never_authorize_sharing(self):
        self.prepare()
        for invalid in (None, True, 'fr24', {}, ['fr24','fr24'], [None], [{}], [[]],
                        ['share'], ['community'], ['unknown'], ['fr24','key']):
            (self.state/'station.json').write_text(json.dumps(dict(self.site,share=True,username='Skywatch',providers=invalid)))
            with self.assertRaises(ValueError):
                configure.apply(self.root)
            for path in ['share-enabled','feeder-plan.json','configured']:
                self.assertFalse((self.config/path).exists())
    def test_sharing_disabled_after_interrupted_apply(self):
        self.prepare()
        self.config.mkdir(parents=True)
        (self.config/'share-enabled').write_text('1\n')
        (self.config/'feeder-plan.json').write_text('{"version":1,"providers":["fr24"]}')
        (self.state/'station.json').write_text(json.dumps(dict(self.site,share=False)))
        configure.apply(self.root)
        self.assertFalse((self.config/'share-enabled').exists())
        self.assertFalse((self.config/'feeder-plan.json').exists())
        self.assertTrue((self.config/'configured').exists())
    def test_sharing_invalid_types(self):
        self.prepare()
        for invalid in (1,0,None,"yes","true","no",[],{}):
            (self.state/'station.json').write_text(json.dumps(dict(self.site,share=invalid)))
            with self.assertRaises(ValueError):
                configure.apply(self.root)
            self.assertFalse((self.config/'share-enabled').exists())
            self.assertFalse((self.config/'configured').exists())
    def test_wrong_settings(self):
        self.prepare()
        for bad in [{'remote':{}},{'lat':'x'},{'lon':float('nan')},{'tz':'../UTC'}]:
            (self.state/'station.json').write_text(json.dumps({**self.site, **bad}))
            with self.assertRaises(ValueError):
                configure.apply(self.root)
            self.assertFalse((self.config/'configured').exists())
    def test_reject_link(self):
        self.prepare()
        (self.state/'station.json').symlink_to(self.code)
        with self.assertRaises(OSError):
            configure.apply(self.root)
    def test_mbr(self):
        mbr=bytearray(512)
        mbr[510:]=b'\x55\xaa'
        for num, kind, offset, length in [(0,0x0c,8192,8192),(1,0x83,16384,2048)]:
            idx=446+num*16
            mbr[idx+4]=kind
            struct.pack_into('<II',mbr,idx+8,offset,length)
        self.assertEqual(partition.root_sectors(mbr,18432,32768),16384)
        mbr[478+4]=0x83
        with self.assertRaises(ValueError):
            partition.root_sectors(mbr,18432,32768)
