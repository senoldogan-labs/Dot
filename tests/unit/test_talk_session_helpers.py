"""Pure helpers of :mod:`dotagent.voice.talk_session` extracted from ``_talk`` (item 3291)."""

from typing import Literal

import pytest
from starlette.websockets import WebSocketState

from dotagent.voice.talk_session import (
    _close_code,
    _end_caption,
    _ended_fields,
    _is_active_message,
    _socket_open,
    _start_failure_line,
    _turn_event,
)
from dotagent.voice.talk_tally import SPEAKER_BYTES_PER_S, Tally, Turn
from dotagent.voice.talk_words import WORDS, TalkLanguage, TalkWords


def test_end_caption_speaks_listed_ends_and_keeps_closed_and_flood_silent() -> None:
    words = WORDS["en"]
    assert _end_caption("idle", words) == words.idle
    assert _end_caption("most", words) == words.too_long
    assert _end_caption("off", words) == words.switched_off
    assert _end_caption("no_frames", words) == words.no_sound
    assert _end_caption("mic_silent", words) == words.no_sound
    assert _end_caption("error", words) == words.unreachable
    assert _end_caption("closed", words) is None
    assert _end_caption("flood", words) is None


def test_close_code_distinguishes_flood_error_and_normal_ends() -> None:
    assert _close_code("flood") == 1008
    assert _close_code("error") == 1011
    for end in ("closed", "idle", "most", "off", "no_frames", "mic_silent"):
        assert _close_code(end) == 1000


def test_socket_open_is_false_once_either_side_disconnects() -> None:
    assert _socket_open(WebSocketState.CONNECTED, WebSocketState.CONNECTED) is True
    assert _socket_open(WebSocketState.CONNECTING, WebSocketState.CONNECTED) is True
    assert _socket_open(WebSocketState.DISCONNECTED, WebSocketState.CONNECTED) is False
    assert _socket_open(WebSocketState.CONNECTED, WebSocketState.DISCONNECTED) is False


def test_is_active_message_marks_only_caption_gate_and_speech() -> None:
    for kind in ("caption", "gate", "speech"):
        assert _is_active_message({"type": kind}) is True
    for kind in ("state", "hello", "error", None):
        assert _is_active_message({"type": kind}) is False
    assert _is_active_message({}) is False


def test_turn_event_maps_heard_and_said_turns_with_rounded_seconds() -> None:
    assert _turn_event(None) is None
    assert _turn_event(Turn("heard", 1.24)) == ("voice_heard", 1.2)
    assert _turn_event(Turn("said", 2.46)) == ("voice_said", 2.5)


def test_start_failure_line_shows_runtime_refusal_and_hides_transport_errors() -> None:
    words = WORDS["en"]
    refusal = RuntimeError("Gemini Live refused the setup (close 1007: Request contains an invalid argument.)")
    line = _start_failure_line(refusal, words)
    assert "close 1007: Request contains an invalid argument." in line
    assert "Settings" in line
    turkish = _start_failure_line(refusal, WORDS["tr"])
    assert "Konuşma başlayamadı" in turkish
    assert "close 1007" in turkish
    assert _start_failure_line(RuntimeError("unknown voice model"), words) == "unknown voice model"
    assert _start_failure_line(OSError("network unreachable"), words) == words.unreachable
    assert _start_failure_line(TimeoutError("handshake timed out"), words) == words.unreachable


@pytest.mark.parametrize("language", ["en", "tr"])
@pytest.mark.parametrize(
    ("refusal", "line"),
    [
        ("the setup (close 1011: Your prepayment credits are depleted. Please go to AI Studio to manage)", "no_credit"),
        ("the connection (HTTP 402)", "no_credit"),
        ("the setup (close 1011: You exceeded your current quota, please check your plan.)", "limit_reached"),
        ("the setup (close 1011: Resource has been exhausted (e.g. check quota).)", "limit_reached"),
        ("the connection (HTTP 429)", "limit_reached"),
    ],
)
def test_start_failure_line_says_plainly_that_the_credit_or_the_limit_is_used_up(
    language: TalkLanguage, refusal: str, line: Literal["no_credit", "limit_reached"]
) -> None:
    words: TalkWords = WORDS[language]
    plain: dict[str, str] = {"no_credit": words.no_credit, "limit_reached": words.limit_reached}
    assert _start_failure_line(RuntimeError(f"Gemini Live refused {refusal}"), words) == plain[line]


@pytest.mark.parametrize(
    ("language", "free_voice", "credit", "writing"),
    [
        ("en", "This iPhone, free", "add credit in Google AI Studio", "Writing to Dot goes on as before."),
        ("tr", "Bu iPhone, ücretsiz", "Google AI Studio'dan kredi ekle", "Dot'a yazmak eskisi gibi çalışır."),
    ],
)
def test_no_credit_names_the_iphone_voice_before_the_optional_credit(
    language: TalkLanguage, free_voice: str, credit: str, writing: str
) -> None:
    line = _start_failure_line(RuntimeError("Gemini Live refused the connection (HTTP 402)"), WORDS[language])
    assert free_voice in line
    assert credit in line
    assert line.index(free_voice) < line.index(credit)
    assert writing in line


def test_start_failure_line_keeps_the_reason_of_a_refused_key() -> None:
    refusal: RuntimeError = RuntimeError("Gemini Live refused the connection (HTTP 401)")
    assert _start_failure_line(refusal, WORDS["en"]) == WORDS["en"].refused.format(reason="HTTP 401")


def test_ended_fields_combines_duration_lag_and_tally_counts() -> None:
    tally = Tally(10.0)
    tally.mic(b"\x01\x00" * 320, 10.5)
    tally.text({"type": "gate", "open": True}, 11.0)
    tally.text({"type": "gate", "open": False}, 12.2)
    tally.audio(SPEAKER_BYTES_PER_S, 13.0)
    fields = _ended_fields("thr_1", "closed", 10.0, 100.0, [0.002, 0.014], tally)
    assert fields["chat"] == "thr_1"
    assert fields["why"] == "closed"
    assert fields["minutes"] == 1.5
    assert fields["lag_p50_ms"] == 8.0
    assert fields["lag_p99_ms"] == 14.0
    assert fields["verdict"] == "talked"
    assert fields["heard_s"] == 1.2
    assert fields["said_s"] == 1.0
