"""Which calls of a run and of its helpers, as the store's events tell of them, began and never ended (items 4209 and
4221)."""

from pathlib import Path

import pytest

from dotagent.core.types import JsonObject
from dotagent.store.db import Store
from dotagent.store.models import RunRecord

_START: str = "tool_call"
_END: str = "tool_result"
_SHELL: JsonObject = {"call_id": "c1", "tool": "shell"}
_NESTED: JsonObject = {**_SHELL, "via": "code", "parent_call_id": "c0"}


@pytest.mark.parametrize(
    ("told", "left"),
    [
        pytest.param([(_START, "run", _SHELL), (_END, "run", _SHELL)], [], id="ended"),
        pytest.param([(_START, "run", _SHELL)], [0], id="cut"),
        pytest.param([(_START, "helper", _SHELL), (_END, "run", _SHELL)], [0], id="another run's result"),
        pytest.param([(_START, "run", _SHELL), (_END, "run", {**_SHELL, "tool": "ls"})], [0], id="another tool's"),
        pytest.param([(_START, "run", _NESTED), (_END, "run", _SHELL)], [0], id="a code's call, not the model's"),
        pytest.param([(_START, "run", _NESTED), (_END, "run", _NESTED)], [], id="a code's call, ended"),
        pytest.param([(_START, "run", _SHELL), (_END, "run", _SHELL), (_START, "run", _SHELL)], [2], id="a used id"),
        pytest.param([(_START, "run", _SHELL), (_START, "run", _SHELL), (_END, "run", _SHELL)], [0], id="one of two"),
        pytest.param([(_END, "run", _SHELL), (_START, "run", _SHELL)], [1], id="a result before its call"),
        pytest.param([(_START, "helper", _SHELL), (_START, "run", _SHELL)], [0, 1], id="oldest first"),
    ],
)
async def test_a_result_ends_the_newest_open_call_of_its_run_id_tool_and_origin(
    tmp_path: Path, told: list[tuple[str, str, JsonObject]], left: list[int]
) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        runs: dict[str, str] = {}
        for name in ("run", "helper"):
            thread = await store.create_thread(name, "test")
            made: RunRecord = await store.create_run(
                thread.id, "goal", "task", "ollama:m", runs.get("run"), "test", "medium", "standard", None, "ask",
                False, None, None,
            )  # fmt: skip
            runs[name] = made.id
        # Each event says its place, as no other field tells two calls of one identity apart.
        for at, (kind, name, data) in enumerate(told):
            await store.add_event(runs[name], kind, {**data, "args": {"at": at}})
        wanted: list[tuple[str, JsonObject]] = [(runs[told[at][1]], {"at": at}) for at in left]
        assert [(event.run_id, event.data["args"]) for event in await store.open_calls(runs["run"])] == wanted
    finally:
        await store.close()
