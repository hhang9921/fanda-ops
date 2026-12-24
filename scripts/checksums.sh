#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
set -- 交付/帆搭运维-*.zip
for image in 交付/帆搭运维-*.dmg; do
    if [ -f "$image" ]; then set -- "$@" "$image"; fi
done
shasum -a 256 "$@" > 交付/帆搭运维-SHA256.txt
shasum -a 256 -c 交付/帆搭运维-SHA256.txt
