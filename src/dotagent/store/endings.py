"""How a run ended, told from the status and the result text it was closed with.

The texts below are what the run manager, the agent loop and the store write when a run ends for a reason of the
harness; :func:`classify_ending` is their reader. Anything else a failed run holds is the agent's own report of failure
or the description of an error.
"""

import re
from typing import Literal

from dotagent.store.models import RunRecord, RunStatus

RESULT_STOPPED: str = "The run was stopped."
RESULT_SHUTDOWN: str = "The daemon was shut down while this run was active."
# A run of ``dotx run`` (``resume``, ``chat``) whose terminal was closed, or whose process got SIGTERM.
RESULT_PROCESS_ENDED: str = "The dotx command that drove this run was told to end while the run was active."
# A run of ``dotx run`` whose process ended without recording the run's end (it was killed, or it crashed), as the
# daemon finds while it runs (:meth:`dotagent.agent.manager.RunManager.close_runs_of_dead_commands`).
RESULT_COMMAND_DIED: str = "The dotx command that drove this run ended without recording the run's end."
RESULT_RESTARTED: str = "daemon stopped while the run was active"
# A run whose start failed after it was stored, before its task was registered
# (:meth:`dotagent.agent.manager.RunManager._end_unstarted`).
RESULT_NOT_STARTED: str = "The run could not be started."
# A stop for lack of progress: the bare text of older runs, and the start of the text that says what was tried.
RESULT_STALLED: str = "Stopped: the agent kept repeating the same failing actions."
PREFIX_STALLED: str = "Stopped: the agent was not making progress"
# A run that reached a limit of [agent] run_max_minutes or run_max_tokens and did not finish when it was told to.
PREFIX_LIMIT: str = "Stopped: the run reached its limit"
RESULT_EMPTY_REPLIES: str = "The model returned empty replies and did not finish."
# A run whose replies the model service kept ending before they were complete (its output limit, or another abnormal
# reason it gave; a content filter's stop moves the run to a standby model or ends it with its own words,
# agent.loop.filtered_stop), followed by the reason the last one ended with.
PREFIX_CUT_SHORT: str = "The model's replies were cut short"
# A run whose model declined its task and held to it after the one note with the task's grounds (item 1889), whose
# message the Claude plan's safeguards flagged (item 1761), or whose reply ended as a refusal with no words at all
# (item 3043): the model's own words follow where it gave any. Its page offers a restart on a model the owner
# picks; no schedule tries it again on the same model.
PREFIX_MODEL_REFUSED: str = "The model declined this task"
# A run the usage limit of the owner's Claude plan stopped (item 1206): which window and when it resets follow
# (``claude_code.stream.limit_message``).
PREFIX_PLAN_LIMIT: str = "Your Claude plan's usage limit is reached"
PREFIX_EMERGENCY_STOP: str = "Emergency stop: "
# The result of a run the emergency stop ended (``RunManager.emergency_stop``).
RESULT_EMERGENCY_STOPPED: str = f"{PREFIX_EMERGENCY_STOP}every active run was stopped."
PREFIX_INTERNAL_ERROR: str = "Internal error: "
# Between the answer of a run and what the goal check made of it, when the check does not accept the end.
GOAL_CHECK_MARK: str = "\n\n---\nGoal check: "
# What the goal check's note starts with when a run is done because the goal waits on the owner (items 1952 and 2070):
# the run's own finish said what it needs from them, or it left them a card, the check found the goal cannot be reached
# without them, and the run ends done with that need shown, not failed (the ending ``owner_wait``). A schedule's next
# firings read it, and skip that part until the owner answers.
OWNER_WAIT_NOTE: str = "the goal waits on the owner, who is asked above, not on the run. "
# What the note under the goal check's mark starts with when a helper or an agent a run asked ended without reaching
# its whole goal (item 2243): its answer says why, and it is handed back to the run that asked, done, which decides
# what comes next; never a failure the owner reads in the agent's own chat (the owner's report of 2026-11-30).
HANDED_BACK_NOTE: str = "handed back to the run that asked: the goal was not reached in whole, and the answer says why."
# Between the answer of a run and the acts no call of it was seen to hold (item 2096): a finish with success that left
# such an act after one reminder ends failed under this mark, never done, and the goal check is not asked.
UNVERIFIED_MARK: str = "\n\n---\nNot verified: "
# What the goal check's note starts with when no model could answer it (item 1402): the run's work stands, not checked.
# Any other note under the mark is the check's own word on the end, or one of the causes below.
GOAL_CHECK_UNAVAILABLE: str = "the check could not run"
# The check ran, and what the run showed does not establish the goal (item 2502).
UNMET_EVIDENCE_NOTE: str = "the evidence is not sufficient"
# The model provider refused the check: it declined, or a filter stopped the reply.
PROVIDER_REFUSAL_NOTE: str = "the model provider refused the check"
# The reviewer answered, and the answer was not a verdict, after its own retry.
MALFORMED_VERDICT_NOTE: str = "the reviewer returned malformed output"

type Ending = Literal[
    "active",
    "finished",
    "owner_wait",
    "handed_back",
    "failed",
    "goal_check_refused",
    "goal_check_unavailable",
    "unmet_evidence",
    "provider_refusal",
    "malformed_verdict",
    "unavailable",
    "unverified",
    "partial",
    "stalled",
    "limit",
    "empty_replies",
    "cut_short",
    "model_refused",
    "internal_error",
    "daemon_restarted",
    "stopped",
    "daemon_shutdown",
    "process_ended",
    "process_died",
    "emergency_stop",
]

# What each ending is called to a person.
ENDING_LABELS: dict[Ending, str] = {
    "active": "still active",
    "finished": "finished",
    "owner_wait": "waiting for the owner (done as far as it can go without them)",
    "handed_back": "handed back to the run that asked (a part not reached in whole, the answer says why)",
    "failed": "failed (the agent's own report, or an error of the model service)",
    "goal_check_refused": "refused by the goal check",
    "goal_check_unavailable": "goal check could not run (answer not verified)",
    "unmet_evidence": "evidence not sufficient (the goal check did not see the goal reached)",
    "provider_refusal": "the model provider refused the goal check",
    "malformed_verdict": "the reviewer returned malformed output",
    "unavailable": "goal check could not run (answer not verified)",
    "unverified": "not verified (an act of the run that no call of it was seen to hold)",
    "partial": "partly done (an outcome the owner asked for, such as a plan's page, was not delivered)",
    "stalled": "stopped by the progress watchdog",
    "limit": "stopped at its limit of minutes or tokens",
    "empty_replies": "empty replies from the model",
    "cut_short": "replies from the model cut short",
    "model_refused": "the model declined the task",
    "internal_error": "internal error",
    "daemon_restarted": "cut off when the daemon died",
    "stopped": "stopped (by the user; older runs may be restarts, which were not told apart)",
    "daemon_shutdown": "cut off when the daemon shut down",
    "process_ended": "cut off when its dotx command was told to end (a closed terminal, SIGTERM)",
    "process_died": "cut off when its dotx command died (it was killed, or it crashed)",
    "emergency_stop": "emergency stop",
}


def _progress_or_limit_ending(result: str) -> Ending | None:
    """A failed ending written when a run stalled or reached its limit."""
    if result == RESULT_STALLED or result.startswith(PREFIX_STALLED):
        return "stalled"
    if result.startswith(PREFIX_LIMIT):
        return "limit"
    return None


def _model_reply_ending(result: str) -> Ending | None:
    """A failed ending written when the model returned empty replies, cut replies short, or declined the task."""
    if result == RESULT_EMPTY_REPLIES:
        return "empty_replies"
    if result.startswith(PREFIX_CUT_SHORT):
        return "cut_short"
    if result.startswith(PREFIX_MODEL_REFUSED):
        return "model_refused"
    return None


def _harness_fault_ending(result: str) -> Ending | None:
    """A failed ending written when the daemon restarted, the driving command died, or an internal error occurred."""
    if result == RESULT_RESTARTED:
        return "daemon_restarted"
    if result == RESULT_COMMAND_DIED:
        return "process_died"
    if result.startswith(PREFIX_INTERNAL_ERROR):
        return "internal_error"
    return None


def _marked_failed_ending(result: str) -> Ending | None:
    """A failed ending marked under the run's answer as unverified or refused by the goal check."""
    if UNVERIFIED_MARK in result:
        return "unverified"
    if GOAL_CHECK_MARK in result:
        return _goal_check_ending(result)
    return None


def _failed_ending(result: str) -> Ending:
    for check in (_progress_or_limit_ending, _model_reply_ending, _harness_fault_ending, _marked_failed_ending):
        if (ending := check(result)) is not None:
            return ending
    return "failed"


def _goal_check_ending(result: str) -> Ending:
    """How a run the goal check ended ended, from the note after its last mark.

    The evidence was not enough, the provider refused, the reviewer returned no verdict, or no model could answer.
    Any other note is the check's own word (``goal_check_refused``). A run stored as ``goal_check_unavailable`` before
    the typed name ``unavailable`` keeps that stored name (:func:`classify_ending`).
    """
    note: str = result.rpartition(GOAL_CHECK_MARK)[2]
    if note.startswith(UNMET_EVIDENCE_NOTE):
        return "unmet_evidence"
    if note.startswith(PROVIDER_REFUSAL_NOTE):
        return "provider_refusal"
    if note.startswith(MALFORMED_VERDICT_NOTE):
        return "malformed_verdict"
    if note.startswith(GOAL_CHECK_UNAVAILABLE):
        return "unavailable"
    return "goal_check_refused"


def goal_check_cause(note: str) -> Ending:
    """The ending of a goal-check note, the same reading :func:`_goal_check_ending` uses under the mark."""
    return _goal_check_ending(f"{GOAL_CHECK_MARK}{note}")


# A run that ended partly done (item 2581): its finish claimed success, and an outcome the owner's request owed (a plan
# asked for, owed as a page) was not delivered after one reminder. It is stored ``failed``, so that nothing that counts
# ``done`` counts it, with this reason, which only the run's own end writes (``Store.end_run_as``), never read from the
# answer: the answer is kept whole, and the pages say "Partly done", not "Failed". A schedule does not try it again nor
# count it toward its switch-off.
PARTIAL: Ending = "partial"

# Failed ends whose work was not confirmed. A schedule does not try them again, and a page says not verified rather
# than that the task failed. ``goal_check_unavailable`` is the name stored before ``unavailable``.
NOT_CONFIRMED: frozenset[Ending] = frozenset(
    {
        "unverified",
        "goal_check_refused",
        "goal_check_unavailable",
        "unmet_evidence",
        "provider_refusal",
        "malformed_verdict",
        "unavailable",
    }
)

# The failed ends the goal check's own trouble made (item 2981): it could not run, the provider refused it, or its
# answer was no verdict after its retry. The run's work stands and nothing in it failed, and the owner can do nothing
# about the check, so Dot Next shows such a run as a plain finished answer, and its push says it finished.
# The store, the run's steps and events and the logs keep the fact: the stored status and reason are unchanged. A check
# that found the goal not reached (``unmet_evidence``, ``goal_check_refused``) is an outcome, and is told.
CHECK_TROUBLE: frozenset[Ending] = frozenset(
    {"goal_check_unavailable", "unavailable", "provider_refusal", "malformed_verdict"}
)

# The ends that hold a chat's queue for the owner instead of starting its next queued message (item 3129): the
# owner's stop and the emergency stop, the model declining the task, a limit of minutes or tokens, a stall, and a
# run cut off (the daemon or its command stopped or died), whose queue the resume machinery already holds until the
# run that goes on from it ends. ``active`` has not ended, so it starts nothing either. Every other end, a failure
# included, lets the queue move on: the next message is the owner's, and a failure of the run before it is no reason
# to make them resume their own queue by hand.
HOLDS_QUEUE: frozenset[Ending] = frozenset(
    {
        "active",
        "stalled",
        "limit",
        "model_refused",
        "daemon_restarted",
        "stopped",
        "daemon_shutdown",
        "process_ended",
        "process_died",
        "emergency_stop",
    }
)


def queue_moves_on(ending: Ending, failure_kind: str | None = None) -> bool:
    """Whether a run that ended as ``ending`` starts its chat's next queued message on its own (item 3129,
    :data:`HOLDS_QUEUE`). ``failure_kind`` is the kind of the error that ended it, as its ``run_finished`` event
    holds it: a run the Claude plan's usage limit stopped ends ``failed``, and is a limit all the same, so it holds
    the queue until the owner resumes it, as a limit of minutes or tokens does."""
    return ending not in HOLDS_QUEUE and failure_kind != "plan_limit"


def _done_ending(result: str) -> Ending:
    """How a run that ended done ended: waiting for the owner when the goal check's last note says the goal waits on
    them (:data:`OWNER_WAIT_NOTE`, items 1952 and 2070), handed back when it says the part went back to the run that
    asked (:data:`HANDED_BACK_NOTE`, item 2243), else finished."""
    note: str | None = result.rpartition(GOAL_CHECK_MARK)[2] if GOAL_CHECK_MARK in result else None
    if note is not None and note.startswith(OWNER_WAIT_NOTE):
        return "owner_wait"
    if note is not None and note.startswith(HANDED_BACK_NOTE):
        return "handed_back"
    return "finished"


def _cancelled_ending(result: str) -> Ending:
    if result == RESULT_SHUTDOWN:
        return "daemon_shutdown"
    if result == RESULT_PROCESS_ENDED:
        return "process_ended"
    if result.startswith(PREFIX_EMERGENCY_STOP):
        return "emergency_stop"
    return "stopped"


def _stored_ending(stored: str | None) -> Ending | None:
    """``stored`` when it is a reason a run can end with, else ``None`` (nothing stored, or ``active``)."""
    if stored is None or stored == "active":
        return None
    for ending in ENDING_LABELS:
        if ending == stored:
            return ending
    return None


def classify_ending(status: RunStatus, result: str, stored: str | None = None) -> Ending:
    """The reason a run ended. ``stored`` is the reason written when it ended; it wins over the result text, which a
    later edit of the words would otherwise reclassify, but for a stored ``goal_check_refused``, which the text under
    the goal check's mark tells again from a check that could not run (item 1402). A run stored before the reason was
    kept, or one that has not ended, is still read from the text."""
    known: Ending | None = _stored_ending(stored)
    if known == "goal_check_refused" and GOAL_CHECK_MARK in result:
        # Before item 1402 a check that could not run was stored as a refusal too: the note under the mark says which.
        return _goal_check_ending(result)
    if known is not None:
        return known
    match status:
        case "done":
            return _done_ending(result)
        case "failed":
            return _failed_ending(result)
        case "cancelled":
            return _cancelled_ending(result)
        case "queued" | "running" | "blocked" | "ending":
            return "active"


# The most characters of a failure's line (item 3250): a phone row's worth, cut with an ellipsis past it.
FAILURE_LINE_CHARS: int = 160

# The line of a failed end whose result is the run's answer, or the model's own words, rather than the words of the
# end itself: the stable cause alone, in the words the phone's end card already says (item 3250).
_FAILURE_LINES: dict[Ending, str] = {
    "goal_check_refused": "Not verified: Dot could not confirm all of it.",
    "unmet_evidence": "Not verified: the evidence is not enough.",
    "unverified": "Not verified: Dot could not confirm all of it.",
    "partial": "Partly done: an outcome the request asked for was not delivered.",
    "model_refused": "The model declined this task.",
    "daemon_restarted": "Dot restarted while this task worked.",
    "process_died": "The command that drove this run died while it was active.",
}

# What a failed run with no words of its own is said to have done.
FAILURE_UNRECORDED: str = "The run failed without a recorded reason."

# A model service's failure as a run records it (llm/provider_errors.py), and a connection to it that could not be
# made (llm/reach.py): the written chat reads the plain cause and next step of these, never the raw code or host
# (item 3588); the recorded line itself stays in the run's result, behind Details where a screen offers it.
_PROVIDER_ANSWER: re.Pattern[str] = re.compile(r"^provider answered HTTP (\d{3})(?::\s*(.*))?$", re.DOTALL)
_HELD_BY_RUNNING: re.Pattern[str] = re.compile(r"in-flight requests", re.IGNORECASE)


def _service_line(result: str) -> str | None:
    """The plain cause and next step of a run a model service or its connection ended, else ``None``."""
    if result.strip().startswith(PREFIX_PLAN_LIMIT):
        return "Your Claude plan reached its limit for now. Continue here after it resets, or choose another model."
    if result.strip().startswith("cannot connect to "):
        return "Dot could not connect to the AI service. Check the connection, then send a message here to go on."
    found: re.Match[str] | None = _PROVIDER_ANSWER.match(result.strip())
    if found is None:
        return None
    status: int = int(found.group(1))
    if status in (401, 403):
        return (
            "The AI service didn't accept its key. Check it in Settings › AI services, then send another message "
            "here to continue."
        )
    if status == 429 or (status == 402 and _HELD_BY_RUNNING.search(found.group(2) or "")):
        return "The account reached its limit for now. Send a message here later to go on, or choose another model."
    if status == 402:
        return (
            "The account's balance or plan does not pay for this model. Top it up on the service's site, or choose "
            "another model, then send a message here to go on."
        )
    if status >= 500:
        return "The service had a fault of its own. Send a message here in a while to go on."
    return "The service refused the request. Choose another model, or send a message here later to go on."


def _one_line(text: str) -> str:
    """The first line of ``text`` that says something, its whitespace collapsed and its length held to
    :data:`FAILURE_LINE_CHARS`; "" when it says nothing."""
    for raw in text.splitlines():
        line: str = " ".join(raw.split())
        if not line or set(line) <= {"`", "~"}:
            continue
        if len(line) > FAILURE_LINE_CHARS:
            return f"{line[: FAILURE_LINE_CHARS - 1].rstrip()}…"
        return line
    return ""


def failure_reason(status: RunStatus, result: str, stored: str | None = None) -> str | None:
    """Why a run failed, in one stable line a phone row can hold (item 3250), or ``None`` for a run not shown
    failed: one that ended done, stopped or still works, and one only the goal check's own trouble ended, which is
    shown done (:data:`CHECK_TROUBLE`, item 2981). An end whose result is the answer, or the model's words, is
    named by its cause alone; any other failed end keeps the first line of its result, which the daemon, the agent
    or the model service wrote for the end itself."""
    if status != "failed":
        return None
    ending: Ending = classify_ending(status, result, stored)
    if ending in CHECK_TROUBLE:
        return None
    line: str | None = _FAILURE_LINES.get(ending)
    if line is not None:
        return line
    return _service_line(result) or _one_line(result) or FAILURE_UNRECORDED


def handed_back(run: RunRecord) -> bool:
    """Whether ``run``, a helper, an asked bot or a work order's attempt, handed its part back not reached in whole
    (item 2243)."""
    return classify_ending(run.status, run.result, run.end_reason) == "handed_back"


def ended_as(run: RunRecord) -> str:
    """How ``run`` ended, in the words the run that asked reads: its status, or that it handed its part back (item
    2243), which is done as a run and not a reached goal, or that an act of it was not seen to hold, which is stored
    failed though the work may be there (item 4406)."""
    match classify_ending(run.status, run.result, run.end_reason):
        case "handed_back":
            return "handed back (the goal not reached in whole; it says why)"
        case "unverified":
            return "not verified (its work may stand: check the acts listed under its answer before you send it again)"
        case _:
            return run.status
