"""The text a step streams has its secrets masked as the message it stores has (item 551): one split between two deltas
is found whole, and no delta shows the start of one that the next completes."""

import asyncio
import base64
from collections.abc import Sequence
from typing import Literal
from urllib.parse import quote_plus

import pytest

from dotagent.agent.streammask import StreamMask, said_in_harness, said_in_loop
from dotagent.core.text import redact_known
from dotagent.llm.types import StreamDelta

# Made-up values in the forms of a key and of a secret Dot holds; none of them is a real one.
HELD: str = "correct-horse-battery-staple"
KEY_FORM: str = "sk-test-0123456789abcdefghij"
TOKEN: str = "Bearer Zm9vYmFyYmF6cXV4MTIzNDU2Nzg5MA"
PEM: str = (
    "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA1234567890\nabcdefghijklmnopqrstuvwxyzABCDEF\n"
    "-----END RSA PRIVATE KEY-----"
)
PROSE: str = " and the rest of the answer goes on for a while, with plain words in it, so that it streams. "


class _Screen:
    """What a screen is shown: the deltas the mask passes on, in order."""

    def __init__(self) -> None:
        self.deltas: list[StreamDelta] = []

    async def show(self, delta: StreamDelta) -> None:
        self.deltas.append(delta)

    def text(self, kind: Literal["text", "thinking"] = "text") -> str:
        return "".join(delta.text for delta in self.deltas if delta.kind == kind)


async def _streamed(text: str, sizes: Sequence[int], known: Sequence[str] = (HELD,)) -> tuple[str, str]:
    """``text`` streamed in pieces of ``sizes`` (one after the other, again and again); what was shown before the
    stream ended, and what was shown in all."""
    screen: _Screen = _Screen()
    mask: StreamMask = StreamMask(screen.show, 0.0)
    mask.begin(known)
    start: int = 0
    index: int = 0
    while start < len(text):
        size: int = sizes[index % len(sizes)]
        await mask(StreamDelta(kind="text", text=text[start : start + size]))
        start += size
        index += 1
    before: str = screen.text()
    await mask.flush()
    return before, screen.text()


@pytest.mark.parametrize("sizes", [(1,), (2, 3), (5, 9), (1, 40), (7,)])
@pytest.mark.parametrize(
    "secret",
    [HELD, KEY_FORM, TOKEN, f"https://me:{KEY_FORM}@host.example/x", f"password={HELD}", f"Cookie: a={HELD}; b=2"],
    ids=["held", "key-form", "bearer", "url-password", "password-field", "cookie"],
)
async def test_a_secret_is_masked_whole_wherever_the_stream_splits_it(secret: str, sizes: tuple[int, ...]) -> None:
    text: str = f"Here is what the file says: {secret} and that is all.{PROSE * 2}"
    before, shown = await _streamed(text, sizes)
    assert shown == redact_known(text, (HELD,))
    assert HELD not in shown and KEY_FORM not in shown and "Zm9vYmFy" not in shown
    # Nothing of it was shown before the end either: what came before the end is a start of what was shown after.
    assert shown.startswith(before)
    assert "***" in before or secret[:10] not in before, before


@pytest.mark.parametrize("sizes", [(1,), (2, 3), (7,)])
@pytest.mark.parametrize("form", ["url", "base64", "base64-padded"])
async def test_a_secret_written_in_an_encoded_form_is_masked_whole_wherever_the_stream_splits_it(
    form: str, sizes: tuple[int, ...]
) -> None:
    """Item 1292: the stream withholds the start of an encoded form as it does of the plain value."""
    held: str = 'p"a+s/w=rd\\x!é9-long'
    written: str = {
        "url": quote_plus(held),
        "base64": base64.b64encode(held.encode()).decode().rstrip("="),
        "base64-padded": base64.b64encode(held.encode()).decode(),
    }[form]
    text: str = f"Here is what the file says: {written} and that is all.{PROSE * 2}"
    before, shown = await _streamed(text, sizes, (held,))
    assert shown == redact_known(text, (held,)) and written not in shown and "***" in shown
    assert written[:8] not in before.replace("***", ""), before


@pytest.mark.parametrize("sizes", [(1,), (4,), (3, 11)])
async def test_a_private_key_is_shown_once_its_end_has_come_not_in_parts(sizes: tuple[int, ...]) -> None:
    text: str = f"The key file:\n{PEM}\nThat is all.{PROSE * 2}"
    before, shown = await _streamed(text, sizes, ())
    assert shown == redact_known(text, ())
    assert "MIIEow" not in shown and "abcdefghijklmnop" not in shown
    assert "MIIEow" not in before and "BEGIN" not in before.replace("-----BEGIN RSA PRIVATE KEY-----", "")


async def test_a_secret_longer_than_the_usual_wait_is_still_found_whole() -> None:
    long_one: str = "x9" * 80
    text: str = f"The long key is {long_one} and nothing else.{PROSE * 3}"
    before, shown = await _streamed(text, (3,), (long_one,))
    assert shown == redact_known(text, (long_one,)) and long_one[:20] not in shown
    assert long_one[:20] not in before


async def test_plain_text_is_shown_as_it_streams_all_but_the_word_it_is_writing() -> None:
    text: str = ("A plain answer with nothing secret in it, in plain words, one after the other. " * 4).rstrip()
    before, shown = await _streamed(text, (5,))
    assert shown == text
    # Only the word being written waits for what comes after it, so the end of the stream adds that word alone and
    # the message does not grow by lines as it ends.
    assert before == text[: text.rfind(" ") + 1]


async def test_a_short_reply_is_shown_when_the_stream_ends() -> None:
    before, shown = await _streamed("Done.", (1,))
    assert (before, shown) == ("", "Done.")


async def test_a_language_written_without_spaces_streams_too() -> None:
    text: str = "これは秘密のないとても長い答えです。" * 12
    before, shown = await _streamed(text, (4,))
    assert shown == text and len(before) > len(text) // 2


async def test_thinking_and_text_are_masked_each_and_the_one_is_shown_when_the_other_starts() -> None:
    screen: _Screen = _Screen()
    mask: StreamMask = StreamMask(screen.show, 0.0)
    mask.begin((HELD,))
    for piece in ("I should read the file, ", f"it says {HELD[:9]}", f"{HELD[9:]} and that is a key."):
        await mask(StreamDelta(kind="thinking", text=piece))
    # The text starts: what the thought left waiting is shown first, masked.
    await mask(StreamDelta(kind="text", text="The key is "))
    await mask(StreamDelta(kind="text", text=f"{HELD}."))
    await mask.flush()
    assert screen.text("thinking") == "I should read the file, it says *** and that is a key."
    assert screen.text("text") == "The key is ***."
    assert [delta.kind for delta in screen.deltas][-1] == "text" and HELD not in str(screen.deltas)


async def test_a_reset_drops_what_waits_and_is_passed_on_and_a_new_step_starts_clean() -> None:
    screen: _Screen = _Screen()
    mask: StreamMask = StreamMask(screen.show, 0.0)
    mask.begin((HELD,))
    await mask(StreamDelta(kind="text", text="The first of a reply that is asked again"))
    await mask(StreamDelta(kind="reset", text=""))
    await mask.flush()
    # The word that waited is dropped with the reply: the reset is the last the screen is shown.
    assert [delta.kind for delta in screen.deltas] == ["text", "reset"]
    assert screen.text() == "The first of a reply that is asked "
    await mask(StreamDelta(kind="text", text="half a reply that the next step does not finish"))
    mask.begin(())
    await mask.flush()
    # What the last step left waiting is not shown in the next one.
    assert screen.deltas[-1].text == "half a reply that the next step does not "


async def test_what_a_step_holds_is_masked_in_what_ends_the_stream_too() -> None:
    screen: _Screen = _Screen()
    mask: StreamMask = StreamMask(screen.show, 0.0)
    mask.begin((HELD,))
    await mask(StreamDelta(kind="text", text=f"key {HELD}"))
    assert HELD[:9] not in screen.text()
    await mask.flush()
    assert screen.text() == "key ***"


@pytest.mark.parametrize("sizes", [(1,), (2, 3), (5,)])
@pytest.mark.parametrize(
    "introduction",
    ["the password = ", "Authorization: Basic ", "run it with --token ", "the token : "],
    ids=["password-spaced", "basic", "option", "token-spaced"],
)
async def test_words_that_introduce_a_secret_wait_for_its_value_however_they_come(
    introduction: str, sizes: tuple[int, ...]
) -> None:
    # The name and its separator come in pieces of their own (``password``, then `` = ``): the name waits for what may
    # follow it, so the value that comes after is masked with it and not shown alone.
    value: str = "Hunter2ZebraQuartz77yy"
    text: str = f"Here it is: {introduction}{value}{PROSE * 2}"
    before, shown = await _streamed(text, sizes, ())
    assert shown == redact_known(text, ())
    assert value[:6] not in before and value[:6] not in shown


def test_a_steps_words_are_an_update_only_where_the_loop_cannot_take_them_as_the_answer() -> None:
    """Item 1166: in Dot's own loop a task's words are an update once the run used a tool, short of its limit and of
    the last time it is told to finish; before, they may be the answer. A chat's are its message. Claude Code's and
    OpenCode's runs take a reply with no call as the answer whenever it comes, so a task's words there are either."""
    assert said_in_loop("task", True, False, True) == "update"
    assert said_in_loop("research", True, False, True) == "update"
    assert said_in_loop("task", False, False, True) == "either"
    assert said_in_loop("task", True, True, True) == "either"
    assert said_in_loop("task", True, False, False) == "either"
    assert said_in_loop("chat", True, False, True) == "message"
    assert (said_in_harness("task"), said_in_harness("chat")) == ("either", "message")


async def test_deltas_heard_within_the_window_are_masked_and_shown_as_one_in_order() -> None:
    """Item 2198: a model sending a word every few milliseconds made the daemon mask, publish and write each word
    alone. The first delta after a pause is shown at once; those heard within the window after it go out together
    when it passes, a thought before the text that follows it, the stored message's masking kept whole."""
    screen: _Screen = _Screen()
    # A window long enough that 200 deltas are heard within it on a loaded Mac too.
    mask: StreamMask = StreamMask(screen.show, 0.5)
    mask.begin((HELD,))
    words: list[str] = [f"word{index} " for index in range(200)]
    await mask(StreamDelta(kind="thinking", text="Thinking it over. "))
    assert screen.text("thinking") == "Thinking it over. "
    for word in words:
        await mask(StreamDelta(kind="text", text=word))
    await mask(StreamDelta(kind="text", text=f"the key is {HELD} "))
    # The text that came within the window waits for it.
    assert screen.text("text") == ""
    await asyncio.sleep(0.8)
    shown: int = len(screen.deltas)
    assert shown <= 4, [delta.text for delta in screen.deltas]
    await mask.flush()
    assert screen.text("text") == redact_known("".join(words) + f"the key is {HELD} ", (HELD,))
    assert HELD not in screen.text("text")
    assert [delta.kind for delta in screen.deltas] == ["thinking"] + ["text"] * (len(screen.deltas) - 1)


async def test_a_reset_drops_what_was_heard_and_not_shown() -> None:
    """A step asked again (``reset``) shows nothing of what its first try sent within the window."""
    screen: _Screen = _Screen()
    mask: StreamMask = StreamMask(screen.show, 0.5)
    mask.begin((HELD,))
    await mask(StreamDelta(kind="text", text="first "))
    await mask(StreamDelta(kind="text", text="dropped words "))
    await mask(StreamDelta(kind="reset", text=""))
    await asyncio.sleep(0.8)
    await mask(StreamDelta(kind="text", text="again "))
    await mask.flush()
    assert [delta.kind for delta in screen.deltas] == ["text", "reset", "text"]
    assert screen.deltas[0].text == "first "
    assert screen.deltas[-1].text == "again "


async def test_words_heard_go_out_before_a_thought_that_follows_them_and_when_a_call_begins() -> None:
    """A change of kind shows what was heard of the other kind first; ``show_heard`` (a Claude Code or OpenCode call
    beginning) shows what was heard at once, the word being written still waiting."""
    screen: _Screen = _Screen()
    mask: StreamMask = StreamMask(screen.show, 5.0)
    mask.begin((HELD,))
    await mask(StreamDelta(kind="text", text="Opening. "))
    await mask(StreamDelta(kind="text", text="Heard within the window. "))
    await mask(StreamDelta(kind="thinking", text="Then a thought. "))
    assert [(delta.kind, delta.text) for delta in screen.deltas] == [
        ("text", "Opening. "),
        ("text", "Heard within the window. "),
    ]
    await mask(StreamDelta(kind="thinking", text="More of it, then a call: wri"))
    await mask.show_heard()
    assert screen.text("thinking") == "Then a thought. More of it, then a call: "
    await mask.flush()
    assert screen.text("thinking") == "Then a thought. More of it, then a call: wri"


async def test_a_showing_a_timer_began_that_fails_fails_the_step() -> None:
    """What ``show`` failed with when the window's timer showed the words is raised by the next delta or the flush:
    the words are not lost without a trace."""
    shown: list[StreamDelta] = []

    async def failing(delta: StreamDelta) -> None:
        if shown:
            raise RuntimeError("the screens could not be told")
        shown.append(delta)

    # A window wide enough that the second delta is heard within it on a loaded Mac too, so the timer shows it.
    mask: StreamMask = StreamMask(failing, 0.3)
    mask.begin((HELD,))
    await mask(StreamDelta(kind="text", text="first "))
    await mask(StreamDelta(kind="text", text="second "))
    await asyncio.sleep(0.6)
    with pytest.raises(RuntimeError, match="could not be told"):
        await mask.flush()
    # Raised once: the next step begins clean, its first words shown at once.
    shown.clear()
    mask.begin((HELD,))
    await mask(StreamDelta(kind="text", text="next step "))
    await mask.flush()
    assert [delta.text for delta in shown] == ["next step "]


async def test_a_step_dropped_shows_nothing_it_heard_after_it() -> None:
    """A step that failed is dropped (``drop``): its timer does not show its words after it."""
    screen: _Screen = _Screen()
    mask: StreamMask = StreamMask(screen.show, 0.3)
    mask.begin((HELD,))
    await mask(StreamDelta(kind="text", text="first "))
    await mask(StreamDelta(kind="text", text="never shown "))
    mask.drop()
    await asyncio.sleep(0.6)
    assert screen.text() == "first "


async def test_a_short_held_secret_is_masked_where_the_chat_streams() -> None:
    short: str = "Q7m2Xp"
    before, shown = await _streamed(f"The command printed {short} and went on.{PROSE * 3}", (3,), (short,))
    assert shown == f"The command printed *** and went on.{PROSE * 3}" and short not in before
