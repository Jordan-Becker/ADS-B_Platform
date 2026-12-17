#!/bin/bash
# Run during image assembly after apt-get update, with service starts blocked.
set -euo pipefail
umask 022
export DEBIAN_FRONTEND=noninteractive
here=$(cd -- "$(dirname -- "$0")" && pwd)
source "$here/pins.sh"
[[ $EUID == 0 && $(dpkg --print-architecture) == arm64 ]] || {
    echo 'Run as root in the arm64 image chroot.' >&2
    exit 1
}

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
apt-get install -y --no-install-recommends \
    ca-certificates python3 lighttpd rtl-sdr librtlsdr0 libusb-1.0-0 libncurses6 zlib1g libzstd1 \
    git gcc make libc6-dev libusb-1.0-0-dev librtlsdr-dev libncurses-dev zlib1g-dev libzstd-dev pkg-config
if [[ $# == 0 ]]; then
    apt-get install -y --no-install-recommends curl
    bash "$here/fetch.sh" "$work/input"
    input="$work/input"
else
    input=$(realpath "$1")
fi
check_earth "$input"

doc=/usr/local/share/doc/adsb-platform-receiver
install -d "$doc/build"
for item in pins.sh fetch.sh install.sh readsb.service 99-adsb-rtl.rules adsb-rtl.conf \
            90-adsb-tar1090.conf deploy_map.py map.js README.md; do
    install -m 0644 "$here/$item" "$doc/build/$item"
done

# Keep exact upstream sources on the card. Build directly from those sources.
unpack() {
    local repo=$1 commit=$2
    local directory="$input/$repo.git"
    [[ $(git --git-dir="$directory" rev-parse HEAD) == "$commit" ]]
    git --git-dir="$directory" fsck --full --no-dangling
    git --git-dir="$directory" archive --format=tar.gz --prefix="$repo/" "$commit" > "$doc/$repo.tar.gz"
    tar -xzf "$doc/$repo.tar.gz" -C "$work"
    install -m 0644 "$work/$repo/LICENSE" "$doc/$repo-LICENSE"
}
unpack readsb "$readsb_commit"
unpack tar1090 "$tar1090_commit"
install -m 0644 "$work/readsb/COPYING" "$doc/readsb-COPYING"
[[ $(cat "$work/readsb/version") == 3.16.21 ]]
(
    # Upstream's version macros use git describe. Use an ephemeral build index.
    export GIT_DIR="$input/readsb.git" GIT_WORK_TREE="$work/readsb" GIT_INDEX_FILE="$work/index"
    git read-tree "$readsb_commit"
    make -C "$work/readsb" -j2 RTLSDR=yes readsb
)
install -D -s -m 0755 "$work/readsb/readsb" /usr/local/bin/readsb
/usr/local/bin/readsb --version

if ! id -u readsb >/dev/null 2>&1; then
    useradd --system --user-group --home-dir /var/lib/readsb --shell /usr/sbin/nologin readsb
fi
install -D -m 0644 "$here/99-adsb-rtl.rules" /etc/udev/rules.d/99-adsb-rtl.rules
install -D -m 0644 "$here/adsb-rtl.conf" /etc/modprobe.d/adsb-rtl.conf
install -D -m 0644 "$here/readsb.service" /etc/systemd/system/readsb.service
install -d /etc/systemd/system/multi-user.target.wants
ln -sfn ../readsb.service /etc/systemd/system/multi-user.target.wants/readsb.service

www=/usr/local/share/tar1090/html
python3 "$here/deploy_map.py" "$work/tar1090" "$input" "$www"
# git archives can inherit restrictive permissions from the host.
chmod -R a+rX,go-w "$www"
# Some Bookworm images ship mod_setenv disabled. Avoid loading modules twice.
modules=$(/usr/sbin/lighttpd -p -f /etc/lighttpd/lighttpd.conf)
for module in mod_alias mod_access mod_redirect mod_setenv; do
    if [[ "$modules" != *"$module"* ]]; then
        printf 'server.modules += ( "%s" )\n' "$module" >> /etc/lighttpd/conf-enabled/89-adsb-modules.conf
    fi
done
install -D -m 0644 "$here/90-adsb-tar1090.conf" /etc/lighttpd/conf-enabled/90-adsb-tar1090.conf
/usr/sbin/lighttpd -tt -f /etc/lighttpd/lighttpd.conf
