"""Signing in to an MCP server reached at a URL (item 279), as MCP's authorization asks: OAuth 2.1 with PKCE, Dot
registered with the server's authorization server on the first sign-in (dynamic client registration), the code brought
back to Dot's own page, ``/oauth/callback``, by the browser that signed in. The flow itself is the MCP library's
(:class:`mcp.client.auth.oauth2.OAuthClientProvider`); Dot keeps what it gives and answers its two questions: where to
send the owner (the link Connect apps shows) and what came back (the code the callback hands over).

What a sign-in gave is kept in Dot's home, one file per server readable by the owner alone (:func:`sign_in_path`): the
tokens, the client the authorization server registered, the redirect address it was registered with, and when the access
token runs out. The library renews an access token with the refresh token before it runs out; that time is kept with the
tokens, so that a token is renewed after a restart of the daemon too. A run never signs in: when a server asks for a new
sign-in while Dot works, the server is left out with a message that sends the owner to Settings › Connect apps
(:func:`kept_sign_in`).

A server whose authorization server registers no client (Google's, Slack's) is signed in to with an OAuth client the
owner registered there (:class:`dotagent.config.McpOwnerClient`): Dot finds the authorization server from the server's
protected resource metadata (RFC 9728) and that server's own metadata (RFC 8414), sends the owner to its page with PKCE
and the scopes the client asks for, and trades the code for tokens with the client's secret
(:meth:`SignIns.sign_in_with_owner_client`). It does so before it connects, not on a 401: Google's servers answer
``initialize`` and ``tools/list`` without a token. The client's id and secret stay in Dot's ``.env`` and are read again
each time a token is renewed: the file of the sign-in holds no secret of the client.
"""

import asyncio
import base64
import json
import re
import threading
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, quote, urlencode, urlparse, urlunparse

import httpx
import httpx2
from mcp.client.auth.exceptions import OAuthFlowError
from mcp.client.auth.oauth2 import OAuthClientProvider, OAuthContext
from mcp.client.auth.utils import (
    build_oauth_authorization_server_metadata_discovery_urls,
    build_protected_resource_metadata_discovery_urls,
    issuers_match,
    validate_authorization_response_iss,
)
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthMetadata,
    OAuthToken,
    ProtectedResourceMetadata,
)
from mcp.shared.auth_utils import check_resource_allowed, resource_url_from_server_url
from pydantic import AnyUrl, JsonValue, ValidationError

from dotagent.config import McpOwnerClient, McpServerConfig
from dotagent.core.errors import McpError
from dotagent.core.files import write_whole
from dotagent.core.logs import get_logger
from dotagent.core.paths import mcp_sign_ins_dir
from dotagent.core.retry import RetryPolicy, retry_async
from dotagent.core.text import truncate_middle
from dotagent.core.types import FrozenModel
from dotagent.mcp.google_return import google_return
from dotagent.mcp.launch import SECRET_REFERENCE
from dotagent.mcp.types import McpGoogleReturn
from dotagent.oauth.pkce import challenge_of, new_state, new_verifier
from dotagent.secrets import resolve_secret

log = get_logger(__name__)

# The path of Dot's page the authorization server sends the browser back to, on the address the owner signed in from.
CALLBACK_PATH: str = "/oauth/callback"
# How long a sign-in waits for the owner to come back from the authorization server's page.
SIGN_IN_WAIT_S: float = 600.0
_DIR_MODE: int = 0o700
_CLIENT_NAME: str = "Dot"
NOT_SIGNED_IN: str = "the MCP server needs you to sign in first: Settings › Connect apps › Authorize"
SIGN_IN_AGAIN: str = "the MCP server asks you to sign in again: Settings › Connect apps › Authorize"
# The key of an error's context that says the server wants a sign-in from the owner (no tokens kept, or ones that can no
# longer be renewed): what decides a new sign-in, rather than the words of the message. The connection keeps the context
# of Dot's own errors as it reports them.
SIGN_IN_NEEDED: str = "sign_in_needed"
# One change of a server's file at a time in this process: each reads it, changes it and replaces it.
_FILE_LOCK: threading.Lock = threading.Lock()
# What a sign-in with the owner's client waits for one answer of a server it reads metadata from or trades a code with.
_HTTP_TIMEOUT_S: float = 30.0
# A metadata read that did not reach its server is tried again; a code is traded once, as it is good for one trade.
_METADATA_RETRY: RetryPolicy = RetryPolicy(attempts=3, base_delay_s=1.0, max_delay_s=8.0)
_HTTP_OK: int = 200
_HTTP_SERVER_ERROR: int = 500
# How much of an authorization server's refusal an error carries: its error code and description, never a token.
_REFUSAL_CHARS: int = 300
# The authorization servers whose page answers ``invalid_request`` ("unsupported prompt value requested") to the
# ``prompt=consent`` the MCP library adds when a sign-in asks for ``offline_access``: Heroku's, as read on 2026-12-19.
# Its page signs in without the parameter.
_NO_PROMPT_HOSTS: frozenset[str] = frozenset({"mcp.heroku.com"})


class StoredSignIn(FrozenModel):
    """What signing in to one server gave Dot: the address its client was registered to come back to, the client, the
    tokens, and when the access token runs out (seconds since 1970; ``None`` when the server did not say)."""

    redirect_uri: str
    client: OAuthClientInformationFull | None
    tokens: OAuthToken | None
    expires_at: float | None
    # Where the authorization server is and what it says of itself, found as the owner signed in (the review of every
    # module): without them a token that ran out is renewed at ``/token`` of the MCP server's own origin, which a server
    # whose token endpoint is elsewhere answers 404, and Dot asked to sign in again at every start.
    metadata: OAuthMetadata | None = None
    auth_server_url: str | None = None
    # What the MCP server says of itself as a protected resource (RFC 9728), found as the owner signed in: a token is
    # renewed for the resource it names.
    resource_metadata: ProtectedResourceMetadata | None = None


def sign_in_path(server: str) -> Path:
    return mcp_sign_ins_dir() / f"{server}.json"


def read_sign_in(path: Path) -> StoredSignIn | None:
    """The sign-in kept at ``path``; ``None`` when there is none. Raises McpError when the file cannot be read."""
    if not path.exists():
        return None
    try:
        return StoredSignIn.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as error:
        raise McpError(
            f"what signing in to the MCP server gave cannot be read ({type(error).__name__})", {"path": str(path)}
        ) from error


def _write(path: Path, record: StoredSignIn) -> None:
    path.parent.mkdir(mode=_DIR_MODE, parents=True, exist_ok=True)
    write_whole(path, json.dumps(record.model_dump(mode="json"), indent=2) + "\n")


def _keep_whole(path: Path, record: StoredSignIn) -> None:
    with _FILE_LOCK:
        _write(path, record)


def forget_sign_in(path: Path) -> None:
    """Delete what signing in to a server gave: Dot keeps no token of a server the owner removed."""
    with _FILE_LOCK:
        path.unlink(missing_ok=True)


def signed_in(path: Path) -> bool:
    """Whether Dot keeps tokens for the server whose sign-in is at ``path``."""
    stored: StoredSignIn | None = read_sign_in(path)
    return stored is not None and stored.tokens is not None


class FileTokenStorage:
    """The library's ``TokenStorage`` over a server's file. A client registered for another redirect address (the
    owner signed in from the phone before, from the Mac now) is not handed back, so the library registers anew. A
    server signed in to with the owner's own client (``own_client``) is handed that client, read from the owner's
    secrets, and never one of the file: no client is registered for it, and none is written."""

    def __init__(self, path: Path, redirect_uri: str, own_client: OAuthClientInformationFull | None) -> None:
        self._path: Path = path
        self._redirect_uri: str = redirect_uri
        self._own_client: OAuthClientInformationFull | None = own_client
        # The provider's context, whose authorization server is kept with the tokens it gave (:meth:`set_tokens`).
        self.context: OAuthContext | None = None

    def _read(self) -> StoredSignIn:
        stored: StoredSignIn | None = read_sign_in(self._path)
        if stored is None:
            return StoredSignIn(redirect_uri=self._redirect_uri, client=None, tokens=None, expires_at=None)
        return stored

    def _change(self, change: Callable[[StoredSignIn], StoredSignIn]) -> None:
        with _FILE_LOCK:
            _write(self._path, change(self._read()))

    async def get_tokens(self) -> OAuthToken | None:
        return (await asyncio.to_thread(self._read)).tokens

    async def set_tokens(self, tokens: OAuthToken) -> None:
        expires_at: float | None = None if tokens.expires_in is None else time.time() + tokens.expires_in
        found: dict[str, object] = {}
        if self.context is not None and self.context.oauth_metadata is not None:
            found = {"metadata": self.context.oauth_metadata, "auth_server_url": self.context.auth_server_url}
        if self.context is not None and self.context.protected_resource_metadata is not None:
            found["resource_metadata"] = self.context.protected_resource_metadata
        await asyncio.to_thread(
            self._change,
            lambda stored: stored.model_copy(update={"tokens": tokens, "expires_at": expires_at, **found}),
        )

    def _found_metadata(self) -> OAuthMetadata | None:
        return None if self.context is None else self.context.oauth_metadata

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        if self._own_client is not None:
            return self._own_client
        stored: StoredSignIn = await asyncio.to_thread(self._read)
        if stored.client is None or stored.redirect_uri != self._redirect_uri:
            return None
        return usable_client(stored.client, stored.metadata or self._found_metadata())

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        if self._own_client is not None:
            # The library registers a client only when it holds none, and it holds the owner's from the start.
            raise McpError(
                "Dot registers no client for a server that signs in with your own", {"path": str(self._path)}
            )
        usable: OAuthClientInformationFull = usable_client(client_info, self._found_metadata())
        # The library asks for the token with the client it holds, which it set before handing it here.
        if self.context is not None:
            self.context.client_info = usable
        await asyncio.to_thread(
            self._change,
            lambda stored: stored.model_copy(update={"client": usable, "redirect_uri": self._redirect_uri}),
        )


def usable_client(client: OAuthClientInformationFull, metadata: OAuthMetadata | None) -> OAuthClientInformationFull:
    """``client`` as Dot asks for a token with it. An authorization server that registers a client with a secret but
    names no way of sending it (Supabase's) wants the secret: RFC 7591 makes ``client_secret_basic`` the way of a
    registration that names none, and Dot takes ``client_secret_post`` when the server's metadata lists that and not
    basic. The library sends no secret for a client that names no way, and the server refused the token (422,
    "Required parameter: client_secret"), so the sign-in failed and the connector was left out."""
    if client.client_secret is None or client.token_endpoint_auth_method is not None:
        return client
    return client.model_copy(update={"token_endpoint_auth_method": _secret_method(metadata)})


def _secret_method(metadata: OAuthMetadata | None) -> str:
    """How a client's secret is sent to the token endpoint: ``client_secret_basic``, RFC 7591's way for a client that
    names none, unless the authorization server lists ``client_secret_post`` and not basic."""
    listed: list[str] | None = None if metadata is None else metadata.token_endpoint_auth_methods_supported
    if listed is not None and "client_secret_basic" not in listed and "client_secret_post" in listed:
        return "client_secret_post"
    return "client_secret_basic"


def callback_address(origin: str) -> str:
    """The address the authorization server sends the browser back to, on the origin of the page that signed in."""
    return f"{origin.rstrip('/')}{CALLBACK_PATH}"


def client_metadata(redirect_uri: str) -> OAuthClientMetadata:
    """The metadata Dot registers itself with: a client without a secret that comes back to ``redirect_uri``."""
    return OAuthClientMetadata(
        client_name=_CLIENT_NAME,
        redirect_uris=[AnyUrl(redirect_uri)],
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="none",
    )


def canonical_root_issuer(url: str) -> str:
    """Normalize a root authorization-server URL by stripping a trailing slash (``https://host/`` -> ``https://host``)
    while leaving non-root paths untouched (item 2929). Matches :func:`mcp.client.auth.utils.issuers_match` so RFC 9728
    servers whose ``authorization_servers`` entry carries a root trailing slash align with RFC 8414 ``issuer``
    strings."""
    parsed = urlparse(url)
    if parsed.path == "/" and not parsed.query and not parsed.fragment and parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return url


class DotOAuthClientProvider(OAuthClientProvider):
    """MCP ``OAuthClientProvider`` with root trailing-slash issuer normalization on PRM discovery (item 2929)."""

    def _select_authorization_server(self, advertised: list[str]) -> str:
        return canonical_root_issuer(super()._select_authorization_server(advertised))


def _provider(
    config: McpServerConfig,
    storage: FileTokenStorage,
    redirect_uri: str,
    redirect: Callable[[str], Awaitable[None]],
    callback: Callable[[], Awaitable[AuthorizationCodeResult]],
    expires_at: float | None,
    kept: StoredSignIn | None = None,
) -> OAuthClientProvider:
    if config.url is None:
        raise McpError("only an MCP server at a URL signs in", {"server": config.name})
    provider: OAuthClientProvider = DotOAuthClientProvider(
        server_url=config.url,
        client_metadata=client_metadata(redirect_uri),
        storage=storage,
        redirect_handler=redirect,
        callback_handler=callback,
        client_metadata_url=config.client_metadata_url,
    )
    # The library reads the tokens back from the file but not when they run out, which it learns only from a token it
    # receives itself; told it here, it renews a token that ran out while the daemon was stopped instead of using it.
    provider.context.token_expiry_time = expires_at
    # Where the token is renewed, as the sign-in found it: the token endpoint, not ``/token`` of the server's origin.
    if kept is not None and kept.metadata is not None:
        provider.context.oauth_metadata = kept.metadata
        provider.context.auth_server_url = kept.auth_server_url
    storage.context = provider.context
    if kept is not None and kept.resource_metadata is not None:
        provider.context.protected_resource_metadata = kept.resource_metadata
    return provider


class RequiredSignIn(httpx2.Auth):
    """A kept sign-in that sends no request to its server without a token: the library sends one without when it could
    not renew the token, and a server that answers without one (Google's lists its tools to anyone) would look ready
    while every call failed. Such a request ends with :data:`SIGN_IN_AGAIN` instead."""

    requires_response_body: bool = True

    def __init__(self, inner: OAuthClientProvider, server: str) -> None:
        self._inner: OAuthClientProvider = inner
        self._server: str = server

    @property
    def context(self) -> OAuthContext:
        """The library's context of the sign-in: where its tokens are renewed, and with which client."""
        return self._inner.context

    async def async_auth_flow(self, request: httpx2.Request) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        flow: AsyncGenerator[httpx2.Request, httpx2.Response] = self._inner.async_auth_flow(request)
        try:
            outgoing: httpx2.Request = await flow.__anext__()
            while True:
                if outgoing is request and "authorization" not in request.headers:
                    raise McpError(SIGN_IN_AGAIN, {"server": self._server, SIGN_IN_NEEDED: True})
                response: httpx2.Response = yield outgoing
                outgoing = await flow.asend(response)
        except StopAsyncIteration:
            return
        finally:
            await flow.aclose()


class SignInAtOnce(httpx2.Auth):
    """A new sign-in for a server that signs in but answers without a token: the library signs in on a 401 alone, and
    Clerk's server answers the ``initialize`` and lists its tools to anyone, asking for a token only when one is
    called, so a try ended with its tool list and no sign-in, though a tool that needs an account answers 401 when
    called. When the first request goes out with no token and is answered, the answer is told to the library as the 401
    it would have been; it then signs in as for any other server and sends the request again with the token. An answer
    of 401, or a token kept, goes the library's way."""

    requires_response_body: bool = True

    def __init__(self, inner: OAuthClientProvider) -> None:
        self._inner: OAuthClientProvider = inner

    async def async_auth_flow(self, request: httpx2.Request) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        flow: AsyncGenerator[httpx2.Request, httpx2.Response] = self._inner.async_auth_flow(request)
        try:
            outgoing: httpx2.Request = await flow.__anext__()
            without_token: bool = outgoing is request and "authorization" not in request.headers
            while True:
                response: httpx2.Response = yield outgoing
                if without_token and response.is_success:
                    response = httpx2.Response(httpx2.codes.UNAUTHORIZED, request=request)
                without_token = False
                outgoing = await flow.asend(response)
        except StopAsyncIteration:
            return
        finally:
            await flow.aclose()


def kept_sign_in(config: McpServerConfig) -> RequiredSignIn:
    """The sign-in the connections of runs use: the kept tokens, renewed when they run out (with the owner's own client
    for a server that takes one), and never a new sign-in, as no one would open its page: a server that asks for one,
    or a token that could not be renewed, leaves the server out with :data:`SIGN_IN_AGAIN`. Raises McpError when Dot
    keeps no tokens for the server, :data:`NOT_SIGNED_IN`, or the owner's client is not set."""
    stored: StoredSignIn | None = read_sign_in(sign_in_path(config.name))
    if stored is None or stored.tokens is None:
        raise McpError(NOT_SIGNED_IN, {"server": config.name, SIGN_IN_NEEDED: True})
    own: OAuthClientInformationFull | None = None
    if config.owner_client is not None:
        if stored.metadata is None or stored.auth_server_url is None:
            raise McpError(NOT_SIGNED_IN, {"server": config.name, SIGN_IN_NEEDED: True})
        own = own_client_info(owner_credentials(config), stored.metadata, stored.auth_server_url)

    async def refuse(_link: str) -> None:
        raise McpError(SIGN_IN_AGAIN, {"server": config.name, SIGN_IN_NEEDED: True})

    async def no_code() -> AuthorizationCodeResult:
        raise McpError(SIGN_IN_AGAIN, {"server": config.name, SIGN_IN_NEEDED: True})

    storage: FileTokenStorage = FileTokenStorage(sign_in_path(config.name), stored.redirect_uri, own)
    provider: OAuthClientProvider = _provider(
        config, storage, stored.redirect_uri, refuse, no_code, stored.expires_at, stored
    )
    return RequiredSignIn(provider, config.name)


class OwnerCredentials(FrozenModel):
    """The OAuth client the owner registered for a server, read from their secrets: its id, and its secret (``None``
    for a public client). Never written anywhere, nor logged."""

    client_id: str
    client_secret: str | None


def _secret_name(reference: str) -> str:
    """The name in a whole ``${NAME}`` reference (:data:`dotagent.config.MCP_SECRET_REFERENCE` holds it to that)."""
    matched: re.Match[str] | None = SECRET_REFERENCE.fullmatch(reference)
    if matched is None:
        raise McpError("an OAuth client is written as references to secrets, ${NAME}", {"reference": reference})
    return matched.group(1)


def owner_credentials(config: McpServerConfig) -> OwnerCredentials:
    """The id and secret of the OAuth client the owner registered for ``config``, looked up like API keys. Raises
    McpError naming the secrets that are not set (never their values), and for a server with no such client."""
    client: McpOwnerClient | None = config.owner_client
    if client is None:
        raise McpError("this MCP server signs in without a client of yours", {"server": config.name})
    id_name: str = _secret_name(client.client_id)
    secret_name: str | None = None if client.client_secret is None else _secret_name(client.client_secret)
    client_id: str | None = resolve_secret(id_name)
    client_secret: str | None = None if secret_name is None else resolve_secret(secret_name)
    missing: list[JsonValue] = [
        name
        for name, value in ((id_name, client_id), (secret_name, client_secret))
        if name is not None and (value is None or value.strip() == "")
    ]
    if missing or client_id is None:
        raise McpError(
            "the OAuth client you registered for this MCP server is not set: add it again on Settings › Connect apps",
            {"server": config.name, "missing": missing},
        )
    return OwnerCredentials(
        client_id=client_id.strip(), client_secret=None if client_secret is None else client_secret.strip()
    )


def own_client_info(
    credentials: OwnerCredentials, metadata: OAuthMetadata, auth_server_url: str
) -> OAuthClientInformationFull:
    """The owner's client as the library renews a token with it: its secret sent as the authorization server takes it
    (:func:`_secret_method`), or none for a public client; bound to the authorization server it signed in at."""
    method: str = "none" if credentials.client_secret is None else _secret_method(metadata)
    return OAuthClientInformationFull(
        client_id=credentials.client_id,
        client_secret=credentials.client_secret,
        token_endpoint_auth_method=method,
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        redirect_uris=None,
        issuer=auth_server_url,
    )


class FoundServer(FrozenModel):
    """Where a server that signs in with the owner's client sends the owner: what it says of itself as a protected
    resource, its authorization server and that server's metadata."""

    resource: ProtectedResourceMetadata
    auth_server_url: str
    metadata: OAuthMetadata


def checked_endpoint(url: str, what: str) -> str:
    """``url``, an endpoint of an authorization server Dot sends a code or a client's secret to, once it is an https
    address or an http one on this Mac. Raises McpError otherwise."""
    parts = urlparse(url)
    if parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in _LOOPBACK_HOSTS):
        return url
    raise McpError(f"the authorization server's {what} is not an https address", {"scheme": parts.scheme})


def _transient(error: Exception) -> bool:
    return isinstance(error, httpx.TransportError)


def _no_hint(_error: Exception) -> float | None:
    return None


async def _read_metadata(client: httpx.AsyncClient, url: str) -> httpx.Response:
    async def ask() -> httpx.Response:
        return await client.get(url)

    try:
        return await retry_async(ask, _transient, _no_hint, _METADATA_RETRY, "mcp_owner_client_metadata")
    except httpx.HTTPError as error:
        raise McpError(
            "the MCP server's sign-in metadata could not be read", {"url": url, "error": type(error).__name__}
        ) from error


def _resource_from_answer(url: str, status_code: int, content: bytes) -> ProtectedResourceMetadata | None:
    """The protected resource metadata in one well-known answer; ``None`` when the address is not there."""
    if status_code >= _HTTP_SERVER_ERROR:
        raise McpError("the MCP server could not say where to sign in", {"url": url, "status": status_code})
    if status_code != _HTTP_OK:
        return None
    try:
        return ProtectedResourceMetadata.model_validate_json(content)
    except ValidationError as error:
        raise McpError(
            "the MCP server's protected resource metadata cannot be read",
            {"url": url, "errors": error.error_count()},
        ) from error


async def _discover_resource_metadata(server_url: str, client: httpx.AsyncClient) -> ProtectedResourceMetadata:
    for url in build_protected_resource_metadata_discovery_urls(None, server_url):
        response: httpx.Response = await _read_metadata(client, url)
        resource: ProtectedResourceMetadata | None = _resource_from_answer(url, response.status_code, response.content)
        if resource is not None:
            return resource
    raise McpError(
        "the MCP server names no authorization server (no protected resource metadata), so a client of yours "
        "cannot sign in to it",
        {"server_url": server_url},
    )


def _checked_auth_server(server_url: str, resource: ProtectedResourceMetadata, issuer: str | None) -> str:
    """The first authorization server ``resource`` names for ``server_url``, checked against ``server_url`` and
    ``issuer``."""
    if not check_resource_allowed(resource_url_from_server_url(server_url), str(resource.resource)):
        raise McpError(
            "the MCP server's metadata is for another resource",
            {"server_url": server_url, "resource": str(resource.resource)},
        )
    auth_server_url: str = str(resource.authorization_servers[0])
    if issuer is not None and not issuers_match(auth_server_url, issuer):
        raise McpError(
            "the MCP server sends you to an authorization server other than the one your client was registered with",
            {"named": auth_server_url, "registered_with": issuer},
        )
    return auth_server_url


def _oauth_from_answer(url: str, status_code: int, content: bytes, auth_server_url: str) -> OAuthMetadata | None:
    """The authorization server's metadata in one well-known answer, checked against ``auth_server_url`` and for an
    https token endpoint; ``None`` when the address is not there."""
    if status_code >= _HTTP_SERVER_ERROR:
        raise McpError("the authorization server could not say how to sign in", {"url": url, "status": status_code})
    if status_code != _HTTP_OK:
        return None
    try:
        metadata: OAuthMetadata = OAuthMetadata.model_validate_json(content)
    except ValidationError as error:
        raise McpError(
            "the authorization server's metadata cannot be read",
            {"url": url, "errors": error.error_count()},
        ) from error
    if not issuers_match(str(metadata.issuer), auth_server_url):
        raise McpError(
            "the authorization server's metadata names another issuer",
            {"url": url, "issuer": str(metadata.issuer), "expected": auth_server_url},
        )
    checked_endpoint(str(metadata.token_endpoint), "token endpoint")
    return metadata


async def _discover_oauth_metadata(server_url: str, auth_server_url: str, client: httpx.AsyncClient) -> OAuthMetadata:
    for url in build_oauth_authorization_server_metadata_discovery_urls(auth_server_url, server_url):
        response: httpx.Response = await _read_metadata(client, url)
        metadata: OAuthMetadata | None = _oauth_from_answer(
            url, response.status_code, response.content, auth_server_url
        )
        if metadata is not None:
            return metadata
    raise McpError("the authorization server publishes no metadata", {"auth_server_url": auth_server_url})


async def found_server(server_url: str, issuer: str | None, client: httpx.AsyncClient) -> FoundServer:
    """Find where ``server_url`` signs in: its protected resource metadata, at the well-known addresses RFC 9728 names,
    and the metadata of the first authorization server it lists (RFC 8414, then OpenID's). ``issuer``, when given, is
    the only authorization server taken. Raises McpError when either cannot be found or does not hold together."""
    resource: ProtectedResourceMetadata = await _discover_resource_metadata(server_url, client)
    auth_server_url: str = _checked_auth_server(server_url, resource, issuer)
    metadata: OAuthMetadata = await _discover_oauth_metadata(server_url, auth_server_url, client)
    return FoundServer(resource=resource, auth_server_url=auth_server_url, metadata=metadata)


def resource_of(server_url: str, resource: ProtectedResourceMetadata) -> str:
    """The resource a token is asked for (RFC 8707), as the MCP library asks: the resource the server's metadata names
    when it holds the server's address, else the server's own address."""
    own: str = resource_url_from_server_url(server_url)
    named: str = str(resource.resource)
    return named if check_resource_allowed(own, named) else own


def owner_authorization_link(
    found: FoundServer,
    client: McpOwnerClient,
    client_id: str,
    redirect_uri: str,
    resource: str,
    state: str,
    challenge: str,
) -> str:
    """The authorization server's page the owner says yes on: the code flow with PKCE (S256), the scopes the client asks
    for (else every scope the server's metadata lists, as MCP's authorization says), the resource, and the client's
    further parameters."""
    scopes: list[str] = client.scopes or list(found.resource.scopes_supported or [])
    params: dict[str, str] = {
        **client.authorize_params,
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "resource": resource,
    }
    if scopes:
        params["scope"] = " ".join(scopes)
    endpoint: str = str(found.metadata.authorization_endpoint)
    return f"{endpoint}{'&' if '?' in endpoint else '?'}{urlencode(params)}"


async def exchange_owner_code(
    found: FoundServer,
    info: OAuthClientInformationFull,
    code: str,
    redirect_uri: str,
    verifier: str,
    resource: str,
    client: httpx.AsyncClient,
) -> OAuthToken:
    """Trade the sign-in's ``code`` for tokens with the owner's client (its secret as the server takes it). Raises
    McpError with the server's refusal (its status and error, never a token) when it does not give them."""
    form: dict[str, str] = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "code_verifier": verifier,
        "client_id": info.client_id,
        "resource": resource,
    }
    headers: dict[str, str] = {"Accept": "application/json"}
    secret: str | None = info.client_secret
    if secret is not None and info.token_endpoint_auth_method == "client_secret_basic":
        pair: str = f"{quote(info.client_id, safe='')}:{quote(secret, safe='')}"
        headers["Authorization"] = f"Basic {base64.b64encode(pair.encode()).decode()}"
    elif secret is not None:
        form["client_secret"] = secret
    endpoint: str = checked_endpoint(str(found.metadata.token_endpoint), "token endpoint")
    try:
        response: httpx.Response = await client.post(endpoint, data=form, headers=headers)
    except httpx.HTTPError as error:
        raise McpError(
            "the authorization server could not be reached to trade the sign-in's code",
            {"token_endpoint": endpoint, "error": type(error).__name__},
        ) from error
    if response.status_code != _HTTP_OK:
        raise McpError(
            "the authorization server refused the sign-in's code: check the client's id and secret, and that its "
            "redirect address is the one Dot shows",
            {
                "token_endpoint": endpoint,
                "status": response.status_code,
                "body": truncate_middle(response.text, _REFUSAL_CHARS),
            },
        )
    try:
        return OAuthToken.model_validate_json(response.content)
    except ValidationError as error:
        raise McpError(
            "the authorization server's tokens cannot be read",
            {"token_endpoint": endpoint, "errors": error.error_count()},
        ) from error


class _Waiting(FrozenModel):
    server: str
    link: str
    # For a sign-in on Google's page with a client of the owner's (item 4135).
    returns: McpGoogleReturn | None


# The hosts of this Mac, where an authorization server of one's own may answer over plain http.
_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1", "localhost"})


def checked_link(link: str) -> str:
    """``link``, the authorization server's page the owner is sent to, once it is an https address, or an http one on
    this Mac. The page opens it as a link, so anything else (``javascript:``, ``data:``, plain http to another host)
    is refused with :class:`McpError`: the authorization server is the MCP server's, not Dot's."""
    parts = urlparse(link)
    if parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in _LOOPBACK_HOSTS):
        return link
    raise McpError(
        "the authorization server's page is not an https address",
        {"scheme": parts.scheme, "host": parts.hostname or ""},
    )


def without_refused_prompt(link: str) -> str:
    """``link``, the authorization server's page, without the ``prompt`` its server refuses (:data:`_NO_PROMPT_HOSTS`):
    Heroku's sent the browser straight back with an error for it, so no one reached its sign-in. Any other link is
    returned as it is."""
    parts = urlparse(link)
    if parts.hostname not in _NO_PROMPT_HOSTS:
        return link
    kept: list[tuple[str, str]] = [
        (key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key != "prompt"
    ]
    return urlunparse(parts._replace(query=urlencode(kept)))


def _state_of(link: str) -> str:
    states: list[str] = parse_qs(urlparse(link).query).get("state", [])
    if len(states) != 1 or states[0] == "":
        raise McpError("the authorization server's page names no state to come back with", {"link": link})
    return states[0]


class SignIns:
    """The sign-ins under way, by the state each sent the browser off with: the link the owner opens, and the code the
    callback hands back to the flow that waits for it."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None) -> None:
        # The HTTP a sign-in with the owner's client reads metadata and trades its code over: the network (``None``),
        # or a test's transport.
        self._transport: httpx.AsyncBaseTransport | None = transport
        self._codes: dict[str, asyncio.Future[AuthorizationCodeResult]] = {}
        self._waiting: dict[str, _Waiting] = {}

    def flow(self, config: McpServerConfig, origin: str, on_link: Callable[[str], None]) -> OAuthClientProvider:
        """The library's flow for a sign-in from a page on ``origin``, which only a server that answers 401 starts:
        ``on_link`` gets the authorization server's page to send the owner to, and the flow then waits for the
        callback with the code (at most :data:`SIGN_IN_WAIT_S`)."""
        redirect_uri: str = callback_address(origin)
        path: Path = sign_in_path(config.name)
        stored: StoredSignIn | None = read_sign_in(path)
        pending: dict[str, str] = {}

        async def redirect(link: str) -> None:
            link = without_refused_prompt(link)
            state: str = _state_of(checked_link(link))
            self._expect(state, config.name, link, None)
            pending["state"] = state
            on_link(link)

        async def callback() -> AuthorizationCodeResult:
            return await self._code_of(pending["state"], config.name)

        return _provider(
            config,
            FileTokenStorage(path, redirect_uri, None),
            redirect_uri,
            redirect,
            callback,
            None if stored is None else stored.expires_at,
            stored,
        )

    def _expect(self, state: str, server: str, link: str, returns: McpGoogleReturn | None) -> None:
        """Wait for the browser to come back with ``state`` from ``link``, the sign-in page of ``server``."""
        self._codes[state] = asyncio.get_running_loop().create_future()
        self._waiting[state] = _Waiting(server=server, link=link, returns=returns)
        log.info("mcp_sign_in_link", server=server)

    def return_of(self, link: str) -> McpGoogleReturn | None:
        """What the waiting sign-in on ``link`` needs of the owner's Google client; ``None`` for any other sign-in."""
        return self._waiting[_state_of(link)].returns

    async def _code_of(self, state: str, server: str) -> AuthorizationCodeResult:
        """What the browser brought back with ``state``, within :data:`SIGN_IN_WAIT_S`."""
        try:
            async with asyncio.timeout(SIGN_IN_WAIT_S):
                return await self._codes[state]
        except TimeoutError as error:
            raise McpError(
                "no one came back from the sign-in page in time", {"server": server, "waited_s": SIGN_IN_WAIT_S}
            ) from error
        finally:
            self._codes.pop(state, None)
            self._waiting.pop(state, None)

    async def sign_in_with_owner_client(
        self, config: McpServerConfig, origin: str, on_link: Callable[[str], None]
    ) -> None:
        """Sign in to ``config``, a server that takes the owner's own OAuth client, from a page on ``origin``: find its
        authorization server, hand ``on_link`` the page the owner says yes on, wait for the code (at most
        :data:`SIGN_IN_WAIT_S`), trade it with the client's secret and keep the tokens, with where they are renewed.
        Raises McpError when any step fails; what was kept before stays until a sign-in succeeds."""
        if config.url is None or config.owner_client is None:
            raise McpError(
                "only an MCP server at a URL with a client of yours signs in with it", {"server": config.name}
            )
        redirect_uri: str = callback_address(origin)
        credentials: OwnerCredentials = await asyncio.to_thread(owner_credentials, config)
        async with httpx.AsyncClient(
            transport=self._transport, timeout=_HTTP_TIMEOUT_S, headers={"Accept": "application/json"}
        ) as client:
            found: FoundServer = await found_server(config.url, config.owner_client.issuer, client)
            info: OAuthClientInformationFull = own_client_info(credentials, found.metadata, found.auth_server_url)
            verifier: str = new_verifier()
            state: str = new_state()
            resource: str = resource_of(config.url, found.resource)
            link: str = checked_link(
                owner_authorization_link(
                    found, config.owner_client, info.client_id, redirect_uri, resource, state, challenge_of(verifier)
                )
            )
            returns: McpGoogleReturn | None = await google_return(link, redirect_uri, client)
            self._expect(state, config.name, link, returns)
            on_link(link)
            came: AuthorizationCodeResult = await self._code_of(state, config.name)
            try:
                validate_authorization_response_iss(came.iss, found.metadata)
            except OAuthFlowError as error:
                raise McpError(
                    "the sign-in came back from another authorization server", {"server": config.name, "iss": came.iss}
                ) from error
            tokens: OAuthToken = await exchange_owner_code(
                found, info, came.code, redirect_uri, verifier, resource, client
            )
        expires_at: float | None = None if tokens.expires_in is None else time.time() + tokens.expires_in
        record: StoredSignIn = StoredSignIn(
            redirect_uri=redirect_uri,
            client=None,
            tokens=tokens,
            expires_at=expires_at,
            metadata=found.metadata,
            auth_server_url=found.auth_server_url,
            resource_metadata=found.resource,
        )
        path: Path = sign_in_path(config.name)
        await asyncio.to_thread(_keep_whole, path, record)
        log.info("mcp_owner_client_signed_in", server=config.name, refresh=tokens.refresh_token is not None)

    def answer(self, state: str, code: str | None, issuer: str | None, error: str | None) -> str | None:
        """Hand what the authorization server sent back to the sign-in that waits for it; the server's name, or
        ``None`` when no sign-in waits with ``state``. An ``error`` (the owner said no) ends the sign-in with it."""
        waiting: asyncio.Future[AuthorizationCodeResult] | None = self._codes.get(state)
        sign_in: _Waiting | None = self._waiting.get(state)
        if waiting is None or sign_in is None or waiting.done():
            return None
        if error is not None or code is None:
            waiting.set_exception(
                McpError("the sign-in was not completed", {"server": sign_in.server, "error": error or "no code"})
            )
        else:
            waiting.set_result(AuthorizationCodeResult(code=code, state=state, iss=issuer))
        return sign_in.server
