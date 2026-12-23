"""Which of the owner's languages a text is in (item 3950): English, Turkish or Finnish, told by its function words and
by the letters only one of the three has. "Cannot be told" is an answer of its own, ``None``, which changes nothing
where it is asked. No model and no dependency: it parts three known languages, not every language."""

import re
from collections.abc import Mapping
from typing import Literal

from dotagent.channels.words import language_of

type Spoken = Literal["en", "tr", "fi"]

# Function words of one of the three only: a word two of them write (on, me, he, no, her, sen, at, an) tells nothing.
_WORDS: Mapping[Spoken, frozenset[str]] = {
    "en": frozenset(
        {
            "a", "and", "are", "as", "be", "been", "but", "by", "can", "for", "from", "has", "have", "i", "if", "in",
            "is", "it", "its", "not", "of", "or", "that", "the", "their", "there", "these", "they", "this", "those",
            "to", "was", "we", "were", "what", "which", "will", "with", "would", "you", "your",
        }
    ),
    "tr": frozenset(
        {
            "ama", "bana", "ben", "benim", "bir", "bu", "burada", "da", "daha", "de", "değil", "evet", "gibi", "göre",
            "hangi", "hayır", "hem", "için", "ile", "ise", "kadar", "ki", "mi", "mu", "mü", "mı", "ne", "neden",
            "nasıl", "olan", "olarak", "orada", "sonra", "şey", "şu", "var", "ve", "veya", "yok", "çok", "önce",
        }
    ),
    "fi": frozenset(
        {
            "että", "ei", "ja", "joka", "jos", "kanssa", "kuin", "kun", "miksi", "minä", "miten", "mitä", "missä",
            "mutta", "myös", "niin", "nämä", "ole", "olen", "olet", "oli", "onko", "ovat", "sekä",
            "siinä", "siitä", "sinä", "sitten", "se", "tai", "tämä", "tämän", "tässä", "tuo", "vain", "voi", "hän",
        }
    ),
}  # fmt: skip
_LETTERS: Mapping[Spoken, str] = {"en": "", "tr": "ğışİĞŞ", "fi": "äÄ"}
# What says nothing of the writer's language: code, addresses and words quoted from somewhere else.
_NOT_PROSE: re.Pattern[str] = re.compile(r'```.*?```|`[^`\n]*`|https?://\S+|"[^"\n]*"|“[^”\n]*”|«[^»\n]*»', re.DOTALL)
_WORD: re.Pattern[str] = re.compile(r"[^\W\d_]+")
# A text is told for certain when this many of its words are one language's, and twice as many as any other's.
_CERTAIN_WORDS: int = 3
_LEAD: int = 2


def _scores(text: str) -> dict[Spoken, int]:
    """For each language, the words of ``text`` that are its function words or have a letter only it has."""
    words: list[str] = _WORD.findall(_NOT_PROSE.sub(" ", text))
    return {
        language: sum(
            word.replace("İ", "i").casefold() in _WORDS[language] or any(c in _LETTERS[language] for c in word)
            for word in words
        )
        for language in _WORDS
    }


def told_language(text: str) -> Spoken | None:
    """The language a reply or an answer is written in, when it can be told for certain."""
    scores: dict[Spoken, int] = _scores(text)
    first, second = sorted(scores, key=lambda language: scores[language], reverse=True)[:2]
    return first if scores[first] >= _CERTAIN_WORDS and scores[first] >= _LEAD * scores[second] else None


def message_language(text: str) -> Spoken | None:
    """The language of a message of the owner's, which is often a few words long: Finnish when its words lean that way,
    else as the channels tell it (:func:`~dotagent.channels.words.language_of`)."""
    scores: dict[Spoken, int] = _scores(text)
    if scores["fi"] > max(scores["en"], scores["tr"]):
        return "fi"
    return language_of(text)
