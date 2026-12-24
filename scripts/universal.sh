#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p build/cross 交付
stage=$(mktemp -d "$PWD/build/cross/mac.XXXXXX")
trap 'rm -rf "$stage"' EXIT
.venv/bin/python -m pip download --no-deps --only-binary=:all: --platform macosx_13_0_arm64 -d "$stage" $(.venv/bin/python -m pip list --format=freeze |grep -Ei '^(psycopg-binary|wcwidth|cffi)==')
cp -R .venv "$stage/env"
for wheel in "$stage"/*.whl; do unzip -qo "$wheel" -d "$stage/arm"; done
cd "$stage/arm"
find . \( -name '*.so' -o -name '*.dylib' \) | while read -r f; do
    dest="$stage/env/lib/python3.13/site-packages/$f"
    lipo -create "$dest" "$f" -output "$dest.fat"
    mv "$dest.fat" "$dest"
done
cd - >/dev/null
"$stage/env/bin/python" scripts/build.py --universal
app="dist/$(cat dist/universal-path.txt)/帆搭运维.app"
ditto -c -k --keepParent "$app" "$stage/build.zip"
ditto -x -k "$stage/build.zip" "$stage"
app="$stage/帆搭运维.app"
codesign --verify --deep --strict "$app"
find "$app" -type f -print0 | xargs -0 file | grep ": *Mach-O" | cut -d: -f1 | while read -r f; do lipo "$f" -verify_arch x86_64 arm64; done
QT_QPA_PLATFORM=offscreen JL_HOME="$stage/smoke" "$app/Contents/MacOS/帆搭运维" --smoke-test
test -s "$stage/smoke/drivers.txt"
mv "$stage/build.zip" 交付/帆搭运维-macOS-universal2.zip
.venv/bin/python scripts/dmg.py
