"""Render Dot's app icon (item 2970) into the files that carry it.

The app icon is a picture, not a drawing: two 1024 px masters in the iPhone app's asset catalogue, the default
(``AppIcon.appiconset``, the cream hexagon face on graphite) and the one Settings › Appearance › App icon offers beside
it (``AppIcon-Plush.appiconset``, the plush face on brown). ``sips`` scales them to every size a place asks for: the web
UI's tab icon (``server/assets/icons/favicon-64.png``), the web app's icons (``icon-96``, ``icon-192``, ``icon-512`` and
the maskable one: the master's face reaches 0.76 of the half width from the middle, inside the 0.8 circle a phone may
cut it to, so it is the 512 px picture itself), the home screen's
``static/icons/touch-icon-{180,167,152,120}.png`` and the 180 px files at the root (items 410 and 550), the second
icon's tab, touch and notification icons under ``static/icons/plush``, and the two pictures the iPhone's Settings shows
(``AppIconPreview-*.imageset``). Every file is cut to a palette of at most 256 colours, which keeps it small.

Run it on a Mac after a change of a master, from the repository: ``uv run python scripts/render_icons.py``."""

import shutil
import subprocess
from pathlib import Path

from PIL import Image

REPO: Path = Path(__file__).resolve().parents[1]
STATIC: Path = REPO / "src" / "dotagent" / "server" / "static"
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
PALETTE_COLOURS: int = 256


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


if __name__ == "__main__":
    app_icons()
