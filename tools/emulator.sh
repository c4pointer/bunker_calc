#!/usr/bin/env bash
# Run the APK in a headless Android emulator (needs KVM and Docker).
#
# Usage:
#   tools/emulator.sh setup            download the emulator and an Android 14 image
#   tools/emulator.sh start            boot the emulator and wait until it is ready
#   tools/emulator.sh install [APK]    install an APK (default: newest in bin/)
#   tools/emulator.sh run              start the app
#   tools/emulator.sh shot FILE.png    save a screenshot
#   tools/emulator.sh log              show the app's Python log
#   tools/emulator.sh stop             shut the emulator down
#
# EMULATOR_GPU=host renders on the graphics card instead of the CPU.
#
# Build an emulator APK first: APP_ANDROID_ARCHS=x86_64 tools/build_apk.sh debug
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
CACHE=${BUNKERCALC_BUILD_CACHE:-$HOME/.cache/bunkercalc-build}
SDK=$CACHE/emulator-sdk
AVD_HOME=$CACHE/avd
AVD=bunkercalc
IMAGE_PACKAGE="system-images;android-34;default;x86_64"
PACKAGE=org.c4pointer.bunkercalc
ADB=$SDK/platform-tools/adb  # always with -e: never touch a connected phone

setup() {
  mkdir -p "$SDK" "$AVD_HOME/$AVD.avd"
  # sdkmanager needs Java 17, so it runs inside the build image.
  docker run --rm --entrypoint bash \
    -v "$CACHE/global":/home/user/.buildozer:ro -v "$SDK":/sdk \
    "${BUILDOZER_IMAGE:-bunkercalc-build:latest}" -c '
      manager=/home/user/.buildozer/android/platform/android-sdk/tools/bin/sdkmanager
      yes | $manager --sdk_root=/sdk --licenses >/dev/null
      $manager --sdk_root=/sdk platform-tools emulator "'"$IMAGE_PACKAGE"'"'
  cat > "$AVD_HOME/$AVD.ini" <<INI
avd.ini.encoding=UTF-8
path=$AVD_HOME/$AVD.avd
target=android-34
INI
  cat > "$AVD_HOME/$AVD.avd/config.ini" <<INI
AvdId=$AVD
PlayStore.enabled=false
abi.type=x86_64
avd.ini.displayname=$AVD
avd.ini.encoding=UTF-8
disk.dataPartition.size=2G
hw.cpu.arch=x86_64
hw.cpu.ncore=4
hw.gpu.enabled=yes
hw.gpu.mode=swiftshader_indirect
hw.keyboard=yes
hw.lcd.density=420
hw.lcd.height=2340
hw.lcd.width=1080
hw.ramSize=3072
hw.sdCard=no
image.sysdir.1=system-images/android-34/default/x86_64/
tag.display=Default
tag.id=default
INI
}

start() {
  ANDROID_SDK_ROOT=$SDK ANDROID_HOME=$SDK ANDROID_AVD_HOME=$AVD_HOME \
    nohup "$SDK/emulator/emulator" -avd "$AVD" -no-window -no-audio -no-boot-anim \
    -no-snapshot -gpu "${EMULATOR_GPU:-swiftshader_indirect}" > "$CACHE/emulator.log" 2>&1 &
  "$ADB" -e wait-for-device
  until [ "$("$ADB" -e shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ]; do
    sleep 2
  done
  echo "emulator is ready"
}

case "${1:-}" in
  setup) setup ;;
  start) start ;;
  install) "$ADB" -e install -r "${2:-$(ls -t "$ROOT"/bin/*.apk | head -n 1)}" ;;
  run) "$ADB" -e shell monkey -p "$PACKAGE" -c android.intent.category.LAUNCHER 1 >/dev/null ;;
  shot) "$ADB" -e exec-out screencap -p > "${2:?output file}" ;;
  log) "$ADB" -e logcat -d -s python:V ;;
  stop) "$ADB" -e emu kill ;;
  *) sed -n '2,15p' "$0"; exit 1 ;;
esac
