"""One pass of the pull request reviewer over the open pull requests (item 2428).

For each open pull request, in turn:

- a draft, and one whose head was reviewed already, are skipped; for the latter the status is written when a cut pass
  left it unwritten, and a blocking finding whose thread was resolved with a reason can turn it to ``success``;
- a new head whose whole diff is the last round's (a push that only brings the base in) is no round: the last verdict
  is written on it;
- once the round cap is reached, each new head gets ``failure``, "needs human", without a review;
- any other new head is a round (:mod:`.rounds`): the status is ``pending`` while a fresh session reviews it in a clean
  worktree (:mod:`.session`); Dot posts what it found as one review with inline comments, keeps it at once, posts each
  finding on a file of the diff but off its lines as a comment on the file as a whole, marks the earlier findings it
  found fixed, and writes ``success`` or ``failure`` (:mod:`.findings`).

A status is written on a commit, and GitHub shows it on every pull request with that head: ``success`` is never written
on a head another pull request holds at ``failure``. A round that fails (the session, ``gh``, ``git``, an answer that
does not read) writes ``error`` with why and is tried again at the next pass, ``max_failed_tries`` times on one head;
then it waits for a new commit. The state is saved after each step that wrote to GitHub, so a pass cut short posts
nothing twice.
"""

import asyncio
import hashlib
import shutil
import tempfile
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Literal

from dotagent.core.errors import DotError, RepairError
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.pr_review.brief import (
    CHECKS_FILE,
    CHECKS_IN_THE_GUIDE,
    CHECKS_PATH,
    DESCRIPTION_FILE,
    DIFF_FILE,
    GUIDE_FILE,
    brief,
)
from dotagent.pr_review.diffs import anchor_of, commentable_lines
from dotagent.pr_review.findings import (
    answer_key,
    answer_of,
    answered_keys,
    mark_fixed,
    needs_human,
    open_blocking,
    to_post,
    verdict,
)
from dotagent.pr_review.github import GitHub, InlineComment, PostedComment, PrWords, comment_body
from dotagent.pr_review.model import (
    Anchor,
    Finding,
    OpenPr,
    PostedFinding,
    PrRecord,
    ReviewState,
    RoundPlan,
    SessionAnswer,
    Verdict,
)
from dotagent.pr_review.rounds import plan_round
from dotagent.pr_review.session import Reviewer
from dotagent.pr_review.state import load_state, new_record, save_state, with_record

log = get_logger(__name__)

_ERROR_CHARS: int = 120

type Keep = Callable[[PrRecord], Awaitable[None]]
type HeadStep = Literal["ignore", "settle", "already_stopped", "new_head"]
type PassOutcome = Literal["reviewed", "stopped", "failed"] | None


class PassSettings(FrozenModel):
    """How the reviewer rounds go (``[pr_review]``)."""

    full_rounds: int
    max_rounds: int
    max_failed_tries: int


class PassReport(FrozenModel):
    """What one pass did: the pull requests it reviewed, stopped for a human, and failed on, by number."""

    reviewed: tuple[int, ...]
    stopped: tuple[int, ...]
    failed: tuple[int, ...]


class BaseDiff(FrozenModel):
    """A head's whole change: where it left its base, the diff from there, and the diff's SHA-256."""

    start: str
    diff: str
    digest: str


class Guarded(FrozenModel):
    """The status to write, and the pull request whose failure held it there (``None``: its own verdict)."""

    verdict: Verdict
    held_by: int | None


def held_elsewhere(state: ReviewState, open_numbers: frozenset[int], number: int, head: str) -> PrRecord | None:
    """Another open pull request whose own verdict holds ``head`` at ``failure``, or ``None``: a closed one holds
    nothing, nor one held at failure by the guard alone."""
    return next(
        (
            record
            for record in state.records.values()
            if record.number != number
            and record.number in open_numbers
            and record.reviewed_head == head
            and record.status == "failure"
            and record.held_by is None
        ),
        None,
    )


def guarded(state: ReviewState, open_numbers: frozenset[int], number: int, head: str, wanted: Verdict) -> Guarded:
    """``wanted``, unless it is ``success`` on a head another open pull request holds at ``failure``: the status is the
    commit's, so it would clear that pull request's too."""
    other: PrRecord | None = held_elsewhere(state, open_numbers, number, head)
    if wanted.state != "success" or other is None:
        return Guarded(verdict=wanted, held_by=None)
    return Guarded(
        verdict=Verdict(state="failure", description=f"Pull request #{other.number} holds this commit at failure"),
        held_by=other.number,
    )


async def _write_brief(folder: Path, words: PrWords, diff: str, guide: str, checks: str) -> None:
    try:
        await asyncio.to_thread(folder.mkdir)
        await asyncio.to_thread((folder / GUIDE_FILE).write_text, guide, "utf-8")
        await asyncio.to_thread((folder / CHECKS_FILE).write_text, checks, "utf-8")
        await asyncio.to_thread((folder / DESCRIPTION_FILE).write_text, f"# {words.title}\n\n{words.body}\n", "utf-8")
        await asyncio.to_thread((folder / DIFF_FILE).write_text, diff, "utf-8")
    except OSError as error:
        raise RepairError(
            "the review's brief could not be written", {"folder": str(folder), "error": str(error)}
        ) from error


def _review_text(answer: SessionAnswer, plan: RoundPlan, head: str, in_text: Sequence[Finding], fixed: int) -> str:
    """The review's own words: the session's summary, the round, the findings on files outside the diff, each with the
    key that answers it, and how many earlier findings this head fixed."""
    scope: str = "the whole change" if plan.scope == "full" else f"the change since {plan.since}"
    lines: list[str] = [answer.summary, "", f"Round {plan.round}, {scope}."]
    if fixed:
        lines.append(f"Found fixed since the last round: {fixed}.")
    if in_text:
        lines.extend(
            [
                "",
                "On files outside the diff, where GitHub takes no comment (to answer one, comment in the conversation "
                "with its key and why):",
            ]
        )
        lines.extend(
            f"- `{answer_key(head, item)}` `{item.path}:{item.line}` **{item.tag}**: {item.title}. {item.body}"
            for item in in_text
        )
    return "\n".join(lines)


async def _fixed_claims(
    github: GitHub, head: str, earlier: Sequence[PostedFinding], claimed: Sequence[int]
) -> tuple[int, ...]:
    """The indexes of ``claimed`` the code bears out: a finding counts as fixed only when its file changed since the
    head it was found on (a head that is gone cannot bear anything out)."""
    changed: dict[str, frozenset[str]] = {}
    kept: list[int] = []
    for index in claimed:
        if not 0 <= index < len(earlier):
            continue
        found: PostedFinding = earlier[index]
        if found.head not in changed:
            changed[found.head] = (
                await github.changed_files(found.head, head) if await github.is_commit(found.head) else frozenset()
            )
        if found.finding.path in changed[found.head]:
            kept.append(index)
    return tuple(kept)


async def base_diff(github: GitHub, number: int, base: str, head: str) -> BaseDiff:
    """Fetch pull request ``number``'s head and its base, and give its whole change."""
    await github.fetch_head(number)
    await github.fetch_base(base)
    start: str = await github.merge_base(base, head)
    diff: str = await github.diff(start, head)
    return BaseDiff(start=start, diff=diff, digest=hashlib.sha256(diff.encode("utf-8")).hexdigest())


async def _round(
    github: GitHub,
    reviewer: Reviewer,
    slug: str,
    pr: OpenPr,
    record: PrRecord,
    plan: RoundPlan,
    words: PrWords,
    whole: BaseDiff,
    scratch: Path,
    keep: Keep,
) -> PrRecord:
    """Review ``pr``'s head as ``plan`` says and post what was found, kept at once by ``keep``; the record after it,
    whose status the caller writes. ``whole`` is :func:`base_diff`'s, which fetched the base: the review guide and the
    checks made from reviews are read from that ``origin/<base>``."""
    since_gone: bool = plan.since is not None and not await github.is_commit(plan.since)
    scope: RoundPlan = plan.model_copy(update={"scope": "full", "since": None}) if since_gone else plan
    diff: str = whole.diff if scope.since is None else await github.diff(scope.since, pr.head)
    worktree: Path = scratch / "tree"
    folder: Path = scratch / "brief"
    checks: str = (
        await github.base_file(words.base, CHECKS_PATH)
        if await github.base_holds(words.base, CHECKS_PATH)
        else CHECKS_IN_THE_GUIDE
    )
    await _write_brief(folder, words, diff, await github.base_file(words.base, "REVIEW.md"), checks)
    earlier: tuple[PostedFinding, ...] = open_blocking(record.posted)
    await github.add_worktree(worktree, pr.head)
    try:
        text: str = await reviewer(
            brief(pr.number, words.title, scope, earlier, folder), worktree, folder, scratch / "claude"
        )
    finally:
        await github.remove_worktree(worktree)
    answer: SessionAnswer = answer_of(text)
    kept: tuple[PostedFinding, ...] = mark_fixed(
        record.posted, earlier, await _fixed_claims(github, pr.head, earlier, answer.fixed)
    )
    new: tuple[Finding, ...] = to_post(answer.findings, record.posted)
    lines: dict[str, frozenset[int]] = commentable_lines(whole.diff)
    files: frozenset[str] = await github.changed_files(whole.start, pr.head) if new else frozenset()
    anchored: list[tuple[Finding, Anchor]] = [(item, anchor_of(item, lines, files)) for item in new]
    inline: list[InlineComment] = [
        InlineComment(finding=item, body=comment_body(item)) for item, anchor in anchored if anchor == "line"
    ]
    in_text: list[Finding] = [item for item, anchor in anchored if anchor == "review"]
    fixed: int = sum(1 for before, after in zip(record.posted, kept, strict=True) if after.fixed and not before.fixed)
    current: PrRecord = record.model_copy(
        update={
            "posted": (
                *kept,
                *(
                    PostedFinding(finding=item, head=pr.head, anchor=anchor, comment_id=None, fixed=False)
                    for item, anchor in anchored
                ),
            )
        }
    )
    if new or fixed:
        review: int = await github.post_review(
            slug, pr.number, pr.head, _review_text(answer, scope, pr.head, in_text, fixed), inline
        )
        current = current.model_copy(
            update={
                "reviewed_head": pr.head,
                "rounds": scope.round,
                "status": None,
                "diff_digest": whole.digest,
                "unread_review": review,
            }
        )
        # Kept before anything else can fail, so that a retry of this head never posts the review again.
        await keep(current)
        current = await _attach(github, slug, pr, current, keep)
    log.info(
        "pr_review_round",
        number=pr.number,
        round=scope.round,
        scope=scope.scope,
        found=len(answer.findings),
        posted=len(new),
        fixed=fixed,
    )
    return record.model_copy(
        update={
            "reviewed_head": pr.head,
            "rounds": scope.round,
            "heads": (*record.heads, pr.head),
            "posted": current.posted,
            "failed_tries": 0,
            "failed_head": None,
            "status": None,
            "diff_digest": whole.digest,
            "unread_review": None,
        }
    )


async def _read_ids(github: GitHub, slug: str, pr: OpenPr, record: PrRecord) -> PrRecord:
    """The record with the inline comments' ids of a review whose ids are unread filled in."""
    if record.unread_review is None:
        return record
    kept: tuple[PostedComment, ...] = await github.review_comments(slug, pr.number, record.unread_review)
    free: list[PostedComment] = list(kept)
    posted: list[PostedFinding] = []
    for item in record.posted:
        match: PostedComment | None = None
        if item.anchor == "line" and item.comment_id is None and item.head == record.reviewed_head:
            match = next((one for one in free if (one.path, one.line) == (item.finding.path, item.finding.line)), None)
        if match is not None:
            free.remove(match)
        posted.append(item if match is None else item.model_copy(update={"comment_id": match.id}))
    return record.model_copy(update={"posted": tuple(posted), "unread_review": None})


async def _attach(github: GitHub, slug: str, pr: OpenPr, record: PrRecord, keep: Keep) -> PrRecord:
    """The record once its review's comment ids are read and each open finding on a file as a whole is posted on
    ``pr``'s head, each kept as soon as it is posted: a pass cut in between leaves the rest to the next."""
    record = await _read_ids(github, slug, pr, record)
    for index, item in enumerate(record.posted):
        if item.anchor != "file" or item.comment_id is not None or item.fixed:
            continue
        comment: int = await github.post_file_comment(
            slug, pr.number, pr.head, item.finding.path, comment_body(item.finding)
        )
        done: PostedFinding = item.model_copy(update={"comment_id": comment})
        record = record.model_copy(update={"posted": (*record.posted[:index], done, *record.posted[index + 1 :])})
        await keep(record)
    return record


async def _answered(github: GitHub, slug: str, number: int, posted: Sequence[PostedFinding]) -> frozenset[str]:
    """The keys of the open blocking findings in the review's text that the conversation answers (none is read when
    there is no such finding)."""
    keys: list[str] = [answer_key(item.head, item.finding) for item in open_blocking(posted) if item.anchor == "review"]
    return answered_keys(keys, await github.conversation(slug, number)) if keys else frozenset()


async def _settle(
    github: GitHub,
    slug: str,
    state: ReviewState,
    open_numbers: frozenset[int],
    pr: OpenPr,
    record: PrRecord,
    keep: Keep,
) -> PrRecord:
    """Write the status of a head reviewed already when it is not written yet or may have changed: its blocking
    findings' answers are read again (a thread resolved with a reason, or a key named with one, clears one), and a
    failure another pull request held it at is weighed again."""
    record = await _attach(github, slug, pr, record, keep)
    if record.needs_human:
        wanted: Verdict = needs_human("needs human: the review round cap was reached")
    elif (
        record.status is None
        or record.held_by is not None
        or (record.status == "failure" and open_blocking(record.posted))
    ):
        wanted = verdict(
            record.posted,
            await github.resolved_comments(slug, pr.number),
            await _answered(github, slug, pr.number, record.posted),
        )
    else:
        return record
    status: Guarded = guarded(state, open_numbers, pr.number, pr.head, wanted)
    if status.verdict.state == record.status and status.held_by == record.held_by:
        return record
    if status.verdict.state != record.status:
        await github.set_status(slug, pr.head, status.verdict)
        log.info(
            "pr_review_status", number=pr.number, status=status.verdict.state, description=status.verdict.description
        )
    return record.model_copy(update={"status": status.verdict.state, "held_by": status.held_by})


def head_step(pr: OpenPr, record: PrRecord, plan: RoundPlan, max_failed_tries: int) -> HeadStep:
    """What a pass does with ``pr`` before fetching its diff."""
    if plan.action == "skip":
        return "settle" if record.reviewed_head == pr.head else "ignore"
    if record.needs_human:
        return "already_stopped"
    if record.failed_head == pr.head and record.failed_tries >= max_failed_tries:
        return "ignore"
    return "new_head"


def same_change_record(record: PrRecord, whole: BaseDiff, head: str) -> PrRecord | None:
    """``record`` on ``head`` with its status cleared when ``whole`` matches the last round's diff, else ``None``."""
    if record.reviewed_head is None or whole.digest != record.diff_digest:
        return None
    return record.model_copy(update={"reviewed_head": head, "status": None})


def stopped_record(record: PrRecord, head: str) -> PrRecord:
    """``record`` once ``head`` is marked ``failure`` under ``needs_human``."""
    return record.model_copy(update={"reviewed_head": head, "needs_human": True, "status": "failure"})


def pending_verdict(round_number: int) -> Verdict:
    """The ``pending`` commit status written while round ``round_number`` runs."""
    return Verdict(state="pending", description=f"Reviewing, round {round_number}")


def failed_try(record: PrRecord, current: PrRecord, head: str, message: str) -> tuple[PrRecord, Verdict] | None:
    """The updated record and ``error`` status of a failed try on ``head``, or ``None`` when ``current`` already kept
    the review and only its status remains for the next pass."""
    if current.reviewed_head == head:
        return None
    tries: int = record.failed_tries + 1 if record.failed_head == head else 1
    updated: PrRecord = record.model_copy(update={"failed_tries": tries, "failed_head": head})
    status: Verdict = Verdict(state="error", description=f"Review failed: {message}"[:_ERROR_CHARS])
    return updated, status


def pass_report(outcomes: Sequence[tuple[int, PassOutcome]]) -> PassReport:
    """The :class:`PassReport` built from each pull request's outcome in the pass."""
    return PassReport(
        reviewed=tuple(number for number, outcome in outcomes if outcome == "reviewed"),
        stopped=tuple(number for number, outcome in outcomes if outcome == "stopped"),
        failed=tuple(number for number, outcome in outcomes if outcome == "failed"),
    )


class _StateKeeper:
    """Keeps the pass's live :class:`ReviewState` in step with each write to ``path``."""

    def __init__(self, path: Path, state: ReviewState) -> None:
        self._path: Path = path
        self.state: ReviewState = state

    async def keep(self, record: PrRecord) -> None:
        self.state = with_record(self.state, record)
        await asyncio.to_thread(save_state, self._path, self.state)


async def _settle_skipped(
    github: GitHub, slug: str, keeper: _StateKeeper, open_numbers: frozenset[int], pr: OpenPr, record: PrRecord
) -> None:
    try:
        settled: PrRecord = await _settle(github, slug, keeper.state, open_numbers, pr, record, keeper.keep)
    except DotError as error:
        log.error("pr_review_status_failed", number=pr.number, error=error.message, context=error.context)
        return
    if settled != record:
        await keeper.keep(settled)


async def _write_already_stopped(
    github: GitHub, slug: str, keeper: _StateKeeper, pr: OpenPr, record: PrRecord, reason: str
) -> None:
    try:
        await github.set_status(slug, pr.head, needs_human(reason))
    except DotError as error:
        log.error("pr_review_status_failed", number=pr.number, error=error.message, context=error.context)
        return
    await keeper.keep(stopped_record(record, pr.head))


async def _review_head(
    github: GitHub,
    reviewer: Reviewer,
    slug: str,
    keeper: _StateKeeper,
    open_numbers: frozenset[int],
    pr: OpenPr,
    record: PrRecord,
    plan: RoundPlan,
    scratch: Path,
) -> PassOutcome:
    words: PrWords = await github.words(pr.number)
    whole: BaseDiff = await base_diff(github, pr.number, words.base, pr.head)
    carried: PrRecord | None = same_change_record(record, whole, pr.head)
    if carried is not None:
        # The change is the one the last round read: no round; its verdict holds on the new head.
        await keeper.keep(await _settle(github, slug, keeper.state, open_numbers, pr, carried, keeper.keep))
        log.info("pr_review_same_change", number=pr.number, head=pr.head)
        return None
    if plan.action == "needs_human":
        await github.set_status(slug, pr.head, needs_human(plan.reason))
        await keeper.keep(stopped_record(record, pr.head))
        log.warning("pr_review_needs_human", number=pr.number, rounds=record.rounds)
        return "stopped"
    await github.set_status(slug, pr.head, pending_verdict(plan.round))
    done: PrRecord = await _round(github, reviewer, slug, pr, record, plan, words, whole, scratch, keeper.keep)
    await keeper.keep(done)
    await keeper.keep(await _settle(github, slug, keeper.state, open_numbers, pr, done, keeper.keep))
    return "reviewed"


async def _record_round_failure(
    github: GitHub, slug: str, keeper: _StateKeeper, pr: OpenPr, record: PrRecord, error: DotError
) -> PassOutcome:
    log.error("pr_review_round_failed", number=pr.number, error=error.message, context=error.context)
    current: PrRecord = keeper.state.records.get(pr.number) or record
    failure: tuple[PrRecord, Verdict] | None = failed_try(record, current, pr.head, error.message)
    if failure is None:
        # The review was posted and kept; only its status is left, which the next pass writes.
        return None
    updated, status = failure
    await keeper.keep(updated)
    try:
        await github.set_status(slug, pr.head, status)
    except DotError as status_error:
        log.error(
            "pr_review_status_failed",
            number=pr.number,
            error=status_error.message,
            context=status_error.context,
        )
    return "failed"


async def _run_new_head(
    github: GitHub,
    reviewer: Reviewer,
    slug: str,
    keeper: _StateKeeper,
    open_numbers: frozenset[int],
    pr: OpenPr,
    record: PrRecord,
    plan: RoundPlan,
    scratch_root: Path,
) -> PassOutcome:
    scratch: Path = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix=f"pr-{pr.number}-", dir=scratch_root))
    try:
        return await _review_head(github, reviewer, slug, keeper, open_numbers, pr, record, plan, scratch)
    except DotError as error:
        return await _record_round_failure(github, slug, keeper, pr, record, error)
    finally:
        await asyncio.to_thread(shutil.rmtree, scratch, True)


async def review_pass(
    github: GitHub, reviewer: Reviewer, state_path: Path, scratch_root: Path, settings: PassSettings
) -> PassReport:
    """Review each open pull request that has a new head, as the module says."""
    keeper: _StateKeeper = _StateKeeper(state_path, await asyncio.to_thread(load_state, state_path))
    slug: str = await github.slug()
    prs: tuple[OpenPr, ...] = await github.open_prs()
    open_numbers: frozenset[int] = frozenset(pr.number for pr in prs)
    outcomes: list[tuple[int, PassOutcome]] = []
    for pr in prs:
        known: PrRecord | None = keeper.state.records.get(pr.number)
        record: PrRecord = known or new_record(pr.number)
        plan: RoundPlan = plan_round(pr, known, settings.full_rounds, settings.max_rounds)
        step: HeadStep = head_step(pr, record, plan, settings.max_failed_tries)
        if step == "settle":
            await _settle_skipped(github, slug, keeper, open_numbers, pr, record)
        elif step == "already_stopped":
            await _write_already_stopped(github, slug, keeper, pr, record, plan.reason)
        elif step == "new_head":
            outcome: PassOutcome = await _run_new_head(
                github, reviewer, slug, keeper, open_numbers, pr, record, plan, scratch_root
            )
            outcomes.append((pr.number, outcome))
    return pass_report(outcomes)
