#!/bin/bash
# Run as root only on a disposable ARM64 Linux builder in a private mount namespace.
set -euo pipefail
umask 022
[[ $EUID == 0 && $(uname -m) == aarch64 && $(readlink /proc/self/ns/mnt) != "$(readlink /proc/1/ns/mnt)" ]] || {
    echo 'Use a private mount namespace on a disposable ARM64 Linux builder. See image/README.md.' >&2
    exit 1
}
cd "$(dirname "$0")/.."
src=$PWD
out=$src/dist
mkdir "$out"
work=$(mktemp -d "$src/.pi-build.XXXXXX")
root=$work/root
disk=$work/test.img
loop=
cleanup() {
    set +e
    if mountpoint -q "$root"; then umount -R "$root" || return; fi
    if [[ -n "$loop" ]]; then losetup -d "$loop" || return; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
base=https://downloads.raspberrypi.com/raspios_oldstable_lite_arm64/images/raspios_oldstable_lite_arm64-2026-12-16/2026-12-16-raspios-bookworm-arm64-lite.img.xz
hash=212bd31d69d1290ac8af3694fe3a91a43c9d964bdf5f14a21e5b791a41b7222b
curl --proto '=https' --proto-redir '=https' --retry 4 --max-time 600 -fsSL "$base" -o "$disk.xz"
echo "$hash  $disk.xz" | sha256sum -c -
xz -d "$disk.xz"
python3 -B image/partition.py "$disk"
bash image/receiver/fetch.sh "$work/input"
loop=$(losetup --find --show --partscan "$disk")
for i in {1..30}; do [[ -b ${loop}p1 && -b ${loop}p2 ]] && break; sleep 1; done
[[ $(blkid -o value -s TYPE "${loop}p1") == vfat && $(blkid -o value -s TYPE "${loop}p2") == ext4 ]]
e2fsck -fp "${loop}p2" || [[ $? == 1 ]]
resize2fs "${loop}p2"
mkdir "$root"
mount "${loop}p2" "$root"
mount "${loop}p1" "$root/boot/firmware"
boot=$root/boot/firmware
for entry in kernel8.img config.txt cmdline.txt; do test -s "$boot/$entry"; done
grep -q 'root=PARTUUID=' "$boot/cmdline.txt"
grep -q '/boot/firmware' "$root/etc/fstab"
grep -q '^VERSION_CODENAME=bookworm' "$root/etc/os-release"
mount --rbind /dev "$root/dev"
mount --make-rslave "$root/dev"
mount -t proc proc "$root/proc"
mount -t sysfs -o ro sysfs "$root/sys"
mount -t tmpfs -o nosuid,nodev tmpfs "$root/run"
touch "$root/run/adsb-image-build"
for f in etc/resolv.conf usr/sbin/policy-rc.d; do
    if [[ -e $root/$f || -L $root/$f ]]; then mv "$root/$f" "$root/$f.adsb-orig"; fi
done
cp -L /etc/resolv.conf "$root/etc/resolv.conf"
printf '#!/bin/sh\nexit 101\n' > "$root/usr/sbin/policy-rc.d"
chmod 755 "$root/usr/sbin/policy-rc.d"
project=/opt/adsb-platform/source
dest=$root$project
mkdir -p "$dest"
cp -a LICENSE station.example.json image source tools "$dest/"
install -Dm0644 linux/feeders.py "$dest/linux/feeders.py"
install -Dm0644 linux/reception.py "$dest/linux/reception.py"
rm -rf "$dest/source/system/optional-pi3" "$dest/source/recording/legacy"
find "$dest" -type d -name __pycache__ -prune -exec rm -rf -- {} +
cp -a "$work/input" "$root/tmp/adsb-input"
chown -R root:root "$dest" "$root/tmp/adsb-input"
chmod -R a+rX,go-w "$dest"
inside=(chroot "$root" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin:/usr/local/bin HOME=/root LC_ALL=C.UTF-8 SYSTEMD_OFFLINE=1 /bin/bash)
"${inside[@]}" "$project/image/install.sh"
unshare --net "${inside[@]}" "$project/image/smoke.sh"
for f in etc/resolv.conf usr/sbin/policy-rc.d; do
    rm -f "$root/$f"
    if [[ -e $root/$f.adsb-orig || -L $root/$f.adsb-orig ]]; then mv "$root/$f.adsb-orig" "$root/$f"; fi
done
rm -f "$root"/etc/ssh/ssh_host_* "$root"/var/lib/systemd/random-seed "$root/var/lib/dbus/machine-id"
: >"$root/etc/machine-id"
ln -s /etc/machine-id "$root/var/lib/dbus/machine-id"
for f in etc/adsb-platform/share-enabled etc/adsb-platform/feeder-plan.json \
         etc/adsb-platform/configured etc/adsb-platform/station.json etc/adsb-platform/readsb.env \
         opt/adsb-platform/current var/lib/adsb-setup var/lib/readsb var/lib/adsb-platform \
         var/lib/adsb-platform-events var/lib/adsb-spotter var/lib/adsb-reception var/lib/adsb-platform-replay boot/firmware/adsb-code.txt boot/firmware/ssh; do
    [[ ! -e "$root/$f" ]] || { echo "Unexpected $f"; exit 1; }
done
test -z "$(find "$root/etc/NetworkManager/system-connections" -type f -name '*.nmconnection' -print -quit 2>/dev/null || true)"
test -s "$boot/ADSB-PI3.TXT"
cmp image/relay-public.json "$dest/image/relay-public.json"
# Export exact receiver sources and a package list for each test build.
tar -C "$root/usr/local/share/doc" -cJf "$out/Receiver-source-and-notices.tar.xz" adsb-platform-receiver
chroot "$root" dpkg-query -W -f='${binary:Package}\t${Version}\t${source:Package}\t${source:Version}\n' \
    > "$out/OS-packages.tsv"
test -s "$out/OS-packages.tsv"
# Clear free extents inside the loop file to avoid retaining deleted build inputs.
sync
umount -R "$root"
e2fsck -fp -E discard "${loop}p2" || [[ $? == 1 ]]
e2fsck -fn "${loop}p2"
fsck.vfat -n "${loop}p1"
losetup -d "$loop"
loop=
name=ADS-B-Platform-Pi3-v0.1.0-beta.4.3-test01.img.xz
xz -T3 -2 -c "$disk" > "$out/$name"
cp image/card/{Prepare-Card.cmd,First-boot.txt} "$out/"
printf 'ADS-B Platform Pi 3 B+ Beta 4.3 test 01\nSource %s\nBase %s\nOS SHA256 %s\n' "$(git -c safe.directory="$src" rev-parse HEAD)" "$base" "$hash" > "$out/Build.txt"
cd "$out"
xz -t "$name"
sha256sum "$name" | tee "$name.sha256"
sha256sum -c "$name.sha256"
du -h "$name"
sha256sum "$name" "$name.sha256" Prepare-Card.cmd First-boot.txt Build.txt Receiver-source-and-notices.tar.xz OS-packages.tsv | tee SHA256SUMS
