"""The help a run's instructions list (item 166), picked by the words it shares with the run's goal and by how close it
is to the goal in meaning (item 169), as find_help ranks help for a need (:func:`dotagent.help.rank.fused`). While a
run is offered few skills, its instructions list every one; when it is offered more than ``[skills] listed``, they list
those that fit its goal best and say what the others are called, which find_help searches. A skill the goal names
outright (``$name`` or the bare name, item 3650) is listed first, before any word filtering, however far down the
catalogue it sits: past the names the prompt says, and with a one-letter name the words drop. Unlike find_help, which
looks for one need, the instructions keep a skill that shares only some of the goal's words: a goal can ask for more
than one kind of work. A skill that shares none is not listed, however well it fits in meaning, when the embeddings are
off or have not been made yet; its name is still said. A tool group's line names at most
:data:`dotagent.tools.groups.LISTED_TOOLS` of its tools: in a bigger group, those that share the most words with the
goal come first. A spreadsheet, document or Mac-settings skill is also ranked by Turkish words for that work
(:data:`_TURKISH_INDEX`, item 3650), in its index text alone: the description a run is shown does not change, and a
Turkish goal shares words with the skill even when the embeddings are off. Everything here is pure."""

import re
from collections.abc import Sequence

from dotagent.core.text import fold_search
from dotagent.core.types import FrozenModel
from dotagent.help.rank import fitting, fused, named, ranked_text
from dotagent.llm.types import ToolSpec
from dotagent.skills.types import Skill
from dotagent.tools.groups import LISTED_TOOLS, group_of


class SkillListing(FrozenModel):
    """The skills a run's instructions list, and the names of the others the run is offered, in the order they are
    installed (item 659: the instructions name them, so that a skill whose description shares no word with the goal is
    not out of sight)."""

    skills: tuple[Skill, ...]
    left_names: tuple[str, ...]

    @property
    def left(self) -> int:
        """How many more skills the run is offered."""
        return len(self.left_names)


# Turkish words for the work of a spreadsheet, a document and Mac settings (item 3650, second slice), keyed by the
# words a skill's name or description says that work with. Each holds the words of that work as a goal phrases it
# ("ses seviyesini düşür") and the suffixed forms Turkish puts on its nouns and verbs (tablodaki, belgeye, ayarları,
# hesaplayıp): the word ranking compares whole folded words, so "tablo" alone shares nothing with a goal that says
# "tablodaki". A verb that fits any skill (aç, ekle, kaydet, düzenle), the function word ve and words that say other
# work as often (açık, hesap, sayfa, veri: an open pull request, a bank account, a web page, any data) are left out:
# they matched too much, listing these skills for a goal that shared only "ve" with them. The phrases also give the
# embedding of the index text Turkish to be close to. Index only: nothing here reaches a description shown.
_TURKISH_INDEX: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("excel", "spreadsheet", "workbook", "xlsx", "xlsm"),
        "Excel tablosu hücreler satır sütun formüller toplamları hesapla çalışma kitabı. tablo tablodaki "
        "tabloya tabloyu tablonun hücre hücreye hücreyi hücreler hücrelerde satır satıra satırı satırlar sütun "
        "sütuna sütunu formül formülü formüller toplam toplamı toplamları hesaplayıp çalışma kitabı kitabını "
        "kitabındaki sayfadaki",
    ),
    (
        ("microsoft word", "word document", "word documents", "docx"),
        "Word belgesi metin başlık paragraf biçimlendirme. belge belgeye belgeyi belgenin belgedeki belgeler metin "
        "metni metne metindeki başlık başlığı başlıklar paragraf paragrafı paragraflar biçimlendirme "
        "biçimlendirmeyi yazı yazıyı yazının içindekiler tablo tabloyu",
    ),
    (
        ("deep os", "mac setting", "mac settings", "system setting", "system settings", "system action"),
        "Mac ayarları wifi kapat ses seviyesini düşür ses seviyesini yükselt ekran görüntüsü koyu mod bilgisayarı "
        "uyut. ayar ayarları ayarlarda ayarlara ayarlardan ayarı wifiyi ses sesi sesin seviyesini ekran ekranı "
        "görüntüsü görüntüsünü koyu modu modunu parlaklık parlaklığı kapatıp düşürüp yükseltip uyutup "
        "kilitleyip yeniden başlatıp süreçleri uygulamayı",
    ),
)
_NON_WORD: re.Pattern[str] = re.compile(r"[^\w]+")


def _turkish_index(skill: Skill) -> str:
    """The Turkish index words of ``skill``'s kind of work, or nothing when its name and description name none of
    the kinds in :data:`_TURKISH_INDEX`; the signals are whole folded words or phrases of them."""
    said: str = f" {_NON_WORD.sub(' ', fold_search(f'{skill.name} {skill.description}'))} "
    return " ".join(words for signals, words in _TURKISH_INDEX if any(f" {signal} " in said for signal in signals))


def skill_text(skill: Skill) -> str:
    """What a skill is ranked by, for a run's instructions and for find_help: its name, its description and, for a
    spreadsheet, document or Mac-settings skill, the Turkish words of that work (:data:`_TURKISH_INDEX`)."""
    turkish: str = _turkish_index(skill)
    return ranked_text(skill.name, f"{skill.description} {turkish}" if turkish else skill.description)


def listed_skills(skills: Sequence[Skill], query: str, close: Sequence[int], limit: int) -> SkillListing:
    """What a run's instructions list of ``skills``: all of them when they are ``limit`` or fewer, else at most
    ``limit`` of those that share a word with ``query`` or whose places are in ``close`` (those close to it in
    meaning, the closest first), the best fit first. Either way a skill ``query`` names outright comes first
    (:func:`dotagent.help.rank.named`, item 3650), the rest keeping the order above."""
    explicit: list[int] = named([skill.name for skill in skills], query)
    if len(skills) <= limit:
        order: list[int] = [*explicit, *(index for index in range(len(skills)) if index not in explicit)]
        return SkillListing(skills=tuple(skills[index] for index in order), left_names=())
    picked: list[int] = explicit[:limit]
    rest: list[int] = fused(fitting([skill_text(skill) for skill in skills], query), close, limit)
    picked += [index for index in rest if index not in picked][: limit - len(picked)]
    listed: set[int] = set(picked)
    return SkillListing(
        skills=tuple(skills[index] for index in picked),
        left_names=tuple(skill.name for index, skill in enumerate(skills) if index not in listed),
    )


def _group_order(members: Sequence[ToolSpec], query: str) -> list[str]:
    """The names of ``members``, the tools of one group: in their order while its line names them all, else those that
    share a word with ``query`` first, the best fit first, by their names and descriptions, then the others in
    their order."""
    if len(members) <= LISTED_TOOLS:
        return [spec.name for spec in members]
    texts: list[str] = [ranked_text(spec.name, spec.description) for spec in members]
    first: list[int] = fitting(texts, query)
    rest: list[int] = [index for index in range(len(members)) if index not in first]
    return [members[index].name for index in [*first, *rest]]


def tools_in_order(specs: Sequence[ToolSpec], query: str) -> tuple[str, ...]:
    """The names of ``specs`` in the order a run's instructions name them: the tools of each group together, the groups
    in the order of their first tool, and in a group of more than LISTED_TOOLS those that fit ``query`` best first."""
    groups: dict[str, list[ToolSpec]] = {}
    for spec in specs:
        groups.setdefault(group_of(spec.name), []).append(spec)
    return tuple(name for members in groups.values() for name in _group_order(members, query))
