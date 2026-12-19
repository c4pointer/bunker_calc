"""python-for-android hook: clean the app up before the APK is packed.

Launcher entry: the activity of python-for-android runs a program from any
folder named in an "org.kivy.LAUNCH" intent. Every app on the phone could use
that to run its own code with the data and permissions of BunkerCalc, so the
entry is cut out.

Desktop libraries:
Packages installed with the build machine's pip may bring accelerators built
for desktop Linux. Android cannot load them, and Python prefers them to the
plain module next to them, so the import fails on the phone. Without the
library the plain module is used.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_apk import is_desktop_library  # noqa: E402


LAUNCH_CHECK = 'getIntent().getAction().equals("org.kivy.LAUNCH")'


def strip_desktop_libraries(folder: Path) -> list[str]:
    """Delete them below ``folder``; fail if one has no plain Python twin."""
    removed, stuck = [], []
    for path in sorted(folder.rglob("*.so")):
        if not is_desktop_library(path.read_bytes()):
            continue
        twin = path.with_name(path.name.split(".")[0])
        replaceable = any(twin.with_suffix(end).exists() for end in (".pyc", ".py"))
        # mypyc keeps shared code in one module that only its libraries use.
        if replaceable or path.name.split(".")[0].endswith("__mypyc"):
            removed.append(path)
        else:
            stuck.append(str(path.relative_to(folder)))
    if stuck:
        raise SystemExit(f"Desktop libraries without a Python version: {stuck}")
    for path in removed:
        path.unlink()
    return [str(path.relative_to(folder)) for path in removed]


def remove_launcher_entry(sources: Path) -> None:
    """Make the activity always start the packed program."""
    activity = sources / "org" / "kivy" / "android" / "PythonActivity.java"
    code = activity.read_text(encoding="utf-8")
    if LAUNCH_CHECK in code:
        code = code.replace(LAUNCH_CHECK, "false")
    elif "org.kivy.LAUNCH" in code or "boolean mAppConfirmedActive" not in code:
        raise SystemExit("PythonActivity.java has changed: check the launcher entry")
    activity.write_text(code, encoding="utf-8")
    for path in sources.rglob("*.java"):
        text = path.read_text(encoding="utf-8")
        if "org.kivy.LAUNCH" in text:  # the unused project chooser
            path.write_text(text.replace("org.kivy.LAUNCH", "removed"), encoding="utf-8")


def before_apk_build(toolchain) -> None:
    remove_launcher_entry(Path(toolchain._dist.dist_dir) / "src" / "main" / "java")
    for folder in Path(toolchain._dist.dist_dir).glob("_python_bundle__*"):
        removed = strip_desktop_libraries(folder)
        print(f"{folder.name}: removed {len(removed)} desktop libraries")
