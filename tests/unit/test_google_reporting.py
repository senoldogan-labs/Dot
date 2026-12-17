"""A stored server naming a removed Google connector still loads (item 3416).

Google Ads, Google Analytics 4 and Google Search Console left the catalogue, and Dot's own Search Console
adapter went with them. What an older Dot saved in its record of connected servers is plain server config, so
it still loads; it is no longer matched to a catalogue service, and the owner sees it as a server of their own
under the name it was saved with. The two package servers still start as saved; the Search Console one names a
module Dot no longer ships, so starting it fails until the owner removes it or adds a replacement by hand.
"""

from dotagent.mcp.catalogue import MCP_SERVICES
from dotagent.mcp.connected import ConnectedServers
from dotagent.server.routes_mcp import service_of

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
