"""Removed unproven catalogue connectors (item 3417, slice of item 3227): Canva, Higgsfield, Datadog and Plaid
Dashboard leave the catalogue and Connect apps directory, while any stored connected server or ``[[mcp]]`` config
entry that named one still loads as the owner's own server."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ValidationError

from dotagent.config import AppConfig, load_config
from dotagent.mcp.connected import ConnectedServers
from dotagent.server.routes_mcp import mcp_subject, service_of

_REMOVED: tuple[str, ...] = ("canva", "higgsfield", "datadog", "plaid")

# As an older Dot saved them in connected-servers.json from Settings > Connect apps.
_STORED_CONNECTED: str = """{
  "servers": [
    {"name": "canva", "url": "https://mcp.canva.com/mcp", "transport": "http", "oauth": true},
    {"name": "higgsfield", "url": "https://mcp.higgsfield.ai/mcp", "transport": "http", "oauth": true},
    {"name": "datadog", "url": "https://mcp.datadoghq.com/api/unstable/mcp-server/mcp",
     "transport": "http", "oauth": true},
    {"name": "plaid", "url": "https://api.dashboard.plaid.com/mcp/sse", "transport": "http", "oauth": true}
  ]
}"""

# As an older Dot or the owner wrote them under [[mcp]] in config.toml.
_STORED_CONFIG_TOML: str = """
[[mcp]]
name = "canva"
url = "https://mcp.canva.com/mcp"
oauth = true

[[mcp]]
name = "higgsfield"
url = "https://mcp.higgsfield.ai/mcp"
oauth = true

[[mcp]]
name = "datadog"
url = "https://mcp.datadoghq.com/api/unstable/mcp-server/mcp"
oauth = true

[[mcp]]
name = "plaid"
url = "https://api.dashboard.plaid.com/mcp/sse"
transport = "sse"
oauth = true
"""


def _problems(model: type[BaseModel], raw: str) -> list[str]:
    """What keeps ``raw`` from loading through ``model``, in the shape of ``test_stored_old_data_loads.py``."""
    try:
        model.model_validate_json(raw)
    except ValidationError as error:
        return [
            f"{model.__name__}.{'.'.join(str(part) for part in found['loc'])}: {found['msg']}"
            f" (input {found.get('input')!r})"
            for found in error.errors()
        ]
    return []


def test_a_stored_connected_server_naming_a_removed_connector_still_loads() -> None:
    assert _problems(ConnectedServers, _STORED_CONNECTED) == []
    record: ConnectedServers = ConnectedServers.model_validate_json(_STORED_CONNECTED)
    assert [server.name for server in record.servers] == list(_REMOVED)
    assert all(server.oauth for server in record.servers)
    # None matches a catalogue service any more: each stands as the owner's own server with no catalogue mark.
    assert [service_of(server) for server in record.servers] == [None, None, None, None]
    subjects: list[tuple[str, str | None]] = [
        (mcp_subject(server.name, server).name, mcp_subject(server.name, server).mark) for server in record.servers
    ]
    assert subjects == [("canva", None), ("higgsfield", None), ("datadog", None), ("plaid", None)]


def test_a_stored_config_naming_a_removed_connector_still_loads(tmp_path: Path) -> None:
    config_file: Path = tmp_path / "config.toml"
    config_file.write_text(_STORED_CONFIG_TOML, encoding="utf-8")
    config: AppConfig = load_config(config_file)
    assert [server.name for server in config.mcp] == list(_REMOVED)
    assert [service_of(server) for server in config.mcp] == [None, None, None, None]
