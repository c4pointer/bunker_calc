[app]

title = BunkerCalc
package.name = bunkercalc
package.domain = org.c4pointer

source.dir = .
source.include_exts = py,kv,png,json,ttf
source.exclude_dirs = tests, tools, bin, dist, venv, .venv, output, docs, .github, .buildozer, .idea, .pytest_cache
source.exclude_patterns = *.db,*.md,Dockerfile

# The human readable version lives in the package; tests keep
# android.numeric_version below in sync with it (see tools/version_code.py).
version.regex = __version__ = ['"](.*)['"]
version.filename = %(source.dir)s/bunkercalc/__init__.py

# Pillow is left out as well: nothing in the app needs it, and python-for-
# android only has a version with known vulnerabilities.
# kivymd pulls materialshapes/pycairo only for MDLoadingIndicator, which the
# app does not use, so they are left out on purpose.
requirements = python3,kivy,kivymd==2.0.0,materialyoucolor==3.0.4,asynckivy==0.6.4,asyncgui==0.6.3,sqlite3,openssl,certifi==2026.11.20,pyjnius,android,androidstorage4kivy==0.1.1,openpyxl==3.1.5,et_xmlfile==2.0.0,fpdf2==2.9.0,fonttools==4.69.1

icon.filename = %(source.dir)s/bunkercalc/assets/icon.png
presplash.filename = %(source.dir)s/bunkercalc/assets/presplash.png
# Played by Android itself while Python starts (tools/make_splash.py).
android.presplash_lottie = bunkercalc/assets/presplash.json
android.presplash_color = #0E1B2A

orientation = portrait
fullscreen = 0

#
# Android
#
# WRITE_EXTERNAL_STORAGE is only needed (and only requested) before Android 10,
# where exported files cannot go through MediaStore.
android.permissions = INTERNET,REQUEST_INSTALL_PACKAGES,(name=android.permission.WRITE_EXTERNAL_STORAGE;maxSdkVersion=28)
android.api = 34
android.minapi = 24
android.ndk_api = 24
android.ndk = 28c
android.accept_sdk_license = True
# One ABI only: with several, python-for-android v2026.05.09 re-creates its
# helper virtualenv over an upgraded pip and breaks it. arm64-v8a covers every
# phone made since about 2017.
android.archs = arm64-v8a
android.enable_androidx = True
# Readings are not copied to the user's Google account. The unpacked program
# is above the size limit of these backups anyway.
android.allow_backup = False
android.release_artifact = apk
android.debug_artifact = apk
# MAJOR*1000000 + MINOR*10000 + PATCH*100 + pre-release number (99 = final).
android.numeric_version = 2010002
# The in-app updater receives PackageInstaller callbacks through onNewIntent.
android.manifest.launch_mode = singleTop
android.logcat_filters = *:S python:D

p4a.branch = v2026.05.09
# Removes desktop Linux libraries that pip may have installed.
p4a.hook = tools/p4a_hook.py

[buildozer]
log_level = 2
warn_on_root = 0
