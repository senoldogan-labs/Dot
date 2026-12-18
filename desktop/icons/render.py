"""Render Dot's app icon (item 2970) and the menu bar's mark into the files that carry them.

The app icon is a picture, not a drawing: two 1024 px masters in the iPhone app's asset catalogue, the default
(``AppIcon.appiconset``, the cream hexagon face on graphite) and the one Settings › Appearance › App icon offers beside
it (``AppIcon-Plush.appiconset``, the plush face on brown). ``sips`` scales them to every size a place asks for: the web
UI's tab icon (``server/assets/icons/favicon-64.png``), the web app's icons (``icon-96``, ``icon-192``, ``icon-512`` and
the maskable one: the master's face reaches 0.76 of the half width from the middle, inside the 0.8 circle a phone may
cut it to, so it is the 512 px picture itself), the home screen's
``static/icons/touch-icon-{180,167,152,120}.png`` and the 180 px files at the root (items 410 and 550), the second
icon's tab, touch and notification icons under ``static/icons/plush``, the two pictures the iPhone's Settings shows
(``AppIconPreview-*.imageset``), and the desktop app's icon (``desktop/icons/app.png``: the default on the macOS
tile, a body inset on the 1024 grid with the system's rounding, for ``npm run icons``). Every file is cut to a palette
of at most 256 colours, which keeps it small.

The menu bar keeps Dot's character as its mark, one icon per state (``tray-{state}.png``, 44 px, the 22 pt item at 2x):
a ball of black with the two capsule eyes of the attentive rest pose (``static/js/character``) in white and a white
hairline round it, so that it holds on a light bar and a dark one; ``static/index.html`` and ``desktop/ui/down.html``
set the same ball and eyes as the o of the wordmark, and ``tests/unit/test_mark.py`` keeps them alike. The gradients
keep item 642's names and stops (one flat colour each since item 1081).

Run it on a Mac after a change of a master or of the mark, from the repository: ``uv run python
desktop/icons/render.py`` (with the Playwright Chromium installed), then ``npm run icons`` in ``desktop/``."""

import asyncio
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.async_api import async_playwright

HERE: Path = Path(__file__).resolve().parent
REPO: Path = HERE.parents[1]
TRAY_DIR: Path = HERE.parent / "src-tauri" / "icons"
STATIC: Path = REPO / "src" / "dotagent" / "server" / "static"
# The ball's colour, the eyes' and the hairline's (item 1081: flat black and white; the names and the stops are item
# 642's, when the ball was obsidian lit at its upper left and the eyes champagne gold, so that every copy keeps them).
OBSIDIAN: tuple[tuple[str, str], ...] = (("0", "#000000"), ("0.32", "#000000"), ("1", "#000000"))
GOLD: tuple[tuple[str, str], ...] = (("0", "#ffffff"), ("0.45", "#ffffff"), ("1", "#ffffff"))
RIM: str = "#ffffff"
# The pastille of a state that waits for the owner: the character's notification blue.
PASTILLE: str = "#2496e8"
# One eye, a capsule 21 wide and 44 tall about its centre, in a disc of radius 100.
EYE: str = "M-10.5 -11.5a10.5 10.5 0 0 1 21 0v23a10.5 10.5 0 0 1 -21 0z"
# The attentive pose (the engine's frame at rest, its scale times 1.12): the eyes look at you, a little to the right.
ATTENTIVE: tuple[str, str] = (
    "matrix(1.098 -0.112 0.101 1.109 -17.3 -9.14)",
    "matrix(1.030 -0.045 0.101 1.109 37.32 -13.26)",
)
# The neutral pose (the character's signature glance, up and to the right): the menu bar's dot while Dot works.
GLANCE: tuple[str, str] = (
    "matrix(0.974 -0.370 0.504 0.941 21.42 -43.32)",
    "matrix(0.717 -0.067 0.504 0.941 62.98 -53.9)",
)
TRAY_PX: int = 44
ASSETS: Path = REPO / "ios" / "Next" / "Resources" / "Assets.xcassets"
ICONS: Path = STATIC / "icons"
DEFAULT_TAB: Path = STATIC.parent / "assets" / "icons" / "favicon-64.png"
# The two masters, by the id the web's and the iPhone's Settings name them with.
MASTERS: dict[str, Path] = {
    "minimal": ASSETS / "AppIcon.appiconset" / "icon-1024.png",
    "plush": ASSETS / "AppIcon-Plush.appiconset" / "icon-1024.png",
}
# Where each icon's web files go: the default's in the icons folder, the other's in a folder of its own.
WEB_FOLDERS: dict[str, Path] = {"minimal": ICONS, "plush": ICONS / "plush"}
# The files both icons have on the web: the tab's, the home screen's and the notification's, by their widths.
SHARED_PX: dict[str, int] = {
    "favicon-64.png": 64,
    "icon-192.png": 192,
    "touch-icon-180.png": 180,
    "touch-icon-167.png": 167,
    "touch-icon-152.png": 152,
    "touch-icon-120.png": 120,
}
# The default's files the manifest names (item 381) besides those.
MANIFEST_PX: dict[str, int] = {"icon-96.png": 96, "icon-512.png": 512, "icon-maskable-512.png": 512}
# The 180 px files at the root, which iOS tries by name when a page names no icon (items 410 and 550).
ROOT_TOUCH: tuple[str, ...] = (
    "apple-touch-icon.png",
    "apple-touch-icon-precomposed.png",
    "apple-touch-icon-180x180.png",
    "apple-touch-icon-180x180-precomposed.png",
)
# The picture of each choice in the iPhone's Settings: 60 points at 3x.
PREVIEW_PX: int = 180
PREVIEW_SETS: dict[str, Path] = {
    "minimal": ASSETS / "AppIconPreview-Minimal.imageset" / "app-icon-minimal.png",
    "plush": ASSETS / "AppIconPreview-Plush.imageset" / "app-icon-plush.png",
}
# The macOS tile on the 1024 grid: the body 824 px square, inset 100, its corners rounded 185.
APP_PX: int = 1024
MAC_BODY_PX: int = 824
MAC_INSET_PX: int = 100
MAC_RADIUS_PX: int = 185
PALETTE_COLOURS: int = 256


def _stops(stops: tuple[tuple[str, str], ...]) -> str:
    return "".join(f'<stop offset="{offset}" stop-color="{colour}"/>' for offset, colour in stops)


def defs() -> str:
    """The gradients of the mark: the obsidian of the ball, the gold of the eyes and the light on the ball."""
    return (
        f'<radialGradient id="mark-obsidian" cx="0.34" cy="0.28" r="0.8">{_stops(OBSIDIAN)}</radialGradient>'
        f'<linearGradient id="mark-gold" x1="0" y1="0" x2="0" y2="1">{_stops(GOLD)}</linearGradient>'
        '<radialGradient id="mark-shine" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="#fff" '
        'stop-opacity="0"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>'
    )


def dot(eyes: tuple[str, str], rim: float = 2.0) -> str:
    """The ball and its eyes about the origin, radius 100, its light and the hairline of gold round it (``rim`` wide:
    thicker where the mark is small, so the line still shows)."""
    paths: str = "".join(f'<path d="{EYE}" transform="{matrix}" fill="url(#mark-gold)"/>' for matrix in eyes)
    return (
        f'<circle r="100" fill="url(#mark-obsidian)"/>{paths}'
        '<ellipse cx="-38" cy="-50" rx="34" ry="18" transform="rotate(-32 -38 -50)" fill="url(#mark-shine)"/>'
        f'<circle r="{100 - rim / 2}" fill="none" stroke="{RIM}" stroke-opacity="0.3" stroke-width="{rim}"/>'
    )


def mark_svg(eyes: tuple[str, str], pastille: bool, rim: float = 2.0) -> str:
    """The mark alone: the menu bar's icon in a state."""
    spot: str = f'<circle cx="74" cy="-74" r="24" fill="{PASTILLE}"/>' if pastille else ""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-100 -100 200 200"><defs>{defs()}</defs>'
        f"{dot(eyes, rim)}{spot}</svg>"
    )


def _page(svg: str, size: int) -> str:
    return (
        "<!doctype html><html><head><style>html,body{margin:0;background:transparent}"
        f"svg{{display:block;width:{size}px;height:{size}px}}</style></head><body>{svg}</body></html>"
    )


async def render(target: Path, svg: str, size: int) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            page = await browser.new_page(viewport={"width": size, "height": size}, device_scale_factor=1)
            await page.set_content(_page(svg, size))
            await page.screenshot(
                path=str(target), omit_background=True, clip={"x": 0, "y": 0, "width": size, "height": size}
            )
        finally:
            await browser.close()


def scaled(master: Path, target: Path, size: int) -> None:
    """Write ``master`` scaled to ``size`` px square at ``target`` with ``sips``, cut to a palette."""
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["sips", "--resampleHeightWidth", str(size), str(size), str(master), "--out", str(target)],
        check=True,
        capture_output=True,
    )
    squeezed(target)


def squeezed(target: Path) -> None:
    """Cut the PNG at ``target`` to a palette of ``PALETTE_COLOURS``, in place, dithered so that the glow of the
    ground shows no bands."""
    with Image.open(target) as picture:
        rgb: Image.Image = picture.convert("RGB")
    palette(rgb, PALETTE_COLOURS).save(target, optimize=True)


def palette(picture: Image.Image, colours: int) -> Image.Image:
    """``picture`` (RGB) on a palette of ``colours``, dithered."""
    return picture.quantize(colors=colours, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG)


def mac_tile(master: Path, target: Path) -> None:
    """The desktop app's icon: ``master`` as the body of the macOS tile, its corners rounded, on a clear 1024 grid. The
    body takes all but the last entry of the palette, and the last is the clear ground."""
    with tempfile.TemporaryDirectory() as folder:
        body_file: Path = Path(folder) / "body.png"
        subprocess.run(
            ["sips", "--resampleHeightWidth", str(MAC_BODY_PX), str(MAC_BODY_PX), str(master), "--out", str(body_file)],
            check=True,
            capture_output=True,
        )
        with Image.open(body_file) as body_picture:
            body: Image.Image = palette(body_picture.convert("RGB"), PALETTE_COLOURS - 1)
    clear: int = PALETTE_COLOURS - 1
    colours: list[int] = (body.getpalette() or [])[: clear * 3]
    tile: Image.Image = Image.new("P", (APP_PX, APP_PX), clear)
    tile.putpalette(colours + [0] * (PALETTE_COLOURS * 3 - len(colours)))
    mask: Image.Image = Image.new("1", (MAC_BODY_PX, MAC_BODY_PX), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, MAC_BODY_PX - 1, MAC_BODY_PX - 1), radius=MAC_RADIUS_PX, fill=1)
    tile.paste(body, (MAC_INSET_PX, MAC_INSET_PX), mask)
    tile.save(target, optimize=True, transparency=clear)


def app_icons() -> None:
    """Every file of the app icon, from the two masters."""
    for choice, master in MASTERS.items():
        for name, size in SHARED_PX.items():
            target: Path = (
                DEFAULT_TAB if choice == "minimal" and name == DEFAULT_TAB.name else WEB_FOLDERS[choice] / name
            )
            scaled(master, target, size)
        scaled(master, PREVIEW_SETS[choice], PREVIEW_PX)
    for name, size in MANIFEST_PX.items():
        scaled(MASTERS["minimal"], ICONS / name, size)
    for name in ROOT_TOUCH:
        shutil.copyfile(ICONS / "touch-icon-180.png", STATIC / name)
    mac_tile(MASTERS["minimal"], HERE / "app.png")


async def tray_icons() -> None:
    """The menu bar's mark, one icon per state. Its hairline is wider than the wordmark's: it is what keeps the ball
    from a dark bar at 22 points."""
    states: dict[str, str] = {
        "idle": mark_svg(ATTENTIVE, False, rim=9.0),
        "working": mark_svg(GLANCE, False, rim=9.0),
        "waiting": mark_svg(ATTENTIVE, True, rim=9.0),
    }
    for state, svg in states.items():
        await render(TRAY_DIR / f"tray-{state}.png", svg, TRAY_PX)


if __name__ == "__main__":
    TRAY_DIR.mkdir(parents=True, exist_ok=True)
    app_icons()
    asyncio.run(tray_icons())
