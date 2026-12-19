"""Fail when an APK contains something that must not be shipped.

That is the launcher entry of python-for-android (see p4a_hook.py) and native
libraries that Android cannot load.

python-for-android installs Python packages with the pip of the build
machine, which may pick a desktop Linux wheel. Such an APK builds and starts
fine and only fails when the library is first used.

Usage: python tools/check_apk.py FILE.apk
"""

import io
import sys
import tarfile
import zipfile

# Names of desktop glibc libraries; Android has them without a version.
DESKTOP = (b"libc.so.6\0", b"libm.so.6\0", b"libpthread.so.0\0", b"libstdc++.so.6\0")
MACHINES = {"arm64-v8a": 183, "armeabi-v7a": 40, "x86_64": 62, "x86": 3}


def is_desktop_library(data: bytes) -> bool:
    return data[:4] == b"\x7fELF" and any(name in data for name in DESKTOP)


def libraries(apk: zipfile.ZipFile):
    """Yield ``(abi, name, content)`` of every native library in the APK."""
    for name in apk.namelist():
        if not name.startswith("lib/"):
            continue
        abi, data = name.split("/")[1], apk.read(name)
        if data[:4] == b"\x7fELF":
            yield abi, name, data
        elif name.endswith("libpybundle.so"):  # an archive in disguise
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as bundle:
                for member in bundle:
                    if member.isfile() and ".so" in member.name:
                        yield abi, member.name, bundle.extractfile(member).read()


def main() -> int:
    count, bad = 0, []
    with zipfile.ZipFile(sys.argv[1]) as apk:
        for name in apk.namelist():
            if name.endswith(".dex") and b"org.kivy.LAUNCH" in apk.read(name):
                bad.append(f"{name}: other apps could start their own code in this app")
        for abi, name, data in libraries(apk):
            count += 1
            if data[:4] != b"\x7fELF":
                continue
            if int.from_bytes(data[18:20], "little") != MACHINES.get(abi):
                bad.append(f"{name}: built for another processor than {abi}")
            elif is_desktop_library(data):
                bad.append(f"{name}: a desktop Linux library")
    for problem in bad:
        print(f"::error::{problem}")
    print(f"{count} native libraries checked, {len(bad)} problem(s)")
    return 1 if bad or not count else 0


if __name__ == "__main__":
    sys.exit(main())
