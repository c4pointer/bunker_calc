#!/usr/bin/env bash
# Build the Android APK inside the official Buildozer container.
#
# Usage:
#   tools/build_apk.sh [debug|release]
#
# Environment:
#   APP_ANDROID_ARCHS       override target ABIs, e.g. "x86_64" for the emulator
#   BUNKERCALC_BUILD_CACHE  where the SDK/NDK and build trees are kept
#   BUNKERCALC_KEYSTORE     keystore file used by "release" builds
#   P4A_RELEASE_KEYSTORE_PASSWD, P4A_RELEASE_KEYALIAS_PASSWD, P4A_RELEASE_KEYALIAS
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
CACHE=${BUNKERCALC_BUILD_CACHE:-$HOME/.cache/bunkercalc-build}
MODE=${1:-debug}
IMAGE=${BUILDOZER_IMAGE:-bunkercalc-build:latest}

mkdir -p "$CACHE/global" "$CACHE/project" "$CACHE/dot-android" "$ROOT/bin"

if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  docker build -t "$IMAGE" -f "$ROOT/tools/Dockerfile.build" \
    --build-arg HOST_UID="$(id -u)" --build-arg HOST_GID="$(id -g)" "$ROOT/tools"
fi

# Put the app together anew from the compiled parts, which stay cached.
# python-for-android would keep packages that were removed from the
# requirements, and creating its helper virtualenv over an old one breaks it.
rm -rf "$CACHE"/project/android/platform/build-*/{dists,build/venv,build/python-installs}

args=(
  --rm
  -v "$ROOT":/home/user/hostcwd
  -v "$CACHE/global":/home/user/.buildozer
  -v "$CACHE/project":/home/user/hostcwd/.buildozer
  # Keeps the debug signing key, so debug builds can update each other. Gradle
  # looks for it in Java's user.home, which ignores $HOME, hence the variable.
  -v "$CACHE/dot-android":/home/user/.android
  -e ANDROID_USER_HOME=/home/user/.android
)
[ -n "${APP_ANDROID_ARCHS:-}" ] && args+=(-e "APP_ANDROID_ARCHS=$APP_ANDROID_ARCHS")

if [ "$MODE" = "release" ]; then
  : "${BUNKERCALC_KEYSTORE:?set BUNKERCALC_KEYSTORE to the release keystore file}"
  args+=(
    -v "$BUNKERCALC_KEYSTORE":/home/user/release.keystore:ro
    -e P4A_RELEASE_KEYSTORE=/home/user/release.keystore
    -e P4A_RELEASE_KEYSTORE_PASSWD
    -e P4A_RELEASE_KEYALIAS_PASSWD
    -e P4A_RELEASE_KEYALIAS
  )
fi

docker run "${args[@]}" "$IMAGE" android "$MODE"
python3 "$ROOT/tools/check_apk.py" "$(ls -t "$ROOT"/bin/*-"$MODE"*.apk | head -n 1)"
