"""Generate the animated loading screen (a Lottie file).

Android plays it natively while Python is still starting, so it stays smooth.
A tank is drawn, fuel rises in it with a wave, the scale lights up as the fuel
passes, and the name of the app appears.

Usage: python tools/make_splash.py FONT.ttf   (needs fonttools; the app's font
is Roboto-Bold.ttf from kivy/data/fonts)
"""

import json
import sys
from pathlib import Path

from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.basePen import decomposeQuadraticSegment
from fontTools.ttLib import TTFont

OUT = Path(__file__).resolve().parent.parent / "bunkercalc" / "assets" / "presplash.json"
WIDTH, HEIGHT, FPS = 360, 480, 60
FRAMES = 30 * FPS  # far longer than any start, so the loop is never seen

FOAM = [0.910, 0.941, 0.969, 1]
AMBER = [1.0, 0.702, 0.0, 1]
DEEP_AMBER = [0.85, 0.50, 0.0, 1]
DIM = [0.25, 0.33, 0.42, 1]

TANK = (180, 190, 150, 206)  # centre x, centre y, width, height
STROKE = 11
INNER = (TANK[2] - 34, TANK[3] - 34)
BOTTOM = TANK[1] + INNER[1] / 2
FILL_FROM, FILL_TO = 26, 170
LEVEL = 0.64  # share of the tank that gets filled

SOFT = ([0.22], [1.0], [0.35], [0.0])  # eases in and out
LINEAR = ([1.0], [1.0], [0.0], [0.0])


def still(value):
    return {"a": 0, "k": value}


def moving(*points, ease=SOFT):
    """Animated property from ``(frame, value)`` points."""
    keys = []
    for (frame, value), following in zip(points, points[1:]):
        size = len(value) if isinstance(value, list) else 1
        ix, iy, ox, oy = (part * size for part in ease)
        as_list = lambda v: v if isinstance(v, list) else [v]  # noqa: E731
        keys.append(
            {"t": frame, "s": as_list(value), "e": as_list(following[1]),
             "i": {"x": ix, "y": iy}, "o": {"x": ox, "y": oy}}
        )
    last = points[-1]
    keys.append({"t": last[0], "s": last[1] if isinstance(last[1], list) else [last[1]]})
    return {"a": 1, "k": keys}


def transform(position=None, anchor=None, scale=None, opacity=None, kind=None):
    # Players read the file as a stream and need "ty" before anything else.
    data = {"ty": kind, "sk": still(0), "sa": still(0)} if kind else {}
    data.update({
        "o": opacity or still(100), "r": still(0),
        "p": position or still([0, 0]), "a": anchor or still([0, 0]),
        "s": scale or still([100, 100]),
    })
    return data


def group(*items, **placement):
    return {"ty": "gr", "it": [*items, transform(kind="tr", **placement)]}


def fill(color, opacity=100):
    return {"ty": "fl", "c": color if isinstance(color, dict) else still(color),
            "o": still(opacity), "r": 1}


def path(points, inward, outward, closed=True):
    return {"ty": "sh", "ks": still({"v": points, "i": inward, "o": outward, "c": closed})}


def layer(name, shapes, index, start=0, **placement):
    ks = transform(**placement)
    for key in ("p", "a"):  # layers want three dimensions
        if ks[key]["a"] == 0:
            ks[key]["k"] = [*ks[key]["k"], 0]
    if ks["s"]["a"] == 0:
        ks["s"]["k"] = [*ks["s"]["k"], 100]
    return {"ddd": 0, "ind": index, "ty": 4, "nm": name, "sr": 1, "ks": ks, "ao": 0,
            "shapes": shapes, "ip": start, "op": FRAMES, "st": 0, "bm": 0}


def tank_outline(index):
    x, y, width, height = TANK
    outline = [
        {"ty": "rc", "d": 1, "p": still([x, y]), "s": still([width, height]), "r": still(24)},
        {"ty": "tm", "s": still(0), "e": moving((0, 0), (44, 100)), "o": still(0), "m": 1},
        {"ty": "st", "c": still(FOAM), "o": still(100), "w": still(STROKE), "lc": 2, "lj": 2},
    ]
    return layer("tank", [group(*outline)], index)


def wave(length, height, periods):
    """Closed shape whose top edge is a sine-like wave, starting at x = 0."""
    points, inward, outward = [], [], []
    half = length / 2
    for step in range(periods * 2 + 1):
        points.append([step * half, height if step % 2 else -height])
        inward.append([-half * 0.3642 if step else 0, 0])
        outward.append([half * 0.3642 if step < periods * 2 else 0, 0])
    right = periods * length
    points += [[right, 260], [0, 260]]
    inward += [[0, 0], [0, 0]]
    outward += [[0, 0], [0, 0]]
    return path(points, inward, outward)


def fuel(index):
    inner_w, inner_h = INNER
    left = TANK[0] - inner_w / 2
    empty, full = BOTTOM + 14, BOTTOM - inner_h * LEVEL

    def level(offset):
        points = [(FILL_FROM, [0, empty + offset]), (FILL_TO, [0, full + offset])]
        frame, up = FILL_TO, True
        while frame + 150 < FRAMES:  # breathes gently once it is full
            frame += 150
            points.append((frame, [0, full + offset + (3 if up else 0)]))
            up = not up
        return moving(*points)

    def drifting(length, height, seconds, color, opacity, offset):
        periods = int(FRAMES / FPS / seconds)
        shape = wave(length, height, periods + 3)
        run = moving((0, [left, 0]), (FRAMES, [left - periods * length, 0]), ease=LINEAR)
        return group(
            group(shape, fill(color, opacity), position=run), position=level(offset)
        )

    bubbles = []
    for number, (dx, size, begin) in enumerate(((-26, 6, 150), (14, 4.5, 205), (32, 7, 260))):
        points, fades = [], []
        for start in range(begin, FRAMES - 130, 210):
            points += [(start, [TANK[0] + dx, BOTTOM - 6]),
                       (start + 110, [TANK[0] + dx + 5, full + 20])]
            fades += [(start, 0), (start + 25, 55), (start + 85, 55), (start + 110, 0)]
        bubbles.append(group(
            {"ty": "el", "d": 1, "p": still([0, 0]), "s": still([size, size])},
            fill([1, 0.9, 0.62, 1]),
            position=moving(*points, ease=LINEAR), opacity=moving(*fades, ease=LINEAR),
        ))
    result = layer("fuel", [
        *bubbles,
        drifting(116, 5, 1.9, AMBER, 100, 0),
        drifting(150, 6, 3.1, DEEP_AMBER, 100, -7),
    ], index)
    # The mask keeps the fuel inside the tank.
    w, h, r = inner_w / 2, inner_h / 2, 12
    k = r * 0.5523
    cx, cy = TANK[0], TANK[1]
    corners = [(-w + r, -h), (w - r, -h), (w, -h + r), (w, h - r),
               (w - r, h), (-w + r, h), (-w, h - r), (-w, -h + r)]
    inward = [(-k, 0), (0, 0), (0, -k), (0, 0), (k, 0), (0, 0), (0, k), (0, 0)]
    outward = [(0, 0), (k, 0), (0, 0), (0, k), (0, 0), (-k, 0), (0, 0), (0, -k)]
    result["hasMask"] = True
    result["masksProperties"] = [{
        "inv": False, "mode": "a", "o": still(100), "x": still(0),
        "pt": still({"v": [[cx + x, cy + y] for x, y in corners],
                     "i": [list(p) for p in inward], "o": [list(p) for p in outward],
                     "c": True}),
    }]
    return result


def scale_ticks(index):
    marks = []
    x = TANK[0] + TANK[2] / 2 + 24
    for number, share in enumerate((0.16, 0.39, 0.62, 0.85)):
        y = BOTTOM - INNER[1] * share
        appear = 24 + number * 7
        color = still(DIM)
        if share < LEVEL:
            # The fuel eases out, so it passes the higher marks later.
            passes = int(FILL_FROM + (FILL_TO - FILL_FROM) * (0.12 + 0.62 * share / LEVEL))
            color = moving((0, DIM), (passes, DIM), (passes + 14, AMBER))
        marks.append(group(
            {"ty": "rc", "d": 1, "p": still([0, 0]), "s": still([20, 6]), "r": still(3)},
            fill(color),
            position=moving((appear, [x - 12, y]), (appear + 22, [x, y])),
            opacity=moving((appear, 0), (appear + 22, 100)),
        ))
    return layer("scale", marks, index)


def glyph_paths(font, text, size):
    """Outlines of a text as Lottie paths; returns them and the total width."""
    glyphs, names = font.getGlyphSet(), font.getBestCmap()
    unit = size / font["head"].unitsPerEm
    pen_x, letters = 0.0, []
    for char in text:
        glyph = glyphs[names[ord(char)]]
        pen = DecomposingRecordingPen(glyphs)
        glyph.draw(pen)
        paths = []
        for command, args in pen.value:
            at = lambda p: (pen_x + p[0] * unit, -p[1] * unit)  # noqa: B023,E731
            if command == "moveTo":
                points = [at(args[0])]
                inward, outward = [(0, 0)], []
            elif command == "lineTo":
                outward.append((0, 0)); inward.append((0, 0)); points.append(at(args[0]))
            elif command == "qCurveTo":
                for control, end in decomposeQuadraticSegment(args):
                    c, e, s = at(control), at(end), points[-1]
                    outward.append(((c[0] - s[0]) * 2 / 3, (c[1] - s[1]) * 2 / 3))
                    inward.append(((c[0] - e[0]) * 2 / 3, (c[1] - e[1]) * 2 / 3))
                    points.append(e)
            elif command == "closePath":
                outward.append((0, 0))
                rounded = [[[round(v, 2) for v in p] for p in part]
                           for part in (points, inward, outward)]
                paths.append(path(*rounded))
            else:
                raise ValueError(f"unexpected outline command {command}")
        letters.append(paths)
        pen_x += glyph.width * unit
    return letters, pen_x


def wordmark(font, index):
    letters, width = glyph_paths(font, "BunkerCalc", 40)
    left, baseline = (WIDTH - width) / 2, 378
    shapes = []
    for number, paths in enumerate(letters):
        start = 50 + number * 4
        shapes.append(group(
            *paths, fill(FOAM if number < 6 else AMBER),
            position=moving((start, [left, baseline + 16]), (start + 30, [left, baseline])),
            opacity=moving((start, 0), (start + 26, 100)),
        ))
    return layer("name", shapes, index)


def main() -> None:
    font = TTFont(sys.argv[1])
    data = {
        "v": "5.7.0", "fr": FPS, "ip": 0, "op": FRAMES, "w": WIDTH, "h": HEIGHT,
        "nm": "BunkerCalc loading", "ddd": 0, "assets": [], "markers": [],
        "layers": [tank_outline(1), fuel(2), scale_ticks(3), wordmark(font, 4)],
    }
    OUT.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{OUT}: {OUT.stat().st_size} bytes")


if __name__ == "__main__":
    main()
