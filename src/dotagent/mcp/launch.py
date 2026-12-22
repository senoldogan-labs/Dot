"""The environment an MCP server starts with, and the headers one is reached with."""

import asyncio
import re
from collections.abc import Mapping

from pydantic import JsonValue

from dotagent.config import McpServerConfig, PluginMcpServerConfig
from dotagent.core.errors import ConfigError
from dotagent.core.paths import env_file_path
from dotagent.mcp.github import with_lockdown
from dotagent.secrets import resolve_secret

# A secret written in a value of ``env`` or ``headers``; any other ``${...}`` is left as it is.
SECRET_REFERENCE: re.Pattern[str] = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def owner_client_references(config: McpServerConfig) -> tuple[str, ...]:
    """The references of the OAuth client the owner registered for ``config`` (its id, and its secret if it has one),
    as written; none for a server without one."""
    client = config.owner_client
    if client is None:
        return ()
    return (client.client_id,) if client.client_secret is None else (client.client_id, client.client_secret)


def referenced_secrets(config: McpServerConfig) -> list[str]:
    """The names written as ``${NAME}`` in the values of ``env`` and ``headers`` and in the owner's OAuth client, each
    once: a server whose client is not set is left out with the name that is missing, as one whose key is not."""
    values: tuple[str, ...] = (*config.env.values(), *config.headers.values(), *owner_client_references(config))
    return sorted({name for value in values for name in SECRET_REFERENCE.findall(value)})


def expand_references(value: str, secrets: Mapping[str, str]) -> str:
    return SECRET_REFERENCE.sub(lambda match: secrets[match.group(1)], value)


def _refuse_unallowed(config: McpServerConfig, names: list[str]) -> None:
    """A plugin's server reads only the secrets the owner allowed it (item 3735); refused before any is looked up."""
    if not isinstance(config, PluginMcpServerConfig):
        return
    refused: list[JsonValue] = ["${" + name + "}" for name in names if name not in config.allowed_secrets]
    if refused:
        raise ConfigError(
            "a plugin's MCP server asks for secrets you have not allowed it",
            {"server": config.name, "refused": refused, "hint": "approve the server on your iPhone, in Connect apps"},
        )


async def resolve_server_secrets(config: McpServerConfig) -> dict[str, str]:
    """Every secret the server refers to, looked up like an API key (environment, ``.env``, Keychain)."""
    names: list[str] = referenced_secrets(config)
    _refuse_unallowed(config, names)
    looked_up: list[str | None] = list(await asyncio.gather(*(asyncio.to_thread(resolve_secret, n) for n in names)))
    missing: list[JsonValue] = [name for name, value in zip(names, looked_up, strict=True) if value is None]
    if missing:
        raise ConfigError(
            "an MCP server refers to secrets that are not set",
            {
                "server": config.name,
                "missing": missing,
                "hint": f"export NAME=..., add it to {env_file_path()}, or run: dotx auth set NAME",
            },
        )
    return {name: value for name, value in zip(names, looked_up, strict=True) if value is not None}


def server_environment(
    config: McpServerConfig, login_env: Mapping[str, str], secrets: Mapping[str, str]
) -> dict[str, str]:
    """``PATH`` of the login shell, so ``npx``, ``uvx`` and friends are found, plus ``env`` with its secrets filled in.

    Nothing else of Dot's own environment reaches the server: the MCP client adds only a short list of harmless
    variables (``HOME``, ``USER``, ``SHELL``, ``TERM``, ``LOGNAME``).
    """
    configured: dict[str, str] = {key: expand_references(value, secrets) for key, value in config.env.items()}
    path: str | None = login_env.get("PATH")
    return configured if path is None else {"PATH": path, **configured}


def server_headers(config: McpServerConfig, secrets: Mapping[str, str]) -> dict[str, str]:
    """``headers`` with its secrets filled in, sent with every request to a server reached at a URL; GitHub's server
    in lockdown unless they name it (item 2113, :func:`dotagent.mcp.github.with_lockdown`)."""
    return with_lockdown(config, {key: expand_references(value, secrets) for key, value in config.headers.items()})
