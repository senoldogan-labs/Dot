"""Meta tools: finishing a run, asking the user, notifying them, reacting to their message, keeping a visible plan and
turning on a tool group."""

import asyncio
import re
import secrets
import time
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial
from typing import Annotated, Literal, Self, get_args

from pydantic import AfterValidator, BeforeValidator, Field, JsonValue, StringConstraints, model_validator

from dotagent.agent.account import ResultFact, StepProof, opened_after, proof_words, result_fact, step_proof, with_proof
from dotagent.agent.approvals import OWNER_WROTE_DECIDER, TIMEOUT_DECIDER, ApprovalOutcome
from dotagent.agent.held_secrets import (
    MOST_FILE_CHARS,
    MOST_VALUE_CHARS,
    SECRET_SEVERITY,
    HeldSignIn,
    SecretKind,
    checked_name,
    held_secrets,
    held_sign_ins,
    sign_in_key,
)
from dotagent.agent.orders import fenced
from dotagent.agent.owner_words import answer_words
from dotagent.agent.plan import (
    EMPTY_PLAN,
    EVIDENCE_MAX_CHARS,
    PLAN_EVENT,
    PlanItem,
    PlanPayload,
    StepStatus,
    checked_dependencies,
    count_done,
    plan_event_data,
    plan_from_event,
    plan_lines,
    readiness_lines,
    rewritten_steps,
    with_step_status,
)
from dotagent.agent.question_cards import ASK_USER_TOOL as ASK_USER_TOOL
from dotagent.agent.question_cards import (
    CLOSE_REASON_MAX_CHARS,
    FINISH_QUESTION_KEY,
    asked_by_the_run,
    closed_by_agent,
    is_open,
    replaced,
    same_question,
)
from dotagent.agent.question_cards import MID_RUN_KEY as MID_RUN_KEY
from dotagent.agent.questions import CHOICES_JOIN, Option, QuestionOption, answered, splits_answers
from dotagent.agent.sign_ins import ASK_SECRET_TOOL as ASK_SECRET_TOOL
from dotagent.agent.sign_ins import (
    FILL_LOGIN_TOOL,
    SignInCard,
    card_details,
    card_title,
    card_website,
    opens_sign_ins,
    sign_in_card,
    site_of,
)
from dotagent.core.errors import InvalidValueError
from dotagent.core.logs import get_logger
from dotagent.core.text import HELD_SECRET_MIN_CHARS, truncate_middle
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.call_markup import without_call_markup
from dotagent.notify.owner import tell_owner
from dotagent.policy.types import ActionInfo
from dotagent.server import UI_SOURCE
from dotagent.store.models import ApprovalRecord, EventRecord, OwnerWord, RunMode, VaultRecord
from dotagent.tools.base import (
    ALL_MODES,
    RegisteredTool,
    ToolArgs,
    ToolResult,
    fail,
    make_reviewed_tool,
    make_tool,
    mark_untrusted,
    ok,
)
from dotagent.tools.browser import fills_login, login_choices_of
from dotagent.tools.context import ArrivalGuard, ToolContext
from dotagent.tools.delegate import DELEGATE_TOOL
from dotagent.tools.fan_out import FannedOut, fan_out, ready_steps
from dotagent.tools.groups import CORE_GROUP, asked_group, groups_of, tools_in
from dotagent.vault.choices import same_account
from dotagent.vault.hosts import same_site
from dotagent.vault.saved_keys import KEEP_MAX_CHARS, SavedKey

_log = get_logger(__name__)

FINISH_TOOL: str = "finish"
# Shows the owner a notification: the one way a run nobody watches reaches them before it ends (item 1400).
NOTIFY_TOOL: str = "notify"
# Asks the owner for a key, a token or a password on a card of its own (item 857); the value never reaches the run.
# Closes a question card its chat holds open once the run no longer needs the answer (item 2683).
CLOSE_QUESTION_TOOL: str = "close_question"
UPDATE_PLAN_TOOL: str = "update_plan"
MARK_PLAN_STEP_TOOL: str = "mark_plan_step"
USE_TOOLS_TOOL: str = "use_tools"
REACT_TOOL: str = "react"
# The event of a reaction of Dot's on the owner's message (item 664), which the conversation draws on that message.
DOT_REACTION_EVENT: str = "dot_reaction"
# What Dot may put on the owner's message: understood and done or doing, and looking into it.
type DotReaction = Literal["👍", "👀"]
DOT_REACTIONS: tuple[str, ...] = get_args(DotReaction.__value__)
# A chat turn ends with a plain reply. A model that is offered both that and finish tends to write the call out as text.
_FINISH_MODES: frozenset[RunMode] = frozenset({"task", "research"})
_TARGETS_MAX_CHARS: int = 600
_LEFT_RESULT: str = (
    "The question is left for the user, who does not answer during this run; their answer will carry the work on "
    "later. Go on with what does not depend on it. If nothing can be done without it, end the run: the question stays "
    "open on the chat, so do not ask it again."
)
# A question asked without wait where the user can answer while the run works (item 508).
_GOES_ON_RESULT: str = (
    "The question is on the chat for the user, and you go on: do what does not depend on the answer, and do not guess "
    "it. Their answer comes to you as their message at your next step once they give it; if the run has ended by then, "
    "it carries the work on in this conversation. If nothing can be done without it, end the run: the question stays "
    "open on the chat, so do not ask it again."
)


def _meta_action(tool: str, summary: str) -> ActionInfo:
    return ActionInfo(tool=tool, kind="meta", risk="safe", summary=summary, target="", flags=())


# The decisions a run may leave the owner as it ends (item 2130): enough for the turns of one decision, few enough to
# answer on a phone.
FINISH_QUESTIONS_MAX: int = 6


def _distinct_options(options: list[QuestionOption], multiple: bool) -> None:
    """Refuse options that share a label, a label with a line break or the separator of several chosen labels, which
    would leave the answer that picks it unclear (item 2610, :func:`splits_answers`), or more than one recommended
    where one may be chosen."""
    labels: set[str] = {option.label for option in options}
    if len(labels) != len(options):
        raise ValueError("each option needs a label of its own")
    if any(splits_answers(label) for label in labels):
        raise ValueError(f"an option's label holds no line break and no {CHOICES_JOIN.strip()!r}: write it on one line")
    if not multiple and sum(option.recommended for option in options) > 1:
        raise ValueError("recommend one option at most, or set multiple when the user may choose several")


# One decision only the owner can make, which a run that cannot go on without it leaves them as it ends (item 2130):
# it is asked as ask_user leaves a question, on one card with the others. A comment, not a docstring: the model would
# read a docstring in the tool's schema.
class FinishQuestion(FrozenModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(
        description="One decision, as a precise question."
    )
    options: list[Option] | None = Field(default=None, description="Answers to pick from; the user may write one.")
    multiple: bool = False

    @model_validator(mode="after")
    def _check_options(self) -> Self:
        _distinct_options(self.options or [], self.multiple)
        return self


def _answer_words(value: JsonValue) -> JsonValue:
    """A finish's answer without a call's markup: a model may write the rest of its call into it (item 4042). One that
    was markup alone is empty then, and refused as an empty one is."""
    return without_call_markup(value) if isinstance(value, str) else value


_Answer = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1), BeforeValidator(_answer_words)]


class FinishArgs(ToolArgs):
    # Before answer (item 2412): a model that wrote a long answer first left success out.
    success: bool = Field(description="True only if the goal was fully achieved and verified.")
    answer: _Answer = Field(
        description=(
            "Your complete final message as the user will read it, in their language, in markdown: the result itself "
            "(findings, figures, text, paths, links) and what failed or could not be "
            "verified. It is all the user sees: never describe a result without including it, nor write it as text "
            "before the call."
        )
    )
    needs_from_user: Annotated[str, StringConstraints(strip_whitespace=True)] | None = Field(
        default=None,
        description=("What you could not do without the user (not a decision): what they must give or do."),
    )
    questions: list[FinishQuestion] | None = Field(
        default=None,
        max_length=FINISH_QUESTIONS_MAX,
        description=(
            "Decisions only the user can make, when the work cannot go on without them (one card; not also in the "
            "answer)."
        ),
    )
    # A schedule's run that found nothing new is not told (item 880): the owner's client mail ran every two hours on
    # 2026-10-30 and told them seven times that nobody had answered.
    nothing_new: bool = Field(
        default=False,
        description="A scheduled run that found nothing new: true; its end is not pushed.",
    )


def _finish_tool() -> RegisteredTool:
    def classify(args: FinishArgs, ctx: ToolContext) -> ActionInfo:
        return _meta_action(FINISH_TOOL, "Finish the run")

    async def run(args: FinishArgs, ctx: ToolContext) -> ToolResult:
        questions: list[FinishQuestion] = args.questions or []
        # A helper asks the owner nothing (item 857): the run that handed it the work asks, in its own chat.
        if questions and (await ctx.runtime.store.get_run(ctx.run_id)).parent_run_id is not None:
            return fail(_HELPER_QUESTIONS_REFUSED)
        for asked in questions:
            secret: tuple[str, str] | None = secret_asked(asked.question)
            if secret is not None:
                what, name = secret
                return fail(_secret_question_refused(what, name, opens_sign_ins(ctx.runtime.config.browser.mode)))
        left: int = await _leave_finish_questions(questions, ctx)
        return ok("Run finished." if left == 0 else f"Run finished; {left} question(s) left for the user.")

    return make_tool(
        name=FINISH_TOOL,
        description=(
            "End the run with your final answer. Call it once, when the goal is achieved and verified, or "
            "impossible or blocked, saying why."
        ),
        args_model=FinishArgs,
        modes=_FINISH_MODES,
        parallel_safe=False,
        timeout_s=10.0,
        classify=classify,
        run=run,
    )


async def _open_cards(ctx: ToolContext) -> list[ApprovalRecord]:
    """The questions the runs of this run's chat asked themselves and left open on it (item 2683): never a card the
    daemon leaves there under ``ask_user``, such as the hop limit's (:func:`asked_by_the_run`)."""
    return [card for card in await ctx.runtime.store.left_questions(ctx.thread_id) if asked_by_the_run(card)]


async def _replace_asked_again(question: str, ctx: ToolContext) -> None:
    """Fold as replaced each open card of this chat that asks ``question`` (item 2683): the run asks it again, and
    the new card is the one to answer. Under the lock an answer holds as it is handed over and decided, so that a card
    the owner answers meanwhile is not folded over their answer (item 2720)."""
    async with ctx.runtime.approvals.answering:
        for card in await _open_cards(ctx):
            if same_question(card.summary, question):
                await ctx.runtime.approvals.end_card(card, replaced())


async def _leave_finish_questions(questions: list[FinishQuestion], ctx: ToolContext) -> int:
    """Leave the owner each decision of a finish (item 2130) as ``ask_user`` leaves a question, so that they are one
    card whose answers carry the work on in the chat (``RunManager.decide``); a question the run left open already (a
    finish the goal check sent back, then called again) is not asked twice. One notice says there are questions. Returns
    how many were left."""
    open_now: set[str] = {record.summary for record in await ctx.runtime.store.list_left_questions(ctx.run_id)}
    fresh: list[FinishQuestion] = [asked for asked in questions if asked.question not in open_now]
    left: int = 0
    for asked in fresh:
        await _replace_asked_again(asked.question, ctx)
        options: list[QuestionOption] = asked.options or []
        details: JsonObject = {
            "question": asked.question,
            "options": [option.model_dump() for option in options],
            "multiple": asked.multiple,
            # A question of the run's own (item 2683), which it may close or ask again.
            FINISH_QUESTION_KEY: True,
        }
        record: ApprovalRecord = await ctx.runtime.approvals.leave(
            ctx.run_id, ASK_USER_TOOL, asked.question, "question", details
        )
        # A code review's is denied at once (item 2761): it is no question left, and nobody is told of it.
        left += record.status == "left"
    if left:
        # A question left on a chat nobody is watching is no question: tell the user where it is (item 797).
        try:
            await ctx.runtime.notify("Dot has a question", fresh[0].question)
        except Exception as error:  # noqa: BLE001 - a notification that fails must not fail the finish
            _log.warning("question_notify_failed", run_id=ctx.run_id, error=str(error))
    return left


# What a question is asking for, when the answer is a secret (item 1289). A question's text is written in the chat and
# kept with the run, so a code or a password asked there would be there for good; the card of ``ask_secret`` is the one
# place a secret is typed. The words are the nouns a person names a secret by, in the languages of Dot's owners, and the
# verbs that ask for one. The test leans towards the card: a noun is its stem, so that the suffixes of Turkish and
# Finnish - "şifreni", "salasanan" - are the same secret, and a code or a key is only one with the word that makes it
# one (a bare "code" or "kod" is none: "should I write the code in Python?", "what is the error code?"). It only ever
# adds a refusal, never takes one away: a question it reads as asking for nothing stays a question, and a decision the
# run asks about its own next step that names a secret ("should I write the password reset page first?") is read as one
# asked for - the card costs the user a step, a secret in the chat costs more.
_SECRET_NOUNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "a one-time code",
        re.compile(
            r"\b(?:verification|one[- ]time|security|sign[- ]?in|confirmation|login|2fa|two[- ]factor|sms|auth)\s+"
            r"code\w*\b|\botp\w*\b"
            r"|\b(?:doğrulama|güvenlik|tek kullanımlık|giriş|sms|onay)\s+kod\w*\b"
            r"|\b(?:vahvistus|turva|kirjautumis|kertakäyttö)koodi\w*\b",
            re.IGNORECASE,
        ),
    ),
    (
        "a key or a token",
        re.compile(
            r"\b(?:api|secret|access|private|bearer|auth|session)\s+(?:key|token)\w*\b|\bprivate key\w*\b"
            r"|\b(?:api|gizli|erişim)\s+anahtar\w*\b|\b(?:salaisuus|api)avain\w*\b",
            re.IGNORECASE,
        ),
    ),
    (
        "a card's details",
        re.compile(
            r"\bcard (?:number|cvv|cvc|pin)\b|\bcvv\w*\b|\bcvc\w*\b|\bkart\s+numaras\w*\b",
            re.IGNORECASE,
        ),
    ),
)
_PASSWORD: re.Pattern[str] = re.compile(
    r"\bpassword\w*\b|\bpassphrase\w*\b|\bpasscode\w*\b|\bşifre\w*\b|\bparola\w*\b|\bsalasana\w*\b",
    re.IGNORECASE,
)
# The verbs that ask for a value, each a whole word: "ver" asks for something, "verification" is a thing.
_SECRET_ASKED: re.Pattern[str] = re.compile(
    r"\b(?:what|which|have|get|know|remember|use|write|type|enter|send|give|share|tell|paste|provide|forward"
    r"|reply|answer)\b"
    r"|\b(?:ver|verir|verebilir|verin|verdin|yaz|yazar|yazın|yazdın|yazabilir|yazıyor|gir|girer|girin|girdin"
    r"|girebilir|gönder|gönderir|gönderin|gönderdin|gönderebilir|paylaş|paylaşır|paylaşın|paylaşabilir|söyle|söyler"
    r"|söyleyin|söyleyebilir|ilet|iletir|iletin|iletebilir|cevapla|cevaplar|bildir|bildirir)\b"
    r"|\b(?:kirjoita\w*|anna\w*|lähetä\w*|laheta\w*|ilmoita\w*|kerro\w*)\b",
    re.IGNORECASE,
)
_HELPER_QUESTIONS_REFUSED: str = (
    "this run was handed its work by another run, and a helper asks the owner nothing: call finish again without "
    "questions and put each decision in needs_from_user; the run that handed you the work asks the owner"
)
_SECRET_QUESTION_REFUSED: str = (
    "This question asks the user for {what}, and a question is written in the chat and kept with the run: no secret "
    "goes in a message. Call ask_secret instead with name='{name}', label='<what it is and where it came from - the "
    "code Stripe sent to the owner's phone>', and why='<why you need it and what you will do with it>': the user types "
    "it on a card that keeps it out of the chat, and a code too short for the card comes back to you as its own note, "
    "which you type in as it is. Use ask_user only when the answer is no secret."
)


def _secret_question_refused(what: str, name: str, sign_in_cards: bool) -> str:
    """What a run reads when its question asked for a secret, ``what`` to be held as ``name``; ``sign_in_cards`` says
    that a website's login may be asked for on a card. Pure."""
    refused: str = _SECRET_QUESTION_REFUSED.format(what=what, name=name)
    if name != "PASSWORD" or not sign_in_cards:
        return refused
    return f"{refused} A website's password: ask_secret with sign_in true on its sign-in page, and no name."


def secret_asked(question: str) -> tuple[str, str] | None:
    """What a question asks the user to hand over when it is a secret, as the words for it and a name for the card,
    or ``None`` when the question asks for no secret (item 1289)."""
    if not _SECRET_ASKED.search(question):
        return None
    for what, noun in _SECRET_NOUNS:
        if noun.search(question):
            name: str = "CODE" if what == "a one-time code" else what.split()[-1].upper()
            return (what, name)
    if _PASSWORD.search(question):
        return ("a password", "PASSWORD")
    return None


class AskUserArgs(ToolArgs):
    question: str = Field(
        description="One short, precise question. Only ask what you cannot find out or decide yourself."
    )
    options: list[Option] | None = Field(
        default=None,
        description=(
            "Two to four short answers to pick from, built from what you know of the user; they pick one with a tap "
            "or write their own."
        ),
    )
    multiple: bool = Field(default=False, description="True if several may be chosen.")
    wait: bool = Field(
        default=False,
        description=(
            "True only when nothing useful can be done until the user answers: you wait for the answer. False: the "
            "question stays on the chat for them, you go on with what does not depend on it, and their answer comes to "
            "you later as their message. In a run nobody watches, every question is left for the user."
        ),
    )

    @model_validator(mode="after")
    def _check_options(self) -> Self:
        _distinct_options(self.options or [], self.multiple)
        return self


def _ask_user_tool() -> RegisteredTool:
    def classify(args: AskUserArgs, ctx: ToolContext) -> ActionInfo:
        return _meta_action(ASK_USER_TOOL, f"Ask the user: {args.question}")

    async def run(args: AskUserArgs, ctx: ToolContext) -> ToolResult:
        asked: tuple[str, str] | None = secret_asked(args.question)
        if asked is not None:
            what, name = asked
            if ctx.run_tools is not None and ASK_SECRET_TOOL not in ctx.run_tools:
                return fail(
                    f"This question asks the user for {what}, and a question is written in the chat and kept with "
                    "the run: no secret goes in a message, and this run has no card to ask for one with. Use "
                    "ask_user only when the answer is no secret."
                )
            return fail(_secret_question_refused(what, name, opens_sign_ins(ctx.runtime.config.browser.mode)))
        await _replace_asked_again(args.question, ctx)
        options: list[QuestionOption] = args.options or []
        details: JsonObject = {
            "question": args.question,
            "options": [option.model_dump() for option in options],
            "multiple": args.multiple,
            # Asked while the run works, not left as it ends (item 2457): the chat draws it as its choice card.
            MID_RUN_KEY: True,
        }
        # Where the run chooses (item 508), a question asked without wait is left as one nobody answers during the run
        # is: the answer reaches the run as the user's message while it works (``RunManager.decide``).
        if ctx.questions == "leave" or (ctx.questions == "choose" and not args.wait):
            left: ApprovalRecord = await ctx.runtime.approvals.leave(
                ctx.run_id, ASK_USER_TOOL, args.question, "question", details
            )
            if left.status != "left":
                # A code review's, denied at once (item 2761): nobody is told, and the run decides alone.
                return ok(f"The question was not asked: {left.note}.")
            # A question left on a chat nobody is watching is no question: tell the user where it is (item 797).
            try:
                await ctx.runtime.notify("Dot has a question", args.question)
            except Exception as error:  # noqa: BLE001 - a notification that fails must not fail the question
                _log.warning("question_notify_failed", run_id=ctx.run_id, error=str(error))
            return ok(_LEFT_RESULT if ctx.questions == "leave" else _GOES_ON_RESULT).model_copy(
                update={"owner_question_shown": True}
            )
        outcome: ApprovalOutcome = await ctx.runtime.approvals.request(
            ctx.run_id, ASK_USER_TOOL, args.question, "question", details
        )
        if outcome.status == "approved":
            # The owner's words alone, told apart from the options of Dot's they picked; never the question, which the
            # run wrote and a page it read may have written (item 2610).
            ctx.gate.add_words(answer_words(options, outcome.note))
            return ok(answered(options, outcome.note)).model_copy(update={"owner_question_shown": True})
        if ctx.mode == "chat" or (ctx.run_tools is not None and FINISH_TOOL not in ctx.run_tools):
            return ok(
                f"The user did not answer ({outcome.status}). Decide with your best judgement, or end your reply "
                "with each decision you need."
            )
        return ok(
            f"The user did not answer ({outcome.status}). Decide with your best judgement, or call finish with each "
            "decision you need in its questions."
        )

    return make_tool(
        name=ASK_USER_TOOL,
        description=(
            "Ask the user a question. With wait, the result is their answer. Without it the question stays on the "
            "chat for them and you go on: the result says so, and their answer comes to you later as their message. "
            "In a run nobody watches the question is always left for the user. Ask only when judgement says so: the "
            "request leads to materially different outcomes, a wrong guess would waste real work, and neither memory "
            "nor the conversation settles it. A clear request, small talk or a choice you can make yourself is never "
            "asked about. A question that asks for a secret (a password, a key, a code from their phone) is refused."
        ),
        args_model=AskUserArgs,
        modes=ALL_MODES,
        parallel_safe=False,
        timeout_s=86400.0,
        classify=classify,
        run=run,
    )


class CloseQuestionArgs(ToolArgs):
    question: str = Field(description="Your open question, in the words you asked it.")
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(
        max_length=CLOSE_REASON_MAX_CHARS, description="Why it needs no answer now, in a few words the user reads."
    )


def _close_question_tool() -> RegisteredTool:
    """Close a question card the chat holds open (item 2683), once the run found the answer itself or the work no
    longer depends on it: the card folds with the reason, and nobody is left to answer what no longer matters. Only an
    open card ``ask_user`` or a ``finish`` left on this run's chat, found by its words."""

    def classify(args: CloseQuestionArgs, ctx: ToolContext) -> ActionInfo:
        return _meta_action(CLOSE_QUESTION_TOOL, f"Close the question: {args.question}")

    async def run(args: CloseQuestionArgs, ctx: ToolContext) -> ToolResult:
        # Under the lock an answer holds as it is handed over and decided: a question the owner answers meanwhile is
        # answered, not closed over their answer (item 2720).
        async with ctx.runtime.approvals.answering:
            cards: list[ApprovalRecord] = await _open_cards(ctx)
            found: list[ApprovalRecord] = [card for card in cards if same_question(card.summary, args.question)]
            if not found:
                listed: str = "; ".join(f"“{card.summary}”" for card in cards) or "none"
                return fail(f"No open question of this chat reads so. The open ones: {listed}.")
            for card in found:
                await ctx.runtime.approvals.end_card(card, closed_by_agent(args.reason))
        return ok("The question is closed; its card says why.")

    return make_tool(
        name=CLOSE_QUESTION_TOOL,
        description=(
            "Close a question you left open on the chat once it needs no answer: you found it out, or the work no "
            "longer depends on it."
        ),
        args_model=CloseQuestionArgs,
        modes=ALL_MODES,
        parallel_safe=False,
        timeout_s=10.0,
        classify=classify,
        run=run,
    )


class NotifyArgs(ToolArgs):
    title: str = Field(description="Short notification title.")
    message: str = Field(description="Notification text.")


def _notify_tool() -> RegisteredTool:
    def classify(args: NotifyArgs, ctx: ToolContext) -> ActionInfo:
        return _meta_action(NOTIFY_TOOL, f"Show a notification: {args.title}")

    async def run(args: NotifyArgs, ctx: ToolContext) -> ToolResult:
        # Item 3132 (audit #1959 F20): through tell_owner, the one way Dot reaches the owner where they are (the
        # phone's push, the pages, the channels); a macOS banner alone reaches nobody away from the Mac. A tap
        # opens this run.
        await tell_owner(ctx.runtime.bus, args.title, args.message, f"#/runs/{ctx.run_id}", "system", "")
        return ok("Notification shown.")

    return make_tool(
        name=NOTIFY_TOOL,
        description="Tell the user now, e.g. when a long task needs attention; a tap opens this run.",
        args_model=NotifyArgs,
        modes=ALL_MODES,
        parallel_safe=True,
        timeout_s=30.0,
        classify=classify,
        run=run,
    )


class ReactArgs(ToolArgs):
    reaction: DotReaction


def _react_tool() -> RegisteredTool:
    """React to the owner's message (item 664), as people do in a chat: 👍 when what it asks is done or being done and
    no more words are needed, 👀 when it starts work that takes a while. The reaction stands on their latest message,
    the one that started the run or the one they sent since; once a run, as a second one would say nothing new (two
    calls of one step run one after the other, so the second sees the first). A
    delegated run, or one answering another agent, has no message of the owner's to react to."""

    def classify(args: ReactArgs, ctx: ToolContext) -> ActionInfo:
        return _meta_action(REACT_TOOL, f"React {args.reaction} to the owner's message")

    async def run(args: ReactArgs, ctx: ToolContext) -> ToolResult:
        # A run another run handed its work to (`delegate`, `message_agent`) was sent no message of the owner's.
        if (await ctx.runtime.store.get_run(ctx.run_id)).parent_run_id is not None:
            return fail("this run was handed its work by another run: there is no message of the owner's to react to")
        if await ctx.runtime.store.events_of_kind(ctx.run_id, DOT_REACTION_EVENT, 1):
            return fail("you reacted to their message already; say what is left in words")
        await ctx.runtime.bus.emit(ctx.run_id, DOT_REACTION_EVENT, {"reaction": args.reaction}, True)
        return ok(f"Your {args.reaction} stands on their message. Keep the reply to what the reaction does not say.")

    return make_tool(
        name=REACT_TOOL,
        description=(
            "React to the user's latest message: 👍 done or under way, nothing more to say; 👀 starting something "
            "long. Once a run, never instead of an answer."
        ),
        args_model=ReactArgs,
        modes=ALL_MODES,
        parallel_safe=False,
        timeout_s=10.0,
        classify=classify,
        run=run,
    )


def clipped_evidence(text: str) -> str:
    """The evidence of a step as it is kept: stripped, and cut with an ellipsis at :data:`EVIDENCE_MAX_CHARS` rather
    than refused, since a call refused for a long quote loses a step and the start of the quote says what it showed."""
    stripped: str = text.strip()
    return stripped if len(stripped) <= EVIDENCE_MAX_CHARS else f"{stripped[: EVIDENCE_MAX_CHARS - 1].rstrip()}…"


# The evidence of a step. A provider sees an optional text; empty means none was given.
type Evidence = Annotated[str, AfterValidator(clipped_evidence)]
_EVIDENCE_DESCRIPTION: str = (
    "What you observed that shows the step done: the tool result, quoted or named (the path and what you read back, "
    f"the count or the line of output, what the page or the window showed), in at most {EVIDENCE_MAX_CHARS} "
    "characters (a longer one is cut). Required for done; for failed or skipped, what happened or why it is no longer "
    "needed."
)


# How long the plan tool may take when it hands steps to helpers (item 927): as long as a delegated run may.
_FAN_OUT_TIMEOUT_S: float = 4 * 3600.0


class PlanStep(ToolArgs):
    text: str
    status: StepStatus = Field(
        description="pending, in_progress, done, failed (tried, did not work) or skipped (no longer needed)."
    )
    evidence: Evidence = Field(
        default="",
        description=(
            "What you observed that shows the step done, quoted or named (a path and what you read back, a count, a "
            "line of output). Required for done; for failed or skipped, why."
        ),
    )
    # Empty means the step waits for nothing: a provider sees an optional list.
    depends_on: list[int] = Field(
        default_factory=list,
        max_length=20,
        description=(
            "Numbers of the steps this one waits for. Two or more ready steps with a brief go to helpers at once: do "
            "not delegate those too."
        ),
    )
    # Empty: the step is the run's own. A provider sees an optional text.
    brief: str = Field(
        default="",
        max_length=4000,
        description=(
            "Only for a step a helper can do alone: its whole instruction and every input (it sees nothing of this "
            "chat)."
        ),
    )


class UpdatePlanArgs(ToolArgs):
    steps: list[PlanStep] = Field(
        min_length=1, max_length=20, description="The complete plan; it replaces the previous one."
    )
    # Empty keeps the targets: a provider sees an optional text, and some models fill one they do not use with "".
    targets: Annotated[str, StringConstraints(strip_whitespace=True, max_length=_TARGETS_MAX_CHARS)] = Field(
        default="",
        description=(
            "For a goal that names an outcome: measurable targets and how your tools measure them ('20 leads in "
            "leads.csv, counted with wc -l'). Left out, the recorded ones stay."
        ),
    )


async def _hands_on(ctx: ToolContext) -> bool:
    """Whether the run may hand its steps to helpers (item 927): a run of the loop that was given ``delegate`` (an
    agent whose role leaves it out was not, and a helper never is) and is no helper of another."""
    if ctx.spawner is None or ctx.mode == "chat" or ctx.run_tools is None or DELEGATE_TOOL not in ctx.run_tools:
        return False
    return (await ctx.runtime.store.get_run(ctx.run_id)).parent_run_id is None


async def _latest_plan(ctx: ToolContext) -> PlanPayload:
    latest: EventRecord | None = await ctx.runtime.store.last_event(ctx.run_id, PLAN_EVENT)
    return EMPTY_PLAN if latest is None else plan_from_event(latest)


# How many of the run's plans and tool results the judgement of a step done reads at most (item 1745).
_PLANS_READ: int = 200
_RESULTS_READ: int = 2000


def _same_step(text: str) -> str:
    return text.strip().casefold()


class _Judged(FrozenModel):
    """The steps once judged, and what the result says of those newly judged that no tool result shows."""

    steps: tuple[PlanItem, ...]
    note: str


async def _judged(
    ctx: ToolContext, steps: tuple[PlanItem, ...], previous: tuple[PlanItem, ...], candidates: frozenset[int]
) -> _Judged:
    """``steps`` with each step done and not judged yet among ``candidates`` (0-based) judged against the run's record
    (item 1745): by the tool results of the time it was open (``agent.account``). A step the previous plan held done
    with the same text keeps how it stood there; a step a helper's report closed is no candidate."""
    held: dict[str, PlanItem] = {_same_step(step.text): step for step in previous if step.status == "done"}
    kept: tuple[PlanItem, ...] = tuple(
        step.model_copy(
            update={"proof": held[_same_step(step.text)].proof, "shown_by": held[_same_step(step.text)].shown_by}
        )
        if step.status == "done" and not step.proof and _same_step(step.text) in held
        else step
        for step in steps
    )
    wanted: list[int] = [
        index
        for index, step in enumerate(kept)
        if index in candidates and step.status == "done" and not step.proof and _same_step(step.text) not in held
    ]
    if not wanted:
        return _Judged(steps=kept, note="")
    events: list[EventRecord] = await ctx.runtime.store.events_of_kind(ctx.run_id, PLAN_EVENT, _PLANS_READ)
    plans: list[tuple[int, PlanPayload]] = [(event.id, plan_from_event(event)) for event in events]
    starts: dict[int, int] = {index: opened_after(plans, kept[index].text) for index in wanted}
    facts: list[ResultFact] = [
        result_fact(event)
        for event in await ctx.runtime.store.tool_results_without_text(ctx.run_id, min(starts.values()), _RESULTS_READ)
    ]
    proofs: dict[int, StepProof] = {
        index: step_proof([fact for fact in facts if fact.event_id > start]) for index, start in starts.items()
    }
    return _Judged(
        steps=tuple(with_proof(step, proofs[index]) if index in proofs else step for index, step in enumerate(kept)),
        note="\n".join(words for index, proof in proofs.items() if (words := proof_words(index + 1, proof))),
    )


async def _record_plan(ctx: ToolContext, plan: PlanPayload, note: str) -> ToolResult:
    """Record ``plan`` and say it back, with ``note`` (what the judgement of the steps just marked done found, item
    1745; empty when there is nothing to say) after it."""
    await ctx.runtime.bus.emit(ctx.run_id, PLAN_EVENT, plan_event_data(plan), True)
    readiness: str = readiness_lines(plan.steps)
    text: str = f"Plan recorded ({count_done(plan.steps)}/{len(plan.steps)} done):\n{plan_lines(plan)}"
    return ok("\n".join(part for part in (text, readiness, note) if part))


def _update_plan_tool() -> RegisteredTool:
    def classify(args: UpdatePlanArgs, ctx: ToolContext) -> ActionInfo:
        return _meta_action(UPDATE_PLAN_TOOL, "Update the plan")

    async def run(args: UpdatePlanArgs, ctx: ToolContext) -> ToolResult:
        previous: PlanPayload = await _latest_plan(ctx)
        targets: str = args.targets or previous.targets
        given: tuple[PlanItem, ...] = tuple(
            PlanItem(text=step.text, status=step.status, evidence=step.evidence, depends_on=tuple(step.depends_on))
            for step in args.steps
        )
        judged: _Judged = await _judged(
            ctx,
            checked_dependencies(rewritten_steps(previous.steps, given)),
            previous.steps,
            frozenset(range(len(given))),
        )
        steps: tuple[PlanItem, ...] = judged.steps
        plan: PlanPayload = PlanPayload(steps=steps, targets=targets)
        # The independent steps with a brief go to helpers at once (item 927), by the plan rather than the model.
        briefs: dict[int, str] = {
            index: step.brief.strip() for index, step in enumerate(args.steps) if step.brief.strip()
        }
        most: int = ctx.runtime.config.agent.fan_out
        ready: list[int] = ready_steps(steps, briefs)[:most]
        if len(ready) < 2 or not await _hands_on(ctx):
            return await _record_plan(ctx, plan, judged.note)
        working: tuple[PlanItem, ...] = tuple(
            step.model_copy(update={"status": "in_progress"}) if index in ready else step
            for index, step in enumerate(steps)
        )
        await _record_plan(ctx, plan.model_copy(update={"steps": working}), "")
        done: FannedOut = await fan_out(ctx, plan, ready, briefs)
        recorded: ToolResult = await _record_plan(ctx, done.plan, judged.note)
        reports: str = "\n\n".join(f"Step {number}, by its helper:\n{result.text}" for number, result in done.results)
        text: str = f"Steps {', '.join(str(index + 1) for index in ready)} ran at once as helpers.\n{recorded.text}"
        result: ToolResult = ok(f"{text}\n\n{reports}" if reports else text)
        return mark_untrusted(result) if done.tainted else result

    return make_tool(
        name=UPDATE_PLAN_TOOL,
        description=(
            "Record or rewrite a short step-by-step plan for multi-step work, and the targets of a goal that names an "
            "outcome. Not for trivial tasks. A step given as "
            "done needs evidence. A step that waits for others names them in depends_on; the result says which are "
            "ready."
        ),
        args_model=UpdatePlanArgs,
        modes=ALL_MODES,
        # Plan changes read and rewrite the latest plan, so the calls of one reply must apply in order. Its helpers
        # (item 927) take as long as delegated runs may.
        parallel_safe=False,
        timeout_s=_FAN_OUT_TIMEOUT_S,
        classify=classify,
        run=run,
    )


class MarkPlanStepArgs(ToolArgs):
    step: int = Field(ge=1, le=20, description="The number of the step in the plan, starting at 1.")
    status: StepStatus = Field(description="The new state of that step.")
    evidence: Evidence = Field(default="", description=_EVIDENCE_DESCRIPTION)


def _mark_plan_step_tool() -> RegisteredTool:
    def classify(args: MarkPlanStepArgs, ctx: ToolContext) -> ActionInfo:
        return _meta_action(MARK_PLAN_STEP_TOOL, f"Mark plan step {args.step} {args.status}")

    async def run(args: MarkPlanStepArgs, ctx: ToolContext) -> ToolResult:
        current: PlanPayload = await _latest_plan(ctx)
        # The run may open a done or failed step again (reopen): it marks what it sees, as it always could.
        steps: tuple[PlanItem, ...] = with_step_status(
            current.steps, args.step, args.status, args.evidence, reopen=True
        )
        judged: _Judged = await _judged(ctx, steps, (), frozenset({args.step - 1}))
        return await _record_plan(ctx, current.model_copy(update={"steps": judged.steps}), judged.note)

    return make_tool(
        name=MARK_PLAN_STEP_TOOL,
        description=(
            "Mark one step of your plan as in_progress, done, failed or skipped. Call it the moment a step changes, "
            "in the same reply as your next action, so the plan the user watches matches the work. Marking a step "
            "done needs evidence: what you observed that shows it; a mark without it is refused."
        ),
        args_model=MarkPlanStepArgs,
        modes=ALL_MODES,
        # Plan changes read and rewrite the latest plan, so the calls of one reply must apply in order.
        parallel_safe=False,
        timeout_s=10.0,
        classify=classify,
        run=run,
    )


class UseToolsArgs(ToolArgs):
    group: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=1)] = Field(
        description="The name of the tool group, as your instructions list it, or of a tool in it."
    )


def _use_tools_tool() -> RegisteredTool:
    def classify(args: UseToolsArgs, ctx: ToolContext) -> ActionInfo:
        return _meta_action(USE_TOOLS_TOOL, f"Turn on the tool group {args.group}")

    async def run(args: UseToolsArgs, ctx: ToolContext) -> ToolResult:
        # The run turns the group on when it reads this call's success; the tool only checks the name and says what
        # the group holds. The groups are those of the tools the run was given (item 556): one the loop left out of it
        # (an agent's tools, the browser off in Settings, no account signed in) is not on for it.
        tools: tuple[str, ...] = tuple(
            name
            for name, tool in ctx.runtime.registry.tools.items()
            if ctx.mode in tool.modes and (ctx.run_tools is None or name in ctx.run_tools)
        )
        group: str | None = asked_group(args.group, tools)
        if group == CORE_GROUP:
            return ok("The core tools are always on.")
        if args.group == "proof":
            return fail("The proof tool was removed (item 3242); the owner sets a check with --proof instead.")
        if group is None:
            return fail(
                f"There is no tool group '{args.group}' in this run. Its tool groups: {', '.join(groups_of(tools))}."
            )
        return ok(
            f"The tool group {group} is on: {', '.join(tools_in(tools, group))}. Their definitions are in your tool "
            "list from your next step on."
        )

    return make_tool(
        name=USE_TOOLS_TOOL,
        description=(
            "Turn on a tool group that is off, so that its tools are in your tool list from your next step on. The "
            "groups and their tools are listed under Tool groups in your instructions."
        ),
        args_model=UseToolsArgs,
        modes=ALL_MODES,
        parallel_safe=True,
        timeout_s=10.0,
        classify=classify,
        run=run,
    )


class SecretField(FrozenModel):
    name: str = Field(description="Its env var.")
    label: str = Field(min_length=1, max_length=120, description="Its words: Issuer ID.")
    kind: SecretKind = Field(default="secret", description="text: an id; file: a PEM key, as text.")


# Characters that count as letters or signs and draw nothing, so that a username with one could set words of a run's
# apart in a card's title as a space would (item 4378): the blank braille cell and the Hangul fillers.
_DRAWN_BLANK: frozenset[str] = frozenset("\u2800\u3164\u115f\u1160\uffa0")
# What a run reads first when the owner wrote in the chat while its card was open (item 4382).
_WROTE_INSTEAD: str = "The user wrote in the chat while the card was open: their message comes next, answer it."
# What every card of secrets says before the run's reason (item 4378). It goes apart too (``dots_line``), so that the
# phone says it in the owner's language.
_ORDINARY_CARD_LINE: str = "What you type here can be read by this chat's commands and is tied to no website."


class AskSecretArgs(ToolArgs):
    name: str = Field(default="", description="The env var your commands read it as: CLOUDFLARE_API_TOKEN.")
    label: str = Field(min_length=1, max_length=120, description="The card's title: what it is and its least access.")
    why: str = Field(min_length=1, max_length=1500, description="Why you need it, and how to make it, step by step.")
    fields: list[SecretField] = Field(
        default_factory=list,
        max_length=4,
        min_length=0,
        description="Instead of name: 1-4 on one card, each its own name.",
    )
    replace: bool = Field(default=False, description="True to ask again for one this chat holds that is wrong.")
    sign_in: bool = Field(
        default=False,
        description="True: the login of the website your tab is on, typed for you. No name, no fields.",
    )
    username: str = Field(default="", max_length=320, description="With sign_in: the account, if you know it.")

    @model_validator(mode="after")
    def _one_shape(self) -> Self:
        if self.sign_in:
            if self.name != "" or self.fields:
                raise ValueError("with sign_in give no name and no fields: the card asks for the site's own login")
            if any(char.isspace() or char in _DRAWN_BLANK or not char.isprintable() for char in self.username):
                raise ValueError("a username here holds no spaces: leave it empty and the user types it")
            return self
        if self.username != "":
            raise ValueError("username goes with sign_in true")
        # A model that writes one field in fields means one secret, as name does (item 2411: 7 of 9 calls refused).
        if self.name == "" and not self.fields:
            raise ValueError("name the secret: name for one, or fields for 1 to 4 on one card")
        if self.name != "" and self.fields:
            raise ValueError("give either name or fields, not both: a field of fields has its own name")
        return self


# How a run asks for a value where a saved key is not the one it needs.
_ASK_ANEW: str = "call ask_secret again with replace=true, and a card asks the user for the value."


def _as_drawn(fields: list[SecretField], title: str) -> list[SecretField]:
    """``fields`` as a card of the title ``title`` draws them: a card of one plain secret shows its title alone, so that
    is the field's label, and a key is kept under words its owner read (item 4214). Pure."""
    if len(fields) == 1 and fields[0].kind == "secret":
        return [fields[0].model_copy(update={"label": title})]
    return fields


def _card_fields(args: AskSecretArgs) -> list[SecretField]:
    """The fields of the card: the one of ``name`` or ``fields``. Pure."""
    one: SecretField = SecretField(name=args.name, label=args.label, kind="secret")
    return _as_drawn(list(args.fields) or [one], args.label)


def _field_details(field: SecretField) -> JsonObject:
    """A field as the card's clients draw it, with its limits (item 2040): the phone and the page read them here."""
    most: int = MOST_FILE_CHARS if field.kind == "file" else MOST_VALUE_CHARS
    return {
        "name": field.name,
        # One line, as the card's title is: a run's words draw no lines of their own on a card (item 4378).
        "label": _shown_label(field.label),
        "kind": field.kind,
        "min_chars": HELD_SECRET_MIN_CHARS,
        "max_chars": most,
    }


def _shown_label(label: str) -> str:
    """A label as one line of what a reader sees: no character that draws nothing (item 4214). Pure."""
    seen: str = "".join(" " if char.isspace() else char for char in label)
    return " ".join("".join(char for char in seen if unicodedata.category(char)[0] != "C").split())


def _same_label(one: str, other: str) -> bool:
    return _shown_label(one).casefold() == _shown_label(other).casefold()


def _fenced_label(label: str) -> str:
    """The label of a secret kept in another chat, as a run reads it (item 4214): a run wrote it, perhaps after reading
    the web, so it stands in the fence of a page's text. The run is not marked as having read outside content for it:
    the owner read the label on the card they answered, and every later step of a run that uses a saved key would be
    judged as one a page may have asked for."""
    return fenced("web_content", _shown_label(label), secrets.token_hex(8))


def _held_line(fields: list[SecretField], labels: dict[str, str]) -> str:
    """What a run is told of the secrets its chat holds for ``fields``, by the labels they were saved under
    (``labels``, by name). One saved as something else than the run asks for is named so (item 4214): by its name alone
    a key of one service went to another unsaid. Pure."""
    said: str = ", ".join(f"${field.name}" + (" (the file's text)" if field.kind == "file" else "") for field in fields)
    others: str = "\n".join(
        f"${field.name} was saved under this label:\n{_fenced_label(labels[field.name])}"
        for field in fields
        if field.name in labels and not _same_label(labels[field.name], field.label)
    )
    return (
        f"The user saved it securely: your commands in this chat read {said} for 24 hours. Its value is never shown to "
        "you: use the variable, and never print, echo, save or send the value itself anywhere it does not need to go."
        + (f"\n{others}\nIf that is not what you need, do not use it: {_ASK_ANEW}" if others else "")
    )


def _used_lead(used: list[SecretField], labels: dict[str, str]) -> str:
    """The line that goes before what a run is told of its card when saved keys were given to the chat on the same call
    (item 4079), so that it knows it holds them whatever became of the card. Pure."""
    return f"{_held_line(used, labels)}\n" if used else ""


async def _secret_card_result(
    label: str,
    fields: list[SecretField],
    used: list[SecretField],
    one_field: bool,
    outcome: ApprovalOutcome,
    *,
    ctx: ToolContext,
) -> ToolResult:
    """What the run is told of its secret card once the user answered it, or the wait for it was given up."""
    refusal: str = ctx.runtime.approvals.card_refusal(outcome.approval_id)
    held_now: dict[str, str] = await _held_labels(ctx)
    if outcome.status == "approved" and all(field.name in held_now for field in fields):
        return ok(_held_line(fields, held_now))
    lead: str = _used_lead(used, held_now)
    # A value too short for a card to hold (a code sent by SMS, a PIN: under 4 characters) the user may send as a
    # message instead (item 1073), on a card of one field: it comes as the card's note, in their words, from the page
    # alone (a command that cannot ask declines with a note of its own, which is no word of the user's).
    if one_field and outcome.status == "denied" and outcome.decided_by == UI_SOURCE and outcome.note.strip():
        # The user's own words, as an answer to a question of the run is (item 1289): a code they typed here may go
        # into the page's one-time-code field, which outside yolo takes only text the user gave in this run.
        ctx.gate.add_words((OwnerWord(kind="secret", text=outcome.note.strip()),))
        return ok(
            f"{lead}The user did not save {label} on the card and wrote instead: {outcome.note.strip()}\n"
            "If that is what you asked for (a short code), use it as it is: type it into the field that asks for it. "
            "It is in this chat now: do not save, print or send it anywhere it does not need to go."
        )
    why: str = f": the card refused the value: {refusal}" if refusal else ""
    return ok(
        f"{lead}The user did not give {label} ({outcome.status}){why}. Do not ask for it in a message; "
        "go on without it, or call finish and say what it would have allowed."
    )


async def _held_labels(ctx: ToolContext) -> dict[str, str]:
    """The labels of the secrets the chat holds, by their names."""
    return {one.name: one.label for one in await asyncio.to_thread(held_secrets, ctx.thread_id)}


def _use_saved_action(keys: list[SavedKey], asked: dict[str, str]) -> ActionInfo:
    """A call that would give the chat saved keys (item 4079), as the gate judges it: as a fill of a saved login. Its
    words name each key by its label, and what the run ``asked`` for (by name) where that is something else, so that
    whoever judges it sees both (item 4214). ``bound`` names the keys judged, which alone the call may use."""

    def named(key: SavedKey) -> str:
        other: str = (
            "" if _same_label(key.label, asked[key.name]) else f", asked for as “{_shown_label(asked[key.name])}”,"
        )
        return f"{_shown_label(key.label)} (${key.name}){other}"

    keys_named: str = f"your saved key{'s' if len(keys) > 1 else ''} {' and '.join(map(named, keys))}"
    return ActionInfo(
        tool=ASK_SECRET_TOOL,
        kind="meta",
        risk="high",
        summary=f"Use {keys_named} in this chat for 24 hours",
        target="",
        flags=("vault_fill",),
        bound=" ".join(f"{key.name}:{key.id}" for key in keys),
        instead=f"Only if the work needs another value: {_ASK_ANEW}",
    )


async def _use_judged(bound: str, asked: list[SecretField], ctx: ToolContext) -> list[SecretField]:
    """The fields of ``asked`` whose saved key the gate judged (``bound``, :func:`_use_saved_action`), now held for the
    chat. A key saved since the call was judged is none of them: its field is asked on the card."""
    judged: dict[str, str] = dict(pair.split(":", 1) for pair in bound.split())
    ids: list[str] = [judged[field.name] for field in asked if field.name in judged]
    if not ids:
        return []
    given: set[str] = {key.name for key in await ctx.runtime.saved_keys.use(ids, ctx.thread_id)}
    return [field for field in asked if field.name in given]


def _saved_hint(
    ctx: ToolContext,
    used: list[SecretField],
    asked: list[SecretField],
    keys: list[SavedKey],
    held: dict[str, str],
) -> str | None:
    """What a run reads in place of a card the first time it asks by a name no saved key has (item 4079): the saved keys
    it does not name or hold (``held``) yet, by name and label. None where the card opens instead. A run that ever
    read outside content is told no names, as what it read could steer which key it then asks for."""
    saved: set[str] = {key.name for key in keys}
    unknown: list[str] = [field.name for field in asked if field.name not in saved]
    known: set[str] = {*held, *(field.name for field in used), *(field.name for field in asked)}
    others: list[SavedKey] = [key for key in keys if key.name not in known]
    if not unknown or not others or ctx.ever_tainted() or not ctx.runtime.saved_keys.first_hint(ctx.run_id, unknown):
        return None
    named: str = ", ".join(f"${name}" for name in unknown)
    listed: str = "\n".join(f"${key.name}, saved under this label:\n{_fenced_label(key.label)}" for key in others)
    return (
        f"{_used_lead(used, held)}No card was opened: no saved key is named {named}. The user's saved keys:\n{listed}\n"
        "Ask by that name if it is the one you need, else call again as you did and the card opens."
    )


def _asked_field(field: SecretField, saved: set[str]) -> JsonObject:
    """A field of a card, marked when keeping it would replace a saved key of its name (item 4079)."""
    details: JsonObject = _field_details(field)
    return {**details, "saved": True} if field.name in saved else details


@dataclass(frozen=True)
class _Card:
    """A card ``ask_secret`` opens: its title and details, and what the run is told once the user answered it
    (``answered``) or while it is left on the chat (``left``, given why it last refused a value, empty for none)."""

    title: str
    details: JsonObject
    answered: Callable[[ApprovalOutcome], Awaitable[ToolResult]]
    left: Callable[[str], ToolResult]


async def _logins_for(url: str, ctx: ToolContext) -> list[str]:
    """The ids of the logins that fill the page at ``url`` without asking the owner for one: the chat's card, the
    vault's and 1Password's."""
    choices, _ = await login_choices_of(ctx)
    return [login.id for login in choices if fills_login(login)(url)]


async def _close_older_sign_in(website: str, ctx: ToolContext) -> None:
    """Close each sign-in card of this chat for ``website`` still left open (item 4378): the new one is the one to
    answer. Under the lock an answer holds as it is handed over and decided."""
    async with ctx.runtime.approvals.answering:
        for card in await ctx.runtime.store.chat_questions(ctx.thread_id):
            asked: SignInCard | None = sign_in_card(card.args) if card.severity == SECRET_SEVERITY else None
            if asked is not None and asked.website == website and is_open(card):
                await ctx.runtime.approvals.end_card(card, replaced())


async def _close_older_card(names: set[str], ctx: ToolContext) -> None:
    """Close each card of this chat left open for the same secrets, ``names`` (item 4382), as
    :func:`_close_older_sign_in` does for a website's: the new one is the one to answer."""
    async with ctx.runtime.approvals.answering:
        for card in await ctx.runtime.store.chat_questions(ctx.thread_id):
            if card.severity == SECRET_SEVERITY and is_open(card) and _names_on(card) == names:
                await ctx.runtime.approvals.end_card(card, replaced())


def _names_on(card: ApprovalRecord) -> set[str]:
    """The names a card of secrets asks for; none for a website's login."""
    fields: JsonValue = card.args.get("fields")
    return {str(field["name"]) for field in fields if isinstance(field, dict)} if isinstance(fields, list) else set()


async def _keeping_may_replace(card: SignInCard, ctx: ToolContext) -> bool:
    """Whether keeping the card's login may put it in place of a saved one: the account's, or, where the owner types the
    account on the card, any login the vault has for the site."""
    logins: list[VaultRecord] = await ctx.runtime.vault_items.of_kind("login")
    if card.username:
        return any(same_account(record, card.website, card.username) for record in logins)
    return any(record.website is not None and same_site(record.website, card.website) for record in logins)


async def _sign_in_answered(card: SignInCard, outcome: ApprovalOutcome, *, ctx: ToolContext) -> ToolResult:
    """What the run is told once its sign-in card was answered."""
    host: str = site_of(card.website)
    held: list[HeldSignIn] = await asyncio.to_thread(held_sign_ins, ctx.thread_id, time.time())
    if outcome.status == "approved" and any(one.website == card.website for one in held):
        return ok(
            f"The user typed the login for {host} on the card. Fill it now: browser_fill_login, login "
            f"{sign_in_key(card.website)!r}, with the refs of the page's fields. You never see the values."
        )
    refusal: str = ctx.runtime.approvals.card_refusal(outcome.approval_id)
    why: str = f": the card refused the value: {refusal}" if refusal else ""
    return ok(
        f"The user did not give the login for {host} ({outcome.status}){why}. Do not ask for it in words; go on "
        "without it, or call finish and say what it would have allowed."
    )


async def _sign_in_request(args: AskSecretArgs, ctx: ToolContext) -> _Card | ToolResult:
    """The card for the login of the website the run's tab is on (item 4378), or why none is opened."""
    if ctx.run_tools is not None and FILL_LOGIN_TOOL not in ctx.run_tools:
        return fail("this run types into no web page: a website's login cannot be asked for")
    if not opens_sign_ins(ctx.runtime.config.browser.mode):
        return fail(
            "in the user's own Chrome Dot types no password, so none is asked for: they sign in there themselves"
        )
    url: str = ctx.browser.current_url(ctx.thread_id) or ""
    website: str | None = card_website(url)
    if website is None:
        shown: str = truncate_middle(url, 120) or "no page"
        return fail(
            "a login is asked for the website your tab is on, over https: open the site's sign-in page, then call "
            f"this again. The tab is on {shown}"
        )
    if not args.replace:
        have: list[str] = await _logins_for(url, ctx)
        if have:
            return ok(
                f"No card was opened: there is a login for this page already ({', '.join(have)}). Fill it with "
                "browser_fill_login; if it does not sign in, call this again with replace true."
            )
    card: SignInCard = SignInCard(website=website, username=args.username)
    replaces: bool = await _keeping_may_replace(card, ctx)
    await _close_older_sign_in(website, ctx)
    title: str = card_title(card)

    def left(refusal: str) -> ToolResult:
        why: str = f" (it refused the value entered: {refusal})" if refusal else ""
        return ok(
            f'The card "{title}" is on the chat, not filled in yet{why}. Once the user saves it you are told (or '
            f"this task starts again): then browser_fill_login, login {sign_in_key(website)!r}. Go on with what does "
            "not need it; if nothing can, call finish with success=false and one line saying what waits on the card."
        )

    return _Card(title, card_details(card, args.why, replaces), partial(_sign_in_answered, card, ctx=ctx), left)


async def _secret_action(args: AskSecretArgs, ctx: ToolContext) -> ActionInfo:
    """An ``ask_secret`` call as the gate judges it: a question for the owner, or, when a name the chat does not hold is
    a saved key's, the use of that key (item 4079). ``replace`` asks the owner whatever is saved."""
    asked: str = f"Ask the user for a secret: {args.label}"
    if args.replace or args.sign_in:
        return _meta_action(ASK_SECRET_TOOL, asked)
    held: dict[str, str] = await _held_labels(ctx)
    wanted: dict[str, str] = {field.name: field.label for field in _card_fields(args) if field.name not in held}
    keys: list[SavedKey] = [key for key in await ctx.runtime.saved_keys.keys() if key.name in wanted]
    return _use_saved_action(keys, wanted) if keys else _meta_action(ASK_SECRET_TOOL, asked)


async def _secrets_request(args: AskSecretArgs, ctx: ToolContext, authorized: ActionInfo) -> _Card | ToolResult:
    """The card for the secrets of ``args`` the chat does not hold yet, or what the run is told when none is opened."""
    fields: list[SecretField] = _card_fields(args)
    try:
        names: list[str] = [checked_name(field.name) for field in fields]
    except InvalidValueError as error:
        return fail(error.message)
    if len(set(names)) != len(names):
        return fail("name each field once")
    title: str = _shown_label(args.label)
    if not title:
        return fail("the label is the card's title: write it in words")
    # What the chat holds already is not asked for again, unless the run says it must be replaced (item 2040: a
    # card asks only for the fields the chat does not hold).
    held: dict[str, str] = await _held_labels(ctx)
    asked: list[SecretField] = fields if args.replace else [field for field in fields if field.name not in held]
    used: list[SecretField] = await _use_judged(authorized.bound, asked, ctx)
    asked = _as_drawn([field for field in asked if field not in used], args.label)
    fields = [next((one for one in asked if one.name == field.name), field) for field in fields]
    held = await _held_labels(ctx) if used else held
    if not asked:
        return ok(_held_line(fields, held))
    keys: list[SavedKey] = await ctx.runtime.saved_keys.keys()
    hint: str | None = None if args.replace else _saved_hint(ctx, used, asked, keys, held)
    if hint is not None:
        return ok(hint)
    saved: set[str] = {key.name for key in keys}
    details: JsonObject = {
        "label": title,
        # Dot's own line first, which no run writes or takes away (item 4378): a card with a title and fields that look
        # like a website's sign-in is still no sign-in card.
        "why": f"{_ORDINARY_CARD_LINE}\n\n{args.why}",
        "dots_line": _ORDINARY_CARD_LINE,
        "fields": [_asked_field(field, saved) for field in asked],
        "keep_max_chars": KEEP_MAX_CHARS,
    }
    # A card of one field keeps its name where an older phone or page reads it; one of several has none there, and
    # such a client is told to update rather than answer part of it.
    if len(asked) == 1:
        details["name"] = asked[0].name

    def left(refusal: str) -> ToolResult:
        said: str = ", ".join(f"${field.name}" for field in asked)
        why: str = f" (it refused the value entered: {refusal})" if refusal else ""
        return ok(
            f"{_used_lead(used, held)}The card asking for {title} is on the chat, not saved yet{why}. Once the "
            f"user saves it you are told (or this task starts again) and this chat's commands read {said}. Go on with "
            "what does not need it; if nothing can, call finish with success=false and one line saying what waits on "
            "the card."
        )

    await _close_older_card({field.name for field in asked}, ctx)
    one_field: bool = len(asked) == 1
    return _Card(title, details, partial(_secret_card_result, title, fields, used, one_field, ctx=ctx), left)


def _ask_secret_tool() -> RegisteredTool:
    async def run(args: AskSecretArgs, ctx: ToolContext, authorized: ActionInfo) -> ToolResult:
        card: _Card | ToolResult = (
            await _sign_in_request(args, ctx) if args.sign_in else await _secrets_request(args, ctx, authorized)
        )
        if isinstance(card, ToolResult):
            return card
        # A run that asks waits for the card. Nobody watches the others (item 857), and a card nobody answered in time
        # stays too (item 4040): saving on it later carries the work on, and the secrets hold for the chat's later runs.
        refusal: str = ""
        if ctx.questions != "leave":
            outcome: ApprovalOutcome = await ctx.runtime.approvals.request(
                ctx.run_id,
                ASK_SECRET_TOOL,
                card.title,
                SECRET_SEVERITY,
                card.details,
                # A message of the owner's is read at once (item 4382), as beside an approval's card (item 3632).
                written=ctx.superseded.wait if isinstance(ctx.superseded, ArrivalGuard) else None,
            )
            if outcome.decided_by not in (TIMEOUT_DECIDER, OWNER_WROTE_DECIDER):
                return await card.answered(outcome)
            refusal = ctx.runtime.approvals.card_refusal(outcome.approval_id)
            if outcome.decided_by == OWNER_WROTE_DECIDER:
                told: ToolResult = card.left(refusal)
                return told.model_copy(update={"text": f"{_WROTE_INSTEAD} {told.text}"})
        left: ApprovalRecord = await ctx.runtime.approvals.leave(
            ctx.run_id, ASK_SECRET_TOOL, card.title, SECRET_SEVERITY, card.details
        )
        if left.status != "left":
            # A code review's, denied at once (item 2761): nobody is told.
            return fail(f"The card was not left: {left.note}.")
        try:
            await ctx.runtime.notify("Dot asks for a secret", card.title)
        except Exception as error:  # noqa: BLE001 - a notification that fails must not fail the question
            _log.warning("secret_notify_failed", run_id=ctx.run_id, error=str(error))
        return card.left(refusal)

    return make_reviewed_tool(
        name=ASK_SECRET_TOOL,
        description=(
            "Call when the work needs a password, key or token you lack. A card opens on the user's phone, unseen by "
            "you; commands read it as $name for 24 h (a website's login: sign_in). Never ask in a message or ask_user."
        ),
        args_model=AskSecretArgs,
        modes=ALL_MODES,
        parallel_safe=False,
        timeout_s=86400.0,
        classify=_secret_action,
        run=run,
    )


def build_meta_tools() -> tuple[RegisteredTool, ...]:
    return (
        _finish_tool(),
        _ask_user_tool(),
        _ask_secret_tool(),
        _close_question_tool(),
        _notify_tool(),
        _react_tool(),
        _update_plan_tool(),
        _mark_plan_step_tool(),
        _use_tools_tool(),
    )
