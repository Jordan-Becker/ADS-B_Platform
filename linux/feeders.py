"""Optional local Beast output, setup guides and read-only client checks."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

PORT = 30005
PLAN = 'feeder-plan.json'
GUIDES = {
    # Dashboard ID, display name, possible local units, existing-receiver setup, official guide.
    'flightaware': ('FlightAware', ('piaware',),
        'Install PiAware only. Use receiver-type other, receiver-host 127.0.0.1 and receiver-port 30005. '
        'Confirm with piaware-status and claim your station.',
        'https://www.flightaware.com/adsb/piaware/install'),
    'fr24': ('Flightradar24', ('fr24feed',),
        'Select beast-tcp, host 127.0.0.1:30005. Turn off FR24 MLAT and MLAT without GPS '
        'when sharing with other networks. Check fr24feed-status.',
        'https://www.flightradar24.com/share-your-data'),
    'adsbx': ('ADS-B Exchange', ('adsbexchange-feed',),
        'Choose the existing receiver instructions and confirm local readsb on port 30005. '
        'Check adsbexchange.com/myip from the receiver network.',
        'https://adsbexchange.com/already-feeding/'),
    'radarbox': ('AirNav RadarBox', ('rbfeeder',),
        'Choose network mode in RBFeeder, Beast input, external host 127.0.0.1, port 30005. '
        'Check Stations in your AirNav account.',
        'https://www.airnavradar.com/sharing-data/guide'),
    'planefinder': ('Plane Finder', ('pfclient', 'pi24-planefinder'),
        'Select Beast, Network, IP 127.0.0.1 and port 30005. Check the Plane Finder dashboard.',
        'https://planefinder.net/coverage/client'),
    'airplaneslive': ('Airplanes.Live', ('airplanes-feed', 'pi24-airplanes-feed'),
        'Choose existing hardware with local readsb. Check the input is Beast on 127.0.0.1:30005. '
        'Verify with MyFeed.',
        'https://airplanes.live/how-to-feed/'),
}


def _read(base):
    path = base / PLAN
    if path.is_symlink():
        raise ValueError('Refusing a linked feeder plan.')
    if not path.exists():
        return []
    try:
        if not path.is_file() or path.stat().st_size > 1024:
            raise ValueError
        data = json.loads(path.read_bytes())
        ids = data['providers']
        if (data.keys() == {'version', 'providers'} and type(data['version']) is int
                and data['version'] == 1 and type(ids) is list and ids
                and all(key in GUIDES for key in ids) and len(ids) == len(set(ids))):
            return ids
    except (TypeError, ValueError, KeyError):
        pass
    raise ValueError('Invalid feeder plan. Run feeders off to clear it.')


def enabled(base):
    return bool(_read(base))


def require_port():
    """Preflight only for live USB startup. Existing readsb owns its own port."""
    try:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(('127.0.0.1', PORT))
            sock.listen()
    except OSError as exc:
        raise ValueError('Local port 30005 is unavailable. Check for an existing decoder '
                         'or use feeders off before restarting live mode.') from exc


def _stream():
    # Use the same parser as the recorder. Ignore MLAT feedback and incomplete frames.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'source' / 'recording'))
    try:
        from radio import BeastFrames
    finally:
        sys.path.pop(0)
    parser = BeastFrames()
    try:
        with socket.create_connection(('127.0.0.1', PORT), timeout=2) as sock:
            end = time.monotonic() + 3
            while (remaining := end - time.monotonic()) > 0:
                sock.settimeout(remaining)
                try:
                    data = sock.recv(8192)
                except TimeoutError:
                    break
                if not data:
                    break
                if next(parser.feed(data), None) is not None:
                    return 'Beast ADS-B frame observed'
            return 'Connected, no complete ADS-B frame observed. Recheck with aircraft in range.'
    except OSError:
        return 'Unavailable. Start the live decoder and check its output port.'


def _services(ids):
    units = [name + '.service' for key in ids for name in GUIDES[key][1]]
    try:
        rows = subprocess.run(['systemctl', 'show', '--no-pager', '--no-ask-password',
                               '--property=Id,LoadState,ActiveState', *units],
                              timeout=4, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              errors='replace').stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    states = {}
    for block in rows.strip().split('\n\n'):
        info = dict(line.split('=', 1) for line in block.splitlines() if '=' in line)
        unit = info.get('Id')
        if unit not in units:
            continue
        state = info.get('ActiveState')
        if info.get('LoadState') == 'not-found':
            state = 'missing'
        if state in ('active', 'activating', 'failed', 'inactive', 'missing'):
            states[unit.removesuffix('.service')] = state
    return states


def _guide(ids, say, states=None):
    say('Use one decoder. Give each client the local Beast TCP input 127.0.0.1:30005.')
    for key in ids:
        name, units, hint, url = GUIDES[key]
        say(name)
        if states is not None:
            say('  ' + ', '.join(f"{u} {states.get(u, 'unknown')}" for u in units))
        say('  ' + hint)
        say('  ' + url)
    say('Verify data arrival with each provider. An active service only confirms a running client.')


def _choose(ask, say):
    for n, (name, *_) in enumerate(GUIDES.values(), 1):
        say(f'{n}  {name}')
    choices = {str(n): key for n, key in enumerate(GUIDES, 1)}
    while True:
        raw = ask('Choose one or more numbers (e.g. 1,2,3) or Enter to cancel. ').strip()
        if not raw or raw.lower() in ('q', 'quit'):
            return []
        words = raw.replace(',', ' ').split()
        if words and all(w in choices for w in words):
            return list(dict.fromkeys(choices[w] for w in words))
        say('Enter only the numbers shown. Never enter keys here.')


def run(base, setting=None, *, ask=input, say=print, pi=False):
    """Save selections only after review. Never install or start an upload client."""
    path = base / PLAN
    try:
        if setting == 'off':
            say('Clearing the plan leaves external clients configured.')
            if not pi:
                say('Changes to live USB output take effect at its next start.')
            if ask('Type CLEAR to remove the plan. ').strip() == 'CLEAR':
                path.unlink(missing_ok=True)
                say('Plan cleared. Stop any unwanted feeds in their respective clients.')
                return
            say('Unchanged.')
            return
        ids = _read(base)
        if setting == 'status':
            if not ids:
                say('No feeder plan. Run adsb-feeders to choose providers.' if pi else
                    'No feeder plan. Run feeders to choose providers.')
                return
            say('Local source 127.0.0.1:30005 — ' + _stream())
            _guide(ids, say, _services(ids))
            return
        if setting is not None:
            raise ValueError('Use feeders, feeders status or feeders off.')
        say('Optional feeder setup. Install and enroll with each provider separately.')
        say('A provider may request your exact antenna location. Enter keys only in its own client.')
        if ids:
            say('Current plan — ' + ', '.join(GUIDES[k][0] for k in ids))
        planned = _choose(ask, say)
        if planned:
            _guide(planned, say)
            if not pi:
                say('At the next live USB start, any local client can read port 30005, including '
                    'previously installed feeders that may upload automatically.')
            say('Existing readsb, project sharing and provider settings stay unchanged.')
            if ask('Type SAVE to replace the local plan or press Enter to cancel. ').strip() == 'SAVE':
                with tempfile.NamedTemporaryFile('w', dir=base, delete=False) as f:
                    json.dump({'version': 1, 'providers': planned}, f)
                os.replace(f.name, path)
                say('Plan saved. Run adsb-feeders status to check the receiver.' if pi else
                    'Plan saved. Restart live USB mode if used, then run feeders status.')
                return
    except (EOFError, KeyboardInterrupt):
        pass
    say('Unchanged.')


def exercise():
    """In-memory practice, including invalid input. No profile, services or network."""
    replies = iter(['9', '1,2,1'])
    selected = _choose(lambda _: next(replies), lambda _: None)
    if selected != ['flightaware', 'fr24']:
        raise RuntimeError('Feeder selection check failed.')
    _guide(selected, lambda _: None)
    return True


def _pi():
    import argparse
    parser = argparse.ArgumentParser(prog='adsb-feeders', description=__doc__)
    parser.add_argument('setting', nargs='?', choices=('status', 'off'))
    args = parser.parse_args()
    if os.geteuid() == 0:
        raise ValueError('Use your regular account, without sudo.')
    base = Path.home() / '.local/share/adsb-platform-feeders'
    if base.is_symlink():
        raise ValueError('Refusing a linked feeder folder.')
    if not args.setting:
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
    run(base, args.setting, pi=True)


if __name__ == '__main__':
    try:
        _pi()
    except (OSError, ValueError) as error:
        sys.exit(str(error))
