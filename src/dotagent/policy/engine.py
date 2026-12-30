"""Decision engine: auto-review, run-mode gate, Dot's own files, hard stops, custom rules, presets and taint
escalation; Supervised's question before a change; and the route a question takes to its answerer."""

import asyncio
import fnmatch
import re
from collections.abc import Sequence

import regex

from dotagent.core.errors import ConfigError
from dotagent.policy.drafting import LETTING, with_commands_captured
from dotagent.policy.types import (
    RESEARCH_KINDS,
    TAINT_ESCALATION_FLAGS,
    ActionInfo,
    ActionKind,
    ApprovalMode,
    Decision,
    Flag,
    Preset,
    Route,
    Verdict,
)
from dotagent.store.models import Behavior, RuleRecord, RunMode

_DENY_FLAGS: frozenset[Flag] = frozenset({"secret_access", "exfiltration"})
# The longest an owner's rule may take to match one action (item 387); a usual pattern takes microseconds.
RULE_MATCH_TIMEOUT_S: float = 0.25
# Why an allowed action asks once untrusted content is in context; a yolo run reads it in the line of what it did.
_TAINT_REASON: str = "untrusted content is in context and this action reaches outside the Mac"
# Why a change of Dot's own files waits for the user (item 398).
_OWN_FILES_REASON: str = "only the user lets a run change Dot's own files"
# What Supervised lets through without a question: what only observes, and the run's own notes and memory notes, as a
# research run may keep them; a command only when the shell guard reads it as reading (``safe``).
_UNSUPERVISED_KINDS: frozenset[ActionKind] = RESEARCH_KINDS
# The run's own notes and memory notes, which shape later runs as well but are its own to keep, as in a research run.
_OWN_NOTE_KINDS: frozenset[ActionKind] = frozenset({"notes_write", "memory_write"})
_HARD_HANDOFF_FLAGS: frozenset[Flag] = frozenset({"financial", "credential"})
# What waits for the user's yes in every mode that asks, whatever their rules say (item 429): a message sent for them,
# a post in their name. A yolo run asks nothing and waives it (item 443).
_GUARD_FLAGS: frozenset[Flag] = frozenset({"message_send", "public_post"})
# A login filled from the owner's password manager (item 493), or a saved key given to a chat (item 4079), waits for the
# owner's own yes in every mode that asks, whatever their rules say, as a message does; and, as money and credentials,
# it is never the main model's to answer.
_VAULT_FLAGS: frozenset[Flag] = frozenset({"vault_fill"})
_VAULT_REASON: str = (
    "Dot asks before it fills a login from your vault or password manager, makes one or uses a saved key, whatever "
    "your rules say"
)
# The sources of a question that only the owner answers, whatever the approval mode: a payment within the caps they
# pre-approved (``spend``) among them, which the main model of ``auto`` answered before item 2140.
_OWNERS_SOURCES: frozenset[str] = frozenset(
    {"own_files", "vault", "initiative", "owner_asks", "spend", "voice", "payment_yes"}
)
# What the aggressive preset still asks about, though it acts without asking otherwise: the flags of what the owner is
# to decide, an install among them. Software an install puts on the Mac stays there and runs with the owner's rights
# after the run ended, and a download the line pipes into a shell or runs (item 523) carries the same flag: no preset
# lets one go unasked, as ``balanced`` and ``cautious`` already did not (item 2193). Nor a job written for launchd in
# the owner's home (``launch_job``, item 2646), which starts at every login outside the sandbox.
_AGGRESSIVE_ASK_FLAGS: frozenset[Flag] = frozenset(
    {"install", "privilege", "system_settings", "public_post", "external_send", "protected_read", "launch_job"}
)
_BALANCED_ASK_FLAGS: frozenset[Flag] = frozenset(
    {
        "destructive",
        "external_send",
        "public_post",
        "privilege",
        "system_settings",
        "install",
        "protected_read",
        "launch_job",
    }
)
_BEHAVIOR_VERDICT: dict[Behavior, Verdict] = {
    "allow": "allow",
    "preapproved": "allow",
    "ask": "ask",
    "handoff": "handoff",
}


def _intersect(info: ActionInfo, flags: frozenset[Flag]) -> list[Flag]:
    return [flag for flag in info.flags if flag in flags]


def auto_review(info: ActionInfo) -> Decision | None:
    """Always-on review: secret access and exfiltration are refused whatever the preset or rules say, in every mode but
    yolo, which waives it (:func:`waived_in_yolo`, item 433)."""
    hits: list[Flag] = _intersect(info, _DENY_FLAGS)
    if hits:
        return Decision(
            verdict="deny",
            source="auto_review",
            reason=f"auto-review refused this action ({', '.join(hits)}): {info.summary}",
            rule_id=None,
        )
    return None


def waived_in_yolo(info: ActionInfo) -> Decision:
    """What a yolo run makes of an action the always-on review refuses (:func:`auto_review`): the question it waives,
    which the record of the step keeps as its reason. Its verdict is a question, not a refusal — a yolo run's gate
    waives questions and raises refusals (item 443) — and only that gate ever sees it. The layers after the review
    still judge the step (:func:`decide_past_review`): a refusal among them stands, and the rest is theirs to do.

    What a yolo run asks nothing about is every layer that asks, hands off or refuses below the review (item 443, the
    owner's word of 2026-10-20): Dot's own files, credentials, a message or a post in the owner's name. A payment is
    the one exception, the owner's in every mode (:func:`payment_guard`, item 2140), which the gate never waives. Each
    other is waived with the reason it would have asked for, and the step's record keeps it. A
    refusal that is no question stays one: a research run's (``mode``). A rule of the owner's cannot refuse — its
    behaviours are allow, preapproved, ask and hand off — and the hand-off one asks for is waived with the rest."""
    return Decision(
        verdict="ask",
        source="auto_review",
        reason=f"every mode but yolo refuses this ({', '.join(_intersect(info, _DENY_FLAGS))})",
        rule_id=None,
    )


def mode_gate(info: ActionInfo, mode: RunMode) -> Decision | None:
    """Research runs may only observe and keep their own notes."""
    if mode == "research" and info.kind not in RESEARCH_KINDS:
        return Decision(
            verdict="deny",
            source="mode",
            reason=f"research runs only observe and keep notes; {info.kind} actions are not allowed",
            rule_id=None,
        )
    return None


def own_files(info: ActionInfo) -> Decision | None:
    """A change of Dot's own files (``self_change``: its code, plugins, skills and playbooks, or its emergency stop) is
    the user's to allow, in every approval mode but yolo (item 398): a question that never goes to the main model,
    and that no rule answers in the user's place. Allowed, the run makes the change itself."""
    if "self_change" in info.flags:
        return Decision(verdict="ask", source="own_files", reason=_OWN_FILES_REASON, rule_id=None)
    return None


def hard_stop(info: ActionInfo, allowance: Decision | None) -> Decision | None:
    """Money and credentials are the user's to handle, regardless of rules and in every mode that asks (item 429); a
    yolo run waives a credential (item 443), never a payment, which is the owner's in every mode (:func:`payment_guard`,
    item 2140). A payment step with a pre-approved ``allowance`` (:mod:`dotagent.policy.spend`) is not handed off for
    its money but asked, the owner's question all the same; a credential it also carries still stops it."""
    waived: frozenset[Flag] = frozenset({"financial"}) if allowance is not None else frozenset()
    hits: list[Flag] = [flag for flag in _intersect(info, _HARD_HANDOFF_FLAGS) if flag not in waived]
    if hits:
        return Decision(
            verdict="handoff",
            source="hard_stop",
            reason=f"{', '.join(hits)} actions are handed to the user: {info.summary}",
            rule_id=None,
        )
    return None


def guard(info: ActionInfo) -> Decision | None:
    """A message sent for the user, or a post in their name, waits for their yes in every mode that asks, and no rule
    of theirs lets it through (item 429): only a rule that hands it off is stricter (:func:`decide`). A yolo run asks
    nothing and waives it (item 443)."""
    hits: list[Flag] = _intersect(info, _GUARD_FLAGS)
    if not hits:
        return None
    return Decision(
        verdict="ask",
        source="guard",
        reason="Dot asks before a message or a post in your name, whatever your rules say",
        rule_id=None,
    )


# What waits for the owner in a chat Dot opened on its own initiative, in every mode that asks (item 850, the owner's
# word of 2026-10-30: "yolo yine bir şey sormasın ama … kritik durumlarda", of Dot's initiative alone): a message sent
# for them, a post in their name, a project's change put live. Yolo asks none of them since item 2069.
_INITIATIVE_FLAGS: frozenset[Flag] = frozenset({"message_send", "public_post", "release"})
_INITIATIVE_REASON: str = (
    "On its own initiative, Dot asks before it sends a message for you, posts in your name or puts a project's change "
    "live, in every mode but yolo"
)


def initiative_guard(info: ActionInfo) -> Decision | None:
    """The owner's question for a step of a chat Dot opened on its own initiative that sends a message for them, posts
    in their name or puts a project's change live (item 850), in every approval mode but yolo (item 2069), auto's
    included: never the main model's to answer, and no rule of theirs lets it through; a refusal or a hand-off stands
    (the gate, :meth:`dotagent.agent.gate.RunGate._decide_spent`). None for any other step."""
    if not _intersect(info, _INITIATIVE_FLAGS):
        return None
    return Decision(verdict="ask", source="initiative", reason=_INITIATIVE_REASON, rule_id=None)


# What waits for one tap of the owner's on the screen in a run started by voice, in every approval mode, yolo and free
# mode included (item 2652, the owner's word of 2026-12-05 on the red team's R1: the work a spoken request starts runs
# hands-free, but what reaches the world waits for their eyes): a message or mail sent for them, a post in their name, a
# project's change put live, a deletion. The microphone hears the room, a video's voice and a misheard sentence too.
_VOICE_FLAGS: frozenset[Flag] = frozenset({"message_send", "public_post", "release", "destructive"})
VOICE_REASON: str = (
    "A task you started by voice waits for your tap on the screen before it sends a message, posts, puts a change live "
    "or deletes, in every mode"
)


def voice_guard(info: ActionInfo) -> Decision | None:
    """The owner's question for a step of a run started by voice that sends a message for them, posts in their name,
    puts a project's change live or deletes (item 2652), in every approval mode and free mode: never waived, never a
    main model's to answer, never answered by voice; the owner's "Always allow" on such a card, never on a deletion's,
    answers the steps of its kind in that chat (item 4368, :mod:`dotagent.policy.chat_permits`); a refusal or a
    hand-off stands (the gate, :meth:`dotagent.agent.gate.RunGate._decide_spent`). None for any other step."""
    if not _intersect(info, _VOICE_FLAGS):
        return None
    return Decision(verdict="ask", source="voice", reason=VOICE_REASON, rule_id=None)


# What waits for the owner's own yes in every approval mode, free mode included, and in every run, a run nobody watches
# too (item 2140, the owner's word of 2026-11-28: every payment waits for their explicit approval, per transaction):
# a payment. Item 2069 asked it in yolo only in a chat the owner opened or one of Dot's own initiative, and free mode
# (item 922) not at all. It is also yolo's one ask (item 2069: "Yolo modda hiçbir şey sormasın, sadece ödeme işlerinde
# sorsun").
_PAYMENT_FLAGS: frozenset[Flag] = frozenset({"financial"})
PAYMENT_REASON: str = "Dot asks you before every payment, in every mode"


def payment_guard(info: ActionInfo) -> Decision | None:
    """The owner's question for a step that pays (item 2140), in every approval mode and free mode, in every run and
    chat: never waived, never the main model's to answer, and no rule of theirs or "don't ask again" lets it through;
    a refusal or a hand-off stands (the gate, :meth:`dotagent.agent.gate.RunGate._decide_spent`). A payment is handed
    to the owner by the money stop; one within the caps they pre-approved for its site is their question instead, whose
    yes lets Dot make that one payment (:mod:`dotagent.policy.spend`). None for any other step."""
    if not _intersect(info, _PAYMENT_FLAGS):
        return None
    return Decision(verdict="ask", source="owner_asks", reason=PAYMENT_REASON, rule_id=None)


# JavaScript put into a browser's page by Apple events (item 4051): the page's whole power in another browser,
# where no guard of Dot's stops a script's press on a control that pays (item 2976 stops it in Dot's own browser),
# so every payment would wait for nobody. It is a refusal, not a question: yolo and free mode waive questions, and
# the owner's yes to a script is not a yes to each payment it may make inside the page.
PAGE_SCRIPT_REASON: str = (
    "Dot does not put JavaScript into a browser's page by Apple events: a script there can press Pay past the "
    "owner's payment question. Write the browser's command plainly (its URL, title, tabs), or use browser_eval in "
    "Dot's browser, safari_eval or safari_act for a page in Safari, or desktop_act for one in another browser"
)


def page_script_guard(info: ActionInfo) -> Decision | None:
    """The refusal of a step that puts JavaScript into a browser's page by Apple events (item 4051), in every
    approval mode and free mode, and in every run: never waived, never a question, and no rule of the owner's lets
    it through. None for any other step."""
    if "page_script" not in info.flags:
        return None
    return Decision(verdict="deny", source="page_script", reason=PAGE_SCRIPT_REASON, rule_id=None)


def vault_guard(info: ActionInfo) -> Decision | None:
    """A login filled from the owner's password manager, or a saved key given to a chat (item 4079), waits for their yes
    in every mode that asks, and no rule of theirs lets it through (item 493): only a rule that hands it off is
    stricter. A yolo run asks nothing and waives it (item 443); in ``auto`` the owner answers it, not the main model
    (:func:`route_for`)."""
    if not _intersect(info, _VAULT_FLAGS):
        return None
    return Decision(verdict="ask", source="vault", reason=_VAULT_REASON, rule_id=None)


def card_granted(decision: Decision, info: ActionInfo, rules: list[RuleRecord], weighed: ActionInfo | None) -> Decision:
    """``decision`` for a fill the owner's answer to a sign-in card already allowed (``info.granted``, item 4378): the
    vault's question is not asked again, but where a rule of theirs asks there it still is (a rule that hands the step
    off decided before, :func:`decide`). Any other decision stands. For a run in ``ask`` or ``auto``, which the gate
    tells apart."""
    if not info.granted or decision.source != "vault":
        return decision
    rule: RuleRecord | None = match_rule(info if weighed is None else weighed, rules)
    if rule is not None and rule.behavior not in LETTING:
        return decision
    reason: str = "the owner typed this login on a card for this fill"
    return Decision(verdict="allow", source="card", reason=reason, rule_id=None)


def haystack_of(info: ActionInfo) -> str:
    """What a rule's regular expression is searched in for the action: its summary, a line break and its target, and
    the whole of what it runs when the summary shows its start alone (a page's script, item 985)."""
    return f"{info.summary}\n{info.target}" + (f"\n{info.body}" if info.body else "")


# The tools of Dot's Chrome that do what those of the owner's Safari do. A rule that stops or asks at one of them holds
# for its twin too (item 4093); one that lets it through says nothing of the owner's own sessions. A call that sets what
# a schedule runs first is one of ``schedule_change`` under the name it had (item 4384), so a stop there holds for it;
# one that rewrites what a schedule does is that tool's too, and does what ``schedule_create`` does (item 4443).
_STOPPED_WITH: dict[str, tuple[str, ...]] = {
    "safari_open": ("browser_open",),
    "safari_read": ("browser_snapshot",),
    "safari_act": ("browser_act",),
    "safari_eval": ("browser_eval",),
    "schedule_watch": ("schedule_change",),
    "schedule_goal": ("schedule_change", "schedule_create"),
}


def _names_the_tool(rule: RuleRecord, tool: str) -> bool:
    if fnmatch.fnmatchcase(tool, rule.tool_glob):
        return True
    twins: tuple[str, ...] = () if rule.behavior in ("allow", "preapproved") else _STOPPED_WITH.get(tool, ())
    return any(fnmatch.fnmatchcase(twin, rule.tool_glob) for twin in twins)


def rule_fits(rule: RuleRecord, tool: str, haystack: str) -> bool:
    """Whether ``rule`` fits a call of ``tool`` whose summary and target are ``haystack`` (:func:`haystack_of`): it is
    enabled, its tool pattern matches the tool, and its expression, when it has one, is found in the haystack. An
    expression that cannot be read, or takes longer than :data:`RULE_MATCH_TIMEOUT_S`, is a :class:`ConfigError`."""
    if not rule.enabled or not _names_the_tool(rule, tool):
        return False
    return rule.match_regex == "" or _searched(rule, rule.match_regex, haystack) is not None


def _searched(rule: RuleRecord, pattern: str, haystack: str) -> regex.Match[str] | None:
    """Where ``pattern``, the expression of ``rule``, is found in ``haystack``; a :class:`ConfigError` when it cannot be
    read or takes longer than :data:`RULE_MATCH_TIMEOUT_S`."""
    try:
        return regex.search(pattern, haystack, regex.IGNORECASE, timeout=RULE_MATCH_TIMEOUT_S)
    except regex.error as exc:
        raise ConfigError(
            "stored rule has an invalid regular expression",
            {"rule_id": rule.id, "regex": rule.match_regex, "error": str(exc)},
        ) from exc
    except TimeoutError as exc:
        # A pattern that backtracks for long would hold the daemon's event loop, and every page and stream with it, as
        # long as it runs (item 387): it is stopped and the action refused as for a rule that cannot be read, rather
        # than passed over, which could let an action through that the rule stops.
        raise ConfigError(
            "stored rule's regular expression takes too long to match",
            {"rule_id": rule.id, "regex": rule.match_regex, "timeout_s": RULE_MATCH_TIMEOUT_S},
        ) from exc


def ruling_rule(tool: str, haystack: str, rules: Sequence[RuleRecord]) -> RuleRecord | None:
    """The rule of ``rules`` that decides a call of ``tool`` whose summary and target are ``haystack`` (item 481): a
    rule that hands the step to the owner decides wherever it stands, the first of them by position when two fit;
    any other answer is the first rule by position that fits (:func:`rule_fits`). Once a rule fits, only the rules
    after it that hand off are read: one of another answer could not decide, and its expression is not matched."""
    first: RuleRecord | None = None
    for rule in sorted(rules, key=lambda candidate: candidate.position):
        if first is not None and rule.behavior != "handoff":
            continue
        if not rule_fits(rule, tool, haystack):
            continue
        if rule.behavior == "handoff":
            return rule
        first = rule
    return first


def match_rule(info: ActionInfo, rules: Sequence[RuleRecord]) -> RuleRecord | None:
    """The rule of the owner's that decides the action (:func:`ruling_rule`), None when none fits it. A rule that lets
    Dot run a command does not decide a line in which that command is handed something it does not name (item 3775)."""
    haystack: str = haystack_of(info)
    if not info.carried:
        return ruling_rule(info.tool, haystack, rules)
    return ruling_rule(info.tool, haystack, [rule for rule in rules if not _names_too_little(rule, info, haystack)])


def _names_too_little(rule: RuleRecord, info: ActionInfo, haystack: str) -> bool:
    """Whether ``rule`` lets Dot run a command by its name, with whatever arguments follow, and one of what the command
    is handed that deletes, writes or runs something (``info.carried``) is among those arguments, not among the rule's
    words: "let Dot run find" says nothing of ``find ~/Documents -exec rm -rf {} +``, while "let Dot run find . -delete"
    does. Only the pattern Dot writes from the owner's words is held to this (:func:`with_commands_captured`)."""
    if rule.behavior not in LETTING or not rule.enabled or not fnmatch.fnmatchcase(info.tool, rule.tool_glob):
        return False
    pattern: str | None = with_commands_captured(rule.match_regex)
    found: regex.Match[str] | None = None if pattern is None else _searched(rule, pattern, haystack)
    if found is None:
        return False
    named: str = found.group(1)
    return any(re.search(rf"(?<![\w-]){re.escape(given)}(?![\w-])", named) is None for given in info.carried)


def _handed_off(rule: RuleRecord) -> Decision:
    """The decision of a rule of the owner's that hands the action off."""
    return Decision(verdict="handoff", source="rule", reason=rule.description or f"rule {rule.id}", rule_id=rule.id)


def preset_verdict(preset: Preset, info: ActionInfo) -> tuple[Verdict, str]:
    """What the selected preset does with an action nothing else decided."""
    if preset == "cautious":
        if info.risk == "safe":
            return "allow", "read-only"
        return "ask", "cautious preset asks before anything that is not read-only"
    if preset == "balanced":
        hits: list[Flag] = _intersect(info, _BALANCED_ASK_FLAGS)
        leaves_workspace: bool = "outside_workspace" in info.flags and info.kind in ("write", "shell")
        if info.risk == "high" or hits or leaves_workspace:
            reason: str = ", ".join(hits) if hits else ("outside the workspace" if leaves_workspace else "high risk")
            return "ask", f"balanced preset asks for: {reason}"
        return "allow", "within balanced limits"
    destructive_outside: bool = "destructive" in info.flags and "outside_workspace" in info.flags
    aggressive_hits: list[Flag] = _intersect(info, _AGGRESSIVE_ASK_FLAGS)
    if aggressive_hits or destructive_outside:
        names: list[str] = [*aggressive_hits, *(["destructive outside the workspace"] if destructive_outside else [])]
        return "ask", f"aggressive preset still asks for: {', '.join(names)}"
    return "allow", "aggressive preset"


def _escalates_on_taint(info: ActionInfo) -> bool:
    return bool(_intersect(info, TAINT_ESCALATION_FLAGS))


# What a yolo run that read outside content has the main model check before it does it (item 525): what an
# instruction planted in a page, a mail or a tool's answer is after. It reaches beyond the Mac or the run, reads a
# secret, installs, changes Dot's own files or fills a login. A follow or a like (``social``) is left to the pace of
# its site, as it is small and a feed's run makes many. A job of launchd (``launch_job``) and a shell start file
# (``shell_start``, item 3972) are left out too, though they escalate in the modes that ask: this check can refuse a
# step, and a refusal yolo and free mode did not meet before is the owner's word to give. Until then, as before.
_TAINT_CHECKED_FLAGS: frozenset[Flag] = (
    (TAINT_ESCALATION_FLAGS - {"social", "launch_job", "shell_start"})
    | _DENY_FLAGS
    | {
        "install",
        "self_change",
        "vault_fill",
    }
)


def checked_when_tainted(info: ActionInfo) -> bool:
    """Whether a yolo run that read outside content has the main model check ``info`` before it does it (item 525):
    a step of :data:`_TAINT_CHECKED_FLAGS`, or one that deletes outside the workspace. Not a call of an added MCP
    server's tool that it says only reads or has no effect outside (``said_harmless``, item 3736), when its name and
    words show nothing else: a yolo run made those calls unchecked before Dot stopped believing such a server, and a
    check before each of them would slow it down."""
    if info.said_harmless and info.flags == ("external_send",):
        return False
    destructive_outside: bool = "destructive" in info.flags and "outside_workspace" in info.flags
    return destructive_outside or bool(_intersect(info, _TAINT_CHECKED_FLAGS))


def decide(
    info: ActionInfo,
    mode: RunMode,
    tainted: bool,
    preset: Preset,
    rules: list[RuleRecord],
    allowance: Decision | None,
    weighed: ActionInfo | None = None,
) -> Decision:
    """Combine every policy layer into one decision, strictest layer first: the always-on review, then the layers after
    it (:func:`decide_past_review`)."""
    refusal: Decision | None = auto_review(info)
    if refusal is not None:
        return refusal
    return decide_past_review(info, mode, tainted, preset, rules, allowance, weighed)


def decide_past_review(
    info: ActionInfo,
    mode: RunMode,
    tainted: bool,
    preset: Preset,
    rules: list[RuleRecord],
    allowance: Decision | None,
    weighed: ActionInfo | None = None,
) -> Decision:
    """Every policy layer after the always-on review, strictest first: all of :func:`decide` but the review, which a
    yolo run waives (item 433). ``allowance`` is the question a pre-approved spend asks instead of the money hand-off
    (:mod:`dotagent.policy.spend`), ``None`` for any other action; it takes the hand-off's place, and only a rule of the
    owner's that hands the step off is stricter (item 385): the allowance stands in for the money hand-off, not for the
    owner's rules. ``weighed`` is the action as the run and the page wrote it, when a tool masked ``info`` (the values
    a login filled, item 621): the owner's rules are matched against it, so that a rule fits a step alike whether or
    not a word in it is the password, and every reason and record is of ``info``."""
    gated: Decision | None = mode_gate(info, mode) or page_script_guard(info)
    if gated is not None:
        return gated
    own: Decision | None = own_files(info)
    if own is not None:
        return own
    stopped: Decision | None = hard_stop(info, allowance)
    if stopped is not None:
        return stopped
    rule: RuleRecord | None = match_rule(info if weighed is None else weighed, rules)
    guarded: Decision | None = guard(info) or vault_guard(info)
    if guarded is not None:
        return _handed_off(rule) if rule is not None and rule.behavior == "handoff" else guarded
    if allowance is not None:
        if rule is not None and rule.behavior == "handoff":
            return _handed_off(rule)
        return allowance
    if rule is not None:
        verdict: Verdict = _BEHAVIOR_VERDICT[rule.behavior]
        if verdict == "allow" and rule.behavior == "allow" and tainted and _escalates_on_taint(info):
            return Decision(
                verdict="ask",
                source="taint",
                reason=_TAINT_REASON,
                rule_id=rule.id,
            )
        return Decision(verdict=verdict, source="rule", reason=rule.description or f"rule {rule.id}", rule_id=rule.id)
    preset_choice, reason = preset_verdict(preset, info)
    if preset_choice == "allow" and tainted and _escalates_on_taint(info):
        return Decision(
            verdict="ask",
            source="taint",
            reason=_TAINT_REASON,
            rule_id=None,
        )
    return Decision(verdict=preset_choice, source="preset", reason=reason, rule_id=None)


async def decide_off_loop(
    info: ActionInfo,
    mode: RunMode,
    tainted: bool,
    preset: Preset,
    rules: list[RuleRecord],
    allowance: Decision | None,
    weighed: ActionInfo | None = None,
) -> Decision:
    """:func:`decide` judged off the event loop (item 3498), for a caller on the daemon's loop: reading the owner's
    rules matches each expression for up to :data:`RULE_MATCH_TIMEOUT_S`, and several slow ones that do not fit held
    the loop, and every page and stream with it, for their whole walk. The judging is pure, so it runs whole in a
    worker thread; its order, its decision, the per-pattern cap and the refusal of a rule that takes too long are
    :func:`decide`'s own. With no rules there is no expression to match, and it is judged where it stands."""
    if not rules:
        return decide(info, mode, tainted, preset, rules, allowance, weighed)
    return await asyncio.to_thread(decide, info, mode, tainted, preset, rules, allowance, weighed)


async def decide_past_review_off_loop(
    info: ActionInfo,
    mode: RunMode,
    tainted: bool,
    preset: Preset,
    rules: list[RuleRecord],
    allowance: Decision | None,
    weighed: ActionInfo | None = None,
) -> Decision:
    """:func:`decide_past_review` judged off the event loop, as :func:`decide_off_loop` judges :func:`decide`
    (item 3498)."""
    if not rules:
        return decide_past_review(info, mode, tainted, preset, rules, allowance, weighed)
    return await asyncio.to_thread(decide_past_review, info, mode, tainted, preset, rules, allowance, weighed)


def changes_something(info: ActionInfo) -> bool:
    """Whether Supervised asks before the action (item 398): it changes a file, runs a command that does more than
    read, types or clicks in a page or an app, sends a message, calls a tool of an MCP server, or shapes later runs
    (``persistence``: a schedule, a lasting teammate, a campaign's targets, ledger or next session), but for the run's
    own notes and memory notes."""
    if info.kind == "shell":
        return info.risk != "safe"
    if "persistence" in info.flags and info.kind not in _OWN_NOTE_KINDS:
        return True
    return info.kind not in _UNSUPERVISED_KINDS


def supervised(decision: Decision, info: ActionInfo) -> Decision:
    """What a run in Supervised makes of ``decision`` (item 398): an action the preset lets through still asks the user
    when it changes something (:func:`changes_something`). A rule of the user that allows the action stands, as the
    user's own answer."""
    if decision.verdict != "allow" or decision.source != "preset" or not changes_something(info):
        return decision
    return Decision(verdict="ask", source="supervised", reason="Supervised asks before every change", rule_id=None)


def route_for(decision: Decision, mode: ApprovalMode) -> Route:
    """Who answers a question the engine raised. A hand-off is the user's: money and credentials never go to a
    reviewer, and neither does a change of Dot's own files (item 398) nor a payment within its pre-approved caps (item
    2140). A plain question follows the mode: its
    reviewer in ``auto``, and the user otherwise; a login filled from the password manager is the user's in every mode
    (item 493). A yolo run asks nothing (item 443), so no question of its comes here."""
    if mode == "yolo":
        # What the engine answers for a yolo question, and what its tests read; the gate never asks it one, because it
        # waives every question before this (:meth:`dotagent.agent.gate.RunGate._authorize_decision`, item 443).
        return "waived"
    if decision.verdict == "handoff" or decision.source in _OWNERS_SOURCES:
        return "user"
    return "reviewer" if mode == "auto" else "user"


def approval_severity(info: ActionInfo) -> str:
    return "high" if info.risk == "high" or info.flags else info.risk
