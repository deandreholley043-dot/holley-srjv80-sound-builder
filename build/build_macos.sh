#!/usr/bin/env bash
# Builds and tests one DMG for the CPU it runs on. The app is ad-hoc signed only, not notarized.
set -euo pipefail
cd "$(dirname "$0")/.."; PY=${PYTHON:-python3}
[ "$(uname -m)" = arm64 ] && N=Apple_Silicon || N=Intel
OUT=dist/Holley_SRJV80_Sound_Builder_macOS_$N.dmg
"$PY" -m PyInstaller --noconfirm --clean --distpath dist --workpath work build/app.spec
APP="dist/Holley SR-JV80 Sound Builder.app"; codesign --verify --deep "$APP"
rm -rf work/dmg "$OUT"; mkdir -p work/dmg; ditto "$APP" "work/dmg/$(basename "$APP")"; ln -s /Applications work/dmg/Applications
for i in 1 2 3; do hdiutil create -volname "Holley Sound Builder" -srcfolder work/dmg -ov -format UDZO "$OUT" && break; [ $i = 3 ] && exit 1; sleep 5; done
M=$(mktemp -d); hdiutil attach "$OUT" -nobrowse -readonly -mountpoint "$M"; trap 'hdiutil detach "$M" -force' EXIT
"$M/$(basename "$APP")/Contents/MacOS/holley-sound-builder" --self-test "$PWD/dist/self-test-macos-$N.json"; cat "dist/self-test-macos-$N.json"
rm -rf "$APP" "dist/Holley Sound Builder"; (cd dist && shasum -a 256 "$(basename "$OUT")" > "$(basename "$OUT").sha256")
