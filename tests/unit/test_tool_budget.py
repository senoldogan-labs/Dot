"""The tools Dot offers have a budget (item 2768): how many there are and how many characters their descriptions hold
may not grow, because a model that is sent 129 schemas picks the wrong one of three alike or does not find one (issue
#1959, finding F1). The numbers are read from the checked-in ``tests/fixtures/prompt_surface/tools.json``, which
``tests/unit/test_prompt_surface.py`` holds equal to the registry on a Mac, so that this runs on Linux too. The ceiling
is ``tests/fixtures/tool_budget.json``; a change that shrinks the surface lowers it in the same pull request, and one
that needs more first deletes or merges a tool, as the target in that file says. The twelve largest schemas have a
ceiling of their own, in tokens as the model is sent them (item 3007)."""

import json
import re
from pathlib import Path

import pytest

from dotagent.core.types import FrozenModel
from dotagent.evals.prompt_surface import SURFACE_DIR, tool_sizes, tool_wire_tokens

_ROOT: Path = Path(__file__).resolve().parent.parent.parent
_BUDGET: Path = _ROOT / "tests" / "fixtures" / "tool_budget.json"


class ToolBudget(FrozenModel):
    """The ceiling of the tool count and of the description characters, and the target they are being cut to."""

    tools: int
    description_chars: int
    target_tools: int
    target_description_chars: int
    largest_tools: tuple[str, ...]
    largest_wire_tokens: int


def _tools() -> list[dict[str, object]]:
    tools: list[dict[str, object]] = json.loads((_ROOT / SURFACE_DIR / "tools.json").read_text(encoding="utf-8"))
    return tools


def test_the_tools_do_not_outgrow_their_budget() -> None:
    budget: ToolBudget = ToolBudget.model_validate_json(_BUDGET.read_text(encoding="utf-8"))
    count, described = tool_sizes((_ROOT / SURFACE_DIR / "tools.json").read_text(encoding="utf-8"))
    assert count <= budget.tools, (
        f"{count} tools, over the budget of {budget.tools} (tests/fixtures/tool_budget.json): delete or merge a tool "
        f"before adding one; the target is {budget.target_tools}"
    )
    assert described <= budget.description_chars, (
        f"{described} characters of tool descriptions, over the budget of {budget.description_chars} "
        f"(tests/fixtures/tool_budget.json): shorten a description before adding one; the target is "
        f"{budget.target_description_chars}"
    )


def test_the_twelve_largest_tool_schemas_do_not_outgrow_their_tokens() -> None:
    budget: ToolBudget = ToolBudget.model_validate_json(_BUDGET.read_text(encoding="utf-8"))
    sent: int = tool_wire_tokens((_ROOT / SURFACE_DIR / "tools.json").read_text(encoding="utf-8"), budget.largest_tools)
    assert len(budget.largest_tools) == 12
    assert sent <= budget.largest_wire_tokens, (
        f"{sent} tokens for the schemas of {', '.join(budget.largest_tools)}, over the budget of "
        f"{budget.largest_wire_tokens} (tests/fixtures/tool_budget.json): shorten a description, not a name, a type or "
        "an enum"
    )


def test_the_wire_tokens_of_a_tool_are_its_compact_json_at_the_estimate() -> None:
    tools: str = json.dumps([{"name": "a", "description": "x" * 32, "parameters": {"type": "object"}}, {"name": "b"}])
    assert tool_wire_tokens(tools, ("a",)) == round(
        len('{"name":"a","description":"' + "x" * 32 + '","parameters":{"type":"object"}}') / 3.2
    )
    with pytest.raises(ValueError, match="no tool named c"):
        tool_wire_tokens(tools, ("a", "c"))


def test_the_budget_is_above_its_target() -> None:
    budget: ToolBudget = ToolBudget.model_validate_json(_BUDGET.read_text(encoding="utf-8"))
    assert budget.tools >= budget.target_tools and budget.description_chars >= budget.target_description_chars


def test_the_tools_table_of_runs_names_every_tool() -> None:
    page: str = (_ROOT / "docs" / "runs.md").read_text(encoding="utf-8")
    table: str = page[page.index("\n## Tools\n") : page.index("The shell and the file tools work")]
    missing: list[str] = [str(tool["name"]) for tool in _tools() if f"`{tool['name']}`" not in table]
    assert not missing, f"docs/runs.md, Tools, does not name: {', '.join(missing)}"


def test_the_limits_page_counts_the_tools_the_registry_has() -> None:
    page: str = (_ROOT / "docs" / "limits.md").read_text(encoding="utf-8")
    found: re.Match[str] | None = re.search(r"\((\d+) with the desktop on\)", page)
    assert found is not None, "docs/limits.md no longer says '(N with the desktop on)'"
    assert int(found.group(1)) == len(_tools()), (
        f"docs/limits.md says {found.group(1)} tools with the desktop on and the registry has {len(_tools())}"
    )
