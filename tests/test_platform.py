"""Offline regression tests for the development build. All data is synthetic."""
from pathlib import Path
from tempfile import TemporaryDirectory
import base64
import contextlib
import importlib.util
import io
import json
import re
import subprocess
import sys
import unittest
from xml.etree.ElementTree import fromstring

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import build

class TestPlatform(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp=Path(tmp.name)
        self.site=json.loads((ROOT/'station.example.json').read_bytes())

    def test_invalid_settings(self):
        for change in [{'lat':91},{'lon':181},{'tz':'Etc/invalid-zone'},{'lat':True},{'agl_ft':-1},
                       {'tz':'../UTC'},{'unexpected':1},{'remote':{'a':'ftp://example.invalid/'}}]:
            with self.assertRaises(ValueError):
                build.validate({**self.site,**change})

    def test_custom_location(self):
        config={**self.site,'lat':-33.25,'lon':179.95,'tz':'Pacific/Auckland','mlat_name':'DEMO-ONLY'}
        main=build.stage(config,self.temp/'out')
        with self.assertRaises(ValueError):build.stage(config,self.temp/'out')
        code="""import event_core as e, collector as c, observer, airplanes_status
assert c.SITE['lat']==-33.25 and c.SITE['lon']==179.95
assert e.EventLog(':memory:').origin==(-33.25,179.95)
assert c.range_bearing(-33.25,179.95)[0]==0
assert 4<c.range_bearing(-33.25,-179.95)[0]<6
assert c.LOCAL.key=='Pacific/Auckland'
assert airplanes_status.STATION_NAME=='DEMO-ONLY'
"""
        subprocess.run([sys.executable,'-B','-c',code],cwd=main,check=True)
        web=main/'web'
        self.assertNotIn('DEMO-ONLY',''.join(p.read_text(encoding='utf8') for p in web.glob('*') if p.is_file()))
        self.assertIn('Pacific/Auckland',(web/'flight-assets.js').read_text(encoding='utf8'))
        self.assertIn('Pacific/Auckland',(web/'station.js').read_text(encoding='utf8'))
        self.assertIn('Pacific/Auckland',(web/'index.html').read_text(encoding='utf8'))
        map_bytes=(web/'replay-region.svg').read_bytes()
        self.assertIn(base64.b64encode(map_bytes),(web/'flight-assets.js').read_bytes())
        self.assertIn('<path',map_bytes.decode())
        fromstring(map_bytes)

    def test_links_and_dependencies(self):
        out=self.temp/'test'
        app=build.stage(self.site,out)
        web=app/'web'
        html=(web/'index.html').read_text(encoding='utf8')
        self.assertEqual(len(re.findall(r'<section id="page-',html)),9)
        for name in re.findall(r'(?:src|href|data-worker)="([^/?" ]+\.(?:css|js))',html):
            self.assertTrue((web/name).is_file(),name)
        self.assertEqual(len(json.loads((out/'runtime-links.json').read_bytes())),6)
        units=list((out/'etc/systemd/system').glob('*.service'))
        self.assertEqual(len(units),3)
        for service in units:
            exe=re.search(r'^ExecStart=.* (/opt/\S+\.py)$',service.read_text(),re.M)
            self.assertTrue(exe)
            self.assertTrue((out/exe[1][1:]).is_file())
        self.assertTrue((out/'opt/adsb-platform-replay/radio.py').is_file())

    def test_regional_layers(self):
        geo=self.temp/'maps'
        geo.mkdir()
        data={'50m_admin_1_states_provinces_lines':('LineString',[[-105.25,40],[-105.05,40.5]]),
              '50m_lakes':('Polygon',[[[-105.1,40],[-105,40.25],[-105,40],[-105.1,40]]]),
              '50m_rivers_lake_centerlines':('MultiLineString',[[[-105,40.1],[-105.5,40]]]),
              '10m_populated_places_simple':('Point',[-102,41])}
        for layer,(typ,coords) in data.items():
            feature={'geometry':{'type':typ,'coordinates':coords},'properties':{'name':'Test & Place','pop_max':500000}}
            (geo/('ne_'+layer+'.geojson')).write_text(json.dumps({'features':[feature]}))
        main=build.stage(self.site,self.temp/'maprun',geo)
        img=(main/'web/replay-region.svg').read_bytes()
        fromstring(img)
        self.assertIn(b'Test &amp; Place',img)
        self.assertIn(base64.b64encode(img),(main/'web/flight-assets.js').read_bytes())

    def test_emergency_status(self):
        main=build.stage(self.site,self.temp/'run')
        subprocess.run([sys.executable,'-B','-c',EVENT_TEST],cwd=main,check=True)

    def test_fan_simulation(self):
        path=ROOT/'source/system/optional-pi3/pi24-fan-control.py'
        spec=importlib.util.spec_from_file_location('pi_fan',path)
        fan=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fan)
        check_fan(fan)

def check_fan(fan):
    f=fan.FanPI()
    assert f.command(49000,49000,0,1)==0
    assert f.command(50000,50000,0,1)==100
    assert 50<=f.command(50000,50000,100,1)<=100
    assert f.command(62000,40000,0,1)==100
    assert f.command(None,None,0,1)==100
    assert f.command(44000,44000,50,1)==0
    f=fan.FanPI()
    with contextlib.redirect_stdout(io.StringIO()):
        for _ in range(900):f.command(63000,61000,100,1)
        assert f.target_milli==50000
        f.command(63000,61000,100,1)
        assert f.target_milli==55000
        for _ in range(1900):f.command(63000,62000,100,1)
        assert f.target_milli==60000

EVENT_TEST="""
from event_core import EventLog
t=1765324800
log=EventLog(':memory:')
def sample(i,priority):
    ac={'hex':'abc123','flight':'TEST124','type':'adsb_icao','seen':0,'squawk':'1200','emergency':priority}
    log.observe({'now':t+i,'aircraft':[ac]},wall=t+i)
sample(0,'lifeguard')
sample(4,'lifeguard')
sample(7,'none')
sample(16,'none')
assert log.latest()[0]['ended_ts'] is None
sample(17,'none')
row=log.latest()[0]
assert row['ended_ts']==t+17 and row['squawk']=='1200' and row['label']=='Lifeguard / medical'
assert log.summary()['total']==1
log.close()
"""
if __name__=='__main__':unittest.main()
