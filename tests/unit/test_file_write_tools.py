"""The one list of the tools that write a file (item 4250), held against the code's own names: every
tool of Dot's that writes, by what its own classification says, and every tool of OpenCode's whose
permission is "edit" according to the hand-maintained ``EDIT_TOOLS`` in ``opencode/run.py``, under the timeline's
prefix. The test checks the shared list against those names and Dot's live classifications; it cannot detect an
upstream OpenCode tool that the tuple does not yet name. No name is written out in this test but the legacy one's."""

from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from dotagent.opencode.run import EDIT_TOOLS, TOOL_PREFIX
from dotagent.opencode.server import ASKED_ACTIONS
from dotagent.store.file_writes import FILE_WRITE_TOOLS, LEGACY_FILE_WRITE_TOOLS
from dotagent.tools import files
from dotagent.tools.base import ToolContext
from dotagent.tools.files import build_file_tools


async def test_the_list_holds_every_write_tool_the_code_names(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Classification resolves the path through macOS folder flags; the kind it answers is the same
    # with the path taken as named in the workspace.
    monkeypatch.setattr(files, "expand_path", lambda raw, workspace: workspace / raw)
    monkeypatch.setattr(files, "classify_path", lambda *args: "workspace")
    for name in ("runs_as_git_code", "in_launch_agents", "is_shell_start_file"):
        monkeypatch.setattr(files, name, lambda path: False)
    context = cast(
        ToolContext, SimpleNamespace(workspace=tmp_path, runtime=SimpleNamespace(protected=(), dot_paths=()))
    )
    own: set[str] = set()
    for tool in build_file_tools():
        # The least a call of it can be made with, from its own schema: what it classifies as is
        # whether it writes, as the gate weighs it.
        required: list[str] = tool.spec.parameters.get("required", [])
        prepared = await tool.prepare({name: "notes.txt" for name in required}, context)
        if prepared.action.kind == "write":
            own.add(tool.spec.name)
    assert own, "Dot's file tools include ones that write"
    # OpenCode's write tools ask permission as "edit", the action Dot agrees to or refuses.
    assert "edit" in ASKED_ACTIONS
    theirs: set[str] = {f"{TOOL_PREFIX}{tool}" for tool in EDIT_TOOLS}
    assert set(FILE_WRITE_TOOLS) == own | theirs | set(LEGACY_FILE_WRITE_TOOLS)
    # Legacy is only what is really gone: the other engine's tool before version 2, which item 3824
    # took out of the narration and nothing writes today. It is no current tool of either engine.
    assert set(LEGACY_FILE_WRITE_TOOLS) == {"opencode_multiedit"}
    assert not set(LEGACY_FILE_WRITE_TOOLS) & (own | theirs)
