#!/bin/bash
# Use a throwaway copy of the verified disk on a disposable ARM64 runner.
set -euo pipefail
umask 022
[[ $EUID == 0 && $(uname -m) == aarch64 && $(readlink /proc/self/ns/mnt) != "$(readlink /proc/1/ns/mnt)" ]]
disk=$PWD/ADS-B-Platform-Pi3-test02.img
out=$PWD/sources
work=$(mktemp -d)
root=$work/root
mkdir "$root" "$out"
loop=
cleanup() {
    set +e
    if mountpoint -q "$root"; then umount -R "$root" || return; fi
    if [[ -n "$loop" ]]; then losetup -d "$loop"; fi
}
trap cleanup EXIT
xz -dk "$disk.xz"
loop=$(losetup --find --show --partscan "$disk")
for i in {1..30}; do [[ -b ${loop}p1 && -b ${loop}p2 ]] && break; sleep 1; done
mount "${loop}p2" "$root"
mount -o ro "${loop}p1" "$root/boot/firmware"
test -s "$root/boot/firmware/ADSB-PI3.TXT"
test ! -e "$root/etc/adsb-platform/configured"
test ! -e "$root/var/lib/adsb-setup"
test ! -e "$root/etc/adsb-platform/station.json"
test ! -e "$root/boot/firmware/adsb-code.txt"
cd "$root"
# Include upstream files and license notices next to the binary download.
find usr/share/doc -name copyright -print0 > "$work/notices"
find boot/firmware -iname 'licen*' -print0 >> "$work/notices"
printf '%s\0' usr/local/share/doc/adsb-platform-receiver usr/share/common-licenses opt/adsb-platform/source >> "$work/notices"
tar -cJf "$out/Receiver-source-and-notices.tar.xz" --null -T "$work/notices"
tar -tf "$out/Receiver-source-and-notices.tar.xz" > "$work/check"
for name in 'readsb.tar.gz' 'tar1090.tar.gz' 'LICENCE.broadcom'; do grep -iF "$name" "$work/check"; done
{
    printf 'Binary package\tInstalled version\tSource package\tSource version\n'
    dpkg-query --admindir="$root/var/lib/dpkg" -W -f='${db:Status-Status}\t${binary:Package}\t${Version}\t${source:Package}\t${source:Version}\n' |
        awk -F '\t' '$1=="installed"' | cut -f2-
} > "$out/Packages.tsv"
tail -n +2 "$out/Packages.tsv" | cut -f3,4 | sort -u > "$work/inputs"
wc -l "$out/Packages.tsv" "$work/inputs"
test "$(wc -l < "$work/inputs")" -gt 100
mount --rbind /dev "$root/dev"
mount --make-rslave "$root/dev"
mount -t proc proc "$root/proc"
mount -t tmpfs tmpfs "$root/run"
rm -f "$root/etc/resolv.conf"
cp -L /etc/resolv.conf "$root/etc/resolv.conf"
# Store downloads outside the first-boot filesystem.
mkdir "$work/src" "$root/sources"
mount --bind "$work/src" "$root/sources"
cp "$work/inputs" "$root/run/inputs"
chroot "$root" /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C.UTF-8 /bin/bash -se <<'INNER'
set -euo pipefail
shopt -s nullglob
for f in /etc/apt/sources.list /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources; do
    [[ -f $f ]] || continue
    sed -i -E 's/^deb[[:space:]]/deb-src /; s/^Types:.*/Types: deb-src/' "$f"
    grep -E '^(deb-src |Types: |URIs: |Suites: )' "$f" || true
done
printf 'Acquire::Retries "4";\nAcquire::Languages "none";\n' >/etc/apt/apt.conf.d/99-source
apt-get -o APT::Update::Error-Mode=any update
cd /sources
chown _apt:root .
python3 - <<'PY'
from pathlib import Path
import subprocess
specs = [line.replace('\t','=') for line in Path('/run/inputs').read_text().splitlines()]
bad = []
def fetch(batch):
    cmd = ['apt-get','-q','--only-source','--download-only','source',*batch]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        if len(batch)==1:
            print('Missing source',batch[0],result.stdout.decode(errors='replace')[-380:],flush=True)
            bad.extend(batch)
            return
        half = len(batch)//2
        fetch(batch[:half])
        fetch(batch[half:])
for start in range(0,len(specs),40):
    fetch(specs[start:start+40])
    print('Source packages checked:',min(start+40,len(specs)),flush=True)
if bad:
    raise SystemExit('Sources unavailable: '+', '.join(bad))
PY
INNER
cd "$work/src"
python3 - "$work/inputs" <<'PY'
import hashlib, re, sys
from pathlib import Path
required=set(Path(sys.argv[1]).read_text().splitlines())
for dsc in Path('.').glob('*.dsc'):
    text=dsc.read_text(errors='replace')
    name=re.search('^Source: (.+)$',text,re.M)[1]
    version=re.search('^Version: (.+)$',text,re.M)[1]
    required.discard(name+'\t'+version)
    checks = re.findall(r'^ ([0-9a-f]{64}) +([0-9]+) +(\S+)$',text,re.M)
    if not checks: raise SystemExit('Missing SHA256 for '+name)
    for digest,size,filename in checks:
        path=Path(filename)
        with path.open('rb') as f:
            if path.stat().st_size!=int(size) or hashlib.file_digest(f,'sha256').hexdigest()!=digest:
                raise SystemExit('Invalid source file '+filename)
if required: raise SystemExit('Missing source records: '+repr(sorted(required)))
print('All requested source versions and archive checksums verified')
PY
du -sh .
tar --sort=name -cf - . | split -d -a 2 -b 1500M - "$out/OS-sources.tar.part-"
cd "$out"
sha256sum OS-sources.tar.part-* Receiver-source-and-notices.tar.xz Packages.tsv | tee Source-SHA256SUMS.txt
