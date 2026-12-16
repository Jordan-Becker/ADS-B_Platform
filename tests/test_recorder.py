import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "source" / "recording"))
"""Archive migration, rolling storage, crash recovery and restart tests."""
import gzip
import importlib.util
import json
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import recorder as rec

HERE = Path(rec.__file__).resolve().parent
spec = importlib.util.spec_from_file_location("legacy", HERE / "legacy" / "recorder.py")
legacy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(legacy)
T = int(time.time()//86400*86400-3*86400)


def data(t, count=3):
    aircraft = [dict(hex=f"{i:06x}", type="adsb_icao", seen=0, seen_pos=i,
                lat=40.1203214, lon=-104.56, alt_baro=8000, alt_geom=8110,
                flight=" ABC ", rssi=-21.1, nav_modes=["autopilot", "vnav"],
                gs=222+i, track=160, true_heading=156, version=2, nav_altitude_mcp=22000,
                custom_future_field={"zero":0,"false":False,"other":None},
                mlat=["track"], tisb=["ias"]) for i in range(count)]
    return dict(now=t, aircraft=aircraft)


def glob_core(root):
    return sorted(f for f in root.glob('*/*.json.gz') if 'details' not in f.name)


def wire(first_us, n=8):
    return (struct.pack(">8sQ",b'SWRADIO1',first_us//60_000_000*60_000)
        + b"".join(struct.pack(">I",first_us%60_000_000+i) + b'\x01'*7 + b'\x8d'+b'\x03'*13 for i in range(n)))


def load(path):
    return json.loads(path.read_bytes())


class TestRecorder(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'archive'

    def test_roundtrip(self):
        old=legacy.Archive(self.root,free_reserve=0)
        old.store([legacy.normalize(data(T),T)])
        orig=glob_core(self.root)[0]
        before=orig.read_bytes()
        rec1=rec.Archive(self.root,free_reserve=0)
        for t in (T+60,T+70):
            self.assertTrue(rec1.store([rec.normalize(data(t),t)]))
            self.assertFalse(rec1.store([rec.normalize(data(t),t)]))
        for i,t in enumerate((T+60,T+70)):
            name=orig.parent/f"{t*1000}.json.gz"
            detail=orig.parent/f"{t*1000}.details.json.gz"
            compact=json.loads(gzip.decompress(name.read_bytes()))
            self.assertEqual(compact["frames"],[legacy.normalize(data(t),t)])
            raw=json.loads(gzip.decompress(detail.read_bytes()))
            self.assertEqual(raw["frames"][0][1],{r['hex']: r for r in data(t)['aircraft']})
        self.assertEqual(before,orig.read_bytes())
        day=load(orig.parent/'index.json')
        self.assertEqual(len(day['segments']),3)
        self.assertEqual(len(day['details']),2)
        self.assertNotIn(orig.name, day['details'])
        self.assertEqual(load(self.root/'index.json')['byteLimit'], None)

    def test_reconcile_and_account(self):
        archive=rec.Archive(self.root,free_reserve=0)
        t=T+60
        archive.store([rec.normalize(data(t),t)])
        first=(t+2)*1000000
        payload=wire(first)
        self.assertTrue(archive.store_radio(first,payload))
        self.assertFalse(archive.store_radio(first,payload))
        root=load(self.root/'index.json')
        day=self.root/root['days'][0]
        self.assertEqual(root['radioMessages'],8)
        self.assertEqual(root['bytes'],sum(f.stat().st_size for f in day.glob('*.gz')))
        raw=day/(str(first)+'.radio.gz')
        self.assertEqual(gzip.decompress(raw.read_bytes()),payload)
        (day/'index.json').unlink()
        (self.root/'index.json').unlink()
        radio_only=first+86400*1000000
        archive=rec.Archive(self.root,free_reserve=0)
        self.assertTrue(archive.store_radio(radio_only,wire(radio_only)))
        snapshot_day=day.name
        raw_day=rec.utc_day(radio_only//1000)
        self.assertEqual(load(self.root/'index.json')['days'],[snapshot_day])
        self.assertEqual(load(self.root/'index.json')['radioDays'],[snapshot_day,raw_day])
        self.assertEqual(load(day/'index.json')['radio'],{raw.name:[raw.stat().st_size,8]})
        self.assertEqual(load(self.root/raw_day/'index.json')['segments'],[])
        self.assertEqual(len(load(day/'index.json')['details']),1)
        # A completed core accompanied by a detail file awaiting its final rename.
        detail=next(day.glob('*.details.json.gz'))
        detail.rename(detail.with_name('.pending-'+detail.name))
        (day/'index.json').unlink()
        archive=rec.Archive(self.root,free_reserve=0)
        self.assertTrue(detail.exists())
        self.assertEqual(len(load(day/'index.json')['details']),1)
        broken=day/(str((t+22)*1000000)+'.radio.gz')
        broken.write_bytes(b'not a gzip')
        detail.unlink()
        archive=rec.Archive(self.root,free_reserve=0)
        self.assertNotIn('details',load(day/'index.json'))
        self.assertTrue(broken.exists())
        self.assertEqual(len(load(day/'index.json')['radio']),1)
        self.assertGreater(archive.unreadable_charge,0)

    def test_rolling(self):
        archive=rec.Archive(self.root,free_reserve=0)
        for i in range(5):
            t=T+i*60
            archive.store([rec.normalize(data(t),t)])
            archive.store_radio((t+1)*1000000,wire((t+1)*1000000))
        folder=self.root/rec.utc_day(T*1000)
        text=folder/'notes'; text.write_text("untouched")
        invalid=folder/f'{T*1000000+99}.radio.gz'; invalid.write_bytes(b"not receiver data")
        archive=rec.Archive(self.root,byte_limit=archive.charge(500)*6,free_reserve=0)
        self.assertLessEqual(load(self.root/'index.json')['chargedBytes'],archive.byte_limit)
        day=load(folder/'index.json')
        self.assertLess(len(day.get('radio',{})),5)
        self.assertLess(len(day['segments']),5)
        self.assertTrue((folder/f'{(T+240)*1000}.json.gz').exists())
        self.assertTrue((folder/f'{(T+241)*1000000}.radio.gz').exists())
        self.assertEqual(text.read_text(),"untouched")
        self.assertTrue(invalid.exists())
        # Uncapped recorder also recycles under free-space pressure.
        def free(p):
            occupied=sum(x.stat().st_blocks*512 for x in folder.glob('*.gz'))
            return shutil._ntuple_diskusage(1_000_000,occupied,1_000_000-occupied)
        with patch.object(rec.shutil,'disk_usage', free):
            original=free(self.root).free
            archive=rec.Archive(self.root,free_reserve=original+2048)
            self.assertGreaterEqual(free(self.root).free,original+2048)
        self.assertTrue(invalid.exists())

    def test_closed_cache_and_estimates(self):
        archive=rec.Archive(self.root,free_reserve=0)
        for t in (T,T+86400):
            archive.store([rec.normalize(data(t),t)])
            archive.store_radio(t*1000000,wire(t*1000000))
        archive=rec.Archive(self.root,free_reserve=0)
        with patch.object(rec.Archive, 'reconcile_day', side_effect=AssertionError("unnecessary directory scan")):
            archive=rec.Archive(self.root,free_reserve=0)
        self.assertIsNone(load(self.root/'index.json')['estimatedFullDays'])
        day=rec.utc_day(T*1000)
        entries=[]; details={}; raw={}
        for i in range(1440):
            start=(T+60*i)*1000
            name=f'{start}.json.gz'
            entries.append([start,start+50000,name,1000,6])
            details[name]=2000
            raw[f'{start*1000}.radio.gz']=[99000,1000]
        archive.update_summary(day,entries,details,{})
        archive.publish_root()
        self.assertIsNone(load(self.root/'index.json')['estimatedFullDays'])
        archive.update_summary(day,entries,details,raw)
        archive.publish_root()
        info=load(self.root/'index.json')
        self.assertGreaterEqual(info['combinedSampledHours'],24)
        self.assertGreater(info['estimatedFullDays'],0)
        self.assertAlmostEqual(info['estimatedFullDays'],info['usableArchiveBytes']/(1440*(archive.charge(99000)+archive.charge(1000)+archive.charge(2000))),delta=0.1)

    def test_socket_to_disk(self):
        now=time.time()
        src=Path(self.tmp.name)/"aircraft.json"; src.write_text(json.dumps(data(now)))
        args=SimpleNamespace(archive=self.root,source=src,sample_seconds=1,free_reserve=0,byte_limit=None,
                             once=False,no_radio=False)
        stop=threading.Event()
        radio=rec.radio_module()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0)); listener.listen(); listener.settimeout(5)
            capture=radio.Capture(port=listener.getsockname()[1],retry_s=0.01)
            failures=[]
            def run():
                try: rec.run(args,stop)
                except Exception as err: failures.append(err)
            with patch.object(radio,'Capture',return_value=capture):
                thread=threading.Thread(target=run);thread.start()
                try:
                    client,_=listener.accept()
                    with client:
                        frame=bytes.fromhex('000000000123')+b'\x77'+b'\x8d'+bytes(range(13))
                        client.sendall((b'\x1a3'+frame)*103)
                        deadline=time.monotonic()+3
                        while capture.status()['receivedMessages']<103 and time.monotonic()<deadline:
                            time.sleep(.025)
                        self.assertEqual(capture.status()['receivedMessages'],103)
                finally:
                    stop.set(); thread.join(6)
            self.assertFalse(failures)
            self.assertFalse(thread.is_alive())
        info=load(self.root/'index.json')
        self.assertEqual(info['radioMessages'],103)
        self.assertEqual(info['radioStatus']['storageDroppedMessages'],0)
        rawpath=next(self.root.glob('*/*.radio.gz'))
        records=gzip.decompress(rawpath.read_bytes())[16:]
        self.assertEqual([records[i+4:i+25] for i in range(0,len(records),25)],[frame]*103)
        self.assertEqual(len(glob_core(self.root)),1)

    def test_executable(self):
        src=Path(self.tmp.name)/"aircraft.json"
        now=time.time()
        document=data(now)
        document["aircraft"][0]["rssi"]=float("nan")
        src.write_text(json.dumps(document))
        prog=[sys.executable,"-I",str(HERE/"recorder.py"),"--free-reserve","0","--source",str(src),"--archive",str(self.root)]
        subprocess.run(prog+["--once"],check=True,capture_output=True,timeout=8)
        path=next(self.root.glob('*/*.details.json.gz'))
        self.assertIsNone(json.loads(gzip.decompress(path.read_bytes()))["frames"][0][1]["000000"]["rssi"])
        # Isolated service can import its sibling radio module even if the local output is down.
        process=subprocess.Popen(prog+["--sample-seconds","1"],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            time.sleep(1)
            self.assertIsNone(process.poll())
        finally:
            process.terminate()
            _,stderr=process.communicate(timeout=8)
        self.assertEqual(process.returncode,0,stderr)
        info=load(self.root/'index.json')
        self.assertIn('storageDroppedMessages',info['radioStatus'])
        self.assertTrue(glob_core(self.root))


if __name__=='__main__':unittest.main()
