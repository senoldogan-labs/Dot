"""Bot templates written for Grok Bot, read into Dot's terms (items 2286 and 2287): a profile in Markdown (with or
without YAML front matter, as awesome-grokbot's ``PROFILE.md``), a ``template.yaml`` of grok-bot-templates' form,
plain instructions, or the file a bot of Dot was shared as (item 3941). What comes out is a draft of a bot:
a name, a role line, the instructions, what it never does, the
tools it may use and what it needs of the Mac, and nothing is made until the owner saves it.

The words are third-party text. A draft names its tools, so a bot made from it never has more than its job leans on
(a shared bot's file names its own, which the form lists):
the files, notes and drafting every template names, the web when its words read the web, Dot's Chrome for a service
Dot reaches only there (Slack, X, LinkedIn, Reddit), and the owner's signed-in mail and calendar for Gmail and Google
Calendar. A service Dot reaches as a connector (GitHub, Notion, Google Drive) names no tool: a run reaches it when the
owner picks that connector for a message, and ``needs`` says so. The owner widens the tools on the form when they want
to. What only Grok Bot does (its shared cloud computer, its Share as Template) is left out of the words."""

import hashlib
import json
import re
from collections.abc import Sequence
from typing import Final
from urllib.parse import SplitResult, unquote, urlsplit, urlunsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from dotagent.agent.templates import (
    BROWSER_TOOLS,
    DRAFTS_ONLY,
    MAILBOX_TOOLS,
    TEXT_TOOLS,
    WEB_TOOLS,
    AgentFile,
    AgentTemplate,
)
from dotagent.core.errors import InvalidValueError
from dotagent.core.text import redact_known
from dotagent.core.types import FrozenModel
from dotagent.store.models import REFUSES_CHARS, AgentLook, CharacterColour, CharacterExpression, CharacterShape

# The longest text an import reads, and the longest instructions a draft keeps (an agent's, ``AgentRequest``).
MOST_PROFILE_CHARS: Final[int] = 100_000
MOST_INSTRUCTION_CHARS: Final[int] = 50_000
# A role is one line on a card (``AgentRequest``), a name at most 60 characters.
_ROLE_CHARS: Final[int] = 120
_NAME_CHARS: Final[int] = 60
# One line of what a bot never does.
_REFUSE_LINE_CHARS: Final[int] = 200

# The categories the gallery groups the catalogue by, in its order; a source's own category is read into one of them.
CATEGORIES: Final[tuple[str, ...]] = (
    "productivity",
    "sales",
    "marketing",
    "support",
    "operations",
    "product",
    "engineering",
    "research",
    "personal",
)
_CATEGORY_OF: Final[dict[str, str]] = {
    "creator": "marketing",
    "development": "engineering",
    "finance": "operations",
    "legal": "operations",
    "ops": "operations",
}

# The services a profile names and how Dot reaches each: the tools that reach it, and what the card says it needs.
_MAIL: Final[str] = "signed in to Dot"
_CHROME: Final[str] = "in Dot's Chrome, signed in"
_CONNECTOR: Final[str] = "connected to Dot"
_SERVICES: Final[dict[str, tuple[tuple[str, ...], str]]] = {
    "gmail": (MAILBOX_TOOLS, _MAIL),
    "google calendar": (("calendar_events",), _MAIL),
    "slack": (BROWSER_TOOLS, _CHROME),
    "x": (BROWSER_TOOLS, _CHROME),
    "linkedin": (BROWSER_TOOLS, _CHROME),
    "reddit": (BROWSER_TOOLS, _CHROME),
    "github": ((), _CONNECTOR),
    "notion": ((), _CONNECTOR),
    "google drive": ((), _CONNECTOR),
    "google docs": ((), _CONNECTOR),
    "stripe": ((), _CONNECTOR),
}
# Words that say a job reads the web: its instructions then name the web tools.
_READS_THE_WEB: Final[re.Pattern[str]] = re.compile(
    r"\b(web|website|websites|site|sites|url|urls|online|internet|search|articles?|blog|news|public|pricing pages?|"
    r"changelogs?|links?)\b",
    re.IGNORECASE,
)

# What only Grok Bot has, said in Dot's words; a section of only Grok Bot's is left out whole.
_GROK_WORDS: Final[tuple[tuple[re.Pattern[str], str], ...]] = (
    (re.compile(r"\ba Grok Bot\b"), "a bot"),
    (re.compile(r"\bGrok Bots\b"), "bots"),
    (re.compile(r"\bGrok Bot\b"), "the bot"),
    (re.compile(r" via Settings\s*(?:→|->|›)\s*(?:Plugins|Connectors|Connect apps)"), ""),
    (re.compile(r"Settings\s*(?:→|->|›)\s*Plugins"), "Settings › Connect apps"),
    (re.compile(r"\bthe shared computer's browser\b"), "Dot's Chrome"),
    (re.compile(r"\b(?:on|from) the shared computer\b"), "on this Mac"),
    (re.compile(r"\bthe shared computer\b"), "this Mac"),
    (re.compile(r"\bplugins\b"), "connectors"),
    (re.compile(r"\bplugin\b"), "connector"),
    (re.compile(r"\bin the Bot timezone\b"), "in the owner's time zone"),
    (re.compile(r"\s*Week one (?:is|stays) L\d\."), ""),
    (re.compile(r"\bthis Bot's description\b"), "your instructions"),
    (re.compile(r"\bin this Bot\b"), "in your notes"),
    (re.compile(r"/workspace/"), ""),
    (re.compile(r"/workspace file"), "file in your folder"),
    (re.compile(r"/workspace clones"), "clones in your folder"),
    (re.compile(r"/workspace\b"), "your folder"),
    (re.compile(r"^- English, brief$", re.MULTILINE), "- Brief"),
)
_GROK_ONLY_SECTIONS: Final[frozenset[str]] = frozenset({"shared computer", "share-safe", "share safe"})
_ROLE_FROM_INTRO: Final[re.Pattern[str]] = re.compile(
    r"^You are \**[^,*]+?\**,? (?:a|an) (?:bot|agent|assistant)(?: that| who)? (.+)$", re.IGNORECASE
)
_REFUSE_PREFIX: Final[re.Pattern[str]] = re.compile(r"^(?:do not|don't|never)\s+", re.IGNORECASE)
_FRONT_MATTER: Final[re.Pattern[str]] = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
_HEADING: Final[re.Pattern[str]] = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


class TemplateSource(FrozenModel):
    """Where a catalogue template's words come from: the collection and its repository, the file at a pinned commit,
    its author and licence, and that file's address at the commit."""

    collection: str
    repo: str
    path: str
    commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    author: str
    licence: str
    url: str


class CatalogueTemplate(AgentTemplate):
    """A template of the catalogue (item 2286): a template of Dot's form, with the category the gallery groups it by
    and where its words come from. Its ``tools`` are the ones its bot is made with."""

    category: str
    source: TemplateSource


class BotDraft(FrozenModel):
    """A bot as an import reads it (item 2287), for the owner to read, change and save: nothing of it is made yet.
    ``source`` is the address it was read from, empty for text pasted in."""

    name: str
    role: str
    instructions: str
    refuses: tuple[str, ...]
    tools: tuple[str, ...]
    needs: str
    source: str


class _Loose(BaseModel):
    """A source's own fields, read leniently: keys Dot does not use are left out, the ones it uses are checked."""

    model_config = ConfigDict(frozen=True, extra="ignore")


class ProfileFront(_Loose):
    """The YAML front matter of a profile, as awesome-grokbot and grok-bot-templates write it."""

    name: str = ""
    title: str = ""
    description: str = ""
    specialty: str = ""
    category: str = ""
    integrations: tuple[str, ...] = ()
    plugins: tuple[str, ...] = ()
    never: tuple[str, ...] = ()


class GreylingRoutine(_Loose):
    """A routine of a ``template.yaml``: when it runs, in words."""

    cadence: str


class GreylingTemplate(_Loose):
    """A ``template.yaml`` of grok-bot-templates: the bot's job, its sources, how it works, what it delivers and the
    edges of what it does, each a field."""

    id: str
    name: str
    title: str
    category: str
    job: str
    soul: str = ""
    plugins: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()
    working_style: tuple[str, ...] = ()
    deliverable: str = ""
    approval_never: tuple[str, ...] = ()
    approval_ask: tuple[str, ...] = ()
    first_task: str = ""
    no_data: str = ""
    never: tuple[str, ...] = ()
    routine: GreylingRoutine | None = None


def dot_words(text: str) -> str:
    """``text`` with what only Grok Bot has said in Dot's words: a bot, not a Grok Bot; Connectors, not Plugins; a
    file in the bot's folder, not under ``/workspace``."""
    out: str = text
    for pattern, words in _GROK_WORDS:
        out = pattern.sub(words, out)
    return out


def category_of(raw: str) -> str:
    """The gallery's category for a source's own (``ops`` is operations, ``development`` engineering); one the
    gallery has no group for is refused."""
    key: str = raw.strip().casefold()
    category: str = _CATEGORY_OF.get(key, key)
    if category not in CATEGORIES:
        raise InvalidValueError("a template's category is not one the gallery groups by", {"category": raw})
    return category


def _service(name: str) -> tuple[tuple[str, ...], str] | None:
    return _SERVICES.get(name.strip().casefold())


def tools_for(services: Sequence[str], words: str) -> tuple[str, ...]:
    """The tools a bot of a profile is made with: those every template names (files, notes, plans, drafts), the web's
    when ``words`` read the web, and the ones each of ``services`` is reached by; a service Dot has no way to is
    left to ``needs``."""
    chosen: list[str] = list(TEXT_TOOLS)
    if _READS_THE_WEB.search(words) is not None:
        chosen.extend(WEB_TOOLS)
    for service in services:
        reached: tuple[tuple[str, ...], str] | None = _service(service)
        if reached is not None:
            chosen.extend(reached[0])
    return tuple(dict.fromkeys(chosen))


def needs_for(services: Sequence[str], tools: Sequence[str]) -> str:
    """What a bot of a profile needs of the Mac, in a line: each service and how Dot reaches it, or the web, or only
    what the owner gives it."""
    by_way: dict[str, list[str]] = {}
    unreached: list[str] = []
    for service in services:
        reached: tuple[tuple[str, ...], str] | None = _service(service)
        if reached is None:
            unreached.append(service)
        else:
            by_way.setdefault(reached[1], []).append(service)
    parts: list[str] = [f"{', '.join(names)} {way}" for way, names in by_way.items()]
    if unreached:
        parts.append(f"{', '.join(unreached)} (Dot has no way to it yet)")
    if not parts:
        return "The web" if any(tool in WEB_TOOLS for tool in tools) else "What you give it in the chat"
    return "; ".join(parts)


def _clip(text: str, limit: int) -> str:
    """``text`` on one line, cut at a word to at most ``limit`` characters."""
    flat: str = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    cut: str = flat[: limit - 1].rsplit(" ", 1)[0].rstrip(",;:")
    return f"{cut}…"


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def refuse_lines(lines: Sequence[str]) -> tuple[str, ...]:
    """What a bot never does, a line each as Dot's templates write them ("Publish or schedule on X", not "Do not
    publish"), each once, as many as fit in what an agent keeps."""
    kept: list[str] = []
    used: int = 0
    seen: set[str] = set()
    for line in lines:
        words: str = _clip(_capital(_REFUSE_PREFIX.sub("", dot_words(line).strip().rstrip("."))), _REFUSE_LINE_CHARS)
        if words == "" or words.casefold() in seen:
            continue
        if used + len(words) + 1 > REFUSES_CHARS:
            break
        seen.add(words.casefold())
        kept.append(words)
        used += len(words) + 1
    return tuple(kept)


def _bullets(items: Sequence[str]) -> str:
    return "\n".join(f"- {dot_words(item.strip())}" for item in items if item.strip())


def greyling_instructions(template: GreylingTemplate) -> str:
    """The instructions of a ``template.yaml``'s bot: its job, how it works, what it delivers, when it asks, what it
    does without data and its first task, in that order, then Dot's rule that what leaves the Mac is a draft."""
    parts: list[str] = [dot_words(f"You are {template.name}. {template.job.strip()}")]
    if template.soul.strip():
        parts.append(dot_words(template.soul.strip()))
    if template.sources:
        parts.append(f"Sources:\n{_bullets(template.sources)}")
    if template.working_style:
        parts.append(f"How you work:\n{_bullets(template.working_style)}")
    if template.deliverable.strip():
        parts.append(f"What you deliver: {dot_words(template.deliverable.strip())}")
    if template.approval_ask:
        parts.append(f"Ask the owner first before:\n{_bullets(template.approval_ask)}")
    if template.no_data.strip():
        parts.append(f"When a source is missing: {dot_words(template.no_data.strip())}")
    if template.first_task.strip():
        parts.append(
            "When the owner first writes to you without a task, do this: " + dot_words(template.first_task.strip())
        )
    parts.append(DRAFTS_ONLY)
    return "\n\n".join(" ".join(part.split()) if "\n" not in part else part for part in parts)


def draft_of_greyling(template: GreylingTemplate, source: str) -> BotDraft:
    """The draft of a ``template.yaml``'s bot."""
    instructions: str = greyling_instructions(template)
    tools: tuple[str, ...] = tools_for(template.plugins, instructions)
    return BotDraft(
        name=_clip(template.name, _NAME_CHARS),
        role=_clip(_capital(template.title), _ROLE_CHARS),
        instructions=instructions,
        refuses=refuse_lines([*template.approval_never, *template.never]),
        tools=tools,
        needs=needs_for(template.plugins, tools),
        source=source,
    )


def _sections(body: str) -> list[tuple[str, list[str]]]:
    """``body`` in its sections: each heading's text (empty for what stands before the first) and its lines."""
    out: list[tuple[str, list[str]]] = [("", [])]
    for line in body.splitlines():
        heading: re.Match[str] | None = _HEADING.match(line)
        if heading is not None and len(heading.group(1)) <= 2:
            out.append((heading.group(2).strip().strip("*").strip(), [line]))
        else:
            out[-1][1].append(line)
    return out


def _never_lines(sections: Sequence[tuple[str, list[str]]]) -> list[str]:
    """The bullets of a section headed Never."""
    return [
        line.strip()[2:]
        for title, lines in sections
        if title.casefold() == "never"
        for line in lines
        if line.strip().startswith(("- ", "* "))
    ]


def _role_of(front: ProfileFront, intro: str) -> str:
    """A profile's role line: the one its front matter gives, else what its first sentence says it does."""
    given: str = front.title or front.description or front.specialty
    if given.strip():
        return _clip(_capital(given.strip()), _ROLE_CHARS)
    first: str = re.split(r"(?<=[.!?])\s", " ".join(intro.split()), maxsplit=1)[0].rstrip(".")
    said: re.Match[str] | None = _ROLE_FROM_INTRO.match(first)
    return _clip(_capital(said.group(1) if said is not None else first), _ROLE_CHARS)


def split_front_matter(text: str) -> tuple[ProfileFront, str]:
    """A profile's YAML front matter and its body; a profile without one has empty front matter. Front matter that is
    not YAML of a profile's fields is refused with why."""
    found: re.Match[str] | None = _FRONT_MATTER.match(text)
    if found is None:
        return ProfileFront(), text
    try:
        raw: object = yaml.safe_load(found.group(1))
    except RecursionError as exc:
        raise InvalidValueError("the front matter is nested too deeply to read", {}) from exc
    except yaml.YAMLError as exc:
        raise InvalidValueError("the front matter between the --- lines is not YAML", {"error": str(exc)}) from exc
    if raw is None:
        return ProfileFront(), text[found.end() :]
    try:
        return ProfileFront.model_validate(raw), text[found.end() :]
    except ValidationError as exc:
        raise InvalidValueError(
            "the front matter's fields are not a profile's", {"error": str(exc.errors()[0]["msg"])}
        ) from exc


def draft_of_markdown(text: str, source: str) -> BotDraft:
    """The draft of a profile in Markdown, or of plain instructions: its name from the front matter or its first
    heading (empty when it has neither, for the owner to give), its role from the front matter or its first sentence,
    and its body for the instructions, without the title heading and without what only Grok Bot has."""
    front, body = split_front_matter(text)
    sections: list[tuple[str, list[str]]] = _sections(body)
    title: str = ""
    kept: list[str] = []
    for heading, lines in sections:
        if heading.casefold() in _GROK_ONLY_SECTIONS:
            continue
        for line in lines:
            top: re.Match[str] | None = _HEADING.match(line)
            if title == "" and top is not None and len(top.group(1)) == 1:
                title = top.group(2).strip().strip("*").strip()
                continue
            kept.append(line)
    instructions: str = dot_words("\n".join(kept)).strip()
    instructions = re.sub(r"\n{3,}", "\n\n", instructions)
    if instructions == "":
        raise InvalidValueError("there are no instructions to read: paste the profile's text, not only its title", {})
    intro: str = next((part for part in instructions.split("\n\n") if not part.lstrip().startswith("#")), "")
    services: tuple[str, ...] = tuple(dict.fromkeys([*front.integrations, *front.plugins]))
    tools: tuple[str, ...] = tools_for(services, instructions)
    return BotDraft(
        name=_clip(front.name or title, _NAME_CHARS),
        role=_role_of(front, intro),
        instructions=instructions,
        refuses=refuse_lines([*front.never, *_never_lines(sections)]),
        tools=tools,
        needs=needs_for(services, tools),
        source=source,
    )


def _greyling_yaml(text: str) -> GreylingTemplate | None:
    """``text`` as a ``template.yaml`` of grok-bot-templates, or ``None`` when it is not one (Markdown, plain words)."""
    if _FRONT_MATTER.match(text) is not None or re.search(r"^job:", text, re.MULTILINE) is None:
        return None
    try:
        raw: object = yaml.safe_load(text)
    except RecursionError as exc:
        raise InvalidValueError("the template.yaml is nested too deeply to read", {}) from exc
    except yaml.YAMLError:
        return None
    if not isinstance(raw, dict):
        return None
    try:
        return GreylingTemplate.model_validate(raw)
    except ValidationError as exc:
        raise InvalidValueError(
            "the YAML reads as a template.yaml but lacks what one holds", {"error": str(exc.errors()[0]["msg"])}
        ) from exc


# How a JSON object or array opens, or one in an array: a quote, a bracket that closes or opens another value, or the
# end of a text cut off there. ``{{name}}``, ``[[a link]]`` and ``[a note]`` open plain words.
_OPENS_AS_JSON: Final[re.Pattern[str]] = re.compile(
    r"""\{\s*(?:["}]|$)|\[\s*(?:["\]]|$|\{\s*(?:["}]|$)|\[\s*(?:["\]\[{]|$))"""
)


def _shared_file(text: str) -> AgentFile | None:
    """``text`` as the file a bot of Dot is shared as (item 315), or ``None`` when it is not JSON-looking. JSON of
    anything else, and such a file cut off wherever it was cut, are refused: neither is instructions (item 3989).
    A byte order mark before it is read past. Plain instructions opening with a bracketed word or a citation
    still read as instructions: only a structural opening is taken for JSON."""
    head: str = text.lstrip(" \t\r\n\ufeff\u200b\u2060")
    if not head.startswith(("{", "[")):
        return None
    try:
        raw, end = json.JSONDecoder().raw_decode(head)
    except RecursionError as exc:
        raise InvalidValueError("the shared bot's file is nested too deeply to read", {}) from exc
    except json.JSONDecodeError as exc:
        if _OPENS_AS_JSON.match(head) is None:
            return None
        raise InvalidValueError("the shared bot's file is cut off or broken", {"error": str(exc)}) from exc
    if head[end:].strip():
        # A complete array before plain words is a citation, not a file; an object with words after it is neither.
        if isinstance(raw, list):
            return None
        raise InvalidValueError("the shared bot's file is cut off or broken", {})
    if not isinstance(raw, dict) or raw.get("format") != "dot-agent":
        raise InvalidValueError("the JSON is not the file a bot was shared as", {})
    try:
        return AgentFile.model_validate_json(head)
    except RecursionError as exc:
        raise InvalidValueError("the shared bot's file is nested too deeply to read", {}) from exc
    except ValidationError as exc:
        raise InvalidValueError(
            "the file is a shared bot's but lacks what one holds", {"error": str(exc.errors()[0]["msg"])}
        ) from exc


def draft_of_file(file: AgentFile, source: str) -> BotDraft:
    """The draft of a bot shared from Dot (item 3941). Its approvals, reasoning level and look are left out: who made
    the file does not choose what asks the owner. What it never does stands as written, never cut or reworded. A file
    that names no tools (every tool) gets the ones its words lean on, as any other import does; the owner widens them
    on the form."""
    tools: tuple[str, ...] = file.tools or tools_for((), file.instructions)
    return BotDraft(
        name=file.name,
        role=file.role,
        instructions=file.instructions,
        refuses=tuple(line.strip() for line in file.refuses.splitlines() if line.strip()),
        tools=tools,
        needs=needs_for((), tools),
        source=source,
    )


def _draft_of(text: str, source: str) -> BotDraft:
    """The draft of ``text`` in whichever of the forms it has."""
    shared: AgentFile | None = _shared_file(text)
    if shared is not None:
        return draft_of_file(shared, source)
    greyling: GreylingTemplate | None = _greyling_yaml(text)
    return draft_of_markdown(text, source) if greyling is None else draft_of_greyling(greyling, source)


def _refuse_secrets(words: Sequence[str], known: Sequence[str]) -> None:
    """Raise when one of ``words`` holds one of the ``known`` secrets, or a key, a token or a password by its form."""
    if any(redact_known(word, known) != word for word in words):
        raise InvalidValueError(
            "the text holds what looks like a password, a key or a token; take it out and import it again", {}
        )


def draft_of_text(text: str, source: str, known: Sequence[str]) -> BotDraft:
    """The draft of what the owner pasted or an address gave (item 2287): a ``template.yaml``, a profile in Markdown,
    plain instructions or a shared bot's file. Text too long to be a bot's, or that holds what looks like a key, a token
    or a password (one of the ``known`` secrets Dot holds, or one by its form), is refused."""
    if text.strip() == "":
        raise InvalidValueError("there is nothing to import: paste a profile or give the address of one", {})
    if len(text) > MOST_PROFILE_CHARS:
        raise InvalidValueError(
            "the text is too long to be a bot's profile", {"chars": len(text), "limit": MOST_PROFILE_CHARS}
        )
    _refuse_secrets([text], known)
    draft: BotDraft = _draft_of(text, source)
    # Again as they read: the escapes of a JSON or YAML file can hide a key from the look at its text.
    words: list[str] = [
        draft.name,
        draft.role,
        draft.instructions,
        *draft.refuses,
        *draft.tools,
        draft.needs,
        draft.source,
    ]
    # Joined and unquoted too: a secret split across the tools, or percent-encoded in the source, is still one.
    _refuse_secrets([*words, "".join(words), unquote(draft.source)], known)
    if len(draft.instructions) > MOST_INSTRUCTION_CHARS:
        raise InvalidValueError(
            "the instructions are longer than a bot's may be",
            {"chars": len(draft.instructions), "limit": MOST_INSTRUCTION_CHARS},
        )
    return draft


# The media types an import reads (item 2287): a file's text, Markdown, YAML or a shared bot's JSON. A web page is
# none of them.
_READ_TYPES: Final[frozenset[str]] = frozenset(
    {
        "text/plain",
        "text/markdown",
        "text/x-markdown",
        "text/yaml",
        "text/x-yaml",
        "application/yaml",
        "application/x-yaml",
        "application/json",
        "application/octet-stream",
    }
)


def profile_address(raw: str) -> str:
    """The address an import reads ``raw`` at: an http(s) address, a file's page on GitHub
    (``github.com/<owner>/<repo>/blob/<ref>/<path>``) read as its raw file. Any other kind of address, one with a user
    name or password, or none at all is refused."""
    try:
        parts: SplitResult = urlsplit(raw.strip())
        credentials: bool = parts.username is not None or parts.password is not None
    except ValueError as exc:
        raise InvalidValueError("the address is malformed", {"url": raw}) from exc
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise InvalidValueError("give the address of a file on the web, starting with https://", {"url": raw})
    if credentials:
        raise InvalidValueError("an address with a user name or password is not read", {"url": raw})
    pieces: list[str] = parts.path.split("/")
    if parts.hostname.casefold() in ("github.com", "www.github.com") and len(pieces) > 5 and pieces[3] == "blob":
        path: str = "/".join([pieces[1], pieces[2], *pieces[4:]])
        return urlunsplit(("https", "raw.githubusercontent.com", f"/{path}", "", ""))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


def readable_type(media_type: str) -> bool:
    """Whether an answer of ``media_type`` is a file an import reads: text, Markdown or YAML, not a web page."""
    return media_type.casefold() in _READ_TYPES


# The faces of the catalogue's bots: a colour for each category, a shape and an expression by the template's id.
_COLOUR_OF: Final[dict[str, CharacterColour]] = {
    "productivity": "blue",
    "sales": "orange",
    "marketing": "pink",
    "support": "teal",
    "operations": "amber",
    "product": "violet",
    "engineering": "ink",
    "research": "green",
    "personal": "cream",
}
_SHAPES: Final[tuple[CharacterShape, ...]] = (
    "circle",
    "pebble",
    "squircle",
    "capsule",
    "triangle",
    "hexagon",
    "cloud",
    "droplet",
)
_EXPRESSIONS: Final[tuple[CharacterExpression, ...]] = ("neutral", "attentive", "happy", "curious")


def look_of(template_id: str, category: str) -> AgentLook:
    """A catalogue bot's face: its category's colour, and a shape and an expression its id picks, the same on every
    build."""
    digest: bytes = hashlib.sha256(template_id.encode("utf-8")).digest()
    return AgentLook(
        shape=_SHAPES[digest[0] % len(_SHAPES)],
        expression=_EXPRESSIONS[digest[1] % len(_EXPRESSIONS)],
        colour=_COLOUR_OF[category],
    )


_DAYS: Final[dict[str, str]] = {
    "weekdays": "1-5",
    "weeknights": "1-5",
    "mondays": "1",
    "tuesdays": "2",
    "wednesdays": "3",
    "thursdays": "4",
    "fridays": "5",
}
_CADENCE: Final[re.Pattern[str]] = re.compile(r"^(\w+) (\d{1,2}):(\d{2})\b")


def schedule_of(cadence: str) -> tuple[str, str] | None:
    """A routine's cadence ("weekdays 09:00 in the Bot timezone") as a schedule's words and cron, or ``None`` for one
    of another form."""
    found: re.Match[str] | None = _CADENCE.match(cadence.strip())
    if found is None or found.group(1).casefold() not in _DAYS:
        return None
    hour, minute = int(found.group(2)), int(found.group(3))
    if hour > 23 or minute > 59:
        return None
    days: str = found.group(1)
    return f"{_capital(days)} at {hour:02d}:{minute:02d}", f"{minute} {hour} * * {_DAYS[days.casefold()]}"


def catalogue_entry(
    template_id: str, draft: BotDraft, category: str, source: TemplateSource, cadence: str
) -> CatalogueTemplate:
    """A catalogue template of ``draft``: its bot's face, and the schedule its routine's ``cadence`` suggests (empty
    for none), whose goal is the job its instructions give; the schedule is added switched off, as every template's
    is."""
    schedule: tuple[str, str] | None = schedule_of(cadence) if cadence else None
    words, cron = schedule if schedule is not None else ("", "")
    return CatalogueTemplate(
        id=template_id,
        name=draft.name,
        role=draft.role,
        instructions=draft.instructions,
        tools=draft.tools,
        look=look_of(template_id, category),
        needs=draft.needs,
        schedule=words,
        cron=cron,
        task=""
        if schedule is None
        else "Do your work as your instructions describe, and end with what they say you deliver.",
        refuses=draft.refuses,
        questions=(),
        category=category,
        source=source,
    )
