"""Tool groups: the tools of a run come in groups, and a run whose tools are grouped starts with only some of them on.

The core group holds what most runs need: the files, the shell, the web, searching and saving notes, delegation,
skills and the meta tools (the plan, questions, finish). The other groups are named after what they
reach: ``browser`` (Chrome), ``desktop`` (the Mac's applications and AppleScript), ``safari`` (the owner's own
Safari), ``schedule`` (goals that run later), ``pages`` (pages of
HTML shown in the conversation), ``drafts`` (an email or a message for the owner to send), ``accounts`` (the mail and
calendars of the accounts the owner signed in, and drafts in their mailboxes), ``phone_app`` (the calendars, location
and contacts of the owner's iPhone through Dot Next) and one group per MCP server, ``mcp__<server>``. Which groups are
on is up to the loop; everything here is pure.
"""

from collections.abc import Mapping, Sequence

from dotagent.core.types import JsonObject
from dotagent.llm.types import Message, ToolSpec
from dotagent.mcp.naming import PREFIX
from dotagent.mcp.types import McpPurpose

CORE_GROUP: str = "core"
# The browser tools, which Settings › Access › Browser can keep from every run (item 354).
BROWSER_GROUP: str = "browser"
# The owner's Safari (item 2841), apart from the Mac's applications.
SAFARI_GROUP: str = "safari"
# The mail and calendar tools (item 424), a run's only when the owner signed an account in.
ACCOUNTS_GROUP: str = "accounts"
# Dot's own list (item 715), on from the start of a run of its own initiative (item 912).
TODOS_GROUP: str = "todos"
# The Dot Next app's calendars, location (item 2051) and contacts (item 2621), a run's only while Dot Next is open
# (item 2127).
PHONE_APP_GROUP: str = "phone_app"
# Handing a reply to the chat that sent the mail (item 926), on from the start of a schedule's and a watcher's run.
REPLIES_GROUP: str = "replies"

# The groups whose tools share a name prefix. A tool with none of these prefixes is in its group of _GROUP_OF_TOOL, or
# in core.
_PREFIX_GROUPS: tuple[tuple[str, str], ...] = (
    ("browser_", BROWSER_GROUP),
    ("desktop_", "desktop"),
    # The owner's own Safari, driven in its pages through AppleScript (item 1959); a group of its own (item 2841), so a
    # task in Safari does not carry the Mac's schemas and a task on the Mac does not carry Safari's.
    ("safari_", SAFARI_GROUP),
    ("schedule_", "schedule"),
    ("terminal_", "terminal"),
    # The mail and the calendars of the accounts the owner signed in (item 424).
    ("mail_", ACCOUNTS_GROUP),
    ("calendar_", ACCOUNTS_GROUP),
)
_GROUP_OF_TOOL: dict[str, str] = {
    "apple_script": "desktop",
    # A draft is rare, and its card in the conversation is the whole of it (item 314).
    "draft_message": "drafts",
    # Making a teammate is rare (item 99); the core group stays about a third of the tool definitions.
    "create_agent": "team",
    "create_team": "team",
    # What the other agents do now, and reading one's chat (item 890).
    "agents_now": "chats",
    "read_agent_chat": "chats",
    # The chats of this Mac, found and read by id (item 953).
    "chats": "chats",
    "read_chat": "chats",
    # What was said in any chat, found by its words (item 1740).
    "search_chats": "chats",
    "send_to_chat": "chats",
    "show_page": "pages",
    "show_cards": "pages",
    # A picture drawn or generated and saved as a PNG (item 1969): rare, asked for, so out of core.
    "generate_image": "images",
    "track_coding_work": "worktree",
    # The owner's saved contact details (item 621).
    "vault_contacts": "vault",
    # The Dot Next app on the owner's iPhone (item 2051): its calendars, location and contacts.
    "phone_calendar_events": PHONE_APP_GROUP,
    "phone_location": PHONE_APP_GROUP,
    "phone_contacts_search": PHONE_APP_GROUP,
    # Dot's own list of work for later (item 715).
    "pass_reply": REPLIES_GROUP,
    "todo_add": TODOS_GROUP,
    "todo_drop": TODOS_GROUP,
    # The public face of a site, the ports of the owner's own (item 776), and the forms of that host (item 781).
    "recon": "recon",
    "security_scan": "recon",
    # A program's scope a run registers itself, and the scopes held (item 2215).
    "scope_add": "recon",
    "scope_list": "recon",
    # ``wait_until`` (item 887) is core since item 2262: out of it, no run of the owner's turned its group on and they
    # slept instead (61 ``sleep N`` commands, 9,027 s, in 15 runs of 11-29..30; ``wait_until`` 0 times).
    # A skill of the owner's words in a chat (item 893): rare, asked for, so out of core.
    "skill_save": "skills",
    # A video of the Mac or of a link, seen and heard (item 1212).
    "watch_video": "video",
    # The list judge and the one-time code of a message: each only offered once configured, and used by few runs,
    # so neither costs every run its schema in core (item 2769).
    "judge_items": "judge",
    "code_fetch": "codes",
}
_PURPOSES: dict[str, str] = {
    "worktree": "link the coding run to its Git worktree and pull request",
    "browser": "Chrome, for pages that need JavaScript, a log-in or clicking",
    PHONE_APP_GROUP: (
        "the owner's iPhone through the Dot Next app, open on it now: its calendars, with every account the phone "
        "syncs, its place and its contacts"
    ),
    "desktop": "the Mac's applications, windows, clipboard and AppleScript; the deep-os skill maps its settings "
    "and the owner's Reminders, Notes, Contacts, Messages, Shortcuts and Spotlight to their commands",
    SAFARI_GROUP: "the owner's own Safari, where they are signed in: open a page, read it and act on it",
    "schedule": "goals that run later, once or on a cron expression",
    "terminal": "programs that ask questions, REPLs and servers that stay up, on a terminal of their own",
    "drafts": "an email or a message you write for the owner, who sends it from the conversation",
    "team": "making a lasting teammate agent for a role the work needs again or in parallel",
    "chats": (
        "what the other agents do now, reading one's chat to help it, finding and reading any chat or what was said "
        "in it"
    ),
    "replies": "handing a reply to a mail Dot sent to the chat that sent it, where that work goes on",
    "pages": "showing structured cards or HTML in the conversation",
    "images": "making a picture as a PNG: drawn from an SVG or HTML you write, or a photo from Google's picture model",
    "accounts": "the owner's mail and calendars in the Google and Microsoft accounts they signed in",
    "vault": "the owner's saved contact details (name, address, phone, email) to type into forms",
    "todos": "your own list of work to do for the owner later, on your own while the Mac is idle",
    "skills": "saving how the owner tells you to do a kind of work as a skill, so later runs do it the same way",
    "video": "watching a video file or a video link: frames of what it shows and a transcript of what is said",
    "judge": "have a small typed model answer one question about every item of a list and rank it",
    "codes": "the one-time code of the newest message in the owner's Mail or Messages, for a sign-in that asks for one",
    "recon": (
        "a site or host you own, or one a bug bounty scope lets you test: addresses, TLS, headers, technology, open "
        "ports and a form's payload check"
    ),
}
# What one tool adds to its group's purpose, told only to a run that has the tool (item 4100): by group, the tool and
# its words.
_PURPOSE_WITH: dict[str, tuple[str, str]] = {
    "chats": ("send_to_chat", ", and a note to the run at work in one"),
    "recon": ("scope_add", ", and registering a program's scope from its page"),
}
# A group's line in the prompt names this many of its tools at most and says how many more there are.
LISTED_TOOLS: int = 16


def group_of(tool: str) -> str:
    """The group of the tool named ``tool``. MCP server names have no underscore, so the server of an MCP tool is what
    comes between its prefix and the next ``__``."""
    if tool.startswith(PREFIX):
        return PREFIX + tool.removeprefix(PREFIX).split("__", 1)[0]
    named: str | None = _GROUP_OF_TOOL.get(tool)
    if named is not None:
        return named
    return next((group for prefix, group in _PREFIX_GROUPS if tool.startswith(prefix)), CORE_GROUP)


def groups_of(tools: Sequence[str]) -> tuple[str, ...]:
    """The groups of ``tools`` other than core, in the order of their first tool."""
    return tuple(dict.fromkeys(group for group in map(group_of, tools) if group != CORE_GROUP))


def _plain(name: str) -> str:
    """A group's name as a model may write it: with or without the mark of an MCP server, with ``-`` or ``_``."""
    return name.strip().lower().removeprefix(PREFIX).replace("_", "-")


def asked_group(asked: str, tools: Sequence[str]) -> str | None:
    """The group of ``tools`` that ``asked`` means (item 3958): a group's name, the name of a tool in one, an MCP
    server's name without its mark, or the one group whose name holds ``asked``; ``None`` when it is none or could be
    several. In two weeks of the owner's runs 6 of 31 calls of use_tools failed, each on an MCP server's group: written
    without ``mcp__``, with ``_`` for ``-``, cut short, or as a tool of it."""
    groups: tuple[str, ...] = (CORE_GROUP, *groups_of(tools))
    if asked in groups:
        return asked
    named: str | None = next((tool for tool in tools if tool.lower() == asked.lower()), None)
    if named is not None:
        return group_of(named)
    plain: str = _plain(asked)
    same: list[str] = [group for group in groups if _plain(group) == plain]
    close: list[str] = same or [group for group in groups if len(plain) >= 4 and plain in _plain(group)]
    return close[0] if len(close) == 1 else None


def tools_in(tools: Sequence[str], group: str) -> tuple[str, ...]:
    """The tools of ``tools`` that are in ``group``."""
    return tuple(tool for tool in tools if group_of(tool) == group)


def _purpose(group: str, tools: Sequence[str], purposes: Mapping[str, McpPurpose]) -> str:
    """What a group is for, as far as ``tools``, the run's own of it, go (:data:`_PURPOSE_WITH`). An MCP server's group
    names the server, and says what it is for when it has a purpose (item 659): the owner's or Dot's words stand as
    they are, the server's own words stand in quotes as its claim, which the instructions say to weigh and not to
    obey."""
    if group.startswith(PREFIX):
        named: str = f"the tools of the MCP server {group.removeprefix(PREFIX)}"
        purpose: McpPurpose | None = purposes.get(group)
        if purpose is None:
            return named
        if purpose.claimed:
            return f'{named}, which describes itself as "{purpose.text}"'
        return f"{named}: {purpose.text.rstrip('. ')}"
    needed, words = _PURPOSE_WITH.get(group, ("", ""))
    return _PURPOSES[group] + (words if needed in tools else "")


def _listed(tools: Sequence[str]) -> str:
    more: int = len(tools) - LISTED_TOOLS
    shown: str = ", ".join(tools[:LISTED_TOOLS])
    return shown if more <= 0 else f"{shown} and {more} more"


def group_lines(tools: Sequence[str], purposes: Mapping[str, McpPurpose] | None = None) -> tuple[str, ...]:
    """One line for each group of ``tools`` other than core: its name, what it is for and its tools, the first
    LISTED_TOOLS of them in the order of ``tools`` (:func:`dotagent.help.listed.tools_in_order` puts first those of a
    bigger group that fit the run's goal). ``purposes`` say what the MCP servers' groups are for, by group (item
    659)."""
    said: Mapping[str, McpPurpose] = purposes or {}
    held: dict[str, tuple[str, ...]] = {group: tools_in(tools, group) for group in groups_of(tools)}
    return tuple(f"- {group}: {_purpose(group, own, said)} ({_listed(own)})" for group, own in held.items())


def quotes_a_server(tools: Sequence[str], purposes: Mapping[str, McpPurpose] | None) -> bool:
    """Whether a line of :func:`group_lines` for ``tools`` quotes what an MCP server says of itself."""
    said: Mapping[str, McpPurpose] = purposes or {}
    return any(group in said and said[group].claimed for group in groups_of(tools))


def used_groups(history: Sequence[Message]) -> frozenset[str]:
    """The groups of the tools that the model called in ``history``."""
    return frozenset(group_of(call.name) for message in history for call in message.tool_calls)


def offered_specs(specs: Sequence[ToolSpec], on: frozenset[str]) -> tuple[ToolSpec, ...]:
    """The specs of ``specs`` whose group is on."""
    return tuple(spec for spec in specs if group_of(spec.name) in on)


def hidden_tools(specs: Sequence[ToolSpec], on: frozenset[str]) -> dict[str, str]:
    """The tools of ``specs`` whose group is off, each with its group."""
    return {spec.name: group_of(spec.name) for spec in specs if group_of(spec.name) not in on}


# The event that says which tool groups a run has on: at step 0, and at each step that turned one on.
GROUPS_EVENT: str = "tool_groups"


def groups_event(
    step: int, groups: Sequence[str], on: frozenset[str], turned_on: Sequence[str], reason: str
) -> JsonObject:
    """The ``tool_groups`` event: at step 0 the groups a run starts with and ``reason``, the reason its tools are
    grouped; later the groups a step turned on (``reason`` is then empty). ``groups`` are all the groups of the run,
    core first."""
    return {
        "step": step,
        "on": [group for group in groups if group in on],
        "off": [group for group in groups if group not in on],
        "turned_on": list(turned_on),
        "reason": reason,
    }
