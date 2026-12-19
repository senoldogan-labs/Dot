"""The browser never opens Dot's own interface (item 135): this Mac on the daemon's port in any spelling a browser
reads, a dot at the end of the host included (item 140), or a name of ``[server] reach``. A server of this Mac on
another port and the web stay open."""

from pathlib import Path

import pytest

from dotagent.browser.safety import UrlVerdict, check_browser_url, forbidden_target, request_verdict
from dotagent.config import AppConfig, ServerConfig, load_default_config
from dotagent.core.errors import ToolInputError
from dotagent.phone.ports import DEFAULT_PHONE_PORTS
from dotagent.tools.browser import checked_url

SERVER: ServerConfig = ServerConfig(host="127.0.0.1", port=8765, reach=["mac.tail1234.ts.net"], keep_awake=False)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8765/",
        "http://localhost:8765/#/approvals",
        "http://LOCALHOST:8765/",
        "http://app.localhost:8765/",
        "http://[::1]:8765/api/approvals",
        "http://[::ffff:127.0.0.1]:8765/",
        "http://127.1:8765/",
        "http://2130706433:8765/",
        "http://0x7f.0.0.1:8765/",
        "http://0.0.0.0:8765/",
        "http://127.0.0.1.:8765/",
        "http://localhost.:8765/",
        "https://mac.tail1234.ts.net/#/settings",
        "https://mac.tail1234.ts.net./",
        # The other dots of Unicode and full-width digits, which a browser reads as IDNA does, and percent escapes in a
        # host, which it decodes first (the code review's Y1).
        "http://127\u30020\u30020\u30021:8765/",
        "http://\uff11\uff12\uff17.0.0.1:8765/",
        "http://127%2e0%2e0%2e1:8765/",
        "http://%31%32%37.0.0.1:8765/",
        "http://localhost%2E:8765/",
    ],
)
def test_dots_own_interface_is_never_opened(url: str) -> None:
    verdict: UrlVerdict = check_browser_url(url, (), (), SERVER, DEFAULT_PHONE_PORTS)
    assert not verdict.allowed and "Dot's own interface" in verdict.reason, verdict


@pytest.mark.parametrize(
    "raw",
    ["127.0.0.1:8765", "localhost:8765/#/approvals", "\uff11\uff12\uff17.0.0.1:8765", "http://127%2e0%2e0%2e1:8765/"],
)
def test_the_address_checked_url_gives_the_browser_is_the_one_it_checked(raw: str) -> None:
    """The code review's Y1: what the model wrote is made a whole address first (a bare host gets its scheme), and
    that address, the one the browser is given, is the one checked."""
    config: AppConfig = load_default_config()
    with pytest.raises(ToolInputError, match="Dot's own interface"):
        checked_url(raw, config)
    assert checked_url("example.com", config) == "https://example.com"


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:3000/", "http://localhost:5173/", "https://example.com/", "about:blank"]
)
def test_a_server_of_this_mac_on_another_port_and_the_web_stay_open(url: str) -> None:
    assert check_browser_url(url, (), (), SERVER, DEFAULT_PHONE_PORTS).allowed
    assert forbidden_target(url, (), SERVER, DEFAULT_PHONE_PORTS).allowed


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:8765/", "https://mac.tail1234.ts.net/api/approvals", "http://127.1:8765/x.png"]
)
def test_no_request_of_any_kind_reaches_dots_own_interface(url: str) -> None:
    """A resource a page loads, a fetch or a worker's request is refused like a page (item 135): what a page of another
    site would use to read or drive the interface."""
    assert not forbidden_target(url, (), SERVER, DEFAULT_PHONE_PORTS).allowed
    for navigation in (True, False):
        verdict: UrlVerdict = request_verdict(url, navigation, (), (), SERVER, DEFAULT_PHONE_PORTS)
        assert not verdict.allowed and "Dot's own interface" in verdict.reason, (navigation, verdict)


def test_allowed_hosts_bind_the_pages_and_not_what_they_load() -> None:
    """With ``browser.allowed_hosts`` set, a page of another host is refused as before, while the scripts, images and
    fetches of an allowed page come from wherever it has them; a blocked host is refused either way."""
    allowed: tuple[str, ...] = ("example.com",)
    blocked: tuple[str, ...] = ("tracker.example",)
    assert request_verdict("https://example.com/", True, allowed, blocked, SERVER, DEFAULT_PHONE_PORTS).allowed
    assert not request_verdict("https://other.example/", True, allowed, blocked, SERVER, DEFAULT_PHONE_PORTS).allowed
    assert request_verdict(
        "https://cdn.other.example/app.js", False, allowed, blocked, SERVER, DEFAULT_PHONE_PORTS
    ).allowed
    assert not request_verdict(
        "https://tracker.example/pixel.gif", False, allowed, blocked, SERVER, DEFAULT_PHONE_PORTS
    ).allowed
    assert not request_verdict("https://tracker.example/", True, allowed, blocked, SERVER, DEFAULT_PHONE_PORTS).allowed


@pytest.mark.parametrize("url", ["blob:https://example.com/0b6e-4c1a", "data:image/png;base64,iVBORw0KGgo="])
def test_what_a_page_made_itself_is_let_through_as_a_resource_only(url: str) -> None:
    assert request_verdict(url, False, (), (), SERVER, DEFAULT_PHONE_PORTS).allowed
    assert not request_verdict(url, True, (), (), SERVER, DEFAULT_PHONE_PORTS).allowed


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("http://127.0.0.1:8765\\@example.com/", "backslash"),
        ("https://example.com\\@169.254.169.254/", "backslash"),
        ("http://2852039166/latest/meta-data/", "blocked list"),
        ("http://169.254.169.254./", "blocked list"),
        ("http://169%2e254%2e169%2e254/latest/meta-data/", "blocked list"),
        ("http://%ff%fe.example/", "cannot be read"),
    ],
)
def test_an_address_a_browser_reads_otherwise_is_refused_or_read_as_the_browser_does(url: str, reason: str) -> None:
    """The code review's Y1: Python's parser read the host of ``http://127.0.0.1:8765\\@example.com/`` as example.com
    where a browser goes to 127.0.0.1, and a blocked host written as one number passed the block list."""
    verdict: UrlVerdict = check_browser_url(url, (), ("169.254.169.254",), SERVER, DEFAULT_PHONE_PORTS)
    assert not verdict.allowed and reason in verdict.reason, verdict


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8765/oauth/callback?state=abc&code=4/0AX&scope=email",
        "http://localhost:8765/oauth/callback?code=M.C518&state=abc",
        "http://[::1]:8765/oauth/callback?state=abc",
    ],
)
def test_the_way_back_of_a_sign_in_opens_as_a_page_and_as_nothing_else(url: str) -> None:
    """Item 448: a sign-in that opened in Dot's own Chrome comes back to the daemon; the guard lets that page through,
    and the same address loaded by a page (a fetch, an image) stays refused."""
    assert request_verdict(url, True, (), (), SERVER, DEFAULT_PHONE_PORTS).allowed
    assert not request_verdict(url, False, (), (), SERVER, DEFAULT_PHONE_PORTS).allowed
    # The model's own open of the address is judged as before.
    assert not check_browser_url(url, (), (), SERVER, DEFAULT_PHONE_PORTS).allowed


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8765/oauth/callback/",
        "http://127.0.0.1:8765/oauth/callbackx?state=abc",
        "http://127.0.0.1:8765/OAUTH/callback?state=abc",
        "http://127.0.0.1:8765/oauth/callback/../../api/approvals",
        "http://127.0.0.1:8765/api/approvals?next=/oauth/callback",
        "https://mac.tail1234.ts.net/oauth/callback?state=abc",
        # A browser reads the backslash as /: this is evil.example, which Python's parser takes for the loopback host.
        "http://evil.example\\@127.0.0.1:8765/oauth/callback?state=abc",
    ],
)
def test_nothing_else_of_dots_interface_opens_with_the_way_back(url: str) -> None:
    assert not request_verdict(url, True, (), (), SERVER, DEFAULT_PHONE_PORTS).allowed


# A page a run showed, as show_page names it (item 601).
_SHOWN: str = "/pages/page_Ab3-_x9QkLmN0pQrStUvWxYz"


@pytest.mark.parametrize(
    "url",
    [
        f"http://127.0.0.1:8765{_SHOWN}",
        f"http://localhost:8765{_SHOWN}",
        f"http://[::1]:8765{_SHOWN}#top",
        f"http://127.0.0.1.:8765{_SHOWN}",
    ],
)
def test_a_page_a_run_showed_opens_in_the_browser_as_a_page_and_a_frame(url: str) -> None:
    """Item 601: show_page gives the run the page's address so that its browser may look at what it showed; it opens
    whatever the lists say, as the page and as a frame of one, and the model's own open of it passes."""
    assert check_browser_url(url, (), (), SERVER, DEFAULT_PHONE_PORTS).allowed
    assert check_browser_url(url, ("example.com",), ("127.0.0.1", "localhost"), SERVER, DEFAULT_PHONE_PORTS).allowed
    assert request_verdict(url, True, (), (), SERVER, DEFAULT_PHONE_PORTS).allowed
    # Loaded by a page (a fetch, a script), it stays Dot's interface.
    assert not request_verdict(url, False, (), (), SERVER, DEFAULT_PHONE_PORTS).allowed


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8765/pages/",
        "http://127.0.0.1:8765/pages/page_",
        f"http://127.0.0.1:8765{_SHOWN}/",
        f"http://127.0.0.1:8765{_SHOWN}/../../api/approvals",
        f"http://127.0.0.1:8765{_SHOWN}?next=/api/approvals",
        f"http://127.0.0.1:8765{_SHOWN}%2F..%2F..%2Fapi",
        "http://127.0.0.1:8765/pages/look_abc",
        "http://127.0.0.1:8765/PAGES/page_abc",
        "http://127.0.0.1:8765/api/pages/page_abc",
        f"https://mac.tail1234.ts.net{_SHOWN}",
        f"http://evil.example\\@127.0.0.1:8765{_SHOWN}",
    ],
)
def test_nothing_else_of_dots_interface_opens_with_a_shown_page(url: str) -> None:
    assert not check_browser_url(url, (), (), SERVER, DEFAULT_PHONE_PORTS).allowed
    assert not request_verdict(url, True, (), (), SERVER, DEFAULT_PHONE_PORTS).allowed


def test_a_shown_page_on_another_port_is_any_server_of_this_mac() -> None:
    """Another port is no page of Dot's: it is judged as any server of this Mac, open as any site."""
    verdict: UrlVerdict = check_browser_url(f"http://127.0.0.1:9000{_SHOWN}", (), (), SERVER, DEFAULT_PHONE_PORTS)
    assert verdict.allowed and verdict.reason == "allowed"


def _refusal(url: str, config: AppConfig) -> str:
    with pytest.raises(ToolInputError) as refused:
        checked_url(url, config)
    return str(refused.value)


def test_a_file_of_this_mac_is_refused_with_what_to_do_instead(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 596: the owner's Dot tried to open the page it built in its workspace as a file address and was told only
    that the scheme is not allowed. The refusal stays (a page opened from disk could lead the browser to any other
    file) and says what to do: read the file with read_file; a page of the workspace is shown by its path with
    show_page, which draws it in the conversation and opens it full size in the owner's browser (item 598), and any
    other file of the workspace reaches the owner by its path in the answer. Nothing names a server of this Mac: a
    folder a page names would bring the files around it, the home's keys among them, within the browser's reach (item
    596's review)."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    config: AppConfig = load_default_config()
    workspace: Path = tmp_path / "home" / "workspace"
    page: Path = workspace / "ai herald" / "index.html"
    made: str = _refusal(page.as_uri(), config)
    assert "scheme 'file' is not allowed" in made
    assert "A file of this Mac is read with read_file." in made
    # The page itself, drawn, rather than its text in the panel (item 598).
    assert "give its path to show_page (use_tools with the group pages turns it on)" in made
    assert "its Open shows it full size in the owner's browser" in made
    # The files beside it are written in (item 600); a script's own loads are not, but for the libraries.
    assert "with the files beside it that it names written in" in made
    assert "but for libraries from cdn.jsdelivr.net, unpkg.com, cdnjs.cloudflare.com, esm.sh" in made
    assert "write its path" not in made
    # Item 1344: a run that wanted to look at its page itself was told only how to show the owner, and served the
    # folder on a port of this Mac instead; the address show_page answers with opens in its own browser (item 601).
    # The tool is named, as the web tools, which fetch no page of this Mac, give the same refusal.
    assert "open the address show_page answers with in browser_open: that page opens in the browser." in made
    for other in ("site/About.HTM", "site/feed.xhtml", "chart.svg"):
        assert "give its path to show_page" in _refusal((workspace / other).as_uri(), config)
    # Another file of the workspace: its path in code, which makes it the answer's button to the file in the panel.
    report: Path = workspace / "report.pdf"
    kept: str = _refusal(report.as_uri(), config)
    assert f"write its path in code in the answer (`{report}`): the panel beside the conversation shows it." in kept
    assert "show_page" not in kept
    # A file elsewhere, a key among them, gets the refusal and read_file, which the rules on files judge, and no way to
    # a server; so does a path that climbs out of the workspace (item 596's review).
    for elsewhere in ("file:///Users/dogan/.ssh/id_rsa", f"{workspace.as_uri()}/../../.ssh/id_rsa.html"):
        told: str = _refusal(elsewhere, config)
        assert "A file of this Mac is read with read_file." in told
        assert "write its path" not in told and "show_page" not in told
        for word in ("http.server", "127.0.0.1"):
            assert word not in told and word not in made and word not in kept
    # An address of another scheme gets no such words.
    with pytest.raises(ToolInputError) as other:
        checked_url("ftp://example.com/x", config)
    assert "read_file" not in str(other.value)
