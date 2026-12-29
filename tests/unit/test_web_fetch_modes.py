"""``web_fetch`` has three modes (item 2773): the reading of a page, of many pages and of fields in pages, which were
``web_fetch``, ``web_crawl`` and ``web_extract``. A call is held to the limits of its mode, and a call that names a
field of another mode, or a mode there is not, is refused with the words that tell what it can send."""

from types import SimpleNamespace
from typing import Any, cast

import pytest

from dotagent.agent.executor import call_traits
from dotagent.core.errors import ToolInputError
from dotagent.tools.context import ToolContext
from dotagent.tools.registry import RENAMED_TOOLS, current_tool_names
from dotagent.tools.web import WEB_MODES, build_web_tools

_TOOL = next(tool for tool in build_web_tools() if tool.spec.name == "web_fetch")
# A refused call never reaches the run's context but to hide what a login filled from the error: the arguments are
# checked first.
_NO_CONTEXT: ToolContext = cast(
    ToolContext, SimpleNamespace(thread_id="chat", browser=SimpleNamespace(mask_held=lambda *_: None))
)


def test_the_schema_lists_the_modes_and_every_field_of_every_mode() -> None:
    properties: dict[str, Any] = cast(dict[str, Any], _TOOL.spec.parameters["properties"])
    assert set(properties) == {"mode", "url", "start", "scope", "max_pages", "max_depth", "sources", "fields"}
    assert properties["mode"]["enum"] == list(WEB_MODES) == ["text", "crawl", "fields"]
    assert not _TOOL.spec.parameters.get("required")


@pytest.mark.parametrize(
    ("arguments", "parallel", "timeout", "retry"),
    [
        ({"url": "https://example.com"}, True, 90.0, True),
        ({"mode": "text", "url": "https://example.com"}, True, 90.0, True),
        ({"mode": "crawl", "url": "https://example.com"}, False, 900.0, False),
        ({"mode": "fields", "sources": ["https://example.com"], "fields": []}, True, 600.0, False),
        # A mode there is not is held as a read, and refused when it is prepared.
        ({"mode": "scrape"}, True, 90.0, True),
    ],
)
def test_a_call_is_held_to_the_limits_of_its_mode(arguments: Any, parallel: bool, timeout: float, retry: bool) -> None:
    traits = call_traits(_TOOL, arguments)
    assert (traits.parallel_safe, traits.timeout_s, traits.retry) == (parallel, timeout, retry)
    assert _TOOL.timeout_s == 900.0 and _TOOL.parallel_safe


@pytest.mark.asyncio
async def test_a_mode_there_is_not_is_refused_with_the_modes_there_are() -> None:
    with pytest.raises(ToolInputError, match="mode must be one of text, crawl, fields"):
        await _TOOL.prepare({"mode": "scrape", "url": "https://example.com"}, _NO_CONTEXT)


def test_a_list_of_tools_saved_before_names_the_tool_that_has_the_work_now() -> None:
    assert RENAMED_TOOLS == {
        "web_crawl": "web_fetch",
        "web_extract": "web_fetch",
        "todo_add": "todo",
        "todo_drop": "todo",
        "read_agent_chat": "read_chat",
    }
    assert current_tool_names(["read_file", "web_crawl", "web_fetch", "web_extract"]) == ("read_file", "web_fetch")
    assert current_tool_names(["todo_drop", "todo_add"]) == ("todo",)
