"""Incremental local index of the station's immutable compact playback segments."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import gzip
import json
import math
from pathlib import Path
import re
import zlib
from zoneinfo import ZoneInfo
from validation import Validator

UTC = timezone.utc
F = ['hex','flight','lat','lon','alt','gs','track','seen','seen_pos','source']
HEX = re.compile(r'~?[0-9a-f]{6}')
TYPE = re.compile(r'[A-Z0-9]{2,4}')
REG = re.compile(r'[A-Z0-9][A-Z0-9 .-]{0,18}')
OPERATOR = re.compile(r'([A-Z]{3})[0-9][A-Z0-9]*')
STAMP = re.compile(r'\d{4}-\d{2}-\d{2}')
M = 60_000
H = 60*M
DAY = H*24

class Station:
    """Use the same azimuthal equidistant projection as the Playback map."""
    def __init__(self, lat, lon, tz):
        if not (numeric(lat) and -90 <= lat <= 90 and numeric(lon) and -180 <= lon <= 180):
            raise ValueError('Invalid station coordinates')
        self.origin = lat, lon
        self.local = ZoneInfo(tz)
        self.sin, self.cos = math.sin(math.radians(lat)), math.cos(math.radians(lat))

    def point(self, lat, lon):
        angle, delta = math.radians(lat), math.radians(lon - self.origin[1])
        cl, sl, cd = math.cos(angle), math.sin(angle), math.cos(delta)
        x, n = cl * math.sin(delta), self.cos * sl - self.sin * cl * cd
        r = math.hypot(x, n)
        distance = 3440.065 * math.atan2(r, self.sin * sl + self.cos * cl * cd)
        scale = distance / r if r else 3440.065
        return x * scale, -n * scale, distance

    @lru_cache(4096)
    def period(self, minute):
        # Use wall-clock boundaries, including non-integral UTC offsets.
        # Keep fold for repeated hours on a daylight-saving transition.
        local = datetime.fromtimestamp(minute * 60, self.local)
        hour = local.replace(minute=0, second=0, microsecond=0)
        midnight = hour.replace(hour=0, fold=0)
        return local.date().isoformat(), int(midnight.timestamp()) * 1000, int(hour.timestamp()) * 1000


def numeric(a):
    return type(a) in (int, float) and -1e20 < a < 1e20 and math.isfinite(a)

def text(s):
    return s.strip().upper() if isinstance(s,str) else ''

def tag(t,r):
    t,r=text(t),text(r)
    return (t if TYPE.fullmatch(t) and t!='ZZZZ' else '',r if REG.fullmatch(r) else '')

def read(path,limit=10<<20):
    if path.is_symlink() or not path.is_file(): raise ValueError('expected regular file')
    with path.open('rb') as f:
        # Some registries store gzipped JSON under a bare *.js filename.
        if path.suffix=='.gz' or (path.suffix=='.js' and f.peek(2)[:2]==b'\x1f\x8b'):
            with gzip.GzipFile(fileobj=f) as compressed:
                data=compressed.read(limit+1)
        else:
            data=f.read(limit+1)
    if len(data)>limit: raise ValueError('file too large')
    obj=json.loads(data)
    if not isinstance(obj,dict): raise ValueError('invalid document')
    return obj

BAD=(zlib.error,OSError,ValueError,EOFError,RecursionError,OverflowError,TypeError,KeyError,IndexError)
class Registry:
    """Resolve local tar1090 shards only. Never send addresses to outside services."""
    def __init__(self, roots=None):
        self.roots = roots if roots is not None else [
            Path('/usr/local/share/tar1090/html'), Path('/usr/local/share/tar1090-db'),
            Path('/var/www/html/tar1090'), Path('/usr/share/tar1090/html')]
        self.paths=[]
        self.refresh()

    def refresh(self):
        self.block.cache_clear()
        self.get.cache_clear()
        paths=[]
        for base in self.roots:
            try:
                version=read(base/'version.json',65536).get('databaseVersion','')
                if isinstance(version,str) and re.fullmatch('[a-zA-Z0-9._-]{1,80}',version):
                    paths.append(base/('db-'+version))
            except BAD: pass
            paths.extend([base/'db',base/'db2',base])
            try: paths.extend(sorted(base.glob('db-*'),reverse=True)[:3])
            except OSError: pass
        self.paths=list(dict.fromkeys(p for p in paths if p.is_dir()))

    @lru_cache(16)
    def block(self,prefix):
        for folder in self.paths:
            for p in dict.fromkeys([prefix,prefix.lower()]):
                for suffix in ('.js','.js.gz'):
                    try: return read(folder/(p+suffix),4<<20)
                    except BAD: pass
        return {}

    @lru_cache(8192)
    def get(self,address):
        if address.startswith('~') or not HEX.fullmatch(address):return '',''
        addr=address.upper()
        for length in range(1,6):
            block=self.block(addr[:length])
            tail=addr[length:]
            value=block.get(tail,block.get(tail.lower()))
            if isinstance(value,list) and len(value)>=2:return tag(value[1],value[0])
            if isinstance(value,dict):return tag(value.get('t'),value.get('r'))
            children=block.get('children')
            if not isinstance(children,list) or not any(text(c)==addr[:length+1] for c in children): break
        return '',''

def schema(db):
    db.executescript('''
    CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, value TEXT);
    CREATE TABLE IF NOT EXISTS verified_v1 (name TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS planes (
        hex TEXT PRIMARY KEY, first INTEGER, last INTEGER, visits INTEGER, days INTEGER,
        seen_ms INTEGER, type TEXT, reg TEXT, flight TEXT, fltime INTEGER,
        oldop TEXT, newop TEXT, history TEXT,
        hint_at INTEGER, lookup INTEGER) WITHOUT ROWID;
    CREATE INDEX IF NOT EXISTS recent ON planes(last);
    CREATE TABLE IF NOT EXISTS lines (code TEXT PRIMARY KEY, visits INTEGER) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS days (date TEXT PRIMARY KEY, count INTEGER, minutes INTEGER) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS heat (date TEXT, x INTEGER,y INTEGER,band INTEGER,n INTEGER,
      PRIMARY KEY(x,y,band,date)) WITHOUT ROWID;
    CREATE INDEX IF NOT EXISTS heat_by_day ON heat(date);
    ''')

def state(db):
    row=db.execute('SELECT value FROM state WHERE id=1').fetchone()
    return json.loads(row[0]) if row else dict(lo=None,hi=None,first=None,last=None,segments=0,
        skipped=0,bad_days=[],edges={},peaks={},records={})

def newplane(h):
    return dict(hex=h,first=0,last=0,visits=0,days=0,seen_ms=0,type='',reg='',flight='',fltime=0,
                oldop='',newop='',history=[],hint_at=0,lookup=0)

def compact_frames(entry):
    start,end,path,_=entry
    doc=read(path,16<<20)
    frames=doc['frames']
    if (doc.get('version')!=1 or doc['fields']!=F or not isinstance(frames,list) or not frames
        or frames[0][0]!=start or frames[-1][0]!=end):raise ValueError('unsupported archive')
    prev=start-1
    for stamp,rows in frames:
        if type(stamp)!=int or stamp<=prev or not isinstance(rows,list):raise ValueError('frame order')
        prev=stamp
    return frames

class Batch:
    def __init__(self,db,registry,now,station):
        self.station=station
        self.db=db
        self.registry=registry
        self.s=state(db)
        self.addresses={}
        self.lines=Counter()
        self.days={}
        self.heat=Counter()
        self.now=now
        self.cutoff=(datetime.fromtimestamp(now,station.local).date()-timedelta(days=29)).isoformat()
        self.checked=set()

    def plane(self,h):
        if h not in self.addresses:
            row=self.db.execute('SELECT * FROM planes WHERE hex=?',(h,)).fetchone()
            p=dict(row) if row else newplane(h)
            if row:p['history']=json.loads(p['history'])
            if not p['lookup'] or (self.now-p['lookup']>86400 and (not p['type'] or not p['reg'])):
                t,r=self.registry.get(h)
                p['type']=p['type'] or t
                p['reg']=p['reg'] or r
                p['lookup']=int(self.now)
            self.addresses[h]=p
        return self.addresses[h]

    def detail(self,path,frames):
        # Read the more expensive rich file only when it might identify new aircraft.
        need=set()
        for _,rows in frames:
            for row in rows:
                if not isinstance(row,list) or len(row)<10:continue
                h=row[0]
                if isinstance(h,str) and HEX.fullmatch(h) and h not in self.checked:
                    self.checked.add(h)
                    p=self.plane(h)
                    if not p['type'] or not p['reg']:need.add(h)
        if not need:return
        try:
            doc=read(path,24<<20)
            for stamp,table in doc['frames']:
                if type(stamp)!=int or not isinstance(table,dict): continue
                for h in need.intersection(table):
                    record=table[h]
                    if not isinstance(record,dict): continue
                    t,r=tag(record.get('t') or record.get('typeDesignator'),record.get('r') or record.get('registration'))
                    p=self.plane(h)
                    if stamp>p['hint_at'] and (t or r):
                        p['type']=t or p['type']
                        p['reg']=r or p['reg']
                        p['hint_at']=stamp
        except BAD: pass

    def ingest(self,entry,reverse=False):
        start,end,path,side=entry
        if self.s['lo'] is not None:
            if reverse and end>=self.s['lo'] or not reverse and start<=self.s['hi']:return
        try:
            frames=compact_frames(entry)
        except BAD as err:
            self.s['skipped']+=1
            print('Skipped unreadable segment',path.name,type(err).__name__,flush=True)
        else:
            if side:self.detail(side,frames)
            for stamp,rows in (reversed(frames) if reverse else frames):
                self.frame(stamp,rows,reverse)
            self.s['segments']+=1
        self.s['lo']=min(start,self.s['lo'] or start)
        self.s['hi']=max(end,self.s['hi'] or end)

    def record(self,name,ms,h,flight,val):
        best=self.s['records'].get(name)
        if best is None or (val>best['value'] if name in ('fastest','highest') else val<best['value']):
            self.s['records'][name]=dict(ms=ms,hex=h,flight=flight,value=val)

    def frame(self,ms,rows,rev):
        # Each pass extends one end of the indexed interval. This lets us serve
        # recent sightings during backfill without counting a cross-midnight visit twice.
        day,midnight,hr=self.station.period(ms//M)
        old=self.s['first' if rev else 'last']
        if day not in self.days:
            row=self.db.execute('SELECT count,minutes FROM days WHERE date=?',(day,)).fetchone()
            self.days[day]=list(row or (0,0))
        totals=self.days[day]
        totals[1]+=int(old is None or old//M!=ms//M)
        mi=ms//M*M
        edges=self.s['edges']
        minute=edges.setdefault('m'+str(mi),0)
        hour=edges.setdefault('h'+str(hr),0)
        unique=set()
        for row in rows:
            if not isinstance(row,list) or len(row)!=10:continue
            h,fl,lat,lon,alt,gs,track,age,pos,source=row
            if not isinstance(h,str) or not HEX.fullmatch(h) or h in unique:continue
            unique.add(h)
            p=self.plane(h)
            prev=p['first' if rev else 'last']
            if not prev or prev//M!=ms//M:
                minute+=1
                if not prev or self.station.period(prev//M)[2]!=hr:
                    hour+=1
                if not prev or self.station.period(prev//M)[0]!=day:
                    totals[0]+=1
                    p['days']+=1
            gap=abs(ms-prev)
            new=not prev or gap>=15*M
            if new:
                p['visits']+=1
                if rev or not prev:p.update(oldop='')
                if not rev or not prev:p.update(newop='')
            else:
                if gap<=30_000:p['seen_ms']+=gap
            flight=text(fl)[:16]
            hist=p['history']
            if new:
                if rev:
                    if len(hist)<8:hist.append([ms,ms,flight])
                else:
                    hist.insert(0,[ms,ms,flight])
                    del hist[8:]
            elif not rev or p['visits']<=8:
                visit=hist[-1 if rev else 0]
                visit[0 if rev else 1]=ms
                if flight and (not rev or not visit[2]):visit[2]=flight
            if flight:
                if ms>=p['fltime']:p.update(flight=flight,fltime=ms)
                m=OPERATOR.fullmatch(flight)
                if m and not p['oldop' if rev else 'newop']:
                    code=m[1]
                    self.lines[code]+=1
                    if rev or p['visits']==1:p['oldop']=code
                    if not rev or p['visits']==1:p['newop']=code
            p['first']=min(p['first'] or ms,ms)
            p['last']=max(p['last'],ms)
            airborne=numeric(alt) and -1500<=alt<=70000
            if (source not in ('adsb','adsb_icao','adsb_icao_nt','adsb_other') or
                not numeric(pos) or not 0<=pos<=10 or not numeric(lat) or not -90<=lat<=90 or
                not numeric(lon) or not -180<=lon<=180):continue
            x,y,nm=self.station.point(lat,lon)
            if nm>400:continue
            self.record('closest',ms,h,flight,nm)
            if day>=self.cutoff:
                band=(int(alt>=5000)+int(alt>=10000)+int(alt>=20000)+int(alt>=30000)) if airborne else 5
                self.heat[day,math.floor(x/4),math.floor(y/4),band]+=1
        edges['m'+str(mi)]=minute
        edges['h'+str(hr)]=hour
        for k,start,n in [('minute',mi,minute),('hour',hr,hour),('day',midnight,totals[0])]:
            peak=self.s['peaks'].get(k)
            if not peak or n>peak['count'] or n==peak['count'] and start<peak['ms']:
                self.s['peaks'][k]=dict(ms=start,count=n)
        self.s['first']=min(ms,self.s['first'] or ms)
        self.s['last']=max(ms,self.s['last'] or ms)

    def save(self):
        db=self.db
        keep=set()
        for ms in [self.s['first'],self.s['last']]:
            if ms:
                keep.update(['m'+str(ms//M*M),'h'+str(self.station.period(ms//M)[2])])
        self.s['edges']={k:v for k,v in self.s['edges'].items() if k in keep}
        db.execute('INSERT OR REPLACE INTO state VALUES (1,?)',(json.dumps(self.s),))
        fields=list(newplane(''))
        db.executemany('INSERT OR REPLACE INTO planes VALUES ('+','.join(':'+k for k in fields)+')',
                       (dict(p,history=json.dumps(p['history'],separators=(',',':'))) for p in self.addresses.values()))
        db.executemany('INSERT INTO lines VALUES (?,?) ON CONFLICT(code) DO UPDATE SET visits=visits+excluded.visits', self.lines.items())
        db.executemany('INSERT OR REPLACE INTO days VALUES (?,?,?)', ((d,c,m) for d,(c,m) in self.days.items()))
        db.executemany('INSERT INTO heat VALUES (?,?,?,?,?) ON CONFLICT(date,x,y,band) DO UPDATE SET n=n+excluded.n',
                       ((*key,v) for key,v in self.heat.items()))
        db.execute('DELETE FROM heat WHERE date<?',(self.cutoff,))

def day_entries(root,day):
    if (root/day).is_symlink() or not STAMP.fullmatch(day):raise ValueError('bad day')
    folder=root/day
    entries=read(folder/'index.json')
    if entries.get('day',day)!=day or entries['version']!=1:raise ValueError('bad day index')
    result=[]
    for a,b,name,*_ in entries['segments']:
        if (type(a)!=int or type(b)!=int or a>b or a<10**11 or b>=10**14 or name!=str(a)+'.json.gz'
                or datetime.fromtimestamp(a/1000,UTC).date().isoformat()!=day
                or datetime.fromtimestamp(b/1000,UTC).date().isoformat()!=day):raise ValueError('bad segment')
        result.append((a,b,folder/name,folder/(str(a)+'.details.json.gz') if name in (entries.get('details') or {}) else None))
    return sorted(result)

def pending(root,s,limit=120):
    ix=read(root/'index.json')
    if ix.get('version')!=1 or not isinstance(ix['days'],list):raise ValueError('invalid archive')
    days=sorted({d for d in ix['days'] if isinstance(d,str) and STAMP.fullmatch(d)})
    older=[]; newer=[]
    def entries(d):
        try:
            return day_entries(root,d)
        except BAD as e:
            if d not in s['bad_days']:
                s['bad_days'].append(d)
                print('Unreadable day index',d,type(e).__name__,flush=True)
            return []
    lo,hi=s['lo'],s['hi']
    day=lambda ms:datetime.fromtimestamp(ms/1000,UTC).date().isoformat()
    if hi and ix.get('last',0) and ix['last']>hi:
        for d in days:
            if d<day(hi): continue
            for entry in entries(d):
                if entry[0]>hi:newer.append(entry)
                if len(newer)>=limit:return newer,[],True
    if not lo or not ix.get('first') or ix['first']<lo:
        for d in reversed(days):
            if lo and d>day(lo):continue
            for entry in reversed(entries(d)):
                if not lo or entry[1]<lo:older.append(entry)
                if len(older)+len(newer)>=limit:return newer,older,True
    return newer,older,False

# The compact archive is immutable. Its validated record scan owns its own
# cursors so upgrading does not replay visits, elapsed time or heatmap hits.
MEASURES=('fastest','highest','lowest')
SLOTS=10

def verified_part(db,key):
    row=db.execute('SELECT value FROM verified_v1 WHERE name=?',(key,)).fetchone()
    return json.loads(row[0]) if row else None

def verified_summary(db):
    summary=verified_part(db,'summary')
    if summary is not None:return summary
    return dict(lo=None,hi=None,first=None,last=None,segments=0,skipped=0,
                bad_days=[],building=True,ready=False,
                candidates={k:[] for k in MEASURES})

def verified_report(db,legacy):
    s=verified_summary(db)
    # Altitude and speed records must come from the validated pass.
    records={k:v for k,v in legacy.items() if k not in MEASURES}
    records.update({k:rows[0] for k,rows in s['candidates'].items() if rows})
    info={k:s[k] for k in ('ready','building','segments','skipped','first','last','candidates')}
    info.update(version=1,bad_days=len(s['bad_days']))
    return records,info

class Verified:
    def __init__(self,db,station):
        self.db=db
        self.origin=station.origin
        self.s=verified_summary(db)
        self.streams={}
        self.leaders=self.s['candidates']
        self.best={k:{(a['hex'],a['ms']//DAY):a for a in v} for k,v in self.leaders.items()}
        self.initial=self.s['hi'] is None
        self.seed=[]

    def consider(self,key,ms,h,flight,value):
        group=self.leaders[key]
        low=key=='lowest'
        if len(group)>=SLOTS:
            threshold=group[-1]['value']
            if (value>=threshold if low else value<=threshold):return
        slot=(h,ms//DAY)
        previous=self.best[key].get(slot)
        if previous and (value>=previous['value'] if low else value<=previous['value']):return
        if previous:group.remove(previous)
        new=dict(ms=ms,hex=h,flight=flight,value=value)
        group.append(new)
        group.sort(key=lambda item:item['value'],reverse=not low)
        self.best[key][slot]=new
        if len(group)>SLOTS:
            removed=group.pop()
            del self.best[key][(removed['hex'],removed['ms']//DAY)]

    def ingest(self,entry,reverse):
        start,end,path,_=entry
        s=self.s
        if s['lo'] is not None:
            if reverse and end>=s['lo'] or not reverse and start<=s['hi']:return
        edge='oldest' if reverse else 'newest'
        if edge not in self.streams:
            self.streams[edge]=Validator(self.origin,state=verified_part(self.db,edge))
        stream=self.streams[edge]
        try:
            frames=compact_frames(entry)
        except BAD as err:
            s['skipped']+=1
            self.streams[edge]=Validator(self.origin)
            print('Skipped unreadable record segment',path.name,type(err).__name__,flush=True)
        else:
            for stamp,rows in (reversed(frames) if reverse else frames):
                if self.initial and len(self.seed)<2:self.seed.append((stamp,rows))
                for hit in stream.feed(stamp,rows,reverse):
                    self.consider(*hit)
            s['segments']+=1
            s['first']=min(start,s['first'] or start)
            s['last']=max(end,s['last'] or end)
        s['lo']=min(start,s['lo'] or start)
        s['hi']=max(end,s['hi'] or end)

    def save(self,more,prior=None):
        if self.seed:
            # The newest initial sample needs a future neighbor. Seed the
            # independent forward pass even if backfill continues for hours.
            forward=self.streams['newest']=Validator(self.origin)
            if len(self.seed)==1 and prior and prior[1]<self.seed[0][0]:
                try:self.seed.append(compact_frames(prior)[-1])
                except BAD:pass
            for stamp,rows in reversed(self.seed):forward.feed(stamp,rows)
        self.s.update(ready=True,building=more)
        parts={'summary':self.s}
        parts.update({key:stream.snapshot() for key,stream in self.streams.items()})
        # Call inside one transaction. Cursors and their neighbors advance
        # together, including if the station loses power during a rebuild.
        self.db.executemany('INSERT OR REPLACE INTO verified_v1 VALUES (?,?)',
             ((key,json.dumps(value,separators=(',',':'),allow_nan=False)) for key,value in parts.items()))
