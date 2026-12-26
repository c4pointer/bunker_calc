#!/usr/bin/env bash
# Runs in the build container: /src is the project (read-only), /out the result.
set -euo pipefail
export HOME=/tmp/home KIVY_NO_ARGS=1 KIVY_NO_CONSOLELOG=1
mkdir -p "$HOME" /tmp/build
cd /tmp/build
# Only what git knows, so no local file can slip into the package.
tar -C /src -cf - -T /out/files.txt | tar -xf -
/opt/venv/bin/pyinstaller --noconfirm --log-level WARN \
  --distpath /tmp/dist --workpath /tmp/work tools/appimage/bunkercalc.spec

version=$(/opt/venv/bin/python -c "import bunkercalc; print(bunkercalc.__version__)")
app=/tmp/AppDir
mkdir -p "$app/usr"
mv /tmp/dist/bunkercalc "$app/usr/bin"
ln -s usr/bin/bunkercalc "$app/AppRun"
cp tools/appimage/bunkercalc.desktop "$app/"
cp bunkercalc/assets/icon.png "$app/bunkercalc.png"
ln -s bunkercalc.png "$app/.DirIcon"

name="bunkercalc-$version-x86_64.AppImage"
ARCH=x86_64 VERSION="$version" /opt/appimagetool --appimage-extract-and-run \
  --no-appstream --runtime-file /opt/runtime "$app" "/out/$name"
cd /out
sha256sum "$name" > "$name.sha256"
