"""Every configured MCP server, connected: the tools they offer, the way to call them, and those that could not start.
A server added on Settings › Connect apps joins while Dot runs, and one removed there leaves (item 279)."""

import asyncio
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import AsyncExitStack, suppress
from dataclasses import dataclass
from pathlib import Path

import httpx2
from mcp.types import CallToolResult, GetPromptResult
from pydantic import JsonValue

from dotagent.config import McpServerConfig
from dotagent.core.errors import DotError, McpError
from dotagent.core.logs import get_logger
from dotagent.core.paths import dot_home, log_dir, workspace_dir
from dotagent.core.text import redact_known
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.mcp.answer import McpAnswer
from dotagent.mcp.catalogue import on_this_install
from dotagent.mcp.connection import McpConnection, wait_ending
from dotagent.mcp.launch import resolve_server_secrets, server_environment, server_headers
from dotagent.mcp.masking import masked_error
from dotagent.mcp.naming import PREFIX, require_distinct_names
from dotagent.mcp.purpose import READ_CHARS, purpose_of
from dotagent.mcp.signin import kept_sign_in
from dotagent.mcp.types import LeftOutTool, McpCatalogue, McpFailure, McpPrompt, McpPurpose, McpTool
from dotagent.policy.sandbox import UNSANDBOXED, Sandbox
from dotagent.secrets import known_secrets
from dotagent.tools.schema import flatten_json_schema

log = get_logger(__name__)

_SHOWN_TOOL_NAMES: int = 60
# The one deadline of Dot's end for its servers together, the opening and the connected side by side, before it
# stops without the ones that hang (items 4291, 4309): a server gets its one ending at the start of it, early
# enough for the client's own escalation (some 4 s) to finish inside it, and no second one.
_CLOSE_S: float = 9.0
# How often the daemon looks for servers no run needs (item 4350).
_REST_LOOK_S: float = 60.0


@dataclass(frozen=True)
class _Connected:
    """A server that answered with its tools: the connection, how many tools it listed, those the model gets, and what
    it said of itself when it connected (its ``instructions``, the start of them; empty when it said nothing)."""

    connection: McpConnection
    listed: int
    tools: tuple[McpTool, ...]
    instructions: str
    omitted: tuple[LeftOutTool, ...] = ()


class ServerReport(FrozenModel):
    """What connecting to one configured server showed: the tools the model would get, or why it failed."""

    server: str
    enabled: bool
    listed: int
    tools: tuple[McpTool, ...]
    error: str | None
    detail: JsonObject
    log: str
    omitted: tuple[LeftOutTool, ...] = ()


def server_log_path(config: McpServerConfig) -> Path:
    return log_dir() / f"mcp-{config.name}.log"


def select_tools(config: McpServerConfig, listed: tuple[McpTool, ...]) -> tuple[McpTool, ...]:
    """The tools of one server that the model gets: those on the allow list, or every one it lists without one, however
    many (with ``[agent] tool_surface = "grouped"`` a run turns the server's group on when it needs it)."""
    if not config.allow:
        return listed
    offered: dict[str, McpTool] = {tool.remote_name: tool for tool in listed}
    wanted: list[str] = list(dict.fromkeys(config.allow))
    missing: list[JsonValue] = [name for name in wanted if name not in offered]
    if missing:
        raise McpError(
            "the allow list names tools that the MCP server does not offer",
            {
                "server": config.name,
                "missing": missing,
                "offered": [name for name in sorted(offered)[:_SHOWN_TOOL_NAMES]],
            },
        )
    return tuple(offered[name] for name in wanted)


def tool_parameters(tool: McpTool) -> JsonObject:
    """The input schema of ``tool``, flattened as every provider takes it: a part that refers to itself again, nests
    deeper than Dot follows, or refers to nothing is cut to a loose one (item 671). ``McpError`` names a tool whose
    arguments are no object at all, or whose schema grows too large once flattened."""
    try:
        return flatten_json_schema(tool.input_schema)
    except ValueError as exc:
        raise McpError(
            "the input schema of an MCP tool cannot be used",
            {"server": tool.server, "tool": tool.remote_name, "error": str(exc)},
        ) from exc


def usable_tools(
    config: McpServerConfig, tools: tuple[McpTool, ...], left_out: list[LeftOutTool] | None = None
) -> tuple[McpTool, ...]:
    """``tools`` but those whose schema no model takes (:func:`tool_parameters`), each left out alone and logged: the
    server's other tools serve (item 671; before, one such tool left its whole server out). A tool the ``allow`` list
    names, which the owner asked for, leaves its server out with the reason instead, and so does a server left with no
    tool: neither would serve as the owner set it up. ``left_out``, when given, receives each tool this drops, with
    the reason the log line already carries. Nothing here is registered as a tool of the model."""
    kept: list[McpTool] = []
    for tool in tools:
        try:
            tool_parameters(tool)
        except McpError as error:
            if tool.remote_name in config.allow:
                raise
            log.warning(
                "mcp_tool_left_out", server=tool.server, tool=tool.remote_name, error=error.context.get("error")
            )
            if left_out is not None:
                reason: object = error.context.get("error")
                left_out.append(
                    LeftOutTool(
                        server=tool.server,
                        tool=tool.remote_name,
                        reason=reason if isinstance(reason, str) and reason else error.message,
                    )
                )
            continue
        kept.append(tool)
    if tools and not kept:
        raise McpError(
            "no input schema of the MCP server's tools can be used",
            {"server": config.name, "tools": [tool.remote_name for tool in tools[:_SHOWN_TOOL_NAMES]]},
        )
    return tuple(kept)


def server_folder(config: McpServerConfig) -> Path:
    """The folder the server of ``config`` starts in: its own (``cwd``, item 637), else the workspace. A folder of Dot's
    own home is made when it is not there yet (the web-research server's data folder, which the server makes only when
    it first needs it); any other must be there already, or the server does not start, saying so."""
    if config.cwd is None:
        return workspace_dir()
    folder: Path = Path(config.cwd)
    # Judged where the folder really is: a ".." or a link out of Dot's home is not a folder of Dot's home.
    if folder.resolve().is_relative_to(dot_home().resolve()):
        folder.mkdir(parents=True, exist_ok=True)
    return folder


async def _connect_server(
    config: McpServerConfig, login_env: Mapping[str, str], auth: httpx2.Auth | None, sandbox: Sandbox
) -> _Connected:
    """Connect to ``config``, signing in with ``auth``, and take its tools; the connection is closed again when they
    cannot be used. An owner's client saved without its service's sign-in parameters takes them first
    (:func:`on_this_install`)."""
    config = on_this_install(config)
    secrets: dict[str, str] = await resolve_server_secrets(config)
    env: dict[str, str] = server_environment(config, login_env, secrets)
    headers: dict[str, str] = server_headers(config, secrets)
    connection: McpConnection = McpConnection(
        config, env, headers, auth, server_folder(config), server_log_path(config)
    )
    async with AsyncExitStack() as cleanup:
        cleanup.push_async_callback(connection.close)
        listed: tuple[McpTool, ...] = await connection.list_tools(sandbox)
        omitted: list[LeftOutTool] = []
        tools: tuple[McpTool, ...] = usable_tools(config, select_tools(config, listed), omitted)
        require_distinct_names(tools)
        try:
            await connection.discover_catalogue(sandbox)
        except McpError as error:
            # Resources and prompts are an optional extra: a server that cannot list them keeps the tools it served.
            message, context = masked_error(error)
            log.warning("mcp_catalogue_unavailable", server=config.name, error=message, context=context)
        instructions: str = (connection.instructions() or "")[:READ_CHARS]
        cleanup.pop_all()
    log.info("mcp_server_ready", server=config.name, tools=len(tools), offered=len(listed))
    return _Connected(
        connection=connection, listed=len(listed), tools=tools, instructions=instructions, omitted=tuple(omitted)
    )


async def _connect_kept(config: McpServerConfig, login_env: Mapping[str, str], sandbox: Sandbox) -> _Connected:
    """Connect to ``config`` as runs do: one that signs in (``oauth``) with the sign-in kept for it, never a new one."""
    auth: httpx2.Auth | None = await asyncio.to_thread(kept_sign_in, config) if config.oauth else None
    return await _connect_server(config, login_env, auth, sandbox)


async def _offered_tools(
    config: McpServerConfig, login_env: Mapping[str, str], sandbox: Sandbox
) -> tuple[McpTool, ...]:
    """Every tool ``config`` lists, whatever its allow list, connecting as runs do and closing the connection again."""
    config = on_this_install(config)
    auth: httpx2.Auth | None = await asyncio.to_thread(kept_sign_in, config) if config.oauth else None
    secrets: dict[str, str] = await resolve_server_secrets(config)
    env: dict[str, str] = server_environment(config, login_env, secrets)
    headers: dict[str, str] = server_headers(config, secrets)
    connection: McpConnection = McpConnection(
        config, env, headers, auth, server_folder(config), server_log_path(config)
    )
    try:
        return await connection.list_tools(sandbox)
    finally:
        await connection.close()


class McpHub:
    """The connected servers and the tools they offer to the model, and the enabled servers left out at the start. A
    server connected or removed while Dot runs (:meth:`connect`, :meth:`disconnect`) changes the tools of the runs
    that start after; a run keeps those it started with. What each server said of itself when it connected is kept
    (``instructions``), so that the instructions of a run can say what a server is for without reaching it
    (:meth:`purposes`, item 659). The daemon hands its hub out before the servers are reached
    (:func:`opening_hub`, item 4260): what needs them waits in :meth:`ready`."""

    def __init__(
        self,
        connections: Mapping[str, McpConnection],
        tools: tuple[McpTool, ...],
        failures: tuple[McpFailure, ...],
        configs: Mapping[str, McpServerConfig],
        login_env: Mapping[str, str],
        instructions: Mapping[str, str],
        omitted: tuple[LeftOutTool, ...] = (),
        sandbox: Sandbox | None = None,
    ) -> None:
        self._connections: dict[str, McpConnection] = dict(connections)
        self.tools: tuple[McpTool, ...] = tools
        self.failures: tuple[McpFailure, ...] = failures
        self.omitted: tuple[LeftOutTool, ...] = omitted
        self._configs: dict[str, McpServerConfig] = dict(configs)
        self._login_env: dict[str, str] = dict(login_env)
        self._instructions: dict[str, str] = dict(instructions)
        # The sandbox of what no run asks (item 3769): connecting, listing, a prompt. The daemon's start names it, the
        # confined profile while [shell] sandbox is on, else none; a run's call names its own.
        self._sandbox: Sandbox = sandbox if sandbox is not None else UNSANDBOXED
        self._changing: asyncio.Lock = asyncio.Lock()
        # The connecting of the start's servers (:meth:`open_behind`); ``None`` for a hub made whole.
        self._opening: asyncio.Task[None] | None = None
        self._closed: bool = False
        # When they were taken in: 0 for a hub made whole, which no run was asked of before.
        self.stood_at: float = 0.0

    def open_behind(self, configs: Sequence[McpServerConfig], joined: Callable[["McpHub"], None]) -> None:
        """Start the enabled servers of ``configs`` in a task of its own, as :func:`open_hub` does, and take them in
        all at once, in their order, so that a run's tools never depend on which answered first; ``joined`` is then
        called with the hub, before anyone who waits in :meth:`ready` goes on."""

        async def take() -> None:
            try:
                opened: McpHub = await open_hub(configs, self._login_env, sandbox=self._sandbox)
                self._connections = opened._connections
                self._instructions = opened._instructions
                self.tools, self.failures, self.omitted = opened.tools, opened.failures, opened.omitted
                joined(self)
                self.stood_at = time.time()
            except BaseException as error:
                if not self._closed:
                    log.error("mcp_start_failed", error=repr(error))
                raise

        self._opening = asyncio.create_task(take(), name="mcp-start")

    async def ready(self) -> None:
        """Wait until every server of the start is connected or left out; at once, with no turn of the loop, once they
        are. A waiter that is cancelled (a run stopped) leaves the servers connecting. ``McpError`` when the start as a
        whole failed: nothing then works without their tools in silence."""
        if self._opening is None:
            return
        if not self._opening.done():
            await asyncio.wait({self._opening})
        if self._opening.cancelled() or self._opening.exception() is not None:
            raise McpError("the MCP servers did not start; Dot starts again", {"servers": list(self._configs)})

    def starting(self) -> tuple[str, ...]:
        """The names of the servers of the start that are still connecting."""
        return () if self._opening is None or self._opening.done() else tuple(self._configs)

    @property
    def sandbox(self) -> Sandbox:
        """The sandbox of what no run asks: :meth:`get_prompt`, :meth:`attempt`, :meth:`offered`, :meth:`connect`, and
        a call outside a run (the web search page's)."""
        return self._sandbox

    def connected(self) -> tuple[str, ...]:
        """The names of the servers connected now."""
        return tuple(self._connections)

    def catalogue(self, server: str) -> McpCatalogue:
        """The lists kept from the server's connection, with no request to the server."""
        connection: McpConnection | None = self._connections.get(server)
        return McpCatalogue() if connection is None else connection.catalogue

    async def get_prompt(self, server: str, name: str, arguments: dict[str, str]) -> GetPromptResult:
        """A prompt the server lists, filled with ``arguments``, from the session of :attr:`sandbox`: the owner asks for
        it to edit in the composer, outside any run."""
        await self.ready()
        connection: McpConnection | None = self._connections.get(server)
        if connection is None:
            raise McpError("the MCP server is not connected", {"server": server})
        prompt: McpPrompt | None = next((item for item in connection.catalogue.prompts if item.name == name), None)
        if prompt is None:
            raise McpError("the MCP server has not listed this prompt", {"server": server, "prompt": name})
        missing: list[JsonValue] = [
            argument.name for argument in prompt.arguments if argument.required and not arguments.get(argument.name)
        ]
        extra: list[JsonValue] = [
            key for key in sorted(set(arguments).difference(arg.name for arg in prompt.arguments))
        ]
        if missing or extra:
            raise McpError(
                "the arguments do not match the MCP prompt",
                {"server": server, "prompt": name, "missing": missing, "extra": extra},
            )
        return await connection.get_prompt(name, arguments, self._sandbox)

    def configs(self) -> dict[str, McpServerConfig]:
        """Every enabled server the hub has, connected or left out, by name."""
        return dict(self._configs)

    def purposes(self, held: Sequence[str]) -> dict[str, McpPurpose]:
        """What the line of each connected server's tool group says it is for (item 659), by the group's name: its
        ``description`` (the owner's, or Dot's for a server that comes with it), else what it said of itself when it
        connected (:func:`dotagent.mcp.purpose.purpose_of`) with the secrets ``held`` masked. A server with neither has
        none. It reads what the hub holds and reaches no server, so a run's start waits for none."""
        found: dict[str, McpPurpose] = {}
        for server in self._connections:
            tools: tuple[McpTool, ...] = tuple(tool for tool in self.tools if tool.server == server)
            purpose: McpPurpose | None = purpose_of(self._configs[server], self._instructions.get(server), tools, held)
            if purpose is not None:
                found[PREFIX + server] = purpose
        return found

    async def call(self, tool: McpTool, arguments: JsonObject, *, sandbox: Sandbox) -> McpAnswer:
        """Call ``tool`` on the session of ``sandbox``, the calling run's (item 3769)."""
        connection: McpConnection | None = self._connections.get(tool.server)
        if connection is None:
            raise McpError(
                "the MCP server was removed from Dot while the run worked",
                {"server": tool.server, "tool": tool.remote_name},
            )
        # A tool Dot takes as read-only is called again once when its connection broke (item 513).
        return await connection.call_tool(tool.remote_name, arguments, tool.hints.read_only is True, sandbox)

    async def call_unoffered(
        self, server: str, remote_name: str, arguments: JsonObject, *, sandbox: Sandbox
    ) -> CallToolResult:
        """Call the tool ``remote_name`` of the connected server ``server`` that its allow list keeps from the model
        (item 655: the web-research server's search, which web_search asks), on the session of ``sandbox``, the calling
        run's or, outside a run, :attr:`sandbox` (item 3769); taken as read-only, so a broken
        connection is tried again once. It judges neither the server, the tool nor the arguments: its one caller
        (``tools.web.web_research_search``) names them as constants, after Dot's own rule judged the query; a new
        caller must judge what it sends as a run's call is judged."""
        connection: McpConnection | None = self._connections.get(server)
        if connection is None:
            raise McpError("the MCP server is not connected", {"server": server, "tool": remote_name})
        # Dot's own read asks the owner nothing: a request for input in it is declined or confirmed, and logged.
        answer: McpAnswer = await connection.call_tool(remote_name, arguments, True, sandbox)
        return answer.result

    async def attempt(self, config: McpServerConfig, auth: httpx2.Auth | None) -> tuple[McpTool, ...]:
        """Connect to ``config`` once, signing in with ``auth``, and close the connection again: the tools the model
        would get from it, connected in :attr:`sandbox` as no run asks. Raises when it cannot be used, as
        :func:`open_hub` would leave it out."""
        done: _Connected = await _connect_server(config, self._login_env, auth, self._sandbox)
        await done.connection.close()
        return done.tools

    async def offered(self, config: McpServerConfig) -> tuple[McpTool, ...]:
        """Every tool ``config`` lists, for the owner to choose its allow list from, connected in :attr:`sandbox`."""
        return await _offered_tools(config, self._login_env, self._sandbox)

    async def connect(self, config: McpServerConfig) -> tuple[McpTool, ...]:
        """Connect ``config`` as runs connect to it, in the place of a server of the same name, and return the tools the
        model gets from it, its first session in :attr:`sandbox`. One that cannot be connected raises, and the hub stays
        as it was. A change waits for the servers of the start, which would otherwise be taken in over it."""
        await self.ready()
        async with self._changing:
            done: _Connected = await _connect_kept(config, self._login_env, self._sandbox)
            previous: McpConnection | None = self._connections.pop(config.name, None)
            self._connections[config.name] = done.connection
            self._configs[config.name] = config
            self._instructions[config.name] = done.instructions
            self.tools = (*(tool for tool in self.tools if tool.server != config.name), *done.tools)
            self.failures = tuple(failure for failure in self.failures if failure.server != config.name)
            self.omitted = (
                *(item for item in self.omitted if item.server != config.name),
                *done.omitted,
            )
        if previous is not None:
            await previous.close()
        return done.tools

    async def disconnect(self, server: str) -> None:
        """Take the server ``server`` out, with its tools; nothing happens for one that is not here. It waits for the
        servers of the start, as :meth:`connect` does."""
        await self.ready()
        async with self._changing:
            connection: McpConnection | None = self._connections.pop(server, None)
            self._configs.pop(server, None)
            self._instructions.pop(server, None)
            self.tools = tuple(tool for tool in self.tools if tool.server != server)
            self.failures = tuple(failure for failure in self.failures if failure.server != server)
            self.omitted = tuple(item for item in self.omitted if item.server != server)
        if connection is not None:
            await connection.close()

    async def rest(self, at_work: frozenset[str]) -> None:
        """End the servers no run needs now, their tools still offered (:meth:`McpConnection.rest`, item 4350)."""
        await asyncio.gather(*(one.rest(at_work) for one in list(self._connections.values())))

    async def close(self) -> None:
        """End every server by one deadline, the opening and the connected side by side; one that hangs is given
        up on at the deadline and named with the seconds, so that what closes after the servers still closes
        (items 4291, 4309). Never raises."""
        self._closed = True
        deadline: float = time.monotonic() + _CLOSE_S
        closing: asyncio.Task[None] = asyncio.create_task(_close_all(list(self._connections.values()), deadline))
        with suppress(asyncio.CancelledError):  # Waited for all the same; the close itself never raises.
            if self._opening is not None:
                # Still connecting: :func:`open_hub` ends the servers of the start.
                self._opening.cancel()
                await wait_ending([self._opening], deadline)
        with suppress(asyncio.CancelledError):  # It ends by itself at the deadline, and names what hangs.
            await wait_ending([closing], deadline + 1.0)
        if self._opening is not None and not self._opening.done():
            # Which of them hangs is not known here.
            starting: list[str] = [name for name in self._configs if name not in self._connections]
            log.warning("mcp_close_given_up", starting=starting, seconds=_CLOSE_S)


async def rest_unused(hub: McpHub, at_work: Callable[[], Sequence[str]]) -> None:
    """End the servers no run needs, one look a minute until cancelled; ``at_work`` names the runs at work (item
    4350)."""
    while True:
        await asyncio.sleep(_REST_LOOK_S)
        await hub.rest(frozenset(at_work()))


def _failure(config: McpServerConfig, error: Exception) -> McpFailure:
    """The record of a server that could not start. An error that is not one of Dot's own is a fault in Dot or in the
    MCP library, logged with its traceback."""
    log_file: str = str(server_log_path(config))
    if isinstance(error, DotError):
        # The context holds the server's URL and arguments and the tail of what it printed, where a key may be (item
        # 558): the log, the status and the page say where it is and why it failed without it.
        message, detail = masked_error(error)
        log.warning("mcp_server_left_out", server=config.name, error=message, context=detail)
        return McpFailure(server=config.name, error=message, detail=detail, log=log_file)
    log.error("mcp_server_crashed", server=config.name, exc_info=error)
    words: str = redact_known(f"{type(error).__name__}: {error}", known_secrets(filled=True))
    return McpFailure(server=config.name, error=words, detail={}, log=log_file)


async def _close_all(connections: Sequence[McpConnection], deadline: float) -> None:
    """Close ``connections`` side by side by ``deadline``; those that hang are given up on and named."""
    closing: dict[str, asyncio.Task[None]] = {one.name: asyncio.create_task(one.close()) for one in connections}
    with suppress(asyncio.CancelledError):  # Waited for all the same (item 4309); what called goes on ending.
        await wait_ending(closing.values(), deadline)
    hung: list[str] = [name for name, task in closing.items() if not task.done()]
    if hung:
        log.warning("mcp_close_given_up", servers=hung, seconds=_CLOSE_S)


def _outcome(started: asyncio.Task[_Connected]) -> _Connected | BaseException:
    """What a start that is over came to."""
    if started.cancelled():
        return asyncio.CancelledError()
    return started.exception() or started.result()


async def _end_start(starting: asyncio.Task[_Connected], deadline: float) -> None:
    """End a server of a start that was cut: its connecting, else the connection it came to."""
    starting.cancel()
    await wait_ending([starting], deadline)
    if starting.done() and not starting.cancelled() and starting.exception() is None:
        await _close_all([starting.result().connection], deadline)


async def open_hub(
    configs: Sequence[McpServerConfig], login_env: Mapping[str, str], *, sandbox: Sandbox | None = None
) -> McpHub:
    """Start every enabled server at once. One that cannot start is left out with the reason, and the others serve
    their tools, so Dot starts without the tools of a broken server. A cancellation stops every server again."""
    active: Sandbox = sandbox if sandbox is not None else UNSANDBOXED
    enabled: list[McpServerConfig] = [config for config in configs if config.enabled]
    tasks: list[asyncio.Task[_Connected]] = [
        asyncio.create_task(_connect_kept(config, login_env, active)) for config in enabled
    ]
    try:
        # Not gathered: a gathering that is cut ends every start before it says so, and the servers that had connected
        # would wait for the one that hangs.
        if tasks:
            await asyncio.wait(tasks)
    except BaseException:
        # Cancelled while they start (the daemon stopping): the servers that had connected are stopped too, as the
        # others are by the cancellation (the review of 2026-11-01), side by side by one deadline (item 4309).
        deadline: float = time.monotonic() + _CLOSE_S
        with suppress(asyncio.CancelledError):
            await wait_ending([asyncio.create_task(_end_start(task, deadline)) for task in tasks], deadline)
        raise
    outcomes: list[_Connected | BaseException] = [_outcome(task) for task in tasks]
    connected: dict[str, _Connected] = {
        config.name: outcome
        for config, outcome in zip(enabled, outcomes, strict=True)
        if isinstance(outcome, _Connected)
    }
    interrupted: list[BaseException] = [
        outcome for outcome in outcomes if isinstance(outcome, BaseException) and not isinstance(outcome, Exception)
    ]
    if interrupted:
        await _close_all([one.connection for one in connected.values()], time.monotonic() + _CLOSE_S)
        raise interrupted[0]
    failures: tuple[McpFailure, ...] = tuple(
        _failure(config, outcome)
        for config, outcome in zip(enabled, outcomes, strict=True)
        if isinstance(outcome, Exception)
    )
    tools: tuple[McpTool, ...] = tuple(tool for done in connected.values() for tool in done.tools)
    omitted: tuple[LeftOutTool, ...] = tuple(item for done in connected.values() for item in done.omitted)
    return McpHub(
        {name: done.connection for name, done in connected.items()},
        tools,
        failures,
        {config.name: config for config in enabled},
        login_env,
        {name: done.instructions for name, done in connected.items()},
        omitted,
        sandbox=active,
    )


def opening_hub(
    configs: Sequence[McpServerConfig],
    login_env: Mapping[str, str],
    sandbox: Sandbox,
    joined: Callable[[McpHub], None],
) -> McpHub:
    """A hub that already knows the enabled servers of ``configs`` and connects them behind the caller
    (:meth:`McpHub.open_behind`), so that the daemon serves meanwhile (item 4260)."""
    enabled: dict[str, McpServerConfig] = {config.name: config for config in configs if config.enabled}
    hub: McpHub = McpHub({}, (), (), enabled, login_env, {}, sandbox=sandbox)
    hub.open_behind(configs, joined)
    return hub


async def _inspect(config: McpServerConfig, login_env: Mapping[str, str], sandbox: Sandbox) -> ServerReport:
    log_file: str = str(server_log_path(config))
    if not config.enabled:
        return ServerReport(server=config.name, enabled=False, listed=0, tools=(), error=None, detail={}, log=log_file)
    try:
        connected: _Connected = await _connect_kept(config, login_env, sandbox)
    except Exception as exc:  # noqa: BLE001 - _failure logs it, and the report shows it on the server's card
        # Any failure, as :func:`open_hub` leaves the server out with it.
        failure: McpFailure = _failure(config, exc)
        return ServerReport(
            server=config.name,
            enabled=True,
            listed=0,
            tools=(),
            error=failure.error,
            detail=failure.detail,
            log=failure.log,
        )
    await connected.connection.close()
    return ServerReport(
        server=config.name,
        enabled=True,
        listed=connected.listed,
        tools=connected.tools,
        error=None,
        detail={},
        log=log_file,
        omitted=connected.omitted,
    )


async def inspect_servers(
    configs: Sequence[McpServerConfig], login_env: Mapping[str, str], *, sandbox: Sandbox | None = None
) -> tuple[ServerReport, ...]:
    """Connect to each server once and report what the model would get from it; failures are reported, not raised."""
    active: Sandbox = sandbox if sandbox is not None else UNSANDBOXED
    return tuple(await asyncio.gather(*(_inspect(config, login_env, active) for config in configs)))
