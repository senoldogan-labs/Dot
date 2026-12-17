"""Unit checks for the pure helpers of ``BrowserSession._read_page`` (item 3371): download detection on initial
navigation, URL-rule and refusal checks on the landed address, and final status selection for ``RenderedDocument``."""

import pytest

from dotagent.browser import session
from dotagent.browser.driver import Navigation
from dotagent.browser.session import RenderedDocument, _first_read_status, _rendered_document, _require_read_landing
from dotagent.config import load_default_config
from dotagent.core.errors import BrowserError, ForbiddenUrlError
from dotagent.phone.ports import DEFAULT_PHONE_PORTS


def test_first_read_status_keeps_page_and_redirect_and_refuses_download() -> None:
    redirected = Navigation(status=None, redirected_to="https://example.com/b")
    assert _first_read_status(Navigation(status=200), "https://example.com/a") == 200
    assert _first_read_status(redirected, "https://example.com/a") is None
    with pytest.raises(BrowserError, match="the address started a download, not a page") as failed:
        _first_read_status(Navigation(status=None, redirected_to=None), "https://example.com/file.zip")
    assert failed.value.context == {"url": "https://example.com/file.zip"}


def test_require_read_landing_distinguishes_refused_hop_forbidden_landing_and_allowed_page() -> None:
    defaults = load_default_config()
    browser = defaults.browser.model_copy(update={"blocked_hosts": ["blocked.example"]})
    refusal = session._Refusal(url="https://blocked.example/hop", reason="blocked on the way")
    # Chrome's error page after a recorded refusal reports that refused request and reason.
    with pytest.raises(ForbiddenUrlError) as refused_hop:
        _require_read_landing("chrome-error://chromewebdata/", refusal, browser, defaults.server, DEFAULT_PHONE_PORTS)
    assert refused_hop.value.message == "the page was sent to a URL that may not be opened; the request was refused"
    assert (refused_hop.value.url, refused_hop.value.reason, refused_hop.value.resource_type) == (
        "https://blocked.example/hop",
        "blocked on the way",
        "document",
    )
    # A page that moved past an earlier refusal onto an allowed address passes; a blocked landing still raises.
    _require_read_landing("https://allowed.example/ok", refusal, browser, defaults.server, DEFAULT_PHONE_PORTS)
    with pytest.raises(ForbiddenUrlError) as forbidden_end:
        _require_read_landing("https://blocked.example/end", None, browser, defaults.server, DEFAULT_PHONE_PORTS)
    assert forbidden_end.value.message == "the page ended up on a URL that may not be opened"
    assert forbidden_end.value.url == "https://blocked.example/end" and forbidden_end.value.resource_type == "document"


def test_rendered_document_takes_last_seen_main_status_or_refuses_unseen_redirect() -> None:
    assert _rendered_document("https://a.example/", "https://a.example/", "<p>ok</p>", 200, []) == RenderedDocument(
        url="https://a.example/",
        status=200,
        html="<p>ok</p>",
    )
    # When a bot wall reloads into the real page, the newest main-frame status wins over the initial 403.
    assert _rendered_document(
        "https://a.example/",
        "https://a.example/ready",
        "<p>ready</p>",
        403,
        [403, 200],
    ) == RenderedDocument(url="https://a.example/ready", status=200, html="<p>ready</p>")
    with pytest.raises(BrowserError, match="the page redirected and its answer was not seen") as unseen:
        _rendered_document("https://a.example/", "https://b.example/landed", "<p>x</p>", None, [])
    assert unseen.value.context == {"url": "https://a.example/", "landed": "https://b.example/landed"}
