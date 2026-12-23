"""A shared bot's file is read strictly (item 3989): JSON-looking text is refused as JSON, never taken for
instructions, a file nested too deep is a refusal and not a server error, and the look for a secret reads the
parsed tools, needs and source as well as the words."""

import json

import pytest

from dotagent.agent.template_profile import draft_of_text
from dotagent.core.errors import InvalidValueError

_SHARED: dict[str, object] = {
    "format": "dot-agent",
    "version": 1,
    "name": "Helper",
    "role": "Helps",
    "instructions": "Help with the week.",
    "effort": None,
    "approvals": None,
    "tools": ["read_file"],
    "look": None,
}


@pytest.mark.parametrize(
    "text",
    [
        "\ufeff" + json.dumps({**_SHARED, "format": "other"}),
        "\ufeff" + json.dumps(_SHARED)[:40],
        json.dumps([_SHARED]),
        '[{"instructions": "Help."}',
        '{"name": "Helper", "instructions": "Help.", "format": "dot-age',
        '{"name": "Helper", "instructions": "Help."',
        json.dumps({**_SHARED, "format": "other"}, indent=2),
        json.dumps(_SHARED, indent=2)[:60],
        "[" * 20_000 + "]" * 20_000,
        '{"a": ' * 20_000 + "1" + "}" * 20_000,
        "---\nname: " + "[" * 3_000 + "]" * 3_000 + "\n---\nHelp.",
        "job: Help\nsources: " + "[" * 3_000 + "]" * 3_000,
    ],
)
def test_json_looking_and_deeply_nested_text_is_refused_never_instructions(text: str) -> None:
    with pytest.raises(InvalidValueError):
        draft_of_text(text, "", ())


def test_a_shared_file_and_plain_instructions_still_read() -> None:
    assert draft_of_text(json.dumps(_SHARED), "", ()).name == "Helper"
    assert draft_of_text(" \ufeff" + json.dumps(_SHARED, indent=2), "", ()).name == "Helper"
    assert draft_of_text(json.dumps(_SHARED, indent=2), "", ()).name == "Helper"
    assert draft_of_text("[Draft] summarise the week.", "", ()).instructions.startswith("[Draft]")
    assert draft_of_text("[note] summarise the week.", "", ()).instructions.startswith("[note]")
    assert draft_of_text("[1] Summarise the cited paper.", "", ()).instructions.startswith("[1]")
    assert draft_of_text("{name} fills the form.", "", ()).instructions.startswith("{name}")
    assert draft_of_text("{{user_name}}, you plan the week.", "", ()).instructions.startswith("{{user_name}}")
    assert draft_of_text("[[Weekly plan]] is your page.", "", ()).instructions.startswith("[[Weekly")


def test_the_look_for_a_secret_reads_the_parsed_tools_needs_and_source() -> None:
    escaped: str = json.dumps({**_SHARED, "tools": ["sk-0123456789abcdef0123456789abcdef"]}).replace("sk-", "\\u0073k-")
    with pytest.raises(InvalidValueError, match="password"):
        draft_of_text(escaped, "", ())
    with pytest.raises(InvalidValueError, match="password"):
        draft_of_text("Help with the week.", "https://example.test/p.md?token=sk-0123456789abcdef0123456789abcdef", ())
    yaml_escaped: str = '---\nname: Helper\nintegrations: ["\\x73k-0123456789abcdef0123456789abcdef"]\n---\nHelp.'
    with pytest.raises(InvalidValueError, match="password"):
        draft_of_text(yaml_escaped, "", ())
    draft = draft_of_text(json.dumps(_SHARED), "https://example.test/p.md?ref=main", ())
    assert draft.tools == ("read_file",)
