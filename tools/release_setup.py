"""Build the public setup archive from the runtime manifest, then test its contents."""
import argparse
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'linux'))
import package
import updater

VERSION = updater.version(ROOT)
PREFIX = updater.Release(VERSION, 0, '').prefix
ZIP_NAME = PREFIX + '-Setup.zip'
EXTRA = """
README.md
CHANGELOG.md
Setup-Linux.sh
Setup-Windows.cmd
docs/beta4-5.md
docs/updater.md
linux/README.md
linux/install.py
linux/package.py
linux/windows_setup.ps1
linux/windows_usb.ps1
""".split()


def build():
    if '-' in VERSION.split('beta.')[-1]:
        raise ValueError('Use the public beta version for the release ZIP.')
    files = package.FILES + EXTRA
    if len(set(files)) != len(files):
        raise ValueError('Duplicate file in setup manifest.')
    output = io.BytesIO()
    # Fixed metadata and stored entries make the archive byte-identical across build hosts.
    with ZipFile(output, 'w') as archive:
        for name in sorted(files):
            path = ROOT / name
            if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
                raise ValueError('Invalid setup input ' + name)
            entry = ZipInfo(PREFIX + '/' + name)
            entry.create_system = 3
            entry.external_attr = (0o100755 if name in ('Setup-Linux.sh', 'linux/adsb-beta4')
                                   else 0o100644) << 16
            archive.writestr(entry, path.read_bytes())
    return output.getvalue()


def verify(data):
    # Test both the updater's restricted reader and the entry point a new user opens.
    digest = hashlib.sha256(data).hexdigest()
    release = updater.Release(VERSION, len(data), digest)
    with tempfile.TemporaryDirectory(prefix='New User (setup) ') as tmp:
        work = Path(tmp)
        updater._extract(data, release, work / 'staged')
        updater._check(work / 'staged')
        with ZipFile(io.BytesIO(data)) as archive:
            archive.extractall(work / 'Downloads')
        root = work / 'Downloads' / PREFIX
        env = dict(HOME=str(work), PATH='/usr/bin:/bin', LANG='C.UTF-8')
        result = subprocess.run(['sh', 'Setup-Linux.sh'], cwd=root, env=env, text=True,
                                input='q\n', check=True, capture_output=True, timeout=45)
        current = work / '.local/share/adsb-platform-beta4/current'
        if 'Linux receiver setup' not in result.stdout or updater.version(current) != VERSION:
            raise RuntimeError('First-run wizard did not install the expected version.')
        if (current.parent / 'station.json').exists() or (current.parent / 'share-enabled').exists():
            raise RuntimeError('Exiting setup should leave the station unconfigured.')
    print('PASS - setup in a path with spaces, clean exit and updater staging for', VERSION)
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--published', action='store_true', help='Verify the anonymous GitHub download')
    args = parser.parse_args()
    if args.published:
        # Exercise the installed updater's real anonymous API and download path.
        release = updater.check('0.1.0-beta.4.5-test4')
        if not release or release.version != VERSION:
            raise RuntimeError('New release not yet visible to the updater.')
        data = updater._fetch(release.url, release.size)
        if data != (args.folder / ZIP_NAME).read_bytes() or hashlib.sha256(data).hexdigest() != release.digest:
            raise RuntimeError('Published archive or digest differs from the tested build.')
        print('PASS - signed-out discovery, download and digest', release.url)
    else:
        data = build()
    digest = verify(data)
    print(digest, ZIP_NAME)
    if not args.published:
        args.folder.mkdir(parents=True, exist_ok=True)
        (args.folder / ZIP_NAME).write_bytes(data)
        (args.folder / 'SHA256SUMS').write_text(f'{digest}  {ZIP_NAME}\n', encoding='ascii')


if __name__ == '__main__':
    main()
