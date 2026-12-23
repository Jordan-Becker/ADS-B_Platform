#!/usr/bin/env bash
# Ubuntu CI runners have extra vendor archives. These jobs only use distro packages.
set -euo pipefail
sources=$(mktemp -d)
trap 'rm -rf "$sources"' EXIT
chmod 755 "$sources"
for file in /etc/apt/sources.list.d/ubuntu.sources /etc/apt/sources.list.d/ubuntu.list; do
    if [[ -s "$file" ]]; then cp "$file" "$sources/"; fi
done
# Keep the regular Ubuntu 22.04 list as well as the 24.04 deb822 format.
options=(-o "Dir::Etc::sourceparts=$sources" -o Acquire::Retries=3)
sudo apt-get "${options[@]}" update -qq
sudo apt-get "${options[@]}" install -y --no-install-recommends "$@"
