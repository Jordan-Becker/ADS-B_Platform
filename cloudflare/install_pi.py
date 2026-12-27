"""Pair or unpair only the ADS-B 4.5 outbound monitor. Run via the Windows helper.

The helper prepends CONFIG (dict) and SENDER (bytes), or REMOVE = True, on
standard input. Never include credentials in command arguments or diagnostics.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import time


NAME = 'adsb-cloud-monitor45.service'
OWNER_UID = 0
UNIT = Path('/etc/systemd/system') / NAME
LINK = UNIT.parent / 'multi-user.target.wants' / NAME
ROOT = Path('/etc/adsb-cloud-monitor45')
RUN = Path('/run')
FILES = ('sender.py', 'receiver.json')
SANDBOX = (
    'DynamicUser=yes', 'NoNewPrivileges=yes', 'ProtectSystem=strict',
    'ProtectHome=yes', 'PrivateDevices=yes', 'PrivateTmp=yes', 'UMask=0077',
    'ProtectKernelTunables=yes', 'ProtectControlGroups=yes', 'ProtectKernelModules=yes',
    'RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6', 'RestrictNamespaces=yes',
    'RestrictSUIDSGID=yes', 'RestrictRealtime=yes', 'LockPersonality=yes',
    'SystemCallFilter=~listen accept accept4',
)


class Failure(Exception):
    """Only fixed messages, never input, command output or exception text."""


def require(ok, message='Conflicting or modified monitor files or service. Check the Pi.'):
    if not ok:
        raise Failure(message)


def credentials(folder):
    return [f'LoadCredential={name}:{folder / name}' for name in FILES]


def unit_bytes(revision):
    props = '\n'.join((*SANDBOX, *credentials(ROOT / revision)))
    return f"""# ADS-B Platform 4.5 managed revision {revision}
[Unit]
Description=ADS-B Platform private cloud heartbeat
After=network-online.target

[Service]
Type=exec
{props}
CapabilityBoundingSet=
ExecStart=/usr/bin/python3 -I %d/sender.py --config %d/receiver.json
Restart=on-failure
RestartSec=5s
TimeoutStopSec=12s

[Install]
WantedBy=multi-user.target
""".encode('ascii')


def command(args, timeout=25):
    return subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=timeout, check=True).stdout


def systemctl(*args):
    return command(['/usr/bin/systemctl', '--no-pager', '--no-ask-password', *args])


def check_once(folder):
    # Transient unit command lines may not expand %d. Resolve the directory inside
    # the disposable DynamicUser process. Both credentials are copied by PID 1.
    bootstrap = ("import os; d=os.environ['CREDENTIALS_DIRECTORY']; "
                 "os.execl('/usr/bin/python3','python3','-I',d+'/sender.py',"
                 "'--config',d+'/receiver.json','--once')")
    args = ['/usr/bin/systemd-run', '--quiet', '--wait', '--pipe', '--collect',
            '--property=RuntimeMaxSec=30s']
    args.extend('--property=' + p for p in (*SANDBOX, *credentials(folder)))
    result = command([*args, '/usr/bin/python3', '-I', '-c', bootstrap], timeout=40)
    require(b'PASS - Worker acknowledged the heartbeat.' in result.splitlines(),
            'Worker did not acknowledge the test heartbeat.')
    if b'Decoder data unavailable' in result:
        print('Heartbeat accepted. Optional readsb data is missing or stale.')


def private_write(path, data):
    with path.open('xb') as output:
        os.fchmod(output.fileno(), 0o600)
        output.write(data)
        output.flush()
        os.fsync(output.fileno())


def publish(data):
    # One rename switches both credential paths together. Existing processes
    # retain their private copies until systemd restarts this service.
    fd, name = tempfile.mkstemp(dir=UNIT.parent)
    path = Path(name)
    try:
        with os.fdopen(fd, 'wb') as output:
            output.write(data)
            os.fchmod(output.fileno(), 0o644)
            output.flush()
            os.fsync(output.fileno())
        os.replace(path, UNIT)
    finally:
        path.unlink(missing_ok=True)


def check_path(path, mode, directory=False):
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    require(kind(info.st_mode) and info.st_uid == OWNER_UID and
            stat.S_IMODE(info.st_mode) == mode and (directory or info.st_nlink == 1))


def manifest(files):
    return b''.join(hashlib.sha256(data).hexdigest().encode('ascii') + b'\n' for data in files)


def inspect_install():
    # Refuse masks, aliases, vendor units, overrides and partially managed files.
    for parent in (UNIT.parent, LINK.parent):
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == OWNER_UID
                and not info.st_mode & 0o022)
    fields = 'LoadState,ActiveState,FragmentPath,DropInPaths'
    info = dict(line.split('=', 1) for line in systemctl('show', '--all', '--property=' + fields,
                                                         NAME).decode().splitlines() if '=' in line)
    require(not info.get('DropInPaths') and info.get('ActiveState') in ('active', 'inactive', 'failed'))
    if not os.path.lexists(UNIT):
        require(info.get('LoadState') == 'not-found' and info.get('ActiveState') == 'inactive'
                and not os.path.lexists(ROOT) and not os.path.lexists(LINK))
        return None, False, False

    check_path(UNIT, 0o644)
    require(info.get('LoadState') == 'loaded' and info.get('FragmentPath') == str(UNIT))
    content = UNIT.read_bytes()
    match = re.match(rb'# ADS-B Platform 4\.5 managed revision ([0-9a-f]{16})\n', content)
    require(match)
    revision = match.group(1).decode('ascii')
    require(content == unit_bytes(revision))
    check_path(ROOT, 0o700, True)
    folder = ROOT / revision
    check_path(folder, 0o700, True)
    require(set(ROOT.iterdir()) == {folder} and
            {p.name for p in folder.iterdir()} == {*FILES, 'manifest'})
    for name in (*FILES, 'manifest'):
        check_path(folder / name, 0o600)
    require((folder / 'manifest').read_bytes() == manifest((folder / name).read_bytes() for name in FILES))
    enabled = os.path.lexists(LINK)
    if enabled:
        require(LINK.is_symlink() and os.readlink(LINK) == str(UNIT))
    return revision, enabled, info['ActiveState'] == 'active'


def discard(folder):
    for name in (*FILES, 'manifest'):
        (folder / name).unlink(missing_ok=True)
    folder.rmdir()


def apply_change(files):
    old, enabled, active = inspect_install()
    if files is None and not old:
        print('Monitor already absent.')
        return
    if files:
        with tempfile.TemporaryDirectory(dir=RUN) as tmp:
            for name, data in zip(FILES, files):
                private_write(Path(tmp) / name, data)
            try:
                check_once(Path(tmp))
            except (OSError, subprocess.SubprocessError):
                raise Failure('Test heartbeat failed. Check pairing, HTTPS connectivity and systemd support.')

    new = ROOT / secrets.token_hex(8)
    made_root = created = switched = linked = attempted = False
    try:
        if files:
            if not old:
                ROOT.mkdir(mode=0o700)
                made_root = True
            new.mkdir(mode=0o700)
            created = True
            for name, data in zip(FILES, files):
                private_write(new / name, data)
            private_write(new / 'manifest', manifest(files))
            publish(unit_bytes(new.name))
            switched = True
            if not enabled:
                LINK.symlink_to(UNIT)
                linked = True
            systemctl('daemon-reload')
            attempted = True
            systemctl('restart', NAME)
            time.sleep(1)
            systemctl('is-active', '--quiet', NAME)
        else:
            systemctl('stop', NAME)
            switched = True
            if enabled:
                LINK.unlink()
                linked = True
            UNIT.unlink()
            systemctl('daemon-reload')
    except BaseException:
        stop_failed = False
        try:
            if switched:
                if attempted and not active:
                    try:
                        systemctl('stop', NAME)
                    except (OSError, subprocess.SubprocessError):
                        # Even if PID 1 is unreachable, restore the original boot state.
                        stop_failed = True
                if linked:
                    if files:
                        LINK.unlink()
                    else:
                        LINK.symlink_to(UNIT)
                if old:
                    publish(unit_bytes(old))
                else:
                    UNIT.unlink()
            if created:
                discard(new)
            if made_root:
                ROOT.rmdir()
            if switched:
                systemctl('daemon-reload')
                if active and (attempted or files is None):
                    systemctl('restart', NAME)
            require(not stop_failed)
        except BaseException:
            raise Failure('Monitor change and recovery failed. Inspect adsb-cloud-monitor45.service on the Pi.')
        raise Failure('Monitor change failed. Previous configuration restored.')

    if old:
        discard(ROOT / old)
    if not files:
        ROOT.rmdir()
    print('Monitor installed and active.' if files else 'Monitor removed.')


def main():
    try:
        require(os.geteuid() == 0, 'Pairing requires non-interactive sudo permission on the Pi.')
        os.umask(0o077)
        files = None
        if globals().get('REMOVE') is not True:
            config, sender = globals().get('CONFIG'), globals().get('SENDER')
            require(isinstance(sender, bytes) and sender and isinstance(config, dict)
                    and config.get('aircraft_path') in (None, '/run/readsb/aircraft.json'),
                    'Use the Windows pairing helper with a valid configuration.')
            files = (sender, json.dumps(config, allow_nan=False).encode('ascii'))
        # Avoid a race between two helper invocations without leaving lock files.
        fd = os.open(UNIT.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            apply_change(files)
        finally:
            os.close(fd)
        return 0
    except Failure as error:
        print('ERROR -', error)
    except Exception:
        print('ERROR - Check the Pi filesystem, service state and systemd support.')
    return 1


if __name__ == '__main__':
    sys.exit(main())
