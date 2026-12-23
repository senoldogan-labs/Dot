"""Whether a phone reaches Dot away from home through Tailscale (item 271), and setting it up (docs/phone.md): Tailscale
runs on the Mac signed in, ``tailscale serve`` presents this daemon's port to the owner's tailnet as
``https://<mac>.<tailnet>.ts.net``, and ``[server] reach`` names that host, so the daemon serves requests for it.
"""

import asyncio
import hmac
import os
import re
import secrets
import shutil
from pathlib import Path

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from dotagent import __version__
from dotagent.core.errors import NotDotsPortError, PhoneSetupError
from dotagent.core.text import truncate_middle
from dotagent.core.types import FrozenModel
from dotagent.server.guard import PROOF_PATH, daemon_proof

# The command line Tailscale's app for the Mac carries, used before a tailscale on the PATH. Run by a process with no
# terminal, as the daemon is, the app's program tries to start its window and says it could not, unless
# _AS_COMMAND_LINE tells it to answer as the command line; a tailscale that is only the command line answers so anyway.
_APP_CLI: Path = Path("/Applications/Tailscale.app/Contents/MacOS/Tailscale")
_AS_COMMAND_LINE: dict[str, str] = {"TAILSCALE_BE_CLI": "true"}
_STATUS_TIMEOUT_S: float = 10.0
_SERVE_TIMEOUT_S: float = 30.0
_RUNNING: str = "Running"
_OPEN_TIMEOUT_S: float = 10.0
# Tailscale for the Mac in the Mac App Store, where a click installs it (item 421), and its download page for any
# device, which a phone opens from the QR code of Settings › Devices.
MAC_STORE_PAGE: str = "macappstore://apps.apple.com/app/id1475387142"
_APP_NAME: str = "Tailscale"
_LINK: re.Pattern[str] = re.compile(r"https://[^\s\"'<>]+")
_HTTPS_PORT: int = 443
_ERROR_CHARS: int = 400
# How long the look at the daemon's health check, before Tailscale is asked to present its port, waits.
_HEALTH_TIMEOUT_S: float = 3.0


class TailnetState(FrozenModel):
    """How a phone reaches Dot: ``installed``, Tailscale is on this Mac; ``running``, it runs signed in; ``name``, the
    Mac's name on the tailnet (``None`` while it is not known); ``served``, ``tailscale serve`` presents this daemon's
    port at ``https://<name>/``; ``reached``, the running daemon serves requests for that name (``[server] reach``);
    ``written``, the config file names it, which a daemon takes up at its start; ``problem``, what Tailscale said when
    it could not be asked (its app closed, a call that failed or took too long), ``None`` when it answered."""

    installed: bool
    running: bool
    name: str | None
    served: bool
    reached: bool
    written: bool
    problem: str | None


class _Peer(BaseModel):
    model_config = ConfigDict(extra="ignore")
    DNSName: str = ""


class _Status(BaseModel):
    model_config = ConfigDict(extra="ignore")
    BackendState: str = ""
    Self: _Peer | None = None


class _Handler(BaseModel):
    model_config = ConfigDict(extra="ignore")
    Proxy: str | None = None


class _Host(BaseModel):
    model_config = ConfigDict(extra="ignore")
    Handlers: dict[str, _Handler] = {}


class _Serve(BaseModel):
    model_config = ConfigDict(extra="ignore")
    Web: dict[str, _Host] = {}


class _Proof(FrozenModel):
    proof: str


class _Health(BaseModel):
    """What the daemon's ``GET /api/health`` answers that says it is Dot."""

    model_config = ConfigDict(extra="ignore")
    ok: bool
    version: str


def tailscale_program() -> str | None:
    """Tailscale's command line on this Mac: the one ``DOT_TAILSCALE`` names, so that tests point at their own and never
    reach the owner's; else the app's own, else the one on the PATH (Homebrew's); ``None`` when there is none."""
    override: str | None = os.environ.get("DOT_TAILSCALE")
    if override is not None and override != "":
        return override if Path(override).is_file() else None
    if _APP_CLI.is_file():
        return str(_APP_CLI)
    return shutil.which("tailscale")


def first_link(said: str) -> str | None:
    """The first web address in what Tailscale said, such as the page that turns HTTPS on for the tailnet, which
    ``tailscale serve`` names when it is off; None when it named none."""
    match: re.Match[str] | None = _LINK.search(said)
    return match.group(0).rstrip(".,;:)") if match is not None else None


def open_program() -> str:
    """The program that opens an application or a page: macOS's ``open``, unless ``DOT_OPEN`` names another, so that
    tests point at their own and never open the App Store or Tailscale on the owner's Mac."""
    override: str | None = os.environ.get("DOT_OPEN")
    return override if override is not None and override != "" else "/usr/bin/open"


async def open_tailscale(installed: bool) -> None:
    """Tailscale's page in the Mac App Store, to install it, when it is not on this Mac; else its app, which shows its
    sign-in."""
    arguments: tuple[str, ...] = ("-a", _APP_NAME) if installed else (MAC_STORE_PAGE,)
    try:
        process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
            open_program(),
            *arguments,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as error:
        raise PhoneSetupError(
            f"macOS could not open Tailscale: {error.strerror or error}", {"arguments": list(arguments)}
        ) from error
    try:
        _, err = await asyncio.wait_for(process.communicate(), _OPEN_TIMEOUT_S)
    except TimeoutError as error:
        process.kill()
        await process.wait()
        raise PhoneSetupError(
            f"macOS did not open Tailscale in {_OPEN_TIMEOUT_S:g} s", {"arguments": list(arguments)}
        ) from error
    if process.returncode != 0:
        raise PhoneSetupError(
            with_said("macOS could not open Tailscale", err),
            {"arguments": list(arguments), "returncode": process.returncode},
        )


def running_name(status: str) -> tuple[bool, str | None]:
    """Whether ``tailscale status --json`` says it runs signed in, and the Mac's name on the tailnet."""
    try:
        parsed: _Status = _Status.model_validate_json(status)
    except ValidationError as error:
        raise PhoneSetupError(
            "Tailscale's status could not be read", {"status": truncate_middle(status, _ERROR_CHARS)}
        ) from error
    name: str = parsed.Self.DNSName.rstrip(".") if parsed.Self is not None else ""
    return parsed.BackendState == _RUNNING, name if name else None


def serves(serve_status: str, name: str, port: int) -> bool:
    """Whether ``tailscale serve status --json`` presents ``http://127.0.0.1:<port>`` at ``https://<name>/``."""
    try:
        parsed: _Serve = _Serve.model_validate_json(serve_status if serve_status.strip() else "{}")
    except ValidationError as error:
        raise PhoneSetupError(
            "what Tailscale serves could not be read", {"status": truncate_middle(serve_status, _ERROR_CHARS)}
        ) from error
    host: _Host | None = parsed.Web.get(f"{name}:{_HTTPS_PORT}")
    handler: _Handler | None = None if host is None else host.Handlers.get("/")
    return handler is not None and handler.Proxy in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")


def with_said(message: str, *printed: bytes) -> str:
    """``message`` with what Tailscale printed, its error output first, its lines joined: it says what it wants, such
    as a link to turn a feature on, on a line of its own."""
    for text in printed:
        said: str = " ".join(
            line.strip() for line in text.decode("utf-8", errors="replace").splitlines() if line.strip()
        )
        if said:
            return f"{message}: {truncate_middle(said, _ERROR_CHARS)}"
    return message


async def _tailscale(program: str, arguments: tuple[str, ...], timeout_s: float) -> str:
    """What ``tailscale <arguments>`` prints; :class:`PhoneSetupError`, with what it printed, when it cannot start,
    fails or takes too long, its process ended either way."""
    try:
        process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
            program,
            *arguments,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env={**os.environ, **_AS_COMMAND_LINE},
        )
    except OSError as error:
        raise PhoneSetupError(
            f"Tailscale's command line could not be started: {error.strerror or error}",
            {"program": program, "arguments": list(arguments)},
        ) from error
    reading: asyncio.Task[tuple[bytes, bytes]] = asyncio.create_task(process.communicate())
    try:
        out, err = await asyncio.wait_for(asyncio.shield(reading), timeout_s)
    except TimeoutError as error:
        process.kill()
        # What it printed before it was ended, which may say what it was waiting for.
        out, err = await reading
        raise PhoneSetupError(
            with_said(f"Tailscale did not answer in {timeout_s:g} s", err, out),
            {"arguments": list(arguments), "timeout_s": timeout_s},
        ) from error
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
        reading.cancel()
    if process.returncode != 0:
        raise PhoneSetupError(
            with_said("Tailscale refused", err, out),
            {
                "arguments": list(arguments),
                "returncode": process.returncode,
                "stderr": truncate_middle(err.decode("utf-8", errors="replace"), _ERROR_CHARS),
            },
        )
    return out.decode("utf-8", errors="replace")


async def tailnet_state(port: int, reach: tuple[str, ...], written: tuple[str, ...]) -> TailnetState:
    """How a phone reaches the daemon on ``port`` now: ``reach`` is the running daemon's ``[server] reach``, ``written``
    the config file's."""
    program: str | None = tailscale_program()
    if program is None:
        return TailnetState(
            installed=False, running=False, name=None, served=False, reached=False, written=False, problem=None
        )
    try:
        running, name = running_name(await _tailscale(program, ("status", "--json"), _STATUS_TIMEOUT_S))
    except PhoneSetupError as error:
        # Its command line reaches no Tailscale while the app is not open: Tailscale is not running, and says why.
        return TailnetState(
            installed=True, running=False, name=None, served=False, reached=False, written=False, problem=error.message
        )
    if not running or name is None:
        return TailnetState(
            installed=True, running=running, name=name, served=False, reached=False, written=False, problem=None
        )
    served, problem = await _served(program, name, port)
    return TailnetState(
        installed=True,
        running=True,
        name=name,
        served=served,
        reached=name.lower() in {host.lower() for host in reach},
        written=name.lower() in {host.lower() for host in written},
        problem=problem,
    )


async def _served(program: str, name: str, port: int) -> tuple[bool, str | None]:
    """Whether Tailscale serves the daemon's ``port`` at ``https://<name>/``, and what it said if it could not tell."""
    try:
        return serves(await _tailscale(program, ("serve", "status", "--json"), _STATUS_TIMEOUT_S), name, port), None
    except PhoneSetupError as error:
        return False, error.message


async def answers_as_dot(port: int) -> None:
    """Nothing when this Dot answers its health check at ``http://127.0.0.1:<port>``, where ``tailscale serve`` sends
    the tailnet; :class:`NotDotsPortError` with what was found there when nothing listens or another program answers
    (item 2975): a process with a port of no daemon, such as a test's, once pointed the owner's tailnet at port 1."""
    url: str = f"http://127.0.0.1:{port}/api/health"
    async with httpx.AsyncClient(timeout=_HEALTH_TIMEOUT_S, trust_env=False) as client:
        try:
            response: httpx.Response = await client.get(url)
        except httpx.HTTPError as error:
            raise NotDotsPortError(
                f"Dot does not answer on port {port}, so Tailscale was not asked to present it",
                {"port": port, "url": url, "error": repr(error)},
            ) from error
    try:
        health: _Health = _Health.model_validate_json(response.content)
    except ValidationError as error:
        raise NotDotsPortError(
            f"something other than Dot answers on port {port}, so Tailscale was not asked to present it",
            {"port": port, "status": response.status_code, "body": truncate_middle(response.text, _ERROR_CHARS)},
        ) from error
    if response.status_code != httpx.codes.OK or not health.ok or health.version != __version__:
        raise NotDotsPortError(
            f"something other than this Dot answers on port {port}, so Tailscale was not asked to present it",
            {"port": port, "status": response.status_code, "ok": health.ok, "version": health.version},
        )


async def _prove_daemon(port: int, token: str) -> None:
    """Verify a fresh challenge without sending the daemon's bearer key."""
    url: str = f"http://127.0.0.1:{port}{PROOF_PATH}"
    nonce: str = secrets.token_hex(32)
    try:
        async with httpx.AsyncClient(timeout=_HEALTH_TIMEOUT_S, trust_env=False) as client:
            response: httpx.Response = await client.get(url, params={"nonce": nonce})
            response.raise_for_status()
        proof: _Proof = _Proof.model_validate(response.json())
        if hmac.compare_digest(proof.proof.encode(), daemon_proof(token, nonce).encode("ascii")):
            return
    except (httpx.HTTPError, ValueError) as error:
        raise _unproved_port(port) from error
    raise _unproved_port(port)


def _unproved_port(port: int) -> NotDotsPortError:
    return NotDotsPortError(
        f"the server on port {port} did not prove it is this Dot, so Tailscale was not asked to present it",
        {"port": port},
    )


async def serve_daemon(port: int, token: str) -> None:
    """Have Tailscale present the daemon's ``port`` to the tailnet at ``https://<mac>.<tailnet>.ts.net``, in the
    background as Tailscale keeps it (``tailscale serve --bg``), once it answers a health check and proves it
    holds this Dot's daemon key."""
    program: str | None = tailscale_program()
    if program is None:
        raise PhoneSetupError("Tailscale is not on this Mac: install it from tailscale.com and sign in", {})
    await answers_as_dot(port)
    await _prove_daemon(port, token)
    try:
        await _tailscale(program, ("serve", "--bg", str(port)), _SERVE_TIMEOUT_S)
    except PhoneSetupError as error:
        # Tailscale names the page that turns on what it lacks (HTTPS for the tailnet): the page offers it as a link.
        link: str | None = first_link(error.message)
        if link is None:
            raise
        raise PhoneSetupError(error.message, {**error.context, "link": link}) from error
