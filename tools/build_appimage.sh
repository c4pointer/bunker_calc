#!/usr/bin/env bash
# Build the Linux package dist/bunkercalc-<version>-x86_64.AppImage in Docker.
#
# Usage:
#   tools/build_appimage.sh          build
#   tools/build_appimage.sh test     start the package in a clean system
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=$ROOT/dist
mkdir -p "$OUT"

if [ "${1:-build}" = test ]; then
  docker build -q -t bunkercalc-appimage-test -f "$ROOT/tools/appimage/Dockerfile.test" \
    "$ROOT/tools/appimage" >/dev/null
  exec docker run --rm --network none -v "$OUT":/out:ro bunkercalc-appimage-test
fi

docker build -t bunkercalc-appimage -f "$ROOT/tools/appimage/Dockerfile" "$ROOT/tools/appimage"
git -C "$ROOT" ls-files main.py bunkercalc tools/appimage > "$OUT/files.txt"
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$ROOT":/src:ro -v "$OUT":/out bunkercalc-appimage bash /src/tools/appimage/inside.sh
rm "$OUT/files.txt"
ls -l "$OUT"
