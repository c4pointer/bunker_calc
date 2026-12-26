#!/usr/bin/env bash
# Start the newest package and wait until it has drawn its first screen.
set -euo pipefail
if command -v python3 >/dev/null; then echo "this system is not clean"; exit 1; fi
export HOME=/tmp/home  # without ~/.config, as on a new account
mkdir "$HOME"
package=$(ls -t /out/*.AppImage | head -n 1)
(cd /out && sha256sum --check --quiet "$(basename "$package").sha256")
xvfb-run --auto-servernum --server-args "-screen 0 1280x900x24" \
  "$package" --appimage-extract-and-run > /tmp/log 2>&1 &
db=$HOME/.config/bunkercalc/bunkercalc.db
for _ in $(seq 60); do
  sleep 1
  # The app clears this counter once the first screen is on the display.
  state=$(sqlite3 "$db" "SELECT value FROM setting WHERE key = 'unfinished_starts'" 2>/dev/null || true)
  if [ "$state" = 0 ]; then
    tanks=$(sqlite3 "$db" "SELECT COUNT(*) FROM tank")
    echo "$(basename "$package") started, $tanks tanks in the bundled vessels"
    [ "$tanks" -gt 0 ]
    exit
  fi
done
echo "The package did not start:"
tail -n 40 /tmp/log
exit 1
