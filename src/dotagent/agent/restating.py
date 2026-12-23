"""Whether a run's answer restates a text reply of the run (item 620). A task run that answers in a plain reply is told
to finish (the loop's note, item 460), and the finish writes the answer again, often in other words: the owner's chat of
2026-10-24 showed a screenshot's description twice, its every line reworded. The page drops a reply the answer restates;
one that says what the answer does not (a warning the finish left out, the review of item 567) stays.

A finish that rewrites such a reply and drops a line of it (the owner's phone report of 2026-12-20, item 3557) is
not a restatement, so the reply used to stand over the answer and most of it showed twice; the run's end now keeps
the dropped lines in the answer itself (:func:`missing_lines`, under :func:`rewrites`' gate) and names the reply
restated, so the answer shows once and nothing the reply said is lost.

A reply is restated when the answer is at least half its length (an answer that only points at it, "see above", leaves
it to be read), when every line of it that holds words has most of its words in the answer (a reworded line keeps its
names and the words that carry it, and a line the answer left out shares next to none), and when every number and every
word that turns a line's sense ("not", "değil") of the reply is in the answer too (a digit after a mark is a number, one
in a name's letters a word): an answer that lost one says another thing, and the reply stays, as the comparison of words
keeps such a reply (item 569). A Turkish verb made negative by its ending (bitmedi) is a word of its own, which the
share of words weighs like any other.

A reply the answer says again in another language shares no words with it (item 3950: the owner asked in Turkish what a
photo shows, the model described it in English and then wrote the same in Turkish through ``finish``, and the chat
showed both). Such a reply is restated by :func:`translated`, for the replies that can only be the answer written first:
one the run was told to finish after with nothing done since, or the words beside the finish itself."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from dotagent.agent.languages import Spoken, message_language, told_language
from dotagent.store.endings import GOAL_CHECK_MARK

# The words of a line: letters and digits with the marks that hold inside a word or a number (16:17, %81, 2.6, +178,
# web-research, Dock'ta), in any script.
_WORD: re.Pattern[str] = re.compile(r"[\w%+]+(?:[.:'’/-][\w%+]+)*")
# The marks inside a word that part it (16:17, localhost:8080, v1.4.8).
_PARTS: re.Pattern[str] = re.compile(r"[.:'/-]")
# Words too common to tell two lines apart, in the languages the owner writes and Dot answers in.
_COMMON: frozenset[str] = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "are", "was", "has", "have", "from", "but", "not", "its", "you",
        "your", "can", "will", "all", "one", "also", "there", "here", "what", "which", "into", "about", "then",
        "bir", "ile", "için", "olarak", "gibi", "çok", "daha", "ama", "veya", "her",
    }
)  # fmt: skip
# Words that turn a line's sense: one that the answer lost makes it say another thing. They are held by language, as
# the English "not" is the Turkish word for a note.
_NOT_ENGLISH: frozenset[str] = frozenset(
    {
        "not", "no", "never", "none", "nothing", "nobody", "neither", "nor", "cannot", "can't", "don't", "doesn't",
        "didn't", "isn't", "aren't", "wasn't", "weren't", "won't", "wouldn't", "shouldn't", "couldn't", "hasn't",
        "haven't", "hadn't",
    }
)  # fmt: skip
_NOT_TURKISH: frozenset[str] = frozenset({"değil", "yok", "hayır", "hiç", "asla"})
_NOT: frozenset[str] = _NOT_ENGLISH | _NOT_TURKISH
_NOT_IN: Mapping[Spoken, frozenset[str]] = {"en": _NOT_ENGLISH, "tr": _NOT_TURKISH, "fi": frozenset()}
# The share of a line's words that the answer must hold for the line to be in it.
_HELD: float = 0.5
# A message that asks for words in another language: what the run wrote in it may be what was asked for, not the answer
# written first. A Turkish İ matches i here.
_ASKS_ANOTHER_LANGUAGE: re.Pattern[str] = re.compile(
    r"ingilizce|türkçe|fince|çevir|tercüme|english|turkish|finnish|translat|englanni|suome|turkiksi|käännä",
    re.IGNORECASE,
)
# A message that asks for a text to somebody: what the run wrote may be that text, and the answer only words about it.
_ASKS_FOR_A_TEXT: re.Pattern[str] = re.compile(
    r"mail|mektup|mesaj|cevap|cevab|yanıt|taslak|tasla[ğg]|letter|\breply|\banswer|message|\bdraft|viesti|vasta|kirje",
    re.IGNORECASE,
)
# A figure with the marks inside it, which languages write differently (2.6 and 2,6).
_FIGURE: re.Pattern[str] = re.compile(r"\d+(?:[.,:]\d+)*")
# How long a translation is beside its original, at least and at most: a text about the other one is seldom so close.
_TRANSLATED_LENGTH: tuple[float, float] = (0.7, 1.5)
_SENTENCE_END: re.Pattern[str] = re.compile(r"[.!?]+(?=\s|$)|\n+")
# An answer that speaks of a text beside it, which is then not that text said again.
_SPEAKS_OF_ANOTHER: re.Pattern[str] = re.compile(
    r"yukarı|üstte|tasla[kğ]|\babove\b|\bdraft|\byllä|luonno",
    re.IGNORECASE,
)
# What says that something is not so beside the words of :data:`_NOT_IN`, each language on its own: what denies in one
# is an everyday word or a part of one in another (the Finnish "en", the Turkish "medi" in "medium"). Turkish denies by
# an ending of the verb, -me, with others after it: silmedi, silmediklerim, silmiyor, silmez, silinmeyen, silmeyiz,
# silemem, silinmemiş, silmemeli, silmesin, silmeden (but not "silmeden önce", before deleting). The verb's name has the
# same letters and denies nothing: silme, silmeyi, silmeye, silmesi. "tamam", "hamam" and "komedi" are no verbs. A doubt
# keeps the reply: a text shown twice is better than one lost.
_NOT_SO: Mapping[Spoken, re.Pattern[str]] = {
    "en": re.compile(
        r"n['’]t\b|\b(?:unable|without|fail(?:s|ed|ing|ures?)?|unsuccessful(?:ly)?|impossible|refus(?:es?|ed|ing)"
        r"|den(?:y|ies|ied|ying)|declin(?:es?|ed|ing)|skip(?:s|ped|ping)?|cancell?(?:s|ed|ing)?|abort(?:s|ed|ing)?"
        r"|prevent(?:s|ed|ing)?|avoid(?:s|ed|ing)?)\b",
        re.IGNORECASE,
    ),
    "tr": re.compile(
        r"\w\w(?<!\bko)m[ae]d[ıi]|m[ıiuü]yor|\w\wm[ae]y[aeıi]\w|m[ae]ks[ıi]z[ıi]n|\w\wm[ae]s(?:[ıi]n(?:l[ae]r)?\b|[ae])"
        r"|m[ae]z(?:l[ae]r|s[ıi]n\w*|s[ae]\w*|d[ıi]\w*)?\b|\w\w(?<!\bta)(?<!\bha)m[ae]m(?:[ıi]ş\w*|[ae]\w*)?\b"
        r"|\w\wm[ae]d[ae]n\b(?! önce)"
        r"|\byok[tm]\w*|\bde[ğg]il\w*|\bhiçbir\w*|\bbaşarısız\w*|\bimk[aâ]nsız\w*|\biptal\b|\bvazgeç\w*|\bredde\w*|\batla[dn]\w*",
        re.IGNORECASE,
    ),
    "fi": re.compile(
        r"\b(?:ei|en|et|emme|ette|eivät|eikä|enkä|etkä|emmekä|ettekä|eivätkä|älä|älkää|epäonnistu\w*|eikö|mahdoton\w*|ohit\w+|peru(?:[iu]\w*|t\w+)|keskey\w+|vält\w+)\b"
        r"|\w\wm[aä]t(?:t[aä]|[oö]n)\b",
        re.IGNORECASE,
    ),
}
# A text that opens with a name it speaks to ("Ali, I fixed your bike"): a letter without a greeting.
_SPOKEN_TO: re.Pattern[str] = re.compile(r"\A[\W_]*([A-ZÇĞİÖŞÜÄ][\w'’.-]*(?: [A-ZÇĞİÖŞÜÄ][\w'’.-]*)?)[*_]*,[*_]*\s")
# Words that open a sentence before a comma and name nobody.
_OPENERS: frozenset[str] = frozenset(
    {
        "sure", "yes", "no", "ok", "okay", "done", "right", "well", "great", "good", "alright", "thanks", "here",
        "there", "overall", "so", "now", "then", "first", "second", "third", "next", "last", "also", "still", "however",
        "instead", "otherwise", "meanwhile", "indeed", "together", "today", "yesterday", "tomorrow", "tonight", "above",
        "below", "behind", "inside", "outside", "nearby", "afterwards", "besides", "therefore", "anyway", "sorry",
        "finally", "currently", "basically", "additionally", "unfortunately", "fortunately", "apparently", "actually",
        "generally", "usually", "firstly", "secondly", "lastly", "similarly", "briefly", "clearly", "recently",
        "previously", "initially", "eventually", "specifically", "alternatively", "certainly", "absolutely",
        "definitely", "possibly", "probably", "hopefully", "luckily", "normally", "typically", "notably", "separately",
        "evet", "hayır", "tamam", "tabii", "tabi", "elbette", "peki", "olur", "anladım", "tamamdır", "bitti", "hazır",
        "şimdi", "sonra", "önce", "ayrıca", "kısaca", "özetle", "genelde", "bugün", "dün", "yarın", "burada", "orada",
        "işte", "ancak", "ama", "fakat", "yani", "maalesef", "arkada", "önde", "solda", "sağda", "ortada", "üstte",
        "altta", "ilk", "ikinci", "son", "örneğin", "aslında",
        "kyllä", "selvä", "hyvä", "toki", "valmis", "joo", "okei", "tässä", "nyt", "sitten", "ensin", "lisäksi",
        "kuitenkin", "tänään", "eilen", "huomenna", "siis", "lopuksi", "taustalla", "edessä", "esimerkiksi",
    }
)  # fmt: skip
# A letter the run wrote for somebody else: its greeting or its subject opens a line.
_LETTER: re.Pattern[str] = re.compile(
    r"^\W*(?:hi|hello|hey|dear|subject|merhaba|sayın|selam|konu|hei|moi|hyvä|aihe)\b[^\n]*[,:!]",
    re.IGNORECASE | re.MULTILINE,
)


@dataclass(frozen=True)
class Restating:
    """The replies a run's answer may restate, each by its step, and what judging them needs: ``repeated``, compared
    with the answer word by word; ``translatable``, which the answer may also say again in another language; and
    ``asked``, the owner's messages to the run, oldest first."""

    repeated: tuple[tuple[int, str], ...]
    translatable: tuple[tuple[int, str], ...]
    asked: tuple[str, ...]


NOTHING_RESTATED: Restating = Restating(repeated=(), translatable=(), asked=())


def _tokens(text: str) -> list[str]:
    """Every word of ``text``, in lower case, with a curly apostrophe made straight."""
    return [word.casefold().replace("’", "'") for word in _WORD.findall(text)]


def _number(word: str) -> str:
    """The digits of ``word``, as a number is compared whatever marks it is written with (16:17, %81, 3'ü)."""
    return "".join(c for c in word if c.isdigit())


def _quantity(word: str) -> str:
    """The digits of ``word`` when it holds a number: it begins with a digit, % or +, or a part of it after a mark does
    (16:17, %81, +178, 3'ü, localhost:8080, v1.4.8); else nothing. A name whose digits sit in its letters (pns6x, T3)
    is weighed as a word, so an answer that wrote it more exactly (pns61-64, the owner's chat of 2026-11-11) still
    restates the line (item 1129)."""
    parts: list[str] = _PARTS.split(word)
    held: bool = word[:1] in "%+" or any(part[:1].isdigit() for part in parts)
    return _number(word) if held else ""


def _words(text: str) -> list[str]:
    """The words of ``text`` that tell it apart: in lower case, the common ones and the words of one or two letters
    left out (as, is, ve, da); a word with a digit always counts (T3, 16:17)."""
    return [word for word in _tokens(text) if _number(word) or (len(word) > 2 and word not in _COMMON)]


def _held_in(answer: str) -> tuple[set[str], set[str], set[str]]:
    """What ``answer`` holds for the comparisons below: its words that tell a line apart, its numbers and its words
    that turn a line's sense."""
    tokens: list[str] = _tokens(answer)
    return (
        set(_words(answer)),
        {_quantity(word) for word in tokens if _quantity(word)},
        {word for word in tokens if word in _NOT},
    )


def _line_held(line: str, held: set[str], numbers: set[str], nots: set[str]) -> bool:
    """Whether ``line`` is held in an answer with those words, numbers and "not"s: at least half of the line's
    words are there, and so is every number and every "not" of it (a line whose "not" the answer lost says another
    thing, however many of its other words stand). A line of marks alone asks nothing and is held."""
    said: list[str] = _tokens(line)
    if any(word in _NOT and word not in nots for word in said):
        return False
    if any(_quantity(word) and _quantity(word) not in numbers for word in said):
        return False
    words: list[str] = _words(line)
    return not words or sum(word in held for word in words) >= _HELD * len(words)


def restates(reply: str, answer: str) -> bool:
    """Whether ``answer`` restates ``reply``: it is at least half the reply's length, each of the reply's lines that
    holds words has at least half of them in the answer, and the answer holds every number and every "not" of the
    reply."""
    if len(answer.strip()) * 2 < len(reply.strip()):
        return False
    held, numbers, nots = _held_in(answer)
    return all(_line_held(line, held, numbers, nots) for line in reply.splitlines())


def rewrites(reply: str, answer: str) -> bool:
    """Whether ``answer`` is ``reply`` written again, a line of it dropped or not (item 3557): it is at least half
    the reply's length and holds at least half of the reply's words. An answer that only points at the reply, and a
    finish that says something else after a reply that announced a step, do not rewrite it: that reply stands."""
    if len(answer.strip()) * 2 < len(reply.strip()):
        return False
    words: list[str] = _words(reply)
    held: set[str] = set(_words(answer))
    return bool(words) and sum(word in held for word in words) >= _HELD * len(words)


def missing_lines(reply: str, answer: str) -> tuple[str, ...]:
    """The lines of ``reply`` that ``answer`` does not hold (:func:`_line_held`), in their order and their own
    words: what a finish that rewrote the reply left out, for the run's end to keep in the answer (item 3557). A line
    that leads in to what follows it ("Two things to try:") is kept only with a line after it that is kept too: when
    the answer holds what it introduces, it alone would stand at the answer's end with nothing under it (the owner's
    run of 2026-12-20 dropped such a lead-in and kept its list)."""
    held, numbers, nots = _held_in(answer)
    lines: list[str] = [line for line in reply.splitlines() if _words(line)]
    lost: list[bool] = [not _line_held(line, held, numbers, nots) for line in lines]
    return tuple(
        line
        for index, line in enumerate(lines)
        if lost[index] and not (line.rstrip().endswith(":") and not any(lost[index + 1 : index + 2]))
    )


def other_language(reply: str, answer: str) -> bool:
    """Whether ``reply`` and ``answer`` are written in two languages, each told for certain."""
    replied: Spoken | None = told_language(reply)
    answered: Spoken | None = told_language(answer)
    return replied is not None and answered is not None and replied != answered


def _figures(text: str) -> set[str]:
    return {"".join(c for c in figure if c.isdigit()) for figure in _FIGURE.findall(text)}


def _sentences(text: str) -> int:
    """How many sentences and lines of at least two words ``text`` has."""
    return sum(len(_WORD.findall(part)) > 1 for part in _SENTENCE_END.split(text))


def _shaped_alike(reply: str, answer: str) -> bool:
    """Whether ``answer`` can be ``reply`` in other words by its shape: about as long, and with no fewer sentences, so
    that one the answer left out keeps the reply."""
    shortest, longest = _TRANSLATED_LENGTH
    size: float = len(answer.strip()) / max(1, len(reply.strip()))
    return shortest <= size <= longest and _sentences(answer) >= _sentences(reply)


def _says_not(text: str, language: Spoken) -> bool:
    """Whether ``text``, written in ``language``, says that something is not so."""
    return any(word in _NOT_IN[language] for word in _tokens(text)) or _NOT_SO[language].search(text) is not None


def _speaks_to_somebody(text: str) -> bool:
    """Whether ``text`` opens with a name before a comma; a word that opens any sentence so ("Sure,") is no name."""
    opening: re.Match[str] | None = _SPOKEN_TO.match(text)
    if opening is None:
        return False
    words: list[str] = [word.replace("İ", "i").casefold() for word in opening.group(1).split()]
    return not all(word in _OPENERS for word in words)


def translated(reply: str, answer: str, asked: Sequence[str]) -> bool:
    """Whether ``answer`` says ``reply`` again in the owner's language (item 3950): the two are in different languages,
    each told for certain; the answer is in the language of the newest message of ``asked`` whose language can be told,
    when one can; it is shaped like the reply (:func:`_shaped_alike`) and holds every figure of it; the reply is no
    letter and says of nothing that it is not so (an answer that lost "could not delete" says the opposite, and no
    word-by-word look tells that across two languages; item 3960), and the answer speaks of no text beside it; and no
    message asked for words in another language or for a text to somebody. A pair this does not settle shows
    both: twice the same is better than a text lost."""
    replied: Spoken | None = told_language(reply)
    if replied is None or not _shaped_alike(reply, answer) or not other_language(reply, answer):
        return False
    if _LETTER.search(reply) or _speaks_to_somebody(reply) or _SPEAKS_OF_ANOTHER.search(answer):
        return False
    if _says_not(reply, replied):
        return False
    if any(_ASKS_ANOTHER_LANGUAGE.search(message) or _ASKS_FOR_A_TEXT.search(message) for message in asked):
        return False
    told: list[Spoken] = [language for message in asked if (language := message_language(message)) is not None]
    if told and told[-1] != told_language(answer):
        return False
    return _figures(reply) <= _figures(answer)


def answer_words(result: str) -> str:
    """``result`` without the goal check's note under its mark: the words of the answer itself. The note is the check's
    own business and is never part of what an answer restates or says."""
    return result.partition(GOAL_CHECK_MARK)[0].strip()


def said_again(reply: str, result: str) -> bool:
    """Whether the run's answer says the text ``reply`` whole: the same words in a row, whatever their spacing and
    marks, the answer's own words (the goal check's note after them aside) holding them from end to end. The last words
    a run said before it finished are often the answer itself, and a finish that follows them writes them again (the
    owner's chat of 2026-12-08: the cleanup's report stood as the step's text and again as the run's result)."""
    said: str = " ".join(_tokens(reply))
    return said != "" and said in " ".join(_tokens(answer_words(result)))
