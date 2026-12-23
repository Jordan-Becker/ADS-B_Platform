"""Check a named zone locally. Only an approved package repair uses the network."""
from datetime import datetime, timedelta, timezone
import os
import platform
import re
import struct
import subprocess
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


_SUDO = '/usr/bin/sudo'
_APT = '/usr/bin/apt-get'
_ENV = '/usr/bin/env'


def _key(name):
    return isinstance(name, str) and bool(re.fullmatch(
        r'[A-Za-z0-9_+-][A-Za-z0-9_+.-]*(?:/[A-Za-z0-9_+-][A-Za-z0-9_+.-]*)*', name))


def works(name: str) -> bool:
    """Exercise the installed rules, even when this process cached a working copy."""
    if not _key(name):
        return False
    try:
        zone = ZoneInfo.no_cache(name)
        # Exercise both parts of the year without assuming a DST transition or
        # whole-hour offsets. UTC round trips also cover ambiguous local times.
        for month in (1, 7):
            instant = datetime(2026, month, 15, 12, tzinfo=timezone.utc)
            local = instant.astimezone(zone)
            if local.astimezone(timezone.utc) != instant:
                return False
            if name in ('UTC', 'Etc/UTC') and local.utcoffset() != timedelta(0):
                return False
        return True
    except (ZoneInfoNotFoundError, OSError, ValueError, OverflowError,
            EOFError, struct.error, IndexError, AssertionError):
        # A truncated TZif file may fail part-way through the binary parser.
        return False


def _supported():
    try:
        distro = platform.freedesktop_os_release().get('ID')
    except (OSError, ValueError, AttributeError):
        return False
    return (distro in ('ubuntu', 'debian') and os.geteuid() != 0
            and all(os.access(path, os.X_OK) for path in (_SUDO, _APT, _ENV)))


def offer(name, ask, say) -> bool:
    """Repair a selected catalog entry, without changing the station or system zone."""
    if not _key(name):
        return False
    if works(name):
        return True
    say(f'Linux cannot load the time-zone rules for {name}.')
    if not _supported():
        say('Automatic repair needs Ubuntu or Debian with sudo and APT.')
        say('Use an available zone or reinstall tzdata with your Linux package manager and retry.')
        return False
    say('Repair uses sudo to refresh APT lists and reinstall tzdata for this Linux system.')
    say('It needs internet and may ask for your Linux password. Package changes remain if you exit setup.')
    if ask('Repair Linux time-zone data now? [y/N]').strip().lower() not in ('y', 'yes'):
        say('Repair skipped. You can select another zone.')
        return False

    # No zone name or other user input is passed to a privileged command.
    for command in ([_SUDO, '--', _APT, 'update'],
                    [_SUDO, '--', _ENV, 'DEBIAN_FRONTEND=noninteractive', _APT, 'install',
                     '--no-remove', '--no-install-recommends', '--reinstall', '-y', 'tzdata']):
        try:
            result = subprocess.run(command, cwd='/')
        except (OSError, subprocess.SubprocessError):
            say('Could not run package repair. Check sudo and APT or choose another zone.')
            return False
        if result.returncode:
            say('Repair failed. Check your Linux password and network connection or choose another zone.')
            return False

    ZoneInfo.clear_cache(only_keys=[name])
    if not works(name):
        say(f'Linux still cannot load {name}. Choose another region or check your tzdata installation.')
        return False
    say(f'Repair complete. Verified {name}.')
    return True
