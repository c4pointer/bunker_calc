import configparser
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def spec():
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(ROOT / "buildozer.spec")
    return parser["app"]


def test_loading_animation_is_a_self_contained_lottie_file():
    text = (ROOT / spec()["android.presplash_lottie"]).read_text(encoding="utf-8")
    data = json.loads(text)
    assert data["op"] / data["fr"] >= 20  # a slow start must not see it restart
    assert [layer["ty"] for layer in data["layers"]] == [4] * len(data["layers"])
    assert data["assets"] == [] and '"x":"var' not in text  # no images, no scripts
    assert len(text) < 200_000


def test_app_fades_in_from_the_loading_screen_colour():
    source = (ROOT / "bunkercalc/ui/app.py").read_text(encoding="utf-8")
    color = re.search(r'SPLASH_COLOR = "(#\w+)"', source).group(1)
    assert color == spec()["android.presplash_color"]


def test_every_shape_starts_with_its_type():
    """Players stream the file and ignore what comes before "ty"."""
    data = json.loads((ROOT / spec()["android.presplash_lottie"]).read_text())

    def check(shapes):
        for shape in shapes:
            assert next(iter(shape)) == "ty", shape.keys()
            check(shape.get("it", []))

    for layer in data["layers"]:
        check(layer["shapes"])
