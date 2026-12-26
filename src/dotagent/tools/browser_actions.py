"""``browser_action_save`` and ``browser_action_run`` (item 2638): a site's browser work saved once from the chat's own
``browser_act`` calls, and replayed without the model.

A save turns the chat's last batches that went through (the browser session's trail) into the next version of an
action (:mod:`dotagent.browser.site_actions`), every text a step wrote made a parameter. A replay is the run's own
calls: the executor hands ``browser_action_run`` the nested path ``code_run`` has, so each batch is a real
``browser_act`` call of the run, judged by the same gate, with the same events, as the model's would be. This tool
decides nothing a step may do. A step whose element is not found stops the replay before its batch, with a resume the
model hands back with the ref it means; the batch that then goes through writes the action's next version, recorded in
its audit log.
"""

import asyncio
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic import Field, model_validator

from dotagent.browser.site_action_store import (
    AuditEvent,
    SiteActionTooLarge,
    append_audit,
    audit_now,
    newest,
    site_actions_dir,
    write_next,
)
from dotagent.browser.site_actions import (
    ActionBatch,
    Draft,
    Locator,
    SiteAction,
    act_step,
    action_of,
    describe_target,
    filled_values,
    healed,
    locator_at,
    masked,
    path_of,
    refused_flags,
    resolve,
    same_page,
    site_of,
    slug_of,
    texts_of,
)
from dotagent.browser.site_trail import TRAIL_ENTRIES, PeekedLines, Resume, resume_token
from dotagent.codemode.inner import SITE_ACTION_RUN_TOOL, NestedCalls, NestedResult
from dotagent.core.logs import get_logger
from dotagent.core.text import mask_known
from dotagent.core.types import JsonObject
from dotagent.policy.types import ActionInfo
from dotagent.secrets import known_secrets, mask_filled
from dotagent.tools.base import (
    ACTING_MODES,
    RegisteredTool,
    ToolArgs,
    ToolResult,
    fail,
    make_tool,
    mark_untrusted,
    ok,
    refuse,
)
from dotagent.tools.browser import browser_tool
from dotagent.tools.context import ToolContext, read_outside

SITE_ACTION_SAVE_TOOL: str = "browser_action_save"
_OPEN: str = "browser_open"
_SNAPSHOT: str = "browser_snapshot"
_ACT: str = "browser_act"
_NEEDED: tuple[str, ...] = (_OPEN, _SNAPSHOT, _ACT)
# A replay is as many browser calls as its batches, each with its own limit, and may wait for the owner's answers.
_RUN_TIMEOUT_S: float = 1800.0
_SAVE_TIMEOUT_S: float = 30.0
_UNLOGGED: str = "Note: the audit log could not be written. What follows stands."
_NOT_HELD: str = (
    "that resume is not this chat's, or was used: call browser_action_run without resume to start the action "
    "from its first page, or do the rest with browser_act."
)

if TYPE_CHECKING:
    from dotagent.browser.session import BrowserSession

_log = get_logger("dotagent.tools.browser_actions")


class SaveArgs(ToolArgs):
    name: str = Field(min_length=1, max_length=60, description="A slug: post, read-inbox.")
    description: str = Field(min_length=1, max_length=160)
    batches: int = Field(
        ge=1,
        le=TRAIL_ENTRIES,
        description="How many of the chat's last browser_act calls that went through, from the job's first page.",
    )
    params: dict[str, str] = Field(
        default_factory=dict, description='Every text they typed, by a name: {"text": "Hello"}.'
    )


class RunArgs(ToolArgs):
    site: str = Field(min_length=1, max_length=253)
    name: str = Field(min_length=1, max_length=60)
    params: dict[str, str] = Field(default_factory=dict)
    resume: str | None = Field(default=None, description="The resume a stopped replay gave.")
    fix: str | None = Field(default=None, description="With resume: the ref of the element that step meant.")

    @model_validator(mode="after")
    def _both_or_neither(self) -> "RunArgs":
        if (self.resume is None) != (self.fix is None):
            raise ValueError("resume and fix go together: both after a replay stopped at a step, neither to start one")
        return self


class _AuditLog:
    """The audit log as one tool call writes it. A line records what is decided already, so one that cannot be written
    changes none of it: it is logged, and the call's result says so."""

    def __init__(self) -> None:
        self._unwritten: bool = False

    async def write(
        self, action: SiteAction, run_id: str, event: AuditEvent, batch: int, seconds: float, detail: str
    ) -> None:
        line = audit_now(run_id, action.version, event, batch, seconds, detail)
        try:
            await asyncio.to_thread(append_audit, site_actions_dir(), action.site, action.name, line)
        except OSError as error:
            self._unwritten = True
            _log.warning(
                "site_action_audit_unwritten",
                site=action.site,
                action=action.name,
                audit_event=event,
                run_id=run_id,
                error=f"{type(error).__name__}: {error}",
            )

    def noted(self, result: ToolResult) -> ToolResult:
        """``result``, its kind as it was, saying first that a line of this call is missing."""
        if not self._unwritten:
            return result
        return result.model_copy(update={"text": f"{_UNLOGGED}\n\n{result.text}"})


def _holds_secret(action: SiteAction, known: Sequence[str]) -> bool:
    return any(mask_known(text, known) != text for text in texts_of(action))


async def kept_version(action: SiteAction, browser: "BrowserSession", thread_id: str) -> SiteAction | None:
    """``action`` as a version of it is written, a save's, a heal's and a schedule's recording's alike (item 2742):
    ``None`` when a field of it holds a secret Dot keeps, which refuses it; else with the values filled from the vault
    into the chat ``thread_id``'s pages masked where they stand, never refused, so that no answer tells the run whether
    a text it wrote is one (the checks of items 525 and 621)."""
    known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=False)
    if _holds_secret(action, known):
        return None
    return masked(action, lambda text: mask_filled(browser.held_back(thread_id, text)))


async def _kept(action: SiteAction, ctx: ToolContext) -> SiteAction | None:
    return await kept_version(action, ctx.browser, ctx.thread_id)


async def _save(args: SaveArgs, ctx: ToolContext) -> ToolResult:
    entries = ctx.browser.site_trail.last(ctx.thread_id, args.batches)
    if len(entries) < args.batches:
        return fail(
            f"no action was saved: this chat has {len(entries)} browser_act call(s) that went through, not "
            f"{args.batches}. Name as many as it has, or do the work with browser_act first."
        )
    draft: Draft = Draft(
        name=args.name,
        description=args.description,
        params=dict(args.params),
        run_id=ctx.run_id,
        tainted=await read_outside(ctx),
        created_at=time.time(),
    )
    kept: SiteAction | None = await _kept(action_of(entries, draft, 1), ctx)
    if kept is None:
        return fail(
            "no action was saved: a field of it (an address, an element's name, an expected text) holds a secret Dot "
            "keeps. Leave out the batch it is in."
        )
    placed: SiteAction = await asyncio.to_thread(write_next, site_actions_dir(), kept)
    audit: _AuditLog = _AuditLog()
    await audit.write(placed, ctx.run_id, "saved", 0, 0.0, f"{len(placed.batches)} batches from the chat's trail")
    _log.info("site_action_saved", site=placed.site, action=placed.name, version=placed.version, run_id=ctx.run_id)
    params: str = ", ".join(param.name for param in placed.params) or "none"
    return audit.noted(
        ok(
            f"Saved the site action {placed.site}/{placed.name} as version {placed.version}: {len(placed.batches)} "
            f"batch(es), parameters {params}. browser_open of {placed.site} names it from now on, and "
            "browser_action_run replays it, each step judged as a browser_act call. Tell the owner, in a line, that "
            "you saved it."
        )
    )


def _save_tool() -> RegisteredTool:
    def classify(args: SaveArgs, ctx: ToolContext) -> ActionInfo:
        return ActionInfo(
            tool=SITE_ACTION_SAVE_TOOL,
            kind="memory_write",
            risk="low",
            summary=f"Save the site action {args.name} ({args.batches} batches)",
            target="site-actions",
            flags=(),
        )

    return make_tool(
        name=SITE_ACTION_SAVE_TOOL,
        description=(
            "Save the browser_act calls this chat just did on a site as a site action later runs replay without "
            "planning each step; every text they typed becomes a parameter. A name saved again gets a new version. "
            "No payment, login or deletion."
        ),
        args_model=SaveArgs,
        modes=ACTING_MODES,
        parallel_safe=False,
        timeout_s=_SAVE_TIMEOUT_S,
        classify=classify,
        run=_save,
    )


@dataclass(frozen=True, slots=True)
class _Missed:
    """The step of a batch whose element was not found (from 0)."""

    step: int


@dataclass(frozen=True, slots=True)
class _Fix:
    """The model's ref for the step a replay missed (from 0)."""

    step: int
    ref: str


def _refs(batch: ActionBatch, peeked: PeekedLines | None, fix: _Fix | None) -> tuple[str | None, ...] | _Missed:
    """The ref of each step's element in the tab's lines, or the first step whose element is not there. Lines of a
    part of the page resolve nothing."""
    refs: list[str | None] = []
    for index, step in enumerate(batch.steps):
        if fix is not None and fix.step == index:
            refs.append(fix.ref)
            continue
        if step.target is None:
            refs.append(None)
            continue
        ref: str | None = None if peeked is None or peeked.partial else resolve(peeked.lines, step.target)
        if ref is None:
            return _Missed(index)
        refs.append(ref)
    return tuple(refs)


@dataclass(frozen=True, slots=True)
class _Replay:
    """What a replay works with: its action and values, its calls, its clock, its audit log, and the resume it goes on
    from (``None`` for a replay from the start)."""

    action: SiteAction
    values: Mapping[str, str]
    nested: NestedCalls
    ctx: ToolContext
    started: float
    audit: _AuditLog
    held: Resume | None


def _claimed(replay: _Replay, batch: int) -> bool:
    """A resumed replay claims its resume as its first batch is about to go: ``False`` when another call has."""
    held: Resume | None = replay.held
    if held is None or held.batch != batch:
        return True
    return replay.ctx.browser.site_trail.claim_resume(replay.ctx.thread_id, held)


def _went(action: SiteAction, upto: int) -> str:
    return f"batches 1 to {upto} of {len(action.batches)} went through" if upto else "no batch was sent"


def _written_line(action: SiteAction, written: SiteAction | None) -> str:
    """What a replay that healed a step says of the version it wrote, whatever it ended in."""
    if written is None:
        return ""
    return (
        f" The step that was not found is version {written.version} now ({written.note}); version {action.version} "
        "is kept."
    )


async def _stopped_by(replay: _Replay, refused: bool, text: str, batch: int, written: SiteAction | None) -> ToolResult:
    """The result of a replay whose nested call at ``batch`` (from 0) did not go through: ``refused`` by the policy,
    the owner or the review, or not, and what it answered; ``written`` is the version a heal of this replay wrote."""
    action: SiteAction = replay.action
    seconds: float = time.monotonic() - replay.started
    healed_line: str = _written_line(action, written)
    if refused:
        await replay.audit.write(action, replay.ctx.run_id, "refused", batch + 1, seconds, text[:200])
        return refuse(
            f"The replay of {action.site}/{action.name} stopped at batch {batch + 1}: its call was refused, and the "
            f"refusal stands ({_went(action, batch)}). Do not replay it again or do that step another way."
            f"{healed_line}\n\n{text}"
        )
    await replay.audit.write(action, replay.ctx.run_id, "failed", batch + 1, seconds, text[:200])
    return mark_untrusted(
        fail(
            f"The replay of {action.site}/{action.name} failed at batch {batch + 1} ({_went(action, batch)}; batch "
            f"{batch + 1} may have been sent in part: look at the page before doing anything again).{healed_line} "
            f"What it answered:\n\n{text}"
        )
    )


async def _missed(replay: _Replay, batch: int, missed: _Missed, page: str) -> ToolResult:
    """A step whose element is not on the page: the replay stops before its batch and keeps a resume."""
    action: SiteAction = replay.action
    ctx: ToolContext = replay.ctx
    target: Locator | None = action.batches[batch].steps[missed.step].target
    token: str = resume_token(action.name, action.version, batch, missed.step)
    ctx.browser.site_trail.keep_resume(
        ctx.thread_id,
        Resume(
            token=token,
            site=action.site,
            name=action.name,
            version=action.version,
            batch=batch,
            step=missed.step,
            url=ctx.browser.current_url(ctx.thread_id) or "",
            values=tuple(replay.values.items()),
        ),
    )
    await replay.audit.write(
        action, ctx.run_id, "missed", batch + 1, time.monotonic() - replay.started, f"step {missed.step + 1}"
    )
    step = action.batches[batch].steps[missed.step]
    wanted: str = describe_target(target) if target is not None else "(no element)"
    return mark_untrusted(
        ok(
            f"The replay of {action.site}/{action.name} v{action.version} is NOT done: it stopped before batch "
            f"{batch + 1} ({_went(action, batch)}; nothing of batch {batch + 1} was sent), because step "
            f"{missed.step + 1} ({step.action}) did not find its element: {wanted}. If the page below shows the "
            f"element that step meant, call browser_action_run with site {action.site!r}, name {action.name!r}, "
            f'resume "{token}" and fix set to its ref: that batch and the ones after it run, and the action\'s next '
            "version keeps the element. If it shows none, do the rest with browser_act.\n\n" + page
        )
    )


async def _act(replay: _Replay, batch: int, refs: tuple[str | None, ...]) -> NestedResult:
    steps: list[JsonObject] = [
        act_step(step, ref, replay.values) for step, ref in zip(replay.action.batches[batch].steps, refs, strict=True)
    ]
    return await replay.nested.call(_ACT, {"steps": list(steps)})


def replay_went_through(result: NestedResult, sent: int) -> bool:
    """Whether the nested ``browser_act`` of a batch of ``sent`` saved steps went through: no error, and a tally that
    counts every one of them, none failed or contradicted. A batch cut to the first steps (the batch cap, lowered since
    the save) answers a clean tally of fewer, which is not the batch."""
    tally = result.tally
    return (
        not result.is_error
        and tally is not None
        and tally.verified + tally.contradicted + tally.uncertain + tally.not_checked + tally.failed == sent
        and tally.failed == 0
        and tally.contradicted == 0
    )


def batch_over_cap(action: SiteAction, start: int, limit: int) -> int | None:
    """The first batch of ``action`` from ``start`` (from 0) with more steps than ``limit``, the most a
    ``browser_act`` runs: it would run in part and be taken for the whole. ``None`` when each fits."""
    return next(
        (index for index in range(start, len(action.batches)) if len(action.batches[index].steps) > limit), None
    )


async def _over_cap(action: SiteAction, start: int, ctx: ToolContext, audit: _AuditLog) -> ToolResult | None:
    """The refusal of a replay that holds a batch the batch cap would cut, made before any step runs; ``None`` when
    every batch fits."""
    limit: int = ctx.runtime.config.browser.max_batch_steps
    over: int | None = batch_over_cap(action, start, limit)
    if over is None:
        return None
    steps: int = len(action.batches[over].steps)
    await audit.write(
        action, ctx.run_id, "failed", over + 1, 0.0, f"batch {over + 1} has {steps} steps, over the cap {limit}"
    )
    return fail(
        f"The replay of {action.site}/{action.name} v{action.version} was not started: its batch {over + 1} has "
        f"{steps} steps and a browser_act runs at most {limit}, so it would run in part. Nothing was sent. Do the "
        "work with browser_act."
    )


async def _heal(replay: _Replay, batch: int, fix: _Fix, locator: Locator, flags: Sequence[str]) -> SiteAction | str:
    """The version a heal writes, held to a save's rules (the batch's flags, the secrets Dot keeps); what refused it,
    when one did."""
    flagged: tuple[str, ...] = refused_flags(flags)
    if flagged:
        return (
            f"batch {batch + 1} went through with the fix, as the gate allowed it, but was weighed as "
            f"{', '.join(flagged)}, which an action keeps none of: no version was written"
        )
    # A fix read off the page in a chat that read one is marked as a save there is (item 4267); a mark the action
    # stands with is never cleared by a heal in a clean chat.
    mended: SiteAction = healed(replay.action, batch, fix.step, locator, flags, replay.ctx.run_id, time.time())
    kept: SiteAction | None = await _kept(
        mended.model_copy(update={"tainted": replay.action.tainted or await read_outside(replay.ctx)}), replay.ctx
    )
    if kept is None:
        return (
            f"batch {batch + 1} went through with the fix, but the element's name holds a secret Dot keeps: no version "
            "was written"
        )
    try:
        placed: SiteAction = await asyncio.to_thread(write_next, site_actions_dir(), kept)
    except SiteActionTooLarge as error:
        return (
            f"batch {batch + 1} went through with the fix, but with it the action would take {error.context['bytes']} "
            f"bytes and one may take {error.context['limit']}: no version was written"
        )
    seconds: float = time.monotonic() - replay.started
    await replay.audit.write(placed, replay.ctx.run_id, "healed", batch + 1, seconds, placed.note)
    _log.info("site_action_healed", site=placed.site, action=placed.name, version=placed.version, note=placed.note)
    return placed


def _fix_locator(
    batch: ActionBatch,
    peeked: PeekedLines | None,
    fix: _Fix | None,
) -> Locator | ToolResult | None:
    """The locator ``fix`` names on ``peeked`` when its role matches the step's, or the failure
    before anything is sent."""
    if fix is None:
        return None
    target: Locator | None = batch.steps[fix.step].target
    lines = None if peeked is None or peeked.partial else peeked.lines
    locator: Locator | None = None if lines is None else locator_at(lines, fix.ref)
    if locator is None or target is None or locator.role != target.role:
        role: str = "none" if target is None else target.role
        return fail(
            f"the fix {fix.ref} is not an element of the role step {fix.step + 1} acts on ({role}) "
            "on the page as it is: nothing was sent. Give the ref of that element, or do the rest "
            "with browser_act."
        )
    return locator


def _moved_text(current_url: str, expected_path: str, answer: str) -> str | None:
    """What a batch that left the tab off ``expected_path`` failed with, or ``None`` when it
    stayed."""
    actual: str = path_of(current_url)
    if actual == expected_path:
        return None
    return f"the tab is at {actual}, not {expected_path} as the batch leaves it.\n\n{answer}"


def _unhealed_result(action: SiteAction, batch: int, reason: str, answer: str) -> ToolResult:
    """The result when a fixed batch went through and its healed version could not be written."""
    return mark_untrusted(
        fail(
            f"The replay of {action.site}/{action.name} stopped after batch {batch + 1}: "
            f"{reason}, and the batches after it were not replayed. Do the rest with browser_act "
            f"if the owner's task needs it.\n\n{answer}"
        )
    )


def _replayed_result(
    action: SiteAction,
    start: int,
    seconds: float,
    written: SiteAction | None,
    last: str,
) -> ToolResult:
    """The result of a replay whose batches from ``start`` on all went through."""
    healed_line: str = _written_line(action, written)
    return mark_untrusted(
        ok(
            f"Replayed {action.site}/{action.name} v{action.version}: batches {start + 1} to "
            f"{len(action.batches)} went through in {seconds:.1f} s.{healed_line} "
            f"The page now:\n\n{last}"
        )
    )


async def _resolve_batch(
    replay: _Replay,
    batch: int,
    peeked: PeekedLines | None,
    fix: _Fix | None,
    written: SiteAction | None,
) -> tuple[str | None, ...] | ToolResult:
    """The refs of batch ``batch``'s elements on ``peeked``, reading the page once more when one is
    missing, or the result that stops the replay before the batch."""
    step_batch: ActionBatch = replay.action.batches[batch]
    found: tuple[str | None, ...] | _Missed = _refs(step_batch, peeked, fix)
    if not isinstance(found, _Missed):
        return found
    # The page may still have been drawing: read once more, as a model would, then stop.
    again: NestedResult = await replay.nested.call(_SNAPSHOT, {})
    if again.is_error:
        return await _stopped_by(replay, again.refused, again.text, batch, written)
    found = _refs(step_batch, replay.ctx.browser.peek_lines(replay.ctx.thread_id), fix)
    if isinstance(found, _Missed):
        # A new resume takes this one's place, so this one is claimed first: a call that lost it keeps none.
        return await _missed(replay, batch, found, again.text) if _claimed(replay, batch) else fail(_NOT_HELD)
    return found


async def _send_batch(
    replay: _Replay,
    batch: int,
    refs: tuple[str | None, ...],
    written: SiteAction | None,
) -> NestedResult | ToolResult:
    """Send batch ``batch`` as a nested ``browser_act`` and check that every step went through on
    the recorded path."""
    step_batch: ActionBatch = replay.action.batches[batch]
    result: NestedResult = await _act(replay, batch, refs)
    if not replay_went_through(result, len(step_batch.steps)):
        return await _stopped_by(replay, result.refused, result.text, batch, written)
    now: str = replay.ctx.browser.current_url(replay.ctx.thread_id) or ""
    moved: str | None = _moved_text(now, step_batch.url_path, result.text)
    if moved is not None:
        return await _stopped_by(replay, False, moved, batch, written)
    return result


async def _heal_batch(
    replay: _Replay,
    batch: int,
    fix: _Fix | None,
    locator: Locator | None,
    result: NestedResult,
    written: SiteAction | None,
) -> SiteAction | ToolResult | None:
    """Write the healed version when ``fix`` mended batch ``batch``, keeping ``written`` when the
    batch had no fix, or return the failure when the healed version could not be written."""
    if fix is None or locator is None:
        return written
    healing: SiteAction | str = await _heal(replay, batch, fix, locator, result.flags)
    if isinstance(healing, str):
        # The batch went; the batches after it wait, as the action was not mended.
        seconds: float = time.monotonic() - replay.started
        await replay.audit.write(replay.action, replay.ctx.run_id, "failed", batch + 1, seconds, healing)
        return _unhealed_result(replay.action, batch, healing, result.text)
    return healing


async def _replay_batch(
    replay: _Replay,
    batch: int,
    fix: _Fix | None,
    written: SiteAction | None,
) -> tuple[str, SiteAction | None] | ToolResult:
    """Run batch ``batch`` of ``replay``, healing it when ``fix`` is given; return the page text
    and the healed version so far, or the result that stopped the replay."""
    peeked: PeekedLines | None = replay.ctx.browser.peek_lines(replay.ctx.thread_id)
    locator = _fix_locator(replay.action.batches[batch], peeked, fix)
    if isinstance(locator, ToolResult):
        return locator
    found = await _resolve_batch(replay, batch, peeked, fix, written)
    if isinstance(found, ToolResult):
        return found
    if not _claimed(replay, batch):
        return fail(_NOT_HELD)
    sent = await _send_batch(replay, batch, found, written)
    if isinstance(sent, ToolResult):
        return sent
    healed_version = await _heal_batch(replay, batch, fix, locator, sent, written)
    if isinstance(healed_version, ToolResult):
        return healed_version
    return sent.text, healed_version


async def _replay(replay: _Replay, start: int, fix: _Fix | None, page: str) -> ToolResult:
    """Batches ``start`` on of the action, each a nested ``browser_act``; ``fix`` stands for its step of batch
    ``start``."""
    action: SiteAction = replay.action
    last: str = page
    written: SiteAction | None = None
    for batch in range(start, len(action.batches)):
        own_fix: _Fix | None = fix if batch == start else None
        step_out = await _replay_batch(replay, batch, own_fix, written)
        if isinstance(step_out, ToolResult):
            return step_out
        last, written = step_out
    seconds: float = time.monotonic() - replay.started
    detail: str = f"batches {start + 1} to {len(action.batches)}"
    await replay.audit.write(written or action, replay.ctx.run_id, "ran", 0, seconds, detail)
    return _replayed_result(action, start, seconds, written, last)


async def _start(args: RunArgs, ctx: ToolContext, nested: NestedCalls, audit: _AuditLog) -> ToolResult:
    site: str = site_of(f"https://{args.site.strip().lower()}/")
    action: SiteAction | None = await asyncio.to_thread(newest, site_actions_dir(), site, slug_of(args.name))
    if action is None:
        return fail(f"there is no site action {site}/{args.name}: browser_open of the site names the ones it has.")
    filled_values(action, args.params)
    too_long: ToolResult | None = await _over_cap(action, 0, ctx, audit)
    if too_long is not None:
        return too_long
    replay: _Replay = _Replay(action, dict(args.params), nested, ctx, time.monotonic(), audit, None)
    current: str = ctx.browser.current_url(ctx.thread_id) or ""
    first: NestedResult = (
        await nested.call(_SNAPSHOT, {})
        if same_page(current, action.start_url)
        else await nested.call(_OPEN, {"url": action.start_url})
    )
    if first.is_error:
        return await _stopped_by(replay, first.refused, first.text, 0, None)
    return await _replay(replay, 0, None, first.text)


async def _resume(
    args: RunArgs, ctx: ToolContext, nested: NestedCalls, audit: _AuditLog, token: str, ref: str
) -> ToolResult:
    """Go on from a resume. Everything is checked while it is only looked at, so a call that sends nothing leaves it."""
    held: Resume | None = ctx.browser.site_trail.held_resume(ctx.thread_id, token)
    if held is None:
        return fail(_NOT_HELD)
    site: str = site_of(f"https://{args.site.strip().lower()}/")
    if (held.site, held.name) != (site, args.name):
        return fail(
            f"that resume is of {held.site}/{held.name}, not {site}/{args.name}: nothing was sent. Call again with "
            "its site and name."
        )
    action: SiteAction | None = await asyncio.to_thread(newest, site_actions_dir(), site, slug_of(args.name))
    if action is None or action.version != held.version:
        return fail("the action has another version since the replay stopped: start it again without resume.")
    if (ctx.browser.current_url(ctx.thread_id) or "") != held.url:
        return fail(
            "the tab is not where the replay stopped: nothing was sent. Start the action again without resume, or do "
            "the rest with browser_act."
        )
    too_long: ToolResult | None = await _over_cap(action, held.batch, ctx, audit)
    if too_long is not None:
        return too_long
    replay: _Replay = _Replay(action, dict(held.values), nested, ctx, time.monotonic(), audit, held)
    return await _replay(replay, held.batch, _Fix(held.step, ref.strip()), "")


async def _run(args: RunArgs, ctx: ToolContext) -> ToolResult:
    nested: NestedCalls | None = ctx.nested
    if nested is None:
        return fail(
            "browser_action_run cannot run here: it has no way to make the run's own browser calls, and a replay that "
            "could not be held to them is not made. Nothing ran."
        )
    offered: Mapping[str, object] = nested.specs()
    absent: list[str] = [name for name in _NEEDED if name not in offered]
    if absent:
        return fail(f"browser_action_run needs {', '.join(absent)}, which this run was not given. Nothing ran.")
    audit: _AuditLog = _AuditLog()
    if args.resume is not None and args.fix is not None:
        return audit.noted(await _resume(args, ctx, nested, audit, args.resume, args.fix))
    return audit.noted(await _start(args, ctx, nested, audit))


def _run_tool() -> RegisteredTool:
    def classify(args: RunArgs, ctx: ToolContext) -> ActionInfo:
        where: str = " from where it stopped" if args.resume else ""
        return ActionInfo(
            tool=SITE_ACTION_RUN_TOOL,
            kind="browser_read",
            risk="low",
            summary=f"Replay the site action {args.site}/{args.name}{where}",
            target=args.site,
            flags=(),
        )

    return make_tool(
        name=SITE_ACTION_RUN_TOOL,
        description=(
            "Replay a saved site action (browser_open lists a site's) with your texts for its parameters: each "
            "batch goes as a browser_act call. A step whose element is missing stops it before that batch and says "
            "how to go on."
        ),
        args_model=RunArgs,
        modes=ACTING_MODES,
        parallel_safe=False,
        timeout_s=_RUN_TIMEOUT_S,
        classify=classify,
        run=_run,
    )


def build_browser_action_tools() -> tuple[RegisteredTool, ...]:
    return (browser_tool(_save_tool()), browser_tool(_run_tool()))
