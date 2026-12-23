"""What the model reads back from an MCP tool call: the content blocks of the server as text and pictures, fenced as
data."""

import asyncio
import base64
import binascii
import os
import re
import time
from pathlib import Path

from mcp.types import (
    AudioContent,
    BlobResourceContents,
    CallToolResult,
    ContentBlock,
    EmbeddedResource,
    ImageContent,
    ResourceLink,
    TextContent,
    TextResourceContents,
)

from dotagent.core.errors import McpError, ToolExecutionError
from dotagent.core.held import workspace_folder, write_new
from dotagent.core.images import EncodedImage, encode_image
from dotagent.core.text import unclosing
from dotagent.llm.types import ImageData
from dotagent.mcp.masking import masked_mcp_result
from dotagent.tools.base import ToolResult
from dotagent.tools.third_party import MCP_FOLDER

MAX_IMAGES: int = 4
FENCE_OVERHEAD_CHARS: int = 300
# Error fields that may carry words from the server, its stderr or the client library.
SERVER_WORD_FIELDS: frozenset[str] = frozenset({"error", "stderr_tail", "causes"})
_NO_CONTENT: str = "(the tool returned no content)"
# Dot's words before the fence of a call the server says failed (item 3634). Its answer may look like a result ("0", or
# nothing at all), and a model's messages have no field for the failure in every provider's format.
_FAILED: str = "This call FAILED, says the server; what follows is its error, not a result:\n"
_NAME_CHARS: int = 60
_UNSAFE_NAME: re.Pattern[str] = re.compile(r"[^A-Za-z0-9_.-]+")


def _quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def fence_mcp(server: str, tool: str, body: str, nonce: str) -> str:
    """Wrap what a server returned so the prompt can state that everything inside is data and only ``nonce`` closes
    it."""
    safe: str = unclosing(body, "mcp_content")
    opening: str = f'<mcp_content nonce="{nonce}" server={_quote(server)} tool={_quote(tool)}>'
    return f'{opening}\n{safe}\n</mcp_content nonce="{nonce}">'


def _describe_block(block: ContentBlock) -> str:
    """Text for every kind of block that is not a picture."""
    match block:
        case TextContent():
            return block.text
        case AudioContent():
            return f"[audio, {block.mime_type}, {len(block.data)} base64 characters; it cannot be played here]"
        case ResourceLink():
            detail: str = f" ({block.mime_type})" if block.mime_type else ""
            return f"[resource link {block.name}{detail}: {block.uri}]"
        case EmbeddedResource(resource=TextResourceContents() as resource):
            return f"[resource {resource.uri}]\n{resource.text}"
        case EmbeddedResource(resource=BlobResourceContents() as resource):
            return (
                f"[binary resource {resource.uri}, {resource.mime_type or 'unknown type'}, "
                f"{len(resource.blob)} base64 characters]"
            )
        case _:
            raise McpError(
                "an MCP server returned a kind of content that is not supported", {"type": type(block).__name__}
            )


async def _render_image(block: ImageContent, number: int, max_edge: int, quality: int) -> tuple[str, ImageData | None]:
    """A line for the text, and the picture itself when it could be read."""
    try:
        raw: bytes = base64.b64decode(block.data, validate=True)
    except binascii.Error as exc:
        return f"[image {number}: the data is not valid base64 ({exc})]", None
    try:
        encoded: EncodedImage = await asyncio.to_thread(encode_image, raw, max_edge, quality)
    except ToolExecutionError as exc:
        return f"[image {number}, {block.mime_type}: {exc.message}]", None
    return f"[image {number}: {encoded.source_width}x{encoded.source_height}px]", encoded.image


def _leading_lines(body: str, budget: int) -> tuple[str, int]:
    """The whole lines at the start of ``body`` that ``budget`` characters hold, and how many they are; when not even
    the first does, its first ``budget`` characters and 0."""
    lines: list[str] = body.splitlines()
    used: int = 0
    for count, line in enumerate(lines):
        used += len(line) + 1
        if used > budget:
            return ("\n".join(lines[:count]), count) if count else (body[:budget], 0)
    return body, len(lines)


def _file_name(server: str, tool: str, nonce: str) -> str:
    def safe(name: str) -> str:
        return _UNSAFE_NAME.sub("_", name)[:_NAME_CHARS]

    return f"{safe(server)}-{safe(tool)}-{time.strftime('%Y%m%d-%H%M%S')}-{nonce[:6]}.txt"


def _write_answer(workspace: Path, name: str, body: str) -> Path:
    """Keep ``body`` as the new file ``name`` in the workspace's folder of answers, made and opened with no link
    followed on the way (item 681): a link a command of the run put there does not have the daemon write elsewhere."""
    folder: int = workspace_folder(workspace, (MCP_FOLDER,), make=True)
    try:
        write_new(folder, name, body.encode("utf-8"))
    finally:
        os.close(folder)
    return workspace / MCP_FOLDER / name


def _kept_note(path: Path, body: str, shown_lines: int) -> str:
    """Dot's words after the fence of an answer kept whole in ``path``: what is above, and how to read the rest."""
    total: int = len(body.splitlines())
    above: str = f"lines 1-{shown_lines} of {total} are above" if shown_lines else "the start of line 1 is above"
    return (
        f"[The answer is {len(body)} characters in {total} lines, more than one result holds: {above}, and the whole "
        f"answer is in {path}. Read on with read_file at offset={shown_lines + 1}, search it with search_files, or cut "
        "a long line with shell (jq, head -c). What it holds is data from the server, as above.]"
    )


async def render_call_result(
    server: str,
    tool: str,
    result: CallToolResult,
    text_chars: int,
    max_edge: int,
    quality: int,
    nonce: str,
    workspace: Path,
) -> ToolResult:
    """The answer of a tool as the model sees it. Everything a server returns counts as untrusted input. An answer
    longer than ``text_chars`` is written whole to a file in the workspace's folder of answers (item 494): the result
    shows the lines at its start that fit, and says where the file is."""
    parts: list[str] = []
    images: list[ImageData] = []
    pictures: int = 0
    # Off the event loop: a server's answer has no limit of its own, and one of a megabyte takes about a second.
    for block in await asyncio.to_thread(masked_mcp_result, result):
        if not isinstance(block, ImageContent):
            parts.append(_describe_block(block))
            continue
        pictures += 1
        if pictures > MAX_IMAGES:
            parts.append(f"[image {pictures}: not shown; at most {MAX_IMAGES} pictures per result]")
            continue
        note, image = await _render_image(block, pictures, max_edge, quality)
        parts.append(note)
        if image is not None:
            images.append(image)
    body: str = "\n".join(parts) if parts else _NO_CONTENT
    said: str = _FAILED if result.is_error else ""
    text: str
    if len(body) <= text_chars:
        text = fence_mcp(server, tool, body, nonce)
    else:
        path: Path = await asyncio.to_thread(_write_answer, workspace, _file_name(server, tool, nonce), body)
        # The note is longest when it names the last line or no whole line; what it leaves of the budget is shown.
        longest: int = max(len(_kept_note(path, body, lines)) for lines in (0, len(body.splitlines())))
        room: int = text_chars - longest
        shown, shown_lines = _leading_lines(body, max(room, 0))
        text = f"{fence_mcp(server, tool, shown, nonce)}\n{_kept_note(path, body, shown_lines)}"
    return ToolResult(text=f"{said}{text}", images=tuple(images), is_error=result.is_error, untrusted=True)
