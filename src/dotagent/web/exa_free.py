"""Exa's search without a key (item 4349): the server Exa runs for agents answers a few searches of anyone's, for no
account and no money. The query goes to Exa, so this is asked only once the owner turned it on (``[web] exa_free``):
by a tap on the card Dot shows once under a search in a chat, or in Settings › Web search. With a key of the owner's
(``EXA_API_KEY``) Exa's own search API is asked instead (:mod:`dotagent.web.keyed`).

The answer is one text, a block for each page. Exa says when the free searches are used up for a while: the rung then
sits out as an engine that limits this machine does, and the next one answers."""

import json
import re

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from dotagent.core.errors import WebError, WebThrottledError
from dotagent.web.client import WebClient
from dotagent.web.text import decode_body
from dotagent.web.types import FetchedDocument, SearchHit

_URL: str = "https://mcp.exa.ai/mcp"
_MOST_RESULTS: int = 10
_ANSWER_BYTES: int = 1_000_000
_TITLE_CHARS: int = 200
_SNIPPET_CHARS: int = 600
_ERROR_CHARS: int = 300
# The start of a page's block: its title and address, then its date and author, and the passages after them.
_BLOCK: re.Pattern[str] = re.compile(
    r"^Title: (?P<title>.*)\nURL: (?P<url>https?://\S+)\n"
    r"(?:Published: (?P<date>.*)\n)?(?:Author: .*\n)?(?:Highlights:\n)?",
    re.MULTILINE,
)
# What it says of a query that matches nothing.
_NOTHING_FOUND: re.Pattern[str] = re.compile(r"\bno (?:search )?results\b", re.IGNORECASE)
_SPACES: re.Pattern[str] = re.compile(r"\s+")


class _Loose(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class _Meta(_Loose):
    limited: bool = Field(default=False, alias="ai.exa/rateLimited")


class _Part(_Loose):
    text: str = ""


class _Result(_Loose):
    content: list[_Part] = Field(default_factory=list)
    is_error: bool = Field(default=False, alias="isError")
    meta: _Meta = Field(default_factory=_Meta, alias="_meta")


class _Answer(_Loose):
    result: _Result


def _flat(text: str, limit: int) -> str:
    return _SPACES.sub(" ", text).strip()[:limit]


def free_hits(text: str, max_results: int) -> tuple[SearchHit, ...]:
    """The pages of an answer's text, in its order, each with the start of its passages and its day when it has one."""
    blocks: list[re.Match[str]] = list(_BLOCK.finditer(text))
    ends: list[int] = [*(block.start() for block in blocks[1:]), len(text)]
    hits: list[SearchHit] = []
    for block, end in zip(blocks[:max_results], ends, strict=False):
        day: re.Match[str] | None = re.match(r"\d{4}-\d{2}-\d{2}", block["date"] or "")
        passage: str = _flat(text[block.end() : end], _SNIPPET_CHARS)
        snippet: str = passage if day is None else f"{day.group()}: {passage}"
        hits.append(SearchHit(title=_flat(block["title"], _TITLE_CHARS), url=block["url"], snippet=snippet))
    return tuple(hits)


def _answer_of(document: FetchedDocument, query: str) -> _Result:
    """The result in ``document``: JSON, alone or as the ``data:`` line of an event."""
    text: str = decode_body(document.body, document.charset)
    if document.status == 429:
        raise WebThrottledError("Exa is limiting its free searches (HTTP 429)", {"query": query, "status": 429})
    if document.status != 200:
        raise WebError(
            "Exa's free search did not answer",
            {"query": query, "status": document.status, "body": text[:_ERROR_CHARS]},
        )
    told: list[str] = [line.removeprefix("data:").strip() for line in text.splitlines() if line.startswith("data:")]
    try:
        return _Answer.model_validate_json(told[-1] if told else text).result
    except ValidationError as error:
        raise WebError(
            "Exa's free search answered in a shape Dot does not know",
            {"query": query, "error": str(error)[:_ERROR_CHARS]},
        ) from error


async def search_exa_free(client: WebClient, query: str, max_results: int) -> tuple[SearchHit, ...]:
    """Search with Exa, without a key."""
    arguments: dict[str, str | int] = {"query": query, "numResults": min(max_results, _MOST_RESULTS)}
    request: bytes = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "web_search_exa", "arguments": arguments},
        }
    ).encode()
    document: FetchedDocument = await client.post_json(
        _URL, {"Accept": "application/json, text/event-stream"}, request, _ANSWER_BYTES
    )
    result: _Result = _answer_of(document, query)
    text: str = "\n".join(part.text for part in result.content)
    if result.meta.limited:
        raise WebThrottledError("Exa's free searches are used up for now", {"query": query})
    if result.is_error:
        raise WebError("Exa's free search refused the query", {"query": query, "body": text[:_ERROR_CHARS]})
    hits: tuple[SearchHit, ...] = free_hits(text, max_results)
    if not hits and _NOTHING_FOUND.search(text) is None:
        # Words of another shape are no empty result: the next engine is asked.
        raise WebError("Exa's free search answered in a shape Dot does not know", {"query": query, "body": text[:300]})
    return hits
