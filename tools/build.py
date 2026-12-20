"""Prepare a local staging directory for ADS-B Platform. No live installation steps."""
import argparse
import base64
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import shutil
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import region

ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/'source'

def validate(settings):
    bounds={'lat':(-90,90),'lon':(-180,180),'elev_ft':(-2000,35000),'agl_ft':(0,10000)}
    if not isinstance(settings,dict) or set(settings)-set(bounds)-{'tz','remote','mlat_name'}:
        raise ValueError('Only the settings in station.example.json are supported.')
    for name,(lo,hi) in bounds.items():
        value=settings.get(name)
        if type(value) not in (int,float) or not lo<=value<=hi or not math.isfinite(value):
            raise ValueError(f'Invalid {name}. Expected a number between {lo} and {hi}.')
    tz=settings.get('tz')
    if not isinstance(tz,str) or not re.fullmatch('[A-Za-z0-9_+./-]+',tz):
        raise ValueError('Specify a time zone such as UTC.')
    # The portable demo uses UTC, even on Windows without an IANA database.
    if tz != 'UTC':
        try:
            ZoneInfo(tz)
        except ZoneInfoNotFoundError as error:
            raise ValueError('Unrecognized time zone or missing time zone data.') from error
    account=settings.get('mlat_name','')
    if not isinstance(account,str) or not re.fullmatch(r'[A-Za-z0-9_ .-]{0,80}',account):
        raise ValueError('Use a short MLAT display name or an empty string.')
    remote=settings.get('remote',{})
    if not isinstance(remote,dict): raise ValueError('remote must contain a dictionary.')
    for label,url in remote.items():
        if not isinstance(url,str) or not re.fullmatch('[A-Za-z0-9 /.-]{1,80}',label):
            raise ValueError('Invalid receiver link.')
        loc=urlsplit(url)
        if (loc.scheme not in ('https','http') or not loc.hostname or loc.username is not None
                or loc.password is not None or loc.query or loc.fragment or any(c.isspace() for c in url)):
            raise ValueError('Use an HTTP or HTTPS address without login details, a query or a fragment.')
        _=loc.port
    return {k:settings[k] for k in (*bounds,'tz')},account,remote

def stage(config,dest,earth=None,*,simulated=False):
    site,account,remote=validate(config)
    svg=region.render(site,earth)
    if dest.exists() or dest.is_symlink():raise ValueError('Choose a new output folder.')
    dest.mkdir(parents=True)
    main=dest/'opt/adsb-platform/current'
    replay=dest/'opt/adsb-platform-replay'
    web=main/'web'
    units=dest/'etc/systemd/system'
    for p in (web,units,replay,main/"spotter"):p.mkdir(parents=True)
    def copy(p,folder):
        target=folder/p.name
        if target.exists() or p.is_symlink(): raise ValueError(f'Unexpected source or duplicate {p.name}')
        shutil.copyfile(p,target)
    def write(p,data):
        p.write_bytes(data.encode('utf-8') if isinstance(data,str) else data)
    def version(path):return sha256(path.read_bytes()).hexdigest()[:12]
    for name in ('dashboard','receiver','events','playback'):
        for p in (SRC/name).glob('*.py'):copy(p,main)
        for p in (SRC/name/'web').glob('*'):
            if p.suffix in {'.js','.css','.html','.svg','.png'}:copy(p,web)
    for p in (SRC/'spotter').glob('*.py'):copy(p,main/'spotter')
    for p in (SRC/'recording').glob('*.py'):copy(p,replay)
    for p in (SRC/'system/services').glob('*.service'):copy(p,units)
    copy(SRC/'system/lighttpd.conf',main)
    write(main/'station_settings.py',f'SITE = {site!r}\nMLAT_NAME = {account!r}\n')
    client={**site,'remote':remote,'simulated':simulated,'mapCredit':'Natural Earth' if earth else 'Station coordinate grid'}
    write(web/'station.js','globalThis.AdsbStation = Object.freeze('+json.dumps(client)+');\n')
    write(web/'replay-region.svg',svg)
    template=(SRC/'playback/offline-report.html').read_text(encoding='utf-8')
    credit='Map · Natural Earth' if earth else 'Station coordinate grid'
    template=template.replace('%%TIME_ZONE%%',site['tz']).replace('%%MAP_CREDIT%%',credit)
    image='data:image/svg+xml;base64,'+base64.b64encode(svg).decode('ascii')
    write(web/'flight-assets.js','const reportTemplate = '+json.dumps(template)+';\nconst mapImage = '+json.dumps(image)+';\n')
    def stamped(name): return name+'?v='+version(web/name)
    for target,deps in [('flight-download-worker.js',['station.js','flight-assets.js']),('replay.js',['replay-region.svg'])]:
        code=(web/target).read_text(encoding='utf-8')
        for dep in deps:code=code.replace("'"+dep+"'","'"+stamped(dep)+"'")
        write(web/target,code)
    html=(web/'index.html').read_text(encoding='utf-8').replace('%%TIME_ZONE%%',site['tz'])
    html=re.sub(r'(?<=["\x27])([a-zA-Z0-9_.-]+\.(?:css|js|svg|png))(?=["\x27])',lambda m:stamped(m[1]),html)
    write(web/'index.html',html)
    (web/'data').mkdir()
    write(web/'data/links.json','{}\n')
    links={'data/'+f+'.json':'/run/adsb-platform/'+f+'.json' for f in ('live','history','coverage','events')}
    links.update({'aircraft-events':'/var/lib/adsb-platform-events/public','replay-archive':'/var/lib/adsb-platform-replay/archive'})
    write(dest/'runtime-links.json',json.dumps(links,indent=2)+'\n')
    for p in dest.rglob('*.py'):compile(p.read_bytes(),p.name,'exec')
    return main

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('settings',type=Path,help='Local station JSON or station.example.json')
    parser.add_argument('output',type=Path,help='A directory that does not yet exist')
    parser.add_argument('--earth',type=Path,help='Optional folder of local Natural Earth GeoJSON files')
    args=parser.parse_args()
    try:
        main=stage(json.loads(args.settings.read_text(encoding='utf-8-sig')),args.output,args.earth)
    except (ValueError,OSError) as error:parser.exit(1,str(error)+'\n')
    print('Local files prepared at',main)
    print('No services were installed. Keep generated files private.')
