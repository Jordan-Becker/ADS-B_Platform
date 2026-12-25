"""Install an isolated, unprivileged user service on a fresh Ubuntu VM."""
import os
from pathlib import Path
import pwd
import subprocess
import tempfile
import time

from app import BASE, check, private

UNIT = 'adsb-cloud-45.service'
MARK = '# ADS-B Platform cloud 4.5'
UNIT_TEXT = MARK + """
[Unit]
Description=ADS-B Platform private receiver monitor
After=network.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 -I -B -u %h/.local/share/adsb-cloud-45/app.pyz serve
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
UMask=0077

[Install]
WantedBy=default.target
"""


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        os.replace(tmp.name,path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def run(*cmd):
    result = subprocess.run(cmd,stdin=subprocess.DEVNULL,timeout=45)
    if result.returncode:
        raise RuntimeError('Could not run ' + ' '.join(cmd))


def user(*args):
    run('systemctl','--user',*args)


def ready():
    for _ in range(24):
        try:
            check()
            return
        except (RuntimeError,OSError,ValueError):
            time.sleep(.5)
    raise RuntimeError('Check systemctl --user status '+UNIT)


def linger(account):
    result = subprocess.run(['loginctl','show-user',account,'--property=Linger','--value'],
                            stdout=subprocess.PIPE,text=True,timeout=10)
    if result.returncode or result.stdout.strip() not in ('yes','no'):
        raise RuntimeError('The Ubuntu user manager is not ready. Wait for first boot, then retry.')
    return result.stdout.strip()=='yes'


def install(archive):
    account=pwd.getpwuid(os.geteuid()).pw_name
    if account!='ubuntu' or Path.home()!=Path('/home/ubuntu'):
        raise ValueError('Use the ubuntu account on your new Ubuntu cloud VM.')
    deploy(archive, account)


def deploy(archive, account):
    private(BASE)
    unit = Path.home()/'.config/systemd/user'/UNIT
    unit.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    target=BASE/'app.pyz'
    if unit.is_symlink() or target.is_symlink():
        raise ValueError('An unexpected link exists. Nothing replaced.')
    oldunit = unit.read_bytes() if unit.exists() else None
    if oldunit is not None and not oldunit.startswith(MARK.encode()):
        raise ValueError('Another service is using this unit name.')
    oldapp = target.read_bytes() if target.exists() else None
    if (oldunit is None) != (oldapp is None):
        raise ValueError('Existing files are incomplete. Review the previous installation.')
    previous = linger(account)
    user('is-active','default.target')
    if not previous:
        run('sudo','-n','loginctl','enable-linger',account)
    try:
        atomic(target,archive.read_bytes())
        atomic(unit,UNIT_TEXT.encode())
        user('daemon-reload')
        user('enable',UNIT)
        user('restart',UNIT)
        ready()
        user('is-active',UNIT)
        user('is-enabled',UNIT)
        if not linger(account):
            raise RuntimeError('Startup after logout was not enabled.')
    except (OSError,RuntimeError,subprocess.SubprocessError,KeyboardInterrupt):
        print('Start failed. Restoring program files. Keeping history.')
        if oldapp is None:
            subprocess.run(['systemctl','--user','disable','--now',UNIT],timeout=30)
            unit.unlink(missing_ok=True)
            target.unlink(missing_ok=True)
        else:
            atomic(target,oldapp)
            atomic(unit,oldunit)
        user('daemon-reload')
        if oldapp is not None:
            user('restart',UNIT)
        if not previous:
            run('sudo','-n','loginctl','disable-linger',account)
        raise
    print('PASS - Beta 4.5 cloud monitor installed. Running and enabled at boot.')
    print('Private dashboard only. No receiver paired by this installer.')
