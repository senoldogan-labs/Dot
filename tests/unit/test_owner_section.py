"""The owner section (item 587, H2, item 2726): it holds the owner's own lines alone, each marked as theirs and never
checked, and the mark is the one the gate guards. A section stored before Dot stopped writing lines of its own still
loads, and those lines are dropped.
"""

from pathlib import Path

from dotagent.agent.prompt import AgentBrief, build_system_prompt, collect_prompt_inputs
from dotagent.memory.service import OWNER_MARK, OwnerSection, owner_prompt_lines, set_owner_lines
from dotagent.store.db import Store


def test_a_site_the_owner_writes_by_its_domain_stands_as_they_wrote_it() -> None:
    """The owner's own lines are never checked (the memory doc says so): their domain stays, marked as theirs."""
    own: str = "I read the news on bbc.co.uk and my code is on github.com."
    assert owner_prompt_lines(OwnerSection(owner_lines=(own,), updated_at=1.0)) == (f"{OWNER_MARK} {own}",)


async def test_the_owners_lines_are_saved_whole_and_the_time_never_goes_back(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        first: OwnerSection = await set_owner_lines(store, ("I read Turkish.",), 5.0)
        assert (first.owner_lines, first.updated_at) == (("I read Turkish.",), 5.0)
        later: OwnerSection = await set_owner_lines(store, ("I read Turkish.", "I work from Oulu."), 3.0)
        assert (later.owner_lines, later.updated_at) == (("I read Turkish.", "I work from Oulu."), 5.0)
    finally:
        await store.close()


def test_the_prompt_names_the_mark_the_gate_guards() -> None:
    inputs = collect_prompt_inputs(
        "task",
        "ui",
        "balanced",
        "ask",
        "wait",
        False,
        False,
        Path("/tmp/work"),
        [],
        0,
        ["shell", "read_file"],
        [],
        0,
        [],
        AgentBrief(name="Ada", role="role", instructions="Ada's instructions.", made_by_dot=True, team=""),
        [],
        [f"{OWNER_MARK} I write Turkish."],
        None,
        "full",
    )
    assert f"a line marked {OWNER_MARK} is the user's own and outranks the notes" in build_system_prompt(inputs)
