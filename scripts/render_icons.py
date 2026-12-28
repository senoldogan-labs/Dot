"""Render Dot's app icon (item 2970) into the files that carry it.

The app icon is a picture, not a drawing: three 1024 px masters in the iPhone app's asset catalogue, the default
(``AppIcon.appiconset``, the cream hexagon face on graphite) and the two Settings › Appearance › App icon offers beside
it (``AppIcon-Mascot.appiconset``, the mascot on cream, and ``AppIcon-Plush.appiconset``, the plush face on brown).
``sips`` scales them to the sizes a place asks for: the tab icon of a sign-in's page
(``server/assets/icons/favicon-64.png``), the pictures the iPhone's Settings shows (``AppIconPreview-*.imageset``) and
the faces of Dot's notifications (``ios/Shared/DotNotice-*.png``). Every file is cut to a palette of at most 256
colours, which keeps it small.

Run it on a Mac after a change of a master, from the repository: ``uv run python scripts/render_icons.py``."""

import subprocess
from pathlib import Path

from PIL import Image

REPO: Path = Path(__file__).resolve().parents[1]
ASSETS: Path = REPO / "ios" / "Next" / "Resources" / "Assets.xcassets"
TAB: Path = REPO / "src" / "dotagent" / "server" / "assets" / "icons" / "favicon-64.png"
TAB_PX: int = 64
# The masters, by the id the iPhone's Settings name them with.
MASTERS: dict[str, Path] = {
    "minimal": ASSETS / "AppIcon.appiconset" / "icon-1024.png",
    "mascot": ASSETS / "AppIcon-Mascot.appiconset" / "icon-1024.png",
    "plush": ASSETS / "AppIcon-Plush.appiconset" / "icon-1024.png",
}
# The picture of each choice in the iPhone's Settings: 60 points at 3x.
PREVIEW_PX: int = 180
PREVIEW_SETS: dict[str, Path] = {
    "minimal": ASSETS / "AppIconPreview-Minimal.imageset" / "app-icon-minimal.png",
    "mascot": ASSETS / "AppIconPreview-Mascot.imageset" / "app-icon-mascot.png",
    "plush": ASSETS / "AppIconPreview-Plush.imageset" / "app-icon-plush.png",
}
NOTICES: Path = REPO / "ios" / "Shared"
NOTICE_PX: int = 256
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
    """Every file of the app icon, from the masters."""
    scaled(MASTERS["minimal"], TAB, TAB_PX)
    for choice, master in MASTERS.items():
        scaled(master, PREVIEW_SETS[choice], PREVIEW_PX)
        scaled(master, NOTICES / f"DotNotice-{choice}.png", NOTICE_PX)


if __name__ == "__main__":
    app_icons()
