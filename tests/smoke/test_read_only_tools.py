"""Item 4097: a tool marked read-only to the program a run is handed to is one Dot itself runs beside others."""

from dotagent.config import load_default_config
from dotagent.opencode.bridge import READ_ONLY_TOOLS


def test_every_read_only_tool_exists_and_runs_beside_others() -> None:
    # Imported here: the registry's modules load macOS frameworks, which have their stand-ins only once a test runs.
    from dotagent.runtime import _tool_groups
    from dotagent.tools.registry import ToolRegistry, build_registry

    registry: ToolRegistry = build_registry(_tool_groups(load_default_config(), True))
    assert set(registry.tools) >= READ_ONLY_TOOLS
    assert all(registry.tools[name].parallel_safe for name in READ_ONLY_TOOLS)
