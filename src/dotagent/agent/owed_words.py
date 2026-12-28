"""What the owner's own words make a run owe (item 2581): a plan or a ranked list asked for is owed as a page.

Item 2575 put "a plan goes on a page, however short" in the prompt, and the owner's audit of 2026-12-03 found the two
runs since that asked for a plan answered it as text all the same. These rules read the request and make the page an
owed outcome (:mod:`dotagent.agent.owed`) that the run's end is held to. They are word rules, as the mode's are
(:mod:`dotagent.agent.mode_words`), written for precision: a request they miss is one the prompt still asks a page for,
and a request they wrongly read would hold back a run that answered as asked.

Only the owner's own words are read: text in quotation marks, a quoted block (``>``), a fenced block and a paragraph
wholly in brackets (a note a client adds, such as the voice page's "(Bu istek sesli konuşmadan geldi: ...)") are left
out. A request for text overrides the rest ("metin olarak", "sayfa yapma", "as plain text", "no page"), and a plan that
is a subscription ("Claude plan", "Pro plan", "plan limit") is no plan to make. Turkish is read with its letters and
without them, as the owner often types it.

The verb alone is not read: "plan the launch", "plan my trip", "tatilimi planla" ask for a plan as often as they tell
a run to plan before it acts ("Plan the shelves first, then read each shelf", "plan the week on the board"), so only a
plan asked for as a thing (made, written, given, shown) owes a page.
"""

import re

# The version of these rules, kept with each outcome they set (``Owed.rule``): a change of what they read is a new
# version, so that a run's record says what it was held to.
PAGE_RULE_VERSION: int = 1

_FLAGS: re.RegexFlag = re.IGNORECASE | re.MULTILINE
# A letter of a Turkish word, where ``\w`` would also take a digit or an underscore.
_LETTER: str = r"[a-zçğıöşü]"
_NOT_LETTER: str = rf"(?!{_LETTER})"

# What is not the owner's own words: a fenced block, a quoted line, text in quotation marks and a paragraph in brackets.
_FENCED: re.Pattern[str] = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
_QUOTED_LINE: re.Pattern[str] = re.compile(r"^[ \t]*>.*$", re.MULTILINE)
_QUOTED: re.Pattern[str] = re.compile(r'"[^"\n]*"|“[^”\n]*”|„[^“”\n]*[“”]|«[^»\n]*»|‘[^’\n]*’')
_BRACKETED_PARAGRAPH: re.Pattern[str] = re.compile(r"^[ \t]*\([^()]*\)[ \t]*$", re.MULTILINE)

# A request for the answer as text, or for no page: it overrides a plan asked for.
_TEXT_ASKED: re.Pattern[str] = re.compile(
    r"\b(?:"
    r"(?:d[üu]z\s+)?metin\s+olarak|d[üu]z\s+metin|yaz[ıi]\s+olarak|mesaj\s+olarak"
    r"|(?:sayfa|kart)(?:ya|ye)?\s+(?:yapma|a[çc]ma|olu[şs]turma|koyma|gerek\s+yok|istemiyorum|olmas[ıi]n)"
    + _NOT_LETTER
    + r"|(?:sayfa|kart)s[ıi]z|(?:sayfa|kart)\s+olmadan"
    r"|(?:sayfa|kart)\s+(?:olarak|[şs]eklinde)\s+de[ğg]il"
    r"|(?:as|in)\s+(?:plain\s+)?text|plain\s+text"
    r"|no\s+(?:page|card)s?|without\s+(?:a\s+)?(?:page|card)"
    r"|(?:don['’]?t|do\s+not)\s+(?:make|show|open|use|create)\s+(?:a\s+|any\s+)?(?:page|card)"
    r"|(?:right\s+)?(?:here\s+)?in\s+the\s+chat|inline"
    r")\b",
    _FLAGS,
)

# The words before "plan" that make it a subscription or an account, not a plan to make.
_NOT_A_PLAN: str = (
    r"(?<!claude )(?<!pro )(?<!max )(?<!team )(?<!free )(?<!paid )(?<!premium )(?<!subscription )(?<!pricing )"
    r"(?<!payment )(?<!billing )(?<!data )(?<!phone )(?<!mobile )(?<!insurance )(?<!enterprise )"
    r"(?<!abonelik )(?<![öo]deme )(?<!tarife )"
)
# A Turkish verb of making, presenting or proposing, which a plan or a list is asked with.
_TR_MAKE: str = r"(?:yap|olu[şs]tur|haz[ıi]rla|[çc][ıi]kar|[çc]iz|yaz|[öo]ner|sun|g[öo]ster|ver|kur|d[üu]zenle|belirle)"
# The negative imperative and the forms that ask nothing ("yapma", "yapmadan", "yapmayın", "yapmana gerek yok"): the
# verb is not followed by them. "yapmak istiyorum", "yapar mısın", "yapardık" are asks.
_TR_NOT_NEGATED: str = rf"(?!m[ae](?:{_NOT_LETTER}|d[ae]n|y[ıi]n|y[ıi]n[ıi]z|n[ae]\s+gerek|s[ıi]n))"
_TR_VERB: str = rf"{_TR_MAKE}{_TR_NOT_NEGATED}{_LETTER}*"
_PLAN_ASKED_TR: re.Pattern[str] = re.compile(
    r"\b(?P<words>"
    # "plan yap", "bir plan yap", "planı oluştur", "planını çıkar", "planlarını hazırla", "plan ... ve bana sun"
    + _NOT_A_PLAN
    + rf"plan(?:[ıi]|[ıi]n[ıi]|lar[ıi]?|lar[ıi]n[ıi])?\s+(?:(?:bir|bana|bize|k[ıi]sa|detayl[ıi]|kaba)\s+)*{_TR_VERB}"
    # "plan ne olmalı", "planımız ne olmalı", "nasıl bir plan", "plana ihtiyacım var", "bir plan lazım"
    + r"|plan(?:[ıi]m[ıi]z|[ıi]m)?\s+ne\s+olmal[ıi]"
    r"|nas[ıi]l\s+bir\s+plan" + _NOT_LETTER + r"|plan(?:a)?\s+(?:laz[ıi]m|ihtiya[çc])"
    # a roadmap, and a ranked list or a shortlist
    rf"|yol\s+harita(?:s[ıi](?:n[ıi])?)?\s+(?:(?:bir|bana|bize)\s+)*{_TR_VERB}"
    r"|s[ıi]ral[ıi]\s+(?:bir\s+)?liste"
    r"|(?:[öo]nem|[öo]ncelik)\s+s[ıi]ras[ıi]na\s+g[öo]re\s+(?:s[ıi]rala|listele)"
    r"|k[ıi]sa\s+liste"
    # the page asked for by name: "sayfa olarak sun", "kart şeklinde göster"
    rf"|(?:sayfa|kart)\s+(?:olarak|[şs]eklinde|halinde)\s+{_TR_VERB}"
    r")",
    _FLAGS,
)
_EN_MAKE: str = (
    r"(?:make|create|draft|write|build|give|prepare|outline|sketch|put\s+together|come\s+up\s+with|lay\s+out)"
)
_PLAN_ASKED_EN: re.Pattern[str] = re.compile(
    r"\b(?P<words>"
    # "make a plan", "write me a short migration plan", "give us the plan"
    + _EN_MAKE
    + r"\s+(?:me\s+|us\s+)?(?:a|an|the|my|our)\s+(?:[a-z-]+\s+){0,3}?"
    + _NOT_A_PLAN
    + r"plan(?:s)?\b(?!\s+(?:limit|tier|usage|subscription|mode)\b)"
    # "what should the plan be", "what should our plan be" (not "what is the plan", a question of what was decided)
    r"|what\s+should\s+(?:the|our|my)\s+plan\s+be\b"
    # a roadmap, and a ranked list or a shortlist
    r"|" + _EN_MAKE + r"\s+(?:me\s+|us\s+)?(?:a|an|the)\s+(?:[a-z-]+\s+){0,2}?roadmap\b"
    r"|ranked\s+list|short-?list\b"
    r"|rank\s+(?:them|these|those|the|my|our)\b"
    # the page asked for by name: "show it as a page", "put the plan on a page"
    r"|(?:show|put|present)\s+(?:it|this|that|them|the\s+plan)\s+(?:as|on)\s+a\s+(?:page|card)"
    r")",
    _FLAGS,
)


def owners_words(goal: str) -> str:
    """``goal`` without what is not the owner's own words: fenced blocks, quoted lines, text in quotation marks and
    paragraphs wholly in brackets. The capital İ is read as I, which Python folds to no single letter."""
    text: str = goal.replace("İ", "I")
    for pattern in (_FENCED, _QUOTED_LINE, _QUOTED, _BRACKETED_PARAGRAPH):
        text = pattern.sub(" ", text)
    return text


def text_asked(goal: str) -> bool:
    """Whether the owner's words of ``goal`` ask for the answer as text, or for no page."""
    return _TEXT_ASKED.search(owners_words(goal)) is not None


def owed_page_words(goal: str) -> str | None:
    """The words of ``goal`` that ask for a plan or a ranked list, so owe a page, as the owner wrote them; ``None`` when
    it asks for none, or asks for the answer as text."""
    if text_asked(goal):
        return None
    text: str = owners_words(goal)
    found: list[re.Match[str]] = [
        match for pattern in (_PLAN_ASKED_TR, _PLAN_ASKED_EN) if (match := pattern.search(text)) is not None
    ]
    if not found:
        return None
    first: re.Match[str] = min(found, key=lambda match: match.start("words"))
    return first.group("words").strip()
