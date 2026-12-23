"""One-time provisioning on a clean ADS-B Platform test image."""
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shutil
import stat
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
import build
from linux.feeders import GUIDES, PLAN
from image.relay_identity import valid_username

def write(path, data, mode=0o600, owner=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data.encode('ascii'))
        os.fchmod(f.fileno(), mode)
        if owner:
            os.fchown(f.fileno(), *owner)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)

def small_file(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Expected a regular file")
        data = f.read(4097)
        if len(data) > 4096:
            raise ValueError("Unexpected file length")
        return data.decode('ascii')

def prepare(root, owner):
    state = root/'var/lib/adsb-setup'
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    if state.is_symlink():
        raise ValueError("Invalid setup directory")
    os.chown(state, *owner)
    state.chmod(0o700)
    code = state/'code'
    boot = root/'boot/firmware/adsb-code.txt'
    if code.exists():
        value = small_file(code).strip()
    else:
        value = small_file(boot).strip() if boot.exists() else secrets.token_hex(8).upper()
    if not re.fullmatch(r'[0-9A-F]{16}', value):
        raise ValueError("Invalid setup code. Remove adsb-code.txt and reboot to generate one.")
    write(code, value+'\n', owner=owner)
    os.sync()
    boot.unlink(missing_ok=True)
    write(root/'run/issue.d/90-adsb.issue',
          '\nADS-B Platform  |  http://\\n.local:8080/  |  Setup code  '+value+'\n\n', 0o644)

def deploy(src, dest):
    # Same filesystem, including when retrying an interrupted first boot.
    backup = dest.with_suffix('.previous')
    if backup.exists():
        shutil.rmtree(backup)
    if dest.exists():
        dest.rename(backup)
    src.rename(dest)
    if backup.exists():
        shutil.rmtree(backup)

def apply(root):
    state = root/'var/lib/adsb-setup'
    settings = json.loads(small_file(state/'station.json'))
    if not isinstance(settings, dict):
        raise ValueError("Unexpected settings")
    share = settings.pop('share', False)
    username = settings.pop('username', None) if share is True else None
    if share is True and not valid_username(username):
        raise ValueError("Missing or invalid Community Sharing username")
    providers = settings.pop('providers', [])
    if (not isinstance(providers, list) or
            not all(isinstance(key, str) and key in GUIDES for key in providers) or
            len(providers) != len(set(providers))):
        raise ValueError("Invalid provider selection")
    if type(share) is not bool or set(settings) != {'lat','lon','agl_ft','elev_ft','tz'}:
        raise ValueError("Unexpected settings")
    site, _, _ = build.validate(settings)
    opt = root/'opt'
    (opt/'adsb-platform').mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=opt) as work:
        stage = Path(work)/'new'
        main = build.stage(site, stage)
        links = json.loads((stage/'runtime-links.json').read_text())
        links['spotter-data'] = '/run/adsb-spotter'
        for name, target in links.items():
            (main/'web'/name).symlink_to(target)
        deploy(stage/'opt/adsb-platform-replay', opt/'adsb-platform-replay')
        deploy(main, opt/'adsb-platform/current')
    conf = root/'etc/adsb-platform'
    write(conf/'readsb.env', 'LAT={lat:.8f}\nLON={lon:.8f}\n'.format(**site))
    write(conf/'station.json', json.dumps(site)+'\n')
    # This plan is readable by the user's CLI. Only allowlisted client IDs go here.
    if providers:
        write(conf/PLAN, json.dumps({'version': 1, 'providers': providers})+'\n', 0o644)
    else:
        (conf/PLAN).unlink(missing_ok=True)
    if share:
        # systemd passes only this setting to the sender via LoadCredential.
        write(conf/'share-enabled', username+'\n')
    else:
        (conf/'share-enabled').unlink(missing_ok=True)
    os.sync()
    write(conf/'configured', '1\n', 0o644)
    os.sync()
    for p in [state/'code', state/'station.json', root/'run/issue.d/90-adsb.issue']:
        p.unlink(missing_ok=True)

if __name__ == '__main__':
    os.umask(0o022)
    if Path('/etc/adsb-platform/configured').exists():
        raise SystemExit('Station is already configured.')
    if sys.argv[1:] == ['prepare']:
        account = pwd.getpwnam('adsb-setup')
        prepare(Path('/'), (account.pw_uid, account.pw_gid))
    elif sys.argv[1:] == ['apply']:
        apply(Path('/'))
    else:
        raise SystemExit('Use prepare or apply.')
