"""Rewrap only the two published RC1 Python programs. Never rebuild the decoder."""
import base64
import hashlib
from pathlib import Path
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package import LAUNCH


def emit(program, expected, stem):
    digest = hashlib.sha256(program).hexdigest()
    if digest != expected:
        raise ValueError('Unexpected RC1 Python package.')
    # Historical RC1 does not support the new Beta 4.2 setup switches.
    legacy = LAUNCH.replace('if "%~1"=="" goto interactive', '').replace(
        'if not defined action goto usage', 'if "%~1"=="" set "action=soak"\nif not defined action goto usage')
    head = legacy.replace(':interactive\n@@WINDOWS_SETUP@@\n', '').replace('DIGEST', digest).encode('ascii')
    blob = (head + base64.encodebytes(program)).replace(b'\n', b'\r\n')
    if base64.b64decode(blob.rsplit(b'@@BETA4@@', 1)[1]) != program:
        raise ValueError('Launcher payload verification failed.')
    name = 'ADS-B-Beta4-RC1-WSL' + stem + '.cmd'
    (Path('fixed') / name).write_bytes(blob)
    return hashlib.sha256(blob).hexdigest() + '  ' + name + '\n'


if __name__ == '__main__':
    root = Path('original')
    x86 = (root / 'ADS-B-Beta4-RC1.py').read_bytes()
    with zipfile.ZipFile(root / 'ADS-B-Beta4-RC1-ARM64.zip') as archive:
        arm = archive.read('ADS-B-Beta4-RC1.py')
    Path('fixed').mkdir()
    sums = emit(x86, '2fabdfe65079d46603350f46f08fdddc83c64e008609a5eda7e2a75b62654e23', '')
    sums += emit(arm, '05b7a211243ddfb8f9a5c69bc75c5648b5f0f7c8832251becfe9a8401b6b9337', '-ARM64')
    Path('fixed/SHA256SUMS-WSL').write_bytes(sums.encode('ascii'))
    print(sums)
