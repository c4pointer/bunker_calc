#!/usr/bin/env bash
# Write requirements.txt with the exact versions and checksums of all packages.
set -euo pipefail
cd "$(dirname "$0")"
# materialshapes and pycairo are only needed by a KivyMD widget the app does
# not use, and pycairo would have to be compiled.
uv pip compile requirements.in --output-file requirements.txt --quiet \
  --python-version 3.13 --python-platform x86_64-manylinux_2_35 --generate-hashes \
  --no-emit-package materialshapes --no-emit-package pycairo \
  --custom-compile-command tools/appimage/lock.sh
