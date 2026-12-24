"""What of an MCP server's address, arguments and failure is shown or logged (item 558). The owner may put a key in the
path or the query of a URL, or in an argument of the command, and a server may print its token as it fails to start:
Connect apps, the status and the log say where a server is and why it failed without them."""

import re
import shlex
from collections.abc import Mapping
from urllib.parse import urlsplit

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
from pydantic import JsonValue

from dotagent.core.errors import DotError
from dotagent.core.secret_forms import mask_values
from dotagent.core.text import SECRET_MASK, redact_known
from dotagent.core.types import JsonObject
from dotagent.mcp.structured import answer_blocks, masked_text, masked_value
from dotagent.secrets import known_secrets

# A segment of a URL's path that reads as a key rather than a word: 20 characters or more of those keys are written in,
# with a digit among them (``/mcp`` and ``/streamable-http`` are words, ``/k3Yx9...`` is a key).
_KEY_SEGMENT: re.Pattern[str] = re.compile(r"(?=[A-Za-z0-9_.~-]*\d)[A-Za-z0-9_.~-]{20,}")


def shown_url(url: str) -> str:
    """``url`` as it may be shown: without the user and password, the query and the fragment, and with the segments of
    its path that read as a key masked."""
    parts = urlsplit(url)
    path: str = "/".join("***" if _KEY_SEGMENT.fullmatch(segment) else segment for segment in parts.path.split("/"))
    shown: str = f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{path}"
    return f"{shown}?…" if parts.query else shown


def shown_command(command: str, arguments: list[str]) -> str:
    """A command line as it may be shown: an option that names a secret (``--api-key sk-...``) and a key of a known
    form are masked."""
    return redact_known(shlex.join([command, *arguments]), known_secrets(filled=True))


def _masked_text(text: str, url: str | None, known: tuple[str, ...]) -> str:
    """Mask a string with the server's own address and the secrets Dot holds."""
    return redact_known(text if url is None else text.replace(url, shown_url(url)), known)


def masked_mcp_text(text: str, url: str | None) -> str:
    """Mask a server message before trimming it for display or diagnostics."""
    return _masked_text(text, url, known_secrets(filled=True))


def masked_mcp_result(result: CallToolResult) -> list[ContentBlock]:
    """The result of an MCP call with secrets masked in every field of it that is shown."""
    known: tuple[str, ...] = known_secrets(filled=True)
    content = [_masked_block(block, known) for block in result.content]
    if "structured_content" not in result.model_fields_set:
        return content
    return answer_blocks(result, content, masked_value(result.structured_content, known))


def _masked_type(mime_type: str | None, known: tuple[str, ...]) -> str | None:
    return None if mime_type is None else masked_text(mime_type, known)


def _masked_block(block: ContentBlock, known: tuple[str, ...]) -> ContentBlock:
    match block:
        case TextContent():
            return block.model_copy(update={"text": masked_text(block.text, known)})
        case AudioContent() | ImageContent():
            return block.model_copy(update={"mime_type": _masked_type(block.mime_type, known)})
        case ResourceLink():
            return block.model_copy(
                update={
                    "name": masked_text(block.name, known),
                    "uri": masked_text(block.uri, known),
                    "mime_type": _masked_type(block.mime_type, known),
                }
            )
        case EmbeddedResource():
            return block.model_copy(update={"resource": _masked_resource(block.resource, known)})
        case _:
            return block


def _masked_resource(
    resource: TextResourceContents | BlobResourceContents, known: tuple[str, ...]
) -> TextResourceContents | BlobResourceContents:
    shown: dict[str, str | None] = {
        "uri": masked_text(resource.uri, known),
        "mime_type": _masked_type(resource.mime_type, known),
    }
    if isinstance(resource, TextResourceContents):
        shown["text"] = masked_text(resource.text, known)
    return resource.model_copy(update=shown)


def _hidden(value: JsonValue, url: str | None, known: tuple[str, ...]) -> JsonValue:
    """``value`` with its strings masked: the server's own address as :func:`shown_url` shows it wherever it is
    repeated, then the secrets Dot holds and those that have a form of their own."""
    if isinstance(value, str):
        return _masked_text(value, url, known)
    if isinstance(value, list):
        return [_hidden(item, url, known) for item in value]
    if isinstance(value, dict):
        return {key: _hidden(item, url, known) for key, item in value.items()}
    return value


def hidden_typed(text: str, typed: tuple[str, ...]) -> str:
    """``text`` with every value of ``typed``, what the owner just gave, masked however short it is (item 4041): the
    secrets Dot holds are masked from a length on, and only while Dot holds them."""
    return mask_values(text, typed, SECRET_MASK, 1)


def hidden_values(value: JsonValue, typed: tuple[str, ...]) -> JsonValue:
    """``value`` with its strings masked by :func:`hidden_typed`, the names of its fields kept."""
    if isinstance(value, str):
        return hidden_typed(value, typed)
    if isinstance(value, list):
        return [hidden_values(item, typed) for item in value]
    if isinstance(value, dict):
        return {key: hidden_values(item, typed) for key, item in value.items()}
    return value


def _context_url(context: Mapping[str, JsonValue]) -> str | None:
    address: JsonValue = context.get("url")
    return address if isinstance(address, str) else None


def masked_context(context: Mapping[str, JsonValue]) -> JsonObject:
    """What an error of an MCP server tells, with keys in the address, arguments, causes and stderr masked."""
    return _masked_context(context, _context_url(context), known_secrets(filled=True))


def masked_error(error: DotError) -> tuple[str, JsonObject]:
    """The message and context of an MCP error, both safe to show or log."""
    known: tuple[str, ...] = known_secrets(filled=True)
    url: str | None = _context_url(error.context)
    return _masked_text(error.message, url, known), _masked_context(error.context, url, known)


def _masked_context(context: Mapping[str, JsonValue], url: str | None, known: tuple[str, ...]) -> JsonObject:
    arguments: JsonValue = context.get("args")
    masked: dict[str, JsonValue] = {}
    for key, value in context.items():
        if key == "url" and url is not None:
            masked[key] = shown_url(url)
        elif key == "args" and isinstance(arguments, list) and all(isinstance(arg, str) for arg in arguments):
            # An option and its value are told apart by the text they make together: --api-key sk-...
            words: str = _masked_text(shlex.join(str(arg) for arg in arguments), url, known)
            try:
                masked[key] = list(shlex.split(words))
            except ValueError:
                masked[key] = [words]
        else:
            masked[key] = _hidden(value, url, known)
    return masked
