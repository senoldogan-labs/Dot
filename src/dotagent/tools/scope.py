"""``scope`` (items 2215 and 4377, docs/recon.md): a run registers a bug bounty program's scope itself (action
``add``) and reads the owner's hosts and the scopes held (action ``list``). Each action is the tool it was,
``scope_add`` and ``scope_list``, which checks its own arguments and judges its own action under that name, for the
owner's rules and the record.

``dotx scope add`` writes ``scopes.toml`` in Dot's home, which the sandbox closes to a run's commands; the tool writes
it from Dot's own process, through the same store (:mod:`dotagent.scopes`), so a run under the sandbox registers the
program as a yolo run does. What must hold is checked here, in every mode (:mod:`dotagent.scope_grounds`): each host
is written in the owner's own words of the run or on the program's scope page the run read with ``web_fetch`` (a page of
a bug bounty platform or of the host itself), and no host is a private address, a local name, a bare public suffix
or this Mac. What only asks is the policy's: the call carries ``persistence``, so a run that read outside content is
asked once, in every mode but yolo and free mode.
"""

import asyncio
import secrets
import socket
from collections.abc import Sequence
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, JsonValue, ValidationError

from dotagent import scopes
from dotagent.agent.orders import fenced
from dotagent.config import ReconScope
from dotagent.core.errors import ToolInputError
from dotagent.core.text import truncate_middle
from dotagent.core.types import JsonObject
from dotagent.llm.types import ToolSpec
from dotagent.policy.types import ActionInfo, Flag
from dotagent.scope_grounds import (
    grounded_in,
    normal_host,
    page_speaks_for,
    refusal_of,
    registrable_label,
    registrable_suffix,
)
from dotagent.tools.base import (
    ACTING_MODES,
    ALL_MODES,
    CallTraits,
    PreparedCall,
    RegisteredTool,
    ToolArgs,
    ToolResult,
    fail,
    make_tool,
    mark_untrusted,
    ok,
    refuse,
)
from dotagent.tools.browser import checked_url
from dotagent.tools.context import ToolContext
from dotagent.tools.schema import tool_parameters_schema
from dotagent.web.documents import ReadDocument

SCOPE_TOOL: str = "scope"
# The name each action is judged and recorded under, the tool it was until item 4377.
SCOPE_ADD_TOOL: str = "scope_add"
SCOPE_LIST_TOOL: str = "scope_list"
# The event of hosts a run added to a scope (item 2215), which the chat draws as a line with Remove (item 2215).
SCOPE_ADDED_EVENT: str = "scope_added"
_TIMEOUT_S: float = 15.0
_MAX_HOSTS: int = 100
# A scope widens what the port scan and security_scan may touch in every later run: written as a lasting note is, so
# once the run has read untrusted content the policy asks first, in every mode but yolo and free mode.
_SHAPES_LATER_RUNS: tuple[Flag, ...] = ("persistence",)


class ScopeAddArgs(ToolArgs):
    program: str = Field(
        min_length=2,
        max_length=120,
        description="The program and its platform, e.g. 'HackerOne · Acme'.",
    )
    hosts: list[str] = Field(
        min_length=1,
        max_length=_MAX_HOSTS,
        description="In-scope hosts as the page lists them (`*.acme.com` is kept as acme.com, covering subdomains).",
    )
    source_url: str = Field(
        default="",
        max_length=300,
        description="The program's scope page you read with web_fetch; empty only when the owner named the hosts.",
    )
    note: str = Field(
        default="",
        max_length=600,
        description="Its rules in a line: rate limit, exclusions, bans.",
    )


class ScopeListArgs(ToolArgs):
    pass


class ScopeArgs(ToolArgs):
    # The arguments ``scope`` lists to the model: those of ``add``; ``list`` takes none. A call is checked by the model
    # of its action. (No docstring: it would be the schema's description, which the model reads.)

    action: Literal["add", "list"]
    program: str | None = Field(
        default=None,
        min_length=2,
        max_length=120,
        description="add: the program and its platform, e.g. 'HackerOne · Acme'.",
    )
    hosts: list[str] | None = Field(
        default=None,
        min_length=1,
        max_length=_MAX_HOSTS,
        description="add: in-scope hosts as the page lists them (`*.acme.com` is kept as acme.com, with subdomains).",
    )
    source_url: str | None = Field(
        default=None,
        max_length=300,
        description="add: the program's scope page you read with web_fetch; none when the owner named the hosts.",
    )
    note: str | None = Field(
        default=None,
        max_length=600,
        description="add: its rules in a line: rate limit, exclusions, bans.",
    )


def mac_names() -> tuple[str, ...]:
    """The names this Mac answers to on its network: its host name, with and without ``.local``."""
    name: str = socket.gethostname().strip().lower().rstrip(".")
    bare: str = name.removesuffix(".local")
    return tuple(dict.fromkeys(item for item in (name, bare, f"{bare}.local") if item))


def _source(args: ScopeAddArgs, ctx: ToolContext) -> ReadDocument | str | None:
    """The page ``source_url`` names, as this run's ``web_fetch`` read it; ``None`` when no page is named, and the line
    that says what to do when the run has not read it."""
    if not args.source_url.strip():
        return None
    try:
        url: str = checked_url(args.source_url, ctx.runtime.config)
    except ToolInputError as exc:
        return f"source_url cannot be read: {exc.message}"
    read: ReadDocument | None = ctx.read_documents.read_at(url)
    if read is None:
        return (
            f"This run has not read {url} with web_fetch (or read it too many pages ago). Read the program's scope "
            "page with web_fetch first, then add again: the hosts are checked against that page. In a run with no "
            "web_fetch, leave source_url out: only the hosts the owner wrote in their own words can be added."
        )
    return read


def _ungrounded(
    hosts: tuple[str, ...], owner_words: str, page: ReadDocument | None, platforms: tuple[str, ...]
) -> tuple[str, ...]:
    """Why each host of ``hosts`` the owner's words and ``page`` do not ground is not added, one line each."""
    page_host: str = (urlsplit(page.document.url).hostname or "") if page is not None else ""
    page_text: str = (
        f"{page.readable.title}\n{page.readable.description}\n{page.readable.text}" if page is not None else ""
    )
    lines: list[str] = []
    for host in hosts:
        if grounded_in(host, owner_words, by_label=True):
            continue
        label: str | None = registrable_label(host)
        # The line names every way the host could have been written, so the run fixes its call in one step instead of
        # trying one spelling after another.
        also: str = f" or {label}" if label is not None else ""
        if page is None:
            lines.append(
                f"{host}: not in the owner's words ({host}{also} is not written there), and no scope page was "
                "named (source_url)"
            )
        elif not page_speaks_for(page_host, host, platforms):
            lines.append(
                f"{host}: {page_host} is neither a bug bounty platform ([recon] scope_platforms) nor {host} or a "
                "name above it, so its page cannot put the host in a scope"
            )
        elif not grounded_in(host, page_text):
            lines.append(f"{host}: not written on {page.document.url} as a whole name (nor as *.{host})")
    return tuple(lines)


def _same_name(
    hosts: tuple[str, ...], owner_words: str, page: ReadDocument | None, platforms: tuple[str, ...]
) -> tuple[str, ...]:
    """Why a host the owner's words name only by its label may not join another host of the same label on another
    suffix (item 2237): ``nettiauto`` is one site, and ``nettiauto.com`` and ``nettiauto.de`` are two — the bare label
    opens the first, and the second only when the words write it whole. A subdomain and its parent share both the label
    and the suffix, so neither is the other's twin; a host the words or the page write whole stands as it is, and one
    neither writes is left to :func:`_ungrounded` alone, which says why it is not added."""
    page_host: str = (urlsplit(page.document.url).hostname or "") if page is not None else ""
    page_text: str = (
        f"{page.readable.title}\n{page.readable.description}\n{page.readable.text}" if page is not None else ""
    )
    lines: list[str] = []
    for host in hosts:
        label: str | None = registrable_label(host)
        if label is None:
            continue
        if grounded_in(host, owner_words):
            continue
        page_written: bool = (
            page is not None and page_speaks_for(page_host, host, platforms) and grounded_in(host, page_text)
        )
        if page_written:
            continue
        if not grounded_in(host, owner_words, by_label=True):
            continue  # neither the words nor the page write it: _ungrounded says why it is not added

        def twin_of(other: str, host: str = host, label: str = label) -> bool:
            return (
                other != host
                and registrable_label(other) == label
                and registrable_suffix(other) != registrable_suffix(host)
            )

        twin: str | None = next((other for other in hosts if twin_of(other)), None) or next(
            (other for scope in scopes.load_scopes() for other in scope.hosts if twin_of(other)),
            None,
        )
        if twin is not None:
            lines.append(
                f"{host}: {twin} is the same site as {host} by the name {label}, and your words name it only as "
                f"{label} — write {host} whole to add it"
            )
    return tuple(lines)


def _shown(scope: ReconScope) -> str:
    hosts: str = ", ".join(scope.hosts) if scope.hosts else "(no hosts yet)"
    rules: str = f" — {scope.note}" if scope.note else ""
    page: str = f" ({scope.url})" if scope.url else ""
    return f"{scope.program}{page}: {hosts}{rules}"


def _classify_scope_add(args: ScopeAddArgs, ctx: ToolContext) -> ActionInfo:
    hosts: str = ", ".join(normal_host(host) for host in args.hosts)
    stripped_url: str = args.source_url.strip()
    source: str = f" from {stripped_url}" if stripped_url else " from the owner's words"
    summary: str = f"Add to the scope of {args.program.strip()}: {hosts}{source}"
    return ActionInfo(
        tool=SCOPE_ADD_TOOL,
        kind="meta",
        risk="low",
        summary=truncate_middle(summary, 600),
        target="scopes",
        flags=_SHAPES_LATER_RUNS,
    )


def _normal_hosts(raw_hosts: list[str]) -> tuple[str, ...]:
    """Normalized, deduplicated non-blank hosts in the order given."""
    return tuple(dict.fromkeys(normal_host(host) for host in raw_hosts if host.strip()))


def _refusal_result(problems: tuple[str, ...]) -> ToolResult:
    """Refusal result listing every host problem when any host may not be added."""
    return refuse(
        "Not added; nothing was written:\n- "
        + "\n- ".join(problems)
        + "\nA host is added only when the program's scope page you read with web_fetch (a bug bounty "
        "platform's, or one served from the host itself or a name above it) or the owner's own words name it."
    )


def _host_problems(
    hosts: tuple[str, ...],
    own_names: tuple[str, ...],
    owner_words: str,
    source: ReadDocument | None,
    platforms: tuple[str, ...],
) -> tuple[str, ...]:
    """Every reason a host of ``hosts`` may not be added: refusals, grounding, and twin names."""
    refused: tuple[str, ...] = tuple(
        f"{host}: {why}" for host in hosts if (why := refusal_of(host, own_names)) is not None
    )
    allowed: tuple[str, ...] = tuple(host for host in hosts if refusal_of(host, own_names) is None)
    return (
        *refused,
        *_ungrounded(allowed, owner_words, source, platforms),
        *_same_name(allowed, owner_words, source, platforms),
    )


def _checked_source(args: ScopeAddArgs, ctx: ToolContext, hosts: tuple[str, ...]) -> ReadDocument | ToolResult | None:
    """Verify ``source_url`` and every host in ``hosts``, or return the error result."""
    own: tuple[str, ...] = mac_names()
    source: ReadDocument | str | None = _source(args, ctx)
    if isinstance(source, str):
        return fail(f"Not added. {source}")
    platforms: tuple[str, ...] = ctx.runtime.config.recon.scope_platforms
    try:
        problems: tuple[str, ...] = _host_problems(hosts, own, ctx.user_text(), source, platforms)
    except scopes.ScopesFileError as exc:
        return fail(f"Not added: {exc.message}")
    if problems:
        return _refusal_result(problems)
    return source


def _scope_entry(args: ScopeAddArgs, hosts: tuple[str, ...], url: str, run_id: str) -> ReconScope | ToolResult:
    """Build the :class:`ReconScope` to merge, or a :func:`fail` result when validation fails."""
    try:
        return ReconScope(
            program=args.program.strip(),
            hosts=hosts,
            url=truncate_middle(url, 300),
            note=args.note.strip(),
            source_run=run_id,
        )
    except ValidationError as exc:
        problems_text: str = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors()
        )
        return fail(f"Not added: {problems_text}")


def _added_event(change: scopes.Merged, url: str) -> JsonObject:
    """Payload for :data:`SCOPE_ADDED_EVENT` when ``change`` added hosts."""
    added: list[JsonValue] = list(change.added)
    return {
        "program": change.scope.program,
        "hosts": added,
        "url": url,
        "note": change.scope.note,
        "created": change.created,
    }


def _added_text(change: scopes.Merged, owner_words: str) -> str:
    """Confirmation message after merging ``change`` into the scope store."""
    verb: str = "Registered" if change.created else "Updated"
    news: str = ", ".join(change.added) if change.added else "none (it held every host already)"
    # Which of the words opened a host by its name (item 2237): the owner sees what his own words ground, beside a
    # page's host written whole.
    named: tuple[str, ...] = tuple(
        f"{registrable_label(host)} → {host}"
        for host in change.added
        if registrable_label(host) is not None
        and not grounded_in(host, owner_words)
        and grounded_in(host, owner_words, by_label=True)
    )
    by_name: str = f"\nYour words opened them by name: {', '.join(named)}." if named else ""
    return (
        f"{verb} the scope: {_shown(change.scope)}\nNew hosts: {news}.{by_name}\nrecon's port scan and "
        "security_scan now run on these hosts, and every report names the program. Keep to its rules."
    )


def _added_result(change: scopes.Merged, owner_words: str, run_id: str) -> ToolResult:
    """Return the confirmation result, fenced and marked untrusted when an earlier run wrote it."""
    text: str = _added_text(change, owner_words)
    if not change.earlier_run or change.earlier_run == run_id:
        return ok(text)
    # The held program, page and rules are another run's words (perhaps copied from a page it read): fenced, as in
    # the list, and this run is marked as having read outside content.
    return mark_untrusted(ok(fenced("scope_add", text, secrets.token_hex(8))))


async def _run_scope_add(args: ScopeAddArgs, ctx: ToolContext) -> ToolResult:
    hosts: tuple[str, ...] = _normal_hosts(args.hosts)
    if not hosts:
        return fail("Not added: no host was named.")
    source: ReadDocument | ToolResult | None = _checked_source(args, ctx, hosts)
    if isinstance(source, ToolResult):
        return source
    url: str = source.document.url if source is not None else ""
    entry: ReconScope | ToolResult = _scope_entry(args, hosts, url, ctx.run_id)
    if isinstance(entry, ToolResult):
        return entry
    try:
        change: scopes.Merged = await asyncio.to_thread(scopes.merge_scope, entry)
    except scopes.ScopesFileError as exc:
        return fail(f"Not added: {exc.message}")
    if change.added:
        await ctx.runtime.bus.emit(ctx.run_id, SCOPE_ADDED_EVENT, _added_event(change, url), True)
    return _added_result(change, ctx.user_text(), ctx.run_id)


def _add_tool() -> RegisteredTool:
    return make_tool(
        name=SCOPE_ADD_TOOL,
        description="Register a bug bounty program's scope.",
        args_model=ScopeAddArgs,
        modes=ACTING_MODES,
        parallel_safe=False,
        timeout_s=_TIMEOUT_S,
        classify=_classify_scope_add,
        run=_run_scope_add,
    )


def _list_tool() -> RegisteredTool:
    def classify(args: ScopeListArgs, ctx: ToolContext) -> ActionInfo:
        return ActionInfo(
            tool=SCOPE_LIST_TOOL, kind="meta", risk="safe", summary="List the scopes", target="scopes", flags=()
        )

    async def run(args: ScopeListArgs, ctx: ToolContext) -> ToolResult:
        recon = ctx.runtime.config.recon
        try:
            held: tuple[ReconScope, ...] = (*recon.scopes, *scopes.load_scopes())
        except scopes.ScopesFileError as exc:
            return fail(exc.message)
        owned: str = ", ".join(recon.owned_hosts) if recon.owned_hosts else "(none)"
        lines: list[str] = [f"Owned hosts: {owned}"]
        if not held:
            lines.append("No scope yet: register a program with the add action after reading its scope page.")
        lines.extend(f"- {_shown(scope)}" for scope in held)
        text: str = truncate_middle("\n".join(lines), ctx.output_chars)
        if not any(scope.source_run for scope in held):
            return ok(text)
        # A run wrote a scope's program, page and rules (the add action, perhaps from a page it had just read): they
        # are fenced as outside words, and the run that reads them is marked as having read outside content.
        return mark_untrusted(ok(fenced("scopes", text, secrets.token_hex(8))))

    return make_tool(
        name=SCOPE_LIST_TOOL,
        description="List the scopes.",
        args_model=ScopeListArgs,
        modes=ALL_MODES,
        parallel_safe=True,
        timeout_s=_TIMEOUT_S,
        classify=classify,
        run=run,
    )


# What a call of each action is held to: listing reads, so it may run beside others; a scope is written alone.
_ACTION_TRAITS: dict[str, CallTraits] = {
    "add": CallTraits(parallel_safe=False, timeout_s=_TIMEOUT_S, retry=False),
    "list": CallTraits(parallel_safe=True, timeout_s=_TIMEOUT_S, retry=False),
}
# The tool each action was: an agent's saved list that names one of them allows that action only.
_OLD_TOOL_OF_ACTION: dict[str, str] = {"add": SCOPE_ADD_TOOL, "list": SCOPE_LIST_TOOL}


def allowed_scope_actions(tools: Sequence[str]) -> frozenset[str] | None:
    """The actions of ``scope`` an agent whose saved list is ``tools`` may call: every one for a list that names
    ``scope`` itself or names no tools (``None``), else those whose old tool it names."""
    if not tools or SCOPE_TOOL in tools:
        return None
    return frozenset(action for action, old in _OLD_TOOL_OF_ACTION.items() if old in tools)


def _action_of(arguments: JsonObject) -> str:
    """The action a call asks for; ``add``, the one held most tightly, for a call that names none that exists."""
    action: object = arguments.get("action")
    return action if isinstance(action, str) and action in _ACTION_TRAITS else "add"


async def _refuse_action(action: str, arguments: JsonObject, ctx: ToolContext) -> None:
    """Refuse an action this run is not given: by its mode, the agent's saved list, or the owner's switch."""
    if action == "add" and ctx.mode not in ACTING_MODES:
        raise ToolInputError(
            f"scope action add is not available in {ctx.mode} mode: it lists only.",
            {"tool": SCOPE_TOOL, "mode": ctx.mode},
        )
    if ctx.agent_id is not None:
        allowed: frozenset[str] | None = allowed_scope_actions((await ctx.runtime.store.get_agent(ctx.agent_id)).tools)
        if allowed is not None and action not in allowed:
            raise ToolInputError(
                f"scope action {action} is not among this agent's tools: it may "
                + (f"use the action {', '.join(sorted(allowed))} only." if allowed else "not use scope."),
                {"tool": SCOPE_TOOL, "agent_id": ctx.agent_id, "allowed": ", ".join(sorted(allowed))},
            )
    # The owner's switch (item 2219): off, a run registers no scope itself.
    if action == "add" and not ctx.runtime.runs_add_scopes.on:
        raise ToolInputError(
            "scope action add is switched off: the owner keeps runs from registering scopes. Give them the command a "
            "scan's refusal prints, to type in their own terminal; do not run it from this run.",
            {"tool": SCOPE_TOOL, "arguments": arguments},
        )


def build_scope_tool() -> RegisteredTool:
    kinds: dict[str, RegisteredTool] = {"add": _add_tool(), "list": _list_tool()}

    async def prepare(arguments: JsonObject, ctx: ToolContext) -> PreparedCall:
        asked: object = arguments.get("action")
        if not isinstance(asked, str) or asked not in kinds:
            raise ToolInputError(
                f"Invalid arguments for scope: action must be one of {', '.join(kinds)}, not {asked!r}. Nothing was "
                "run: send the whole call again, corrected.",
                {"tool": SCOPE_TOOL, "received": arguments},
            )
        await _refuse_action(asked, arguments, ctx)
        return await kinds[asked].prepare({key: value for key, value in arguments.items() if key != "action"}, ctx)

    return RegisteredTool(
        spec=ToolSpec(
            name=SCOPE_TOOL,
            description=(
                "Bug bounty scopes. list: the owner's hosts and each scope with its rules. add: register a program "
                "so recon's port scan and security_scan may test its hosts; each must be on its scope page (web_fetch "
                "it first) or in the owner's words."
            ),
            parameters=tool_parameters_schema(ScopeArgs),
        ),
        modes=ALL_MODES,
        parallel_safe=False,
        timeout_s=_TIMEOUT_S,
        prepare=prepare,
        traits=lambda arguments: _ACTION_TRAITS[_action_of(arguments)],
    )
