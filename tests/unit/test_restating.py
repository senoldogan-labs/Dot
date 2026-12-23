"""Whether a run's answer restates a text reply (item 620): the owner's chat of 2026-10-24 showed a screenshot's
description twice, as a reply and as the answer the finish wrote again in other words; a reply that says what the answer
does not (the review of item 567) stays."""

import pytest

from dotagent.agent.languages import _WORDS, message_language, told_language
from dotagent.agent.loop import RunOutcome, _said_last, restating_at_finish, with_restated
from dotagent.agent.restating import Restating, missing_lines, restates, said_again


def _words(*replies: tuple[int, str]) -> Restating:
    """Replies the answer is compared with word by word."""
    return Restating(repeated=replies, translatable=(), asked=())


# The owner's run, a reply and the finish after the loop's note, as their chat showed them (shortened to three lines).
_REPLY: str = """Ekran görüntüsünü yukarıda attım, bir kopyasını da kaydettim:
`/Users/dogan/Library/Application Support/Dot/workspace/screenshots/ekran-2026-10-24-1617.png`

Ekranda ne var:
- **Önde kod editörü (Nightly)** açık: "Dot / Web-research araç kuralları düzeltmesi" konuşması. Sağ panelde "main"
  dalı, commit/changes (+178), 3 çalışan agent ve önceki 56 agent'tan 3'ü failed görünüyor.
- **Sağ üstte** bir bildirim: "Sahibim — Kral ekranda ne görüyorsun mesela bir ekran fotoğrafı yollasana bana".
- Sağ altta **Mesajlar** uygulaması Dock'ta, üstte menü çubuğunda tarih/saat **Cmt 24.10. 16:17**, pil %81."""
_ANSWER: str = """Ekran görüntüsünü yukarıda attım, dosya olarak da kaydettim:
`/Users/dogan/Library/Application Support/Dot/workspace/screenshots/ekran-2026-10-24-1617.png` (2.6 MB, 1366x888).

Ekranda ne var:
- **Önde kod editörü (Nightly)**: "Dot / Web-research araç kuralları düzeltmesi" konuşması açık. Sağ panelde `main`
  dalı, "Changes +178 −6", 3 çalışan agent ve önceki 56 agent'tan "3 failed".
- **Sağ üstte** macOS bildirimi: "Sahibim — Kral ekranda ne görüyorsun mesela bir ekran fotoğrafı yollasana bana".
- **Menü çubuğu**: Cmt 24.10. 16:17, pil %81; Dock'ta Mesajlar uygulaması açık ve imleç onun üzerinde."""


def test_the_owners_screenshot_described_again_in_other_words_is_restated() -> None:
    assert restates(_REPLY, _ANSWER)


def test_a_reply_with_a_line_the_answer_left_out_is_not_restated() -> None:
    """The review of item 567: a warning the finish left out would be lost with the reply."""
    assert not restates(f"{_REPLY}\nAma yedekleme adımı başarısız oldu: disk dolu.", _ANSWER)
    assert not restates(
        "The prompt for the coding agent:\n1. Fix defect 1 in the search service.\n"
        "But the backup step failed: the disk is full.",
        "Here is the prompt you can give the coding agent:\n1. Fix defect 1 in the search service.",
    )


def test_an_answer_that_only_points_at_the_reply_does_not_restate_it() -> None:
    assert not restates(_REPLY, "Yukarıda.")
    assert not restates(_REPLY, "See the reply above for the description of the screen, with the file's path.")


def test_the_same_words_and_a_reworded_first_line_are_restated() -> None:
    body: str = "\n".join(f"{n}. Fix defect {n} in the search service and add a test." for n in range(1, 6))
    reworded: str = f"Here is the prompt you can give the coding agent:\n{body}"
    assert restates(f"The prompt for the coding agent, to paste as it is:\n{body}", reworded)
    assert restates(body, body)


def test_lines_of_marks_alone_and_blank_lines_ask_nothing() -> None:
    assert restates("Done.\n\n---\n", "Done: the files are in place.")


def test_a_number_or_a_not_the_answer_lost_keeps_the_reply() -> None:
    """The review of item 620: most of a line's words held is not enough when the answer lost what turns its sense."""
    assert not restates(
        "The backup did not finish before midnight on Friday.", "The backup finished before midnight on Friday."
    )
    assert not restates("The tests ran: 41 passed and 2 failed today.", "The tests ran: 41 passed and failed today.")
    assert not restates("Rapor dosyası klasörde yok, yeniden yazılmalı.", "Rapor dosyası klasörde, yeniden yazılmalı.")
    # The same number written another way, and a "not" kept, are held.
    assert restates("Saat 16:17, pil %81; dosya hâlâ yok.", "Pil 81%, saat 16.17 itibarıyla; dosya hâlâ yok.")


def test_a_name_the_answer_wrote_more_exactly_is_restated() -> None:
    """Item 1129, the owner's chat of 2026-11-11: the finish wrote a name server's name more exactly; the digit in a
    name is not a number the answer lost, and the reply showed as a second answer."""
    assert restates(
        "| Nameserver | `pns6x.cloudns.*` (ücretsiz DNS) | kurumsal |\nDomain 3 gün önce kaydedildi.",
        "| Nameserver | `pns61-64.cloudns.*` (ücretsiz DNS) | kurumsal |\nDomain 3 gün önce kaydedildi.",
    )
    assert not restates("Domain 3 gün önce kaydedildi.", "Domain 30 gün önce kaydedildi.")
    # A number after a mark in a name is still a number (the review of item 1129).
    assert not restates("Server up on localhost:8080.", "Server up on localhost:8081.")
    assert not restates("Pinned web-research v1.4.8.", "Pinned web-research v1.4.9.")
    # The price of the rule: digits in a name's letters are its words, and a name changed there is reworded.
    assert restates("Pinned web-research v4.", "Pinned web-research v5.")


def test_the_last_words_a_run_said_are_said_again_when_the_answer_holds_them_whole() -> None:
    """The owner's chat of 2026-12-08: the cleanup's report, then the finish with the same words and the goal check's
    note under them."""
    report: str = "Yaklaşık 14,6 GB daha Çöp'e taşıdım: tarayıcı önbellekleri ve eski yükleyiciler."
    assert said_again(report, report)
    assert said_again(f"  {report}\n", f"**{report}**\n\n---\nGoal check: achieved, reasonable")
    assert said_again(report, f"Özet:\n{report}\nGeri kalanı yerinde duruyor.")
    assert not said_again(f"{report} Ama Çöp boşaltılamadı.", report)
    assert not said_again("", report)
    # The note is no part of the answer: words that stand only in it are not the answer's.
    assert not said_again("achieved, reasonable", f"{report}\n\n---\nGoal check: achieved, reasonable")


def test_a_run_ends_naming_the_step_whose_text_its_finish_says_again() -> None:
    """The owner's run of 2026-12-08: step 5 said the report, step 6 called finish with the same words, and the goal
    check's note came under them in the result. The end names step 5, so the chat shows the report once."""
    report: str = "Yaklaşık 14,6 GB daha Çöp'e taşıdım: tarayıcı önbellekleri ve eski yükleyiciler."
    said = None
    for step, text in ((1, ""), (4, "Önbelleklere bakıyorum."), (5, report), (6, "")):
        said = _said_last(said, step, text)
    assert said == (5, report)
    held = restating_at_finish([], said, None, report, ())
    assert held.repeated == ((5, report),) and held.translatable == ()
    noted = RunOutcome(status="done", result=f"{report}\n\n---\nGoal check: achieved, reasonable", needs="")
    assert with_restated(held, noted).restated == (5,)
    # A finish that says something else leaves the text alone, and a step the loop sent back to finish is kept as is.
    assert restating_at_finish([], said, None, "Bitti.", ()).repeated == ()
    assert restating_at_finish([(5, report)], said, None, report, ()).repeated == ((5, report),)


# Item 3557: the finish rewrites the reply and drops a line of it, as the owner's phone showed on 2026-12-20.
_DROPPED_REPLY: str = (
    "Both accounts are connected and answered just now.\n"
    "Gmail holds three unread messages from the school.\n"
    "Outlook holds one unread message from the bank.\n"
    "The school message asks for a reply before Friday.\n"
    "But the backup step failed: the disk is full."
)
_DROPPED_FINISH: str = (
    "Both accounts are connected: they answered just now.\n"
    "Gmail has three unread messages from the school, and Outlook one from the bank.\n"
    "The school asks for a reply before Friday."
)


def test_a_finish_that_drops_a_line_keeps_it_in_the_answer_and_names_the_reply() -> None:
    """The chat shows the answer once, the dropped warning with it, and the reply's step is named restated."""
    assert not restates(_DROPPED_REPLY, _DROPPED_FINISH)
    ended = with_restated(_words((2, _DROPPED_REPLY)), RunOutcome(status="done", result=_DROPPED_FINISH, needs=""))
    assert ended.restated == (2,)
    assert ended.result.count("But the backup step failed: the disk is full.") == 1
    assert ended.result.startswith(_DROPPED_FINISH)
    assert restates(_DROPPED_REPLY, ended.result)


def test_a_line_whose_number_or_not_the_finish_lost_is_kept_whole() -> None:
    """Most of a line's words held is not held when what turns its sense is gone: the line stands in its own words."""
    reply = "The backup did not finish before midnight on Friday.\nThe tests ran: 41 passed and 2 failed today."
    finish = "The backup finished before midnight on Friday.\nThe tests ran: 41 passed and failed today."
    ended = with_restated(_words((3, reply)), RunOutcome(status="done", result=finish, needs=""))
    assert ended.restated == (3,)
    assert "The backup did not finish before midnight on Friday." in ended.result
    assert "The tests ran: 41 passed and 2 failed today." in ended.result


def test_what_the_finish_adds_stays_and_what_it_dropped_joins_it() -> None:
    finish = f"{_DROPPED_FINISH}\nNothing else waits on you today."
    ended = with_restated(_words((2, _DROPPED_REPLY)), RunOutcome(status="done", result=finish, needs=""))
    assert ended.restated == (2,)
    assert "Nothing else waits on you today." in ended.result
    assert ended.result.count("the disk is full") == 1


def test_a_pointer_and_an_announcement_leave_the_reply_standing() -> None:
    """A finish that only points at the reply, and one that says something else after a step announced, rewrite
    nothing: the reply stays and the answer is as the finish wrote it."""
    pointer = with_restated(_words((2, _DROPPED_REPLY)), RunOutcome(status="done", result="See above.", needs=""))
    assert pointer.restated == () and pointer.result == "See above."
    announced = with_restated(
        _words((2, "I check both accounts and their calendars now, then I tell you what waits.")),
        RunOutcome(status="done", result=_DROPPED_FINISH, needs=""),
    )
    assert announced.restated == () and announced.result == _DROPPED_FINISH


def test_a_kept_line_stands_in_the_answer_over_the_goal_checks_note() -> None:
    """Words that stand only in the check's note do not hold a line, and the line joins the answer, not the note."""
    result = f"{_DROPPED_FINISH}\n\n---\nGoal check: achieved, the backup step and the disk were read."
    ended = with_restated(_words((2, _DROPPED_REPLY)), RunOutcome(status="done", result=result, needs=""))
    assert ended.restated == (2,)
    kept, _, note = ended.result.partition("\n\n---\nGoal check: ")
    assert "But the backup step failed: the disk is full." in kept
    assert note == "achieved, the backup step and the disk were read."


def test_two_replies_the_finish_rewrites_are_named_and_nothing_stands_twice() -> None:
    """A weak model says the answer twice before it finishes: both steps go, the dropped line stands once."""
    ended = with_restated(
        _words((2, _DROPPED_REPLY), (3, _DROPPED_REPLY)), RunOutcome(status="done", result=_DROPPED_FINISH, needs="")
    )
    assert ended.restated == (2, 3)
    assert ended.result.count("the disk is full") == 1


def test_a_dropped_lead_in_whose_list_the_finish_kept_does_not_dangle() -> None:
    """The owner's run of 2026-12-20: the finish dropped "two things to try:" and kept both items, so the lead-in is
    not kept alone at the answer's end; a lead-in whose next line was dropped too stays with it."""
    reply = (
        "The invite was sent to the team's address.\n"
        "There are two things you can try now:\n"
        "1. Open TestFlight with the account that owns the team.\n"
        "2. Ask for a new public link once the review passes."
    )
    finish = (
        "The invite was sent to the team's address.\n"
        "1. Open TestFlight with the account that owns the team.\n"
        "2. Ask for a new public link once the review passes."
    )
    assert missing_lines(reply, finish) == ()
    assert missing_lines(reply, "The invite was sent to the team's address.") == (
        "There are two things you can try now:",
        "1. Open TestFlight with the account that owns the team.",
        "2. Ask for a new public link once the review passes.",
    )


# Item 3950: the owner asked in Turkish what a photo shows, and the answer came twice, in English and in Turkish.
_ASKED: str = "Bu fotoğrafta ne var?"
_PHOTO_ENGLISH: str = (
    "The photo shows a red car that is parked in front of a house. There are two trees behind it, and a dog is sitting"
    " on the steps with a ball in its mouth."
)
_PHOTO_TURKISH: str = (
    "Fotoğrafta bir evin önüne park edilmiş kırmızı bir araba var. Arkasında iki ağaç duruyor ve merdivenlerde ağzında"
    " top olan bir köpek oturuyor."
)


def _finished(reply: str, answer: str, asked: tuple[str, ...]) -> RunOutcome:
    """The end of a run that was told to finish after ``reply`` and finished with ``answer``."""
    held = restating_at_finish([(2, reply)], (2, reply), None, answer, asked)
    return with_restated(held, RunOutcome(status="done", result=answer, needs=""))


def test_an_answer_written_again_in_the_owners_language_names_the_reply_restated() -> None:
    ended = _finished(_PHOTO_ENGLISH, _PHOTO_TURKISH, (_ASKED,))
    assert ended.restated == (2,) and ended.result == _PHOTO_TURKISH
    beside = restating_at_finish([], (3, _PHOTO_ENGLISH), (3, _PHOTO_ENGLISH), _PHOTO_TURKISH, (_ASKED,))
    outcome = RunOutcome(status="done", result=_PHOTO_TURKISH, needs="")
    assert with_restated(beside, outcome).restated == (3,)


def test_a_line_said_before_other_calls_is_left_alone() -> None:
    """The loop forgets the replies told to finish once the run acts, and the line is not beside the finish."""
    held = restating_at_finish([], (2, _PHOTO_ENGLISH), None, _PHOTO_TURKISH, (_ASKED,))
    assert with_restated(held, RunOutcome(status="done", result=_PHOTO_TURKISH, needs="")).restated == ()


def test_a_reply_in_another_language_stays_when_it_may_be_more_than_the_answer_written_first() -> None:
    # The reply is in the owner's language and the answer is not.
    assert _finished(_PHOTO_TURKISH, _PHOTO_ENGLISH, (_ASKED,)).restated == ()
    # Too short to tell its language for certain.
    assert _finished("Red car, small house.", "Kırmızı araba, küçük ev.", (_ASKED,)).restated == ()
    # The owner asked for words in another language.
    assert _finished(_PHOTO_ENGLISH, _PHOTO_TURKISH, ("Bunu İngilizce anlat.",)).restated == ()
    # The answer lost a figure of the reply.
    assert _finished(f"{_PHOTO_ENGLISH} It costs 45 euros.", _PHOTO_TURKISH, (_ASKED,)).restated == ()
    # The answer only points at the reply.
    assert _finished(_PHOTO_ENGLISH, "Yukarıda bir açıklama var.", (_ASKED,)).restated == ()
    # The answer left a sentence of the reply out, and is about as long.
    longer: str = f"{_PHOTO_ENGLISH} But the picture is blurred."
    assert _finished(longer, _PHOTO_TURKISH, (_ASKED,)).restated == ()


def test_a_letter_written_for_somebody_else_stays_beside_an_answer_about_it() -> None:
    """The review of this item: the draft was the only copy, and the answer about it was as long as the draft."""
    asked: tuple[str, ...] = ("John'un mailine cevap yaz.",)
    body: str = "thank you for the questions. The delivery is on its way and you will have it before the weekend."
    about: str = (
        "John'un sorularını yanıtlayan bir mail bu ve teslimatın yolda olduğunu söylüyor. Onaylarsan gönderirim."
    )
    assert _finished(f"Hi John,\n\n{body}", about, asked).restated == ()
    pointing: str = "Taslağı yukarıda hazırladım, bu mail John'un sorularını yanıtlıyor. Onaylarsan hemen gönderirim."
    assert _finished(body.capitalize(), pointing, asked).restated == ()
    # Each guard holds without the others: the greeting with a title in it, and what the owner asked for.
    titled: str = (
        "Dear Mr. Smith,\n\nThank you for your questions. The delivery is on its way and you will have it soon."
    )
    ready: str = (
        "Bay Smith için bir metin bu, sorularını yanıtlıyor ve teslimatın yolda olduğunu söylüyor. Onaylarsan gider."
    )
    parted: str = (
        "Bay Smith için bir metin bu. Sorularını yanıtlıyor. Teslimatın yolda olduğunu söylüyor. Onaylarsan gider."
    )
    assert _finished(titled, parted, ("Smith'i bilgilendir.",)).restated == ()
    assert _finished(body.capitalize(), ready, asked).restated == ()


def test_a_word_two_of_the_languages_write_tells_nothing() -> None:
    lists: tuple[frozenset[str], ...] = tuple(_WORDS.values())
    assert not any(one & other for at, one in enumerate(lists) for other in lists[at + 1 :])
    assert told_language("Backup on Monday, sync on Tuesday, report on Friday: done.") is None
    assert message_language("turn on dark mode") is None
    reply: str = "I ran the backup and it finished. But the copy to the disk failed."
    answer: str = "Backup on Monday, sync on Tuesday, report on Friday: done."
    assert _finished(reply, answer, ("turn on backups",)).restated == ()


def test_the_three_languages_are_told_and_an_unsure_text_is_not() -> None:
    assert told_language(_PHOTO_ENGLISH) == "en"
    assert told_language(_PHOTO_TURKISH) == "tr"
    assert told_language("Kuvassa on punainen auto talon edessä, ja sen takana näkyy puita.") == "fi"
    assert told_language("OK, 42.") is None
    assert message_language("Mitä tässä kuvassa on?") == "fi"
    assert message_language(_ASKED) == "tr"
    assert message_language("ok") is None


def test_a_reply_that_says_not_or_speaks_to_somebody_stays_beside_a_translation() -> None:
    """Item 3960: the answer said the old backup was deleted, and the only line that said it was not was hidden."""
    asked: tuple[str, ...] = ("Bu klasöre bir not yaz ve ne yaptığını söyle.",)
    kept: str = "I saved the note to your folder, but I could not delete the old backup."
    lost: str = "Notu klasörüne kaydettim ve eski yedeği bilgisayarından tamamen sildim."
    assert _finished(kept, lost, asked).restated == ()
    # The same pair is a translation once nothing in it is denied.
    said: str = "I saved the note to your folder, and I have deleted the old backup."
    assert _finished(said, lost, asked).restated == (2,)
    # A letter that opens with a name, and a request without a word for a letter.
    spoken_to: str = "Ali, I fixed your bike today and it runs well now."
    about: str = "Ali'ye bisikletini bugün tamir ettiğimi söyleyen bir yazı yazdım."
    assert _finished(spoken_to, about, ("Ali'ye bir şeyler yaz.",)).restated == ()
    for bold in ("**Ali,**", "**Ali**,", "__Ali,__"):
        assert _finished(spoken_to.replace("Ali,", bold), about, ("Bir şeyler yaz.",)).restated == ()
    assert _finished(spoken_to.replace("Ali", "Kimberly"), about, ("Bir şeyler yaz.",)).restated == ()


# What the owner is told beside each denial below: as long, in the other language, and without the denial.
_SAID_TURKISH: str = "Notu bu klasöre kaydettim ve eski yedeği bilgisayarından tamamen sildim."
_SAID_ENGLISH: str = "I saved the note to this folder and deleted the old backup of the project."


@pytest.mark.parametrize(
    ("reply", "answer"),
    [
        *(
            (f"I saved the note to this folder, but {denial}.", _SAID_TURKISH)
            for denial in (
                "I was unable to delete the old backup",
                "I failed to delete the old backup",
                "the old backup couldn’t be deleted",
                "I left without deleting the backup",
                "access was denied for the old backup",
                "I skipped the old backup",
                "I went on, skipping the old backup",
                "the deletion of the backup was cancelled",
            )
        ),
        *(
            (f"Notu bu klasöre kaydettim ve işim bitti ama {denial}.", _SAID_ENGLISH)
            for denial in (
                "eski yedeği silemem",
                "bunu yapamam",
                "eski yedek orada yoktu",
                "o dosya yedek değildi",
                "eski yedeği silmedim",
                "eski yedeği silmiyorum",
                "eski yedeği silemeyiz",
                "eski yedeği silmeden bıraktım",
                "eski yedek silinmemiş",
                "silinemeyen iki dosya kaldı",
                "silmediklerimi aşağıya yazdım",
                "eski yedeği silmeyip bıraktım",
                "eski yedeği silmek imkânsızdı",
                "eski yedeğin silinmesi iptal edildi",
            )
        ),
        *(
            (f"Tallensin muistion tähän kansioon ja se on valmis, {denial}.", _SAID_TURKISH)
            for denial in (
                "mutta en poistanut vanhaa kopiota",
                "mutta vanha kopio jäi poistamatta",
                "mutta kopion poisto peruttiin",
                "mutta kopion poisto peruutettiin",
            )
        ),
    ],
)
def test_every_common_way_to_say_not_keeps_the_reply(reply: str, answer: str) -> None:
    """The review of item 3960: an ending or a verb denies as well as "not" does."""
    assert told_language(reply) is not None
    assert _finished(reply, answer, ()).restated == ()


@pytest.mark.parametrize(
    ("reply", "answer"),
    [
        ("The photo shows a medium sized social media page and it opens immediately.", "Fotoğrafta orta boy bir sosyal"
         " medya sayfası var ve bu sayfa hemen açılıyor."),
        ("Sure, the note is in this folder and the old backup is deleted.", _SAID_TURKISH),
        ("Anyway, the note is in this folder and the old backup is deleted.", _SAID_TURKISH),
        ("Finally, the note is in this folder and the old backup is deleted.", _SAID_TURKISH),
        ("Tamam, notu bu klasöre kaydettim ve en eski yedeği de tamamen sildim.", _SAID_ENGLISH),
        ("Bu klasörü düzenlemeye başladım ve eski yedeği silmeyi de tamamladım.", _SAID_ENGLISH),
        ("İşte, bu klasör için en iyi not ve silmeden önce aldığım bir yedek daha.", _SAID_ENGLISH),
    ],
)  # fmt: skip
def test_a_translation_that_denies_nothing_and_speaks_to_nobody_is_shown_once(reply: str, answer: str) -> None:
    """The review of item 3960: a part of a word, another language's word and an opening "Sure," kept the reply."""
    assert _finished(reply, answer, ()).restated == (2,)
