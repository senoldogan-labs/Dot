"""Helpers that work on after the run that started them went on without them (item 1351), and how their reports reach
the chat.

A helper is *detached* when the run that delegated it stopped waiting for it: the owner wrote to the run while it waited
(the wait is released, the helper is not stopped), the waiting call was cut while the run goes on (item 4406), or the
run asked for no wait (``delegate`` with ``wait`` false). The helper keeps working on its own. When it ends, its report
reaches its chat the way the end of a command in the background does (item 229): the run at work in the chat reads it at
its next step as a note of Dot's, and a chat with no run at work gets a run started to read it
(:meth:`RunManager.wake_for_helpers`).

What is kept here is only which helper to tell which chat of. The report itself is the helper's own record in the store,
so a report told after the daemon restarted is the one that was told before it, from the same record. The list lives in
the store's key/value table (:data:`HELPERS_KEY`) until a run the report was handed to has read it, so that a restart
between a helper's end and its reading loses nothing.
"""

import re
import secrets
from collections.abc import Collection, Sequence

from pydantic import JsonValue, TypeAdapter, ValidationError

from dotagent.agent.attachments import UserInput
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.llm.types import Message
from dotagent.store.db import Store
from dotagent.store.models import AgentRecord, EventRecord, RunRecord, TeamRecord
from dotagent.tools.context import DelegateOutcome
from dotagent.tools.delegate import render_outcome
from dotagent.tools.team import LATE_REPLY_OPENING_PATTERN, TEAM_SOURCE, late_reply_opening, render_reply

log = get_logger(__name__)

# The live and stored event on the run that let a helper go on, so that its page says the helper works in the
# background and no longer that the run waits for it.
HELPER_RELEASED_EVENT: str = "helper_released"
# The source of the run started in a chat to tell it that helpers it was not waiting for ended (item 1351): Dot's own
# note, none of the owner's words.
HELPER_SOURCE: str = "helper_report"
# The live and stored event on the run that let a helper go on, when a restart of the daemon cut that helper off and
# the next start resumed it (:meth:`RunManager.tell_helper_reports`): it names the run that goes on. No page draws it
# (item 2717): the chat is told in the report's note that a restart cut the helper and Dot resumed it.
HELPER_RESUMED_EVENT: str = "helper_resumed"
# The key of the store that names the helpers whose report no run has read yet.
HELPERS_KEY: str = "detached_helpers"
# The most helpers one chat lets go on at once: a run that asks for no wait in a loop does not fill the Mac with them.
MOST_DETACHED_PER_CHAT: int = 8
_NONCE_BYTES: int = 8
# The fixed words of the notes that report a helper (:func:`late_report_note`, :func:`cut_report_note`), which
# :func:`report_in` finds them by.
_ENDED_OPENING: str = "[system note] A helper that kept working in the background ended."
_CUT_OPENING: str = "[system note] A helper that kept working in the background did not fail:"
_CUT_LAST_WORDS: str = "what it did so far is in its record below."
_RESUMED_OPENING: str = "A restart of Dot cut this helper off while it worked"
_OPENING: re.Pattern[str] = re.compile(
    rf"{re.escape(_ENDED_OPENING)}|{re.escape(_CUT_OPENING)}|{LATE_REPLY_OPENING_PATTERN}"
)


class DetachedHelper(FrozenModel):
    """A helper run that works on after its parent stopped waiting for it, and the chat its report goes to: ``step``
    is the plan step the parent named for it, which its report does not close. ``resumed_from`` is the helper run a
    restart of the daemon cut off and this one resumes (:meth:`RunManager.tell_helper_reports`), ``None`` for a helper
    that was not cut."""

    helper_run_id: str
    parent_run_id: str
    thread_id: str
    step: int | None
    since: float
    resumed_from: str | None = None


_ADAPTER: TypeAdapter[list[DetachedHelper]] = TypeAdapter(list[DetachedHelper])


def kept_from(raw: str | None) -> list[DetachedHelper]:
    """The helpers :data:`HELPERS_KEY` holds. A value that does not read as that is logged and taken as none: what a
    restart cannot read it does not tell."""
    if raw is None:
        return []
    try:
        return _ADAPTER.validate_json(raw)
    except ValidationError as exc:
        log.error("detached_helpers_unreadable", error=str(exc))
        return []


def _with(raw: str | None, entry: DetachedHelper) -> str:
    kept: list[DetachedHelper] = [one for one in kept_from(raw) if one.helper_run_id != entry.helper_run_id]
    return _ADAPTER.dump_json([*kept, entry]).decode()


def _without(raw: str | None, helper_ids: Collection[str]) -> str:
    return _ADAPTER.dump_json([one for one in kept_from(raw) if one.helper_run_id not in helper_ids]).decode()


async def keep_detached(store: Store, entry: DetachedHelper) -> None:
    """Keep ``entry`` until a run has read its report."""
    await store.kv_update(HELPERS_KEY, lambda raw: _with(raw, entry))


async def forget_detached(store: Store, helper_ids: Collection[str]) -> None:
    """Forget the helpers ``helper_ids``: a run read their report, or their parent's end stopped them."""
    await store.kv_update(HELPERS_KEY, lambda raw: _without(raw, helper_ids))


async def kept_detached(store: Store) -> list[DetachedHelper]:
    """Every helper whose report no run has read, as the store has them."""
    return kept_from(await store.kv_get(HELPERS_KEY))


async def in_group_chat(store: Store, thread_id: str, agent_id: str) -> bool:
    """Whether the chat ``thread_id`` is a group chat (a chat with a team) that the agent ``agent_id`` is a member of
    (item 2912): its late reply is then the member's own message in the chat, not a helper's folded report."""
    team: TeamRecord | None = await store.find_team((await store.get_thread(thread_id)).team_id)
    return team is not None and agent_id in team.agents


def _report_shape(helper_run_id: str) -> re.Pattern[str]:
    """A note that reports the helper ``helper_run_id`` where a note begins: at the start of a message or, in a message
    of several reports, after a blank line. Its header stands right under its opening lines."""
    run: str = re.escape(helper_run_id)
    resumed: str = rf"(?:\n{re.escape(_RESUMED_OPENING)}[^\n]*)?"
    ended: str = rf"{re.escape(_ENDED_OPENING)}[^\n]*{resumed}\nDelegated run {run} "
    replied: str = rf"{LATE_REPLY_OPENING_PATTERN}[^\n]*{resumed}\n[^\n]+ \(run {run}\) ended as "
    # Why the helper was not resumed may run over lines: the header follows the first closing words after the opening.
    last: str = re.escape(_CUT_LAST_WORDS)
    cut: str = rf"{re.escape(_CUT_OPENING)}(?s:(?:(?!{last}).)*){last}\nDelegated run {run} "
    return re.compile(rf"(?:\A|\n\n)(?:{ended}|{replied}|{cut})")


def report_in(messages: Sequence[Message], helper_run_id: str) -> bool:
    """Whether a note of Dot's that reports the helper ``helper_run_id`` stands in ``messages``, a chat's history: a
    run stores such a note there as it reads it. Only a message that begins as a report is read for one, so another
    note that quotes a report is none."""
    shape: re.Pattern[str] = _report_shape(helper_run_id)
    return any(
        message.role == "user" and _OPENING.match(message.content) is not None and shape.search(message.content)
        for message in messages
    )


def unread_reports(
    handed: Sequence[DetachedHelper],
    in_inbox: Collection[str | None],
    messages: Sequence[Message],
    ended_done: bool,
) -> list[DetachedHelper]:
    """Those of ``handed`` that the run they were handed to never read, ``in_inbox`` naming the helpers whose note it
    left in its inbox and ``messages`` being its chat's history. A run that did not end done may also have ended before
    it stored its first message, or left a note its program never took: such a report is in no message."""
    return [
        entry
        for entry in handed
        if entry.helper_run_id in in_inbox or (not ended_done and not report_in(messages, entry.helper_run_id))
    ]


def reports_as_agent(run: RunRecord) -> bool:
    """Whether a detached run's late report is an agent's reply: only a message to an agent (``message_agent``, source
    ``team``) is. A helper an agent's run delegated to carries the agent's id too (item 553) but is an ordinary helper,
    reported with its verification check, never as the agent's own words."""
    return run.agent_id is not None and run.source == TEAM_SOURCE


def still_working_line(names: Sequence[str]) -> str:
    """The line the note of an agent's reply ends with (item 2893), said by Dot from what it holds and not left to the
    lead to count: the agents of the chat still at work, so the lead does not write its message to the owner while
    some are, or that none is."""
    if names:
        return (
            f"Still working in this chat: {', '.join(names)}. Do not write your final message to the owner yet: say "
            "in one line who is back and what is still open, and send an agent that waits on this result what it needs "
            "from it."
        )
    return "No other agent works in this chat now: put the answers together and end with your one message to the owner."


def late_report_note(
    outcome: DelegateOutcome, entry: DetachedHelper, bot: AgentRecord | None, still_working: Sequence[str] | None = None
) -> str:
    """The note of Dot's that tells a run its helper ended: the report as the delegate tool reads it back (fenced as
    third-party content when the helper read some, with its Verification note), and that it came late, so that no plan
    step was marked by it: the run checks the report and marks the step itself. The helper of a message to an agent of
    the team (``bot``, item 2717) is the agent's reply: the note names the agent, as the result of ``message_agent``
    does, and a bot started later in a group chat reads it as that agent's words."""
    nonce: str = secrets.token_hex(_NONCE_BYTES)
    report: str = (
        render_outcome(outcome, nonce, None, None).text if bot is None else render_reply(bot, outcome, nonce).text
    )
    opening: str = _ENDED_OPENING if bot is None else late_reply_opening(bot)
    step: str = (
        ""
        if entry.step is None
        else (
            f"\nIt was started for plan step {entry.step}, which stays as it is: read the report, check it, and mark "
            "the step yourself if it holds."
        )
    )
    resumed: str = (
        ""
        if entry.resumed_from is None
        else (
            f"\n{_RESUMED_OPENING} (run {entry.resumed_from}) and Dot resumed it: "
            "the report is the resumed helper's, which went on from where the first one stopped."
        )
    )
    open_line: str = "" if bot is None or still_working is None else f"\n{still_working_line(still_working)}"
    return (
        f"{opening} Its report reached you as this note, not as the result of a call, so no plan step was marked by "
        f"it.{resumed}\n{report}{step}{open_line}"
    )


def works_on_note(helper_run_id: str, bot: AgentRecord | None, step: int | None) -> UserInput:
    """The note of Dot's that tells a run that the call it waited in was cut while its helper, or the agent ``bot`` it
    messaged, works on (item 4406): the call's own result, a time limit or none at all, reads as a part that failed, and
    the run sent it again."""
    who: str = "The helper" if bot is None else bot.name
    left: str = (
        "" if step is None else f"\nPlan step {step} stays as it is: read the report, then mark the step yourself."
    )
    return UserInput(
        text=(
            f"[system note] The call that waited was cut, not the work: {who} (run {helper_run_id}) was not stopped "
            "and works on. Its report will reach this chat as a note from Dot when it ends: do not send the part again "
            "and do not poll. Go on with what does not need it; if nothing is left, end your turn with a line that "
            f"says so, and a run is started to read the report.{left}"
        ),
        files=(),
        question_id=None,
        vouches=False,
        said="",
        reaction="note",
        of_dot=True,
        works_on=helper_run_id,
    )


def cut_report_note(outcome: DelegateOutcome, entry: DetachedHelper, why_not: str) -> str:
    """The note of Dot's that tells a run its helper was cut off by a restart of the daemon (a crash, a stop or a
    restart) and was not resumed, and why (``why_not``): the helper did not fail, its work stopped half way, so the run
    delegates it again if the work is still needed rather than taking it as a failure of the part."""
    report: str = render_outcome(outcome, secrets.token_hex(_NONCE_BYTES), None, None).text
    step: str = "" if entry.step is None else f"\nIt was started for plan step {entry.step}, which stays as it is."
    return (
        f"{_CUT_OPENING} a restart of Dot cut it off before it ended, and it was not resumed ({why_not}). Its work "
        f"stopped half way: delegate it again if it is still needed; {_CUT_LAST_WORDS}\n{report}{step}"
    )


def plan_limit_of(finished: EventRecord | None) -> tuple[bool, float | None]:
    """Whether the run whose ``run_finished`` event is ``finished`` was ended by the Claude plan's usage limit (its
    error is of the kind ``plan_limit``, item 1206), and when the plan said its window resets (epoch seconds, ``None``
    when it did not say)."""
    if finished is None:
        return False, None
    error: JsonValue = finished.data.get("error")
    if not isinstance(error, dict) or error.get("kind") != "plan_limit":
        return False, None
    context: JsonValue = error.get("context")
    resets_at: JsonValue = context.get("resets_at") if isinstance(context, dict) else None
    if isinstance(resets_at, bool) or not isinstance(resets_at, int | float):
        return True, None
    return True, float(resets_at)
