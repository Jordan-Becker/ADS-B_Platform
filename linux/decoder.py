"""Optional per-user readsb build, passive hardware checks and launch arguments."""
import math
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import tempfile

PINS = Path(__file__).resolve().parents[1] / 'image' / 'receiver' / 'pins.sh'
UPSTREAM = 'https://github.com/wiedehopf/readsb.git'
PACKAGES = ('ca-certificates', 'git', 'gcc', 'make', 'libc6-dev', 'libusb-1.0-0-dev',
            'librtlsdr-dev', 'libncurses-dev', 'zlib1g-dev', 'libzstd-dev', 'pkg-config')
USB = Path('/sys/bus/usb/devices')
NODES = Path('/dev/bus/usb')
PROC = Path('/proc')
RUN = Path('/run')
UNIT_DIRS = [Path(p) / 'systemd/system' for p in ('/etc', '/run', '/usr/lib', '/lib')]


def os_release():
    try:
        return platform.freedesktop_os_release()
    except (OSError, ValueError, AttributeError):
        return {}


def apt_supported():
    """Only offer our Debian package list on distributions we target for USB setup."""
    return (os_release().get('ID') in ('debian', 'ubuntu') and
            all(shutil.which(tool) for tool in ('apt-get', 'sudo')))


def preflight(binary):
    """Check the actual decoder and its loader before creating a timed session."""
    with binary.open('rb') as f:
        header = f.read(20)
    machine = {'x86_64': 62, 'aarch64': 183, 'arm64': 183}.get(platform.machine())
    if (len(header) != 20 or header[:6] != b'\x7fELF\x02\x01' or
            int.from_bytes(header[18:20], 'little') != machine):
        raise ValueError('Use the x86-64 or ARM64 test package matching this Linux system.')
    try:
        result = subprocess.run([str(binary), '--version'], capture_output=True, timeout=8,
                                stdin=subprocess.DEVNULL, env={**os.environ, 'LC_ALL': 'C'})
    except FileNotFoundError as exc:
        raise RuntimeError('The decoder needs a compatible 64-bit glibc loader. '
                           'Try Debian or Ubuntu, or build readsb locally.') from exc
    except PermissionError as exc:
        raise RuntimeError('The decoder cannot run here. Check execute permission '
                           'and use a Linux home directory that allows programs to run.') from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError('The decoder did not respond to its version check.') from exc
    if result.returncode:
        for marker, message in (
                (b'libzstd.so.1', 'Install the Zstandard runtime (libzstd.so.1).'),
                (b'libz.so.1', 'Install the zlib runtime (libz.so.1).'),
                (b'GLIBC_', 'Use a newer glibc distribution or build readsb locally.')):
            if marker in result.stderr:
                raise RuntimeError('Decoder startup failed. ' + message)
        raise RuntimeError('Decoder startup failed. Check the package architecture and runtime libraries.')


def _value(path):
    try:
        return path.read_text(encoding='ascii').strip()
    except (OSError, UnicodeError):
        return ''


def usb_devices():
    """Enumerate USB descriptors only. Never open the radio, EEPROM or serial number."""
    try:
        return [path for path in USB.iterdir()
                if _value(path / 'idVendor').lower() == '0bda'
                and _value(path / 'idProduct').lower() in ('2832', '2838')]
    except OSError:
        return None


def _driver(path):
    # librtlsdr claims interface zero. The parent device always has a generic USB driver.
    interface = path / (path.name + ':1.0')
    try:
        return (interface / 'driver').readlink().name
    except FileNotFoundError:
        return ''
    except OSError:
        return 'unknown'


def wsl_target():
    """Identify just one attached, unclaimed USB node. Never log device identifiers."""
    if 'wsl2' not in platform.release().lower():
        return None
    devices = usb_devices()
    if not devices or len(devices) != 1 or _driver(devices[0]):
        return None
    device = devices[0]
    bus, number = (_value(device / key) for key in ('busnum', 'devnum'))
    if not all(re.fullmatch('[1-9][0-9]{0,2}', n) for n in (bus, number)):
        return None
    try:
        info = (NODES / bus.zfill(3) / number.zfill(3)).lstat()
    except OSError:
        return None
    if (not stat.S_ISCHR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o600 != 0o600
            or os.major(info.st_rdev) != 189 or _value(device / 'dev') != f'189:{os.minor(info.st_rdev)}'):
        return None
    return [device.name, _value(device / 'idProduct'), bus, number, str(info.st_ino)]


def is_wsl():
    """Use the same WSL detection for setup, USB guidance and status reports."""
    release = platform.release().lower()
    return ('microsoft' in release or 'wsl' in release or
            bool(os.getenv('WSL_INTEROP') or os.getenv('WSL_DISTRO_NAME') or
                 os.getenv('ADSB_WIN_BROWSER')))


def _usb_status(hw):
    wsl = is_wsl()
    hw['usb_can_fix'] = hw['usb_ready'] = False
    if any(hw[k] for k in ('readsb_active', 'readsb_json', 'readsb_service',
                            'dump1090_active', 'dump1090_json')):
        return ('Another decoder or service was found. Leave it running. '
                'Select existing mode if local readsb is producing aircraft.json.')
    if not hw['rtl_count']:
        if wsl:
            return ('WSL 2 needs the Windows USB device attached through usbipd-win. '
                    'Reopen the Windows installer and choose the USB receiver.')
        if not hw['usb_visible']:
            return 'USB devices are unavailable in this Linux environment. Check USB passthrough.'
        return 'Connect one RTL-SDR with USB ID 0bda:2832 or 0bda:2838, then run doctor.'
    if hw['rtl_count'] > 1:
        return 'More than one supported stick was detected. Leave only the intended receiver connected.'
    if hw['rtl_bound'] > hw['rtl_dvb']:
        return 'Another application or driver has claimed the radio. Check which program owns it first.'
    if not hw['rtl_accessible'] or hw['rtl_dvb']:
        issues = []
        if not hw['rtl_accessible']:
            issues.append('The Linux account lacks read and write access or the USB node is missing.')
        if hw['rtl_dvb']:
            issues.append('The DVB television driver has claimed this receiver.')
        if wsl:
            if not hw['rtl_bound'] and wsl_target() and os.access('/usr/bin/sudo', os.X_OK):
                hw['usb_can_fix'] = hw['usb_temporary'] = True
                issues.append('You can grant this account access until the stick disconnects.')
            else:
                issues.append('Check the USB attachment in Windows. If a driver owns the stick, '
                              'resolve the conflict before retrying or use native Linux.')
        elif os_release().get('ID') in ('debian', 'ubuntu'):
            hw['usb_can_fix'] = True
            issues.append('Use usb on to review a port-specific udev rule, then reconnect the stick.')
        else:
            issues.append('Check local udev permissions and driver policy for this stick.')
        return ' '.join(issues)
    hw['usb_ready'] = True
    return 'One accessible RTL-SDR detected. Confirm actual reception in live mode.'


def probe():
    """No serials, locations, account names, process arguments or radio data."""
    devices = usb_devices()
    accessible = bound = dvb = 0
    for path in devices or ():
        driver = _driver(path)
        bound += bool(driver)
        dvb += driver == 'dvb_usb_rtl28xxu'
        bus, dev = (_value(path / key) for key in ('busnum', 'devnum'))
        if bus.isdecimal() and dev.isdecimal():
            node = NODES / bus.zfill(3) / dev.zfill(3)
            accessible += os.access(node, os.R_OK | os.W_OK)
    try:
        names = {_value(p / 'comm') for p in PROC.iterdir() if p.name.isdecimal()}
    except OSError:
        names = set()
    hw = {
        'machine': platform.machine(),
        'usb_visible': devices is not None,
        'rtl_count': len(devices or ()),
        'rtl_accessible': accessible,
        'rtl_bound': bound,
        'rtl_dvb': dvb,
        'readsb_installed': bool(shutil.which('readsb')),
        'readsb_service': any((p / 'readsb.service').is_file() for p in UNIT_DIRS),
        'readsb_active': 'readsb' in names,
        'readsb_json': (RUN / 'readsb/aircraft.json').is_file(),
        'dump1090_active': any(name.startswith('dump1090') for name in names),
        'dump1090_json': any((RUN / name / 'aircraft.json').is_file()
                             for name in ('dump1090', 'dump1090-fa', 'dump1090-mutability')),
    }
    hw['usb_advice'] = _usb_status(hw)
    return hw


def build_decoder(prefix: Path, install_deps: bool = False) -> Path:
    """Install only the pinned executable into the private Beta 4 directory."""
    if os.geteuid() == 0:
        raise RuntimeError('Run as a normal user. Only the optional apt step uses sudo.')
    if platform.system() != 'Linux' or platform.machine() not in ('x86_64', 'aarch64', 'arm64'):
        raise RuntimeError('This decoder build targets Linux x86-64 and ARM64.')
    pin = re.findall(r'^readsb_commit=([0-9a-f]{40})$', PINS.read_text('ascii'), re.M)
    if len(pin) != 1:
        raise ValueError('Missing or ambiguous readsb source revision.')
    if install_deps:
        if not apt_supported():
            raise RuntimeError('This dependency installer needs Debian or Ubuntu with sudo and apt-get.')
        subprocess.run(['sudo', 'apt-get', 'update'], check=True)
        subprocess.run(['sudo', 'apt-get', 'install', '--no-install-recommends', '-y',
                        *PACKAGES], check=True)
    missing = [tool for tool in ('git', 'make', 'gcc', 'pkg-config') if not shutil.which(tool)]
    if missing:
        raise RuntimeError('Missing build tools: ' + ', '.join(missing))
    target = Path(prefix).resolve() / 'bin' / 'readsb'
    if target.parent.is_symlink() or target.is_symlink():
        raise ValueError('Refusing a linked decoder installation path.')
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Keep temporary output on the same filesystem for atomic upgrades.
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='.build-') as tmp:
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env['GIT_TERMINAL_PROMPT'] = '0'

        def run(*args, **kw):
            return subprocess.run(args, cwd=tmp, env=env, check=True, **kw)

        run('git', 'init', '--quiet')
        run('git', '-c', 'fetch.fsckObjects=true', 'fetch', '--no-tags', '--depth=1', UPSTREAM, pin[0])
        actual = run('git', 'rev-parse', 'FETCH_HEAD', stdout=subprocess.PIPE, text=True).stdout.strip()
        if actual != pin[0]:
            raise RuntimeError('The readsb checkout did not match the pinned revision.')
        run('git', 'checkout', '--quiet', '--detach', pin[0])
        run('make', '-j2', 'RTLSDR=yes', 'readsb')
        built = Path(tmp) / 'readsb'
        built.chmod(0o700)
        run(str(built), '--version', timeout=10)
        built.replace(target)
    return target


def live_command(binary: Path, station: dict, output: Path, state: Path,
                 port: int, *, net_only: bool = False) -> list[str]:
    """Return argv only. The supervisor manages the private directories and process."""
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError('Choose a nonprivileged Beast port between 1024 and 65535.')
    coords = []
    for key, limit in (('lat', 90), ('lon', 180)):
        value = station.get(key)
        if type(value) not in (int, float) or not (-limit <= value <= limit and math.isfinite(value)):
            raise ValueError('Invalid station ' + key)
        coords.append(f'--{key}={value:.8f}')
    device = (['--net-only'] if net_only else
              ['--device-type', 'rtlsdr', '--device', '0', '--gain', 'auto', '--ppm', '0'])
    # readsb 3.16.21 uses "0" for a disabled listener. Other optional ports default off.
    return [
        str(binary), *device, *coords, '--max-range', '450',
        '--write-json', str(output), '--write-json-every', '1', '--json-location-accuracy', '2',
        '--write-state', str(state), '--write-state-every', '3600', '--range-outline-hours', '876000',
        '--net', '--net-bind-address', '127.0.0.1', '--net-bo-port', str(port),
        '--net-bi-port', '0', '--net-ri-port', '0', '--net-ro-port', '0', '--net-sbs-port', '0',
        '--quiet',
    ]
