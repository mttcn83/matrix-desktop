#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
mkdir -p dist/song
stage=$(mktemp -d dist/song/ctc.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
"${CC:-cc}" -O3 -std=c11 -fPIC -fvisibility=hidden -ffp-contract=off -shared -s \
    -Wall -Wextra -Werror -Wl,-z,relro,-z,now -o "$stage/pico_ctc.so" singing/ctc.c
mv -- "$stage/pico_ctc.so" dist/song/pico_ctc.so
