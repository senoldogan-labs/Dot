"""A skill counts as read only for the ranges of its current text that stand whole in the history (item 3649):
a part read, a changed version, a shortened old result and a bare opening tag all leave ranges missing, and
the missing ranges are what is read again before the step that needs them."""

from pathlib import Path

from dotagent.agent.compact import shrink_old_tool_results
from dotagent.llm.types import Message, ToolCall, tool_message
from dotagent.skills.types import Skill
from dotagent.tools.skill import missing_skill_ranges, next_skill_read, render_skill

STEP: str = "REQUIRED STEP: quote the register entry before answering."
BODY: str = ("Opening words. " * 200) + STEP + (" Closing words." * 200)


def _skill(body: str = BODY) -> Skill:
    return Skill(
        name="learned-check", description="x", root=Path("/skills/learned-check"), body=body, source="learned", icon="x"
    )


def _complete(contents: list[str], skill: Skill, room: int = 3000) -> list[str]:
    """Read the missing ranges of ``skill`` into ``contents`` as the loop does before a step."""
    attempted: set[tuple[str, int]] = set()
    while (start := next_skill_read(contents, skill, attempted)) is not None:
        attempted.add((skill.name, start))
        contents.append(render_skill(skill, [], "abcd1234", start, room))
    return contents


def test_a_part_read_leaves_the_rest_missing_until_it_is_read() -> None:
    skill: Skill = _skill()
    contents: list[str] = [render_skill(skill, [], "abcd1234", 0, 3000)]
    missing: tuple[tuple[int, int], ...] = missing_skill_ranges(contents, skill)
    assert missing and missing[0][0] > 0 and missing[-1][1] == len(BODY)
    assert STEP not in contents[0] or missing  # the part alone is not the whole read
    _complete(contents, skill)
    assert missing_skill_ranges(contents, skill) == ()
    assert any(STEP in content for content in contents)


def test_a_changed_version_is_not_read_from_the_old_text() -> None:
    old: Skill = _skill()
    contents: list[str] = [render_skill(old, [], "abcd1234", 0, 100000)]
    assert missing_skill_ranges(contents, old) == ()
    changed: Skill = _skill(BODY.replace("quote the register entry", "quote the ledger entry"))
    assert missing_skill_ranges(contents, changed) == ((0, len(changed.body)),)
    _complete(contents, changed)
    assert missing_skill_ranges(contents, changed) == ()
    assert any("quote the ledger entry" in content for content in contents)


def test_a_shortened_old_result_no_longer_counts_as_read_in_full() -> None:
    skill: Skill = _skill()
    call: ToolCall = ToolCall(id="c1", name="skill", arguments={"name": skill.name})
    whole: Message = tool_message(call, render_skill(skill, [], "abcd1234", 0, 100000), ())
    assert missing_skill_ranges([whole.content], skill) == ()
    shrunk: list[Message] = shrink_old_tool_results([whole], 0)
    assert len(shrunk[0].content) < len(whole.content)
    # The opening tag survives the shortening; the read does not.
    assert "<skill_content" in shrunk[0].content
    assert missing_skill_ranges([shrunk[0].content], skill) == ((0, len(BODY)),)
    contents: list[str] = _complete([shrunk[0].content], skill)
    assert missing_skill_ranges(contents, skill) == ()
    assert any(STEP in content for content in contents[1:])


def test_an_opening_tag_alone_is_never_a_full_read() -> None:
    skill: Skill = _skill()
    tag: str = '<skill_content nonce="abcd1234" name="learned-check">'
    assert missing_skill_ranges([tag], skill) == ((0, len(BODY)),)
    assert next_skill_read([tag], skill, set()) == 0


def test_a_reopened_chat_reads_the_missing_range_before_the_step() -> None:
    # What a reopened chat's stored history holds: the first part of the skill, read in an earlier run,
    # with the required step in the part that was never loaded.
    skill: Skill = _skill()
    stored: list[str] = [render_skill(skill, [], "abcd1234", 0, 2000)]
    assert not any(STEP in content for content in stored)
    contents: list[str] = _complete(list(stored), skill)
    assert missing_skill_ranges(contents, skill) == ()
    assert any(STEP in content for content in contents)


def test_only_skills_this_run_needs_are_completed_in_a_reopened_chat() -> None:
    from dotagent.agent.loop import _needed_skill_names
    from dotagent.llm.types import assistant_message, user_message

    skill: Skill = _skill()
    old_part: Message = tool_message(
        ToolCall(id="c0", name="skill", arguments={"name": skill.name}),
        render_skill(skill, [], "abcd1234", 0, 2000),
        (),
    )
    goal: Message = user_message("Check the claim again.", ())
    # An earlier run's part, before this run's goal: not this run's to complete on its own.
    assert _needed_skill_names([old_part, goal], goal, ()) == ()
    # Named for this run (picked, or the same goal as the run the skill was learned from): needed whole.
    assert _needed_skill_names([old_part, goal], goal, (skill.name,)) == (skill.name,)
    # Read by this run since its goal: needed whole at the steps after.
    asked: Message = assistant_message("", None, (ToolCall(id="c1", name="skill", arguments={"name": skill.name}),))
    assert _needed_skill_names([goal, asked, old_part], goal, ()) == (skill.name,)
