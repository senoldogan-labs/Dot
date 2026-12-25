"""A skill's example prompt (item 2863): the optional ``example`` of its frontmatter, kept as written (trimmed, cut to
:data:`EXAMPLE_CHARS`), left out when it is no text, and offered by the palette for the owner's Try."""

from pathlib import Path

from dotagent.skills.parse import parse_skill
from dotagent.skills.types import EXAMPLE_CHARS, Skill

_PATH: Path = Path("/tmp/skills/weekly-mail/SKILL.md")


def _text(extra: str) -> str:
    return f"---\nname: weekly-mail\ndescription: Send the weekly mail.\n{extra}---\nSend it.\n"


def test_a_long_example_is_cut_to_the_most() -> None:
    skill: Skill = parse_skill(_PATH, _text(f"example: {'word ' * 500}\n"), "home")
    assert skill.example is not None
    assert len(skill.example) <= EXAMPLE_CHARS
    assert skill.example.startswith("word word")
