"""Synthetic receiver data shared by the local demo and browser checks."""
import datetime as dt
import gzip
import json
import struct
import time

CALLSIGN='TEST124'
ADDRESS='abc123'
START=int(dt.datetime.fromisoformat('2026-12-10T02:30:00+00:00').timestamp()*1000)


def position(seconds):
    return [round(40.15 + seconds * .001405, 6), round(-104.75 + seconds * .001665, 6)]


def sample(seconds):
    lat, lon = position(seconds)
    return dict(ts=START//1000+seconds, flight=CALLSIGN, hex=ADDRESS, lat=lat, lon=lon,
                alt_baro=32000, gs=409, track=42, rssi=-12.5, squawk='1200',
                emergency='lifeguard' if 0 <= seconds < 10 else 'none', category='A3')


def fixture(web, dashboard_fixture, *, demo=False):
    dashboard_fixture(web)
    root=web/'replay-archive'
    root.mkdir()
    eventdir=web/'aircraft-events'
    eventdir.mkdir()
    now=int(time.time())
    event=dict(id=1,hex=ADDRESS,flight=CALLSIGN,kind="emergency",label="Lifeguard / medical",
               emergency="lifeguard",squawk="1200",ts=START//1000,last_ts=START//1000+5,ended_ts=START//1000+17)
    (eventdir/'index.json').write_text(json.dumps(dict(version=1,updated=now,total=1,pageSize=100,maxPage=1,
        latest=[event],summary=dict(total=1,emergency_count=1,range_count=0,since=now-300))))
    (eventdir/'pages').mkdir()
    (eventdir/'pages/1.json').write_text(json.dumps(dict(version=1,page=1,events=[event])))
    (eventdir/'status.json').write_text(json.dumps(dict(version=1,updated=now,lastSample=now,state="monitoring")))
    (eventdir/'tracks').mkdir()
    clip = dict(version=1, event_id=1, hex=ADDRESS, trigger_ts=START//1000,
                status='complete', samples=[sample(i) for i in range(-20, 41, 5)])
    (eventdir/'tracks/1.json').write_text(json.dumps(clip))
    day=dt.datetime.fromtimestamp(START/1000,dt.timezone.utc).strftime('%Y-%m-%d')
    folder=root/day;folder.mkdir()
    entries=[];details={}
    # The regression case exercises a missing callsign and the exclusive end
    # of a time interval. The interactive demo has ten minutes of motion.
    points = [(i, CALLSIGN) for i in range(0, 601, 10)] if demo else [(0,CALLSIGN),(10,''),(3000,CALLSIGN)]
    for i,call in points:
        t=START+i*1000
        fields=['hex','flight','lat','lon','alt','gs','track','seen','seen_pos','source']
        row=[ADDRESS,call,40.15,-104.75,32000,409,42,0.1,0.3,'adsb_icao']
        other=['bca987','OTHER78',40.21,-104.55,29000,420,167,0.1,0.2,'adsb_icao']
        if demo:
            row[2:4] = position(i)
            other[2:4] = [40.21 + i * .0014, -104.55 - i * .0018]
            other[6] = 316
        doc={'version':1,'fields':fields,'frames':[[t,[row,other]]]}
        name=f'{t}.json.gz'
        payload=gzip.compress(json.dumps(doc).encode())
        (folder/name).write_bytes(payload)
        entries.append([t,t,name,len(payload),1])
        if demo or i==10:
            rich={'version':1,'frames':[[t,{ADDRESS:{'hex':ADDRESS,'flight':call,'squawk':'7700','rssi':-12.5}}]]}
            if demo:
                rich['frames'][0][1][ADDRESS] = sample(i)
            payload=gzip.compress(json.dumps(rich).encode())
            (folder/f'{t}.details.json.gz').write_bytes(payload)
            details[name]=len(payload)
    # Compute one synthetic direct DF17 message and add one invalid version.
    body=bytes.fromhex('8d'+ADDRESS+'01020304050607')
    rem=int.from_bytes(body,'big') << 24
    while rem.bit_length()>24:
        rem^=0x1fff409<<(rem.bit_length()-25)
    msg=body+rem.to_bytes(3,'big')
    corrupt=msg[:-1]+bytes([msg[-1]^1])
    payload=struct.pack('>8sQ',b'SWRADIO1',START)
    messages = [msg] if demo else [msg, corrupt]
    for j,message in enumerate(messages):
        payload+=struct.pack('>I6sB14s',1000+j,b'\x00\x00\x00\x10\x11\x12',99,message)
    rawname=f'{START*1000+1000}.radio.gz';compressed=gzip.compress(payload)
    (folder/rawname).write_bytes(compressed)
    (folder/'index.json').write_text(json.dumps(dict(version=1,day=day,segments=entries,details=details,radio={rawname:[len(compressed),len(messages)]})))
    (root/'index.json').write_text(json.dumps(dict(version=1,days=[day],sampleSeconds=10,radioDays=[day])))


def telemetry(web):
    folder=web/'data'
    folder.mkdir(exist_ok=True)
    now=int(time.time())
    minute=now//60*60-60
    live=dict(ts=now, started_at=now-600, system=dict(cpu_pct=12,temp_c=51.5,ghz=1.2,cores=[],fan=dict(duty_pct=50,target_c=50,pwm_hz=200)),
              site=dict(lat=40,lon=-105,elev_ft=5000,agl_ft=20,tz='UTC'),feeders=[],units={},alerts=dict(ts=now,active=[],pending=[],unknown=[]),
              radio=dict(aircraft=2,positioned=2,msg_s=150.1,age_s=0.3,fresh=True,sdr_dropped_per_min=0))
    fields=['ts','temp_c','fan_duty_pct','msg_s','sdr_dropped_per_min','aircraft']
    history=dict(ts=now,fields=fields,rows=[[minute-i*60,51+(i%5),50,150+i,0,2] for i in range(60,-1,-1)],fan_starts=[],cooling_events=[])
    live['system'].update(cores=[dict(id=i,pct=p,ghz=1.2) for i,p in enumerate([12,14,8,16])],
                          uptime_s=3600,ram_used_mb=280,ram_total_mb=920,disk_used_gb=6,disk_total_gb=32)
    live['radio'].update(signal_dbfs=-17.3, msg_source='local_sdr_1m')
    payloads=dict(live=live,history=history,events=dict(ts=now,events=[]),coverage=dict(ts=now,today=[],site=[],comparison=None),links={})
    site=[120 + (i*13)%41 for i in range(36)]
    record=dict(flight=CALLSIGN,nm=max(site),bearing=site.index(max(site))*10,ts=now-60)
    payloads['coverage'].update(site=site,today=[n-15 for n in site],site_best=record,
                                today_best={**record,'nm':max(site)-15},site_since=now-86400)
    for key,doc in payloads.items():(folder/(key+'.json')).write_text(json.dumps(doc))
