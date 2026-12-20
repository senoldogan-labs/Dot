"""Whether a run's answer restates a text reply (item 620): the owner's chat of 2026-10-24 showed a screenshot's
description twice, as a reply and as the answer the finish wrote again in other words; a reply that says what the answer
does not (the review of item 567) stays."""

from dotagent.agent.loop import RunOutcome, _said_last, restating_at_finish, with_restated
from dotagent.agent.restating import missing_lines, restates, said_again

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
    held = restating_at_finish([], said, report)
    assert held == ((5, report),)
    noted = RunOutcome(status="done", result=f"{report}\n\n---\nGoal check: achieved, reasonable", needs="")
    assert with_restated(held, noted).restated == (5,)
    # A finish that says something else leaves the text alone, and a step the loop sent back to finish is kept as is.
    assert restating_at_finish([], said, "Bitti.") == ()
    assert restating_at_finish([(5, report)], said, report) == ((5, report),)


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
    ended = with_restated([(2, _DROPPED_REPLY)], RunOutcome(status="done", result=_DROPPED_FINISH, needs=""))
    assert ended.restated == (2,)
    assert ended.result.count("But the backup step failed: the disk is full.") == 1
    assert ended.result.startswith(_DROPPED_FINISH)
    assert restates(_DROPPED_REPLY, ended.result)


def test_a_line_whose_number_or_not_the_finish_lost_is_kept_whole() -> None:
    """Most of a line's words held is not held when what turns its sense is gone: the line stands in its own words."""
    reply = "The backup did not finish before midnight on Friday.\nThe tests ran: 41 passed and 2 failed today."
    finish = "The backup finished before midnight on Friday.\nThe tests ran: 41 passed and failed today."
    ended = with_restated([(3, reply)], RunOutcome(status="done", result=finish, needs=""))
    assert ended.restated == (3,)
    assert "The backup did not finish before midnight on Friday." in ended.result
    assert "The tests ran: 41 passed and 2 failed today." in ended.result


def test_what_the_finish_adds_stays_and_what_it_dropped_joins_it() -> None:
    finish = f"{_DROPPED_FINISH}\nNothing else waits on you today."
    ended = with_restated([(2, _DROPPED_REPLY)], RunOutcome(status="done", result=finish, needs=""))
    assert ended.restated == (2,)
    assert "Nothing else waits on you today." in ended.result
    assert ended.result.count("the disk is full") == 1


def test_a_pointer_and_an_announcement_leave_the_reply_standing() -> None:
    """A finish that only points at the reply, and one that says something else after a step announced, rewrite
    nothing: the reply stays and the answer is as the finish wrote it."""
    pointer = with_restated([(2, _DROPPED_REPLY)], RunOutcome(status="done", result="See above.", needs=""))
    assert pointer.restated == () and pointer.result == "See above."
    announced = with_restated(
        [(2, "I check both accounts and their calendars now, then I tell you what waits.")],
        RunOutcome(status="done", result=_DROPPED_FINISH, needs=""),
    )
    assert announced.restated == () and announced.result == _DROPPED_FINISH


def test_a_kept_line_stands_in_the_answer_over_the_goal_checks_note() -> None:
    """Words that stand only in the check's note do not hold a line, and the line joins the answer, not the note."""
    result = f"{_DROPPED_FINISH}\n\n---\nGoal check: achieved, the backup step and the disk were read."
    ended = with_restated([(2, _DROPPED_REPLY)], RunOutcome(status="done", result=result, needs=""))
    assert ended.restated == (2,)
    kept, _, note = ended.result.partition("\n\n---\nGoal check: ")
    assert "But the backup step failed: the disk is full." in kept
    assert note == "achieved, the backup step and the disk were read."


def test_two_replies_the_finish_rewrites_are_named_and_nothing_stands_twice() -> None:
    """A weak model says the answer twice before it finishes: both steps go, the dropped line stands once."""
    ended = with_restated(
        [(2, _DROPPED_REPLY), (3, _DROPPED_REPLY)], RunOutcome(status="done", result=_DROPPED_FINISH, needs="")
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
