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
Path('/var/lib/adsb-setup/station.json').write_text(json.dumps(site))
PY
python3 -I -B image/configure.py apply
test ! -e /etc/adsb-platform/share-enabled
test -x /usr/local/sbin/adsb-sharing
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
args=[args[0],'--net-only']+args[args.index('--lat=40.0'):]
os.execvp('setpriv',['setpriv','--reuid=readsb','--regid=readsb','--init-groups',*args])
PY
decoder=$!
/usr/sbin/lighttpd -D -f /etc/lighttpd/lighttpd.conf &
web=$!
for path in / /dashboard/ /dashboard/station.js /tar1090/ /tar1090/natural-earth.geojson /tar1090/data/receiver.json /tar1090/data/aircraft.json; do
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
runuser -u adsb-platform-replay -- python3 -I -B /opt/adsb-platform-replay/recorder.py --once --free-reserve 0
python3 -I -B - <<'PYTHON'
from urllib.request import urlopen
from urllib.error import HTTPError
import json
import time
for path in ['dashboard/data/'+kind+'.json' for kind in ('live','history','coverage','events')] + [
        'dashboard/aircraft-events/index.json','dashboard/replay-archive/index.json',
        'tar1090/data/receiver.json','tar1090/data/aircraft.json']:
    with urlopen('http://127.0.0.1/'+path,timeout=5) as r:
        if r.status != 200 or 'no-store' not in r.headers.get('Cache-Control',''):
            raise RuntimeError('Missing live response or no-store header for '+path)
        doc=json.load(r)
        if path=='dashboard/data/live.json':
            assert abs(time.time()-doc['ts'])<45
        print('PASS no-store and valid JSON',path)
for path in ['tar1090/data/forbidden.json', 'dashboard/../station_settings.py', 'dashboard/station_settings.py']:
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
rm -rf /var/lib/adsb-platform{,-events,-replay}
rm -f /etc/adsb-platform/{readsb.env,configured,station.json} /var/log/lighttpd/*.log
echo 'ARM test with simulated location and no SDR passed. Sample configuration removed.'
