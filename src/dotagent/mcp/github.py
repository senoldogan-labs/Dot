"""GitHub's own MCP server, reached at ``api.githubcopilot.com`` (item 2113), and the two headers it takes that make it
safer to hand to a model, as github/github-mcp-server's ``docs/remote-server.md`` names them (read on 2026-11-28):

- ``X-MCP-Lockdown``: on a public repository, the details of issues, pull requests and comments written by someone
  without push access are hidden, so a stranger's words planted there do not reach the model. GitHub calls it a
  best-effort content filter, not a security boundary: Dot still fences what a tool returns as outside content.
- ``X-MCP-Readonly``: the server offers its read tools alone.

Each is off for a value of ``""``, ``false``, ``f``, ``no``, ``n``, ``0`` or ``off`` (any case, spaces aside) and on for
any other. Dot sends lockdown to every GitHub server that names no lockdown of its own (:func:`with_lockdown`), the one
of a ``[[mcp]]`` table, a plugin or another agent too; one that writes ``X-MCP-Lockdown = "false"`` keeps its choice.
Read-only is the owner's switch on Settings › Connect apps (:func:`with_read_only`)."""

from urllib.parse import SplitResult, urlsplit

from dotagent.config import McpServerConfig

GITHUB_MCP_HOST: str = "api.githubcopilot.com"
LOCKDOWN_HEADER: str = "X-MCP-Lockdown"
READ_ONLY_HEADER: str = "X-MCP-Readonly"
_ON: str = "true"
# The values GitHub's server reads as off (docs/remote-server.md); any other value is on.
_OFF_VALUES: frozenset[str] = frozenset({"", "false", "f", "no", "n", "0", "off"})


def is_github_server(config: McpServerConfig) -> bool:
    """Whether ``config`` is GitHub's own MCP server: its host, reached over TLS."""
    if config.url is None:
        return False
    address: SplitResult = urlsplit(config.url)
    return address.scheme.lower() == "https" and (address.hostname or "").lower() == GITHUB_MCP_HOST


def _named(headers: dict[str, str], header: str) -> str | None:
    """The header's name as ``headers`` writes it, in any case; ``None`` when it does not name it."""
    return next((key for key in headers if key.lower() == header.lower()), None)


def header_on(headers: dict[str, str], header: str) -> bool:
    """Whether ``headers`` turn ``header`` on, as GitHub's server reads the value."""
    key: str | None = _named(headers, header)
    return key is not None and headers[key].strip().lower() not in _OFF_VALUES


def with_lockdown(config: McpServerConfig, headers: dict[str, str]) -> dict[str, str]:
    """``headers``, the ones Dot sends ``config``, with lockdown on for GitHub's server when they name none; any other
    server's, or one that names lockdown itself, as they are."""
    if not is_github_server(config) or _named(headers, LOCKDOWN_HEADER) is not None:
        return headers
    return {**headers, LOCKDOWN_HEADER: _ON}


def read_only_of(config: McpServerConfig) -> bool | None:
    """Whether GitHub's server ``config`` is asked for its read tools alone; ``None`` for another server."""
    if not is_github_server(config):
        return None
    return header_on(config.headers, READ_ONLY_HEADER)


def with_read_only(config: McpServerConfig, on: bool) -> McpServerConfig:
    """``config``, GitHub's server, asked for its read tools alone (``on``) or for all of them."""
    kept: dict[str, str] = {
        key: value for key, value in config.headers.items() if key.lower() != READ_ONLY_HEADER.lower()
    }
    return config.model_copy(update={"headers": {**kept, READ_ONLY_HEADER: _ON} if on else kept})
