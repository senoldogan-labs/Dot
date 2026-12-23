"""Turkish words for the work of a spreadsheet, a document and Mac settings (item 3650, second slice): the index a
skill of that work is also ranked by, in a field of its own beside its name and description
(:func:`dotagent.help.rank.fitting_indexed`), so a Turkish goal shares words with it even when the embeddings are off
and its words never lengthen the English text an English goal is ranked against. Everything here is pure."""

import re
from functools import lru_cache

from dotagent.core.text import fold_search

# Keyed by the words a skill's name says that work with: the name alone, as a skill that merely mentions a
# format in its description is not of that work (item 3996). Each holds the words of that work as a goal
# phrases it ("ses seviyesini düşür") and the suffixed forms of its verbs (hesaplayıp, kapatıp): the word ranking
# compares whole folded words, so a verb's form is listed as it is said. A verb that fits any skill (aç, ekle, kaydet,
# düzenle), the function word ve and words that say other work as often (açık, hesap, sayfa, veri: an open pull
# request, a bank account, a web page, any data) are left out: they matched too much, listing these skills for a goal
# that shared only "ve" with them. The phrases also give the embedding of the index text Turkish to be close to.
# Index only: nothing here reaches a description shown.
TURKISH_INDEX: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("excel", "spreadsheet", "workbook", "xlsx", "xlsm"),
        "Excel tablosu hücreler satır sütun formüller toplamları hesapla çalışma kitabı. tablo tablodaki "
        "tabloya tabloyu tablonun hücre hücreye hücreyi hücreler hücrelerde satır satıra satırı satırlar sütun "
        "sütuna sütunu formül formülü formüller toplam toplamı toplamları hesaplayıp çalışma kitabı kitabını "
        "kitabındaki sayfadaki",
    ),
    (
        ("word", "microsoft word", "word document", "word documents", "docx"),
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
# The nouns of that work whose suffixed forms count as the noun itself, folded as words are: "tabloları",
# "belgeleri", "ayarların" and "hücreleri" are "tablo", "belge", "ayar" and "hücre" (:func:`stemmed`). Each is a
# noun the index already holds, said with the stem it keeps before an ending (başlık, başlığı; metin, metni). A
# word that names other things as often (kitap, a book; sayfa, a page; mod, an English "mode") is not one: its forms
# stay the whole words the index lists, or none.
_STEMS: tuple[str, ...] = tuple(
    sorted(
        {
            fold_search(stem)
            for stem in (
                "tablo",
                "hücre",
                "satır",
                "sütun",
                "formül",
                "toplam",
                "belge",
                "metin",
                "metn",
                "başlık",
                "başlığ",
                "paragraf",
                "biçimlendirme",
                "yazı",
                "ayar",
                "seviye",
                "ekran",
                "görüntü",
                "parlaklık",
                "parlaklığ",
            )
        },
        key=lambda stem: (-len(stem), stem),
    )
)
# The Turkish endings a noun of the index takes, folded (so ı is i and ü is u): plural, possessive, the cases with
# their buffer letters, and "-ki" (tablodaki). A verb's endings (-la, -le: ayarla, görüntüle) are not among them, so
# a verb made of an index noun is not that noun.
_ENDINGS: frozenset[str] = frozenset(
    {
        "lar",
        "ler",
        "m",
        "n",
        "im",
        "in",
        "um",
        "un",
        "imiz",
        "iniz",
        "umuz",
        "unuz",
        "si",
        "su",
        "i",
        "u",
        "a",
        "e",
        "ya",
        "ye",
        "yi",
        "yu",
        "ni",
        "nu",
        "na",
        "ne",
        "nin",
        "nun",
        "da",
        "de",
        "ta",
        "te",
        "nda",
        "nde",
        "dan",
        "den",
        "tan",
        "ten",
        "ndan",
        "nden",
        "ki",
        "yla",
        "yle",
    }
)
_NON_WORD: re.Pattern[str] = re.compile(r"[^\w]+")


@lru_cache(maxsize=4096)
def _ending(rest: str) -> bool:
    """Whether ``rest`` is nothing or a run of :data:`_ENDINGS`."""
    return not rest or any(rest.startswith(end) and _ending(rest[len(end) :]) for end in _ENDINGS)


def stemmed(word: str) -> str:
    """The index noun a folded ``word`` is a suffixed form of (:data:`_STEMS`), else ``word`` as it is: "tablolari"
    is "tablo", "ayarlarin" "ayar", while "toplanti" (a meeting) and "ayarla" (a verb) stay as they are."""
    return next((stem for stem in _STEMS if word.startswith(stem) and _ending(word[len(stem) :])), word)


def turkish_index(name: str, description: str) -> str:
    """The Turkish index words of the kind of work a skill named ``name`` does, or nothing when the name names none
    of the kinds in :data:`TURKISH_INDEX`; the signals are whole folded words or phrases of them, matched on the
    name alone — a ``description`` that merely mentions a format (a weekly report saved as a docx) is not that
    work, and earns no index (item 3996)."""
    said: str = f" {_NON_WORD.sub(' ', fold_search(name))} "
    return " ".join(words for signals, words in TURKISH_INDEX if any(f" {signal} " in said for signal in signals))
