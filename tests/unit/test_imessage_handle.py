"""Unit tests for the pure helpers extracted from ``IMessageChannel._handle`` (item 3311)."""

from structlog.testing import capture_logs

from dotagent.channels import imessage
from dotagent.channels.imessage import MARKER, OLD_MARKER, URL_BALLOON, Row
from dotagent.channels.intake import Accept, Skip, Tell


def _row(
    text: str | None = "hello",
    *,
    rowid: int = 1,
    attachment: bool = False,
    balloon: str | None = None,
) -> Row:
    return Row(rowid=rowid, chat="+358401234567", text=text, sent_at=1_000.0, attachment=attachment, balloon=balloon)


def test_row_drop_rejects_rich_content_empty_link_previews_and_marked_rows() -> None:
    rich = imessage._row_drop(_row("sticker text", balloon="com.apple.messages.MSMessageExtensionBalloonPlugin"))
    assert rich == imessage._LetGo(
        reason="rich content",
        fields=(("balloon", "com.apple.messages.MSMessageExtensionBalloonPlugin"),),
    )

    assert imessage._row_drop(_row(None, balloon=URL_BALLOON)) == imessage._LetGo(reason="a link preview with no link")
    assert imessage._row_drop(_row("", balloon=URL_BALLOON)) == imessage._LetGo(reason="a link preview with no link")
    assert imessage._row_drop(_row("https://example.com", balloon=URL_BALLOON)) is None

    assert imessage._row_drop(_row(f"{MARKER}Dot reply")) == imessage._LetGo()
    assert imessage._row_drop(_row(f"  {OLD_MARKER}older reply")) == imessage._LetGo()
    assert imessage._row_drop(_row("owner command")) is None
    assert imessage._row_drop(_row(None, attachment=True)) is None


def test_has_attachment_ignores_link_preview_page_pictures() -> None:
    assert imessage._has_attachment(_row(attachment=True, balloon=None)) is True
    assert imessage._has_attachment(_row(attachment=True, balloon=URL_BALLOON)) is False
    assert imessage._has_attachment(_row(attachment=False, balloon=None)) is False
    assert imessage._has_attachment(_row(attachment=False, balloon=URL_BALLOON)) is False


def test_needs_owner_check_skips_stop_words_and_non_accept_verdicts() -> None:
    assert imessage._needs_owner_check(Accept("check the calendar")) is True
    for stop in ("/stop", "stop", "dur", "durdur"):
        assert imessage._needs_owner_check(Accept(stop)) is False
    assert imessage._needs_owner_check(Tell("too old")) is False
    assert imessage._needs_owner_check(Skip("no words")) is False


def test_apply_refusal_replaces_verdict_only_when_refused() -> None:
    accepted = Accept("hello")
    told = Tell("already told")
    skipped = Skip("empty")
    assert imessage._apply_refusal(accepted, None) == accepted
    assert imessage._apply_refusal(told, None) == told
    assert imessage._apply_refusal(skipped, None) == skipped
    assert imessage._apply_refusal(accepted, "sent by a run") == Tell("sent by a run")


def test_log_let_go_preserves_level_fields_and_silence() -> None:
    with capture_logs() as logs:
        imessage._log_let_go(1, imessage._LetGo())
        imessage._log_let_go(2, imessage._LetGo(reason="a link of Dot's own"))
        imessage._log_let_go(3, imessage._LetGo(reason="the words of a message of Dot's, unmarked", warning=True))
        imessage._log_let_go(
            4,
            imessage._LetGo(reason="the copy of a message read a moment before", fields=(("copy_of", 1),)),
        )
    assert logs == [
        {"event": "imessage_message_let_go", "log_level": "info", "rowid": 2, "reason": "a link of Dot's own"},
        {
            "event": "imessage_message_let_go",
            "log_level": "warning",
            "rowid": 3,
            "reason": "the words of a message of Dot's, unmarked",
        },
        {
            "event": "imessage_message_let_go",
            "log_level": "info",
            "rowid": 4,
            "reason": "the copy of a message read a moment before",
            "copy_of": 1,
        },
    ]
