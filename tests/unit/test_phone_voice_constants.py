"""The sound the phone streams to the Mac (items 626 and 2739) is what the daemon takes: the rate the phone records and
talks at is the daemon's own, and a piece it sends is within the largest the daemon accepts."""

import re
from pathlib import Path

from dotagent.voice.wav import MAX_PIECE_BYTES, RECORDING_RATE

_IOS: Path = Path(__file__).resolve().parents[2] / "ios"


def _swift_number(file: str, pattern: str) -> int:
    found: re.Match[str] | None = re.search(pattern, (_IOS / file).read_text(encoding="utf-8"))
    assert found is not None, f"ios/{file} holds nothing that matches {pattern!r}"
    return int(found.group(1).replace("_", ""))


def test_the_phones_rate_and_piece_are_the_daemons() -> None:
    dictation: int = _swift_number("Next/Data/VoiceInput.swift", r"pcmFormatInt16, sampleRate: ([\d_]+), channels: 1")
    talk: int = _swift_number("DotEngine/Sources/DotEngine/Voice/Talk.swift", r"talkMicRate: Double = ([\d_]+)")
    piece: int = _swift_number(
        "DotEngine/Sources/DotEngine/Wire/DaemonAPI+Voice.swift", r"voicePieceBytes: Int = ([\d_]+)"
    )
    assert dictation == RECORDING_RATE
    assert talk == RECORDING_RATE
    assert 0 < piece <= MAX_PIECE_BYTES
