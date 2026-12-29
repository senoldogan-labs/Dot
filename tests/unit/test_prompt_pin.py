"""A chat keeps the instructions it began with, and is told what changed in a note (item 2268): the kept prompt is the
same bytes while only what it lists moves, each note says every difference from the instructions and only when it is
news, and the rules, a history written anew and differences grown long write the instructions again."""

from hashlib import sha256
from itertools import product
from pathlib import Path

from dotagent.agent.loop import notes_again
from dotagent.agent.prompt import (
    AgentBrief,
    PromptInputs,
    PromptSection,
    build_system_prompt,
    collect_prompt_inputs,
    prompt_sections,
    rules_text,
)
from dotagent.agent.prompt_pin import (
    BACK_NOTE,
    CHANGES_LEAD,
    REPIN_CHARS,
    PinnedPrompt,
    PromptPin,
    changes_note,
    holds_note,
    note_to_tell,
    pin_prompt,
    rules_digest,
)
from dotagent.skills.types import SKILL_TOOL, Skill
from dotagent.tools.meta import USE_TOOLS_TOOL
from dotagent.tools.team import MESSAGE_AGENT_TOOL

# Every general ability (item 3655), so a listed tool coming or going changes what the instructions list, not
# the rules that name the run's abilities.
_TOOLS: list[str] = [
    "shell", USE_TOOLS_TOOL, SKILL_TOOL, MESSAGE_AGENT_TOOL, "browser_open", "calendar_events",
    "read_file", "browser_act", "desktop_act", "web_search", "memory", "schedule_create", "finish",
    "update_plan",
]  # fmt: skip


def _skill(name: str) -> Skill:
    return Skill(name=name, description=f"How to do {name}.", root=Path(f"/skills/{name}"), body="", source="home")


def _bot(name: str) -> AgentBrief:
    return AgentBrief(name=name, role=f"Does {name}.", instructions="", made_by_dot=False, team="")


def _inputs(
    tools: list[str], skills: list[Skill], team: list[AgentBrief], approvals: str = "yolo", today: str = "Monday"
) -> PromptInputs:
    inputs: PromptInputs = collect_prompt_inputs(
        "task", "ui", "aggressive", approvals, "wait", False, False, Path("/tmp/work"), [], 0,
        tools, skills, 0, [], None, team, (), None, "full",
    )  # fmt: skip
    return inputs.model_copy(update={"today_text": today})


def _pinned(inputs: PromptInputs, version: int, pin: PromptPin | None, tail: str = "") -> PinnedPrompt:
    return pin_prompt(prompt_sections(inputs), rules_digest(rules_text(inputs), tail), tail, version, pin, ())


def _under(note: str) -> str:
    """A run's stored note with ``note`` in it, between how it was started and the time of day."""
    return f"[system note] How this run was started\n- by the user\n\n{note}\n\n[system note] It is now 09:00 EET."


def test_a_chats_first_instructions_are_the_prompt_as_it_stands_and_tell_nothing() -> None:
    inputs: PromptInputs = _inputs(_TOOLS, [_skill("invoices")], [_bot("Scout")])
    first: PinnedPrompt = _pinned(inputs, 0, None)
    assert first.system == build_system_prompt(inputs)
    assert (first.reason, first.since, first.changed) == ("first", "", ())
    assert note_to_tell(first.since, ["Find three leads."]) == ""


def test_what_the_instructions_list_changes_and_the_chat_keeps_the_same_bytes_and_is_told_once() -> None:
    """A skill learned, a bot made, a tool group gone and the day turned between two messages: the second run sends
    the first's prompt, and one note under its message says every difference."""
    began: PromptInputs = _inputs(_TOOLS, [_skill("invoices")], [_bot("Scout")])
    first: PinnedPrompt = _pinned(began, 0, None)
    later: PromptInputs = _inputs(
        [name for name in _TOOLS if name != "browser_open"],
        [_skill("invoices"), _skill("timesheets")],
        [_bot("Scout"), _bot("Editor")],
        today="Tuesday",
    )
    second: PinnedPrompt = _pinned(later, 0, first.pin)
    assert second.reason == "kept" and second.system == first.system and second.pin == first.pin
    assert set(second.changed) == {"groups", "skills", "team", "environment"}
    note: str = note_to_tell(second.since, ["Find three leads."])
    assert note.startswith(CHANGES_LEAD) and note == second.since
    assert "Skills:\nNow also:\n- timesheets: How to do timesheets." in note
    assert "- Editor: Does Editor." in note
    assert "No longer:\n- browser:" in note
    assert "- Today: Tuesday" in note and "- Today: Monday" in note
    # Nothing the two list alike is told again, and no heading stands among the lines.
    assert "- invoices: How to do invoices." not in note and "- Scout: Does Scout." not in note
    assert "# " not in note
    # The next message finds the same state: the note of the second stands in the chat's history and is not written
    # twice.
    third: PinnedPrompt = _pinned(later, 0, second.pin)
    assert (third.system, third.since) == (first.system, note)
    assert note_to_tell(third.since, ["Find three leads.", _under(note), "And write to the first."]) == ""


def test_whether_the_chat_was_told_is_read_from_its_history() -> None:
    """A note a rewind took out of the chat, or one a run was cut before writing, is written again: nothing beside the
    chat says it was told. The newest note in it is the one that stands."""
    began: PromptInputs = _inputs(_TOOLS, [_skill("invoices")], [])
    first: PinnedPrompt = _pinned(began, 0, None)
    one: str = _pinned(_inputs(_TOOLS, [_skill("invoices"), _skill("timesheets")], []), 0, first.pin).since
    two: str = _pinned(
        _inputs(_TOOLS, [_skill("invoices"), _skill("timesheets"), _skill("offers")], []), 0, first.pin
    ).since
    # Every note says every difference from the instructions, not from the note before.
    assert "- timesheets:" in two and "- offers:" in two and two.startswith(one[: len(CHANGES_LEAD)])
    assert note_to_tell(one, ["Hello."]) == one
    assert note_to_tell(one, ["Hello.", _under(one)]) == ""
    # The rewind took the message that held it out: told again.
    assert note_to_tell(one, ["Hello."]) == one
    # Another state than the newest note says: told whole, also when the older note begins as this one does.
    assert note_to_tell(two, ["Hello.", _under(one)]) == two
    assert note_to_tell(one, ["Hello.", _under(two)]) == one
    assert holds_note(_under(two), two) and not holds_note(_under(two), one)
    # Back to what the instructions say: one line says so, once.
    assert note_to_tell("", ["Hello.", _under(one)]) == BACK_NOTE
    assert note_to_tell("", ["Hello.", _under(one), _under(BACK_NOTE)]) == ""
    assert note_to_tell(one, ["Hello.", _under(one), _under(BACK_NOTE)]) == one
    # A run that sends the instructions of the moment (the owner's Claude plan, a small window) asks with no
    # difference: a note of the kept ones that stands is said to hold no more, once. In a text that holds a session's
    # messages in one, the last note is the newest.
    session: str = f"Hello.\n\n{_under(one)}\n\nNext.\n\n{_under(BACK_NOTE)}"
    assert note_to_tell("", [session]) == ""
    assert note_to_tell("", [f"{session}\n\nMore.\n\n{_under(two)}"]) == BACK_NOTE
    assert note_to_tell(two, [f"{session}\n\nMore.\n\n{_under(two)}"]) == ""
    # A note at the end of its message (handed again after a compaction, with nothing recalled) is held too.
    assert note_to_tell(one, ["A summary.", f"[system note] How this run was started\n\n{one}"]) == ""


def test_the_rules_are_never_kept() -> None:
    """Another approval mode, the owner's free mode switched on (the tail) or a history written anew: the instructions
    are written again as they stand, and nothing of the old ones is sent."""
    began: PromptInputs = _inputs(_TOOLS, [_skill("invoices")], [])
    first: PinnedPrompt = _pinned(began, 0, None)
    asked: PromptInputs = _inputs(_TOOLS, [_skill("invoices"), _skill("timesheets")], [], approvals="ask")
    again: PinnedPrompt = _pinned(asked, 0, first.pin)
    assert (again.reason, again.since, again.system) == ("rules", "", build_system_prompt(asked))
    # Which listed parts had moved by then stands beside the reason, for the record.
    assert "skills" in again.changed
    free: PinnedPrompt = _pinned(began, 0, first.pin, tail="\n\nFree mode is on.")
    assert free.reason == "rules" and free.system.endswith("Free mode is on.")
    rewritten: PinnedPrompt = _pinned(_inputs(_TOOLS, [_skill("timesheets")], []), 1, first.pin)
    assert (rewritten.reason, rewritten.since) == ("history", "")
    assert rewritten.pin.version == 1 and "timesheets" in rewritten.system and "invoices" not in rewritten.system
    # A note of the instructions before, still in the chat's history, is said to hold no more.
    old: str = _pinned(_inputs(_TOOLS, [_skill("invoices"), _skill("timesheets")], []), 0, first.pin).since
    assert note_to_tell(again.since, ["Hello.", _under(old)]) == BACK_NOTE


def test_differences_grown_long_write_the_instructions_again() -> None:
    began: PromptInputs = _inputs(_TOOLS, [_skill("invoices")], [])
    first: PinnedPrompt = _pinned(began, 0, None)
    many: list[Skill] = [_skill(f"skill-{number}-{'x' * 80}") for number in range(60)]
    grown: PinnedPrompt = _pinned(_inputs(_TOOLS, many, []), 0, first.pin)
    assert grown.reason == "size" and grown.since == ""
    assert len(changes_note(["skills"], first.pin.pinned, grown.pin.pinned)) > REPIN_CHARS


def test_a_part_that_went_whole_is_named_by_its_heading_once() -> None:
    sections: list[PromptSection] = [
        PromptSection(key="calendars", text="# Calendars\n- Read the phone first.", listed=True)
    ]
    first: PinnedPrompt = pin_prompt(sections, "digest", "", 0, None, ())
    gone: PinnedPrompt = pin_prompt(
        [PromptSection(key="calendars", text="", listed=True)], "digest", "", 0, first.pin, ()
    )
    assert gone.since == f"{CHANGES_LEAD}\n\nCalendars:\nNo longer:\n- Read the phone first."
    assert gone.system == first.system


def test_kept_instructions_that_hold_a_value_saved_as_a_secret_since_are_written_again() -> None:
    """Item 2376: a kept part was masked only as it was written, so a value saved as a secret after that went to the
    provider with every later message of the chat; such instructions are written again, from the parts as they stand,
    which are masked."""
    value: str = "sk-abc123def456ghi"
    first: PinnedPrompt = pin_prompt(
        [PromptSection(key="memory", text=f"# Memory\n- The key is {value}", listed=True)], "digest", "", 0, None, ()
    )
    masked: list[PromptSection] = [PromptSection(key="memory", text="# Memory\n- The key is ***", listed=True)]
    again: PinnedPrompt = pin_prompt(masked, "digest", "", 0, first.pin, (value,))
    assert again.reason == "secret" and value not in again.system and value not in str(again.pin.pinned)
    assert pin_prompt(masked, "digest", "", 0, again.pin, (value,)).reason == "kept"


def test_deleting_an_owner_memory_line_rewrites_instructions_without_repeating_it() -> None:
    """Item 2927: removing a line from the owner's memory section rewrites the pinned prompt rather than keeping the
    deleted line in the system prompt and repeating it verbatim under ``No longer:``."""
    private_line: str = "- Lives at 123 Example Road."
    first: PinnedPrompt = pin_prompt(
        [PromptSection(key="memory", text=f"# Memory\n- Prefers Turkish.\n{private_line}", listed=True)],
        "digest",
        "",
        0,
        None,
        (),
    )
    # Adding a line keeps the pin for cache reuse.
    added: PinnedPrompt = pin_prompt(
        [
            PromptSection(
                key="memory",
                text=f"# Memory\n- Prefers Turkish.\n{private_line}\n- Works in Oulu.",
                listed=True,
            )
        ],
        "digest",
        "",
        0,
        first.pin,
        (),
    )
    assert added.reason == "kept"
    assert "- Works in Oulu." in added.since

    # Deleting a line forces a repin so the deleted line leaves both the prompt and the delta note.
    deleted: PinnedPrompt = pin_prompt(
        [PromptSection(key="memory", text="# Memory\n- Prefers Turkish.", listed=True)],
        "digest",
        "",
        0,
        first.pin,
        (),
    )
    assert deleted.reason == "memory"
    assert deleted.since == ""
    assert private_line not in deleted.system
    assert private_line not in str(deleted.pin.pinned)
    assert "memory" in deleted.changed


def test_the_same_lines_in_another_order_are_no_change() -> None:
    sections: list[PromptSection] = [
        PromptSection(key="rules", text="Do the work.", listed=False),
        PromptSection(key="skills", text="# Skills\n- a: one\n- b: two", listed=True),
    ]
    first: PinnedPrompt = pin_prompt(sections, "digest", "", 0, None, ())
    turned: list[PromptSection] = [
        sections[0],
        PromptSection(key="skills", text="# Skills\n- b: two\n- a: one", listed=True),
    ]
    second: PinnedPrompt = pin_prompt(turned, "digest", "", 0, first.pin, ())
    assert (second.since, second.changed, second.system) == ("", (), first.system)
    # A heading that differs alone is no change either: a note names a part by it and lists none.
    headed: list[PromptSection] = [
        sections[0],
        PromptSection(key="skills", text="# Your skills\n- a: one\n- b: two", listed=True),
    ]
    assert pin_prompt(headed, "digest", "", 0, first.pin, ()).changed == ()


def test_after_a_compaction_the_differences_are_handed_again_unless_the_note_is_still_there() -> None:
    """The run sends its chat's kept instructions whatever a summary kept: a note the compaction folded away is handed
    again with the note of how the run was started and the notes recalled for it; one still in the context is not."""
    since: str = f"{CHANGES_LEAD}\n\nSkills:\nNow also:\n- timesheets: How to do timesheets."
    assert notes_again("started", "", since, ["a summary"], "recalled") == f"started\n\n{since}\n\nrecalled"
    assert notes_again("started", "goal\nstarted", since, ["goal", _under(since)], "") == ""
    assert notes_again("started", "goal\nstarted", "", ["goal", "started"], "") == ""


def test_blank_owner_preferences_keep_the_prior_prompt_and_pin() -> None:
    bot = _bot("Scout").model_copy(update={"role": "Research", "instructions": "Cite sources."})
    tools = ["shell", "help_find", "browser_open", "calendar_events", "browser_create_login", "message_agent"]
    fixed = {"today_text": "Monday", "home": "/Users/owner", "user": "owner", "os_version": "26.0"}
    digest = sha256()
    for mode, style, approvals, agent in product(
        ("chat", "task", "research"), ("full", "lean"), ("ask", "yolo"), (None, bot)
    ):
        inputs = _inputs(tools, [], [bot], approvals).model_copy(
            update={**fixed, "mode": mode, "style": style, "preset": "balanced", "goal_mode": True, "agent": agent}
        )
        digest.update((build_system_prompt(inputs) + "\0" + rules_digest(rules_text(inputs), "")).encode())
    # Captured on 03d553e before these four optional preferences were rendered, and recaptured when item 3241 removed
    # the two Safari lines from the prompt (the safari group line and the safari_read, safari_act mention), and again
    # when item 3579 added "greet" to the Communication line and the goal checker's rule, and again when item
    # 3655 built the opening and the tool-kind sections from the tools offered: this test's own list (not
    # _TOOLS, which gives every general ability) is a bounded run's, a shell and a browser that opens and reads
    # pages without browser_act, so it gets the browser section's read lines and fence and no line on typing a
    # password. Recaptured again when item 3792 made the work text's hesitation and permission lines stop naming
    # ask_user to a run not offered it: this list has no ask_user, so those two lines read "stop and report what
    # holds you back" and "Never ask permission for an action". Recaptured again when item 4071 made the lean text's
    # human check line say that Dot hands a Cloudflare challenge page to the owner after three tries. Recaptured when
    # item 4097 left the lines on Dot's file tools out of a run without edit_file, which this list has not, when
    # item 4080 made the lean text say that any check is left to the owner on a card after three tries, and when item
    # 4100 left out the other lines that name a tool the run lacks, the preset of a yolo run and the goal check's
    # words, gated the vault lines on their own tools and trimmed the lean text under half of the full one again.
    # Recaptured when item 4377 made scope_add and scope_list one tool, scope, which the security line names, and when
    # item 4419 took out of the full text what the tools say of themselves.
    assert digest.hexdigest() == "ca35c54b5eeca30066dd7a1343ca64cd71010d4a8876c24e8f6955ef8db9edda"
