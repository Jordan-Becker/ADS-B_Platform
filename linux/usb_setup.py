"""Opt-in port-specific USB permissions. No service stops, module changes or USB writes."""
import os
from pathlib import Path
import re
import subprocess
import decoder

RULE = Path('/etc/udev/rules.d/72-adsb-platform-rtl.rules')
SUDO = '/usr/bin/sudo'
UDEV = '/usr/bin/udevadm'
CONTROL = Path('/run/udev/control')
PORT = r'[0-9]{1,3}-[0-9]{1,3}(?:\.[0-9]{1,3}){0,6}'

# The WSL kernel discards this device node on detach. Recheck the exact
# attachment after the sudo prompt and pin its inode without opening the radio.
_WSL_HELPER = r'''
import os, re, stat, sys
from pathlib import Path
uid = os.environ['SUDO_UID']
port, product, bus, number, inode = sys.argv[1:]
if ('wsl2' not in os.uname().release.lower() or not re.fullmatch('[1-9][0-9]{0,9}', uid)
        or not re.fullmatch(r'[0-9]{1,3}-[0-9]{1,3}(?:\.[0-9]{1,3}){0,6}', port)
        or product not in ('2832', '2838')
        or not all(re.fullmatch('[1-9][0-9]{0,2}', n) for n in (bus, number))):
    sys.exit('Expected a supported WSL 2 receiver and a regular Linux account.')
directory = os.open('/dev', os.O_PATH | os.O_NOFOLLOW | os.O_DIRECTORY)
for name in ('bus', 'usb', bus.zfill(3)):
    directory = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=directory)
fd = os.open(number.zfill(3), os.O_PATH | os.O_NOFOLLOW, dir_fd=directory)
info = os.fstat(fd)
if (not stat.S_ISCHR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o600 != 0o600
        or str(info.st_ino) != inode or os.major(info.st_rdev) != 189):
    sys.exit('USB node changed. Check the receiver again.')
root = Path('/sys/bus/usb/devices')
device = root / port
def value(path):
    try:
        return path.read_text('ascii').strip()
    except OSError:
        return ''
sticks = [p for p in root.iterdir() if value(p/'idVendor') == '0bda'
          and value(p/'idProduct') in ('2832', '2838')]
if (sticks != [device] or value(device/'idProduct') != product
        or value(device/'busnum') != bus or value(device/'devnum') != number
        or value(device/'dev') != f'189:{os.minor(info.st_rdev)}'
        or os.path.lexists(device/(port + ':1.0')/'driver')):
    sys.exit('The receiver changed or is busy. Check it again.')
os.chown(f'/proc/self/fd/{fd}', int(uid), -1)
'''

# The elevated process is a fixed, isolated command. It loads no files from the
# installation, receives no rule text, and validates all fields independently.
_HELPER = r'''
import os, re, sys, stat, tempfile
from pathlib import Path
path = Path('/etc/udev/rules.d/72-adsb-platform-rtl.rules')
uid = os.environ['SUDO_UID']
if not re.fullmatch('[1-9][0-9]{0,9}', uid):
    sys.exit('A regular user must request setup.')
port_pattern = r'[0-9]{1,3}-[0-9]{1,3}(?:\.[0-9]{1,3}){0,6}'
def rule(port, product):
    if not re.fullmatch(port_pattern, port) or product not in ('2832', '2838'):
        sys.exit('Invalid USB port or product.')
    return (
        f'# ADS-B Platform RTL v1 {uid} {port} {product}\n'
        f'SUBSYSTEM=="usb", ENV{{DEVTYPE}}=="usb_device", KERNEL=="{port}", '
        f'ATTR{{idVendor}}=="0bda", ATTR{{idProduct}}=="{product}", '
        f'TAG-="uaccess", OWNER:="{uid}", MODE:="0600"\n'
        f'ACTION=="bind", SUBSYSTEM=="usb", ENV{{DEVTYPE}}=="usb_interface", '
        f'KERNEL=="{port}:1.0", DRIVER=="dvb_usb_rtl28xxu", '
        f'ATTRS{{idVendor}}=="0bda", ATTRS{{idProduct}}=="{product}", ATTR{{driver/unbind}}="%k"\n'
    ).encode('ascii')

if sys.argv[1] == 'on':
    port, product = sys.argv[2:]
    content = rule(port, product)
    device = Path('/sys/bus/usb/devices') / port
    if ((device / 'idVendor').read_text().strip() != '0bda' or
            (device / 'idProduct').read_text().strip() != product):
        sys.exit('Device changed. Run doctor again.')
    # Link only after the complete file is ready. Never overwrite a rule or follow a symlink.
    with tempfile.NamedTemporaryFile(dir=path.parent) as tmp:
        tmp.write(content)
        tmp.flush()
        os.fchmod(tmp.fileno(), 0o644)
        os.link(tmp.name, path)
elif sys.argv[1] == 'off':
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_size > 2048:
        sys.exit('Refusing to remove an unfamiliar rule.')
    data = path.read_bytes()
    match = re.match(r'# ADS-B Platform RTL v1 [0-9]+ (\S+) (\S+)\n', data.decode('ascii'))
    if not match or data != rule(*match.groups()):
        sys.exit('This rule was edited or belongs to another account. Leaving it alone.')
    path.unlink()
else:
    sys.exit('Unrecognized action.')
'''

def _target():
    devices = decoder.usb_devices()
    if not devices or len(devices) != 1:
        raise ValueError('The number of devices changed. Run doctor again.')
    port = devices[0].name
    product = decoder._value(devices[0] / 'idProduct')
    if not re.fullmatch(PORT, port) or product not in ('2832', '2838'):
        raise ValueError('Cannot identify a single supported USB port.')
    return [port, product]


def _sudo(*args):
    # Do not include the script or any user-specific details in error reports.
    if subprocess.run([SUDO, '--', *args], cwd='/').returncode:
        raise RuntimeError('USB setup failed. Review the diagnostic above and check usb status.')


def _temporary_access():
    target = decoder.wsl_target()
    if not target or os.geteuid() == 0:
        raise ValueError('Check the attached RTL-SDR as a regular WSL user.')
    print('Use sudo to make your Linux account the owner of this one RTL-SDR device node.')
    print('Disconnecting the stick resets this permission. No permanent USB rule will be added.')
    try:
        if input('Type USB to confirm, or press Enter to cancel. ').strip() != 'USB':
            return False
    except (EOFError, KeyboardInterrupt):
        return False
    if not decoder.probe().get('usb_temporary') or decoder.wsl_target() != target:
        raise ValueError('The USB device or decoder state changed. Check the receiver again.')
    _sudo('/usr/bin/python3', '-I', '-S', '-B', '-c', _WSL_HELPER, *target)
    hw = decoder.probe()
    print(hw['usb_advice'])
    return hw['usb_ready']


def run(action='status'):
    if action not in ('status', 'on', 'off'):
        raise ValueError('Use usb status, usb on or usb off.')
    hw = decoder.probe()
    print(hw['usb_advice'])
    if action == 'on' and hw.get('usb_temporary'):
        return _temporary_access()
    if RULE.is_symlink():
        raise ValueError('A linked USB rule already exists. Leaving it alone.')
    present = RULE.exists()
    print(f'{RULE} ' + ('exists.' if present else 'is absent.'))
    if action == 'status':
        return hw['usb_ready']
    if action == 'on' and not hw['usb_can_fix']:
        print('No automatic change is available or needed.')
        return False
    if action == 'on' and present:
        print('Reconnect the stick to its original port. To move it, first run usb off.')
        return False
    if action == 'off' and not present:
        return True
    if (os.geteuid() == 0 or decoder.os_release().get('ID') not in ('debian', 'ubuntu')
            or not all(os.access(p, os.X_OK) for p in (SUDO, UDEV, '/usr/bin/python3'))
            or not CONTROL.exists()):
        raise ValueError('Use a regular account on Debian or Ubuntu with sudo and a running udev service.')

    target = _target() if action == 'on' else []
    if target:
        print(f'Use sudo to reserve USB port {target[0]} for this account when ID 0bda:{target[1]} is attached.')
        print('A matching stick on this port will release its DVB television driver on reconnect or boot.')
        print('Other ports stay unchanged. Use usb off and reconnect to undo this before removing the app.')
    else:
        print('Use sudo to remove only the unchanged rule for this account. Reconnect to restore normal handling.')
    token = 'USB' if target else 'REMOVE'
    try:
        if input(f'Type {token} to confirm, or press Enter to cancel. ').strip() != token:
            return False
    except (EOFError, KeyboardInterrupt):
        return False
    if target and (not decoder.probe()['usb_can_fix'] or _target() != target):
        raise ValueError('The USB device or decoder state changed. Run doctor again.')
    _sudo('/usr/bin/python3', '-I', '-S', '-B', '-c', _HELPER, action, *target)
    try:
        _sudo(UDEV, 'control', '--reload-rules')
    except RuntimeError as exc:
        raise RuntimeError('Rule changed on disk but reload failed. Reboot and run doctor.') from exc
    print('Rule updated. Unplug and reconnect the stick in the same port, then check USB access again.')
    return True
