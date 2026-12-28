"""Item 4184: importing the store, and asking ``dotx`` for help, pull in no provider, MCP, browser or web library.

Each check runs in a fresh interpreter and names the chain that pulled a heavy module in, so a new import edge
that reintroduces one says where it came from.
"""

import subprocess
import sys
from typing import get_args

from dotagent import cli
from dotagent.llm.types import KNOWN_PROVIDERS, Effort
from dotagent.policy.types import ApprovalMode
from dotagent.store.models import DEFAULT_PROOF_TIMEOUT_S, MAX_PROOF_CHECKS, MemoryOrder

_HEAVY: tuple[str, ...] = ("mcp", "httpx", "uvicorn", "starlette", "playwright", "fastapi", "anthropic", "openai")

_PROBE: str = """
import sys

target = sys.argv[1]
heavy = sys.argv[2].split(",")
parents = {}
real_import = __builtins__["__import__"] if isinstance(__builtins__, dict) else __builtins__.__import__


def tracing(name, globals=None, locals=None, fromlist=(), level=0):
    before = set(sys.modules)
    module = real_import(name, globals, locals, fromlist, level)
    importer = (globals or {}).get("__name__", "?")
    for loaded in set(sys.modules) - before:
        parents.setdefault(loaded, importer)
    return module


if isinstance(__builtins__, dict):
    __builtins__["__import__"] = tracing
else:
    __builtins__.__import__ = tracing
__import__(target)
for name in heavy:
    if name in sys.modules:
        chain = [name]
        seen = {name}
        while chain[-1] in parents and parents[chain[-1]] not in seen:
            chain.append(parents[chain[-1]])
            seen.add(chain[-1])
        print(" <- ".join(chain))
"""


def _heavy_chains(target: str, heavy: tuple[str, ...]) -> list[str]:
    run = subprocess.run(
        [sys.executable, "-c", _PROBE, target, ",".join(heavy)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    return [line for line in run.stdout.splitlines() if line.strip()]


def test_importing_the_store_pulls_in_no_provider_mcp_browser_or_web_library() -> None:
    assert _heavy_chains("dotagent.store.db", _HEAVY) == []


def test_importing_the_cli_parser_pulls_in_no_provider_mcp_browser_or_web_library() -> None:
    assert _heavy_chains("dotagent.cli", _HEAVY) == []


def test_a_look_of_the_watchdog_loads_none_of_the_daemon() -> None:
    daemon: tuple[str, ...] = (
        *(name for name in _HEAVY if name != "httpx"),
        "dotagent.runtime",
        "dotagent.server.guard",
    )
    assert _heavy_chains("dotagent.watchdog", daemon) == []


def test_the_parsers_written_out_choices_are_their_sources() -> None:
    assert list(get_args(Effort)) == cli._EFFORTS
    assert list(get_args(ApprovalMode)) == cli._APPROVAL_MODES
    assert list(get_args(MemoryOrder.__value__)) == cli._MEMORY_ORDERS
    assert cli._KNOWN_PROVIDERS == KNOWN_PROVIDERS
    assert cli._MAX_PROOF_CHECKS == MAX_PROOF_CHECKS
    assert cli._DEFAULT_PROOF_TIMEOUT_S == DEFAULT_PROOF_TIMEOUT_S
