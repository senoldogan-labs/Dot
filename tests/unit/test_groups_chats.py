"""The chat tools are in a group named for what they are (item 3049, issue #1959 finding F20): ``chats``, not
``office``, which also names the Word, Excel and PowerPoint files ``src/dotagent/office.py`` reads. The desktop
group's line names the deep-os skill, so a run doing a Mac task finds its command map (finding F16).
"""

from types import SimpleNamespace

import pytest

from dotagent.store.models import ChatHit, ThreadRecord
from dotagent.tools import search_chats
from dotagent.tools.groups import _GROUP_OF_TOOL, _PURPOSES, group_lines, group_of
from dotagent.tools.search_chats import MOST_HITS, build_search_chats_tools

CHAT_TOOLS: tuple[str, ...] = (
    "agents_now",
    "read_agent_chat",
    "chats",
    "read_chat",
    "search_chats",
    "send_to_chat",
)


def test_the_chat_tools_are_in_the_chats_group_not_office() -> None:
    assert [group_of(tool) for tool in CHAT_TOOLS] == ["chats"] * len(CHAT_TOOLS)
    assert "office" not in _GROUP_OF_TOOL.values()
    assert "office" not in _PURPOSES
    assert group_lines(CHAT_TOOLS)[0].startswith("- chats: what the other agents do now")


def test_the_desktop_group_line_names_the_deep_os_skill() -> None:
    (line,) = group_lines(["desktop_act", "apple_script"])
    assert "deep-os" in line


async def test_search_chats_says_when_it_stopped_at_its_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 4094: 0 and 7 hits say nothing of a limit; 8 returned (of 8 or of 9 there) say before the hits that
    the search stopped at its limit, that more may exist, and to search with a rarer word."""
    monkeypatch.setattr(search_chats, "known_secrets", lambda filled: ())
    counts = {"quince4094": 0, "rowan4094": 7, "sorbus4094": 8, "tamarind4094": 9}

    class Store:
        async def search_chat_text(self, terms: tuple[str, ...], limit: int) -> list[ChatHit]:
            return [
                ChatHit(thread_id=f"t{number}", seq=number, kind="m", ref="user", snippet=f"[{terms[0]}] note")
                for number in range(min(counts[terms[0]], limit))
            ]

        async def get_thread(self, thread_id: str) -> ThreadRecord:
            return ThreadRecord(id=thread_id, title="A chat", source="ui", created_at=0.0, updated_at=0.0, team_id=None)

        async def message_run(self, thread_id: str, seq: int) -> None:
            return None

        async def chat_ever_tainted(self, thread_id: str) -> bool:
            return False

    ctx = SimpleNamespace(runtime=SimpleNamespace(store=Store()))
    (tool,) = build_search_chats_tools()
    for word, count in counts.items():
        prepared = await tool.prepare({"mode": "find", "query": word}, ctx)  # type: ignore[arg-type]
        text: str = (await prepared.run(ctx)).text  # type: ignore[arg-type]
        if count == 0:
            assert text == f"No chat says '{word}'."
        elif count < MOST_HITS:
            assert text.startswith(f"{count} hits, the best first.")
            assert "stopped at its limit" not in text
        else:
            head, _, _ = text.partition("\n- ")
            assert f"{MOST_HITS} hits" in head
            assert "stopped at its limit" in head and "more may exist" in head and "rarer word" in head
