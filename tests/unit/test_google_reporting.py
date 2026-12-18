import json
import sys
from datetime import date
from pathlib import Path

import httpx
import pytest

import dotagent.mcp.catalogue as catalogue
from dotagent.core.errors import AccountApiError
from dotagent.mcp.catalogue import MCP_SERVICES, on_this_install
from dotagent.mcp.connected import ConnectedServers
from dotagent.mcp.hub import open_hub
from dotagent.mcp.search_console import _read_token, query_search_analytics, search_request
from dotagent.server.routes_mcp import service_of

_START = date(2026, 10, 1)
_END = date(2026, 10, 7)
_TODAY = date(2026, 10, 20)
_SITE = "https://example.com/shop/"


@pytest.mark.asyncio
async def test_search_console_sends_final_web_query_and_returns_its_provenance() -> None:
    query = search_request(_SITE, _START, _END, "query", 10, _TODAY)

    def google(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.host == "www.googleapis.com"
        assert request.url.raw_path == b"/webmasters/v3/sites/https%3A%2F%2Fexample.com%2Fshop%2F/searchAnalytics/query"
        assert request.headers["Authorization"] == "Bearer fixture-token"
        assert json.loads(request.content) == {
            "startDate": "2026-10-01",
            "endDate": "2026-10-07",
            "dimensions": ["query"],
            "rowLimit": 10,
            "type": "web",
            "dataState": "final",
        }
        return httpx.Response(
            200,
            json={
                "responseAggregationType": "byProperty",
                "rows": [{"keys": ["example shop"], "clicks": 12, "impressions": 50, "ctr": 0.24, "position": 1.4}],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(google)) as client:
        report = await query_search_analytics(client, _SITE, query, "fixture-token")
    assert report.property == _SITE
    assert report.method == "searchAnalytics.query"
    assert report.request == query
    assert report.rows[0].keys == ("example shop",)
    assert report.rows[0].clicks == 12


@pytest.mark.asyncio
async def test_search_console_does_not_turn_a_refusal_or_missing_rows_into_zeros() -> None:
    site = "sc-domain:example.com"
    query = search_request(site, _START, _END, "total", 1, _TODAY)
    assert query.dimensions == ()
    responses = iter(
        [
            httpx.Response(403, json={"error": {"message": "Property permission is required"}}),
            httpx.Response(200, json={}),
        ]
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: next(responses))) as client:
        with pytest.raises(AccountApiError, match="Property permission is required"):
            await query_search_analytics(client, site, query, "fixture-token")
        report = await query_search_analytics(client, site, query, "fixture-token")
    assert report.rows == ()
    with pytest.raises(ValueError, match="inclusive date range"):
        search_request(site, _END, _START, "page", 10, _TODAY)


def _fake_gcloud(folder: Path, body: str) -> None:
    gcloud = folder / "gcloud"
    gcloud.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    gcloud.chmod(0o700)


def test_search_console_reads_a_token_from_gcloud_and_refuses_a_failed_or_blank_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    _fake_gcloud(tmp_path, 'echo "ya29.fixture-token"')
    assert _read_token() == "ya29.fixture-token"
    for body in ("echo denied >&2; exit 1", "echo", 'echo "two words"'):
        _fake_gcloud(tmp_path, body)
        with pytest.raises(AccountApiError, match="could not obtain an access token"):
            _read_token()


_REMOVED = ("google-ads", "google-analytics", "google-search-console")

# As an older Dot saved them on Settings > Connect apps, paths and all.
_STORED = """{
  "servers": [
    {"name": "google-ads", "command": "uvx", "args": ["--from", "google-ads-mcp==0.0.6", "google-ads-mcp"],
     "env": {"GOOGLE_APPLICATION_CREDENTIALS": "${MCP_GOOGLE_ADS_ADC_FILE}",
             "GOOGLE_ADS_MCP_TOOLS_CONFIG": "/gone/google_ads_read_only.yaml"}},
    {"name": "google-analytics", "command": "uvx", "args": ["--from", "analytics-mcp==1.1.0", "analytics-mcp"],
     "env": {"GOOGLE_APPLICATION_CREDENTIALS": "${MCP_GOOGLE_ANALYTICS_ADC_FILE}"}},
    {"name": "google-search-console", "command": "/gone/bin/python3.13",
     "args": ["-I", "-m", "dotagent.mcp.search_console"],
     "env": {"GOOGLE_APPLICATION_CREDENTIALS": "${MCP_GOOGLE_SEARCH_CONSOLE_ADC_FILE}"}}
  ]
}"""


def test_a_stored_server_naming_a_removed_google_connector_still_loads() -> None:
    assert not {service.id for service in MCP_SERVICES} & set(_REMOVED)
    record = ConnectedServers.model_validate_json(_STORED)
    assert [server.name for server in record.servers] == list(_REMOVED)
    # None of them is a catalogue service any more: each stands as the owner's own server.
    assert [service_of(server) for server in record.servers] == [None, None, None]


@pytest.mark.asyncio
async def test_a_stored_search_console_server_starts_here_and_offers_only_a_read_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The adapter stays for servers saved before item 3416: one saved with another install's Python starts on this
    one's and still offers only its read tool (kept from the catalogue-based test the removal dropped)."""
    console = ConnectedServers.model_validate_json(_STORED).servers[2]
    started = on_this_install(console)
    assert started.command == sys.executable
    adc = tmp_path / "adc.json"
    adc.write_text("{}", encoding="utf-8")
    fake_gcloud = tmp_path / "gcloud"
    fake_gcloud.write_text("#!/bin/sh\nexit 99\n", encoding="utf-8")
    fake_gcloud.chmod(0o700)
    monkeypatch.setenv("MCP_GOOGLE_SEARCH_CONSOLE_ADC_FILE", str(adc))
    hub = await open_hub([started.model_copy(update={"cwd": str(tmp_path)})], {"PATH": str(tmp_path)})
    try:
        assert hub.failures == ()
        (tool,) = hub.tools
        assert tool.remote_name == "search_analytics"
        assert tool.hints.read_only is True
        assert tool.hints.destructive is False
    finally:
        await hub.close()


def test_a_stored_google_ads_server_reads_this_installs_read_only_tools_file() -> None:
    """A saved Google Ads server names the read-only tools file of the install that added it: each start reads this
    install's, and a tools file of the owner's own is left as theirs (kept from the test the removal dropped)."""
    ads = ConnectedServers.model_validate_json(_STORED).servers[0]
    here = str(Path(catalogue.__file__).with_name("google_ads_read_only.yaml"))
    assert on_this_install(ads).env["GOOGLE_ADS_MCP_TOOLS_CONFIG"] == here
    current = ads.model_copy(update={"env": {**ads.env, "GOOGLE_ADS_MCP_TOOLS_CONFIG": here}})
    assert on_this_install(current) is current, "a config of this install is left as it is"
    other = ads.model_copy(update={"env": {"GOOGLE_ADS_MCP_TOOLS_CONFIG": "/owner/own.yaml"}})
    assert on_this_install(other) is other, "a tools file of the owner's own is theirs"
