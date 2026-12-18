"""Pure helpers of the Talk routes (item 3213)."""

from dotagent.server.routes_talk import _report_fields
from dotagent.server.views import TalkReport


def test_report_fields_rounds_levels_and_keeps_missing_mic_level() -> None:
    web = TalkReport(
        phase="started",
        audio_context="running",
        sample_rate=48_000,
        microphone="live",
        played=True,
        level=0.12345,
        why="",
    )
    assert _report_fields(web) == {
        "phase": "started",
        "audio_context": "running",
        "sample_rate": 48_000,
        "microphone": "live",
        "played": True,
        "level": 0.123,
        "why": "",
        "input_rate": None,
        "input_channels": None,
        "frames_sent": None,
        "mic_level": None,
    }

    phone = TalkReport(
        phase="ended",
        audio_context="closed",
        sample_rate=24_000,
        microphone="muted",
        played=False,
        level=0.9876,
        why="ended",
        input_rate=16_000,
        input_channels=1,
        frames_sent=42,
        mic_level=0.54321,
    )
    assert _report_fields(phone) == {
        "phase": "ended",
        "audio_context": "closed",
        "sample_rate": 24_000,
        "microphone": "muted",
        "played": False,
        "level": 0.988,
        "why": "ended",
        "input_rate": 16_000,
        "input_channels": 1,
        "frames_sent": 42,
        "mic_level": 0.543,
    }
