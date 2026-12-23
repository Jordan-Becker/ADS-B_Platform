"""Choose a station time zone offline. Package repair requires separate consent."""
from datetime import datetime
import os
from pathlib import Path
import re
from zoneinfo import ZoneInfo

import zone_repair


# Ship names separately from the rules so an incomplete Linux installation
# can still present a world menu and recognize missing valid selections.
def _names():
    sections = Path(__file__).with_name('zone_names.txt').read_text('ascii').split('\n\n')
    return tuple(tuple(s for s in section.splitlines() if s and not s.startswith('#'))
                 for section in sections)


CITIES, EXTRA = _names()
KEYS = {z.casefold(): z for z in CITIES + EXTRA}
REGIONS = sorted({z.split('/')[0] for z in CITIES})
QUICK = {
    '1': 'America/New_York', '2': 'America/Chicago', '3': 'America/Denver',
    '4': 'America/Los_Angeles', '5': 'America/Anchorage', '6': 'Pacific/Honolulu',
}
OTHER = {'1': 'UTC', '2': 'America/Phoenix', '3': 'America/Indiana/Indianapolis'}
# Convenient US shortcuts, not fixed-offset rules. Confirm the actual city below.
SHORT = {'et': '1', 'est': '1', 'edt': '1', 'eastern': '1',
         'ct': '2', 'cst': '2', 'cdt': '2', 'central': '2',
         'mt': '3', 'mst': '3', 'mdt': '3', 'mountain': '3',
         'pt': '4', 'pst': '4', 'pdt': '4', 'pacific': '4',
         'akst': '5', 'akdt': '5', 'alaska': '5', 'hst': '6', 'hawaii': '6'}


def known(raw):
    """Use catalog spelling. Also allow newer valid identifiers on this host."""
    if not isinstance(raw, str) or len(raw) > 160:
        return None
    key = raw.strip().replace(' ', '_')
    if key.casefold() in KEYS:
        return KEYS[key.casefold()]
    if '/' in key and re.fullmatch(r'[A-Za-z]+(?:/[A-Za-z0-9_+-]+)+', key) and zone_repair.works(key):
        return key
    return None


def _linux_candidates():
    yield os.environ.get('TZ', '').removeprefix(':').removeprefix('/usr/share/zoneinfo/')
    try:
        link = Path('/etc/localtime')
        if link.is_symlink():
            yield str(link.resolve().relative_to('/usr/share/zoneinfo'))
    except (OSError, RuntimeError, ValueError):
        pass
    try:
        yield Path('/etc/timezone').read_text('ascii').strip()
    except (OSError, UnicodeError):
        pass


def detect():
    # WSL guests may use UTC while their Windows desktop uses a local zone.
    name = known(os.environ.get('ADSB_WINDOWS_TZ'))
    if name:
        return 'Windows', name
    for raw in _linux_candidates():
        name = known(raw)
        if name:
            return 'Linux', 'UTC' if name in ('Etc/UTC', 'Etc/GMT') else name
    return None, None


def _list(ask, say, title, items, prefix=''):
    page = 0
    while True:
        say(title)
        for i, item in enumerate(items[page:page+12], page+1):
            say(f"{i:>3}  " + item.removeprefix(prefix).replace('_', ' ').replace('/', ' / '))
        more = 'N next, ' if page+12 < len(items) else ''
        back = 'P previous, ' if page else ''
        value = ask('Number, ' + more + back + 'or Enter to go back.').strip().lower()
        if not value:
            return None
        if value == 'n' and more:
            page += 12
        elif value == 'p' and back:
            page -= 12
        elif value.isascii() and value.isdecimal() and len(value) <= 3 and 1 <= int(value) <= len(items):
            return items[int(value)-1]
        else:
            say('Choose a listed number.')


def _browse(ask, say):
    while True:
        region = _list(ask, say, 'Choose a region', REGIONS)
        if not region:
            return None
        prefix = region + '/'
        cities = [z for z in CITIES if z.startswith(prefix)]
        zone = _list(ask, say, region + '  /  Choose a city', cities, prefix)
        if zone:
            return zone


def _regional(number, detected):
    if number == '1' and detected in (OTHER['3'], 'America/Kentucky/Louisville'):
        return detected
    return QUICK[number]


def _typed(value, detected, say):
    key = value.casefold().replace(' ', '_')
    if key == 'd' and detected:
        return detected
    if key in SHORT:
        name = _regional(SHORT[key], detected)
        say('Using the US regional clock for ' + name + '. Check the time before confirming.')
        return name
    name = known(value)
    if name:
        return name
    matches = [z for z in CITIES if z.rsplit('/', 1)[-1].casefold() == key]
    if len(matches) == 1:
        return matches[0]
    say('Unknown time zone. Choose a listed number or type a city such as Indianapolis.')
    return None


def _other(detected, ask, say):
    while True:
        say('Other time zones')
        say('  1  UTC')
        say('  2  Arizona (Phoenix)')
        say('  3  Indiana (Indianapolis)')
        say('  4  Browse world cities')
        value = ask('Number, city, or zone name. Enter goes back.').strip()
        if not value:
            return None
        if value in OTHER:
            return OTHER[value]
        zone = _browse(ask, say) if value == '4' else _typed(value, detected, say)
        if zone:
            return zone


def _input(value, detected, ask, say):
    if value in QUICK:
        return _regional(value, detected)
    if value.casefold() in ('7', 'other'):
        return _other(detected, ask, say)
    return _typed(value, detected, say)


def _require(name, ask, say, practice):
    if zone_repair.works(name):
        return True
    if practice:
        say('These rules are unavailable. Practice never installs packages.')
        return False
    return zone_repair.offer(name, ask, say)


def choose(ask, say, *, saved=None, locked=False, practice=False):
    """Offer the computer's zone for new stations. Retain a saved default."""
    if not _require('UTC', ask, say, practice):
        raise ValueError('Linux needs working UTC rules before the receiver can start.')
    if locked:
        say('Keeping ' + saved + ' to preserve the dates of recorded flights.')
        if not _require(saved, ask, say, practice):
            raise ValueError('Saved time zone unavailable. Station and recordings left unchanged.')
        return saved

    origin, detected = (None, None) if practice else detect()
    default = saved or detected or 'UTC'
    say('')
    say('Station time zone')
    if saved:
        say('Saved     ' + saved)
    if detected:
        say(f'{origin:<9} {detected}' + ('  (D to use this)' if saved and saved != detected else ''))
    elif not practice:
        say('No local zone detected. Choose the time zone at your antenna.')
    while True:
        say('  1  Eastern')
        say('  2  Central')
        say('  3  Mountain')
        say('  4  Pacific')
        say('  5  Alaska')
        say('  6  Hawaii')
        say('  7  Other')
        value = ask(f'Choose 1-7 or press Enter to keep [{default}].').strip()
        zone = _input(value, detected, ask, say) if value else default
        if not zone or not _require(zone, ask, say, practice):
            continue
        clock = datetime.now(ZoneInfo.no_cache(zone)).strftime('%Y-%m-%d %H:%M %Z')
        say(f'Station clock   {clock}   {zone}')
        return zone
