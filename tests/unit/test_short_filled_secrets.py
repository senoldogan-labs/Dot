"""A short secret filled into a page (a one-time code, a PIN, a short password) is masked as a word of its own, and is
forgotten when its time runs out (item 3776)."""

import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
import structlog

from dotagent import secrets
from dotagent.agent.held_secrets import HOLD_S, save_secret
from dotagent.agent.streammask import StreamMask
from dotagent.core.logs import configure_logging, get_logger
from dotagent.core.secret_forms import forms_of
from dotagent.core.text import redact_held, redact_known
from dotagent.llm.types import StreamDelta
from dotagent.memory.supersede import normalize_subject
from dotagent.secrets import FILLED_KEPT_S, hold_filled, known_secrets, mask_filled

CODE: str = "482913"


@pytest.fixture(autouse=True)
def _nothing_filled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    monkeypatch.setattr(secrets, "_filled", frozenset[tuple[str, float]]())
    monkeypatch.setattr(secrets, "_resolved", set())


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[float]]:
    """The monotonic time the masks are kept by, moved by the test."""
    now: list[float] = [1000.0]
    monkeypatch.setattr(secrets.time, "monotonic", lambda: now[0])
    yield now


@pytest.mark.parametrize(
    "written",
    [
        CODE,
        f"code: {CODE}.",
        f'{{"otp":"{CODE}"}}',
        f"?pin={CODE}&x=1",
        f"next%3D{CODE}",
        f"next%253D{CODE}",
        f"said\\n{CODE}",
        f"said\\f{CODE}",
        f'{{"x":"\\u003d{CODE}"}}',
    ],
)
def test_a_filled_code_is_masked_where_it_stands_as_a_word(written: str) -> None:
    hold_filled(CODE)
    assert CODE not in redact_known(written, known_secrets(filled=True))
    assert mask_filled(written) == written.replace(CODE, "***")


def test_a_value_encoded_with_small_letters_is_masked_too() -> None:
    hold_filled("a=12")
    assert mask_filled("a%3d12 a%3D12") == "*** ***"


@pytest.mark.parametrize("ordinary", [f"order {CODE}1", f"9{CODE}", f"ref x{CODE}", f"took {CODE}ms", "a 913 b"])
def test_a_filled_code_inside_a_longer_word_or_number_is_left(ordinary: str) -> None:
    hold_filled(CODE, "913")
    assert mask_filled(f"{CODE}, {ordinary}") == f"***, {ordinary}"


def test_a_short_value_is_listed_for_masks_and_never_for_a_check() -> None:
    hold_filled(CODE, "913")
    assert known_secrets(filled=True) == (CODE,)
    assert known_secrets(filled=False) == ()


def test_a_cards_value_is_masked_glued_to_other_words_and_a_vaults_short_one_is_not() -> None:
    assert redact_held(f"-p{CODE}x", (), (CODE,)) == "-p***x"
    assert redact_held(f"-p{CODE}x", (CODE,), ()) == f"-p{CODE}x"


def test_a_filled_value_is_let_go_when_its_time_runs_out_and_a_new_fill_renews_it(clock: list[float]) -> None:
    hold_filled(CODE)
    clock[0] += FILLED_KEPT_S - 1
    hold_filled(CODE)
    clock[0] += FILLED_KEPT_S - 1
    assert mask_filled(CODE) == "***"
    clock[0] += 2
    assert mask_filled(CODE) == CODE and known_secrets(filled=True) == ()
    assert secrets._filled == frozenset() and forms_of.cache_info().currsize == 0, "no list or cache keeps the value"


def test_a_value_a_chats_card_holds_is_masked_for_as_long_as_it_is_held(clock: list[float]) -> None:
    assert FILLED_KEPT_S >= HOLD_S
    save_secret("chat-1", "SHOP_PIN", "The shop's PIN", CODE)
    clock[0] += HOLD_S - 1
    assert mask_filled(f"pin {CODE}") == "pin ***"


def test_a_log_line_is_written_with_the_code_masked_in_each_field(capsys: pytest.CaptureFixture[str]) -> None:
    hold_filled(CODE, "info", "filled")
    prior = structlog.get_config()
    try:
        configure_logging("info", True, None, mask_filled)
        get_logger("test").info(
            "filled", text=f"code {CODE}", number=int(CODE), nested={"list": [CODE]}, path=Path(f"/tmp/{CODE}.png"),
            order=int(f"{CODE}1"),
        )  # fmt: skip
    finally:
        structlog.configure(**prior)
    written: str = capsys.readouterr().err
    assert re.search(rf"(?<!\d){CODE}(?!\d)", written) is None, written
    line = json.loads(written)
    assert line["text"] == "code ***" and line["number"] == "***" and line["nested"] == {"list": ["***"]}
    assert line["order"] == int(f"{CODE}1") and "***.png" in line["path"]
    assert (line["event"], line["level"]) == ("filled", "info") and line["timestamp"], "what the log is read by stays"


def test_the_name_of_a_dotx_command_stays_in_the_lines_it_is_found_by(capsys: pytest.CaptureFixture[str]) -> None:
    hold_filled("daemon")
    prior = structlog.get_config()
    try:
        configure_logging("info", True, None, mask_filled)
        get_logger("test").error("command_failed", command="daemon", error="the daemon failed")
        get_logger("test").info("terminal_opened", command="daemon")
    finally:
        structlog.configure(**prior)
    failed, opened = (json.loads(line) for line in capsys.readouterr().err.splitlines())
    assert (failed["command"], failed["error"]) == ("daemon", "the *** failed")
    assert opened["command"] == "***", "elsewhere it is what a run typed"


async def test_a_streamed_reply_masks_the_code_and_keeps_a_longer_number() -> None:
    hold_filled(CODE)
    shown: list[str] = []

    async def show(delta: StreamDelta) -> None:
        shown.append(delta.text)

    mask: StreamMask = StreamMask(show, 0.0)
    mask.begin(known_secrets(filled=True))
    for piece in ("The code is 48", "29", "13 and the order is 4829", "131 today."):
        await mask(StreamDelta(kind="text", text=piece))
    await mask.flush()
    assert "".join(shown) == "The code is *** and the order is 4829131 today."


def test_a_note_subject_that_is_a_filled_code_is_kept_masked_and_not_refused() -> None:
    hold_filled(CODE)
    first, second = normalize_subject(CODE), normalize_subject(CODE)
    assert first.startswith("masked-") and CODE not in first and first != second
    assert normalize_subject(f"order {CODE}1") == f"order-{CODE}1"
