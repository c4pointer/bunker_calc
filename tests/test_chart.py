"""Axis values and colours of the time chart; no window is needed."""

import os

import pytest

os.environ.setdefault("KIVY_NO_ARGS", "1")
os.environ.setdefault("KIVY_NO_FILELOG", "1")
pytestmark = pytest.mark.skipif(
    os.environ.get("BUNKERCALC_UI_TESTS") != "1", reason="needs Kivy"
)


@pytest.mark.parametrize(
    "low, high, expected",
    [
        (0, 31, [0, 10, 20, 30, 40]),
        (187, 488, [100, 200, 300, 400, 500]),
        (0, 0, [0, 0.5, 1]),
        (100, 100, [95, 100, 105]),
    ],
)
def test_ticks_enclose_the_values(low, high, expected):
    from bunkercalc.ui.chart import nice_ticks

    assert nice_ticks(low, high) == pytest.approx(expected)


def test_colour_is_made_readable():
    from bunkercalc.ui.chart import MIN_CONTRAST, _luminance, readable

    orange, white, black = (0.95, 0.64, 0.23), (1, 1, 1), (0, 0, 0)
    assert readable(orange, black)[:3] == pytest.approx(orange)  # good as it is
    darker = readable(orange, white)
    assert 1.05 / (_luminance(darker) + 0.05) >= MIN_CONTRAST
