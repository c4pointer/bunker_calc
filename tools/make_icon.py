"""Render the launcher icon and the presplash image.

Usage: python tools/make_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

ASSETS = Path(__file__).resolve().parent.parent / "bunkercalc" / "assets"
NAVY = (14, 27, 42, 255)
AMBER = (255, 179, 0, 255)
FOAM = (232, 240, 247, 255)
SCALE = 4  # supersampling factor


def draw_mark(size: int, background: bool) -> Image.Image:
    big = size * SCALE
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    if background:
        draw.rounded_rectangle((0, 0, big - 1, big - 1), radius=big * 0.22, fill=NAVY)

    # Tank outline.
    left, right = big * 0.27, big * 0.73
    top, bottom = big * 0.20, big * 0.80
    stroke = int(big * 0.035)
    draw.rounded_rectangle(
        (left, top, right, bottom), radius=big * 0.07, outline=FOAM, width=stroke
    )
    # Fuel level.
    inset = stroke * 1.9
    level = top + (bottom - top) * 0.42
    draw.rounded_rectangle(
        (left + inset, level, right - inset, bottom - inset),
        radius=big * 0.035,
        fill=AMBER,
    )
    # Sounding scale ticks.
    for share in (0.2, 0.4, 0.6, 0.8):
        y = top + (bottom - top) * share
        draw.line(
            (right + big * 0.035, y, right + big * 0.085, y),
            fill=FOAM,
            width=int(big * 0.018),
        )
    return image.resize((size, size), Image.LANCZOS)


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    draw_mark(512, background=True).save(ASSETS / "icon.png")
    splash = Image.new("RGBA", (1024, 1024), NAVY)
    mark = draw_mark(420, background=False)
    splash.alpha_composite(mark, ((1024 - 420) // 2, (1024 - 420) // 2))
    splash.save(ASSETS / "presplash.png")


if __name__ == "__main__":
    main()
