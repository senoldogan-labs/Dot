"""Whether a Mail send that failed is tried again (item 2331): only when Mail went before it was asked to send."""

import pytest

from dotagent.drafts.scripts import MailRetry, mail_retry


@pytest.mark.parametrize(
    ("stderr", "expected"),
    [
        # The owner's: Mail crashed while the script made the message, in Turkish.
        ("172:266: execution error: Mail bir hatayla karşılaştı: Bağlantı geçersiz. (-609)", "again"),
        ("172:266: execution error: Mail got an error: Application isn't running. (-600)", "again"),
        # At the send itself, or a span that runs over it: the mail may have gone.
        ("642:657: execution error: Mail got an error: Connection is invalid. (-609)", "unknown"),
        ("100:700: execution error: Mail got an error: Connection is invalid. (-609)", "unknown"),
        # Another error, one without its place, and a timeout (no stderr) are not tried again.
        ("172:266: execution error: Mail got an error: Can't get account. (-1728)", "final"),
        ("execution error: Mail got an error: Connection is invalid. (-609)", "final"),
        ("", "final"),
    ],
)
def test_only_mail_gone_before_the_send_is_tried_again(stderr: str, expected: MailRetry) -> None:
    assert mail_retry(stderr) == expected
