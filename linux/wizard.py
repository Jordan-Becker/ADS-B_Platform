"""Interactive receiver setup and an in-memory exercise of the same questions."""
from dataclasses import dataclass
import math
import os


@dataclass(frozen=True)
class Plan:
    mode: str
    station: dict
    build: str
    share: bool
    start: bool
    boot: bool = False


def _ask(prompt):
    answer = input(prompt + ' ').strip()
    if answer.lower() in ('q', 'quit'):
        raise EOFError
    return answer


def _choice(ask, say, prompt, choices):
    while True:
        value = ask(prompt)
        if value in choices:
            return value
        say('Choose one of the listed options or enter Q to cancel.')


def _station(build, ask, say):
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
    while True:
        settings['tz'] = ask('Time zone, e.g. America/Indiana/Indianapolis [UTC]') or 'UTC'
        try:
            return build.validate(settings)[0]
        except ValueError:
            say('Use an installed time zone name or press Enter for UTC.')


def _saved(r):
    if r.SITE.is_symlink():
        raise ValueError('Station settings are linked. Leaving them alone.')
    if not r.SITE.exists():
        return None
    settings = r.read(r.SITE)
    r.build.validate(settings)
    return settings


def _plan(r, mode, ask, say, *, rehearsal=False):
    # Practice never touches a real profile, USB device, service or network.
    if rehearsal:
        hw = dict(rtl_count=1, rtl_accessible=1, readsb_json=True)
        service, binary, saved = True, False, None
        say('Practice only. Sample hardware. Nothing will be installed, saved or sent.')
    else:
        hw = r.decoder.probe()
        service = r.startup.available()
        exe = r.BASE / 'bin/readsb'
        binary = exe.is_file() and not exe.is_symlink() and os.access(exe, os.X_OK)
        saved = _saved(r)
        if not service:
            say('The systemd user manager is unavailable. You can run the receiver in the terminal.')
        if r.UNIT.exists():
            say('An existing Beta 4 startup service stays in place unless you choose to update it.')
    usb = mode == 'live'
    if usb:
        if not rehearsal and any(hw[k] for k in ('readsb_json', 'readsb_active', 'readsb_service',
                                                  'dump1090_active', 'dump1090_json')):
            raise ValueError('Another decoder was detected. Leave it running. For local readsb, choose 2.')
        say(f"USB check found {hw['rtl_count']} RTL-SDR device(s), {hw['rtl_accessible']} accessible.")
        ready = hw['rtl_count'] == hw['rtl_accessible'] == 1 and not hw.get('rtl_bound')
        if hw.get('usb_advice') and not ready:
            say(hw['usb_advice'])
            if hw.get('usb_can_fix'):
                say('Select 4 in the main menu to review a USB fix and reconnect the stick.')
        if not ready:
            say('You can prepare settings now. Live reception requires one accessible RTL-SDR.')
    else:
        ready = hw['readsb_json']
        say('The dashboard reads /run/readsb/aircraft.json. Raw recording requires Beast on 127.0.0.1 port 30005.')
        if not ready:
            say('The local readsb file is missing. You can save settings now and start readsb separately.')

    if saved:
        say('2. Reusing your saved station to preserve range history.')
    station = saved or _station(r.build, ask, say)
    say('3. Choose what to install.')
    build = ''
    share = False
    if usb:
        if binary:
            say('Using the previously installed private decoder.')
        else:
            say('BUILD downloads pinned readsb source from GitHub and compiles it under your account.')
            if rehearsal or r.decoder.apt_supported():
                say('APT also runs sudo apt-get update and installs the required system build packages.')
                if not rehearsal:
                    say('Packages include ' + ', '.join(r.decoder.PACKAGES) + '.')
                build = _choice(ask, say, 'Type BUILD or APT, or press Enter to skip building.', ('', 'BUILD', 'APT'))
            else:
                say('Install the compiler and readsb development libraries with your package manager first.')
                build = _choice(ask, say, 'Type BUILD or press Enter to skip building.', ('', 'BUILD'))
            ready = ready and bool(build)
        say('Optional sharing sends up to two direct frames per aircraft and UTC reception times')
        say('every 15 seconds to the maintainer at adsbplatform.duckdns.org during live USB reception.')
        say('The relay sees your IP. Aircraft positions may suggest your coverage area.')
        say('Antenna coordinates and receiver IDs are excluded.')
        share = _choice(ask, say, 'Type SHARE to opt in or press Enter to keep data local.', ('', 'SHARE')) == 'SHARE'
    start = boot = False
    if ready and service:
        say('START starts reception now and installs a systemd user service for login and failure recovery.')
        say('BOOT also enables systemd lingering. All user services on this account can then run')
        say('at Linux boot before login and after logout. This setting remains if you remove the program.')
        say('Under WSL the Linux distribution must start first. Windows startup is unchanged.')
        startup = _choice(ask, say, 'Type START, BOOT, or press Enter to leave startup unchanged.',
                          ('', 'START', 'BOOT'))
        start, boot = bool(startup), startup == 'BOOT'

    say('4. Review the proposed settings.')
    say('Source     ' + ('USB RTL-SDR' if usb else 'Existing local readsb'))
    say(f"Position   {station['lat']}, {station['lon']}   Time zone   {station['tz']}")
    say(f"Elevation  {station['elev_ft']} ft above sea level   Height   {station['agl_ft']} ft above ground")
    say('Build      ' + {'': 'Skip', 'BUILD': 'Compile readsb', 'APT': 'Install packages with sudo and compile readsb'}[build])
    say('Sharing    ' + ('Enable for live USB reception' if share else 'Turn live sharing off'))
    say('Startup    ' + ('Start now and enable account lingering at Linux boot' if boot else 'Start now and on login' if start else 'Unchanged'))
    if not ready:
        say('This receiver still needs the missing hardware, decoder or local data before it can run.')
    if ask('Type APPLY to confirm or press Enter to cancel.') != 'APPLY':
        return None
    return Plan(mode, station, build, share, start, boot)


def _exercise(r):
    # Replay both branches including rejected latitude, time zone, and sharing default.
    station = dict(lat=40., lon=-105., elev_ft=5000., agl_ft=20., tz='UTC')
    for mode, options in [('live', ['BUILD', '', 'START']), ('existing', ['BOOT']), ('existing', [''])]:
        answers = iter(['91', '40', '-105', '5000', '20', 'Invalid_Time_Zone', '', *options, 'APPLY'])
        plan = _plan(r, mode, lambda _: next(answers), lambda _: None, rehearsal=True)
        expected = Plan(mode, station, 'BUILD' if mode == 'live' else '', False, mode == 'live' or 'BOOT' in options, 'BOOT' in options)
        if plan != expected or next(answers, None) is not None:
            raise RuntimeError('Station wizard practice check failed.')
    return True


def run(receiver_module, *, practice=False):
    """Run before entering the supervisor lock. Only confirmed live setup can make changes."""
    r = receiver_module
    if practice:
        return _exercise(r)
    try:
        print('ADS-B Platform   |   Linux receiver setup')
        print('Enter Q to cancel. The station location is kept on this computer.')
        print('1. Pick a source.')
        print('1   Connect a USB RTL-SDR')
        print('2   Use a local readsb installation')
        print('3   Practice USB setup with sample hardware and no changes')
        print('4   Check USB access or repair a driver conflict')
        print('5   Choose feeder networks and get setup instructions')
        source = _choice(_ask, print, 'Your choice [Enter cancels]', ('1', '2', '3', '4', '5', ''))
        if source == '4':
            with r.locked():
                r.usb_setup.run('status')
                if r.decoder.probe().get('usb_can_fix'):
                    return r.usb_setup.run('on')
                return True
        if source == '5':
            with r.locked():
                r.feeders.run(r.BASE)
            return True
        if not source:
            raise EOFError
        plan = _plan(r, 'existing' if source == '2' else 'live', _ask, print, rehearsal=source == '3')
        if plan is None:
            raise EOFError
        if source == '3':
            print('Practice complete. Nothing was installed, saved or sent.')
            return True
    except (EOFError, KeyboardInterrupt):
        print('Setup cancelled. No changes made.')
        return False

    with r.locked():
        saved = _saved(r)
        if saved is not None and saved != plan.station:
            raise ValueError('Station settings changed during setup. Restart the wizard.')
        if plan.build:
            r.decoder.build_decoder(r.BASE, plan.build == 'APT')
        if saved is None:
            r.save(r.SITE, plan.station)
        r.consent(plan.share)
    print('Station settings saved.')
    print('Optional feeder guide: reopen the wizard and choose 5 before starting the receiver.')
    if plan.start:
        # The new service needs the same exclusive lock as foreground reception.
        r.startup.configure(r, True, mode=plan.mode)
        if plan.boot:
            r.startup.before_login()
    else:
        if plan.mode == 'live' and not os.access(r.BASE / 'bin/readsb', os.X_OK):
            print('Run the wizard again to build readsb before starting live reception.')
        print('Once ready, use this command in a Linux terminal.')
        print('~/.local/share/adsb-platform-beta4/current/linux/adsb-beta4 ' + plan.mode)
    return True
