#!/usr/bin/env bash
# Run this from the extracted corresponding source, with no source downloads.
set -euo pipefail
cd -- "$(dirname -- "$0")/readsb"
# Keep the Makefile's version detection from finding an unrelated parent checkout.
export GIT_CEILING_DIRECTORIES="$(dirname "$PWD")"
make -j2 DISABLE_INTERACTIVE=yes RTLSDR=no readsb
strip --strip-unneeded readsb
