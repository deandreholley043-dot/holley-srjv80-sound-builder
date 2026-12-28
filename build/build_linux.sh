#!/usr/bin/env bash
# Builds and tests the AppImage. System needs: libportaudio2 and the Qt xcb libraries (see the workflow).
set -euo pipefail
cd "$(dirname "$0")/.."; PY=${PYTHON:-python3}; OUT=dist/Holley_SRJV80_Sound_Builder_Linux_x86_64.AppImage
"$PY" -m PyInstaller --noconfirm --clean --distpath dist --workpath work build/app.spec
A=work/AppDir; rm -rf "$A"; mkdir -p "$A/usr"; cp -r "dist/Holley Sound Builder" "$A/usr/app"
cp holley/assets/icon.png "$A/holley.png"; cp holley/assets/icon.png "$A/.DirIcon"
printf '[Desktop Entry]\nType=Application\nName=Holley SR-JV80 Sound Builder\nExec=holley-sound-builder\nIcon=holley\nCategories=AudioVideo;Audio;\nTerminal=false\n' > "$A/holley.desktop"
printf '#!/bin/sh\nexec "$(dirname "$(readlink -f "$0")")/usr/app/holley-sound-builder" "$@"\n' > "$A/AppRun"; chmod +x "$A/AppRun"
T=work/appimagetool; R=work/runtime
[ -s $T ] || curl -fsSL -o $T https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
[ -s $R ] || curl -fsSL -o $R https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64
chmod +x $T; ARCH=x86_64 $T --appimage-extract-and-run --no-appstream --runtime-file $R "$A" "$OUT"
rm -rf "dist/Holley Sound Builder"
QT_QPA_PLATFORM=offscreen timeout 180 "$OUT" --appimage-extract-and-run --self-test dist/self-test-linux-x86_64.json; cat dist/self-test-linux-x86_64.json
(cd dist && sha256sum "$(basename "$OUT")" > "$(basename "$OUT").sha256")
