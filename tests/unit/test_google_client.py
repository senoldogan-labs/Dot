"""One Google client for Gmail, Drive and Calendar (item 4041): which of the clients a Mac holds goes under the shared
names at Dot's start, and which records refer to it after; and what a try that did not succeed puts back in Dot's
``.env``. All pure."""

from pathlib import Path

from dotagent.config import McpOwnerClient, McpServerConfig
from dotagent.mcp.catalogue import GOOGLE_CLIENT_NAMES, MCP_SERVICES, McpService, client_names
from dotagent.mcp.google_client import SharedClient, share_google_client, shared_client
from dotagent.server.routes_mcp import put_back, service_config, set_up_as_listed

SERVICES: dict[str, McpService] = {one.id: one for one in MCP_SERVICES}
GMAIL: McpService = SERVICES["gmail"]
DRIVE: McpService = SERVICES["google-drive"]
CALENDAR: McpService = SERVICES["google-calendar"]
SHARED: tuple[str, str] = ("${" + GOOGLE_CLIENT_NAMES[0] + "}", "${" + GOOGLE_CLIENT_NAMES[1] + "}")


def _saved(*servers: tuple[str, str]) -> dict[str, str]:
    """A ``.env`` that holds, for each server name, the client of the letter given."""
    return {
        name: f"{letter}-{part}"
        for server, letter in servers
        for name, part in zip(client_names(server), ("id", "secret"), strict=True)
    }


def _recorded(name: str, url: str | None) -> McpServerConfig:
    """A record of Connect apps as Dot wrote it before item 4041: its client under the server's own names."""
    assert url is not None
    ids: tuple[str, str] = client_names(name)
    client: McpOwnerClient = McpOwnerClient(
        client_id="${" + ids[0] + "}", client_secret="${" + ids[1] + "}", scopes=[], authorize_params={}, issuer=None
    )
    return McpServerConfig(name=name, url=url, transport="http", oauth=True, owner_client=client)


def _found(saved: dict[str, str], *recorded: McpServerConfig) -> SharedClient:
    found: SharedClient | None = shared_client(saved, recorded, (), MCP_SERVICES)
    assert found is not None
    return found


def test_no_client_held_or_half_of_one_shares_nothing() -> None:
    assert shared_client({}, (), (), MCP_SERVICES) is None
    half: dict[str, str] = {client_names("gmail")[0]: "a-id"}
    assert shared_client(half, (), (), MCP_SERVICES) is None


def test_drives_client_is_shared_before_calendars_and_another_client_is_left_where_it_is() -> None:
    found: SharedClient = _found(_saved(("google-drive", "d"), ("google-calendar", "c")))
    assert found.values == ("d-id", "d-secret")
    assert found.servers == () and found.removed == client_names("google-drive")


def test_the_client_of_a_recorded_server_wins_and_its_record_refers_to_the_shared_names() -> None:
    saved: dict[str, str] = _saved(("gmail", "g"), ("google-calendar", "c"))
    calendar: McpServerConfig = _recorded("google-calendar", CALENDAR.url)
    found: SharedClient = _found(saved, calendar)
    assert found.values == ("c-id", "c-secret")
    (moved,) = found.servers
    assert moved.owner_client is not None
    assert (moved.owner_client.client_id, moved.owner_client.client_secret) == SHARED
    assert found.removed == client_names("google-calendar")


def test_a_server_added_by_its_address_under_another_name_gives_its_client() -> None:
    found: SharedClient = _found(_saved(("drive", "a")), _recorded("drive", DRIVE.url))
    assert found.values == ("a-id", "a-secret")
    assert [server.name for server in found.servers] == ["drive"]
    assert found.removed == client_names("drive")


def test_the_shared_client_stays_and_a_server_with_another_is_left_as_it_is() -> None:
    saved: dict[str, str] = {**_saved(("google-drive", "d"), ("google-calendar", "s"))}
    saved.update(zip(GOOGLE_CLIENT_NAMES, ("s-id", "s-secret"), strict=True))
    drive: McpServerConfig = _recorded("google-drive", DRIVE.url)
    found: SharedClient = _found(saved, drive, _recorded("google-calendar", CALENDAR.url))
    assert found.values == ("s-id", "s-secret")
    assert [server.name for server in found.servers] == ["google-calendar"]
    assert found.removed == client_names("google-calendar")


def test_a_server_elsewhere_named_as_an_app_gives_no_client_and_a_name_another_server_refers_to_stays() -> None:
    saved: dict[str, str] = _saved(("gmail", "x"))
    assert shared_client(saved, (_recorded("gmail", "https://mail.example/mcp"),), (), MCP_SERVICES) is None
    by_config: McpServerConfig = McpServerConfig(
        name="mine", url="https://mail.example/mcp", headers={"X": "${" + client_names("gmail")[0] + "}"}
    )
    assert shared_client(saved, (), (by_config,), MCP_SERVICES) is None
    on_google: McpServerConfig = by_config.model_copy(update={"url": GMAIL.url})
    found: SharedClient | None = shared_client(saved, (), (on_google,), MCP_SERVICES)
    assert found is not None and found.removed == (client_names("gmail")[1],)


def test_a_record_under_the_names_from_before_is_still_the_listed_app() -> None:
    assert set_up_as_listed(_recorded("gmail", GMAIL.url), service_config(GMAIL)) is False  # other scopes
    listed: McpServerConfig = service_config(GMAIL)
    assert listed.owner_client is not None
    old: McpServerConfig = _recorded("gmail", GMAIL.url)
    assert old.owner_client is not None
    old = old.model_copy(
        update={"owner_client": old.owner_client.model_copy(update={"scopes": listed.owner_client.scopes})}
    )
    assert set_up_as_listed(old, listed)


def test_a_try_that_did_not_succeed_puts_back_what_it_wrote_over() -> None:
    typed: dict[str, str] = {"HAD": "new", "NONE": "first"}
    replaced: dict[str, str | None] = {"HAD": "old", "NONE": None}
    saved: dict[str, str] = dict(typed)
    assert put_back(typed, replaced, saved, False) == {"HAD": "old"}
    assert put_back(typed, replaced, saved, True) == {"HAD": "old", "NONE": None}
    # Another add wrote one of the names since: they are that one's to put back, the id with its secret.
    assert put_back(typed, replaced, {**saved, "HAD": "newer"}, False) == {}


def test_a_client_that_cannot_be_moved_is_left_and_dot_starts(tmp_path: Path) -> None:
    env: Path = tmp_path / "env"
    # A name Dot reads and does not write again.
    text: str = "".join(f"{name}={value}\n" for name, value in _saved(("gmail", "g")).items()) + "my-proxy.token=zz\n"
    env.write_text(text, encoding="utf-8")
    share_google_client(tmp_path / "servers.json", env, ())
    assert env.read_text(encoding="utf-8") == text
