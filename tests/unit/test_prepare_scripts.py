"""The gate's install runs no package scripts: it installs no npm package at all (item 3853)."""

from pathlib import Path

_ACTION: Path = Path(__file__).resolve().parents[2] / ".github" / "actions" / "prepare" / "action.yml"


def test_the_install_runs_no_npm_command_so_no_package_script_runs_on_the_runner() -> None:
    """The interface tooling (Biome, tsc) left with the web interface: a postinstall in a pull request's package.json
    must not run on the runner, and none can, since nothing installs from one."""
    text: str = _ACTION.read_text(encoding="utf-8")
    assert "npm " not in text
    assert "setup-node" not in text
