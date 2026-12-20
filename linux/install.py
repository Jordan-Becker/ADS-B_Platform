#!/usr/bin/env python3
"""Install ADS-B Platform under the current Linux account and run one command."""
import base64
import hashlib
import io
import os
from pathlib import Path
import sys
import tempfile
import zipfile

PAYLOAD = None
DIGEST = None


def bundle():
    if PAYLOAD is None:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from package import bundle as from_source
        return from_source()
    data = base64.b64decode(PAYLOAD, validate=True)
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError('Incomplete download. Get a new copy.')
    return data


def switch(base, name, target):
    link = base / name
    if link.exists() and not link.is_symlink():
        raise ValueError(f'Unexpected file at {link}. Leaving it alone.')
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        new = Path(tmp) / name
        new.symlink_to(target)
        os.replace(new, link)


def run(args):
    if sys.platform != 'linux' or sys.version_info < (3, 10):
        raise ValueError('Use Linux with Python 3.10 or newer.')
    if os.geteuid() == 0:
        raise ValueError('Use your regular Linux account without sudo.')
    try:
        import zlib
    except ImportError as exc:
        raise RuntimeError('Install Python 3 with zlib support.') from exc
    os.umask(0o077)
    data = bundle()
    version = hashlib.sha256(data).hexdigest()
    with tempfile.TemporaryDirectory(prefix='adsb-install-') as work:
        source = Path(work) / 'src'
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if any(Path(p).is_absolute() or '..' in Path(p).parts for p in archive.namelist()):
                raise ValueError('Invalid archive path.')
            archive.extractall(source)
        sys.path.insert(0, str(source / 'linux'))
        import receiver
        receiver.home()
        if args and args[0] in ('quick','soak','demo','live','existing'):
            receiver.check_runtime()
        base = receiver.BASE
        action = args[0] if args else 'wizard'
        if action == 'wizard' and receiver.show_running():
            return
        if action in ('status', 'stop', 'doctor', 'remove', 'sharing', 'autostart', '-h', '--help'):
            sys.argv = ['adsb-beta4', *args]
            receiver.main()
            return
        with receiver.locked():
            releases = base / 'releases'
            if releases.is_symlink():
                raise ValueError('Refusing linked release directory.')
            releases.mkdir(exist_ok=True)
            dest = releases / version
            current = base / 'current'
            if dest.is_symlink():
                raise ValueError('Refusing a linked release.')
            if not dest.exists():
                import shutil
                receiver.build.stage(receiver.DEMO, Path(work) / 'check')
                with tempfile.TemporaryDirectory(dir=releases) as tmp:
                    stage = Path(tmp) / 'release'
                    shutil.copytree(source, stage, ignore=shutil.ignore_patterns('__pycache__'))
                    (stage / 'linux/adsb-beta4').chmod(0o700)
                    if (stage / 'linux/offline/readsb').exists():
                        (stage / 'linux/offline/readsb').chmod(0o700)
                    stage.rename(dest)
            if current.is_symlink() and current.resolve() != dest:
                switch(base, 'previous', current.readlink())
            switch(base, 'current', dest.relative_to(base))
            if action == 'install':
                print('Installed', receiver.VERSION, 'at', current / 'linux/adsb-beta4')
                return
    os.execv(sys.executable, [*receiver.PY, str(dest / 'linux/receiver.py'), *args])


if __name__ == '__main__':
    try:
        run(sys.argv[1:])
    except (ValueError, RuntimeError, OSError, ImportError, zipfile.BadZipFile, EOFError) as exc:
        sys.exit('Beta 4: ' + str(exc))
