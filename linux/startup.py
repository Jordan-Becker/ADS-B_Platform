"""Optional per-user Linux service and a temporary systemd restart check."""
from contextlib import suppress
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import time


HEADER = '# ADS-B Platform Beta 4\n'
NAME = 'adsb-platform-beta4.service'


def _run(argv, timeout=10):
    env = os.environ.copy()
    # Some WSL shells start before the usual login environment is populated.
    runtime = Path('/run/user') / str(os.getuid())
    if not env.get('XDG_RUNTIME_DIR') and (runtime / 'systemd/private').is_socket():
        env['XDG_RUNTIME_DIR'] = str(runtime)
    return subprocess.run(argv, env=env, check=True, text=True, timeout=timeout,
                          stdin=subprocess.DEVNULL, capture_output=True).stdout.strip()


def _ctl(*args, timeout=10):
    return _run(['systemctl', '--user', '--no-ask-password', '--no-pager', *args], timeout)


def available():
    """A systemd PID 1 alone does not imply a working user manager."""
    if os.geteuid() == 0 or not shutil.which('systemctl'):
        return False
    try:
        return bool(_ctl('show', '--property=Version', '--value', timeout=3))
    except (OSError, subprocess.SubprocessError):
        return False


def _linger_state():
    return _run(['loginctl', 'show-user', str(os.getuid()), '--property=Linger', '--value'],
                timeout=3)


def boot_available():
    """Only offer boot when loginctl can report this account's setting.

    Never enable lingering during detection. The OS can still deny the change
    after confirmation, so before_login also verifies the result.
    """
    try:
        return _linger_state() in ('yes', 'no')
    except (OSError, subprocess.SubprocessError):
        return False


def _unit(mode):
    if mode not in ('live', 'existing'):
        raise ValueError('Automatic startup requires live or existing receiver mode.')
    # Missing radio or local decoder at login is recoverable. Retry slowly even
    # if the device is not connected until several minutes after login.
    return HEADER + f"""[Unit]
Description=ADS-B Platform Linux receiver
StartLimitIntervalSec=0

[Service]
Type=exec
ExecStart="%h/.local/share/adsb-platform-beta4/current/linux/adsb-beta4" {mode}
Restart=on-failure
RestartSec=15s
KillMode=mixed
TimeoutStopSec=60s
UMask=0077
NoNewPrivileges=yes

[Install]
WantedBy=default.target
"""


def _write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False) as fp:
        tmp = Path(fp.name)
        try:
            fp.write(content)
            fp.flush()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def _check_loaded(path):
    actual = _ctl('show', '--property=FragmentPath', '--value', path.name)
    if not actual or Path(actual).resolve() != path.resolve():
        raise RuntimeError('The user manager selected a different service. Leaving it alone.')


def configure(receiver_module, enable, mode='live'):
    """Change only the marked service installed by this user."""
    path = receiver_module.UNIT
    if path.name != NAME or path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError('Unexpected user service path. Leaving it alone.')
    old = path.read_text() if path.exists() else None
    if old is not None and not old.startswith(HEADER):
        raise ValueError('Existing service is not managed by Beta 4.')
    if not enable and old is None:
        return
    if enable:
        content = _unit(mode)
        binary = receiver_module.BASE / 'current/linux/adsb-beta4'
        decoder = receiver_module.BASE / 'bin/readsb'
        if not binary.is_file() or not os.access(binary, os.X_OK):
            raise ValueError('Install the program before enabling automatic startup.')
        if not receiver_module.SITE.is_file():
            raise ValueError('Complete station setup before enabling automatic startup.')
        if mode == 'live' and (not decoder.is_file() or not os.access(decoder, os.X_OK)):
            raise ValueError('Build the native decoder before enabling live startup.')
    if not available():
        raise RuntimeError('No systemd user manager. Start the receiver in the terminal instead.')
    if not enable:
        _check_loaded(path)
        _ctl('disable', '--now', path.name, timeout=75)
        path.unlink()
        _ctl('daemon-reload')
        print('Receiver login startup disabled.')
        return

    if old is not None and not any(line.startswith('ExecStart=') and line.endswith(' ' + mode)
                                   for line in old.splitlines()):
        raise ValueError('Use autostart off before changing the receiver startup mode.')
    _write(path, content)
    selected = False
    try:
        _ctl('daemon-reload')
        _check_loaded(path)
        selected = True
        _ctl('enable', '--now', path.name, timeout=25)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        if old is None:
            if selected:
                with suppress(OSError, subprocess.SubprocessError):
                    _ctl('disable', '--now', path.name, timeout=75)
            path.unlink(missing_ok=True)
        else:
            _write(path, old)
        with suppress(OSError, subprocess.SubprocessError):
            _ctl('daemon-reload')
        raise
    print('Receiver enabled for Linux user sessions. Failed starts retry after 15 seconds.')


# The first invocation exits unsuccessfully. Only the manager's replacement
# process can create the second marker. Neither invocation touches receiver data.
_WORKER = """from pathlib import Path
import sys
marker = Path(sys.argv[1])
try:
    marker.touch(exist_ok=False)
except FileExistsError:
    marker.with_suffix('.ok').touch(exist_ok=False)
else:
    sys.exit(9)
"""


def probe():
    """Use a single random transient unit. Never install or enable it."""
    if not available():
        return {'status': 'skipped', 'reason': 'No accessible systemd user manager.'}
    if not shutil.which('systemd-run'):
        return {'status': 'skipped', 'reason': 'The systemd-run command is unavailable.'}
    unit = 'adsb-beta4-check-' + secrets.token_hex(12) + '.service'
    try:
        with tempfile.TemporaryDirectory(prefix='adsb-recovery-') as root:
            marker = Path(root) / 'first'
            # --collect and the finite retry budget also cover an interrupted
            # parent. Never stop any unit whose creation was not acknowledged.
            _run(['systemd-run', '--user', '--no-ask-password', '--quiet', '--collect',
                  '--unit=' + unit, '--service-type=exec',
                  '-p', 'Restart=on-failure', '-p', 'RestartSec=300ms',
                  '-p', 'StartLimitIntervalSec=45s', '-p', 'StartLimitBurst=2',
                  '-p', 'RuntimeMaxSec=4s', '-p', 'TimeoutStopSec=2s',
                  '-p', 'NoNewPrivileges=yes', '-p', 'UMask=0077',
                  sys.executable, '-I', '-S', '-B', '-c', _WORKER, str(marker)], timeout=5)
            try:
                deadline = time.monotonic() + 6
                while time.monotonic() < deadline:
                    if marker.is_file() and marker.with_suffix('.ok').is_file():
                        return {'status': 'passed', 'reason': 'The transient user service restarted.',
                                'restarts': 1}
                    time.sleep(.1)
                return {'status': 'failed', 'reason': 'No restart observed before the deadline.'}
            finally:
                if not marker.with_suffix('.ok').is_file():
                    with suppress(OSError, subprocess.SubprocessError):
                        _ctl('stop', unit, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return {'status': 'failed', 'reason': 'Could not run the transient restart check.'}


def before_login():
    """Only after BOOT and APPLY. Linger affects every user service on the account."""
    try:
        if _linger_state() != 'yes':
            _run(['loginctl', '--no-ask-password', 'enable-linger', str(os.getuid())])
            if _linger_state() != 'yes':
                raise RuntimeError('Could not confirm user lingering.')
    except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
        raise RuntimeError('Login startup is enabled. Your Linux session could not enable or verify '
                           'startup before login. An administrator can enable lingering for this account.') from exc
    print('Boot startup enabled for this Linux user. The account can now run user services before login.')
    print('To reverse that account setting later, use loginctl disable-linger if no other service needs it.')
