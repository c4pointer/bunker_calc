<p align="center">
  <img src="docs/images/banner.png" alt="BunkerCalc: from tank soundings to metric tons, offline, on your phone">
</p>

<p align="center">
  <a href="https://github.com/c4pointer/bunker_calc/releases/latest"><img src="https://img.shields.io/github/v/release/c4pointer/bunker_calc?label=release&color=FFB300" alt="Latest release"></a>
  <a href="https://github.com/c4pointer/bunker_calc/actions/workflows/build.yml"><img src="https://github.com/c4pointer/bunker_calc/actions/workflows/build.yml/badge.svg?branch=main" alt="Build"></a>
  <img src="https://img.shields.io/badge/Android-7%2B-3DDC84?logo=android&logoColor=white" alt="Android 7 or newer">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="License: MIT"></a>
  <a href="https://odoo-dev.org"><img src="https://img.shields.io/badge/developer-odoo--dev.org-16324A" alt="Developer: odoo-dev.org"></a>
</p>

# BunkerCalc

Fuel sounding calculator for marine engineers. Enter the sounding of a tank,
the temperature and the density, and get the volume and the mass in metric
tons. The app remembers every tank, adds up what is on board, and makes the
bunker report. It needs no internet connection, except to look for updates.

**[Download the latest version](https://github.com/c4pointer/bunker_calc/releases/latest)**:
open the APK on a 64-bit ARM phone with Android 7 or newer. Later versions are
installed from inside the app: Settings, *Check for updates*.

**Linux:** download the `.AppImage` file, allow it to run and start it. It works
on 64-bit PCs with Ubuntu 22.04 or another system of the same age or newer:

```
chmod +x bunkercalc-*-x86_64.AppImage
./bunkercalc-*-x86_64.AppImage
```

Nothing is installed; the data is kept in `~/.config/bunkercalc`. A new version
is a new file, the app only tells you about it. Readings can be typed on the
keyboard: Tab goes to the next field, Enter saves. The phone and the computer
keep separate data; a vessel with its tanks and tables can be moved as a file,
readings cannot.

## A look at the app

<table>
  <tr>
    <td align="center" valign="top" width="33%">
      <b>All tanks at a glance</b><br><br>
      <img src="docs/images/home.png" alt="Fuel on board and the list of tanks"><br>
      Totals per fuel, and the last reading of every tank
    </td>
    <td align="center" valign="top" width="33%">
      <b>One fuel only</b><br><br>
      <img src="docs/images/home_filter.png" alt="Only the MDO tanks are shown"><br>
      Tap a fuel to see its tanks, tap again for all
    </td>
    <td align="center" valign="top" width="33%">
      <b>Sounding to mass</b><br><br>
      <img src="docs/images/tank.png" alt="Keypad with sounding, temperature and density"><br>
      The result changes while you type
    </td>
  </tr>
  <tr>
    <td align="center" valign="top" width="33%">
      <b>Ullage</b><br><br>
      <img src="docs/images/tank_ullage.png" alt="Level entered as ullage"><br>
      Tap the level field to switch from sounding
    </td>
    <td align="center" valign="top" width="33%">
      <b>Your own tank tables</b><br><br>
      <img src="docs/images/import.png" alt="Preview of an imported table"><br>
      Excel or CSV, checked in a preview before saving
    </td>
    <td align="center" valign="top" width="33%">
      <b>Report details</b><br><br>
      <img src="docs/images/report_details.png" alt="Port, voyage, date and officer"><br>
      Port, voyage and officer, all optional
    </td>
  </tr>
</table>

### The bunker report

PDF, Excel or CSV, made on the phone, with totals per fuel and a line for the
signature.

![Bunker report as PDF](docs/images/report.png)

<sub>The vessel names, readings and officer in these pictures are made up.</sub>

## What it does

- **Sounding tables with interpolation.** Levels do not have to be whole
  centimetres, and tables with several trim columns are interpolated between
  the columns.
- **Sounding or ullage.** Sounding = max height - ullage. The max height is the
  end of the table unless set in the tank settings.
- **Direct-volume tanks** for service and settling tanks read from a gauge.
- **Any tank table can be imported** from CSV, TSV, TXT or XLSX. The importer
  finds the numbers on its own: any common delimiter, decimal point or comma,
  title lines, units in mm / cm / m, one volume column or one column per trim.
- **Vessels are files.** Export a vessel with all tanks and tables and import
  it on another phone. Databases of BunkerCalc 1.x (`.db`) can be imported too.
- **Fuels and lubricating oils are configurable**, HFO and MDO are there from
  the start.
- **Every tank keeps** its own density and the history of its readings.
- **Trends**: fuel on board over time, consumption per day and the tanks the fuel
  left from, worked out from the saved readings.
- **Your data stays on the phone**, in the private storage of the app, and
  survives updates. Nothing is sent anywhere unless you share a file.

## The calculation

> BunkerCalc is an aid. Check the results against the approved sounding tables
> and procedures of your vessel.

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

## For developers

Built with [Kivy](https://kivy.org) and
[KivyMD](https://kivymd.readthedocs.io), packaged for Android with Buildozer.

### Project layout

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

### Build the Linux package

```
tools/build_appimage.sh        # dist/bunkercalc-<version>-x86_64.AppImage
tools/build_appimage.sh test   # starts it in a clean container
```

It needs Docker only. The packages inside are pinned in
`tools/appimage/requirements.txt`, written by `tools/appimage/lock.sh`.

### Run from the source code

```
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python main.py
```

KivyMD 2.0 depends on `pycairo`, which needs the cairo headers
(`sudo apt install libcairo2-dev pkg-config` on Debian/Ubuntu).

### Tests

```
.venv/bin/python -m pytest
```

The UI tests drive the real app and need OpenGL: one goes through the main
flows, the other looks for cut-off text at phone pixel densities and font
sizes. They run without a display through the SDL offscreen driver:

```
BUNKERCALC_UI_TESTS=1 SDL_VIDEODRIVER=offscreen .venv/bin/python -m pytest tests/test_ui_smoke.py tests/test_ui_layout.py tests/test_chart.py
```

`tools/screenshot.py` renders every screen to PNG the same way, and
`tools/readme_images.py` makes the pictures of this page from them.

### Build the APK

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

#### Test the APK in an emulator

With KVM available the APK can be tried without a phone:

```
APP_ANDROID_ARCHS=x86_64 tools/build_apk.sh debug
tools/emulator.sh setup     # once: downloads the emulator and Android 14
tools/emulator.sh start
tools/emulator.sh install
tools/emulator.sh run
tools/emulator.sh shot /tmp/screen.png
```

#### Releasing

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

## Contributing

Bug reports, ideas and fixes are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).
Please report security problems privately, as described in
[SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)

## Developer

Made by **Oleg Zubak**, [odoo-dev.org](https://odoo-dev.org).
Questions and ideas: [open an issue](https://github.com/c4pointer/bunker_calc/issues)
or write to c4point@gmail.com.
