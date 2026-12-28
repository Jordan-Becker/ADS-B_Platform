"""Optional local Beast output, setup guides and read-only client checks."""
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys
import tempfile
import time

PORT = 30005
PLAN = 'feeder-plan.json'
PI_CONFIG = Path('/etc/adsb-platform')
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


COMMUNITY = 'community'
NAMES = {key: details[0] for key, details in GUIDES.items()}
NAMES[COMMUNITY] = 'Community Sharing'


def valid_username(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{2,23}', value))


def _private_json(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {}
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 1024:
        raise ValueError('Invalid sharing settings.')
    raw = path.read_bytes()
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError('Invalid sharing settings.')
    return data


def saved_username(base):
    pref = _private_json(base / 'sharing-choice.json')
    name = pref.get('username')
    return name if pref.get('yes') is True and valid_username(name) else ''


def active_username(base):
    # Only an approved live profile may label uploads. An empty v2 marker
    # belongs to an older installation whose owner did not provide a name.
    marker = _private_json(base / 'share-full-v2')
    if not marker:
        return ''
    if set(marker) != {'username'} or not valid_username(marker['username']):
        raise ValueError('Invalid Community username. Review feeder settings.')
    return marker['username']


def choose_username(ask, say, previous=''):
    say('Choose a nickname. Other participants see it only if you approve a listing.')
    say('Use 3–24 letters (A–Z, a–z), digits, underscores or hyphens. Start with a letter or digit.')
    say('Keep passwords, contact details and locations out of the name.')
    prompt = 'Community username' + (f' [Enter keeps {previous}]' if previous else '') + ' (Q cancels) '
    while True:
        value = ask(prompt).strip()
        if value.lower() == 'q':
            raise EOFError
        if not value and previous:
            return previous
        if valid_username(value):
            return value
        say('Enter 3–24 characters. Start with a letter or digit and use only A–Z, a–z, 0–9, _ or -.')


def selection(base, receiver=None):
    """Read old client plans and USB choices without granting upload permission."""
    ids = _read(base)
    if receiver is None:
        return tuple(ids)
    pref = base / 'sharing-choice.json'
    if pref.is_symlink():
        raise ValueError('Refusing a linked sharing choice.')
    if pref.exists():
        # Only a literal boolean counts. A saved choice still requires review in setup.
        data = _private_json(pref)
        selected = isinstance(data, dict) and data.get('yes') is True
    else:
        selected = receiver.sharing('rtl')
    return tuple(ids) + ((COMMUNITY,) if selected else ())


def initial(base, ids):
    """Preselect only for a new USB profile. Never upgrade a legacy grant."""
    if ids or any((base / n).exists() or (base / n).is_symlink() for n in
                  ('station.json', 'sharing-choice.json', 'share-enabled', 'share-full-v2', 'configured')):
        return ids
    return (COMMUNITY,)


def defaults(base, receiver):
    ids = selection(base, receiver)
    return initial(base, ids) if receiver is not None else ids


def _pi_selection(base):
    # First-boot choices are system-wide until the user saves or clears a private list.
    local = base / PLAN
    source = base if local.is_symlink() or local.exists() or (base / '.local-plan').exists() else PI_CONFIG
    flag = PI_CONFIG / 'share-enabled'
    enabled = flag.is_file() and not flag.is_symlink()
    return tuple(_read(source)) + ((COMMUNITY,) if enabled else ())


def _pi_change(wanted, current, say):
    if wanted != current:
        cmd = 'on' if wanted else 'off'
        say(f'To change Community Sharing on this Pi, run sudo adsb-sharing {cmd} separately.')
        say('Saving this checklist alone leaves the system sender unchanged.')


def _choose(ask, say, current=(), *, community=False, wizard=False, existing=False, pi=False):
    say('Feeder networks  ·  Choose any combination')
    choices = {}
    for n, (key, name) in enumerate(NAMES.items(), 1):
        if key == COMMUNITY and not community:
            if existing:
                say(f'{n}  [–] {name} (live USB only)')
            continue
        choices[str(n)] = key
        note = ''
        if key == COMMUNITY:
            note = ' (Pi system service)' if pi else ' (built in, live USB only)'
        mark = 'x' if key in current else ' '
        say(f'{n}  [{mark}] {name}{note}')
    say('0  None')
    say('Networks 1–6 need their own clients and accounts. Enter keys only in those clients.')
    if current:
        say('Type the full list to replace the checked choices. Removing a client here does not stop its software.')
    if community and not pi:
        say('Include 7 to choose a Community name. Listing requires separate approval.')
    prompt = 'Enter keeps the selection' if wizard else 'Enter cancels'
    while True:
        raw = ask(f'Network numbers (e.g. 1,2) · {prompt}. ').strip()
        if not raw:
            return list(current) if wizard else None
        if raw.lower() in ('q', 'quit'):
            return None
        if raw == '0':
            return []
        words = raw.replace(',', ' ').split()
        if words and all(w in choices for w in words):
            return list(dict.fromkeys(choices[w] for w in words))
        say('Choose listed numbers or 0 by itself. Never enter keys here.')


def review(ids, say, *, usb=True, waiting=False, username=''):
    say('Feeders    ' + (', '.join(NAMES[k] for k in ids) or 'None selected'))
    if any(key in GUIDES for key in ids):
        say('Install and enroll each external client separately. A provider may request your antenna location.')
        if usb:
            say('Live USB opens 127.0.0.1:30005. Any local client can use it, including '
                'previously installed feeders that may upload automatically.')
    if usb and COMMUNITY in ids:
        say('Community username   ' + username)
        say('Optional listing on adsbplatform.duckdns.org shares your nickname, link status, latency,')
        say('aircraft count, map and aircraft list with other participating receivers.')
        say("Listing also sends your nickname, decoder health, aircraft count and heartbeat timing")
        say("to the operator’s Cloudflare service. It receives no coordinates or raw messages.")
        say('Monitoring resumes with each live USB session while listed, even if the relay goes offline.')
        say('Raw messages, signal levels and precise aircraft timestamps stay local. No antenna coordinates.')
        say('The operator and Cloudflare can see connection IPs. Aircraft can suggest your coverage area.')
        if waiting:
            say('Preference only. Choose whether to list during live USB setup.')


def apply(base, ids, receiver=None, *, pending=False, pi=False, username='', listed=False):
    """Keep the v1 plan for external clients. It can never authorize a sender."""
    clients = [k for k in ids if k in GUIDES]
    share = COMMUNITY in ids
    if receiver is not None and share and not valid_username(username):
        raise ValueError('Choose a valid Community username before saving.')
    path = base / PLAN
    if receiver is not None and not share:
        receiver.consent(False)
    if pi:
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        override = base / '.local-plan'
        if override.is_symlink():
            raise ValueError('Refusing a linked plan marker.')
        override.touch(mode=0o600)
    if not clients:
        path.unlink(missing_ok=True)
    else:
        with tempfile.NamedTemporaryFile('w', dir=base, delete=False) as f:
            json.dump({'version': 1, 'providers': clients}, f)
        os.replace(f.name, path)
    if receiver is not None and share:
        if pending:
            receiver.save(base / 'sharing-choice.json', dict(yes=True, username=username))
        else:
            receiver.consent(True, username, listed=listed)


def run(base, setting=None, *, ask=input, say=print, pi=False, receiver=None):
    """Review choices before saving. Listing withdrawal can request removal at the community relay."""
    try:
        if setting == 'off':
            say('Clearing the plan leaves external clients configured.')
            if receiver is not None:
                say('This also disables Community Sharing for live USB.')
            if pi:
                _pi_change(False, (PI_CONFIG / 'share-enabled').is_file(), say)
            if ask('Type CLEAR to remove the plan. ').strip() == 'CLEAR':
                apply(base, (), receiver, pi=pi)
                say('Plan cleared. Stop any unwanted feeds in their respective clients.')
                return
            say('Unchanged.')
            return
        ids = _pi_selection(base) if pi else selection(base, receiver)
        if setting == 'status':
            if not ids:
                say('No feeder plan. Run adsb-feeders to choose providers.' if pi else
                    'No feeder plan. Run feeders to choose providers.')
                return
            clients = [k for k in ids if k in GUIDES]
            if clients:
                say('Local source 127.0.0.1:30005 — ' + _stream())
                _guide(clients, say, _services(clients))
            if pi:
                say('Community Sharing — ' + ('enabled' if COMMUNITY in ids else 'off') +
                    '. Run adsb-sharing status to check the Pi sender.')
            elif COMMUNITY in ids:
                state = ('enabled for live USB' if receiver.sharing('rtl')
                         else 'listing off, pending approval in setup')
                say('Community Sharing — ' + state + '. Delivery is unverified.')
                current = receiver.community.username(base) if receiver.sharing('rtl') else ''
                pending = saved_username(base)
                if receiver.sharing('rtl'):
                    say('Community username   ' + (current or 'Unlabeled. Run feeders to choose a username.'))
                    say('Cloudflare monitoring approved.' if receiver.community.monitoring(base) else
                        'Cloudflare monitoring off. Review listing and confirm JOIN to enable it.')
                if pending and pending != current:
                    say('Pending username   ' + pending + ' (confirm in live USB setup)')
            return
        if setting is not None:
            raise ValueError('Use feeders, feeders status or feeders off.')
        current = initial(base, ids) if receiver is not None else ids
        planned = _choose(ask, say, current, community=receiver is not None or pi, pi=pi)
        if planned is not None:
            pending = receiver is not None and not receiver.SITE.is_file()
            username = (choose_username(ask, say, saved_username(base))
                        if receiver is not None and COMMUNITY in planned else '')
            review(planned, say, usb=not pi, waiting=pending, username=username)
            if pi:
                _pi_change(COMMUNITY in planned, COMMUNITY in ids, say)
            elif COMMUNITY in ids and COMMUNITY not in planned:
                say('Community Sharing will be disabled.')
            clients = [k for k in planned if k in GUIDES]
            if clients:
                _guide(clients, say)
            can_list = username and not pending
            choices = 'SAVE for local only (remove listing), JOIN to save and list, Enter to cancel. ' if can_list else (
                'Type SAVE to replace the local plan or press Enter to cancel. ')
            answer = ask(choices).strip()
            if answer == 'SAVE' or (can_list and answer == 'JOIN'):
                apply(base, planned, receiver, pending=pending, pi=pi, username=username, listed=answer=='JOIN')
                say('Plan saved. Run adsb-feeders status to check the receiver.' if pi else
                    'Plan saved. Restart live USB mode if used, then run feeders status.')
                return
    except (EOFError, KeyboardInterrupt):
        pass
    say('Unchanged.')


def exercise():
    """In-memory practice, including invalid input. No profile, services or network."""
    replies = iter(['9', '1,2,7,1'])
    selected = _choose(lambda _: next(replies), lambda _: None, community=True)
    if selected != ['flightaware', 'fr24', COMMUNITY]:
        raise RuntimeError('Feeder selection check failed.')
    review(selected, lambda _: None, username='Practice')
    _guide([k for k in selected if k in GUIDES], lambda _: None)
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
