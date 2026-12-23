"""The ranking of help for a need: Okapi BM25 (k1 1.2, b 0.75) of the need's words over the words of each item, fused
with a ranking by meaning when there is one (:mod:`dotagent.help.meaning`), by reciprocal rank fusion as the notes are.
Words are compared folded (case and accents do not matter), without common English or Turkish function words, a
plural made singular. An item's Turkish index words (:mod:`dotagent.help.turkish`, item 3650) are a field of their
own, BM25F: each field's length is measured against that field's average, so they never make the English text
longer, and a word's uses in both fields add up before they saturate.
An item the need names outright (``$name`` or the bare name, item 3650) ranks before that filtering, which drops
one-letter words and parts a hyphenated name. Everything here is pure."""

import math
import re
from collections import Counter
from collections.abc import Sequence
from functools import lru_cache

from dotagent.core.text import fold_search
from dotagent.help.turkish import stemmed
from dotagent.help.types import HelpItem
from dotagent.memory.ranking import reciprocal_rank_fusion

_WORD: re.Pattern[str] = re.compile(r"[^\W_]+")
# A typed name as one token: ``$x``, ``x`` or ``release-notes``, never part of a longer word (``extra`` names no ``x``,
# ``foo_bar`` no ``foo``); punctuation around it (``$x'i kullan``, ``use $x.``) is a boundary.
_TOKEN: re.Pattern[str] = re.compile(r"(?<![\w-])\$?([a-z0-9]+(?:-[a-z0-9]+)*)(?![\w-])")
# Words that say nothing of what a thing is for: English, and Turkish function words only (folded, so "için" is
# "icin") — a Turkish verb is never one, as it can pick out the skill (item 3650). The Turkish "en", "mi", "ne",
# "su" and "ya" are not here: each is also a word of another language a need may be phrased in, and dropping it
# from every ranking cost more than its noise in a Turkish need (item 3996).
_COMMON: frozenset[str] = frozenset(
    {
        "ama",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "how",
        "in",
        "into",
        "is",
        "it",
        "its",
        "me",
        "my",
        "of",
        "on",
        "or",
        "our",
        "so",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "this",
        "those",
        "to",
        "up",
        "us",
        "was",
        "we",
        "what",
        "when",
        "which",
        "with",
        "you",
        "your",
        # Turkish function words, folded.
        "bir",
        "bu",
        "bunu",
        "cok",
        "cunku",
        "da",
        "de",
        "eger",
        "gibi",
        "hangi",
        "hic",
        "icin",
        "ile",
        "kadar",
        "ki",
        "mu",
        "nasil",
        "onu",
        "sunu",
        "ve",
    }
)
_K1: float = 1.2
_B: float = 0.75
# An item that scores less than this share of the best one is left out: it shares only the weaker words of the need
# ("event" with every application named Events, when the need is an event of a calendar).
_FLOOR: float = 0.5


def _singular(word: str) -> str:
    """``events`` is ``event``, ``classes`` ``class``, ``branches`` ``branch`` and ``entries`` ``entry``; a word of
    three letters or less stays as it is, and so does one that ends in ``ss``, ``us`` or ``is``."""
    if len(word) <= 3 or not word.endswith("s") or word.endswith(("ss", "us", "is")):
        return word
    if word.endswith("ies") and len(word) > 4:
        return f"{word[:-3]}y"
    if word.endswith(("sses", "ches", "shes", "xes")):
        return word[:-2]
    return word[:-1]


def ranked_text(name: str, about: str) -> str:
    """The words a thing named ``name`` is ranked by, ``about`` being what it says of itself: its name counted twice, as
    a name says most of what a thing is for."""
    return f"{name} {name} {about}"


def meant_text(text: str, index: str) -> str:
    """What an item is embedded by: its ``text`` and its ``index`` words (item 3650), one text, as its meaning holds
    both."""
    return f"{text} {index}" if index else text


def words(text: str) -> list[str]:
    """The words of ``text`` that tell what it is about, in order: its runs of letters and digits (``_`` and ``-`` part
    them), folded (:func:`fold_search`), without single letters and common words, each made singular."""
    return [_singular(word) for word in _WORD.findall(fold_search(text)) if len(word) > 1 and word not in _COMMON]


def _weight(items: int, holding: int) -> float:
    """How much a word tells: more the fewer of the ``items`` hold it; never zero."""
    return math.log(1 + (items - holding + 0.5) / (holding + 0.5))


def named(names: Sequence[str], need: str) -> list[int]:
    """The places in ``names`` of the names ``need`` types outright, ``$name`` or the bare name, in the order the
    need first types them (item 3650): checked before :func:`words` filters the need, so a one-letter name and a
    hyphenated one are found whole, wherever in the catalogue the name sits. Compared folded, as words are."""
    typed: dict[str, int] = {}
    for match in _TOKEN.finditer(fold_search(need)):
        typed.setdefault(match.group(1), match.start())
    hits: list[tuple[int, int]] = [
        (typed[folded], index) for index, name in enumerate(names) if (folded := fold_search(name)) in typed
    ]
    return [index for _, index in sorted(hits)]


def fitting(texts: Sequence[str], need: str) -> list[int]:
    """The places in ``texts`` of the texts that share a word with ``need``, the best fit first, by Okapi BM25 of the
    need's words over the words of each text; texts that fit as well keep their order."""
    return [index for score, index in _scored(texts, [""] * len(texts), need)]


def fitting_indexed(texts: Sequence[str], indexes: Sequence[str], need: str) -> list[int]:
    """:func:`fitting` of items each ranked by its text and by its index words (``indexes``, in the same order; empty
    for an item with none), the index a field of its own: its words never lengthen the text a need is measured
    against, and a need's word counts there in its index form (:func:`dotagent.help.turkish.stemmed`)."""
    return [index for score, index in _scored(texts, indexes, need)]


# How many texts' word bags and needs' words are kept (:func:`_bag`, :func:`_asked`): a run's start ranks the same
# skills, and a chat's instructions the same tools, at every message (item 3231).
_BAGS_KEPT: int = 4096
_ASKS_KEPT: int = 1024


@lru_cache(maxsize=_BAGS_KEPT)
def _bag(text: str) -> tuple[Counter[str], int]:
    """``text``'s words as a bag and their number, kept for the same text; read only, never changed by a caller."""
    counted: Counter[str] = Counter(words(text))
    return counted, counted.total()


@lru_cache(maxsize=_BAGS_KEPT)
def _index_bag(text: str) -> tuple[Counter[str], int]:
    """:func:`_bag` of an index text, each word in its index form (:func:`dotagent.help.turkish.stemmed`)."""
    counted: Counter[str] = Counter(stemmed(word) for word in words(text))
    return counted, counted.total()


@lru_cache(maxsize=_ASKS_KEPT)
def _asked(need: str) -> tuple[tuple[str, str], ...]:
    """The words of ``need`` that tell what it is about, each once in the order said, with its index form; kept for
    the same need."""
    return tuple((word, stemmed(word)) for word in dict.fromkeys(words(need)))


def _average(lengths: Sequence[int]) -> float:
    """The average of ``lengths`` over the fields that hold any word; 1 when none does."""
    held: list[int] = [length for length in lengths if length]
    return sum(held) / len(held) if held else 1.0


def _uses(count: int, length: int, average: float) -> float:
    """What ``count`` uses of a word weigh in a field of ``length`` words, next to the ``average`` length: a long
    field's uses weigh less than a short one's."""
    return count / (1 - _B + _B * length / average) if count else 0.0


def _scored(texts: Sequence[str], indexes: Sequence[str], need: str) -> list[tuple[float, int]]:
    """The score and the place of each item that shares a word with ``need``, the best first, by BM25F over its text and
    its index (``texts`` and ``indexes`` in item order): a word's uses in each field, weighed by that field's length
    against its own average, add up before they saturate, each use giving less than the one before."""
    asked: tuple[tuple[str, str], ...] = _asked(need)
    if not asked or not texts:
        return []
    fields: list[tuple[tuple[Counter[str], int], tuple[Counter[str], int]]] = [
        (_bag(text), _index_bag(index)) for text, index in zip(texts, indexes, strict=True)
    ]
    text_average: float = _average([text[1] for text, _ in fields])
    index_average: float = _average([index[1] for _, index in fields])
    weights: dict[tuple[str, str], float] = {
        (word, form): _weight(len(fields), sum(1 for (bag, _), (other, _) in fields if word in bag or form in other))
        for word, form in asked
    }
    scored: list[tuple[float, int]] = []
    for place, ((text_bag, text_length), (index_bag, index_length)) in enumerate(fields):
        score: float = 0.0
        for word, form in asked:
            uses: float = _uses(text_bag[word], text_length, text_average) + _uses(
                index_bag[form], index_length, index_average
            )
            score += weights[(word, form)] * uses * (_K1 + 1) / (_K1 + uses)
        if score > 0:
            scored.append((score, place))
    return sorted(scored, key=lambda pair: (-pair[0], pair[1]))


def fused(by_words: Sequence[int], by_meaning: Sequence[int], limit: int) -> list[int]:
    """At most ``limit`` places out of a ranking by words and one by meaning, the best first by reciprocal rank fusion:
    a place both rank comes before one that only one of them ranks as high; places that score alike keep the order of
    the words, then that of the meaning. Without a ranking by meaning, the one by words as it is."""
    picked: list[str] = reciprocal_rank_fusion(
        [[str(index) for index in by_words], [str(index) for index in by_meaning]], limit
    )
    return [int(index) for index in picked]


def rank(items: Sequence[HelpItem], need: str, close: Sequence[int], limit: int) -> list[HelpItem]:
    """The ``limit`` items of ``items`` that fit ``need`` best, the best first: one the need names outright first
    (:func:`named`, item 3650), then those that share its words (:func:`fitting`, over the ``text`` of each), fused
    with ``close``, the places of those close to it in meaning, the closest first (:func:`fused`). An item that
    shares words but scores less than half as well as the best one is left out of the words' ranking: it shares
    only the weaker words of a need of a few words."""
    explicit: list[int] = named([item.name for item in items], need)[:limit]
    scored: list[tuple[float, int]] = _scored([item.text for item in items], [item.index for item in items], need)
    floor: float = scored[0][0] * _FLOOR if scored else 0.0
    by_words: list[int] = [index for score, index in scored if score >= floor]
    rest: list[int] = [index for index in fused(by_words, close, limit) if index not in explicit]
    return [items[index] for index in [*explicit, *rest[: limit - len(explicit)]]]
