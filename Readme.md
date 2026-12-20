# BunkerCalc

Fuel sounding calculator for marine engineers. Enter the sounding of a tank,
the fuel temperature and density, and get the volume and the mass in metric
tons. The app keeps the latest reading of every tank and shows the fuel on
board per fuel grade.

Built with [Kivy](https://kivy.org) and [KivyMD](https://kivymd.readthedocs.io),
packaged for Android with Buildozer.

![Screens](docs/screenshots/overview.png)

## Install

Download the APK from the
[latest release](https://github.com/c4pointer/bunker_calc/releases/latest) and
open it on a 64-bit ARM phone with Android 7 or newer. Later versions are
installed from inside the app: Settings, *Check for updates*.

## What it does

- **Sounding tables with interpolation.** Levels do not have to be whole
  centimetres, and tables with several trim columns are interpolated between
  the columns.
- **Sounding or ullage.** Tap the level field to switch; sounding = max height -
  ullage. The max height is the end of the table unless set in the tank settings.
- **Direct-volume tanks** for service and settling tanks read from a gauge.
- **Any tank table can be imported** from CSV, TSV, TXT or XLSX. The importer
  finds the numeric block on its own: any common delimiter, decimal point or
  comma, title lines, units in mm / cm / m, sounding or ullage, one volume
  column or one column per trim. A preview is shown before anything is saved.
- **Vessels are files.** Export a vessel with all tanks and tables and import
  it on another phone. Databases of BunkerCalc 1.x (`.db`) can be imported too.
- **Fuels and lubricating oils are configurable** (HFO and MDO out of the box).
  Tap one at the top of the tank list to see only its tanks.
- **Reading history** per tank.
- **Bunker report** as PDF, Excel or CSV with every tank, totals per fuel and a
  grand total, made offline on the phone.
- **In-app updates** from GitHub Releases. Data lives in the app's private
  storage and survives updates.

## The calculation

Volume is corrected to 15 °C with the generalized products equation of
ASTM D1250-80 / API MPMS 11.1, Table 54B:

```
alpha = K0 / rho15^2 + K1 / rho15
VCF   = exp(-alpha * dT * (1 + 0.8 * alpha * dT)),   dT = t - 15
MT    = V_observed * VCF * (rho15 - 0.0011)
```

`rho15` is the density at 15 °C in kg/m3, and 0.0011 t/m3 converts density in
vacuum to density in air. The constants `K0`, `K1` depend on the product group
(for fuel oils `K0 = 186.9696`, `K1 = 0.4862`). Lubricating oils use Table 54D,
`alpha = 0.6278 / rho15`. See `bunkercalc/core/vcf.py`.

## Project layout

```
main.py                 entry point
bunkercalc/core         calculation, table lookup, report (no Kivy imports)
bunkercalc/data         SQLite storage, vessel files, table import
bunkercalc/services     file access, update check, APK installer
bunkercalc/ui           screens (Python) and their layout (kv)
bunkercalc/assets       icon and the bundled vessels
tests                   unit tests and a UI smoke test
tools                   build, screenshot and conversion scripts
```

## Run on a desktop

```
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python main.py
```

KivyMD 2.0 depends on `pycairo`, which needs the cairo headers
(`sudo apt install libcairo2-dev pkg-config` on Debian/Ubuntu).

## Tests

```
.venv/bin/python -m pytest
```

The UI smoke test drives the real app and needs OpenGL. It runs without a
display through the SDL offscreen driver:

```
BUNKERCALC_UI_TESTS=1 SDL_VIDEODRIVER=offscreen .venv/bin/python -m pytest tests/test_ui_smoke.py
```

`tools/screenshot.py` renders every screen to PNG the same way.

## Build the APK

GitHub Actions (workflow `Build`) runs the tests and builds a debug APK on
every push, and publishes a signed release for every `v*` tag. A tag
containing a dash, for example `v2.0.0-beta.1`, becomes a pre-release. Only
tagged builds can update an installed app; debug builds are signed with a
throw-away key.

To build locally you only need Docker:

```
tools/build_apk.sh debug                          # arm64-v8a, for phones
APP_ANDROID_ARCHS=x86_64 tools/build_apk.sh debug # for the emulator
```

The first build downloads the Android SDK and NDK into
`~/.cache/bunkercalc-build`, later builds reuse them. The APK lands in `bin/`.

### Test the APK in an emulator

With KVM available the APK can be tried without a phone:

```
APP_ANDROID_ARCHS=x86_64 tools/build_apk.sh debug
tools/emulator.sh setup     # once: downloads the emulator and Android 14
tools/emulator.sh start
tools/emulator.sh install
tools/emulator.sh run
tools/emulator.sh shot /tmp/screen.png
```

### Releasing

1. Set `__version__` in `bunkercalc/__init__.py`.
2. Set `android.numeric_version` in `buildozer.spec` to the output of
   `python tools/version_code.py` (a test fails if they differ).
3. Describe the release in `RELEASE_NOTES.md`; the app shows it before updating.
4. Commit, tag `v<version>` and push the tag.

Android only installs an update over an existing app when it is signed with
the same key and has a higher version code, so release builds need the
keystore. The release job reads it from the secrets `KEYSTORE_B64`,
`KEYSTORE_PASSWORD` and `KEY_ALIAS` of the `release` environment. Only the
signing job sees them; the job that builds the APK does not.

## Contact

Oleg Zubak, c4point@gmail.com
