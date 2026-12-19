import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

from p4a_hook import (  # noqa: E402
    LAUNCH_CHECK,
    remove_launcher_entry,
    strip_desktop_libraries,
)

DESKTOP = b"\x7fELF" + b"\0" * 60 + b"\0libm.so.6\0"
ANDROID = b"\x7fELF" + b"\0" * 60 + b"\0libm.so\0"


def test_only_replaceable_desktop_libraries_are_removed(tmp_path):
    for name, data in {
        "fast.so": DESKTOP, "fast.pyc": b"", "kivy.so": ANDROID, "kivy.pyc": b"",
        "pkg/tag.cpython-314-x86_64-linux-gnu.so": DESKTOP, "pkg/tag.pyc": b"",
        "ab12__mypyc.so": DESKTOP,
    }.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
    assert len(strip_desktop_libraries(tmp_path)) == 3
    assert [p.name for p in tmp_path.rglob("*.so")] == ["kivy.so"]


def test_library_without_a_python_version_stops_the_build(tmp_path):
    (tmp_path / "only.so").write_bytes(DESKTOP)
    with pytest.raises(SystemExit, match="only.so"):
        strip_desktop_libraries(tmp_path)
    assert (tmp_path / "only.so").exists()


def test_launcher_entry_is_cut_out(tmp_path):
    folder = tmp_path / "org" / "kivy" / "android"
    folder.mkdir(parents=True)
    activity, chooser = folder / "PythonActivity.java", folder / "ProjectChooser.java"
    activity.write_text(f"boolean mAppConfirmedActive; if (a && {LAUNCH_CHECK}) {{}}")
    chooser.write_text('new Intent("org.kivy.LAUNCH")')
    for _ in range(2):  # a second run finds it done already
        remove_launcher_entry(tmp_path)
        assert "if (a && false) {}" in activity.read_text()
        assert "LAUNCH" not in chooser.read_text()
    activity.write_text('boolean mAppConfirmedActive; x("org.kivy.LAUNCH")')
    with pytest.raises(SystemExit):
        remove_launcher_entry(tmp_path)
