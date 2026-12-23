"""What the owner chose on the call screen (item 2767): the voice that speaks and how fast it speaks.

The page and the phone send both in one query value of the Talk socket's address, ``?voice=Kore:fast`` (Cadence's page
client puts the voice it is given there, and its ``setVoice`` opens a new socket with it), so that a change in the
middle of a call is one new session in the new voice and pace. The daemon honours only the names listed here: anything
else is the default, never an error, and never passed on to Google. The speed is told to the voice model in the
session's instruction (a slower or faster way of speaking); no audio is played faster and no pitch is changed.

The voices are Gemini Live's prebuilt ones, each with the gender Google's voice list gives it; the phone
shows the same names and the same words (``TalkSettings.swift``).
"""

from dataclasses import dataclass
from typing import Literal

from dotagent.voice.talk_words import TalkLanguage

type Pace = Literal["slow", "normal", "fast", "veryfast"]

# Gemini Live's prebuilt voices the call screen offers, female first, as the page lists them.
VOICES: tuple[str, ...] = ("Kore", "Aoede", "Leda", "Zephyr", "Charon", "Fenrir", "Puck", "Orus")
PACES: tuple[Pace, ...] = ("slow", "normal", "fast", "veryfast")
DEFAULT_PACE: Pace = "normal"

# The line added to the voice's instruction for a pace; ``normal`` adds none.
_INSTRUCTION: dict[TalkLanguage, dict[Pace, str]] = {
    "en": {
        "slow": "Speak noticeably slower than usual: calm, unhurried, with a short pause between sentences.",
        "normal": "",
        "fast": "Speak faster than usual: brisk and to the point, every word still clear.",
        "veryfast": "Speak very fast: rapid and compact, but every word still clearly pronounced.",
    },
    "tr": {
        "slow": "Her zamankinden belirgin biçimde daha yavaş konuş: sakin, acelesiz, cümleler arasında duraklayarak.",
        "normal": "",
        "fast": "Her zamankinden daha hızlı konuş: tempolu ve öz, ama her kelime net olsun.",
        "veryfast": "Çok hızlı konuş: seri ve sıkı, ama her kelime yine de net telaffuz edilsin.",
    },
}


@dataclass(frozen=True)
class TalkChoice:
    """The voice's name (``None``: Cadence's own default) and its pace."""

    voice: str | None = None
    pace: Pace = DEFAULT_PACE


def parse_choice(raw: str | None) -> TalkChoice:
    """The choice a socket's ``voice`` query value carries: ``Name``, ``Name:pace`` or ``:pace``. A name or a pace not
    listed is left out, so that a made-up value reaches neither Cadence nor Google."""
    if raw is None:
        return TalkChoice()
    name, _, pace = raw.partition(":")
    return TalkChoice(
        voice=name if name in VOICES else None,
        pace=next((known for known in PACES if known == pace), DEFAULT_PACE),
    )


def pace_instruction(language: TalkLanguage, pace: Pace) -> str:
    """The sentence that tells the voice model how fast to speak, after a blank line; empty for the normal pace."""
    line: str = _INSTRUCTION[language][pace]
    return f"\n\n{line}" if line else ""
