"""Incremental archive and record index tests. No external services."""
import unittest, tempfile, sys, json, gzip, hashlib
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'source/spotter'))
import spotter as sp, indexer as ix
sys.path.pop(0)
SITE = ix.Station(40, -105, 'UTC')
T=int(datetime(2026,12,18,18,tzinfo=timezone.utc).timestamp())*1000

def save(path,doc):
    path.parent.mkdir(parents=True,exist_ok=True)
    body=json.dumps(doc).encode()
    path.write_bytes(gzip.compress(body) if path.suffix=='.gz' else body)

def row(h='a00001',i=0,alt=17000,gs=360):
    return [h,'TST'+h[1:],40+(i*gs/21614),-105,alt,gs,0,.2,.2,'adsb']

class TestSpotterIndex(unittest.TestCase):
    def setUp(self):
        work=tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root=Path(work.name)
        self.site=SITE
        self.archive=self.root/'archive'
        self.reg=ix.Registry([self.root/'empty'])
        self.entries=[]
        self.publish()
        self.now=T//1000+ix.DAY//1000*2
        self.db=None
        self.addCleanup(self.close)

    def close(self):
        if self.db is not None:self.db.close()
        self.db=None

    def reopen(self):
        self.close()
        self.db=sp.connect(self.root)

    def segment(self,when,lines):
        frames=[[when+i*10000,lines[i]] for i in range(len(lines))]
        name=str(when)+'.json.gz'
        date=datetime.fromtimestamp(when/1000,timezone.utc).date().isoformat()
        p=self.archive/date/name
        save(p,dict(version=1,fields=ix.F,frames=frames))
        self.entries.append((when,frames[-1][0],p,None))
        self.publish()
        return p

    def publish(self):
        catalogs={}
        self.entries.sort()
        for start,end,p,_ in self.entries:
            d=p.parent.name
            catalogs.setdefault(d,[]).append([start,end,p.name])
        for d,segments in catalogs.items(): save(self.archive/d/'index.json',dict(day=d,version=1,segments=segments))
        save(self.archive/'index.json',dict(version=1,days=sorted(catalogs),
                first=self.entries[0][0] if self.entries else None,last=self.entries[-1][1] if self.entries else None))

    def process(self,limit=30):
        return sp.advance(self.db,self.reg,self.now,self.archive,self.site,limit=limit)
    def flush(self,limit=30):
        for i in range(40):
            if not self.process(limit)[1]:return
        self.fail('never finished')
    def as_json(self):
        sp.report(self.db,self.root,self.now,self.site)
        return json.loads((self.root/'records.json').read_bytes())
    def disk(self):
        return {str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in self.archive.rglob('*') if f.is_file()}

    def test_full_rankings_and_stable_preview(self):
        self.reopen()
        self.assertEqual(self.as_json()['ranking']['aircraft'],0)
        with self.db:
            self.db.executemany(
                'INSERT INTO planes(hex,visits,days,last) VALUES (?,?,?,?)',
                [(f'{i:06x}',i%30,i%2,T+i%5) for i in reversed(range(1000))])
            self.db.executemany('INSERT INTO lines VALUES (?,?)',
                [('X'+chr(65+i//26)+chr(65+i%26),i) for i in range(64)])
        records=self.as_json()
        cards=json.loads((self.root/'cards.json').read_bytes())
        self.assertEqual(len(cards['rows']),1000)
        expected=sorted((r for r in cards['rows'] if r[6]),
                        key=lambda r:(-r[6],-r[8],-r[5],r[0]))
        self.assertEqual(records['ranking'],dict(version=1,aircraft=966,revision=cards['now']))
        self.assertEqual([a['hex'] for a in records['aircraft']],[row[0] for row in expected[:5]])
        self.assertEqual([c['visits'] for c in records['airlines']],list(range(63,0,-1)))

    def test_backfill_and_restart(self):
        self.segment(T,[[row(i=i),row('b00002',i,4500,390)] for i in range(6)])
        self.segment(T+ix.M,[[row('a00003',i,29000,450)] for i in range(6)])
        original=self.disk()
        self.reopen()
        self.assertEqual(self.process(1),(True,True))
        first=self.as_json()
        self.assertTrue(first['validation']['building'])
        self.assertEqual(first['validation']['first'],T+ix.M)
        self.reopen()
        self.flush(1)
        status=self.as_json()
        self.assertFalse(status['validation']['building'])
        self.assertEqual(status['validation']['segments'],2)
        self.assertEqual([status['records'][k]['value'] for k in ix.MEASURES],[450,29000,4500])
        self.assertEqual(status['days'][0]['count'],3)
        self.assertEqual(status['peaks']['minute']['count'],2)
        self.assertEqual(status['peaks']['hour']['count'],3)
        self.assertEqual(status['airlines'],[{'code':'TST','visits':3}])
        self.assertEqual(self.disk(),original)
        self.reopen()
        self.assertEqual(self.process(),(False,False))
        self.assertEqual(status,self.as_json())
        self.segment(T+25*ix.M,[[row('a00003',i,35000,515)] for i in range(6)])
        self.flush()
        status=self.as_json()
        self.assertEqual(status['records']['fastest']['hex'],'a00003')
        self.assertEqual(status['records']['highest']['value'],35000)
        self.assertEqual(status['validation']['segments'],3)
        self.assertEqual(status['days'][0]['count'],3)
        self.assertEqual(self.db.execute("SELECT visits FROM planes WHERE hex='a00003'").fetchone()[0],2)

    def test_non_hour_offset(self):
        self.site=ix.Station(40,-105,'Asia/Kathmandu')
        boundary=T+15*ix.M
        self.segment(boundary-10000,[[row(i=0)],[row(i=1),row('b00003',i=1)]])
        self.reopen()
        self.flush()
        status=self.as_json()
        self.assertEqual([d['count'] for d in status['days']], [1,2])
        self.assertEqual(status['peaks']['hour'],dict(ms=boundary,count=2))
        self.assertEqual(status['peaks']['day'],dict(ms=boundary,count=2))
        self.assertEqual(status['airlines'],[{'code':'TST','visits':2}])

    def test_three_distinct_frames_and_midnight(self):
        boundary=T+6*ix.H
        for i in range(3):
            self.segment(boundary+(i-1)*10000,[[row(i=i,alt=30000+i*100,gs=450)]])
        self.reopen()
        for _ in range(3):
            self.process(1)
            self.reopen()
        self.flush()
        s=self.as_json()
        self.assertEqual([s['records'][k]['ms'] for k in ix.MEASURES],[boundary]*3)
        self.assertEqual(s['records']['highest']['value'],30100)
        self.assertEqual(s['validation']['segments'],3)

    def test_newest_run_and_forward_restart(self):
        # First segment ends with an unverified new height. A future fix
        # confirms that last frame even when the validator was restarted.
        self.segment(T,[[row(i=i,alt=10000+100*i)] for i in range(3)])
        self.reopen()
        self.flush()
        self.assertEqual(self.as_json()['records']['highest']['value'],10100)
        for i in range(3,6):
            self.segment(T+i*10000,[[row(i=i,alt=10000+100*i)]])
            self.reopen()
            self.flush()
            self.assertEqual(self.as_json()['records']['highest']['value'],10000+100*(i-1))
        self.assertEqual(len(self.as_json()['validation']['candidates']['highest']),1)

    def test_priority_and_one_frame_seam(self):
        self.segment(T,[[row(i=0)]])
        self.segment(T+10000,[[row(i=1,alt=17100)]])
        self.reopen()
        self.process(1)
        self.reopen()
        self.segment(T+20000,[[row(i=2)]])
        self.process(1)
        self.assertEqual(self.as_json()['validation']['last'],T+20000)
        self.flush(1)
        self.assertEqual(self.as_json()['records']['highest']['ms'],T+10000)

    def test_spike_and_missing(self):
        self.reopen()
        self.flush()
        self.assertEqual(self.as_json()['records'],{})
        self.segment(T,[[row(i=i,alt=62000 if i==2 else 18000,gs=1350 if i==2 else 350)] for i in range(6)])
        bad=self.segment(T+ix.M,[[row(i=6,alt=120)]])
        bad.write_bytes(b'bad')
        self.segment(T+2*ix.M,[[row(i=i,alt=300 if i==1 else 9500,gs=150)] for i in range(6)])
        self.flush()
        s=self.as_json()
        self.assertEqual([s['records'][k]['value'] for k in ix.MEASURES],[350,18000,9500])
        self.assertEqual(s['validation']['segments'],2)
        self.assertEqual(s['validation']['skipped'],1)

    def test_alternate_list_grouping(self):
        self.reopen()
        v=ix.Verified(self.db,self.site)
        for i in range(16):
            for key in ix.MEASURES:
                v.consider(key,T,f'a{i:05d}','TST',100+i)
                v.consider(key,T+30_000,f'a{i:05d}','TST',100+i)
                v.consider(key,T+40_000,f'a{i:05d}','TST',101+i)
        v.consider('fastest',T+ix.DAY,'a00015','TST',333)
        with self.db:v.save(False)
        s=self.as_json()['validation']['candidates']
        self.assertEqual([r['value'] for r in s['fastest']],[333]+list(range(116,107,-1)))
        self.assertEqual([r['value'] for r in s['highest']],list(range(116,106,-1)))
        self.assertEqual([r['value'] for r in s['lowest']],list(range(100,110)))
        for key in ix.MEASURES:
            self.assertEqual(len({(r['hex'],r['ms']//ix.DAY) for r in s[key]}),10)

if __name__=='__main__':unittest.main()
