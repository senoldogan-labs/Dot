"""What a save of a note tells the model to do next names tools that exist (issue #1959, item 3072).

Item 2775 made the notes' writes the actions of one tool, ``memory``. The words a save answers with still told the
model to use ``memory_update`` and ``memory_forget``, two names no tool has, so the one move that kept a note true
was a call the registry refuses.
"""

import re

from dotagent.memory.service import MemoryHit, SavedMemory
from dotagent.memory.supersede import Replacing
from dotagent.store.models import MemoryRecord
from dotagent.tools.memory import MEMORY_ACTIONS, MEMORY_TOOL, build_memory_tools, render_saved


def _note(identifier: str, content: str) -> MemoryRecord:
    return MemoryRecord(
        id=identifier,
        content=content,
        tags=(),
        created_at=1.0,
        updated_at=1.0,
        source_run=None,
        agent_id=None,
        used_count=0,
        last_used_at=None,
        expires_at=None,
        replaced_by=None,
        tainted=False,
    )


def _saving_with_neighbours() -> Replacing:
    """A save that left one note of the same fact as it was and found one that says nearly the same."""
    saved = SavedMemory(
        record=_note("mem_new", "The owner's dog is called Pip."),
        created=True,
        similar=(MemoryHit(record=_note("mem_near", "The owner has a dog named Pip."), similarity=0.9),),
    )
    return Replacing(saved=saved, replaced=(), kept=(_note("mem_kept", "The owner's dog is Pip, a terrier."),))


def test_the_next_steps_a_save_names_are_tools_and_actions_that_exist() -> None:
    tools: set[str] = {tool.spec.name for tool in build_memory_tools(600)}
    text: str = render_saved(_saving_with_neighbours())
    names: set[str] = set(re.findall(r"\bmemory_[a-z]+\b", text))
    assert names <= tools, f"the save result names {sorted(names - tools)}, which no tool is called"


def test_the_save_result_says_which_action_of_memory_corrects_or_forgets() -> None:
    text: str = render_saved(_saving_with_neighbours())
    assert MEMORY_TOOL in text
    assert {"update", "forget"} <= set(MEMORY_ACTIONS)
    assert "action update" in text
    assert "action forget" in text
