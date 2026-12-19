"""Make Buildozer 1.6.0 ignore pre-release Android build-tools.

Buildozer installs the newest build-tools listed by sdkmanager. When the
newest entry is a release candidate ("build-tools;38.0.0-rc2") it normalizes
the name to "38.0.0rc2", sdkmanager cannot find that package and the build
stops with "Aidl not found". Skipping pre-releases makes it pick the newest
stable version instead.

Run with the Python interpreter Buildozer is installed in. Safe to run twice.
"""

import sys
from pathlib import Path

import buildozer.targets.android as target

OLD = "            build_tools_versions.append(parse(version))\n"
NEW = (
    "            if parse(version).is_prerelease:\n"
    "                continue\n"
    "            build_tools_versions.append(parse(version))\n"
)


def main() -> int:
    path = Path(target.__file__)
    source = path.read_text(encoding="utf-8")
    if NEW in source:
        print(f"{path}: already patched")
        return 0
    if OLD not in source:
        print(f"{path}: unexpected source, nothing patched", file=sys.stderr)
        return 1
    path.write_text(source.replace(OLD, NEW), encoding="utf-8")
    print(f"{path}: patched")
    return 0


if __name__ == "__main__":
    sys.exit(main())
