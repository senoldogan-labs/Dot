import base64

import pytest

from dotagent.notify.apns import ALERT_BODY, localized_alert_payload
from dotagent.notify.private_preview import (
    Outcome,
    PreviewKeys,
    ShownStep,
    TaskPreview,
    private_alert,
    sealed_preview,
)

_PHONE = "000000000001"
_ROUTE = "#/runs/run_demo"
_AT = 1_700_000_000
_KEY = bytes(range(32))


@pytest.mark.parametrize(
    ("outcome", "vector"),
    [
        ("image", "AAECAwQFBgcICQoLdaRQp7aP0eT83GwNtndWLEALUu0gaoojaIcebO3ybm7G91D8wrfEzqtEsc3yaaW5qag="),
        ("failed", "AAECAwQFBgcICQoLdaRQp7aP0eT83GwNtndWLEALUu0gaoojaIceY+H6ZW6AqMpTvsZRWKpAYClKsDPZwiYd"),
        ("waiting", "AAECAwQFBgcICQoLdaRQp7aP0eT83GwNtndWLEALUu0gaoojaIcecuH6fWKK7ZWhghgi94j4ts77/K/BIODZtw=="),
    ],
)
def test_daemon_vectors_match_the_phone(outcome: Outcome, vector: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotagent.notify.private_preview.os.urandom", lambda count: bytes(range(count)))
    preview = TaskPreview(bot="Vesper", outcome=outcome)
    assert sealed_preview(preview, _KEY, _PHONE, _ROUTE, _AT) == {"v": 1, "at": _AT, "box": vector}
    generic = localized_alert_payload("A task is done", _ROUTE)
    payload = private_alert(generic, preview, _KEY, _PHONE, _AT)
    assert payload["aps"] == {
        "alert": {"title-loc-key": "A task is done", "loc-key": ALERT_BODY},
        "sound": "default",
        "mutable-content": 1,
    }
    assert payload["route"] == _ROUTE


def test_an_approvals_step_is_sealed_as_the_phone_reads_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotagent.notify.private_preview.os.urandom", lambda count: bytes(range(count)))
    step = ShownStep(approval="apr_mbx3k2q1_a1b2c3", summary="Run: date +%Y > stamp")
    preview = TaskPreview(bot="Vesper", outcome="waiting", step=step)
    # The same vector as ios/Next/Tests/PrivateTaskPreviewTests.swift opens.
    assert sealed_preview(preview, _KEY, _PHONE, _ROUTE, _AT)["box"] == (
        "AAECAwQFBgcICQoLdaRQp7aP0eT83GwNtndWLEALUu0gaoojaIcecuH6fWKK7ZXwWFf5dsq+vswM/iiripj+8WXmlwEUrgPAW0hKWS09nHSk"
        "WMaxydmvPuCeNQs/pxJieYgmJPHl8jVjdRjtu4fopjHkHpYlchOztcGpieLNIas6MVtYjhjDDmsrzLQ="
    )


def test_registration_forgets_the_preview_on_opt_out_and_removal() -> None:
    keys = PreviewKeys()
    encoded = base64.b64encode(_KEY).decode()
    keys.set(_PHONE, "apns_token", encoded)
    assert keys.key_for(_PHONE, "apns_token") == _KEY
    assert keys.key_for(_PHONE, "another_token") is None
    keys.set(_PHONE, "apns_token", None)
    assert keys.key_for(_PHONE, "apns_token") is None
    keys.set(_PHONE, "apns_token", encoded)
    keys.forget(_PHONE)
    assert not keys.enrolled()
