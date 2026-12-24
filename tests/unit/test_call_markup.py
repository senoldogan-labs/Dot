"""The markup of a tool call written as words is cut, and words that only talk about it stay (item 4042)."""

import pytest
from pydantic import ValidationError

from dotagent.agent.compact import repair_history
from dotagent.llm.call_markup import without_call_markup
from dotagent.llm.types import Message, ToolCall, assistant_message
from dotagent.tools.meta import FinishArgs

BAR: str = "\uff5cDSML\uff5c"


def _tail(bar: str) -> str:
    return (
        f'</{bar}parameter>\n<{bar}parameter name="success" string="false">true</{bar}parameter>\n'
        f"</{bar}invoke>\n</{bar}calls>"
    )


def _call(wrapper: str) -> str:
    return (
        f'<{BAR}{wrapper}>\n<{BAR}invoke name="finish">\n<{BAR}parameter name="answer" string="true">'
        f"Hi</{BAR}parameter>\n</{BAR}invoke>\n</{BAR}{wrapper}>"
    )


@pytest.mark.parametrize(
    "written",
    [
        "Answer." + _tail(BAR),
        "Answer. " + _tail("\uff5c\uff5cDSML\uff5c\uff5c "),
        "Answer." + _tail("\uff5c DSML DSML \uff5c"),
        f"Answer.\n</{BAR}tool_calls>",
        "Answer.\n\n" + _call("tool_calls"),
        "Answer.\n" + _call("function_calls"),
        f'Answer.\n<{BAR}calls>\n<{BAR}invoke name="write_file">\n<{BAR}parameter name="content">cut off',
    ],
)
def test_the_markup_of_a_call_is_cut(written: str) -> None:
    assert without_call_markup(written) == "Answer."


@pytest.mark.parametrize(
    "written",
    [
        f"The tag </{BAR}invoke> closes a call.",
        f"A call is closed by </{BAR}invoke>",
        f'DeepSeek opens with <{BAR}tool_calls> and names the tool in <{BAR}invoke name="x">.',
        f"Close it with `</{BAR}parameter></{BAR}invoke>`",
        f"Example:\n```\n{_call('tool_calls')}\n```",
        f"Cut off:\n```\n</{BAR}parameter>\n</{BAR}invoke>",
        "A full-width bar \uff5c on its own.",
    ],
)
def test_words_that_talk_about_the_markup_stay(written: str) -> None:
    assert without_call_markup(written) is written


def test_words_after_a_whole_call_stay() -> None:
    assert without_call_markup(f"Before.\n{_call('tool_calls')}\nAfter.") == "Before.\n\nAfter."


def test_a_finish_whose_answer_is_markup_alone_is_refused() -> None:
    assert FinishArgs(success=True, answer="Answer." + _tail(BAR)).answer == "Answer."
    with pytest.raises(ValidationError):
        FinishArgs(success=True, answer=_call("tool_calls"))


def test_a_turn_stored_with_markup_goes_to_the_next_prompt_without_it() -> None:
    finish: ToolCall = ToolCall(id="c1", name="finish", arguments={"answer": "Done." + _tail(BAR), "success": True})
    written: ToolCall = ToolCall(id="c2", name="write_file", arguments={"content": "Answer." + _tail(BAR)})
    stored: Message = assistant_message("Answer." + _tail(BAR), None, (finish, written))
    repaired: Message = repair_history([stored])[0]
    assert repaired.content == "Answer."
    assert repaired.tool_calls[0].arguments["answer"] == "Done."
    # A file's content is no words for the owner: it stays as it was written.
    assert repaired.tool_calls[1] == written
