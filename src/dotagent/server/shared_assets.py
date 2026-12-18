"""Packaged sign-in resources that still have their web addresses when the interface is absent."""

from pathlib import Path

from starlette.routing import Match, Route
from starlette.types import Scope

from dotagent.server.kept_pages import KeptPage, KeptPages, ServedPages, read_page

ASSET_DIR: Path = Path(__file__).resolve().with_name("assets")
FAVICON: str = "icons/favicon-64.png"
MARKS: str = "icons/plugins"
_FACES: tuple[str, ...] = ("fonts/InterVariable.woff2", "fonts/GeistMono-Variable.woff2")


def keep_assets() -> dict[str, KeptPage]:
    """Take a snapshot of the named files and direct SVGs only, without following symbolic links."""
    fixed: tuple[Path, ...] = tuple(ASSET_DIR / name for name in (FAVICON, *_FACES))
    logos: list[Path] = sorted((ASSET_DIR / MARKS).glob("*.svg"))
    return {
        path.relative_to(ASSET_DIR).as_posix(): read_page(path)
        for path in (*fixed, *logos)
        if not path.name.startswith(".") and path.resolve() == path and path.is_file()
    }


class _LogoRoute(Route):
    """Match only the names in the immutable SVG snapshot, not an entire public directory."""

    def __init__(self, served: ServedPages, names: frozenset[str]) -> None:
        super().__init__(f"/{MARKS}/{{name}}.svg", served, methods=["GET"], include_in_schema=False)
        self._names: frozenset[str] = names

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        match, child = super().matches(scope)
        if child.get("path_params", {}).get("name") not in self._names:
            return Match.NONE, {}
        return match, child


def asset_routes(pages: KeptPages) -> list[Route]:
    """The existing public reads, backed by only the shared snapshot under the app's usual guard."""
    served: ServedPages = ServedPages(pages)
    names: frozenset[str] = frozenset(Path(place).stem for place in pages.files if place.startswith(f"{MARKS}/"))
    return [
        *(Route(f"/{place}", served, methods=["GET"], include_in_schema=False) for place in (FAVICON, *_FACES)),
        _LogoRoute(served, names),
    ]
