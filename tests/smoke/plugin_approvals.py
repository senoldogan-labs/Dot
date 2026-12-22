"""The owner's yes to every plugin server of a home, stood in for in tests whose subject is something else (item 3735):
a plugin's server starts only once it is approved."""

from pathlib import Path

from dotagent.config import load_config
from dotagent.core.paths import plugin_approvals_path
from dotagent.plugins.approval import keep_approval
from dotagent.plugins.catalog import load_plugins


def approve_waiting_servers(home: Path) -> None:
    """Approve every server that waits in the plugins of ``home``; ``DOT_HOME`` must name it already."""
    for definition in load_plugins(load_config(home / "config.toml").plugins, ()).waiting():
        keep_approval(plugin_approvals_path(), definition)
