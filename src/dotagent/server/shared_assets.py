"""The files a sign-in's page (:mod:`dotagent.server.callback_page`) shows: the icon and the services' logos, which it
carries in itself, and the two faces, which it asks the daemon for. Nothing else is served from the package."""

import functools
from pathlib import Path

from starlette.requests import Request
from starlette.responses import FileResponse
from starlette.routing import Route

ASSET_DIR: Path = Path(__file__).resolve().with_name("assets")
FAVICON: str = "icons/favicon-64.png"
MARKS: str = "icons/plugins"
_FACES: tuple[str, ...] = ("fonts/InterVariable.woff2", "fonts/GeistMono-Variable.woff2")
_FACE_TYPE: str = "font/woff2"


def _face(path: Path, request: Request) -> FileResponse:
    return FileResponse(path, media_type=_FACE_TYPE)


def face_routes() -> list[Route]:
    """The public reads of the two faces, under the app's usual guard."""
    return [
        Route(f"/{face}", functools.partial(_face, ASSET_DIR / face), methods=["GET"], include_in_schema=False)
        for face in _FACES
    ]
