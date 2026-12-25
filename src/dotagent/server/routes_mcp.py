"""Routes of the MCP servers on Settings › Connect apps (items 279 and 316): every server Dot has with where it stands,
the catalogue's services, adding one, connecting one again (signing in again) and removing one, and the page an
authorization server sends the browser back to after a sign-in (``/oauth/callback``, outside ``/api``, so that it needs
no token; its page is :mod:`dotagent.server.callback_page`).

Adding a server tries it first: Dot connects to it once with a sign-in the owner can give (only a server that answers
401 asks for one), keeps it once it answered with its tools, and connects it again as runs do, its tools offered to
the runs that start after. The sign-in happens in the owner's own browser, on the page the add answers with, and comes
back to the address of the page the owner added it from (the Mac's, or the one their phone reaches it at).

A server whose authorization server registers no client signs in with an OAuth client the owner registered there (item
2111): a service of the catalogue that takes one (Google's) asks for its id and secret as for a key, and a server added
by its address may carry one (``client``). Dot keeps both in its ``.env`` as ``MCP_<NAME>_CLIENT_ID`` and
``MCP_<NAME>_CLIENT_SECRET``, signs in before it tries the server (:meth:`SignIns.sign_in_with_owner_client`), and
takes them out with the server. Gmail, Drive and Calendar share one client under names of its own, which stays when
one of them is removed (item 4041, :mod:`dotagent.mcp.google_client`). GitHub's server has a read-only switch (item
2113, ``PUT .../read-only``).

A paired phone adds a service of the catalogue with the secrets it names, as it saves an AI service's key (item 4010,
:func:`dotagent.mcp.catalogue.phone_may_add`): each phone has a limit on its adds, and the owner is told of each, and of
a removal that takes a key with it, never of a value. A phone's removals count under the same limit as its adds."""

import asyncio
import ipaddress
import re
import shlex
import time
import traceback
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from secrets import token_hex
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from mcp.client.auth.oauth2 import OAuthClientProvider
from mcp.types import GetPromptResult
from pydantic import JsonValue, ValidationError
from starlette.types import Scope

from dotagent.browser.safety import browser_host
from dotagent.config import McpOwnerClient, McpServerConfig
from dotagent.config_edit import set_builtin_server
from dotagent.connections.directory import logo_of_service, mark_of_service
from dotagent.core.errors import ConfigError, DotError, McpError, NotFoundError, PhoneRefused, RunConflict
from dotagent.core.logs import get_logger
from dotagent.core.paths import (
    added_servers_path,
    config_path,
    connected_servers_path,
    env_file_path,
    payment_keys_path,
    plugin_approvals_path,
    plugins_dir,
)
from dotagent.core.text import mask_known, redact_known
from dotagent.help.added import read_added_servers
from dotagent.help.added import remove_server as take_back_added_server
from dotagent.help.elsewhere import dot_server_name
from dotagent.mcp.builtin import builtin_servers, switch_of
from dotagent.mcp.catalogue import (
    MCP_SERVICES,
    McpService,
    client_names,
    mac_only,
    on_this_install,
    phone_adds_by_name_alone,
    phone_may_add,
    secret_stem,
    unversioned,
)
from dotagent.mcp.connected import ConnectedServers, forget_connected, keep_connected, read_connected
from dotagent.mcp.github import LOCKDOWN_HEADER, READ_ONLY_HEADER, read_only_of, with_read_only
from dotagent.mcp.hub import McpHub
from dotagent.mcp.launch import SECRET_REFERENCE, referenced_secrets
from dotagent.mcp.masking import hidden_typed, hidden_values, masked_error, shown_command, shown_url
from dotagent.mcp.signin import (
    CALLBACK_PATH,
    SIGN_IN_NEEDED,
    SIGN_IN_WAIT_S,
    SignInAtOnce,
    SignIns,
    callback_address,
    forget_sign_in,
    kept_sign_in,
    sign_in_path,
    signed_in,
)
from dotagent.mcp.starters import prompt_draft
from dotagent.mcp.types import LEFT_OUT_PATH, LeftOutTool, McpCatalogue, McpFailure, McpGoogleReturn
from dotagent.notify.owner import tell_owner
from dotagent.oauth.accounts import CameBack, denial_reason
from dotagent.payments.keys import PaymentKeys, key_waits, mcp_add_message, phone_signed, untrusted_face_id
from dotagent.plugins.approval import forget_plugin
from dotagent.plugins.removal import is_dots_own, move_to_trash, trash_folder
from dotagent.plugins.types import Plugin, ServerDefinition
from dotagent.proactive.defaults import give_defaults_safely
from dotagent.secrets import (
    held_without_keychain,
    known_secrets,
    parse_env_file,
    remove_env_value,
    write_env_value,
)
from dotagent.server.callback_page import Callback, Outcome, Subject, account_callback, render, status_of
from dotagent.server.context import ServerContext
from dotagent.server.guard import (
    DOT_PAIR,
    PHONE_STATE,
    from_a_phone,
    mac_only_context,
    origin_is_local,
    refuse_from_a_phone,
)
from dotagent.server.phone_changes import (
    PHONE_CHANGES,
    PHONE_CHANGES_WINDOW_S,
    PhoneLimit,
    phone_label,
    phone_of,
)
from dotagent.server.phones import PairedPhones
from dotagent.server.plugin_servers import SpentApprovals, approve_server, reread_plugins, waiting_view
from dotagent.server.routes_phone import asking_phone
from dotagent.server.views import (
    KEY_CHARS,
    KEY_WORD,
    McpAddChallenge,
    McpAddChallengeView,
    McpAllow,
    McpBack,
    McpClientAdd,
    McpLeftOut,
    McpOfferedTool,
    McpOfferedView,
    McpOrigin,
    McpPluginApproval,
    McpPromptDraft,
    McpPromptRequest,
    McpReadOnly,
    McpReconnect,
    McpServerAdd,
    McpServerState,
    McpServersView,
    McpServerView,
    McpServiceView,
    McpSwitch,
    ServiceSecretView,
    ServiceStepView,
)
from dotagent.tools.mcp import refresh_mcp_tools
from dotagent.web.addresses import is_private_text

log = get_logger(__name__)

# How long adding a server or signing in waits before it answers the page: until the sign-in page is known or the try
# ended, at most this long; the page asks again until the try ends.
_ANSWER_WITHIN_S: float = 20.0
# What a try that may sign in waits for besides the owner: the server's start and the exchange of the code.
_TRY_MARGIN_S: float = 60.0
# How long the first try of a server started on this Mac may take to start (item 535): npx and uvx fetch its package
# then, which took from 52 seconds to more than five minutes on a cold cache. The server kept keeps its own limit, as a
# daemon start waits for every server; later starts find the package in the cache.
FIRST_START_S: float = 300.0
_SSE_SUFFIX: str = "/sse"
_URL_SCHEMES: tuple[str, ...] = ("http://", "https://")
_NAME_RULE: str = "a server's name is lowercase letters, digits and dashes, at most 24, starting with a letter"
_TAKEN_NAME: str = "another connected app has its name"
# The address of Dot Next a sign-in it started comes back to (item 2459): its own scheme, which ends the sign-in sheet.
APP_RETURN: str = "dotnext://connect-apps/signed-in"
_SEE_OTHER: int = 303
# Where a tell of a phone's change leads: the page of the connected apps.
CONNECTORS_ROUTE: str = "#/settings/connectors"
# The headers of GitHub's server that only narrow what it gives: an owner's choice of them is not another setup.
_NARROWING_HEADERS: frozenset[str] = frozenset({READ_ONLY_HEADER.lower(), LOCKDOWN_HEADER.lower()})


@dataclass(frozen=True)
class _Written:
    """What an add wrote into Dot's ``.env``, by name: the value typed (``typed``) and what the name held before
    (``replaced``, ``None`` for nothing)."""

    typed: Mapping[str, str]
    replaced: Mapping[str, str | None]


_NOTHING_WRITTEN: _Written = _Written(typed={}, replaced={})


@dataclass
class _Try:
    """Dot trying a server now, or the last try that failed: what it keeps once the server answers, where it is set up,
    the page the owner signs in on, why the try failed, a signal for each of those news, where the browser that signed
    in is sent once the code is back (``back``, item 2459), what its add wrote (``written``, item 4010), and the typed
    values its error must not say (``hidden``, item 4041), and what a sign-in on Google's page needs of the owner's
    client (``google``, item 4135)."""

    config: McpServerConfig
    origin: McpOrigin
    news: asyncio.Event
    task: asyncio.Task[None] | None
    link: str | None
    error: str | None
    back: McpBack
    written: _Written
    hidden: tuple[str, ...]
    google: McpGoogleReturn | None

    def running(self) -> bool:
        return self.task is not None and not self.task.done()


def _answer(callback: Callback) -> HTMLResponse:
    """The page for how a sign-in came out, with the status that says it."""
    return HTMLResponse(render(callback), status_code=status_of(callback.outcome))


def app_return(server: str, outcome: Outcome) -> str:
    """Where the sign-in sheet of Dot Next is sent once its code is back (item 2459): the app's own address, which ends
    the sheet, with the server and how it came out. It carries neither the code nor a token: the daemon trades the
    code, and the app reads where the server stands as it does for any other."""
    return f"{APP_RETURN}?{urlencode({'server': server, 'outcome': outcome})}"


def _back_to_app(server: str, outcome: Outcome) -> RedirectResponse:
    return RedirectResponse(app_return(server, outcome), status_code=_SEE_OTHER)


def _address(config: McpServerConfig, origin: McpOrigin) -> str:
    """Where the server is, as the page and the API show it: a key put in its URL or in an argument of its command is
    the owner's, and is not given back (item 558). A server that comes with Dot is started on the Python Dot runs on,
    whose path says nothing to the owner: it shows as ``python``."""
    if config.url is not None:
        return shown_url(config.url)
    return shown_command("python" if origin == "builtin" else config.command or "", config.args)


def service_of(config: McpServerConfig) -> str | None:
    """The service of the catalogue ``config`` is a server of: the one at its URL, or the one started by its command
    and first arguments (the package), so that a server added by hand wears the service's mark too (item 408). The
    version written after a package is not compared (item 695): the catalogue pins one, and a server added before it did
    (with ``@latest`` or none) is the service's still."""
    config = on_this_install(config)
    for service in MCP_SERVICES:
        if service.url is not None and service.url == config.url:
            return service.id
        if service.command is not None and service.command == config.command:
            package: tuple[str, ...] = tuple(unversioned(arg) for arg in service.args if not arg.startswith("-"))
            given: tuple[str, ...] = tuple(unversioned(arg) for arg in config.args if not arg.startswith("-"))
            if package and package == given[: len(package)]:
                return service.id
    return None


def known_to_sign_in(config: McpServerConfig) -> bool:
    """Whether ``config`` is a server that signs in, as a try that has not signed in yet knows it: one that did before,
    or a service of the catalogue that does (item 3490). A server added by its address is not known to, and is signed
    in to when it asks."""
    service_id: str | None = service_of(config)
    return config.oauth or any(one.signs_in for one in MCP_SERVICES if one.id == service_id)


def _host_of(url: str) -> str:
    """The host of ``url`` with its port: the page names the server by it, and never shows the rest of the address,
    where a key may be."""
    parts = urlsplit(url)
    return parts.netloc.rpartition("@")[2]


def mcp_subject(name: str, config: McpServerConfig | None) -> Subject:
    """The server a sign-in is for, as the callback page names it: the service of the catalogue it is a server of, with
    its mark and the host it is at, else the server's own name (and its host)."""
    service_id: str | None = None if config is None else service_of(config)
    service: McpService | None = next((one for one in MCP_SERVICES if one.id == service_id), None)
    return Subject(
        name=name if service is None else service.name,
        detail=None if config is None or config.url is None else _host_of(config.url),
        mark=None if service_id is None else logo_of_service(service_id),
    )


def kept_secret_names(service: McpService) -> dict[str, str]:
    """The names Dot keeps a service's secrets under in its ``.env``, by the names the service knows them by:
    ``MCP_<SERVICE>_<NAME>``, so that two services' keys of the same name stay apart (item 408), or the name the
    services that share a secret keep it under (item 4041)."""
    stem: str = secret_stem(service.id)
    return {
        secret.name: f"{stem}{secret.name}" if secret.kept_as is None else secret.kept_as for secret in service.secrets
    }


def client_entries(server: str, client: McpClientAdd) -> dict[str, str]:
    """What goes into Dot's ``.env`` for ``client``: its id, and its secret when it has one, each one line. Raises
    ConfigError for an empty id or secret, or one of several lines."""
    id_name, secret_name = client_names(server)
    values: dict[str, str] = {id_name: client.client_id.strip()}
    if client.client_secret is not None:
        values[secret_name] = client.client_secret.strip()
    broken: list[JsonValue] = [name for name, value in values.items() if len(value.splitlines()) != 1]
    if broken:
        raise ConfigError(
            "an OAuth client's id and secret are one line each, not empty", {"server": server, "secrets": broken}
        )
    return values


def owner_client_of(server: str, client: McpClientAdd) -> McpOwnerClient:
    """The owner's client of a server added by its address, as its config refers to it: the names of
    :func:`client_names`, and the scopes asked for. Raises ConfigError for a scope that is not one word."""
    id_name, secret_name = client_names(server)
    try:
        return McpOwnerClient(
            client_id="${" + id_name + "}",
            client_secret=None if client.client_secret is None else "${" + secret_name + "}",
            scopes=[scope for scope in client.scopes if scope.strip() != ""],
            authorize_params={},
            issuer=None,
        )
    except ValidationError as error:
        raise ConfigError("a scope is one word, with no space in it", {"server": server}) from error


def secret_entries(service: McpService, given: Mapping[str, str]) -> dict[str, str]:
    """What goes into Dot's ``.env`` for the secrets ``given`` for ``service``, by the names Dot keeps them under: every
    secret of the service, none other, none empty. Raises ConfigError otherwise, naming what is missing."""
    kept: dict[str, str] = kept_secret_names(service)
    missing: list[JsonValue] = [name for name in kept if given.get(name, "").strip() == ""]
    unknown: list[JsonValue] = [name for name in sorted(set(given) - set(kept))]
    if missing or unknown:
        raise ConfigError(
            "the service asks for its secrets by name", {"service": service.id, "missing": missing, "unknown": unknown}
        )
    # A value is one line, as the env file's writer takes it (every line boundary str.splitlines knows, not the
    # newline alone): refused here, before any of them is written, so a service with two keys never keeps one alone.
    broken: list[JsonValue] = [name for name in kept if len(given[name].strip().splitlines()) != 1]
    if broken:
        raise ConfigError("a secret is one line", {"service": service.id, "secrets": broken})
    if "ADC_FILE" in kept:
        adc = Path(given["ADC_FILE"].strip())
        if not adc.is_absolute() or not adc.is_file():
            raise ConfigError(
                "enter the absolute path of the existing ADC file that Google Cloud CLI printed",
                {"service": service.id},
            )
    return {kept[name]: given[name].strip() for name in kept}


def kept_secrets_suffice(service: McpService, given: Mapping[str, str]) -> bool:
    """Whether none was typed and Dot holds every secret of ``service`` already: it is added with those (item 4010)."""
    kept: dict[str, str] = kept_secret_names(service)
    return not given and bool(kept) and all(held_without_keychain(name) for name in kept.values())


def service_config(service: McpService) -> McpServerConfig:
    """The server of ``service``, its headers or env referring to the secrets by the names Dot keeps them under."""
    kept: dict[str, str] = kept_secret_names(service)

    def renamed(value: str) -> str:
        return SECRET_REFERENCE.sub(lambda match: "${" + kept.get(match.group(1), match.group(1)) + "}", value)

    if service.url is not None:
        headers: dict[str, str] = {key: renamed(value) for key, value in service.headers.items()}
        client: McpOwnerClient | None = service.owner_client
        if client is not None:
            client = client.model_copy(
                update={
                    "client_id": renamed(client.client_id),
                    "client_secret": None if client.client_secret is None else renamed(client.client_secret),
                }
            )
        return McpServerConfig(
            name=service.id,
            url=service.url,
            transport="http",
            headers=headers,
            oauth=client is not None,
            owner_client=client,
            allow=list(service.allow),
        )
    env: dict[str, str] = {key: renamed(value) for key, value in service.env.items()}
    return McpServerConfig(
        name=service.id, command=service.command, args=list(service.args), env=env, allow=list(service.allow)
    )


def first_try(config: McpServerConfig) -> McpServerConfig:
    """``config`` as the try that adds it starts it: a server started on this Mac is given :data:`FIRST_START_S` to
    start when its own limit is shorter; a server at a URL is left as it is, as its try waits for the sign-in."""
    if config.command is None or config.startup_timeout_s >= FIRST_START_S:
        return config
    return config.model_copy(update={"startup_timeout_s": FIRST_START_S})


def requested_service(body: McpServerAdd) -> McpService | None:
    """The service of the catalogue ``body`` names, None when it names none; NotFoundError for one it has not."""
    if body.service is None:
        return None
    service: McpService | None = next((one for one in MCP_SERVICES if one.id == body.service), None)
    if service is None:
        raise NotFoundError("the list of apps has no such app", {"service": body.service})
    return service


def refuse_phone_add(scope: Scope, body: McpServerAdd) -> None:
    """Refuse what a phone asks to add but a service of the catalogue that :func:`phone_may_add` lets it add, named by
    its id, with the secrets that service names (items 2459 and 4010): no client, no name and no address of its own, and
    no secret the service does not name. A value is a word of printable characters, as an AI service's key is. Raises
    PhoneRefused, or ConfigError for a value that is not such a word."""
    service: McpService | None = requested_service(body)
    named: set[str] = set() if service is None else {secret.name for secret in service.secrets}
    if (
        service is None
        or not phone_may_add(service)
        or not set(body.secrets) <= named
        or body.client is not None
        or body.name is not None
        or body.address is not None
    ):
        refuse_from_a_phone(scope, "add this connected app", DOT_PAIR)
    broken: list[JsonValue] = [name for name, value in body.secrets.items() if not _is_key_word(value.strip())]
    if broken:
        raise ConfigError(
            "a key is one word, with no space in it and no letter outside ASCII",
            {"service": body.service, "secrets": broken},
        )


def _is_key_word(value: str) -> bool:
    return len(value) <= KEY_CHARS and re.fullmatch(KEY_WORD, value) is not None


# The Face ID challenges a phone was issued to add a server by address (item 3511), by phone id: nonce, expiry,
# name and address. One per phone, in memory only, claimed before the signature is judged, as item 3499's are.
type _AddChallenges = dict[str, tuple[str, int, str, str]]
_ADD_CHALLENGE_TTL_S: int = 60


def _phone_address_refusal(address: str) -> str | None:
    """Why a phone may not add a server at ``address`` even with Face ID, or ``None`` for a remote https address:
    a command Dot would start, a typed key in the address, and a local or private address stay on the Mac."""
    if not address.startswith("https://"):
        return "a phone cannot add a connected app that is not at an https address: do it in Dot Pair on your Mac"
    parts = urlsplit(address)
    host: str = (browser_host(parts.hostname or "") or "").removesuffix(".")  # as a browser reads it
    if parts.username is not None or parts.password is not None:
        return "a phone cannot add a connected app with a key typed into its address: do it in Dot Pair on your Mac"
    try:
        ipaddress.ip_address(host)
    except ValueError:
        local: bool = host == "localhost" or host.endswith((".localhost", ".local", ".internal"))
    else:
        local = is_private_text(host)
    if not host or local:
        return "a phone cannot add a connected app at a local or private address: do it in Dot Pair on your Mac"
    return None


async def _check_phone_add(scope: Scope, body: McpServerAdd, challenges: _AddChallenges) -> None:
    """Refuse what a phone asks to add but a catalogue service :func:`refuse_phone_add` lets it add, or a remote
    https server whose issued challenge, spent here, its own registered key signed (item 3511)."""
    if body.service is not None:
        refuse_phone_add(scope, body)
        return
    if body.secrets or body.client is not None:
        raise PhoneRefused(
            "a phone cannot add a connected app with a key or a client typed in: do it in Dot Pair on your Mac",
            mac_only_context(DOT_PAIR),
        )
    if body.name is None or body.address is None:
        refuse_from_a_phone(scope, "add this connected app", DOT_PAIR)
        return
    name, address = body.name.strip(), body.address.strip()
    refusal: str | None = _phone_address_refusal(address)
    if refusal is not None:
        raise PhoneRefused(refusal, mac_only_context(DOT_PAIR))
    phone: str = str(scope["state"][PHONE_STATE])
    issued: tuple[str, int, str, str] | None = challenges.pop(phone, None)
    message: bytes = mcp_add_message(phone, body.nonce, body.expires_at, name, address)
    keys = await asyncio.to_thread(PaymentKeys(payment_keys_path()).read)
    if (
        issued != (body.nonce, body.expires_at, name, address)
        or time.time() > body.expires_at
        or not phone_signed(keys, phone, message, body.signature)
    ):
        log.warning("mcp_phone_add_refused", server=name, phone=phone)
        if key_waits(keys, phone):
            raise untrusted_face_id()
        raise PhoneRefused("adding this connected app needs a fresh Face ID yes on this phone", {})


def requested_server(body: McpServerAdd) -> McpServerConfig:
    """The server ``body`` asks to add: a service of the catalogue (with its secrets given, item 408), a URL (SSE when
    its path ends in ``/sse``), or a command line. Raises NotFoundError for a service the catalogue does not have,
    ConfigError for the rest."""
    service: McpService | None = requested_service(body)
    if service is not None:
        if body.client is not None:
            raise ConfigError("a service of the list brings its own way to sign in", {"service": service.id})
        if not kept_secrets_suffice(service, body.secrets):
            secret_entries(service, body.secrets)
        return service_config(service)
    if body.name is None or body.address is None or body.address.strip() == "":
        raise ConfigError("name a service of the list, or a server's name and its address", {})
    name: str = body.name.strip()
    address: str = body.address.strip()
    if body.client is not None and not address.startswith(_URL_SCHEMES):
        raise ConfigError("an OAuth client of yours signs in to a server at a URL, not a command", {"name": name})
    try:
        if address.startswith(_URL_SCHEMES):
            sse: bool = urlsplit(address).path.rstrip("/").endswith(_SSE_SUFFIX)
            if body.client is None:
                return McpServerConfig(name=name, url=address, transport="sse" if sse else "http")
            client_entries(name, body.client)
            return McpServerConfig(
                name=name,
                url=address,
                transport="sse" if sse else "http",
                oauth=True,
                owner_client=owner_client_of(name, body.client),
            )
        words: list[str] = shlex.split(address)
        return McpServerConfig(name=name, command=words[0], args=words[1:])
    except ValidationError as error:
        wrong_name: bool = any(part == "name" for issue in error.errors() for part in issue["loc"])
        raise ConfigError(
            _NAME_RULE if wrong_name else "the address is neither a URL nor a command line",
            {"name": name, "address": address},
        ) from error
    except ValueError as error:
        # shlex: an unclosed quote.
        raise ConfigError("the command line cannot be read", {"address": address, "error": str(error)}) from error


def _same_server(kept: McpServerConfig, asked: McpServerConfig) -> bool:
    """Whether ``asked`` is the server ``kept``: at the same address, or started by the same command line."""
    return (kept.url, kept.command, kept.args) == (asked.url, asked.command, asked.args)


def _without_narrowing(config: McpServerConfig) -> McpServerConfig:
    """``config`` without what an owner narrows on it, or what a sign-in adds: its actions, GitHub's read-only switch
    and lockdown, and whether it signed in."""
    config = on_this_install(config)
    headers: dict[str, str] = {
        key: value for key, value in config.headers.items() if key.lower() not in _NARROWING_HEADERS
    }
    return config.model_copy(
        update={"headers": headers, "allow": [], "oauth": False, "transport": config.transport_kind()}
    )


def _on_listed_client(kept: McpServerConfig, asked: McpServerConfig) -> McpServerConfig:
    """``kept`` referring to the client the listed server ``asked`` refers to, when it refers to the server's own
    names, where a Google app's client was before item 4041."""
    own: McpOwnerClient | None = kept.owner_client
    listed: McpOwnerClient | None = asked.owner_client
    if own is None or listed is None:
        return kept
    before: tuple[str, str] = client_names(asked.name)
    if (own.client_id, own.client_secret) != ("${" + before[0] + "}", "${" + before[1] + "}"):
        return kept
    shared: McpOwnerClient = own.model_copy(
        update={"client_id": listed.client_id, "client_secret": listed.client_secret}
    )
    return kept.model_copy(update={"owner_client": shared})


def set_up_as_listed(kept: McpServerConfig, asked: McpServerConfig) -> bool:
    """Whether ``kept`` is the server ``asked``, which the list wrote, but for what the owner narrowed on it (item
    4010): the same address, headers, client and every other setting."""
    owner: bool = asked.owner_client is not None
    kept = _on_listed_client(kept, asked)
    return _without_narrowing(kept).model_copy(update={"oauth": owner}) == _without_narrowing(asked).model_copy(
        update={"oauth": owner}
    )


def chosen_tools(wanted: tuple[str, ...], offered: tuple[str, ...]) -> list[str]:
    """The allow list for the tools ``wanted`` of a server that lists ``offered``: each once, in the server's order, and
    none when every one is wanted, so that the server offers all of its tools, those it adds later too. Raises
    ConfigError for none, or a name the server does not list."""
    picked: set[str] = set(wanted)
    missing: list[JsonValue] = [name for name in sorted(picked - set(offered))]
    if missing:
        raise ConfigError("the connected app does not offer these actions", {"missing": missing})
    if not picked:
        raise ConfigError("choose at least one action", {"chosen": 0, "offered": len(offered)})
    if picked == set(offered):
        return []
    return [name for name in offered if name in picked]


_Everything = Callable[[], Awaitable[dict[str, tuple[McpServerConfig, McpOrigin]]]]
_Start = Callable[[McpServerConfig, McpOrigin, str, McpBack, _Written], Awaitable[McpServerView]]
_Listing = Callable[[], Awaitable[McpServersView]]
_PageOrigin = Callable[[str], str]
_BuiltinNow = Callable[[str], McpServerConfig | None]
_PluginOf = Callable[[str], str | None]
_View = Callable[[McpServerConfig, McpOrigin], McpServerView]
_ChosenServer = Callable[[str], Awaitable[McpServerConfig]]


def _replaced_before(name: str, held: str | None, running: tuple[_Written, ...]) -> str | None:
    """What a new try puts back for ``name``, which held ``held`` as it wrote there: when that is the value a try still
    under way typed, what that one puts back, as its value has not worked yet (item 4041)."""
    for other in running:
        if other.typed.get(name) == held and name in other.replaced:
            return other.replaced[name]
    return held


async def _write_add_secrets(body: McpServerAdd, config: McpServerConfig, running: tuple[_Written, ...]) -> _Written:
    """Write what ``body`` gives into Dot's ``.env``, under the names the server's ``config`` refers to (items 408 and
    2111), once nothing stands in the add's way and every one of them is there (they are refused before any is
    written). ``running``: what the tries under way wrote."""
    service: McpService | None = requested_service(body)
    entries: dict[str, str] = {}
    if service is not None and service.secrets and not kept_secrets_suffice(service, body.secrets):
        entries.update(secret_entries(service, body.secrets))
    if body.client is not None:
        entries.update(client_entries(config.name, body.client))
    replaced: dict[str, str | None] = {}
    for name, value in entries.items():
        held: str | None = await asyncio.to_thread(write_env_value, env_file_path(), name, value)
        replaced[name] = _replaced_before(name, held, running)
    return _Written(typed=entries, replaced=replaced)


@dataclass
class _Adding:
    """What adding and removing connected apps holds while the daemon runs (item 4010): the lock under which one add or
    removal at a time looks at what stands in its way and writes, the limit on each phone's changes, and the paired
    phones, for the name the owner is told."""

    phones: PairedPhones
    lock: asyncio.Lock
    limit: PhoneLimit


async def _clear_the_way(
    scope: Scope,
    body: McpServerAdd,
    asked: McpServerConfig,
    *,
    everything: _Everything,
    tries: dict[str, _Try],
) -> McpServerConfig:
    """The server to add for ``asked``, once nothing stands in its way: another's server of its name, a try under way,
    and, from a phone, a server of the name that the owner set up otherwise. A phone that adds a service of the list
    again keeps what the owner narrowed on it. A sign-in a server of the name left behind is forgotten."""
    found: tuple[McpServerConfig, McpOrigin] | None = (await everything()).get(asked.name)
    if found is not None and found[1] != "connected":
        raise RunConflict(_TAKEN_NAME, {"server": asked.name, "set_up": found[1]})
    config: McpServerConfig = asked
    if from_a_phone(scope) and found is not None:
        # A phone adds a server again, never in place of another of that name the owner added on the Mac (the
        # security review of item 2459).
        listed: bool = body.service is not None
        if not (set_up_as_listed(found[0], asked) if listed else _same_server(found[0], asked)):
            refuse_from_a_phone(scope, "replace a connected app added on the Mac", DOT_PAIR)
        config = found[0].model_copy(update={"owner_client": asked.owner_client}) if listed else asked
    current: _Try | None = tries.get(config.name)
    if current is not None and current.running():
        raise RunConflict("Dot is trying this server already", {"server": config.name})
    if found is None or not _same_server(found[0], config) or config.owner_client is not None:
        # What signing in to a server of this name gave is that server's: tokens issued for another address are
        # never sent to this one (item 558). A name no server has any more has left its sign-in behind. A server
        # added with a client of the owner's is signed in to with the client just given (item 2111).
        await asyncio.to_thread(forget_sign_in, sign_in_path(config.name))
    return config


async def _tell_phone_change(ctx: ServerContext, adding: _Adding, phone: str, done: str, server: str) -> None:
    """Tell the owner that the phone ``phone`` ``done`` (added, removed) ``server``, and nothing of a key."""
    name: str = phone_label(adding.phones.listed(), phone)
    await tell_owner(
        ctx.runtime.bus,
        "A connected app was changed from a phone",
        f"{name} (phone {phone}) {done} {server}. If it was not you, remove that phone on your Mac and look at your "
        "connected apps.",
        CONNECTORS_ROUTE,
        "guard",
        "",
    )


async def _add_server(
    body: McpServerAdd,
    request: Request,
    *,
    ctx: ServerContext,
    adding: _Adding,
    page_origin: Callable[[str], str],
    everything: _Everything,
    tries: dict[str, _Try],
    start: _Start,
    challenges: _AddChallenges,
) -> McpServerView:
    phone: str | None = phone_of(request)
    if phone is not None:
        await _check_phone_add(request.scope, body, challenges)
    page: str = page_origin(body.origin)
    asked: McpServerConfig = requested_server(body)
    service: McpService | None = requested_service(body)
    # The limit is asked and the add counted under the lock that runs one add at a time, so adds sent at once are
    # counted one after the other, and only one that went through counts.
    async with adding.lock:
        if phone is not None and service is not None:
            adding.limit.refuse_past(phone)
        config: McpServerConfig = await _clear_the_way(request.scope, body, asked, everything=everything, tries=tries)
        running: tuple[_Written, ...] = tuple(one.written for one in tries.values() if one.running())
        written: _Written = await _write_add_secrets(body, config, running)
        if phone is not None:
            log.info("mcp_server_added_from_phone", server=config.name, phone=phone, secrets=list(written.typed))
        if phone is not None and service is not None:
            adding.limit.count(phone)
            done: str = "saved a new key and added" if written.typed else "added"
            await _tell_phone_change(ctx, adding, phone, done, service.name)
    return await start(config, "connected", page, body.back, written)


async def _connect_again(
    name: str,
    body: McpReconnect,
    *,
    page_origin: Callable[[str], str],
    everything: _Everything,
    builtin_now: Callable[[str], McpServerConfig | None],
    start: _Start,
) -> McpServerView:
    page: str = page_origin(body.origin)
    servers: dict[str, tuple[McpServerConfig, McpOrigin]] = await everything()
    found: tuple[McpServerConfig, McpOrigin] | None = servers.get(name)
    if found is None:
        raise NotFoundError("Dot has no connected app of this name", {"server": name})
    config, origin = found
    if origin == "builtin":
        if not config.enabled:
            raise RunConflict("this connected app is switched off: switch it on", {"server": name, "set_up": origin})
        config = builtin_now(name) or config
    if origin not in ("connected", "builtin") and not (origin == "config" and config.oauth):
        raise RunConflict(
            "this connected app is set up elsewhere; connect it again there", {"server": name, "set_up": origin}
        )
    return await start(config, origin, page, body.back, _NOTHING_WRITTEN)


async def _stop_try(tries: dict[str, _Try], name: str) -> None:
    """Let go of the try of the server ``name``, ending it first when it is under way."""
    attempt: _Try | None = tries.pop(name, None)
    if attempt is not None and attempt.task is not None and not attempt.task.done():
        attempt.task.cancel()
        await asyncio.wait({attempt.task})


async def _connect_approved(attempt: _Try, *, ctx: ServerContext, hub: McpHub, tries: dict[str, _Try]) -> None:
    name: str = attempt.config.name
    try:
        await hub.connect(attempt.config)
    except Exception as error:  # noqa: BLE001 - any failure leaves the server out with its reason, as at the start
        attempt.error = _start_failure(name, error)
        return
    # What was approved may have changed on disk while it started: a reading of the plugins found nothing to stop yet.
    if not any(attempt.config in plugin.servers for plugin in ctx.runtime.plugins.plugins):
        await hub.disconnect(name)
        log.info("plugin_server_stopped", server=name)
    refresh_mcp_tools(ctx.runtime.registry, hub)
    if tries.get(name) is attempt:
        del tries[name]


def _start_failure(name: str, error: Exception) -> str:
    """Why the approved server ``name`` did not start, without what it printed or was given (item 558)."""
    if isinstance(error, DotError):
        message, detail = masked_error(error)
        log.warning("mcp_server_left_out", server=name, error=message, context=detail)
        return message
    log.error("mcp_server_crashed", server=name, exc_info=error)
    return f"{type(error).__name__}: it did not start; Dot's log says more"


def _start_approved(name: str, *, ctx: ServerContext, hub: McpHub, tries: dict[str, _Try]) -> None:
    """Start the server just approved, in a task of its own: the listing shows it as tried until it answered, and why
    when it did not."""
    config: McpServerConfig | None = ctx.runtime.plugins.admit(name)
    if config is None:
        raise RunConflict("this plugin server changed as it was approved: read it again", {"server": name})
    attempt: _Try = _Try(
        config=config,
        origin="plugin",
        news=asyncio.Event(),
        task=None,
        link=None,
        error=None,
        back="page",
        written=_NOTHING_WRITTEN,
        hidden=(),
        google=None,
    )
    tries[name] = attempt
    attempt.task = asyncio.create_task(
        _connect_approved(attempt, ctx=ctx, hub=hub, tries=tries), name=f"mcp-try-{name}"
    )


async def _approve_plugin_server(
    name: str,
    body: McpPluginApproval,
    request: Request,
    *,
    everything: _Everything,
    tries: dict[str, _Try],
    spent: SpentApprovals,
    hub: McpHub,
    ctx: ServerContext,
    listing: _Listing,
) -> McpServersView:
    async with ctx.runtime.plugins.deciding:
        found: tuple[McpServerConfig, McpOrigin] | None = (await everything()).get(name)
        # An app the owner added under this name is theirs: a plugin's server never takes its place.
        if found is not None and found[1] not in ("plugin", "builtin"):
            raise RunConflict(_TAKEN_NAME, {"server": name, "set_up": found[1]})
        await approve_server(ctx.runtime, name, request, body, spent)
        await _stop_try(tries, name)
        _start_approved(name, ctx=ctx, hub=hub, tries=tries)
    return await listing()


async def _remove_server(
    name: str,
    *,
    everything: _Everything,
    plugin_of: Callable[[str], str | None],
    tries: dict[str, _Try],
    hub: McpHub,
    ctx: ServerContext,
    forget_service_secrets: Callable[[McpServerConfig], Awaitable[bool]],
    adding: _Adding,
    phone: str | None,
    listing: _Listing,
) -> McpServersView:
    # Under the lock and the limit of the adds, as a removal of an AI service's key is under its saves' (item 2054).
    async with adding.lock:
        if phone is not None:
            adding.limit.refuse_past(phone)
        forgot: bool = await _take_server_out(
            name,
            everything=everything,
            plugin_of=plugin_of,
            tries=tries,
            hub=hub,
            ctx=ctx,
            forget_service_secrets=forget_service_secrets,
        )
        if phone is not None:
            adding.limit.count(phone)
    log.info("mcp_server_removed", server=name, phone=phone, keys_removed=forgot)
    if phone is not None and forgot:
        await _tell_phone_change(ctx, adding, phone, "removed, with its key,", name)
    return await listing()


async def _take_server_out(
    name: str,
    *,
    everything: _Everything,
    plugin_of: Callable[[str], str | None],
    tries: dict[str, _Try],
    hub: McpHub,
    ctx: ServerContext,
    forget_service_secrets: Callable[[McpServerConfig], Awaitable[bool]],
) -> bool:
    """Take the server ``name`` out; whether a key left Dot's ``.env`` with it."""
    servers: dict[str, tuple[McpServerConfig, McpOrigin]] = await everything()
    found: tuple[McpServerConfig, McpOrigin] | None = servers.get(name)
    if found is None:
        raise NotFoundError("Dot has no connected app of this name", {"server": name})
    if found[1] == "elsewhere":
        path = added_servers_path()
        record = await asyncio.to_thread(read_added_servers, path)
        item = next((one for one in record.servers if dot_server_name(one.name) == name), None)
        if item is None:
            raise NotFoundError("no connected app of this name was added from another app", {"server": name})
        await asyncio.to_thread(take_back_added_server, path, item.agent, item.name)
        await hub.disconnect(name)
        refresh_mcp_tools(ctx.runtime.registry, hub)
        log.info("mcp_server_taken_back", server=name, agent=item.agent)
        return False
    if found[1] == "plugin":
        raise RunConflict(
            f"this connected app comes with the plugin {plugin_of(name)}: remove the plugin",
            {"server": name, "set_up": found[1], "plugin": plugin_of(name)},
        )
    if found[1] == "builtin":
        raise RunConflict(
            "this connected app comes with Dot: switch it off, which keeps it from starting",
            {"server": name, "set_up": found[1]},
        )
    if found[1] != "connected":
        raise RunConflict(
            "this connected app is set up in Dot's settings file: take its [[mcp]] block out of config.toml",
            {"server": name, "set_up": found[1]},
        )
    await _stop_try(tries, name)
    await hub.disconnect(name)
    refresh_mcp_tools(ctx.runtime.registry, hub)
    await asyncio.to_thread(forget_connected, connected_servers_path(), name)
    await asyncio.to_thread(forget_sign_in, sign_in_path(name))
    return await forget_service_secrets(found[0])


async def _come_back(
    state: str,
    code: str | None,
    error: str | None,
    error_description: str | None,
    iss: str | None,
    *,
    ctx: ServerContext,
    everything: _Everything,
    sign_ins: SignIns,
    tries: dict[str, _Try],
) -> HTMLResponse | RedirectResponse:
    came: CameBack | None = await ctx.runtime.accounts.come_back(state, code, error, error_description, time.time())
    if came is not None:
        if came.kind == "signed_in":
            # The first account brings the brief and its own watchers, on unless the owner switches them off
            # (item 2269).
            await give_defaults_safely(ctx.runtime, time.time())
        return _answer(account_callback(came))
    # Read before the code is handed over: a record that cannot be read leaves the sign-in waiting, not answered.
    servers: dict[str, tuple[McpServerConfig, McpOrigin]] = await everything()
    server: str | None = sign_ins.answer(state, code, iss, error)
    if server is None:
        return _answer(Callback(outcome="unknown", subject=None, reason=None))
    # Read with no wait after the answer: the try that waited on the code goes on only once this returns.
    attempt: _Try | None = tries.get(server)
    outcome: Outcome = "declined" if error is not None or code is None else "back"
    if attempt is not None and attempt.back == "app":
        return _back_to_app(server, outcome)
    found: tuple[McpServerConfig, McpOrigin] | None = servers.get(server)
    subject: Subject = mcp_subject(server, None if found is None else found[0])
    if outcome == "declined":
        return _answer(Callback(outcome="declined", subject=subject, reason=denial_reason(error, error_description)))
    return _answer(Callback(outcome="back", subject=subject, reason=None))


def _known(
    ctx: ServerContext,
    hub: McpHub,
    tries: dict[str, _Try],
    builtin_now: Callable[[str], McpServerConfig | None],
    record: ConnectedServers,
) -> dict[str, tuple[McpServerConfig, McpOrigin]]:
    """Every server Dot has, by name, with where it is set up: its config's first, then the plugins', the other
    agents', those added on Connect apps (``record``), those that come with Dot (item 583), also when
    switched off, and the tries of servers it does not have yet."""
    servers: dict[str, tuple[McpServerConfig, McpOrigin]] = {}
    for config in ctx.runtime.config.mcp:
        servers.setdefault(config.name, (config, "config"))
    # A plugin taken out (item 497) is gone from its folder: its servers are not Dot's any more, but for one the
    # hub still runs as the plugin set it up, as when the folder went without Dot, which Remove plugin then stops.
    # A server of the same name the owner added since is theirs, not the plugin's.
    running: dict[str, McpServerConfig] = hub.configs()
    for plugin in ctx.runtime.plugins.plugins:
        for config in plugin.servers:
            if plugin.root.is_dir() or running.get(config.name) == config:
                servers.setdefault(config.name, (config, "plugin"))
    recorded: frozenset[str] = frozenset(config.name for config in record.servers)
    for name, config in running.items():
        origin: McpOrigin = (
            "builtin" if name in ctx.runtime.builtin_names else "connected" if name in recorded else "elsewhere"
        )
        servers.setdefault(name, (config, origin))
    for config in record.servers:
        servers.setdefault(config.name, (config, "connected"))
    # A server that comes with Dot and is switched off runs nowhere: it is listed for its switch.
    for name in ctx.runtime.builtin_names:
        off: McpServerConfig | None = builtin_now(name)
        if off is not None:
            servers.setdefault(name, (off.model_copy(update={"enabled": False}), "builtin"))
    # A plugin's server is listed from the plugins alone: a try of one that left them is nobody's.
    others: dict[str, tuple[McpServerConfig, McpOrigin]] = {
        name: (one.config, one.origin) for name, one in tries.items() if one.origin != "plugin"
    }
    for name, entry in others.items():
        servers.setdefault(name, entry)
    return servers


def _secrets_kept_for(config: McpServerConfig) -> tuple[str, ...]:
    """The names in Dot's ``.env`` that go with the server ``config``: the key of a service of the catalogue goes with
    the service's own server (item 408): the one named as the service, not one added by hand at the same address, which
    may stand beside it; one that services share stays (item 4041). The OAuth client the owner registered for a server
    added by its address goes with it too (item 2111): the names Dot keeps it under, never another secret its config
    names."""
    names: list[str] = []
    client: McpOwnerClient | None = config.owner_client
    if client is not None:
        refs: tuple[str | None, str | None] = (client.client_id, client.client_secret)
        names += [kept for kept in client_names(config.name) if "${" + kept + "}" in refs]
    service: McpService | None = next((one for one in MCP_SERVICES if one.id == config.name), None)
    if service is not None and service_of(config) == service.id:
        kept: dict[str, str] = kept_secret_names(service)
        names += [kept[secret.name] for secret in service.secrets if secret.kept_as is None]
    return tuple(dict.fromkeys(names))


async def _forget_service_secrets(config: McpServerConfig) -> bool:
    """Take out of Dot's ``.env`` what goes with the server ``config`` (:func:`_secrets_kept_for`); whether anything
    was there."""
    removed: list[bool] = [
        await asyncio.to_thread(remove_env_value, env_file_path(), name) for name in _secrets_kept_for(config)
    ]
    return any(removed)


async def _attempt_kept(hub: McpHub, config: McpServerConfig) -> None:
    """Try ``config`` with the sign-in Dot keeps for it."""
    await hub.attempt(config, await asyncio.to_thread(kept_sign_in, config))


async def _try_owner_client(
    hub: McpHub, sign_ins: SignIns, config: McpServerConfig, origin: str, show: Callable[[str], None]
) -> None:
    """Try a server that signs in with the owner's own client (item 2111): with the sign-in Dot keeps, else after
    a sign-in on the authorization server's page, as Google's servers do not ask for one."""
    # What the service of its address asks of a sign-in, when it was saved without it (item 2587).
    config = on_this_install(config)
    try:
        await _attempt_kept(hub, config)
        return
    except McpError as error:
        if error.context.get(SIGN_IN_NEEDED) is not True:
            raise
    await sign_ins.sign_in_with_owner_client(config, origin, show)
    await _attempt_kept(hub, config)


def put_back(
    typed: Mapping[str, str], replaced: Mapping[str, str | None], saved: Mapping[str, str], runs: bool
) -> dict[str, str | None]:
    """What a try that did not succeed puts back in Dot's ``.env``, which holds ``saved``, by name (``None``: the name
    leaves it). Every value it took the place of comes back, whether the server ``runs`` or not (item 4041): a wrong
    key never takes the place of one that worked. A name that held nothing keeps the new value for Try again, unless
    the server runs with one from elsewhere (the Keychain), which the new one would stand before (item 4010). Once
    another add wrote one of the names, all of them are left to that one: an id and its secret stay together."""
    if any(saved.get(name) != value for name, value in typed.items()):
        return {}
    return {name: before for name, before in replaced.items() if before is not None or runs}


async def _put_back_secrets(hub: McpHub, attempt: _Try) -> None:
    """Put back what ``attempt``, which did not succeed, wrote over (:func:`put_back`)."""
    if not attempt.written.typed:
        return
    path: Path = env_file_path()
    saved: dict[str, str] = parse_env_file(await asyncio.to_thread(path.read_text, encoding="utf-8"))
    # A server of the daemon's start that is still connecting counts as running (item 4260): a stop waits for none.
    runs: bool = attempt.config.name in (*hub.connected(), *hub.starting())
    for name, value in put_back(attempt.written.typed, attempt.written.replaced, saved, runs).items():
        if value is None:
            await asyncio.to_thread(remove_env_value, path, name)
        else:
            await asyncio.to_thread(write_env_value, path, name, value)


async def _held_for(config: McpServerConfig) -> dict[str, str]:
    """The values Dot's ``.env`` holds for the names ``config`` refers to."""
    names: list[str] = referenced_secrets(config)
    path: Path = env_file_path()
    if not names or not await asyncio.to_thread(path.exists):
        return {}
    saved: dict[str, str] = parse_env_file(await asyncio.to_thread(path.read_text, encoding="utf-8"))
    return {name: saved[name] for name in names if name in saved}


def _proven(tries: Mapping[str, _Try], attempt: _Try, used: Mapping[str, str]) -> None:
    """Tell the tries under way beside ``attempt``, which connected with ``used``, that these values work (item 4041):
    one that fails later puts them back, never what was there before them."""
    for other in tries.values():
        if other is not attempt and other.running():
            now: dict[str, str | None] = {
                name: used.get(name, before) for name, before in other.written.replaced.items()
            }
            other.written = replace(other.written, replaced=now)


async def _keep(
    ctx: ServerContext, hub: McpHub, sign_ins: SignIns, tries: dict[str, _Try], attempt: _Try, origin: str
) -> None:
    """Try the server once, signing in when it asks, then keep it and connect it as runs do. A try that fails or is
    stopped puts back what it wrote over (:func:`put_back`); a key that had nothing before stays in .env, so that
    Try again can use it, and Remove takes it out with the server (item 408)."""
    config: McpServerConfig = attempt.config

    def show(link: str) -> None:
        attempt.link = link
        attempt.google = sign_ins.return_of(link)
        attempt.news.set()

    try:
        used: dict[str, str] = await _held_for(config)
        if config.url is None:
            await hub.attempt(first_try(config), None)
        elif config.owner_client is not None:
            await _try_owner_client(hub, sign_ins, config, origin, show)
        else:
            waiting: McpServerConfig = config.model_copy(update={"startup_timeout_s": SIGN_IN_WAIT_S + _TRY_MARGIN_S})
            flow: OAuthClientProvider = sign_ins.flow(config, origin, show)
            await hub.attempt(waiting, SignInAtOnce(flow) if known_to_sign_in(config) else flow)
        # Written again: another add that shares a name may have written its own since (item 4041).
        for name, value in attempt.written.typed.items():
            await asyncio.to_thread(write_env_value, env_file_path(), name, value)
        _proven(tries, attempt, used)
        signs: bool = config.oauth or await asyncio.to_thread(signed_in, sign_in_path(config.name))
        kept: McpServerConfig = config.model_copy(update={"oauth": signs})
        if attempt.origin == "connected":
            await asyncio.to_thread(keep_connected, connected_servers_path(), kept)
        await hub.connect(kept)
        refresh_mcp_tools(ctx.runtime.registry, hub)
        tries.pop(config.name, None)
        log.info("mcp_server_added", server=config.name, origin=attempt.origin, signs_in=signs)
    except asyncio.CancelledError:
        await _put_back_secrets(hub, attempt)
        raise
    except DotError as error:
        message, context = masked_error(error)
        message = hidden_typed(message, attempt.hidden)
        attempt.error = message
        # A try that failed after signing in keeps the sign-in, as one that succeeds is kept with it: Choose tools
        # and Try again connect with it (item 499).
        if not config.oauth and await asyncio.to_thread(signed_in, sign_in_path(config.name)):
            attempt.config = config.model_copy(update={"oauth": True})
        await _put_back_secrets(hub, attempt)
        # The context holds the server's URL and arguments and the tail of what it printed, where a key may be.
        log.warning(
            "mcp_server_not_added",
            server=config.name,
            error=message,
            context=hidden_values(context, attempt.hidden),
        )
    except Exception as error:  # noqa: BLE001 - logged whole, masked, and told on the server's card
        # Not one of Dot's own errors: a fault in Dot or in the MCP library, as the hub reports it.
        known: tuple[str, ...] = known_secrets(filled=True)
        attempt.error = hidden_typed(mask_known(f"{type(error).__name__}: {error}", known), attempt.hidden)
        trace: str = "".join(traceback.format_exception(error))
        log.error(
            "mcp_server_try_crashed",
            server=config.name,
            traceback=hidden_typed(redact_known(trace, known), attempt.hidden),
        )
        await _put_back_secrets(hub, attempt)
    finally:
        attempt.news.set()


async def _start(
    ctx: ServerContext,
    hub: McpHub,
    sign_ins: SignIns,
    tries: dict[str, _Try],
    view: Callable[[McpServerConfig, McpOrigin], McpServerView],
    config: McpServerConfig,
    origin: McpOrigin,
    page: str,
    back: McpBack,
    written: _Written,
) -> McpServerView:
    """Try ``config`` in a task of its own, and answer once the sign-in page is known, the try ended, or after
    ``_ANSWER_WITHIN_S``."""
    current: _Try | None = tries.get(config.name)
    if current is not None and current.running():
        raise RunConflict("Dot is trying this server already", {"server": config.name})
    # A try after a failed one may read the values typed for that one, which its own error must not say either.
    earlier: tuple[str, ...] = () if current is None else current.hidden
    attempt: _Try = _Try(
        config=config,
        origin=origin,
        news=asyncio.Event(),
        task=None,
        link=None,
        error=None,
        back=back,
        written=written,
        hidden=tuple(dict.fromkeys((*earlier, *written.typed.values()))),
        google=None,
    )
    tries[config.name] = attempt
    attempt.task = asyncio.create_task(_keep(ctx, hub, sign_ins, tries, attempt, page), name=f"mcp-try-{config.name}")
    try:
        await asyncio.wait_for(attempt.news.wait(), _ANSWER_WITHIN_S)
    except TimeoutError:
        log.info("mcp_try_goes_on", server=config.name, waited_s=_ANSWER_WITHIN_S)
    return view(config, origin)


async def _chosen_server(everything: _Everything, name: str) -> McpServerConfig:
    """The server ``name`` whose tools the owner chooses on the page: one added there (Dot's config keeps its own
    ``allow``)."""
    found: tuple[McpServerConfig, McpOrigin] | None = (await everything()).get(name)
    if found is None:
        raise NotFoundError("Dot has no connected app of this name", {"server": name})
    if found[1] != "connected":
        raise RunConflict(
            "this connected app is set up elsewhere; choose its actions there",
            {"server": name, "set_up": found[1]},
        )
    return found[0]


async def _set_read_only(
    name: str,
    body: McpReadOnly,
    request: Request,
    *,
    chosen_server: Callable[[str], Awaitable[McpServerConfig]],
    tries: dict[str, _Try],
    hub: McpHub,
    ctx: ServerContext,
    view: Callable[[McpServerConfig, McpOrigin], McpServerView],
) -> McpServerView:
    if not body.on:
        refuse_from_a_phone(request.scope, "let GitHub's connected app write again")
    config: McpServerConfig = await chosen_server(name)
    if read_only_of(config) is None:
        raise RunConflict("only GitHub's connected app has a read-only switch", {"server": name})
    current: _Try | None = tries.get(name)
    if current is not None and current.running():
        raise RunConflict("Dot is trying this server already", {"server": name})
    kept: McpServerConfig = with_read_only(config, body.on)
    # Connected first, kept after, as a choice of tools is: a server that does not answer leaves the switch.
    await hub.connect(kept)
    await asyncio.to_thread(keep_connected, connected_servers_path(), kept)
    refresh_mcp_tools(ctx.runtime.registry, hub)
    tries.pop(name, None)
    log.info("mcp_read_only_switched", server=name, on=body.on)
    return view(kept, "connected")


def _view(
    config: McpServerConfig,
    origin: McpOrigin,
    *,
    hub: McpHub,
    tries: dict[str, _Try],
    plugin_of: Callable[[str], str | None],
) -> McpServerView:
    attempt: _Try | None = tries.get(config.name)
    left: McpFailure | None = next((one for one in hub.failures if one.server == config.name), None)
    failure: str | None = None if left is None else left.error
    state: McpServerState
    error: str | None = None
    if attempt is not None and attempt.running():
        state = "trying" if attempt.link is None else "signing_in"
    elif config.name in hub.connected():
        state = "ready"
        # It runs on as it was: a try to connect it anew, with another key, failed (item 4010).
        error = None if attempt is None else attempt.error
    elif not config.enabled:
        state = "disabled"
    elif config.name in hub.starting():
        state = "trying"  # of the daemon's start, not reached yet (item 4260)
    else:
        state = "left_out"
        fallback: str = _TAKEN_NAME if origin == "connected" else "Dot did not start it"
        error = attempt.error if attempt is not None and attempt.error is not None else failure or fallback
    service: str | None = service_of(config)
    catalogue: McpCatalogue = hub.catalogue(config.name) if state == "ready" else McpCatalogue()
    return McpServerView(
        name=config.name,
        origin=origin,
        plugin=plugin_of(config.name) if origin == "plugin" else None,
        address=_address(config, origin),
        service=service if origin == "connected" else None,
        mark=None if service is None else mark_of_service(service),
        state=state,
        tools=tuple(tool.remote_name for tool in hub.tools if tool.server == config.name) if state == "ready" else (),
        error=error,
        resources=catalogue.resources,
        prompts=catalogue.prompts,
        link=attempt.link if attempt is not None and attempt.running() else None,
        google_return=attempt.google if attempt is not None and attempt.running() else None,
        signs_in=config.oauth,
        # A server added on the page that runs may have its tools cut down, and one left out with an allow list may
        # have the list chosen again (it names a tool the server no longer offers, or one whose schema Dot cannot
        # use). The others keep their tools where they were set up.
        picks_tools=origin == "connected" and (state == "ready" or (state == "left_out" and bool(config.allow))),
        left_out=tuple(
            McpLeftOut(name=item.tool, reason=item.reason) for item in hub.omitted if item.server == config.name
        ),
        owner_client=config.owner_client is not None,
        read_only=read_only_of(config) if origin == "connected" else None,
    )


def _service_view(service: McpService, added: bool) -> McpServiceView:
    kept: dict[str, str] = kept_secret_names(service)
    return McpServiceView(
        id=service.id,
        name=service.name,
        does=service.does,
        kind=service.kind,
        url=service.url,
        command=None if service.command is None else shlex.join([service.command, *service.args]),
        secrets=tuple(
            ServiceSecretView(
                name=secret.name,
                label=secret.label,
                help=secret.help,
                set=held_without_keychain(kept[secret.name]),
                stays=secret.kept_as is not None,
            )
            for secret in service.secrets
        ),
        signs_in=service.signs_in,
        logo=logo_of_service(service.id),
        added=added,
        setup=service.setup,
        phone=phone_adds_by_name_alone(service),
        phone_add=phone_may_add(service),
        mac_only=mac_only(service),
        notice=service.notice,
        steps=tuple(ServiceStepView(text=step.text, link=step.link, redirect=step.redirect) for step in service.steps),
        own_client_page=service.own_client_page,
    )


def with_redirect(listed: McpServersView, redirect: str) -> McpServersView:
    """``listed`` with ``redirect``, the address a sign-in started from the asking page comes back to, on each service
    that signs in with a client of the owner's: the address they register with the service (item 4010)."""
    owned: frozenset[str] = frozenset(one.id for one in MCP_SERVICES if one.owner_client is not None)
    services: tuple[McpServiceView, ...] = tuple(
        one.model_copy(update={"redirect": redirect}) if one.id in owned else one for one in listed.services
    )
    return listed.model_copy(update={"services": services})


async def _listing(
    everything: _Everything,
    view: Callable[[McpServerConfig, McpOrigin], McpServerView],
    waiting: Callable[[], tuple[ServerDefinition, ...]],
) -> McpServersView:
    servers: dict[str, tuple[McpServerConfig, McpOrigin]] = await everything()
    return McpServersView(
        servers=tuple(view(config, origin) for config, origin in servers.values()),
        waiting=tuple(waiting_view(definition) for definition in waiting()),
        services=tuple(_service_view(service, service.id in servers) for service in MCP_SERVICES),
    )


async def _choose_tools(
    name: str,
    body: McpAllow,
    *,
    chosen_server: Callable[[str], Awaitable[McpServerConfig]],
    tries: dict[str, _Try],
    hub: McpHub,
    ctx: ServerContext,
    view: Callable[[McpServerConfig, McpOrigin], McpServerView],
) -> McpServerView:
    config: McpServerConfig = await chosen_server(name)
    current: _Try | None = tries.get(name)
    if current is not None and current.running():
        # A try under way (a sign-in again) keeps the config it began with, and would write it over this choice
        # when it ends; the page hides Choose tools meanwhile, a stale page or a second tab does not (item 558).
        raise RunConflict("Dot is trying this server already", {"server": name})
    offered: tuple[str, ...] = tuple(tool.remote_name for tool in await hub.offered(config))
    kept: McpServerConfig = config.model_copy(update={"allow": chosen_tools(body.tools, offered)})
    # Connected first, kept after: a server that does not answer now leaves the choice unwritten, so the owner may
    # choose again, where a kept allow list would take the choice away from the page.
    await hub.connect(kept)
    await asyncio.to_thread(keep_connected, connected_servers_path(), kept)
    refresh_mcp_tools(ctx.runtime.registry, hub)
    # A try of the server that failed or is under way is over: the server is kept now, with its choice.
    tries.pop(name, None)
    log.info("mcp_tools_chosen", server=name, tools=len(kept.allow))
    return view(kept, "connected")


async def _switch_server(
    name: str,
    body: McpSwitch,
    *,
    switching: asyncio.Lock,
    everything: _Everything,
    builtin_now: Callable[[str], McpServerConfig | None],
    tries: dict[str, _Try],
    hub: McpHub,
    ctx: ServerContext,
    listing: _Listing,
) -> McpServersView:
    async with switching:
        found: tuple[McpServerConfig, McpOrigin] | None = (await everything()).get(name)
        if found is None:
            raise NotFoundError("Dot has no connected app of this name", {"server": name})
        config, origin = found
        switch = switch_of(name)
        if origin != "builtin" or switch is None:
            raise RunConflict(
                "this connected app does not come with Dot, so it has no switch", {"server": name, "set_up": origin}
            )
        current: _Try | None = tries.get(name)
        if current is not None and current.running():
            raise RunConflict("Dot is trying this server already", {"server": name})
        if body.on:
            was_on: bool = name in hub.configs()
            # Connected first and kept after: a server that cannot start leaves the file as it was, and a file that
            # cannot be changed leaves the server as it was.
            await hub.connect(builtin_now(name) or config.model_copy(update={"enabled": True}))
            try:
                await asyncio.to_thread(set_builtin_server, config_path(), switch, True)
            except (ConfigError, OSError):
                if not was_on:
                    await hub.disconnect(name)
                    refresh_mcp_tools(ctx.runtime.registry, hub)
                raise
        else:
            await asyncio.to_thread(set_builtin_server, config_path(), switch, False)
            await hub.disconnect(name)
        refresh_mcp_tools(ctx.runtime.registry, hub)
        tries.pop(name, None)
        log.info("mcp_server_switched", server=name, on=body.on)
        return await listing()


async def _stop_plugin(
    plugin: Plugin,
    still: list[McpServerConfig],
    *,
    tries: dict[str, _Try],
    hub: McpHub,
    ctx: ServerContext,
) -> None:
    """Stop the servers of ``plugin`` that run (``still``) or are starting, and forget their approvals, so that the
    plugin installed again asks again (item 3735)."""
    await asyncio.to_thread(forget_plugin, plugin_approvals_path(), plugin.name)
    starting: list[McpServerConfig] = [
        one for one in plugin.servers if (attempt := tries.get(one.name)) is not None and attempt.origin == "plugin"
    ]
    for server in starting:
        await _stop_try(tries, server.name)
    for server in (*still, *starting):
        await hub.disconnect(server.name)
    refresh_mcp_tools(ctx.runtime.registry, hub)
    ctx.runtime.plugins.forget(plugin.name)


async def _remove_plugin(
    name: str, *, ctx: ServerContext, hub: McpHub, tries: dict[str, _Try], listing: _Listing
) -> McpServersView:
    async with ctx.runtime.plugins.deciding:
        await _take_plugin_out(name, ctx=ctx, hub=hub, tries=tries)
    return await listing()


async def _take_plugin_out(name: str, *, ctx: ServerContext, hub: McpHub, tries: dict[str, _Try]) -> None:
    """Stop what runs of the plugin ``name`` and put its folder in the Trash."""
    plugin: Plugin | None = next((one for one in ctx.runtime.plugins.plugins if one.name == name), None)
    running: dict[str, McpServerConfig] = hub.configs()
    # The servers the hub runs as the plugin set them up: one of the same name added since is the owner's.
    still: list[McpServerConfig] = (
        [] if plugin is None else [one for one in plugin.servers if running.get(one.name) == one]
    )
    if plugin is None or (not plugin.root.is_dir() and not still):
        raise NotFoundError("Dot has no plugin of this name", {"plugin": name})
    if not plugin.root.is_dir():
        # Its folder went without Dot: only its servers are left to stop.
        await _stop_plugin(plugin, still, tries=tries, hub=hub, ctx=ctx)
        await reread_plugins(ctx.runtime)
        log.info("plugin_servers_stopped", plugin=name)
        return
    if not is_dots_own(plugin, plugins_dir()):
        raise RunConflict(
            f"the plugin {name} is read from {plugin.root.parent}, a folder of [plugins] dirs: take that folder "
            "out of the config to remove it",
            {"plugin": name, "folder": str(plugin.root.parent)},
        )
    await _stop_plugin(plugin, still, tries=tries, hub=hub, ctx=ctx)
    moved = await asyncio.to_thread(move_to_trash, plugin.root, trash_folder())
    # The plugins are read again, so that its skills leave the runs that start after and Connect apps lists it no more;
    # a plugin of its name installed later starts none of the servers stopped here.
    await reread_plugins(ctx.runtime)
    log.info("plugin_removed", plugin=name, trash=str(moved))


def _page_origin(origin: str, ctx: ServerContext, reach: frozenset[str]) -> str:
    """``origin`` when it is an address of this server, the page a sign-in comes back to; ConfigError otherwise."""
    if not origin_is_local(origin, ctx.port, reach):
        raise ConfigError("the page's origin is not an address of this server", {"origin": origin})
    return origin


def _builtin_now(ctx: ServerContext, name: str) -> McpServerConfig | None:
    """The server that comes with Dot called ``name`` as Dot starts it now, switched on; ``None`` for a name that
    none has."""
    return next(
        (one.model_copy(update={"enabled": True}) for one in builtin_servers(ctx.runtime.config) if one.name == name),
        None,
    )


def _plugin_of(ctx: ServerContext, server: str) -> str | None:
    """The plugin the server ``server`` comes with, by its name."""
    return next(
        (plugin.name for plugin in ctx.runtime.plugins.plugins if any(one.name == server for one in plugin.servers)),
        None,
    )


async def _expand_prompt(hub: McpHub, body: McpPromptRequest) -> McpPromptDraft:
    """A starter resolved into editable composer text, without starting or steering a run. A value Dot holds is
    hidden in it: a server is given some of them, and may write one back."""
    result: GetPromptResult = await hub.get_prompt(body.server, body.name, body.arguments)
    draft: str = prompt_draft(result, body.server, body.name)
    known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
    return McpPromptDraft(text=await asyncio.to_thread(mask_known, draft, known))


async def _offered_tools(name: str, *, chosen_server: _ChosenServer, hub: McpHub) -> McpOfferedView:
    """Every tool the server ``name`` lists, to choose those the model gets from it."""
    config: McpServerConfig = await chosen_server(name)
    tools = await hub.offered(config)
    return McpOfferedView(
        server=name,
        tools=tuple(McpOfferedTool(name=tool.remote_name, description=tool.description) for tool in tools),
        allow=tuple(config.allow),
    )


def _mcp_listing_router(
    *,
    hub: McpHub,
    listing: _Listing,
    page_origin: _PageOrigin,
    everything: _Everything,
    tries: dict[str, _Try],
    start: _Start,
    challenges: _AddChallenges,
    adding: _Adding,
    ctx: ServerContext,
) -> APIRouter:
    """The first MCP routes in registration order: the listing, approving a plugin's server, prompt expansion, the
    left-out tools and adding a server, over the state ``mcp_router`` binds."""
    router: APIRouter = APIRouter()
    spent: SpentApprovals = set()

    @router.get("/api/mcp/servers")
    async def list_servers(origin: str = "") -> McpServersView:
        """Every MCP server Dot has, where it is set up and where it stands, the catalogue's services, and the
        plugins' servers that wait for the owner. The plugins are read again first, so that a server changed on disk
        stops and waits (item 3735). ``origin``, the page's own: a service that signs in with the owner's client then
        says which address to register for a sign-in started there (item 4010)."""
        await reread_plugins(ctx.runtime)
        listed: McpServersView = await listing()
        if origin == "" or not origin_is_local(origin, ctx.port, frozenset(ctx.runtime.config.server.reach)):
            return listed
        return with_redirect(listed, callback_address(origin))

    @router.post("/api/plugin-servers/{name}/approve")
    async def approve_plugin_server(name: str, body: McpPluginApproval, request: Request) -> McpServersView:
        """Approve the waiting server ``name`` of a plugin as it was shown (``digest``) and start it now, in the
        background. From a phone, with its own Face ID signature over what it was shown (item 3735)."""
        return await _approve_plugin_server(
            name, body, request, everything=everything, tries=tries, spent=spent, hub=hub, ctx=ctx, listing=listing
        )

    @router.post("/api/mcp/prompts/expand")
    async def expand_prompt(body: McpPromptRequest) -> McpPromptDraft:
        """Resolve a starter into editable composer text without starting or steering a run."""
        return await _expand_prompt(hub, body)

    @router.get(LEFT_OUT_PATH)
    async def left_out() -> list[LeftOutTool]:
        """The tools of the connected servers that Dot did not hand to its runs, and why (the ``mcp_tool_left_out`` log
        line): ``dotx doctor`` prints them, as it starts no server of its own (item 1001)."""
        return list(hub.omitted)

    @router.post("/api/mcp/servers/challenge")
    async def add_challenge(body: McpAddChallenge, request: Request) -> McpAddChallengeView:
        """The one-use challenge a paired phone signs with Face ID to add a remote https server (item 3511)."""
        phone: str = asking_phone(request)
        name, address = body.name.strip(), body.address.strip()
        refusal: str | None = _phone_address_refusal(address)
        if refusal is not None:
            raise PhoneRefused(refusal, mac_only_context(DOT_PAIR))
        requested_server(McpServerAdd(service=None, name=name, address=address, origin=""))  # the name's rule
        nonce, expires_at = token_hex(16), int(time.time()) + _ADD_CHALLENGE_TTL_S
        challenges[phone] = (nonce, expires_at, name, address)
        message: bytes = mcp_add_message(phone, nonce, expires_at, name, address)
        return McpAddChallengeView(nonce=nonce, expires_at=expires_at, message=message.decode())

    @router.post("/api/mcp/servers")
    async def add_server(body: McpServerAdd, request: Request) -> McpServerView:
        """Add a service of the catalogue or a server by its address: tried first, signed in to when it asks (the
        answer's ``link``), kept and offered to runs once it answered with its tools. From a phone, a service of the
        catalogue with the secrets it names (items 2459 and 4010, :func:`phone_may_add`), or a remote https server it
        signed for with Face ID (item 3511); the rest is added on the Mac (item 678): a server Dot starts runs its
        command at each start of the daemon, outside the sandbox."""
        return await _add_server(body, request, ctx=ctx, adding=adding, page_origin=page_origin,
                                 everything=everything, tries=tries, start=start, challenges=challenges)  # fmt: skip

    return router


def _mcp_server_router(
    *,
    ctx: ServerContext,
    hub: McpHub,
    tries: dict[str, _Try],
    page_origin: _PageOrigin,
    everything: _Everything,
    builtin_now: _BuiltinNow,
    start: _Start,
    chosen_server: _ChosenServer,
    view: _View,
) -> APIRouter:
    """The next MCP routes in registration order: connecting again, the offered tools, choosing tools and the
    read-only switch, over the state ``mcp_router`` binds."""
    router: APIRouter = APIRouter()

    @router.post("/api/mcp/servers/{name}/connect")
    async def connect_again(name: str, body: McpReconnect) -> McpServerView:
        """Connect the server ``name`` again: tried once more, and signed in to again when it asks. One added on the
        Connect apps, one of Dot's config that signs in (``oauth = true``), or one that comes with Dot and is on."""
        return await _connect_again(
            name, body, page_origin=page_origin, everything=everything, builtin_now=builtin_now, start=start
        )

    @router.get("/api/mcp/servers/{name}/offered")
    async def offered_tools(name: str) -> McpOfferedView:
        """Every tool the server ``name`` lists, to choose those the model gets from it."""
        return await _offered_tools(name, chosen_server=chosen_server, hub=hub)

    @router.put("/api/mcp/servers/{name}/allow")
    async def choose_tools(name: str, body: McpAllow) -> McpServerView:
        """Keep the tools chosen as the server's allow list and connect it again with them: they are offered to the
        runs that start after."""
        return await _choose_tools(name, body, chosen_server=chosen_server, tries=tries, hub=hub, ctx=ctx, view=view)

    @router.put("/api/mcp/servers/{name}/read-only")
    async def set_read_only(name: str, body: McpReadOnly, request: Request) -> McpServerView:
        """Ask GitHub's server, one added on Connect apps, for its read tools alone or for all of them again
        (item 2113), and connect it again so: the runs that start after get those tools. Letting it write again is not
        from a phone (item 678); making it read only is."""
        return await _set_read_only(
            name, body, request, chosen_server=chosen_server, tries=tries, hub=hub, ctx=ctx, view=view
        )

    return router


def _mcp_removal_router(
    *,
    ctx: ServerContext,
    hub: McpHub,
    tries: dict[str, _Try],
    switching: asyncio.Lock,
    sign_ins: SignIns,
    everything: _Everything,
    builtin_now: _BuiltinNow,
    plugin_of: _PluginOf,
    listing: _Listing,
    adding: _Adding,
) -> APIRouter:
    """The last MCP routes in registration order: the switch, removing a server and a plugin, and the sign-in
    callback, over the state ``mcp_router`` binds."""
    router: APIRouter = APIRouter()

    @router.put("/api/mcp/servers/{name}/switch")
    async def switch_server(name: str, body: McpSwitch) -> McpServersView:
        """Switch a server that comes with Dot (item 583) on or off: off stops it now, and its tools leave the runs that
        start after; on starts it, and its tools go to the runs that start after. The config file keeps it as
        ``[builtin_mcp]``. One that cannot start, or a config file that cannot be changed, leaves the switch as it
        was."""
        return await _switch_server(
            name,
            body,
            switching=switching,
            everything=everything,
            builtin_now=builtin_now,
            tries=tries,
            hub=hub,
            ctx=ctx,
            listing=listing,
        )

    @router.delete("/api/mcp/servers/{name}")
    async def remove_server(name: str, request: Request) -> McpServersView:
        """Remove a server added on Connect apps, or let go of a try: its tools leave the runs that start after,
        and Dot forgets its address and its sign-in. One added from another agent of this Mac is taken back as
        the existing removal route takes it back, and stopped now (item 497). A server of Dot's config is
        the owner's to take out of ``config.toml``, and one of a plugin goes with its plugin
        (``DELETE /api/installed-plugins/{name}``)."""
        return await _remove_server(
            name,
            everything=everything,
            plugin_of=plugin_of,
            tries=tries,
            hub=hub,
            ctx=ctx,
            forget_service_secrets=_forget_service_secrets,
            adding=adding,
            phone=phone_of(request),
            listing=listing,
        )

    @router.delete("/api/installed-plugins/{name}")
    async def remove_plugin(name: str) -> McpServersView:
        """Take the plugin ``name`` out of Dot (item 497): its MCP servers stop now and its skills leave the runs that
        start after, and its folder goes to the Trash, from which it can be put back. A plugin read from a folder of
        ``[plugins] dirs`` is refused: the owner takes that folder out of the config. A plugin whose folder went
        without Dot, of either place, has only its servers left to stop: those the hub runs as it set them up."""
        return await _remove_plugin(name, ctx=ctx, hub=hub, tries=tries, listing=listing)

    @router.get(CALLBACK_PATH, response_model=None)
    async def come_back(
        state: str = "",
        code: str | None = None,
        error: str | None = None,
        error_description: str | None = None,
        iss: str | None = None,
    ) -> HTMLResponse | RedirectResponse:
        """Where the authorization server sends the browser back: the code goes to the sign-in that waits for it, an
        account's of Google or Microsoft (item 422) first, else an MCP server's. The page says how it came out (item
        437); the words the server sent with a no are shown only for a state that waits."""
        return await _come_back(
            state, code, error, error_description, iss, ctx=ctx, everything=everything, sign_ins=sign_ins, tries=tries
        )

    return router


def mcp_router(ctx: ServerContext, phones: PairedPhones) -> APIRouter:
    router: APIRouter = APIRouter()
    hub: McpHub = ctx.runtime.mcp
    reach: frozenset[str] = frozenset(ctx.runtime.config.server.reach)
    sign_ins: SignIns = SignIns(None)
    # The tries under way, and the last failed try of a server Dot does not have, by server name.
    tries: dict[str, _Try] = {}
    challenges: _AddChallenges = {}
    adding: _Adding = _Adding(
        phones=phones,
        lock=asyncio.Lock(),
        limit=PhoneLimit(PHONE_CHANGES, PHONE_CHANGES_WINDOW_S, f"change {PHONE_CHANGES} connected apps in 10 minutes"),
    )
    # One switch of a server that comes with Dot at a time, so that two pages do not leave the file and the hub apart.
    switching: asyncio.Lock = asyncio.Lock()

    def page_origin(origin: str) -> str:
        return _page_origin(origin, ctx, reach)

    def builtin_now(name: str) -> McpServerConfig | None:
        return _builtin_now(ctx, name)

    def plugin_of(server: str) -> str | None:
        return _plugin_of(ctx, server)

    async def everything() -> dict[str, tuple[McpServerConfig, McpOrigin]]:
        return _known(ctx, hub, tries, builtin_now, await asyncio.to_thread(read_connected, connected_servers_path()))

    def view(config: McpServerConfig, origin: McpOrigin) -> McpServerView:
        return _view(config, origin, hub=hub, tries=tries, plugin_of=plugin_of)

    async def listing() -> McpServersView:
        return await _listing(everything, view, ctx.runtime.plugins.waiting)

    async def start(
        config: McpServerConfig, origin: McpOrigin, page: str, back: McpBack, written: _Written
    ) -> McpServerView:
        return await _start(ctx, hub, sign_ins, tries, view, config, origin, page, back, written)

    async def chosen_server(name: str) -> McpServerConfig:
        return await _chosen_server(everything, name)

    router.include_router(_mcp_listing_router(hub=hub, listing=listing, page_origin=page_origin, everything=everything,
                                              tries=tries, start=start, challenges=challenges, adding=adding,
                                              ctx=ctx))  # fmt: skip
    router.include_router(
        _mcp_server_router(
            ctx=ctx,
            hub=hub,
            tries=tries,
            page_origin=page_origin,
            everything=everything,
            builtin_now=builtin_now,
            start=start,
            chosen_server=chosen_server,
            view=view,
        )
    )
    router.include_router(
        _mcp_removal_router(
            ctx=ctx,
            hub=hub,
            tries=tries,
            switching=switching,
            sign_ins=sign_ins,
            everything=everything,
            builtin_now=builtin_now,
            plugin_of=plugin_of,
            listing=listing,
            adding=adding,
        )
    )
    return router
