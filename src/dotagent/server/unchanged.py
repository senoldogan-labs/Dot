"""A phone's read that brings nothing new is answered without its body (item 4256).

A JSON answer of 200 to one of the reads of :data:`KEPT` that a phone's key made carries a weak ETag of its body and
``Cache-Control: private, no-cache``: Dot Next keeps it in its memory and asks the Mac every time, naming the tag, and
the Mac says 304 when the answer it has just made is the same. A stored picture is named by the hash of its bytes, so
the phone that holds one does not ask at all (item 4450). Every other answer, and every answer to anybody else, stays
``no-store``."""

import hashlib

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import Message, Scope, Send

# A picture a run stored, whole or small. It shows the owner's screen: the app keeps it in its memory alone, as it keeps
# the pictures it draws, and never on the phone's disk, where it would outlive its chat and the phone's removal.
PICTURE: str = "GET /api/images/{name}"

# The reads Dot Next makes each time it opens and each time a chat is opened and left, and the pictures. A route is
# added here by name, so that a new one is never kept by accident; none may answer with a key or a sign-in's link, and
# none but the pictures with a file's bytes or a screen. A chat's view names the pages it shows and its mail drafts'
# addresses, which the app's own store of the chat holds too.
KEPT: frozenset[str] = frozenset(
    {
        PICTURE,
        "GET /api/agents",
        "GET /api/memories",
        "GET /api/models",
        "GET /api/palette",
        "GET /api/runs",
        "GET /api/schedules",
        "GET /api/teams",
        "GET /api/threads/mentions",
        "GET /api/threads/view",
        "GET /api/threads/{thread_id}/view",
    }
)

_KEPT_CACHE_CONTROL: str = "private, no-cache"
_PICTURE_CACHE_CONTROL: str = "private, max-age=31536000, immutable"
_TAG_CHARS: int = 32


def entity_tag(body: bytes) -> str:
    """The weak tag of an answer, of its body before any compression."""
    return f'W/"{hashlib.sha256(body).hexdigest()[:_TAG_CHARS]}"'


def _kind_to_keep(start: Message) -> str:
    """The media type of an answer of 200; nothing else is kept."""
    return Headers(raw=start.get("headers", [])).get("content-type", "") if start["status"] == 200 else ""


def _tagged(start: Message, whole: Message, if_none_match: str | None) -> tuple[Message, Message]:
    """The start and the body of an answer that came ``whole``, as a phone is sent them: tagged, and 304 with no body
    when ``if_none_match`` names the tag."""
    tag: str = entity_tag(whole.get("body", b""))
    headers: MutableHeaders = MutableHeaders(raw=list(start["headers"]))
    headers["Cache-Control"] = _KEPT_CACHE_CONTROL
    headers["ETag"] = tag
    if if_none_match is None or tag not in (one.strip() for one in if_none_match.split(",")):
        return {**start, "headers": headers.raw}, whole
    del headers["Content-Length"]
    del headers["Content-Type"]
    return {**start, "status": 304, "headers": headers.raw}, {"type": "http.response.body", "body": b""}


def answered_unchanged(scope: Scope, send: Send) -> Send:
    """``send`` for a phone's GET whose answer may be kept. A JSON answer of 200 whose body comes in one piece is
    tagged (:func:`_tagged`) and a picture is kept for good; anything else goes through as it is, and its start at
    once."""
    if_none_match: str | None = Headers(scope=scope).get("if-none-match")
    held: list[Message] = []

    async def unchanged_send(message: Message) -> None:
        if message["type"] == "http.response.start":
            kind: str = _kind_to_keep(message)
            if kind.startswith("application/json"):
                held.append(message)
                return
            if kind.startswith("image/"):
                MutableHeaders(scope=message)["Cache-Control"] = _PICTURE_CACHE_CONTROL
        if held:
            start: Message = held.pop()
            # A body in more than one piece is a file or a stream.
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                start, message = _tagged(start, message, if_none_match)
            await send(start)
        await send(message)

    return unchanged_send
