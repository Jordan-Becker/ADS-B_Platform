"""Extend partition two only on a regular file containing a two-partition Pi OS MBR."""
from pathlib import Path
import struct
import sys

def root_sectors(mbr, before, after):
    def entry(n):
        i = 446 + 16*n
        return (mbr[i+4], *struct.unpack_from('<II', mbr, i+8))
    if len(mbr) != 512 or mbr[510:] != b'\x55\xaa' or any(mbr[478:510]):
        raise ValueError('A two-partition MBR is required')
    boot, first, size = entry(0)
    linux, start, count = entry(1)
    if not (boot in (0x0b,0x0c,0x0e) and linux == 0x83 and size and count
            and 0 < first < first+size <= start < start+count <= before < after < 2**32):
        raise ValueError('Unexpected OS partition layout')
    return after - start

if __name__ == '__main__':
    image = Path(sys.argv[1])
    if not image.is_file() or image.is_symlink() or image.stat().st_size % 512:
        raise ValueError('Expected a regular image file')
    after = 5 * 1024**3
    with image.open('r+b') as f:
        count = root_sectors(f.read(512), image.stat().st_size//512, after//512)
        f.truncate(after)
        f.seek(446+16+12)
        f.write(struct.pack('<I',count))
