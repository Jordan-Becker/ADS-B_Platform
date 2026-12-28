"""ADS-B Platform Linux beta. Per-user supervisor for real and simulated receivers."""
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path[:0]=[str(HERE),str(ROOT/'tools')]
import build
import decoder
import usb_setup
import reception
import feeders
import web
import startup
import simulate
import shared
import stress
import wizard
import waiting_data
import community
import updater
import local_radio

VERSION='0.1.0-beta.4.5-test3'
BASE=Path.home()/'.local/share/adsb-platform-beta4'
EXISTING_SOURCE=Path('/run/readsb')
EXISTING_PORT=30005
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
    osinfo=decoder.os_release()
    # WSL can run a custom kernel. Never include the instance name in a report.
    wsl=decoder.is_wsl()
    return dict(version=VERSION,os=osinfo.get('ID','linux'),release=osinfo.get('VERSION_ID','unknown'),
                wsl=wsl,architecture=platform.machine(),libc=' '.join(platform.libc_ver()).strip() or 'unknown',
                python=platform.python_version(),systemd=Path('/run/systemd/system').is_dir(),
                systemd_user=startup.available())

def check_runtime():
    try:
        import sqlite3
    except ImportError as exc:
        raise RuntimeError('Install the Python 3 standard library with SQLite support.') from exc
    try:
        ZoneInfo('UTC')
    except (OSError,ZoneInfoNotFoundError) as exc:
        raise RuntimeError('Install the tzdata package in this Linux distribution.') from exc

def home():
    if platform.system()!='Linux' or platform.machine() not in ('x86_64','aarch64','arm64') or sys.maxsize <= 2**32:
        raise ValueError('Use 64-bit Linux and 64-bit Python on x86-64 or ARM64.')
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
    return bool(mode == 'rtl' and SITE.is_file() and not SITE.is_symlink() and community.username(BASE))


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
    print('Station saved.')
    feeders.run(BASE,receiver=sys.modules[__name__])

def consent(on, username='', *, listed=False):
    """A v2 choice or a saved name cannot authorize a visible v3 listing."""
    if on:
        if not SITE.is_file(): raise ValueError('Set a location with setup first.')
        if not feeders.valid_username(username): raise ValueError('Choose a valid Community username.')
    # Never grant a fresh raw-message permission, even if the user rolls back.
    for name in ('share-full-v2', 'share-enabled'):
        (BASE/name).unlink(missing_ok=True)
    save(BASE/'sharing-choice.json', dict(yes=True, username=username) if on else dict(yes=False))
    if not community.configure(BASE, username if on and listed else ''):
        print('Uploads stopped locally. Relay removal pending. Retry listing off when online.')


def listing(setting=None):
    if setting == 'off':
        consent(False)
        print('Community listing off on this device.')
        return
    current=community.username(BASE)
    print('Community listing · '+(current or 'Off'))
    if current:
        print('Cloudflare monitoring approved for live USB.' if community.monitoring(BASE) else
              'Cloudflare monitoring off. Review this listing and confirm JOIN to enable it.')
    if setting=='status':
        return
    if setting not in ('on',None):
        raise ValueError('Use listing, listing status, listing on or listing off.')
    with locked():
        if not SITE.is_file():
            print('Set up your local station first. Only live USB mode can share summaries.')
            return
        if not setting:
            print('1   Join, reconfirm or rename')
            print('2   Leave and request removal')
            choice=input('Number or Enter to cancel  ').strip()
            if choice=='2':
                return listing('off')
            if choice!='1': return
        username=feeders.choose_username(input, print, current or feeders.saved_username(BASE))
        feeders.review([feeders.COMMUNITY], print, username=username)
        if input('Type JOIN to list this receiver or press Enter to cancel  ').strip()=='JOIN':
            consent(True, username, listed=True)
            print('Listing approved. Start live USB reception to connect.')


def spotter_command(main, profile, files, simulated):
    # Each receiver mode has its own recordings, derived history and station.
    args=PY+[main/'spotter/spotter.py','--state',profile/'spotter',
             '--public',files['spotter'],'--telemetry',files['telemetry'],
             '--archive',files['archive'],'--station',profile/'station.json']
    if simulated:
        args+=['--demo','--registry',files['samples']]
    elif (BASE/'registry').is_dir():
        args+=['--registry',BASE/'registry']
    return args

def analytics_ready(files,started,stamp):
    # Don't accept a previous session's records as evidence of a working index.
    state=read(files['spotter']/'status.json')
    return (state.get('version')==1 and not state.get('issue') and
            abs(stamp-state.get('ts',0))<45 and state.get('segments',0)>0 and
            (state.get('last') or 0)>=started*1000-1000)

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
            'Spotting and records':analytics_ready(files,started,stamp),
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

def output_port(base):
    if feeders.enabled(base):
        feeders.require_port()
        return feeders.PORT
    port=free_port()
    while port==feeders.PORT:
        port=free_port()
    return port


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

def open_dashboard(url, *, community_view=False):
    # Never trust arbitrary URLs from a session file. Print the address even
    # when a desktop or WSL interoperability is unavailable.
    match = re.fullmatch(r'http://127\.0\.0\.1:([0-9]{1,5})/dashboard/', str(url))
    if not match or not 1024 <= int(match[1]) <= 65535:
        return False
    opener = None
    if os.getenv('WSL_INTEROP') or os.getenv('WSL_DISTRO_NAME'):
        browser = os.getenv('ADSB_WIN_BROWSER', '/mnt/c/Windows/explorer.exe')
        if re.fullmatch(r'/mnt/[a-z]/Windows/explorer\.exe',browser,re.I) and os.path.isfile(browser):
            opener = browser
    if not opener and (os.getenv('DISPLAY') or os.getenv('WAYLAND_DISPLAY')):
        opener = shutil.which('xdg-open')
    if not opener:
        return False
    try:
        # Don't inherit the console or block the server while a browser loads.
        proc = subprocess.Popen([opener, url+('#shared?receiver=all' if community_view else '')], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True)
        threading.Thread(target=proc.wait,daemon=True).start()
        return True
    except OSError:
        return False


def show_running():
    import http.client
    session = read(RUNTIME)
    url = session.get('url')
    match = re.fullmatch(r'http://127\.0\.0\.1:([0-9]{1,5})/dashboard/',str(url))
    if not match or not 1024 <= int(match[1]) <= 65535:
        return False
    conn = http.client.HTTPConnection('127.0.0.1', int(match[1]), timeout=3)
    try:
        conn.request('GET','/beta4/status.json')
        response = conn.getresponse()
        info = json.loads(response.read(131072))
        if response.status != 200 or not isinstance(info,dict) or info.get('mode') != session.get('mode'):
            return False
        if info.get('mode') in ('stress','demo'):
            raise RuntimeError('A simulation is running. Choose Stop test on its dashboard before setup. ' + url)
        if info.get('mode') == 'waiting':
            print('Waiting for receiver. Choose Stop dashboard before connecting a radio. Open ' + url)
            open_dashboard(url)
            return True
        if info.get('mode') not in ('existing','rtl'):
            return False
        print('Receiver already running. No installation changes made. Open ' + url)
        open_dashboard(url)
        return True
    except (OSError, http.client.HTTPException, ValueError):
        return False
    finally:
        conn.close()


def wait_for_receiver(port):
    # The caller holds the session lock. Keep this viewer isolated from every
    # receiver profile, including local recordings and the simulator registry.
    station = build.validate(read(SITE))[0]
    stop = threading.Event()
    def status():
        return dict(version=VERSION, mode='waiting', aircraft=0, sharing=False,
                    recorded_messages=0, events=0, processes={}, checks={}, passed=False,
                    reception=dict(state='waiting', message='Waiting for receiver', verified=False))
    with tempfile.TemporaryDirectory(dir=BASE, prefix='waiting-') as folder:
        tmp = Path(folder)
        site = build.stage(station, tmp/'stage', simulated=False)
        files = {k: tmp/k for k in ('source','telemetry','monitor','archive','events','spotter','shared')}
        files['web'] = site/'web'
        waiting_data.prepare(files, station)
        files['community']=community.start(BASE, 'waiting', None, stop)
        web.enhance(files['web'], 'waiting')
        with web.viewer(port, files=files, diagnostics=status, stop=stop, demo=False, waiting=True) as server:
            server.timeout = .25
            url = f'http://127.0.0.1:{server.server_port}/dashboard/'
            signals = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
            old = {sig: signal.signal(sig, lambda *_: stop.set()) for sig in signals}
            try:
                save(RUNTIME, dict(mode='waiting', url=url, pid=os.getpid()))
                print('Waiting for receiver. Open ' + url, flush=True)
                print('Keep this window open. Choose Stop dashboard or press Ctrl+C before running setup again.', flush=True)
                open_dashboard(url)
                while not stop.is_set():
                    server.handle_request()
            finally:
                RUNTIME.unlink(missing_ok=True)
                for sig, handler in old.items():
                    signal.signal(sig, handler)


def launch(mode, port, duration=3600, count=500, batch=False, preview=False):
    check_runtime()
    timed=mode=='stress'
    demo=mode in ('demo','stress')
    trial=None
    if timed:
        binary=HERE/'offline/readsb'
        if not binary.is_file():
            binary=BASE/'bin/readsb'
        if not binary.is_file():
            raise ValueError('Use the offline Beta 4 package or build-decoder before a timed run.')
        decoder.preflight(binary)
        sample_decode=stress.decode_fixture(binary)
        print('Simulated I/Q decoding '+('passed.' if sample_decode else 'failed.'))
        if shutil.disk_usage(BASE).free < 768*MIB:
            raise ValueError('Allow at least 768 MiB of free disk space for the stress test.')
        rehearsal=wizard.run(sys.modules[__name__], practice=True)
        print('Setup practice passed for USB and existing readsb. No station changes.')
        print('Testing Community with three simulated receivers and an unmonitored gap.',flush=True)
        network_checks=community.self_test()
        if not network_checks or not all(network_checks.values()):
            raise RuntimeError('Community checks failed.')
        print('PASS - offline community checks. Rehearsing an update in a disposable folder...',flush=True)
        update_checks=updater.self_test(sys.modules[__name__])
        if not update_checks or not all(update_checks.values()):
            raise RuntimeError('Updater checks failed.')
        print('PASS - test update, damaged download rejection, rollback and saved data.',flush=True)
        service=({'status':'skipped','reason':'Isolated preview leaves system services alone.'}
                 if preview else startup.probe())
        print('User service restart check - '+service['status']+'. '+service['reason'])
        if (BASE/'last-test.json').exists():
            os.replace(BASE/'last-test.json',BASE/'previous-test.json')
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
        if info['rtl_count']!=1 or info['rtl_accessible']!=1 or info.get('rtl_bound'):
            raise ValueError(info.get('usb_advice') or 'Expected one available RTL-SDR. Run usb status.')
        if not (BASE/'bin/readsb').is_file():
            raise ValueError('Build the native decoder first with build-decoder.')
    if mode=='existing' and not (EXISTING_SOURCE/'aircraft.json').is_file():
        raise ValueError('No local /run/readsb/aircraft.json. Check your local decoder or choose USB setup.')
    started=time.time()
    system_info=system()
    stop=threading.Event()
    for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):
        signal.signal(sig,lambda *_:stop.set())
    children={}
    recipes={}
    failures={}
    def spawn(name,args,**env):
        clean={k:v for k,v in os.environ.items() if not k.startswith(('PYTHON','ADSB_PLATFORM_'))}
        clean.update({k:str(v) for k,v in env.items()})
        # Keep routine diagnostics from the network-only decoder out of the test results.
        # Live USB messages continue to the terminal.
        if timed and name=='decoder':
            with (tmp/'decoder.log').open('ab') as log:
                p=subprocess.Popen([str(a) for a in args],env=clean,cwd=BASE,stdin=subprocess.DEVNULL,
                                   start_new_session=True,stderr=log)
        else:
            p=subprocess.Popen([str(a) for a in args],env=clean,cwd=BASE,stdin=subprocess.DEVNULL,
                               start_new_session=True)
        recipes[name]=(args,env)
        children[name]=p
        return p
    with tempfile.TemporaryDirectory(dir=BASE,prefix='session-') as session:
        tmp=Path(session)
        main=build.stage(station,tmp/'stage',simulated=demo)
        replay=tmp/'stage/opt/adsb-platform-replay'
        source=EXISTING_SOURCE if mode=='existing' else tmp/'readsb'
        if mode!='existing': source.mkdir()
        files=dict(test=timed,source=source,telemetry=tmp/'telemetry',monitor=profile/'monitor',
                   archive=profile/'archive',events=profile/'events/public',web=main/'web',
                   spotter=tmp/'spotter-data')
        if demo:
            files['samples']=simulate.write_registry(tmp/'sample-registry',8 if mode=='demo' else count)
        files['shared']=shared.prepare(tmp,profile,mode)
        files['community']=community.start(BASE,mode,source,stop,test=timed)
        web.enhance(files['web'],mode)
        monitor=reception.Monitor(source,profile,mode)
        networks=[] if demo else [feeders.NAMES[key] for key in feeders._read(BASE)]
        def snapshot():
            doc=summary(mode,files,started,children,system_info)
            if timed:
                doc['checks'].update({'Community and gaps':all(network_checks.values()),
                                      'Update and rollback':all(update_checks.values()),
                                      'Local radio samples':files['radio'].observed})
            if not demo:
                doc['reception']=monitor.status()
                doc['local_beast']=mode=='existing' or beast==feeders.PORT
                doc['networks']=networks+([feeders.NAMES[feeders.COMMUNITY]] if doc['sharing'] else [])
                if mode=='rtl':
                    doc['checks']['Direct reception']=doc['reception']['verified']
                    doc['passed'] &= doc['reception']['verified']
            return doc
        def report(): return trial.result if trial is not None and trial.result else snapshot()
        server=web.viewer(port,files=files,diagnostics=report,stop=stop,demo=demo)
        def stop_children():
            # Flush the recorder while its input is live. Let Spotter index the
            # final segment before freezing the timed dashboard for review.
            for group in (set(children)-{'decoder','simulator','spotter'},
                          {'decoder','simulator','spotter'}):
                workers=[p for k,p in children.items() if k in group and p.poll() is None]
                for p in workers: p.terminate()
                for p in workers:
                    try: p.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        p.kill()
                        p.wait()
        try:
            beast=EXISTING_PORT
            if timed:
                command,feed,beast=stress.command(binary,station,source,tmp)
                proc=spawn('decoder',command)
                try:
                    expect(proc,(source/'aircraft.json').exists,'Bundled readsb',30)
                except RuntimeError:
                    print((tmp/'decoder.log').read_text(errors='replace')[-700:],file=sys.stderr)
                    raise
                generator=tmp/'test-input'
                sim=spawn('simulator',PY+[HERE/'simulate.py','--output',generator,'--count',count,
                            '--repeat-event',300,'--feed-port',feed])
                expect(sim,lambda:len(read(source/'aircraft.json').get('aircraft',[]))==count,
                       'Decoding simulated traffic',25)
            elif demo:
                s=spawn('simulator',PY+[HERE/'simulate.py','--output',source,'--port','0'])
                expect(s,(source/'beast.port').exists,'Simulator')
                beast=int((source/'beast.port').read_text())
            elif mode=='rtl':
                beast=output_port(BASE)
                if beast==feeders.PORT:
                    print('Local feeder input enabled on 127.0.0.1:30005.')
                state=profile/'decoder'
                state.mkdir(exist_ok=True)
                command=decoder.live_command(BASE/'bin/readsb',station,source,state,beast)
                s=spawn('decoder',command)
                expect(s,(source/'aircraft.json').exists,'Native readsb',35)
            collector=spawn('collector',[sys.executable,'-E','-s','-B','-u',main/'collector.py'],
                ADSB_PLATFORM_RUN=files['telemetry'],ADSB_PLATFORM_STATE=profile/'telemetry',
                ADSB_PLATFORM_READSB=source,ADSB_PLATFORM_EXPECT_USB=int(mode=='rtl'),
                ADSB_PLATFORM_FEEDER_PROBES=0 if demo else 'local')
            observer=spawn('events',[sys.executable,'-E','-s','-B','-u',main/'observer.py',
                  '--source',source/'aircraft.json','--receiver',source/'receiver.json',
                  '--coverage',files['telemetry']/'coverage.json','--state-dir',profile/'events',
                  '--runtime-dir',files['monitor']])
            recorder=spawn('recorder',PY+[replay/'recorder.py','--source',source/'aircraft.json',
                '--archive',files['archive'],'--beast-port',beast,
                '--sample-seconds',5 if timed else 2 if demo else 10,'--publish-seconds',5 if timed else 60,
                '--byte-limit',(384 if timed else 128 if demo else 4096)*MIB,
                '--free-reserve',(512 if timed else 256 if demo else 1024)*MIB])
            expect(collector,(files['telemetry']/'live.json').exists,'Collector')
            expect(observer,(files['events']/'index.json').exists,'Event logger')
            index=files['archive']/'index.json'
            expect(recorder,lambda: index.exists() and (not timed or index.stat().st_mtime>=started),
                   'Recorder',45)
            spotter=spawn('spotter',spotter_command(main,profile,files,demo))
            expect(spotter,(files['spotter']/'status.json').exists,'Spotting and records',30)
            files['radio']=local_radio.Reader(beast,stop)
            if timed:
                files['radio'].snapshot()
            if timed:
                trial=stress.Trial(count,duration,service,rehearsal,started,read)
                trial.info['updater']=update_checks
                trial.info['community']=network_checks
                trial.info['isolated_preview']=preview
                trial.info['sample_decode']=sample_decode
                trial.info['usb_practice']=stress.usb_practice()
                trial.info['physical_usb']='untested'
                trial.info['feeder_setup']=feeders.exercise()
                trial.info['two_clients']=stress.two_clients(beast)
                print('Two local Beast readers received matching simulated frames.' if trial.info['two_clients']
                      else 'Two-reader output check failed.')
                trial.update(snapshot(),files,children)
            url=f'http://127.0.0.1:{server.server_port}/dashboard/'
            save(RUNTIME,dict(url=url,mode=mode))
            print('ADS-B Platform Beta 4.5 Test 3 started. Mode = '+mode,flush=True)
            print('Open '+url+('#shared?receiver=all' if preview else ''),flush=True)
            if preview:
                print('Shared for community maps and local radio. System for the offline updater checks.')
                open_dashboard(url,community_view=True)
            if not demo and sys.stdin.isatty():
                open_dashboard(url)
            if timed:
                print(f'{count} simulated aircraft through readsb. Duration {duration//60} min {duration%60} s.')
                print('Sharing off. This test stops its own collector once to check automatic recovery.')
            elif demo:
                print('8 simulated aircraft. No transmissions. Allow 75 seconds for playback and radio checks.',flush=True)
            print('Keep this window open. Press Ctrl+C to stop.',flush=True)
            passed=False
            server.timeout=.25
            due=next_note=0
            previous_signal=None
            def save_trial(partial=False):
                doc=report()
                if partial:
                    doc=dict(doc,passed=False,test=dict(doc['test'],stage='stopped'))
                save(BASE/'last-test.json',doc)
                if not preview: print('Saved',BASE/'last-test.json',flush=True)
                return stress.export_windows(doc)
            while not stop.is_set():
                server.handle_request()
                if time.monotonic()<due: continue
                due=time.monotonic()+1
                if timed and trial.done: continue
                inject=timed and trial.crash_due()
                if inject: trial.crash(children['collector'])
                for label,worker in list(children.items()):
                    if worker.poll() is None: continue
                    if label=='sender' and not sharing(mode):
                        del children[label]
                        continue
                    # Bound retries. systemd can retry the whole live stack if this limit is hit.
                    if label=='decoder' and mode=='rtl':
                        monitor.interrupt()
                    attempts=[t for t in failures.get(label,[]) if time.monotonic()-t<300]
                    if len(attempts)>=3: raise RuntimeError(label+' stopped repeatedly.')
                    failures[label]=attempts+[time.monotonic()]
                    if timed:
                        if not (inject and label=='collector'):
                            trial.issue(label+' stopped unexpectedly.')
                        if label=='collector': trial.info['restarts']+=1
                    print('Restarting '+label+'.',flush=True)
                    args,env=recipes[label]
                    spawn(label,args,**env)
                if timed:
                    doc=trial.update(snapshot(),files,children)
                    t=doc['test']
                    if t['elapsed_s']>=next_note or trial.done:
                        next_note=t['elapsed_s']+60
                        print(f"{t['elapsed_s']}/{duration} s | {doc['aircraft']} aircraft | {t['received']:,} received | {t['memory_mib']} MiB RSS",flush=True)
                    if trial.done:
                        stop_children()
                        doc=trial.finalize(files['archive'])
                        exported=save_trial()
                        print(f"Saved {doc['recorded_messages']:,} radio messages in this test.")
                        print(('PASS' if doc['passed'] else 'FAIL')+' - timed receiver test finished.')
                        if service['status']=='skipped':
                            print('User service restart was skipped. '+service['reason'])
                        if not doc['passed']:
                            print('Review',', '.join(k for k,v in doc['checks'].items() if not v))
                        if batch:
                            if os.getenv('ADSB_TEST_DIR') and not exported:
                                raise RuntimeError('Could not write beside the launcher. Check folder permissions.' if preview else 'Could not save the Windows copy. The Linux report is retained.')
                            return doc['passed']
                        print('Download the report, then select Stop test to close this window.')
                    continue
                if not demo:
                    monitor.update()
                    state=monitor.status()
                    if state['state']!=previous_signal:
                        print(state['message'],flush=True)
                        previous_signal=state['state']
                if demo and not passed and report()['passed']:
                    print('PASS - Beta 4 receiver checks passed.',flush=True)
                    passed=True
        finally:
            stop.set()
            monitor.close()
            server.server_close()
            RUNTIME.unlink(missing_ok=True)
            stop_children()
            if timed and trial is not None and trial.result and not trial.done:
                save_trial(partial=True)
            print('Preview stopped. Removing temporary data.' if preview else
                  'Receiver stopped. Local recordings retained.',flush=True)

def main():
    home()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',nargs='?',default='wizard',choices=['demo','live','existing','setup','status',
        'stop','doctor','usb','feeders','quick','soak','wizard','build-decoder','sharing','autostart','remove','install','update','listing'])
    p.add_argument('setting',nargs='?',choices=['on','off','status','check','install','rollback'])
    p.add_argument('--preview',action='store_true',help=argparse.SUPPRESS)
    p.add_argument('--batch',action='store_true',help='Exit after the timed run and return its result')
    p.add_argument('--duration',type=int)
    p.add_argument('--count',type=int,default=500)
    p.add_argument('--port',type=int)
    p.add_argument('--source',choices=('1','2','prepare'),help='Wizard entry for USB, local readsb or preparation')
    p.add_argument('--install-deps',action='store_true')
    args=p.parse_args()
    if args.setting in ('check','install','rollback') and args.action!='update':
        p.error('Use update check, update install or update rollback.')
    if args.preview and (args.action!='quick' or not args.batch or not Path.home().name.startswith('adsb-44-preview-')):
        p.error('Run preview from the downloaded launcher.')
    if args.action=='update':
        return updater.run(sys.modules[__name__],args.setting)
    if args.action=='listing':
        return listing(args.setting)
    if args.source and args.action != 'wizard':
        p.error('--source requires the setup wizard.')
    if args.batch and args.action not in ('quick','soak'):
        p.error('--batch requires quick or soak.')
    if args.port is not None and not (1024<=args.port<=65535 or args.port==0):
        p.error('Use port 0 or 1024 to 65535.')
    if args.action=='usb':
        if args.setting in ('on','off'):
            with locked():
                if not usb_setup.run(args.setting):
                    sys.exit(1)
        else:
            usb_setup.run('status')
        return
    if args.action=='feeders':
        if args.setting=='status':
            feeders.run(BASE,'status',receiver=sys.modules[__name__])
        else:
            with locked():
                feeders.run(BASE,args.setting,receiver=sys.modules[__name__])
        return
    if args.action=='wizard':
        if not show_running():
            wizard.run(sys.modules[__name__],port=args.port,source=args.source)
        return
    if args.action in ('quick','soak'):
        seconds=args.duration if args.duration is not None else (180 if args.action=='quick' else 3600)
        if not 90<=seconds<=86400 or not 8<=args.count<=500:
            p.error('Use 90 to 86400 seconds and 8 to 500 aircraft.')
        with locked():
            result=launch('stress',args.port,seconds,args.count,args.batch,args.preview)
            if args.batch and not result:
                sys.exit('FAIL - test stopped early or a required check failed.')
        return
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
            if session['mode'] not in ('demo','stress','waiting'): raise ValueError('Stop the live receiver in its terminal or user service.')
            conn.request('POST','/beta4/stop',headers={'Origin':'http://'+endpoint.netloc,'X-ADSB-Lab':'stop'})
        else: conn.request('GET','/beta4/status.json')
        r=conn.getresponse()
        if r.status not in (200,204): raise ValueError('Could not contact the receiver.')
        print(r.read().decode() if r.status==200 else 'Stop requested.')
        conn.close()
        return
    if args.action=='sharing':
        if args.setting=='on':
            with locked():
                feeders.run(BASE,receiver=sys.modules[__name__])
        if args.setting=='off': consent(False)
        print('Live sharing preference = '+('on' if sharing('rtl') else 'off'))
        if sharing('rtl'):
            print('Community username = '+(community.username(BASE) or 'Unlabeled'))
        return
    if args.action=='autostart':
        if args.setting not in ('on','off'): p.error('Use autostart on or off.')
        startup.configure(sys.modules[__name__],args.setting=='on')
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
