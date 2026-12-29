"""Opt-in Linux app updates from published ADS-B Platform Beta 4 setup ZIPs."""
import ast
from dataclasses import dataclass
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request
from urllib.parse import urlsplit
import zipfile
import zlib


REPO = 'Jordan-Becker/ADS-B_Platform'
INDEX = f'https://api.github.com/repos/{REPO}/releases?per_page=100'
DOWNLOAD = f'https://github.com/{REPO}/releases/download'
MIB = 1024 * 1024
NUMBER = r'(0|[1-9][0-9]{0,3})'
BETA = r'0\.1\.0-beta\.4\.' + NUMBER
HASH = r'[0-9a-f]{64}'
OFFLINE = ('BUILD.txt', 'LICENSE', 'COPYING', 'readsb', 'source.tar.gz')


def rank(value):
    """Public releases sort after the test builds of the same minor version."""
    m = re.fullmatch(BETA + r'(?:-test([1-9][0-9]{0,3}))?', value)
    if not m:
        raise ValueError('Expected an ADS-B Platform Beta 4 version.')
    return int(m[1]), int(m[2] or 10000)


def _assignment(data, key):
    # Read the public build's explicit file list without running the installer.
    try:
        nodes = [n.value for n in ast.parse(data).body if isinstance(n, ast.Assign)
                 and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
                 and n.targets[0].id == key]
        if len(nodes) == 1:
            return nodes[0]
    except (SyntaxError, UnicodeError, RecursionError) as exc:
        raise ValueError('Invalid program source.') from exc
    raise ValueError('Missing or ambiguous ' + key + ' declaration.')


def version(directory):
    node = _assignment((directory / 'linux/receiver.py').read_bytes(), 'VERSION')
    if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
        raise ValueError('Invalid receiver version.')
    rank(node.value)
    return node.value


def _files(data):
    call = _assignment(data, 'FILES')
    if (not isinstance(call, ast.Call) or call.args or call.keywords
            or not isinstance(call.func, ast.Attribute) or call.func.attr != 'split'
            or not isinstance(call.func.value, ast.Constant)
            or not isinstance(call.func.value.value, str)):
        raise ValueError('Unsupported setup package format.')
    names = call.func.value.value.split()
    required = {'LICENSE', 'tools/build.py', 'linux/adsb-beta4', 'linux/receiver.py',
                'linux/updater.py', 'source/dashboard/web/index.html'}
    if len(names) != len(set(names)) or not required.issubset(names):
        raise ValueError('Incomplete or duplicate program file list.')
    for name in names:
        if (name != 'LICENSE' and not name.startswith(('tools/', 'linux/', 'source/', 'docs/', 'image/'))
                or name.startswith('linux/offline/')):
            raise ValueError('Unsupported runtime path.')
    return names


@dataclass(frozen=True)
class Release:
    version: str
    size: int
    digest: str

    @property
    def prefix(self):
        return 'ADS-B-Platform-Beta-4.' + str(rank(self.version)[0])

    @property
    def url(self):
        return f'{DOWNLOAD}/v{self.version}/{self.prefix}-Setup.zip'


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # A repository move or a different asset provider needs explicit review.
        dest = urlsplit(newurl)
        if (not req.full_url.startswith(DOWNLOAD + '/') or dest.scheme != 'https'
                or dest.netloc != 'release-assets.githubusercontent.com'):
            raise ValueError('Unexpected update redirect.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch(url, limit):
    req = urllib.request.Request(url, headers={'User-Agent': 'ADS-B-Platform-Updater/4'})
    try:
        with urllib.request.build_opener(_Redirect()).open(req, timeout=20) as reply:
            if reply.status != 200:
                raise ValueError('Unexpected update response.')
            data = reply.read(limit + 1)
    except (OSError, http.client.HTTPException) as exc:
        raise RuntimeError('Cannot fetch the GitHub release. Check connectivity, CA certificates '
                           'and GitHub rate limits. Try again later.') from exc
    if len(data) > limit:
        raise ValueError('Update response exceeded its size limit.')
    return data


def _choose(index, current):
    if not isinstance(index, list):
        raise ValueError('Unexpected GitHub release list.')
    newer = {}
    for item in index:
        if not isinstance(item, dict) or item.get('draft') is not False:
            continue
        tag = item.get('tag_name')
        if not isinstance(tag, str) or not re.fullmatch('v' + BETA, tag):
            continue
        if rank(tag[1:]) > rank(current):
            newer[tag[1:]] = item.get('assets')
    if not newer:
        return None
    target = max(newer, key=rank)
    preview = Release(target, 0, '')
    assets = newer[target]
    matches = [a for a in assets if isinstance(a, dict) and
               a.get('name') == preview.prefix + '-Setup.zip'] if isinstance(assets, list) else []
    if len(matches) != 1:
        raise ValueError('The new release needs one official setup ZIP.')
    asset = matches[0]
    size = asset.get('size')
    digest = asset.get('digest')
    if (asset.get('browser_download_url') != preview.url or asset.get('state') != 'uploaded'
            or type(size) is not int or not 0 < size <= 32 * MIB
            or not isinstance(digest, str) or not re.fullmatch('sha256:' + HASH, digest)):
        raise ValueError('Missing or invalid GitHub asset details. Update skipped.')
    return Release(target, size, digest[7:])


def check(current):
    """Return the newest eligible release, or None. Does not write files."""
    try:
        return _choose(json.loads(_fetch(INDEX, 8 * MIB)), current)
    except (json.JSONDecodeError, UnicodeError, RecursionError) as exc:
        raise ValueError('Unexpected response from the GitHub release API.') from exc


def _extract(payload, release, stage):
    if (len(payload) != release.size or hashlib.sha256(payload).hexdigest() != release.digest):
        raise ValueError('The setup ZIP failed its size or SHA-256 check.')
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            members = archive.infolist()
            if len(members) > 2048 or sum(i.file_size for i in members) > 64 * MIB:
                raise ValueError('Setup ZIP exceeds the allowed size.')
            seen = set()
            for item in members:
                name = item.filename.removesuffix('/')
                if (not re.fullmatch(r'[A-Za-z0-9_.\-/]+', name) or item.orig_filename != item.filename
                        or any(p in ('', '.', '..') for p in name.split('/'))
                        or name in seen or item.file_size > 8 * MIB or item.flag_bits & 1
                        or stat.S_IFMT(item.external_attr >> 16) not in
                        (0, stat.S_IFDIR if item.is_dir() else stat.S_IFREG)):
                    raise ValueError('Unsafe setup ZIP entry.')
                seen.add(name)
            roots = [p for p in ('', release.prefix + '/') if p + 'linux/package.py' in seen]
            if len(roots) != 1 or any(not i.filename.startswith(roots[0]) for i in members):
                raise ValueError('Unexpected setup ZIP layout.')
            prefix = roots[0]
            names = _files(archive.read(prefix + 'linux/package.py'))
            for name in names:
                if prefix + name not in seen:
                    raise ValueError('Missing runtime file.')
                data = archive.read(prefix + name)
                if name.endswith('.py'):
                    compile(data, name, 'exec')
                path = stage / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open('xb') as output:
                    output.write(data)
    except (zipfile.BadZipFile, zlib.error, KeyError, SyntaxError, EOFError,
            NotImplementedError, RecursionError) as exc:
        raise ValueError('Setup archive is damaged or incomplete.') from exc
    (stage / 'linux/adsb-beta4').chmod(0o700)
    if version(stage) != release.version:
        raise ValueError('Setup version does not match its release tag.')


def _fingerprint(root):
    """Detect changed files before rollback, including added or linked code."""
    result = hashlib.sha256()
    for path in sorted(root.rglob('*')):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_size > 32 * MIB or info.st_uid != os.getuid()):
            raise ValueError('Unexpected file in the program directory.')
        result.update(os.fsencode(path.relative_to(root)) + b'\0')
        result.update(bytes([info.st_mode & 0o111]))
        result.update(hashlib.sha256(path.read_bytes()).digest())
    return result.hexdigest()


def _check(root):
    # Use a fresh interpreter so a missing import cannot be masked by this process.
    program = """
from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
import receiver
receiver.check_runtime()
receiver.build.stage(receiver.DEMO, Path.home() / 'preview')
if receiver.VERSION != sys.argv[2]:
    raise ValueError('Receiver version mismatch')
"""
    launcher = root / 'linux/adsb-beta4'
    if not os.access(launcher, os.X_OK) or not launcher.read_bytes().startswith(b'#!'):
        raise ValueError('Missing executable launcher.')
    with tempfile.TemporaryDirectory(prefix='adsb-check-') as tmp:
        result = subprocess.run([sys.executable, '-I', '-B', '-c', program,
                                 str(root / 'linux'), version(root)],
                                cwd=tmp, env=dict(HOME=tmp, LANG='C.UTF-8', PATH='/usr/bin:/bin'),
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=45)
        if result.returncode:
            raise RuntimeError('Candidate failed the runtime or dashboard check. No switch made.')


def _link(base, name):
    path = base / name
    if not path.is_symlink() or (base / 'releases').is_symlink():
        raise ValueError('No managed ' + name + ' release. Install the setup package first.')
    value = path.readlink()
    if not re.fullmatch('releases/' + HASH, str(value)):
        raise ValueError('Refusing an unexpected release path.')
    root = base / value
    if root.is_symlink() or not root.is_dir() or (root / 'linux').is_symlink():
        raise ValueError('Missing or linked release folder.')
    return root


def _switch(base, old, new):
    """Move the program pointer last. Preserve the previous link on a failed switch."""
    previous = base / 'previous'
    if previous.is_symlink():
        saved = previous.readlink()
    elif previous.exists():
        raise ValueError('Unexpected previous release. Leaving it alone.')
    else:
        saved = None
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        before, after = Path(tmp) / 'previous', Path(tmp) / 'current'
        before.symlink_to(old.relative_to(base))
        after.symlink_to(new.relative_to(base))
        os.replace(before, previous)
        try:
            os.replace(after, base / 'current')
        except OSError:
            if saved is None:
                previous.unlink()
            else:
                before.symlink_to(saved)
                os.replace(before, previous)
            raise


def remember_previous(base, target):
    """Save a rollback receipt for installer upgrades, including the 4.3 transition."""
    old = _link(base, 'current')
    _remember(base, old, target, _fingerprint(old))


def _remember(base, old, target, digest):
    # Tie the previous tree to this new program, including original installer builds.
    if target.parent != base / 'releases' or not re.fullmatch(HASH, target.name):
        raise ValueError('Refusing an unexpected program folder.')
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        receipt = Path(tmp) / 'receipt'
        receipt.write_text(old.name + ' ' + digest + '\n', encoding='ascii')
        os.replace(receipt, target.parent / ('.before-' + target.name))


def _apply(base, release, payload):
    old = _link(base, 'current')
    if rank(release.version) <= rank(version(old)):
        raise ValueError('Release is no longer newer. Check for updates again.')
    releases = base / 'releases'
    with tempfile.TemporaryDirectory(dir=releases) as tmp:
        stage = Path(tmp) / 'program'
        _extract(payload, release, stage)
        before = _fingerprint(old)
        # The architecture-specific test decoder and notices travel together.
        offline = old / 'linux/offline'
        if offline.is_dir():
            (stage / 'linux/offline').mkdir()
            for name in OFFLINE:
                shutil.copy2(offline / name, stage / 'linux/offline' / name)
        _check(stage)
        target = releases / _fingerprint(stage)
        if target.is_symlink():
            raise ValueError('Refusing a linked update destination.')
        if target.exists():
            if _fingerprint(target) != target.name:
                raise ValueError('An existing update copy has changed.')
            _check(target)
        else:
            stage.rename(target)
        _remember(base, old, target, before)
        _switch(base, old, target)


def _previous(base):
    current = _link(base, 'current')
    previous = _link(base, 'previous')
    receipt = base / 'releases' / ('.before-' + current.name)
    if receipt.is_symlink() or not receipt.is_file():
        raise ValueError('No saved rollback from a built-in update.')
    if receipt.read_text('ascii') != previous.name + ' ' + _fingerprint(previous) + '\n':
        raise ValueError('The previous program changed. Rollback cancelled.')
    return current, previous


def run(receiver, setting=None):
    """Called by the installed Linux command or setup wizard. No background jobs."""
    base = receiver.BASE
    old = _link(base, 'current')
    current = version(old)
    print('Installed ADS-B Platform', current)
    if setting is None:
        print('1  Check for updates\n2  Review and install an update\n3  Roll back the last update')
        choice = input('Number or Enter to exit: ').strip()
        if not choice:
            return
        setting = {'1': 'check', '2': 'install', '3': 'rollback'}.get(choice)
    if setting == 'rollback':
        _, previous = _previous(base)
        print('Restore program', version(previous), 'and keep current settings and recordings.')
        if rank(version(previous)) < rank('0.1.0-beta.4.4-test1'):
            print('An older version may resume previously enabled private uploads. '
                  'Review sharing before restarting live reception.')
        if input('Type ROLLBACK to continue: ').strip() != 'ROLLBACK':
            return
        with receiver.locked():
            if _previous(base) != (old, previous):
                raise ValueError('Installation changed. Review the rollback again.')
            _check(previous)
            _switch(base, old, previous)
        print('Restored', version(previous) + '. Restart the receiver in its usual mode.')
        return
    if setting not in ('check', 'install'):
        raise ValueError('Use update check, update install or update rollback.')
    print('Checking published Beta 4 setup releases on GitHub...')
    release = check(current)
    if not release:
        print('No newer published Beta 4 release found.')
        return
    print('Available', release.version, f'({release.size / MIB:.1f} MiB)')
    print(f'https://github.com/{REPO}/releases/tag/v{release.version}')
    if setting == 'check' or input('Type UPDATE to install this version: ').strip() != 'UPDATE':
        return
    with receiver.locked():
        if _link(base, 'current') != old:
            raise ValueError('Installation changed. Check for updates again.')
        print('Downloading and checking the setup ZIP...')
        _apply(base, release, _fetch(release.url, release.size))
    print('Updated to', release.version + '. Restart the receiver in its usual mode.')
    print('To restore the previous program, select Roll back in Updates.')


def self_test(receiver):
    """Rehearse the actual staging, switch and restore using only a disposable station."""
    source = receiver.ROOT
    descriptor = source / 'linux/package.py'
    if descriptor.is_file():
        names = _files(descriptor.read_bytes())
    else:
        names = sorted(str(p.relative_to(source)) for p in source.rglob('*')
                       if p.is_file() and '__pycache__' not in p.parts and not p.is_symlink()
                       and not p.is_relative_to(source / 'linux/offline'))
    current = version(source)
    future = '0.1.0-beta.4.' + str(rank(current)[0] + 1)
    prefix = Release(future, 0, '').prefix + '/'
    with tempfile.TemporaryDirectory(prefix='adsb-updater-') as tmp:
        base = Path(tmp)
        original = base / 'releases' / ('1' * 64)
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr(prefix + 'linux/package.py', 'FILES = ' + repr(' '.join(names)) + '.split()')
            for name in names:
                data = (source / name).read_bytes()
                dst = original / name
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(data)
                if name == 'linux/receiver.py':
                    data = data.replace(current.encode(), future.encode(), 1)
                z.writestr(prefix + name, data)
        (original / 'linux/adsb-beta4').chmod(0o700)
        (base / 'current').symlink_to(original.relative_to(base))
        saved = {'station.json': b'{}', 'data/rtl/archive/test.radio.gz': b'example',
                 'sharing-choice.json': b'{"yes":false}'}
        for name, data in saved.items():
            (base / name).parent.mkdir(exist_ok=True, parents=True)
            (base / name).write_bytes(data)
        data = archive.getvalue()
        release = Release(future, len(data), hashlib.sha256(data).hexdigest())
        try:
            _apply(base, release, data[:-1] + bytes([data[-1] ^ 1]))
        except ValueError as exc:
            if 'SHA-256' not in str(exc) or _link(base, 'current') != original:
                raise
        else:
            raise RuntimeError('Damaged update was accepted.')
        _apply(base, release, data)
        active, previous = _previous(base)
        if version(active) != future or previous != original:
            raise RuntimeError('Unexpected installed test version.')
        _check(previous)
        _switch(base, active, previous)
        if _link(base, 'current') != original or version(original) != current:
            raise RuntimeError('Rollback check failed.')
        if any((base / name).read_bytes() != value for name, value in saved.items()):
            raise RuntimeError('Update changed test station data.')
    return dict(verified_update=True, damaged_update_rejected=True, rollback=True,
                settings_and_recordings=True)
