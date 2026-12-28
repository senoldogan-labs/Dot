"""Policy vocabulary: how an action is described and what the policy may decide about it."""

from typing import Literal

from pydantic import Field

from dotagent.core.types import FrozenModel

Risk = Literal["safe", "low", "medium", "high"]

ActionKind = Literal[
    "read",
    "write",
    "shell",
    "network",
    "browser_read",
    "browser_navigate",
    "browser_input",
    "browser_click",
    "desktop_observe",
    "desktop_input",
    "app_control",
    "message",
    "schedule",
    "memory_read",
    "memory_write",
    "notes_write",
    "delegate",
    "meta",
    "mcp",
    "mcp_read",
]

Flag = Literal[
    "destructive",
    "financial",
    "credential",
    "system_settings",
    "privilege",
    "external_send",
    # A message sent for the owner: an email, a chat or text message, a reply or a forward (item 429). It comes with
    # external_send, and no rule of the owner's lets it through (``policy.engine.guard``).
    "message_send",
    "public_post",
    "social",
    "install",
    "secret_access",
    # A read the guard cannot tell from one of a protected location: a path with a part only the running line knows
    # that begins as one, or a command that reads every file under a folder that holds one (item 531). It is asked
    # about in every preset; a read the guard sees reach one is ``secret_access``, which is refused.
    "protected_read",
    "exfiltration",
    "outside_workspace",
    "persistence",
    "upload",
    # The action changes Dot's own files: what it loads and runs, or its emergency stop (item 398).
    "self_change",
    # The action fills a login of the owner's password manager into a page (item 493): the values never reach the
    # model, and the owner says yes to each fill in every mode but yolo (``policy.engine.vault_guard``). The action
    # that gives a chat a saved key (item 4079, ``ask_secret``) carries it too.
    "vault_fill",
    # The action puts a project's change live (item 850): a deploy to production, a merge of a pull request, a push
    # that names the main branch, as the shell guard reads their names. It asks the owner in a chat Dot opened on its
    # own initiative, in every mode but yolo (``policy.engine.initiative_guard``), and nowhere else.
    "release",
    # The action writes a job of launchd in the owner's ``~/Library/LaunchAgents`` (item 2646), or makes a login item
    # (item 3972): it starts at every login with the owner's rights, outside the sandbox. Every preset asks about it,
    # and a run that read outside content asks in the modes that ask even under a rule of the owner's that allows it
    # (item 3972). A yolo run and free mode waive the question as any other, and the silent review of a tainted yolo
    # run does not check it (``policy.engine._TAINT_CHECKED_FLAGS``): a check that can refuse there is the owner's
    # word to give.
    "launch_job",
    # The action changes a shell start file in the owner's home (item 3972): the shell runs it at every start with
    # the owner's rights, outside the sandbox. The presets answer it as a write in the home folder, and a run that
    # read outside content asks in the modes that ask even under an allow rule. A yolo run and free mode waive the
    # question, and the silent review of a tainted yolo run does not check it, as a launchd job's is not checked.
    "shell_start",
    # The action puts JavaScript into a browser's page by Apple events (item 4051): the page's own power, which can
    # press Pay past the owner's payment question, so it is refused in every mode, yolo and free mode included, and
    # no rule of the owner's lets it through (``policy.engine.page_script_guard``). A page of Dot's own browser is
    # worked with ``browser_eval``, where a script's press on a control that pays is stopped (item 2976), and a page
    # in another browser with the desktop tools, where the press is judged by its label.
    "page_script",
]

# The flags of an action that pays, sends a message or mail for the owner or posts in their name: what reaches other
# people in their name (item 860's class; since item 2069 yolo asks only the payment of it, and since item 2140 every
# run does, ``policy.engine.payment_guard``). A call of one that was cut while it ran may have been done, and a run that
# goes on could do it a second time (``agent.resume``, ``claude_code.cut``).
OUTWARD_FLAGS: frozenset[Flag] = frozenset({"financial", "message_send", "public_post"})

Preset = Literal["aggressive", "balanced", "cautious"]
# What the pace of a site counts an action as (:mod:`dotagent.policy.pace`).
PaceClass = Literal["public", "social"]
Verdict = Literal["allow", "ask", "handoff", "deny"]
DecisionSource = Literal[
    "auto_review",
    "mode",
    "own_files",
    "hard_stop",
    "guard",
    "vault",
    # The owner's answer to a sign-in card let its one fill go without asking again (item 4378).
    "card",
    "rule",
    "taint",
    "preset",
    "supervised",
    "pace",
    "spend",
    # The owner's question for a message, a post or a release in a chat of Dot's own initiative (item 850).
    "initiative",
    # The owner's question for a payment, in every run and every mode, free mode included (item 2140).
    "owner_asks",
    # A step of a run nobody started that reads or writes what its sandbox seals, refused in every mode (item 2026).
    "seal",
    # The owner's tap on the screen for a message, a post, a release or a deletion of a run started by voice, in every
    # mode, yolo and free mode included (item 2652).
    "voice",
    # The question a payment step already handed to the owner asks when they wrote their yes to it (item 2965).
    "payment_yes",
    # JavaScript put into a browser's page by Apple events, refused in every mode (item 4051).
    "page_script",
]

# Who answers a question the policy raised, strictest first: ``supervised`` the user, who is also asked before every
# change the policy lets through (item 398); ``ask`` the user (Dot Next calls it Auto-accept edits: edits and routine
# work run); ``auto`` a reviewer model (which can hand the question on to the user); ``yolo`` nobody: it asks nothing
# (item 443), the action is allowed and recorded with the reason it would have asked for. Money and credentials, a
# message or a post in the user's name (the guard, item 429), a pre-approved spend, a change of Dot's own files (item
# 398), and the secret stores and data sent out that the other modes refuse (item 433) are all waived there. A refusal
# that is no question stands: a research run's limit, and the secret that a run which read outside content would send
# out (item 525).
ApprovalMode = Literal["supervised", "ask", "auto", "yolo"]
APPROVALS_STRICTEST_FIRST: tuple[ApprovalMode, ...] = ("supervised", "ask", "auto", "yolo")
# What the agent's own question (``ask_user``) does in a run nobody can answer during it (``[agent] questions``,
# ``agent.progress.can_ask_user``): ``wait`` for the answer, or ``leave`` it for the user and go on. A run the user can
# answer chooses for each question (``tools.context.AskMode``, item 508).
QuestionMode = Literal["leave", "wait"]
# The answerer a question is routed to; ``waived`` means that nobody is asked.
Route = Literal["user", "reviewer", "waived"]

# Actions that only observe the world; research runs are limited to these. A research run may delegate because the
# run it starts is research as well: the run manager refuses anything wider.
READ_ONLY_KINDS: frozenset[ActionKind] = frozenset(
    {
        "read",
        "network",
        "browser_read",
        "browser_navigate",
        "desktop_observe",
        "memory_read",
        "mcp_read",
        "delegate",
        "meta",
    }
)

# What a research run may do: observe, and keep its own notes (the run's notes file, ``notes_write``) and memory notes
# (``memory_write``); nothing else of the world changes.
RESEARCH_KINDS: frozenset[ActionKind] = READ_ONLY_KINDS | {"notes_write", "memory_write"}

# Observations of content that third parties can author; they mark a run as carrying untrusted input.
TAINTING_KINDS: frozenset[ActionKind] = frozenset(
    {"network", "browser_read", "browser_navigate", "desktop_observe", "mcp", "mcp_read"}
)
# A stored run read content third parties can author when a tool result of it was of one of the kinds above or came
# over one of these channels (the loop knows it for sure; the store keeps the kind and the channel of every result).
OUTSIDE_CHANNELS: frozenset[str] = frozenset({"web", "browser"})

# Flags whose consequences reach beyond the machine, or beyond the run (persistence: what is remembered or scheduled
# shapes every later run; upload: what a command sends to a server, a push, a form, a remote copy; release: a project's
# change put live; install: software
# installed, or a script the line downloaded or a blob it decoded and runs, which stays on the Mac and runs with the
# owner's rights after the run); untrusted input must never trigger them silently.
TAINT_ESCALATION_FLAGS: frozenset[Flag] = frozenset(
    {
        "external_send",
        "message_send",
        "upload",
        "public_post",
        "social",
        "exfiltration",
        "financial",
        "credential",
        "privilege",
        "system_settings",
        "persistence",
        "install",
        # A project's change put live (a deploy, item 962): it reaches beyond the Mac as an upload does.
        "release",
        # A read that may reach a protected location (item 531): a rule of the owner's that allows it still asks once
        # the run has read untrusted content.
        "protected_read",
        # A job of launchd in the owner's home (item 3972): it stays on the Mac and runs at every login, beyond the
        # run, as what is remembered or scheduled does. The modes that ask ask a tainted run about it; yolo and free
        # mode meet no new question and no new check for it (``policy.engine._TAINT_CHECKED_FLAGS`` leaves it out).
        "launch_job",
        # A shell start file in the owner's home (item 3972), as a launchd job above: its own flag, not
        # ``persistence``, which the silent check of a tainted yolo run does take up.
        "shell_start",
    }
)


class Amount(FrozenModel):
    """Money as a page shows it: the number and the currency sign or code next to it."""

    value: float
    currency: str


class ActionInfo(FrozenModel):
    """A concrete action about to happen, as the policy sees it. ``amount`` is the money a payment step moves, when
    the page says it; every other action has none (the default stands for that, since only the browser's payment
    steps know an amount). ``changes`` are the files a command line changes or removes as far as it shows them (item
    305), which the runs at work at the same time keep to; only the lines of a shell, a terminal and a script name
    such files, so the default is none. ``bundle`` is the path an application resolves to now, when the tool resolved
    one (item 418): a call that names an application is checked again as it starts, and the application it found is the
    one it opens, not another put in its place meanwhile. ``body`` is the whole of what the step runs when the summary
    shows its start alone and the target is where it runs, not what (a page's script, item 985): the owner's rules and
    the review read it whole; every other action has none. ``reads`` are the files a step reads besides its target,
    which a run nobody started may not read where its sandbox seals them (item 2026). ``carried`` is what a command
    line's command is handed that deletes, writes or runs something (``ShellAssessment.carried``, item 3775), which a
    rule that names the command alone does not let through. ``bound`` is what the step was judged for that its
    summary and target do not hold whole (a login's id and sites, a note's words and tags), which the tool compares
    again as it runs (item 3711); it is neither shown nor recorded. ``said_harmless`` is whether an added MCP server
    says its tool only reads, or destroys nothing and reaches nothing outside (item 3736): Dot does not believe it, so
    every mode that asks asks, but a yolo run is not held up by the ``external_send`` Dot put on the step
    for want of proof. ``instead`` is what a run is told to do when the step is refused, where another way to the
    same end is open to it
    (item 4079: a yolo run that read outside content and the main model's check refused it; item 4214: the owner
    said no to a saved key, and ``replace=true`` asks for a new one). ``outside`` is whether the step's own words may
    be those of content third parties can author although the run's mark is cleared now (item 4266: a skill saved in a
    chat that read a page), so that yolo's check looks at it, with the switch of that check off too. ``on_site`` is
    whether every element the step acts on stands in a page of the site ``target`` names, none of them offering money
    (item 4371): only the tools that act on a page's elements say so, and only of what they read, so any other step
    stays false."""

    tool: str
    kind: ActionKind
    risk: Risk
    summary: str
    target: str
    flags: tuple[Flag, ...]
    amount: Amount | None = None
    changes: tuple[str, ...] = ()
    bundle: str | None = None
    body: str = ""
    # The files the step reads in Dot's own process besides its target (item 2026): a browser upload's, a web
    # tool's file sources; resolved, as the target of a read or a write is.
    reads: tuple[str, ...] = ()
    carried: tuple[str, ...] = ()
    bound: str = ""
    # Whether the step is the lone click of one element of the page the browser tool judged (item 2965): the only
    # kind of payment the owner may let Dot make itself; set by the tool that judged it, false for every other step.
    lone_click: bool = False
    # Whether the owner's answer to a sign-in card lets this fill go without asking again (item 4378): set by the tool
    # that fills, compared by nothing and written nowhere.
    granted: bool = Field(default=False, exclude=True)
    said_harmless: bool = False
    instead: str = ""
    outside: bool = False
    on_site: bool = False


class Decision(FrozenModel):
    verdict: Verdict
    source: DecisionSource
    reason: str
    rule_id: str | None
    # Whether a rule of the owner's asks them about the step, whatever source the question has (item 4371). The gate
    # sets it for a step on a site they may have given Dot a free hand on, as a guard that asks first hides the rule.
    rule_asks: bool = False
