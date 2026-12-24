#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
app="帆搭运维.app"
zip="交付/帆搭运维-macOS-x86_64.zip"
mkdir -p 交付
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT
ditto -c -k --keepParent "dist/最新版本/$app" "$temp/build.zip"
ditto -x -k "$temp/build.zip" "$temp"
codesign --verify --deep --strict "$temp/$app"
QT_QPA_PLATFORM=offscreen JL_HOME="$temp/smoke" "$temp/$app/Contents/MacOS/帆搭运维" --smoke-test
test -s "$temp/smoke/drivers.txt"
cp "$temp/smoke/smoke.png" 开发日志/运行截图/首次启动.png
mv "$temp/build.zip" "$zip"
.venv/bin/python scripts/dmg.py --arch x86_64
