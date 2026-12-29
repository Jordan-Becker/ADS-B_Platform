#!/usr/bin/env python3
"""Install ADS-B Platform under the current Linux account and run one command."""
import base64
import hashlib
import io
import os
from pathlib import Path
import sys
import subprocess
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
    if args and args[0] == 'preview':
        if args != ['preview']:
            raise ValueError('Use preview without additional arguments.')
        # Set HOME before importing any receiver module. Keep this parent alive
        # to clean the disposable installation, including after a failed test.
        with tempfile.TemporaryDirectory(prefix='adsb-45-preview-') as home:
            os.environ['HOME'] = home
            print('Isolated Beta 4.5 preview. Temporary receiver and offline updates only.', flush=True)
            return install(['quick','--batch','--preview'])
    return install(args)


def install(args):
    data = bundle()
    version = hashlib.sha256(data).hexdigest()
    with tempfile.TemporaryDirectory(prefix='adsb-install-') as work:
        source = Path(work) / 'src'
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            if any(Path(p).is_absolute() or '..' in Path(p).parts for p in names):
                raise ValueError('Invalid archive path.')
            archive.extractall(source)
        sys.path.insert(0, str(source / 'linux'))
        import receiver
        import updater
        receiver.home()
        if args and args[0] in ('quick','soak','demo','live','existing'):
            receiver.check_runtime()
        base = receiver.BASE
        action = args[0] if args else 'wizard'
        if action == 'wizard' and receiver.show_running():
            return
        if action in ('status', 'stop', 'doctor', 'remove', 'sharing', 'autostart', 'update', 'listing', '-h', '--help'):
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
            if current.is_symlink():
                active = updater._link(base, 'current')
                installed = updater.version(active)
                # Setup names releases by ZIP digest, the updater by program fingerprint.
                # Keep the rollback target and any extra offline decoder on a repeat launch.
                if (active != dest and installed == receiver.VERSION
                        and active.name == updater._fingerprint(active)
                        and all((active / name).is_file()
                                and (active / name).read_bytes() == (source / name).read_bytes()
                                for name in names)):
                    dest = active
                if updater.rank(installed) > updater.rank(receiver.VERSION):
                    if action == 'install':
                        print('Keeping the newer installed version', installed)
                        return
                    if action in ('wizard','live','existing','quick','soak','demo'):
                        # Do not let an old installer undo a later update.
                        os.execv(sys.executable, [*receiver.PY,str(active/'linux/receiver.py'),*args])
                    raise ValueError('Run this action from the newer installed version.')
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
                updater.remember_previous(base, dest)
                switch(base, 'previous', current.readlink())
            switch(base, 'current', dest.relative_to(base))
            if action == 'install':
                print('Installed', receiver.VERSION, 'at', current / 'linux/adsb-beta4')
                return
    command = [*receiver.PY, str(dest / 'linux/receiver.py'), *args]
    if '--preview' in args:
        proc = subprocess.Popen(command, cwd=base, stdin=subprocess.DEVNULL)
        try:
            rc = proc.wait()
        except KeyboardInterrupt:
            try:
                rc = proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.terminate()
                rc = proc.wait()
        if rc:
            raise SystemExit('Preview stopped or failed. See the check above.')
        return
    os.execv(sys.executable, command)


if __name__ == '__main__':
    try:
        run(sys.argv[1:])
    except (ValueError, RuntimeError, OSError, ImportError, zipfile.BadZipFile, EOFError) as exc:
        sys.exit('Beta 4: ' + str(exc))
