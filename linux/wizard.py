"""Interactive receiver setup and an in-memory exercise of the same questions."""
from dataclasses import dataclass
import math
import os
import re
import time
import tempfile

import decoder
import feeders
import zone_menu


@dataclass(frozen=True)
class Plan:
    mode: str
    station: dict
    build: str
    networks: tuple[str, ...]
    start: bool
    boot: bool = False
    foreground: bool = False
    original: dict | None = None
    waiting: bool = False
    previous: tuple[str, ...] = ()
    username: str = ''
    previous_username: str = ''
    listed: bool = False


def _ask(prompt):
    answer = input(prompt + ' ').strip()
    if answer.lower() == 'q' or (answer.lower() == 'quit' and not prompt.startswith('Community username')):
        raise EOFError
    return answer


def _choice(ask, say, prompt, choices):
    while True:
        value = ask(prompt).upper()
        if value in choices:
            return value
        say('Choose one of the listed options or enter Q to cancel.')


def _station(build, ask, say, *, rehearsal=False):
    settings = {}
    say('2. Enter the antenna position. Use negative numbers for west and south.')
    for key, label, low, high in (
            ('lat', 'Latitude in decimal degrees', -90, 90),
            ('lon', 'Longitude in decimal degrees', -180, 180),
            ('elev_ft', 'Antenna elevation above sea level in feet', -2000, 35000),
            ('agl_ft', 'Antenna height above ground in feet', 0, 10000)):
        while True:
            try:
                number = float(ask(label))
                if math.isfinite(number) and low <= number <= high:
                    settings[key] = number
                    break
            except ValueError:
                pass
            say(f'Enter a number from {low} to {high}.')
    settings['tz'] = zone_menu.choose(ask, say, practice=rehearsal)
    return build.validate(settings)[0]


def _history(r):
    # Receiver profiles use the station time zone for daily summaries.
    # Do not change their day boundaries or merge them with test data.
    return any(os.path.lexists(r.BASE / 'data' / m) for m in ('rtl', 'existing'))


def _saved(r):
    if r.SITE.is_symlink():
        raise ValueError('Station settings are linked. Leaving them alone.')
    if not r.SITE.exists():
        return None
    settings = r.read(r.SITE)
    # A missing zone file is repairable. Validate the remaining fields first
    # so that damaged or unrelated settings can never be replaced by setup.
    if zone_menu.known(settings.get('tz')) != settings.get('tz') or not settings.get('tz'):
        raise ValueError('Unrecognized saved time zone. Station settings left unchanged.')
    r.build.validate(dict(settings, tz='UTC'))
    return settings


def _save_station(r, plan):
    if plan.original == plan.station:
        return
    if plan.original is not None:
        if _history(r) or dict(plan.original, tz=plan.station['tz']) != plan.station:
            raise ValueError('The live profile changed. Station settings left unchanged.')
        with tempfile.NamedTemporaryFile(dir=r.BASE, prefix='before-time-zone-',
                                         suffix='.json', delete=False) as backup:
            backup.write(r.SITE.read_bytes())
            backup.flush()
            os.fsync(backup.fileno())
        print('Previous station settings backed up in ' + os.path.basename(backup.name))
    r.save(r.SITE, plan.station)


def _repair(r):
    with r.locked():
        r.usb_setup.run('status')
        if r.decoder.probe().get('usb_can_fix'):
            r.usb_setup.run('on')


def _probe(r, usb, ask, say):
    """Return readiness or None to pick a different source. Never substitute demo data."""
    if not usb:
        say('Use the local /run/readsb/aircraft.json file. Raw recording also needs Beast on 127.0.0.1 port 30005.')
    while True:
        hw = r.decoder.probe()
        repair = False
        if usb:
            if any(hw[k] for k in ('readsb_json', 'readsb_active', 'readsb_service',
                                   'dump1090_active', 'dump1090_json')):
                say('Another decoder was detected. Leave it running. Choose 2 for local readsb.')
                return None
            say(f"USB check found {hw['rtl_count']} RTL-SDR device(s), {hw['rtl_accessible']} accessible.")
            if hw['rtl_count'] == hw['rtl_accessible'] == 1 and not hw.get('rtl_bound'):
                return True
            if not hw['rtl_count']:
                say('Connect one RTL-SDR. On Windows, attach it to WSL through the Windows setup menu.')
            else:
                say(hw.get('usb_advice') or 'Connect one accessible RTL-SDR.')
            repair = hw.get('usb_can_fix')
        elif hw['readsb_json']:
            return True
        else:
            say('No local data file yet. Check that readsb is running on this Linux system.')
        say('You can open the dashboard now and connect a receiver later.')
        options = {'R', 'M', ''}
        if repair:
            say('4   Review a USB access or driver fix')
            options.add('4')
        answer = _choice(ask, say, 'R to check again, M for the menu, Enter to open the dashboard without a receiver.', options)
        if answer == 'M':
            return None
        if not answer:
            return False
        if answer == '4':
            _repair(r)


def _decoder(r, ask, say, rehearsal):
    say('The USB decoder needs an internet connection to download and build readsb from GitHub.')
    choices = {'2': 'BUILD', 'BUILD': 'BUILD', '': ''}
    if rehearsal or r.decoder.apt_supported():
        say('1   Install required packages and build the decoder (recommended for Ubuntu and Debian)')
        say('    Uses sudo for apt-get update and package installation. You may need your Linux password.')
        if not rehearsal:
            say('    Packages include ' + ', '.join(r.decoder.PACKAGES) + '.')
        choices.update({'1': 'APT', 'APT': 'APT'})
    else:
        say('This Linux system needs the compiler and development libraries installed separately.')
    say('2   Build only (if the required packages are already installed)')
    return choices[_choice(ask, say, 'Choose a number or press Enter to skip the decoder for now.', choices)]


def _startup(ask, say, service, boot_available):
    wsl = decoder.is_wsl()
    default = '4' if service and boot_available and not wsl else '1'
    options = {'1': 'NOW', 'NOW': 'NOW', '2': 'LATER', 'LATER': 'LATER'}
    say('1   Start now in this window' + (' (recommended)' if default == '1' else ''))
    say('2   Save for later')
    if service:
        options.update({'3': 'START', 'START': 'START'})
        say('3   Start now and at Linux login')
        if boot_available:
            options.update({'4': 'BOOT', 'BOOT': 'BOOT'})
            say('4   Start now and at Linux boot' + (' (recommended)' if default == '4' else ''))
            say('    Option 4 allows ALL services on this account to run before login and')
            say('    after logout. This setting stays on even if you remove the app.')
        else:
            say('Boot startup is unavailable. Linux could not check this account with loginctl.')
    else:
        say('Automatic startup is unavailable on this Linux session.')
    if wsl:
        say('WSL must stay running. Windows startup stays unchanged.')
    options[''] = options[default]
    return options[_choice(ask, say, f'How should the receiver start? [{default}]', options)]


def _plan(r, mode, ask, say, *, rehearsal=False, prepare=False):
    usb = mode == 'live'
    say('1. Open the dashboard without a receiver' if prepare else '1. Check the receiver')
    # Practice never touches a real profile, USB device, service or network.
    if rehearsal:
        ready, service, binary, saved = True, True, False, None
        say('Practice only. Sample hardware. Nothing will be installed, saved or sent.')
    else:
        saved = _saved(r)
        ready = False if prepare else _probe(r, usb, ask, say)
        if ready is None:
            return 'menu'
        service = ready and r.startup.available()
        exe = r.BASE / 'bin/readsb'
        binary = exe.is_file() and not exe.is_symlink() and os.access(exe, os.X_OK)
        if r.UNIT.exists():
            say('An existing Beta 4 startup service stays in place unless you choose to update it.')
    if saved:
        say('2. Reusing your saved antenna location.')
        name = zone_menu.choose(ask, say, saved=saved['tz'], locked=_history(r))
        station = dict(saved, tz=name)
        r.build.validate(station)
    else:
        station = _station(r.build, ask, say, rehearsal=rehearsal)
    say('3. Receiver options')
    build = ''
    if usb:
        if binary:
            say('Using the previously installed USB decoder.')
        else:
            build = _decoder(r, ask, say, rehearsal)
            ready = ready and bool(build)
    if rehearsal:
        previous = (feeders.COMMUNITY,) if usb else ()
    else:
        previous = feeders.defaults(r.BASE, r if usb else None)
    picked = feeders._choose(ask, say, previous, community=usb, wizard=True, existing=not usb)
    if picked is None:
        return None
    networks = tuple(picked)
    old_name = feeders.saved_username(r.BASE) if usb and not rehearsal else ''
    username = feeders.choose_username(ask, say, old_name) if feeders.COMMUNITY in networks else ''
    startup = 'LATER'
    if ready:
        boot_available = service and (rehearsal or r.startup.boot_available())
        startup = _startup(ask, say, service, boot_available)

    say('4. Review your settings')
    say('Source     ' + ('USB RTL-SDR' if usb else 'Existing local readsb'))
    say(f"Position   {station['lat']}, {station['lon']}   Time zone   {station['tz']}")
    say(f"Elevation  {station['elev_ft']} ft above sea level   Height   {station['agl_ft']} ft above ground")
    if usb:
        same = 'Use installed decoder' if binary else 'Skip for now'
        say('Decoder    ' + {'': same, 'BUILD': 'Compile readsb', 'APT': 'Install packages with sudo and compile readsb'}[build])
    feeders.review(networks, say, usb=usb, waiting=not ready, username=username)
    if usb and feeders.COMMUNITY not in networks:
        say('Community Sharing will be disabled.')
    if ready:
        say('Startup    ' + {'NOW': 'Start now in this window', 'LATER': 'Save only',
                             'START': 'Start now and on login', 'BOOT': 'Start now and at Linux boot'}[startup])
        if startup == 'BOOT':
            say('           Enable lingering for all user services on this account.')
    if not ready:
        say('Dashboard  Waiting for receiver. No recording, sharing or simulated aircraft.')
    listed = False
    if ready and username:
        say('1   Save with community listing OFF. This also removes any current listing.')
        say('2   Save and list ' + username + ' with Cloudflare monitoring during live USB reception.')
        answer = _choice(ask, say, 'Choose 1 or 2. Enter cancels.', ('1','2','APPLY',''))
        listed = answer == '2'
    else:
        answer = _choice(ask, say, 'Type 1 or APPLY to confirm, or press Enter to cancel.', ('1', 'APPLY', ''))
    if not answer:
        return None
    return Plan(mode, station, build, networks, startup in ('START', 'BOOT'),
                startup == 'BOOT', startup == 'NOW', saved, not ready, previous, username, old_name, listed)


def _exercise(r):
    # Replay both branches including rejected latitude, time zone, and sharing default.
    station = dict(lat=40., lon=-105., elev_ft=5000., agl_ft=20., tz='UTC')
    for mode, options in [('live', ['BUILD', '', 'Practice', 'START']), ('existing', ['', 'BOOT']), ('existing', ['1,2', '1'])]:
        answers = iter(['91', '40', '-105', '5000', '20', 'Invalid_Time_Zone', '', *options, 'APPLY'])
        plan = _plan(r, mode, lambda _: next(answers), lambda _: None, rehearsal=True)
        networks = (feeders.COMMUNITY,) if mode == 'live' else (() if 'BOOT' in options else ('flightaware', 'fr24'))
        expected = Plan(mode, station, 'BUILD' if mode == 'live' else '', networks,
                        mode == 'live' or 'BOOT' in options, 'BOOT' in options, options[-1] == '1',
                        previous=(feeders.COMMUNITY,) if mode == 'live' else (),
                        username='Practice' if mode == 'live' else '')
        if plan != expected or next(answers, None) is not None:
            raise RuntimeError('Station wizard practice check failed.')
    return True


def _menu():
    print()
    print('1   Connect a USB RTL-SDR and antenna')
    print('2   Use an existing local readsb receiver')
    print('3   Practice only with sample hardware (no reception)')
    print('4   Check USB access or repair a driver conflict')
    print('5   Choose feeder networks and get setup instructions')
    print('6   Open the dashboard without a receiver')
    print('7   Software updates and rollback')
    print('8   Community listing and privacy')
    choice = _choice(_ask, print, 'Your choice [Enter exits]', ('1', '2', '3', '4', '5', '6', '7', '8', ''))
    return 'prepare' if choice == '6' else choice


def _service_dashboard(r, mode, previous):
    # A successful systemctl call confirms process launch, not dashboard or radio readiness.
    print('Waiting for the receiver dashboard...', flush=True)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            if r.RUNTIME.stat().st_ino != previous:
                current = r.read(r.RUNTIME)
                url = current.get('url')
                if (current.get('mode') == mode and isinstance(url, str)
                        and re.fullmatch(r'http://127\.0\.0\.1:[0-9]{1,5}/dashboard/', url)):
                    print('Open ' + url)
                    r.open_dashboard(url)
                    return
        except FileNotFoundError:
            pass
        time.sleep(.25)
    print('The service is enabled but the dashboard is not ready. Check the receiver connection.')


def run(receiver_module, *, practice=False, port=None, source=None):
    """Run outside the supervisor lock. Confirm changes before applying them."""
    r = receiver_module
    if practice:
        return _exercise(r)
    if source not in (None, '1', '2', 'prepare'):
        raise ValueError('Choose a USB receiver or local readsb.')
    used_tools = False
    try:
        print('ADS-B Platform   |   Linux receiver setup')
        print('Enter Q to exit. The station location stays on this computer.')
        while True:
            source = source or _menu()
            if source == '4':
                _repair(r)
                used_tools = True
            elif source == '5':
                with r.locked():
                    r.feeders.run(r.BASE, receiver=r)
                used_tools = True
            elif source == '7':
                r.updater.run(r)
                return True
            elif source == '8':
                r.listing()
                used_tools = True
            elif not source:
                raise EOFError
            else:
                plan = _plan(r, 'existing' if source == '2' else 'live', _ask, print,
                             rehearsal=source == '3', prepare=source == 'prepare')
                if plan is None:
                    raise EOFError
                if plan != 'menu':
                    break
            source = None
        if source == '3':
            print('Practice complete. Nothing was installed, saved or sent.')
            return True
    except (EOFError, KeyboardInterrupt):
        print('Setup closed. No new station settings applied.')
        return used_tools

    with r.locked():
        saved = _saved(r)
        if saved != plan.original:
            raise ValueError('Station settings changed during setup. Restart the wizard.')
        if plan.build:
            r.decoder.build_decoder(r.BASE, plan.build == 'APT')
        if _saved(r) != plan.original:
            raise ValueError('Station settings changed while building. Reopen setup.')
        usb = plan.mode == 'live'
        owner = r if usb else None
        if (feeders.defaults(r.BASE, owner) != plan.previous or
                (usb and feeders.saved_username(r.BASE) != plan.previous_username)):
            raise ValueError('Feeder settings changed during setup. Review your choices again.')
        _save_station(r, plan)
        feeders.apply(r.BASE, plan.networks, owner, pending=plan.waiting, username=plan.username, listed=plan.listed)
    print('Station settings saved.')
    clients = [key for key in plan.networks if key in feeders.GUIDES]
    if clients:
        feeders._guide(clients, print)
    mode = 'rtl' if plan.mode == 'live' else 'existing'
    if plan.start or plan.foreground:
        if mode == 'rtl':
            print('On the dashboard, look for Direct ADS-B confirmed under Receiver checks.')
        else:
            print('Check the dashboard for fresh local readsb data.')
    if plan.start:
        # The new service needs the same exclusive lock as foreground reception.
        previous = r.RUNTIME.stat().st_ino if r.RUNTIME.exists() else None
        r.startup.configure(r, True, mode=plan.mode)
        if plan.boot:
            r.startup.before_login()
        _service_dashboard(r, mode, previous)
    elif plan.foreground:
        print('Keep this window open. Press Ctrl+C to stop the receiver.')
        with r.locked():
            r.launch(mode, port)
    elif plan.waiting:
        with r.locked():
            r.wait_for_receiver(port)
    else:
        print('Reception was not started. Reopen setup when ready and select the same source.')
    return True
