"""Items 4097 and 4392: a tool the program a run is handed to runs side by side is one Dot itself runs beside others."""

from dotagent.config import load_default_config
from dotagent.opencode.bridge import SIDE_BY_SIDE_TOOLS


def test_every_side_by_side_tool_exists_and_runs_beside_others() -> None:
    # Imported here: the registry's modules load macOS frameworks, which have their stand-ins only once a test runs.
    from dotagent.runtime import _tool_groups
    from dotagent.tools.registry import ToolRegistry, build_registry

    registry: ToolRegistry = build_registry(_tool_groups(load_default_config(), True))
    assert set(registry.tools) >= SIDE_BY_SIDE_TOOLS
    assert all(registry.tools[name].parallel_safe for name in SIDE_BY_SIDE_TOOLS)
