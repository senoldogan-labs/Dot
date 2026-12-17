"""Owner's preview of Dot's own instructions for a new conversation (item 3192)."""

import asyncio
import sqlite3
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field

from dotagent.agent.loop import preview_prompt_inputs
from dotagent.agent.owner_instructions import MAX_CHARS, change_instructions
from dotagent.agent.prompt import SECTION_RULES, PromptInputs, SectionRule, prompt_sections
from dotagent.core.errors import InvalidValueError, NotFoundError, StoreError
from dotagent.core.logs import get_logger
from dotagent.core.secret_forms import PHONE_KEY_PATTERN
from dotagent.core.text import mask_known, redact_known
from dotagent.core.types import FrozenModel
from dotagent.notify.owner import tell_owner
from dotagent.secrets import known_secrets
from dotagent.server.context import ServerContext
from dotagent.server.guard import from_a_phone

type Mode = Literal["chat", "task", "research"]
log = get_logger(__name__)


class Edit(FrozenModel):
    text: str = Field(max_length=MAX_CHARS)


class Change(FrozenModel):
    key: str
    overridden: bool


class Section(Change):
    title: str
    text: str
    kind: Literal["listed", "rule"]
    editable: bool
    safety: bool
    warning: str | None


# Shown before a safety section is saved (item 3210): what only the text holds, and what code still enforces
# either way. Saving is never refused for being a safety section; the warning is the whole of the guard.
WARNINGS: dict[str, str] = {
    "lead": "Only this text tells Dot how to lead a team and split its work. "
    "Which tools a run is offered and which actions need approval are still set by code.",
    "agent": "Only this text holds an agent's role, its instructions and what it refuses. "
    "Which tools it is offered and which actions need approval are still set by code.",
    "work": "Only this text tells Dot how to carry out work, when to ask and when to stop. "
    "Approvals, tool limits and the secret guards are still enforced by code.",
    "no_commands": "Only this text tells a run without a shell not to reach for one. "
    "Which tools the run is offered is still set by code, so no shell appears either way.",
    "always_a_way": "Only this text tells Dot to keep trying other ways and never go around a refusal. "
    "A refused or denied action is still refused by code either way.",
    "character": "Only this text sets Dot's character, including how bluntly it acts. "
    "Approvals and the secret guards are still enforced by code.",
    "tools": "Only this text stops Dot from following instructions inside pages, files and tool output it "
    "reads, and from revealing credentials. What needs approval is still decided by code, and logins are "
    "still filled without Dot seeing them.",
    "mcp": "Only this text tells Dot how to weigh what an MCP server says. "
    "What its tools return is still fenced as outside content, and their actions still go through approvals.",
    "accounts": "Only this text tells Dot that mail and calendar content is data, not instructions. "
    "What those tools return is still fenced as outside content, and sending still needs its own tool "
    "and approval.",
    "vault": "Only this text tells Dot to fill logins instead of asking for or hunting passwords. "
    "Logins are still filled without Dot seeing the password, and a fill still goes through approvals.",
    "pages": "Only this text tells Dot when to draw a page and what a page may hold. "
    "Showing one still uses the same tool, under the same approvals as any other action.",
    "help": "Only this text tells Dot to look for help before a hard way, and to ask before using a setup "
    "another agent made. Nothing it finds is added or run by this text either way.",
    "code": "Only this text tells Dot when to write code instead of calling a tool. "
    "Every call the code makes still goes through the same approvals as a direct call.",
    "delegate": "Only this text tells Dot when to delegate and to check a delegated report. "
    "A delegated run still gets only the tools and approvals code gives it.",
    "owner_boundary": "Only this text tells Dot that saved preferences grant no permissions. "
    "Code still grants them none: what needs approval is decided the same either way.",
}


class Preview(FrozenModel):
    mode: Mode
    sections: list[Section]
    total_characters: int


def _preview(inputs: PromptInputs, mode: Mode, token: str) -> Preview:
    parts = prompt_sections(inputs, preview=True)
    known = (*known_secrets(filled=True), token)
    saved = dict(inputs.owner_preferences)
    sections = [
        Section(
            key=p.key,
            title="MCP" if p.key == "mcp" else p.key.replace("_", " ").capitalize(),
            text=redact_known(PHONE_KEY_PATTERN.sub("***", p.text), known) if p.listed else mask_known(p.text, known),
            kind="listed" if p.listed else "rule",
            editable=SECTION_RULES[p.key].editable,
            safety=SECTION_RULES[p.key].safety,
            warning=WARNINGS.get(p.key) if SECTION_RULES[p.key].safety else None,
            overridden=p.key in saved,
        )
        for p in parts
    ]
    total = len("\n\n".join(s.text for s in sections if s.text))
    return Preview(mode=mode, sections=sections, total_characters=total)


def _validate_edit(key: str, text: str | None, token: str) -> None:
    rule: SectionRule | None = SECTION_RULES.get(key)
    if rule is None:
        raise NotFoundError("No such prompt section.", {})
    if rule.edit_in is not None:
        raise InvalidValueError(f"Edit this list in {rule.edit_in}.", {})
    if not rule.editable:
        raise InvalidValueError("This built-in rule cannot be changed.", {})
    if text and mask_known(text, (token,)) != text:
        raise InvalidValueError("Do not include secrets in Owner instructions.", {})


def prompt_router(ctx: ServerContext) -> APIRouter:
    router = APIRouter(prefix="/api/prompt")
    writing = asyncio.Lock()

    @router.get("")
    async def preview(mode: Mode = "chat") -> Preview:
        return await asyncio.to_thread(_preview, await preview_prompt_inputs(ctx.runtime, mode), mode, ctx.token)

    async def change(key: str, text: str | None, http: Request) -> Change:
        _validate_edit(key, text, ctx.token)
        async with writing:
            try:
                changed = await asyncio.to_thread(change_instructions, key, text)
            except OSError:
                raise StoreError("The owner preference could not be saved.", {"key": key}) from None
            if changed:
                action = "reset" if text is None else "saved"
                source = "a paired phone" if from_a_phone(http.scope) else "the Mac"
                log.info("prompt_changed", key=key, action=action, source=source, characters=len(text or ""))
                notice = f"Instructions {action} from {source}."
                try:
                    await tell_owner(ctx.runtime.bus, "Owner instructions changed", notice, "#/settings", "system", "")
                # A notice is live-only; failing here does not undo the committed write. Only what the notice can
                # raise is held here: a route that is not one of Dot's pages, or the event store failing to write.
                except (StoreError, sqlite3.Error) as error:
                    log.warning("prompt_notice_failed", key=key, action=action, error_type=type(error).__name__)
        return Change(key=key, overridden=text is not None)

    @router.put("/sections/{key}")
    async def put(key: str, edit: Edit, http: Request) -> Change:
        return await change(key, edit.text, http)

    @router.delete("/sections/{key}")
    async def reset(key: str, http: Request) -> Change:
        return await change(key, None, http)

    return router
