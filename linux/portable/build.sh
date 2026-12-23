#!/usr/bin/env bash
# Build the optional hardware-free test decoder on a trusted Linux build host.
set -euo pipefail
export LC_ALL=C GIT_TERMINAL_PROMPT=0
here=$(cd -- "$(dirname -- "$0")" && pwd)
source "$here/../../image/receiver/pins.sh"
[[ $readsb_commit =~ ^[0-9a-f]{40}$ ]]
out=${1:?Usage: bash linux/portable/build.sh OUTPUT_DIRECTORY}
mkdir -p "$out"
out=$(realpath "$out")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

git init --quiet --bare "$work/upstream"
git --git-dir="$work/upstream" -c fetch.fsckObjects=true fetch --quiet --no-tags --depth=1 \
    https://github.com/wiedehopf/readsb.git "$readsb_commit"
[[ $(git --git-dir="$work/upstream" rev-parse FETCH_HEAD) == "$readsb_commit" ]]
git --git-dir="$work/upstream" fsck --no-dangling --full "$readsb_commit"
mkdir "$work/src"
git --git-dir="$work/upstream" archive --format=tar --prefix=readsb/ "$readsb_commit" | tar -xf - -C "$work/src"
cp "$here/rebuild.sh" "$work/src/rebuild.sh"
version=$(cat "$work/src/readsb/version")
cat > "$work/BUILD.txt" <<EOF
readsb $version for $(uname -m) Linux, a separate program under GPL-3.0-or-later.
Upstream https://github.com/wiedehopf/readsb/commit/$readsb_commit
No upstream code changes. Compiled with RTL-SDR and terminal interaction disabled.
See LICENSE, COPYING and the notices in the source files. No warranty.

The archive source.tar.gz contains the complete pinned source and the build script.
Use Linux with GNU make, git, GCC, binutils, libc6-dev, zlib1g-dev and libzstd-dev.
Extract this archive in an empty directory, then run the following command.

  bash rebuild.sh

The resulting readsb/readsb executable needs the standard Linux C and math
libraries, zlib and Zstandard. The test launches it in loopback network mode.
Compiler and build platform
$(gcc --version | head -n1)
$(getconf GNU_LIBC_VERSION)
EOF
cp "$work/BUILD.txt" "$work/src/"
cp "$work/src/readsb/"{LICENSE,COPYING} "$work/"
epoch=$(git --git-dir="$work/upstream" show -s --format=%ct "$readsb_commit")
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$epoch" -C "$work/src" \
    -cf - readsb rebuild.sh BUILD.txt | gzip -n -9 > "$work/source.tar.gz"
# Build from exactly what will accompany the program.
mkdir "$work/test"
tar -xzf "$work/source.tar.gz" -C "$work/test"
bash "$work/test/rebuild.sh"
bin="$work/test/readsb/readsb"
readelf -d "$bin" > "$work/dynamic"
sed -n 's/.*(NEEDED).*\[\(.*\)\].*/\1/p' "$work/dynamic" > "$work/libs"
cat "$work/libs"
if grep -Ev '^(libc\.so\.6|libm\.so\.6|libz\.so\.1|libzstd\.so\.1|libpthread\.so\.0|librt\.so\.1|ld-linux-aarch64\.so\.1)$' "$work/libs"; then
    echo "Unexpected shared library in the test decoder" >&2
    exit 1
fi
"$bin" --version
python3 -I -B "$here/smoke.py" "$bin"
install -m 0755 "$bin" "$out/readsb"
install -m 0644 "$work/"{BUILD.txt,LICENSE,COPYING,source.tar.gz} "$out/"
(cd "$out" && sha256sum readsb source.tar.gz)
