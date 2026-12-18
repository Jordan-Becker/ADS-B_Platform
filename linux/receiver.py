"""ADS-B Platform Linux beta. Per-user supervisor for real and simulated receivers."""
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path[:0]=[str(HERE),str(ROOT/'tools')]
import build
import decoder
import web

VERSION='0.1.0-beta.4-test01'
BASE=Path.home()/'.local/share/adsb-platform-beta4'
RUNTIME=BASE/'runtime'
SITE=BASE/'station.json'
UNIT=Path.home()/'.config/systemd/user/adsb-platform-beta4.service'
PY=[sys.executable,'-I','-B','-u']
DEMO=dict(lat=40.0,lon=-105.0,elev_ft=5000,agl_ft=20,tz='UTC')
MIB=1024**2

def read(p):
    try:
        doc=json.loads(p.read_bytes())
        return doc if isinstance(doc,dict) else {}
    except (OSError,ValueError):
        return {}

def save(p,value):
    with tempfile.NamedTemporaryFile('w',dir=p.parent,delete=False) as f:
        json.dump(value,f,indent=2)
        f.write('\n')
    os.replace(f.name,p)

def system():
    try:
        osinfo=platform.freedesktop_os_release()
    except (OSError,AttributeError):
        osinfo={}
    return dict(version=VERSION,os=osinfo.get('ID','linux'),release=osinfo.get('VERSION_ID','unknown'),
                wsl='microsoft' in platform.release().lower(),architecture=platform.machine(),
                python=platform.python_version(),systemd=Path('/run/systemd/system').is_dir())

def home():
    if platform.system()!='Linux' or platform.machine() not in ('x86_64','aarch64','arm64'):
        raise ValueError('Use 64-bit Debian or Ubuntu on x86-64 or ARM64.')
    if sys.version_info<(3,10): raise ValueError('Use Python 3.10 or newer.')
    if os.geteuid()==0: raise ValueError('Run as your regular Linux user without sudo.')
    os.umask(0o077)
    if BASE.is_symlink(): raise ValueError('Use a private install directory, not a link.')
    if BASE.exists() and not (BASE/'.beta4').is_file():
        raise ValueError('The target folder exists without our marker. Leaving it alone.')
    BASE.mkdir(parents=True,exist_ok=True,mode=0o700)
    if BASE.stat().st_uid!=os.getuid(): raise ValueError('Check ownership of the install directory.')
    BASE.chmod(0o700)
    (BASE/'.beta4').touch()

@contextmanager
def locked():
    with (BASE/'run.lock').open('a') as f:
        try: fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Beta 4 is already running. Use status or stop the test first.') from None
        yield

def sharing(mode):
    return mode=='rtl' and (BASE/'share-enabled').is_file()

def choose():
    print('Optional sharing with the project maintainer at adsbplatform.duckdns.org.')
    print('When enabled, the sender uploads up to two direct frames per aircraft every 15 seconds')
    print('and UTC reception times. The relay sees your IP. Aircraft positions can suggest your')
    print('coverage area. No antenna settings or receiver ID are sent. Local features work either way.')
    return input('Type SHARE to enable this or press Enter to keep data local: ').strip()=='SHARE'

def configure():
    print('Local station setup. Decimal degrees, north and east positive. Use a minus sign for west.')
    station={key:float(input(label+' ')) for key,label in (
        ('lat','Latitude'),('lon','Longitude'),('elev_ft','Antenna elevation above sea level (ft)'),
        ('agl_ft','Antenna height above ground (ft)'))}
    station['tz']=input('Time zone [UTC] ').strip() or 'UTC'
    station=build.validate(station)[0]
    old=read(SITE)
    if old and old!=station:
        raise ValueError('This build keeps one live location. Use the same station settings to preserve range history.')
    save(SITE,station)
    print('Station saved. Only live RTL mode can share. Run the sharing command to change the setting.')
    consent(choose())

def consent(on):
    if on:
        if not SITE.is_file(): raise ValueError('Set a location with setup first.')
        (BASE/'share-enabled').touch()
    else:
        (BASE/'share-enabled').unlink(missing_ok=True)
    print('Live sharing '+('enabled. Restart live mode to connect.' if on else 'off.'))

def startup(binary, enable):
    if UNIT.is_symlink() or (UNIT.exists() and not UNIT.read_text().startswith('# ADS-B Platform Beta 4\n')):
        raise ValueError('Existing service is not managed by Beta 4.')
    ctl=['systemctl','--user']
    if enable:
        if not SITE.exists() or not (BASE/'bin/readsb').exists():
            raise ValueError('Complete setup and build the decoder first.')
        if not binary.exists(): raise ValueError('Install the package first.')
        UNIT.parent.mkdir(exist_ok=True,parents=True)
        UNIT.write_text("""# ADS-B Platform Beta 4
[Unit]
Description=ADS-B Platform Linux receiver
After=network.target
[Service]
Type=simple
ExecStart="%h/.local/share/adsb-platform-beta4/current/linux/adsb-beta4" live
Restart=on-failure
RestartSec=30
UMask=0077
NoNewPrivileges=yes
[Install]
WantedBy=default.target
""")
        subprocess.run(ctl+['daemon-reload'],check=True)
        subprocess.run(ctl+['enable','--now',UNIT.name],check=True)
        print('User service enabled. It starts with your Linux user session.')
    elif UNIT.exists():
        subprocess.run(ctl+['disable','--now',UNIT.name],check=True)
        UNIT.unlink()
        subprocess.run(ctl+['daemon-reload'],check=True)

def summary(mode,files,started,children,system_info):
    live=read(files['telemetry']/'live.json')
    radio=live.get('radio',{})
    events=read(files['events']/'index.json')
    monitor=read(files['monitor']/'status.json')
    archive=read(files['archive']/'index.json')
    stamp=time.time()
    fresh=bool(radio.get('fresh')) and abs(stamp-live.get('ts',0))<12
    checks={'Receiver':fresh,'Collector':bool(live.get('system')) and abs(stamp-live.get('ts',0))<12,
            'Event monitor':monitor.get('state')=='monitoring' and abs(stamp-monitor.get('updated',0))<25,
            'Playback':bool(archive.get('last')) and archive['last']>=started*1000-1000,
            'Radio archive':bool(archive.get('radioMessages')) and bool(archive.get('radioStatus',{}).get('connected'))}
    if mode=='demo':
        checks['Eight aircraft']=radio.get('aircraft')==8
        checks['Simulated event']=any(e.get('hex')=='abc123' and e.get('kind')=='emergency' and
            e.get('ended_ts') and e['ts']>=int(started) for e in events.get('latest',[]))
        checks['Local only']='sender' not in children and not sharing(mode)
    return dict(**system_info,mode=mode,uptime_s=max(0,int(stamp-started)),sharing=sharing(mode),
        processes={k:p.poll() is None for k,p in children.items()},
        aircraft=radio.get('aircraft'),cores=len(live.get('system',{}).get('cores',[])),
        recorded_messages=archive.get('radioMessages',0),events=events.get('total',0),
        checks=checks,passed=all(checks.values()) and all(p.poll() is None for p in children.values()))

def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        return s.getsockname()[1]

def expect(p, predicate, what, seconds=18):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        if p.poll() is not None: raise RuntimeError(what+' process exited. Check the local terminal.')
        if predicate(): return
        time.sleep(.15)
    raise RuntimeError(what+' did not become ready.')

def launch(mode,port):
    demo=mode=='demo'
    if not demo and not SITE.exists():
        raise ValueError('Run setup first. No receiver settings were changed.')
    station=DEMO if demo else build.validate(read(SITE))[0]
    profile=BASE/'data'/mode
    profile.mkdir(exist_ok=True,parents=True)
    if not demo and (profile/'station.json').exists() and read(profile/'station.json')!=station:
        raise ValueError('The saved receiver location is different. This protects previous recordings.')
    save(profile/'station.json',station)
    if mode=='rtl':
        info=decoder.probe()
        if any(info[k] for k in ['readsb_active','readsb_json','readsb_service','dump1090_active','dump1090_json']):
            raise ValueError('Existing decoder detected. Leave it running and use existing mode.')
        if info['rtl_count']!=1 or info['rtl_accessible']!=1:
            raise ValueError('Expected one accessible RTL-SDR. Run doctor to check USB permissions.')
        if not (BASE/'bin/readsb').is_file():
            raise ValueError('Build the native decoder first with build-decoder.')
    if mode=='existing' and not Path('/run/readsb/aircraft.json').is_file():
        raise ValueError('No local /run/readsb/aircraft.json. Use demo or set up live mode.')
    started=time.time()
    system_info=system()
    stop=threading.Event()
    for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):
        signal.signal(sig,lambda *_:stop.set())
    children={}
    def spawn(name,args,**env):
        clean={k:v for k,v in os.environ.items() if not k.startswith(('PYTHON','ADSB_PLATFORM_'))}
        clean.update({k:str(v) for k,v in env.items()})
        p=subprocess.Popen([str(a) for a in args],env=clean,cwd=BASE,stdin=subprocess.DEVNULL,
                           start_new_session=True)
        children[name]=p
        return p
    with tempfile.TemporaryDirectory(dir=BASE,prefix='session-') as session:
        tmp=Path(session)
        main=build.stage(station,tmp/'stage')
        replay=tmp/'stage/opt/adsb-platform-replay'
        source=Path('/run/readsb') if mode=='existing' else tmp/'readsb'
        if mode!='existing': source.mkdir()
        files=dict(source=source,telemetry=tmp/'telemetry',monitor=profile/'monitor',
                   archive=profile/'archive',events=profile/'events/public',web=main/'web')
        web.enhance(files['web'],mode)
        def report(): return summary(mode,files,started,children,system_info)
        server=web.viewer(port,files=files,diagnostics=report,stop=stop,demo=demo)
        try:
            beast=30005
            if demo:
                s=spawn('simulator',PY+[HERE/'simulate.py','--output',source,'--port','0'])
                expect(s,(source/'beast.port').exists,'Simulator')
                beast=int((source/'beast.port').read_text())
            elif mode=='rtl':
                beast=free_port()
                state=profile/'decoder'
                state.mkdir(exist_ok=True)
                command=decoder.live_command(BASE/'bin/readsb',station,source,state,beast)
                s=spawn('decoder',command)
                expect(s,(source/'aircraft.json').exists,'Native readsb',35)
            collector=spawn('collector',[sys.executable,'-E','-s','-B','-u',main/'collector.py'],
                ADSB_PLATFORM_RUN=files['telemetry'],ADSB_PLATFORM_STATE=profile/'telemetry',
                ADSB_PLATFORM_READSB=source,ADSB_PLATFORM_EXPECT_USB=int(mode=='rtl'),
                ADSB_PLATFORM_FEEDER_PROBES=0)
            observer=spawn('events',[sys.executable,'-E','-s','-B','-u',main/'observer.py',
                  '--source',source/'aircraft.json','--receiver',source/'receiver.json',
                  '--coverage',files['telemetry']/'coverage.json','--state-dir',profile/'events',
                  '--runtime-dir',files['monitor']])
            recorder=spawn('recorder',PY+[replay/'recorder.py','--source',source/'aircraft.json',
                '--archive',files['archive'],'--beast-port',beast,
                '--sample-seconds',2 if demo else 10,'--byte-limit',(128 if demo else 4096)*MIB,
                '--free-reserve',(256 if demo else 1024)*MIB])
            expect(collector,(files['telemetry']/'live.json').exists,'Collector')
            expect(observer,(files['events']/'index.json').exists,'Event logger')
            expect(recorder,(files['archive']/'index.json').exists,'Recorder',45)
            if sharing(mode):
                (BASE/'configured').touch()
                spawn('sender',PY+[HERE/'sender.py',BASE,beast])
            url=f'http://127.0.0.1:{server.server_port}/dashboard/'
            save(RUNTIME,dict(url=url,mode=mode))
            print('ADS-B Platform Beta 4 started. Mode = '+mode,flush=True)
            print('Open '+url,flush=True)
            if demo:
                print('8 simulated aircraft. No transmissions. Allow 75 seconds for playback and radio checks.',flush=True)
            print('Keep this window open. Press Ctrl+C to stop.',flush=True)
            passed=False
            server.timeout=.25
            due=0
            while not stop.is_set():
                server.handle_request()
                if time.monotonic()<due: continue
                due=time.monotonic()+1
                for label,worker in list(children.items()):
                    if worker.poll() is None: continue
                    if label=='sender' and not sharing(mode):
                        del children[label]
                    else: raise RuntimeError(label+' stopped unexpectedly.')
                if demo and not passed and report()['passed']:
                    print('PASS - Beta 4 receiver checks passed.',flush=True)
                    passed=True
        finally:
            server.server_close()
            RUNTIME.unlink(missing_ok=True)
            # Let the recorder flush before disconnecting its Beast source.
            for group in [set(children)-{'decoder','simulator'}, {'decoder','simulator'}]:
                workers=[p for k,p in children.items() if k in group and p.poll() is None]
                for p in workers: p.terminate()
                for p in workers:
                    try: p.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        p.kill()
                        p.wait()
            print('Receiver stopped. Local recordings retained.',flush=True)

def main():
    home()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',nargs='?',default='demo',choices=['demo','live','existing','setup','status',
        'stop','doctor','build-decoder','sharing','autostart','remove','install'])
    p.add_argument('setting',nargs='?',choices=['on','off','status'])
    p.add_argument('--port',type=int)
    p.add_argument('--install-deps',action='store_true')
    args=p.parse_args()
    if args.port is not None and not (1024<=args.port<=65535 or args.port==0):
        p.error('Use port 0 or 1024 to 65535.')
    if args.action=='doctor':
        print(json.dumps(dict(**system(),hardware=decoder.probe(),private_decoder=(BASE/'bin/readsb').is_file()),indent=2))
        return
    if args.action in ('status','stop'):
        import http.client
        from urllib.parse import urlsplit
        session=read(RUNTIME)
        if not session: return print('Beta 4 is stopped.')
        endpoint=urlsplit(session['url'])
        if endpoint.hostname!='127.0.0.1' or not endpoint.port: raise ValueError('Invalid session record')
        conn=http.client.HTTPConnection('127.0.0.1',endpoint.port,timeout=4)
        if args.action=='stop':
            if session['mode']!='demo': raise ValueError('Stop the live receiver in its terminal or user service.')
            conn.request('POST','/beta4/stop',headers={'Origin':'http://'+endpoint.netloc,'X-ADSB-Lab':'stop'})
        else: conn.request('GET','/beta4/status.json')
        r=conn.getresponse()
        if r.status not in (200,204): raise ValueError('Could not contact the receiver.')
        print(r.read().decode() if r.status==200 else 'Stop requested.')
        conn.close()
        return
    if args.action=='sharing':
        if args.setting=='on': consent(choose())
        if args.setting=='off': consent(False)
        print('Live sharing preference = '+('on' if sharing('rtl') else 'off'))
        return
    if args.action=='autostart':
        if args.setting not in ('on','off'): p.error('Use autostart on or off.')
        startup(BASE/'current/linux/adsb-beta4',args.setting=='on')
        return
    if args.action=='install': return
    with locked():
        if args.action=='remove':
            if UNIT.exists(): raise ValueError('Use autostart off before removing Beta 4.')
            consent(False)
            for link in ('current','previous'):
                dst=BASE/link
                if dst.is_symlink(): dst.unlink()
            for name in ('releases','bin'):
                if (BASE/name).is_dir(): shutil.rmtree(BASE/name)
            print('Beta 4 program removed. Settings and recordings retained in '+str(BASE))
        elif args.action=='build-decoder':
            print('Built',decoder.build_decoder(BASE,args.install_deps))
        elif args.action=='setup': configure()
        else: launch('rtl' if args.action=='live' else args.action,args.port)

if __name__=='__main__':
    try: main()
    except (RuntimeError,ValueError,OSError,subprocess.SubprocessError,EOFError) as exc:
        sys.exit('Beta 4: '+str(exc))
