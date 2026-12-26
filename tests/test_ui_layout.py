"""No text of the menus, the tank form and the trends may be cut off on a phone.

A pixel density above 1 matters: at density 1 KivyMD places menus correctly,
on a phone they used to run off the right side. Needs an OpenGL window, see
``test_ui_smoke.py``.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("BUNKERCALC_UI_TESTS") != "1",
    reason="set BUNKERCALC_UI_TESTS=1 to run the UI layout test",
)

PROBE = Path(__file__).with_name("ui_layout_probe.py")


@pytest.mark.parametrize("font_scale", ["1.0", "1.3"])
@pytest.mark.parametrize("density", ["1", "2.5"])
def test_no_text_is_cut_off(tmp_path, density, font_scale):
    env = {
        **os.environ,
        "KIVY_NO_ARGS": "1",
        "KIVY_NO_FILELOG": "1",
        "KIVY_METRICS_DENSITY": density,
        "KIVY_METRICS_FONTSCALE": font_scale,
    }
    result = subprocess.run(
        [sys.executable, str(PROBE), str(tmp_path)],
        env=env, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr[-3000:]
    lines = result.stdout.splitlines()
    assert [line for line in lines if line.startswith("PROBLEM")] == []
    assert any(line.startswith("CHECKED: ") for line in lines)
