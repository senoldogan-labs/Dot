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


class Preview(FrozenModel):
    mode: Mode
    sections: list[Section]
    total_characters: int


def _preview(inputs: PromptInputs, mode: Mode, token: str) -> Preview:
    parts = prompt_sections(inputs, preview=True)
    known = (*known_secrets(filled=True), token)
    sections = [
        Section(
            key=p.key,
            title="MCP" if p.key == "mcp" else p.key.replace("_", " ").capitalize(),
            text=redact_known(PHONE_KEY_PATTERN.sub("***", p.text), known) if p.listed else mask_known(p.text, known),
            kind="listed" if p.listed else "rule",
            editable=SECTION_RULES[p.key].editable,
            safety=SECTION_RULES[p.key].safety,
            overridden=SECTION_RULES[p.key].editable and bool(p.text),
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
