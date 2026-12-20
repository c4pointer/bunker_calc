"""Build the pictures of the README from rendered screens.

Usage (needs Pillow and pdftoppm):
    SHOT_SIZE=824x1784 KIVY_METRICS_DENSITY=2 SDL_VIDEODRIVER=offscreen \\
        python tools/screenshot.py SHOTS
    python tools/readme_images.py SHOTS
"""

import subprocess
import sys
import tempfile
from pathlib import Path

from kivymd import fonts_path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "images"
NAVY, DEEP, AMBER, FOAM, MUTED = "#16324A", "#0D1B2A", "#FFB300", "#E8F0F7", "#A9BDCE"
SCALE = 3  # shapes are drawn larger and reduced, which smooths their edges
SCREENS = ("home", "home_filter", "tank", "tank_ullage", "import", "report_details")


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(Path(fonts_path) / f"Roboto-{name}.ttf"), size)


def rounded(size, radius: int) -> Image.Image:
    big = Image.new("L", (size[0] * SCALE, size[1] * SCALE), 0)
    box = (0, 0, big.width - 1, big.height - 1)
    ImageDraw.Draw(big).rounded_rectangle(box, radius * SCALE, fill=255)
    return big.resize(size, Image.Resampling.LANCZOS)


def phone(shot: Path, width: int) -> Image.Image:
    """The screen inside a plain phone frame, on a transparent background."""
    screen = Image.open(shot).convert("RGB")
    edge = round(width * 0.028)
    inner = (width - 2 * edge, round((width - 2 * edge) * screen.height / screen.width))
    screen = screen.resize(inner, Image.Resampling.LANCZOS)
    size = (width, inner[1] + 2 * edge)
    frame = Image.new("RGBA", size, (0, 0, 0, 0))
    frame.paste("#3B4A59", (0, 0), rounded(size, edge * 4))
    rim = max(2, edge // 5)
    body = (size[0] - 2 * rim, size[1] - 2 * rim)
    frame.paste("#05080B", (rim, rim), rounded(body, edge * 4 - rim))
    frame.paste(screen, (edge, edge), rounded(inner, edge * 3))
    return frame


def drop(canvas: Image.Image, item: Image.Image, at) -> None:
    """Paste with a soft shadow."""
    shade = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    shade.paste((0, 0, 0, 150), (at[0], at[1] + 18), item.getchannel("A"))
    canvas.alpha_composite(shade.filter(ImageFilter.GaussianBlur(22)))
    canvas.alpha_composite(item, dest=(at[0], at[1]))


def banner(shots: Path) -> Image.Image:
    width, height = 1600, 800
    ramp = Image.linear_gradient("L").resize((width, height))
    canvas = Image.composite(
        Image.new("RGB", (width, height), DEEP), Image.new("RGB", (width, height), NAVY), ramp
    ).convert("RGBA")
    for name, wide, at in (
        ("home_filter", 300, (1250, 120)),
        ("tank", 300, (630, 120)),
        ("home", 330, (925, 60)),
    ):
        drop(canvas, phone(shots / f"{name}.png", wide), at)
    draw = ImageDraw.Draw(canvas)
    icon = Image.open(ROOT / "bunkercalc" / "assets" / "icon.png").convert("RGBA")
    icon = icon.resize((120, 120), Image.Resampling.LANCZOS)
    canvas.paste(icon, (80, 170), rounded(icon.size, 26))
    bold = font("Bold", 84)
    draw.text((80, 325), "Bunker", FOAM, bold)
    draw.text((80 + draw.textlength("Bunker", bold), 325), "Calc", AMBER, bold)
    for row, line in enumerate(("From tank soundings to metric tons,", "offline, on your phone.")):
        draw.text((80, 445 + row * 44), line, FOAM, font("Regular", 32))
    draw.text((80, 560), "For marine engineers  ·  Android", MUTED, font("Regular", 25))
    return canvas.convert("RGB")


def report(shots: Path) -> Image.Image:
    with tempfile.TemporaryDirectory() as folder:
        page = Path(folder) / "page"
        subprocess.run(
            ["pdftoppm", "-r", "120", "-png", "-singlefile", shots / "report.pdf", page],
            check=True,
        )
        sheet = Image.open(page.with_suffix(".png")).convert("RGB")
    ImageDraw.Draw(sheet).rectangle(
        (0, 0, sheet.width - 1, sheet.height - 1), outline="#C9D3DC", width=2
    )
    return sheet


def save(image: Image.Image, name: str) -> None:
    path = OUT / name
    image.save(path, optimize=True)
    print(f"{path.relative_to(ROOT)}  {image.size}  {path.stat().st_size // 1024} KB")


def main() -> None:
    shots = Path(sys.argv[1])
    OUT.mkdir(parents=True, exist_ok=True)
    save(banner(shots), "banner.png")
    for name in SCREENS:
        save(phone(shots / f"{name}.png", 540), f"{name}.png")
    save(report(shots), "report.png")


if __name__ == "__main__":
    main()
