#!/bin/sh
# Start from a terminal or choose "Run in Terminal" on a Linux desktop.
set -eu
cd "$(dirname "$0")"
printf '%s\n' 'ADS-B Platform  |  Beta 4.2  |  Receiver setup'
if [ "$(id -u)" = 0 ]; then
    echo 'Open this installer as your regular Linux account.' >&2
    exit 1
fi
ready() {
    python3 -I -B -c "import sys,sqlite3,zlib,zoneinfo; zoneinfo.ZoneInfo('UTC'); sys.exit(int(sys.version_info < (3,10)))" >/dev/null 2>&1
}
if ! ready; then
    if [ -r /etc/os-release ]; then . /etc/os-release; fi
    case "${ID:-}" in
        ubuntu|debian)
            echo 'Linux needs Python 3.10+, SQLite, zlib and time zone data.'
            printf 'Use sudo and APT to install the runtime packages? [y/N] '
            read -r answer || exit 1
            case "$answer" in
                y|Y) sudo apt-get update && sudo apt-get install -y --no-install-recommends python3 tzdata zlib1g libzstd1 ;;
                *) exit 0 ;;
            esac ;;
    esac
    if ! ready; then
        echo 'Use Python 3.10 or newer with SQLite, time zone data and zlib.' >&2
        exit 1
    fi
fi
exec python3 -I -B -u linux/install.py
