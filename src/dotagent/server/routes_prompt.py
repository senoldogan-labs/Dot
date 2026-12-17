"""Owner's preview of Dot's own instructions for a new conversation (item 3192)."""

import asyncio
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field

from dotagent.agent.loop import preview_prompt_inputs
from dotagent.agent.owner_instructions import MAX_CHARS, OWNER_INSTRUCTIONS, change_instructions
from dotagent.agent.prompt import PromptInputs, PromptSection, prompt_sections
from dotagent.core.errors import InvalidValueError, NotFoundError
from dotagent.core.logs import get_logger
from dotagent.core.text import mask_known, redact_known
from dotagent.core.types import FrozenModel
from dotagent.notify.owner import tell_owner
from dotagent.secrets import known_secrets
from dotagent.server.context import ServerContext
from dotagent.server.guard import from_a_phone
from dotagent.server.phones import _KEY_PATTERN

type Mode = Literal["chat", "task", "research"]
log = get_logger(__name__)
_SOURCES = {"groups": "Connected apps", "helpers": "Models", "environment": "Settings"}
_BUILT_IN = ("lead", "agent", "work", "no_commands", "always_a_way", "character", "tools", "owner_boundary")
_TOOL_RULES = ("mcp", "accounts", "vault", "pages", "help", "code", "delegate")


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


class Preview(FrozenModel):
    mode: Mode
    sections: list[Section]
    total_characters: int


def _preview(inputs: PromptInputs, mode: Mode, token: str) -> Preview:
    parts = prompt_sections(inputs)
    if not inputs.owner_instructions:
        parts += tuple(PromptSection(key=k, text="", listed=False) for k in ("owner_boundary", OWNER_INSTRUCTIONS))
    known = (*known_secrets(filled=True), token)
    sections = [
        Section(
            key=p.key,
            title="MCP" if p.key == "mcp" else p.key.replace("_", " ").capitalize(),
            text=redact_known(_KEY_PATTERN.sub("***", p.text), known) if p.listed else mask_known(p.text, known),
            kind="listed" if p.listed else "rule",
            editable=p.key == OWNER_INSTRUCTIONS,
            overridden=p.key == OWNER_INSTRUCTIONS and bool(p.text),
        )
        for p in parts
    ]
    total = len("\n\n".join(s.text for s in sections if s.text))
    return Preview(mode=mode, sections=sections, total_characters=total)


def prompt_router(ctx: ServerContext) -> APIRouter:
    router = APIRouter(prefix="/api/prompt")
    writing = asyncio.Lock()

    @router.get("")
    async def preview(mode: Mode = "chat") -> Preview:
        return await asyncio.to_thread(_preview, await preview_prompt_inputs(ctx.runtime, mode), mode, ctx.token)

    async def change(key: str, text: str | None, http: Request) -> Change:
        if key in _SOURCES or key in ("calendars", "skills", "team", "memory"):
            raise InvalidValueError(f"Edit this list in {_SOURCES.get(key, key.title())}.", {})
        if key in _BUILT_IN + _TOOL_RULES:
            raise InvalidValueError("This built-in rule cannot be changed.", {})
        if key != OWNER_INSTRUCTIONS:
            raise NotFoundError("No such prompt section.", {})
        if text and mask_known(text, (ctx.token,)) != text:
            raise InvalidValueError("Do not include secrets in Owner instructions.", {})
        async with writing:
            if await asyncio.to_thread(change_instructions, text):
                action = "reset" if text is None else "saved"
                source = "a paired phone" if from_a_phone(http.scope) else "the Mac"
                log.info("prompt_changed", key=key, action=action, source=source, characters=len(text or ""))
                notice = f"Instructions {action} from {source}."
                await tell_owner(ctx.runtime.bus, "Owner instructions changed", notice, "#/settings", "system", "")
        return Change(key=key, overridden=text is not None)

    @router.put("/sections/{key}")
    async def put(key: str, edit: Edit, http: Request) -> Change:
        return await change(key, edit.text, http)

    @router.delete("/sections/{key}")
    async def reset(key: str, http: Request) -> Change:
        return await change(key, None, http)

    return router
