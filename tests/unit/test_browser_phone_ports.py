"""Dot's browser and the web tools never reach WebDriverAgent on the owner's iPhone (item 2343, the independent security
review of item 2339): its ports 8100 and 9100, on any host, for a page, a resource a page loads and a fetch alike."""

import pytest

from dotagent.browser.safety import check_browser_url, request_verdict
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import ToolInputError
from dotagent.phone.ports import DEFAULT_PHONE_PORTS
from dotagent.tools.browser import checked_url
from dotagent.web.client import PrivateHostRefused, checked_addresses

CONFIG: AppConfig = load_default_config()
_WDA: tuple[str, ...] = (
    "http://100.101.102.103:8100/source",
    "http://192.168.1.20:8100/status",
    "http://iphone.local:9100/",
    "http://owners-iphone.tail1234.ts.net:8100/session",
    "http://[fd7a:115c:a1e0::1]:8100/status",
)


@pytest.mark.parametrize("url", _WDA)
def test_no_page_resource_or_fetch_of_the_browser_reaches_wda(url: str) -> None:
    ports: tuple[int, ...] = DEFAULT_PHONE_PORTS
    assert not check_browser_url(url, (), (), CONFIG.server, ports).allowed
    for navigation in (True, False):
        verdict = request_verdict(url, navigation, (), (), CONFIG.server, ports)
        assert not verdict.allowed and "WebDriverAgent" in verdict.reason, (url, navigation)


def test_other_ports_are_not_refused() -> None:
    assert DEFAULT_PHONE_PORTS == (8100, 9100)
    assert request_verdict("https://example.com/", True, (), (), CONFIG.server, DEFAULT_PHONE_PORTS).allowed
    assert request_verdict("http://example.com:8080/", False, (), (), CONFIG.server, DEFAULT_PHONE_PORTS).allowed


def test_browser_open_refuses_wda() -> None:
    for url in ("http://100.64.0.9:8100/", "http://192.168.1.20:9100/status"):
        with pytest.raises(ToolInputError, match="WebDriverAgent"):
            checked_url(url, CONFIG)
    assert checked_url("https://example.com/", CONFIG) == "https://example.com/"


async def test_the_web_tools_refuse_wdas_ports_even_where_private_hosts_are_allowed() -> None:
    for host in ("100.101.102.103", "192.168.1.20", "iphone.local"):
        with pytest.raises(PrivateHostRefused, match="WebDriverAgent"):
            await checked_addresses(host, 8100, allow_private_hosts=True, phone_ports=DEFAULT_PHONE_PORTS)
