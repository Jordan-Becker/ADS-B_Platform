#!/bin/bash
# Run inside an isolated network namespace. Never open a receiver service to the runner LAN.
set -euo pipefail
[[ -f /run/adsb-image-build ]]
ip link set lo up
cd /opt/adsb-platform/source
python3 -I -B image/configure.py prepare
python3 -I -B - <<'PY'
import json
from pathlib import Path
demo=json.loads(Path('station.example.json').read_bytes())
site={k:demo[k] for k in ['lat','lon','agl_ft','elev_ft','tz']}
site['providers']=['fr24']
Path('/var/lib/adsb-setup/station.json').write_text(json.dumps(site))
PY
python3 -I -B image/configure.py apply
test ! -e /etc/adsb-platform/share-enabled
test -x /usr/local/sbin/adsb-sharing
/usr/local/bin/adsb-feeders --help >/dev/null
# A first-boot client choice is available to a regular account without starting a sender.
runuser -u adsb-platform -- /usr/local/bin/adsb-feeders status > /run/test-feeders
grep -Fxq 'Flightradar24' /run/test-feeders
cd /opt/adsb-platform/current
runuser -u adsb-platform -- python3 -B -c 'import collector,feeders,insights_backend'
runuser -u adsb-platform-events -- python3 -B -c 'import observer,event_core'
runuser -u adsb-platform-replay -- python3 -I /opt/adsb-platform-replay/recorder.py --help >/dev/null
mkdir -p /run/lighttpd
install -d -o readsb -g readsb /run/readsb /var/lib/readsb
decoder=
web=
stop() {
    for pid in "$decoder" "$web"; do
        if [[ -n "$pid" ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap stop EXIT
# Use the decoder's live systemd options, swapping physical USB for loopback input.
python3 -I -B - <<'PY' &
import os, shlex
from pathlib import Path
unit=Path('/etc/systemd/system/readsb.service').read_text().replace('\\\n',' ')
args=shlex.split(unit.split('ExecStart=')[1].splitlines()[0].replace('${LAT}','40.0').replace('${LON}','-105.0'))
args=[args[0],'--net-only','--net-bi-port','31004']+args[args.index('--lat=40.0'):]
os.execvp('setpriv',['setpriv','--reuid=readsb','--regid=readsb','--init-groups',*args])
PY
decoder=$!
/usr/sbin/lighttpd -D -f /etc/lighttpd/lighttpd.conf &
web=$!
for path in / /dashboard/ /dashboard/station.js /dashboard/airspace-jet.svg /dashboard/cards.js /dashboard/bento.css /dashboard/shared.js /tar1090/ /tar1090/natural-earth.geojson /tar1090/data/receiver.json /tar1090/data/aircraft.json; do
    curl -fsS --retry 8 --retry-delay 1 --retry-all-errors --max-time 5 "http://127.0.0.1$path" -o /run/test-response
    test -s /run/test-response
    if [[ "$path" == *.json ]]; then python3 -I -m json.tool /run/test-response >/dev/null; fi
    echo "PASS $path"
done
for account in adsb-platform adsb-platform-events adsb-platform-replay; do
    install -d -m 0755 -o "$account" -g "$account" "/var/lib/$account" "/run/$account"
done
runuser -u adsb-platform -- python3 -B collector.py --once
runuser -u adsb-platform-events -- python3 -B - <<'PYTHON'
from pathlib import Path
from observer import Observer
monitor = Observer(Path('/run/readsb/aircraft.json'),Path('/var/lib/adsb-platform-events'),
    Path('/run/adsb-platform-events'),Path('/run/adsb-platform/coverage.json'),Path('/run/readsb/receiver.json'))
monitor.tick()
monitor.close()
PYTHON
# A card expands at boot. The pre-expansion smoke test has less than 8 GiB free.
python3 -I -B - <<'PYTHON'
import json, socket, time
from pathlib import Path
# Fixed TEST124 frames from the project simulator, including even and odd CPR.
frames = ('8dabc123255054d4c72d202556e1', '8dabc123990112a6400400052d1d',
          '8dabc12358a582d287d5ca139fb4', '8dabc12358a5865fd86abe5d4e7b')
with socket.create_connection(('127.0.0.1',31004),timeout=4) as stream:
    for i in range(1, 21):
        for n, frame in enumerate(frames):
            raw = (i*6_000_000+n*2400).to_bytes(6,'big') + b'\x55' + bytes.fromhex(frame)
            stream.sendall(b'\x1a3' + raw.replace(b'\x1a', b'\x1a\x1a'))
        time.sleep(.5)
        planes=json.loads(Path('/run/readsb/aircraft.json').read_bytes())['aircraft']
        if any(a.get('flight','').strip()=='TEST124' and 'lat' in a for a in planes):
            print('PASS readsb decoded TEST124 and position from local Beast frames')
            break
    else:
        raise RuntimeError('TEST124 position missing from decoder output')
PYTHON
runuser -u adsb-platform-replay -- python3 -I -B /opt/adsb-platform-replay/recorder.py --once --free-reserve 0
install -d -m 0700 -o adsb-reception -g adsb-reception /var/lib/adsb-reception /run/adsb-reception
runuser -u adsb-reception -- python3 -I -B /opt/adsb-platform/source/image/watch_reception.py --once
python3 -I -B - <<'PYTHON'
import json
from pathlib import Path
report=json.loads(Path('/run/adsb-reception/status.json').read_bytes())
assert not any(report[key] for key in ['verified','passed_24h','reboot_verified','saved'])
print('PASS injected test frames do not qualify as real receiver evidence')
PYTHON
# Exercise the analytics worker under its service identity. Model LoadCredential
# with a private copy on tmpfs. No simulation settings survive the chroot.
install -d -m 0755 -o adsb-spotter -g adsb-spotter /run/adsb-spotter
install -d -m 0700 -o adsb-spotter -g adsb-spotter /var/lib/adsb-spotter
install -m 0400 -o adsb-spotter -g adsb-spotter /etc/adsb-platform/station.json /run/test-station
runuser -u adsb-spotter -- python3 -I -B spotter/spotter.py --once --station /run/test-station \
    --state /var/lib/adsb-spotter --public /run/adsb-spotter \
    --archive /var/lib/adsb-platform-replay/archive --telemetry /run/adsb-platform
python3 -I -B - <<'PYTHON'
from urllib.request import urlopen
from urllib.error import HTTPError
import json
import time
reports = ['dashboard/spotter-data/'+kind+'.json' for kind in ('status','cards','records','health','heat')]
for path in reports + ['dashboard/data/'+kind+'.json' for kind in ('live','history','coverage','events')] + [
        'dashboard/aircraft-events/index.json','dashboard/replay-archive/index.json',
        'tar1090/data/receiver.json','tar1090/data/aircraft.json']:
    with urlopen('http://127.0.0.1/'+path,timeout=5) as r:
        if r.status != 200 or 'no-store' not in r.headers.get('Cache-Control',''):
            raise RuntimeError('Missing live response or no-store header for '+path)
        doc=json.load(r)
        if path=='dashboard/data/live.json':
            assert abs(time.time()-doc['ts'])<45
        if path=='dashboard/spotter-data/cards.json':
            assert doc['rows'][0][0]=='abc123' and doc['rows'][0][3]=='TEST124'
        if path=='dashboard/spotter-data/heat.json':
            assert doc['rows']
        print('PASS no-store and valid JSON',path)
for path in ['dashboard/spotter-data/observations.sqlite3','tar1090/data/forbidden.json', 'dashboard/../station_settings.py', 'dashboard/station_settings.py']:
    try:
        urlopen('http://127.0.0.1/'+path,timeout=5)
    except HTTPError as exc:
        if exc.code not in [400,403,404]:
            raise
    else:
        raise RuntimeError('Unexpected response for '+path)
PYTHON
kill -0 "$web" "$decoder"
stop
trap - EXIT
cd /
rm -rf /opt/adsb-platform/current /opt/adsb-platform-replay /var/lib/adsb-setup /var/lib/readsb
rm -rf /var/lib/adsb-platform{,-events,-replay} /var/lib/adsb-spotter /var/lib/adsb-reception
rm -f /etc/adsb-platform/{readsb.env,configured,station.json,feeder-plan.json} /var/log/lighttpd/*.log
echo 'ARM test with simulated location and no SDR passed. Sample configuration removed.'
