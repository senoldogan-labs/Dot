"""When the goal check stands down and a finish ends the run as it stands (item 3579).

A greeting sent from the phone runs as a task in goal mode, so its one reply went to the goal checker, which
found no task done and sent the run back ``[agent] goal_patience`` times: five near-identical replies asking
which task to work on, then a failed end. The check now stands down when the goal holds no task (a greeting,
small talk, thanks or a closing, the whole message and nothing else). Any goal with work in it is checked as
before: a finish that stops early to ask "shall I go on?" is still sent back to do the work.
"""

import re

_WORD: re.Pattern[str] = re.compile(r"[^\W\d_]+", re.UNICODE)

# The words a message of no task is made of, English and Turkish, with the Turkish letters or without them.
# Every word of the goal must be one of these, so "Merhaba, X yap" holds a task and is checked as before.
_NO_TASK_WORDS: frozenset[str] = frozenset(
    {
        "merhaba",
        "selam",
        "selamün",
        "selamun",
        "aleyküm",
        "aleykum",
        "günaydın",
        "gunaydin",
        "iyi",
        "akşamlar",
        "aksamlar",
        "geceler",
        "günler",
        "gunler",
        "nasılsın",
        "nasilsin",
        "naber",
        "ne",
        "haber",
        "nasıl",
        "nasil",
        "gidiyor",
        "sen",
        "misin",
        "hello",
        "hi",
        "hey",
        "good",
        "morning",
        "afternoon",
        "evening",
        "night",
        "how",
        "are",
        "you",
        "thanks",
        "thank",
        "teşekkürler",
        "tesekkurler",
        "teşekkür",
        "tesekkur",
        "ederim",
        "sağ",
        "sag",
        "ol",
        "eyvallah",
        "ok",
        "okay",
        "tamam",
        "bye",
        "goodbye",
        "görüşürüz",
        "gorusuruz",
        "hoşça",
        "hosca",
        "kal",
        "kendine",
        "bak",
        "bugün",
        "bugun",
        "there",
        "is",
        "it",
        "going",
        "dot",
    }
)

# A message of no task is short; past this many words it says something the word list alone cannot judge.
_NO_TASK_MOST_WORDS: int = 6


def holds_no_task(goal: str) -> bool:
    """Whether ``goal`` is only a greeting, small talk, thanks or a closing: every word of it is a no-task
    word, so there is no work for a goal check to hold the run to."""
    words: list[str] = _WORD.findall(goal.replace("İ", "i").replace("I", "ı").lower())
    return 0 < len(words) <= _NO_TASK_MOST_WORDS and all(word in _NO_TASK_WORDS for word in words)


def goal_check_stands_down(goal: str, result: str) -> bool:
    """Whether the goal check stands down for a finish whose answer is ``result`` on a run whose goal is ``goal``:
    the goal holds no task and the finish gave it a reply."""
    return bool(result.strip()) and holds_no_task(goal)
