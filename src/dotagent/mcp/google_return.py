"""Whether Google would take the address a sign-in comes back to (item 4135). A client of the owner's made for the
Mac's own address refuses the one a phone reaches Dot at, and Google says so only on its own error page. Dot asks the
authorization address once, follows nothing and reads where it is sent: a 302 to ``/signin/oauth/error`` whose
``authError`` begins with the name of the error (seen on 2026-12-24; Google documents the error, not this address, so
every other answer says nothing). Google is asked with a state and a PKCE challenge made for this question alone."""

import asyncio
import base64
from urllib.parse import parse_qs, parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import httpx

from dotagent.core.logs import get_logger
from dotagent.mcp.catalogue import GOOGLE_CLIENTS_PAGE
from dotagent.mcp.types import McpGoogleReturn
from dotagent.oauth.pkce import challenge_of, new_state, new_verifier

log = get_logger(__name__)

# How long Google has to say, the whole answer: the owner waits for the sign-in page meanwhile.
PROBE_TIMEOUT_S: float = 5.0
_GOOGLE_HOST: str = "accounts.google.com"
_ERROR_PATH: str = "/signin/oauth/error"
_FOUND: int = 302
# ``authError`` is a protocol buffer whose first field (tag 0x0A, then its length) names the error.
_MISMATCH: bytes = b"\x0a\x15redirect_uri_mismatch"


def _is_google(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.hostname == _GOOGLE_HOST


def _question(link: str) -> str:
    """``link`` with a state and a challenge of its own, so that the sign-in's are sent by the browser alone."""
    parts = urlsplit(link)
    own: dict[str, str] = {"state": new_state(), "code_challenge": challenge_of(new_verifier())}
    query: list[tuple[str, str]] = [
        (key, own.get(key, value)) for key, value in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit(parts._replace(query=urlencode(query)))


def names_mismatch(location: str) -> bool:
    """Whether ``location``, where Google sends the browser, is its error page for ``redirect_uri_mismatch``. An
    address that cannot be read is not."""
    try:
        parts = urlsplit(location)
        if not _is_google(location) or parts.path != _ERROR_PATH:
            return False
        said: list[str] = parse_qs(parts.query).get("authError", [])
        if len(said) != 1:
            return False
        words: bytes = base64.urlsafe_b64decode(said[0] + "=" * (-len(said[0]) % 4))
    except ValueError:
        # A broken address, or a value that is not base64 (``binascii.Error`` is a ``ValueError``).
        return False
    return words.startswith(_MISMATCH)


def _sent_to(link: str, location: str) -> str:
    """The whole address of ``location``, a relative one read against ``link``; as it is when it cannot be read."""
    return location if "://" in location else urljoin(link, location)


async def _refused(link: str, client: httpx.AsyncClient) -> bool:
    try:
        async with asyncio.timeout(PROBE_TIMEOUT_S):
            # Streamed: only the status and the address it sends on are read, never a page.
            async with client.stream("GET", _question(link), follow_redirects=False) as response:
                status: int = response.status_code
                location: str = response.headers.get("location", "")
    except (TimeoutError, httpx.HTTPError) as error:
        log.info("google_return_unknown", error=type(error).__name__)
        return False
    refused: bool = status == _FOUND and location != "" and names_mismatch(_sent_to(link, location))
    log.info("google_return_asked", status=status, refused=refused)
    return refused


async def google_return(link: str, redirect_uri: str, client: httpx.AsyncClient) -> McpGoogleReturn | None:
    """For a sign-in on Google's ``link``: the address it comes back to (``redirect_uri``), where the owner adds it, and
    whether Google said it is missing. ``None``, with nothing asked, for another authorization server."""
    if not _is_google(link):
        return None
    return McpGoogleReturn(address=redirect_uri, clients_page=GOOGLE_CLIENTS_PAGE, refused=await _refused(link, client))
