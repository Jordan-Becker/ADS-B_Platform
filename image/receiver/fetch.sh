#!/bin/bash
# Run on the build host. Copy the resulting directory into the chroot unmodified.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
source "$here/pins.sh"
out=${1:?Usage: bash fetch.sh OUTPUT_DIRECTORY}
mkdir -p "$out"
out=$(realpath "$out")

fetch_commit() {
    local repo=$1 commit=$2
    local directory="$out/$repo.git"
    git init --quiet --bare "$directory"
    git --git-dir="$directory" -c fetch.fsckObjects=true fetch --no-tags --depth=1 \
        "https://github.com/wiedehopf/$repo.git" "$commit:refs/heads/source"
    [[ $(git --git-dir="$directory" rev-parse refs/heads/source) == "$commit" ]]
    git --git-dir="$directory" symbolic-ref HEAD refs/heads/source
}

fetch_commit readsb "$readsb_commit"
fetch_commit tar1090 "$tar1090_commit"
for file in "${!earth_blobs[@]}"; do
    curl --proto '=https' -fsSL --retry 4 --max-time 180 \
        "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/$earth_commit/geojson/$file" \
        -o "$out/$file"
done
check_earth "$out"
