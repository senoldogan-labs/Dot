"""What every smoke test shares: the ``opencode`` program Dot would start for Zen's free models (item 283) is one that
does not exist, so that no test starts the owner's OpenCode or reaches Zen by listing models, and so is the ``claude``
program a run on the owner's Claude plan starts (item 1013); the live tests of
OpenCode point it back at the real one. ``caffeinate`` (item 271) is one that does not exist too, so that no test
keeps the Mac awake (Tailscale's command line is one for every test, set in tests/conftest.py), and so is the
``open`` that Settings › Devices opens the App Store or Tailscale with (item 421); the tests of Settings › Devices point
them at stand-ins. The tests of the accounts signed in (items 422 and 424) keep their tokens in a keychain of their own
(``keychain_file``). A test that opens the Connectors page for its layout alone has macOS answer at once
(``mac_at_rest``): the page waits for ``GET /api/connections``, which asks macOS's permission service about each
application that runs, and that service takes seconds when the Mac is busy. The Swift compiler that builds the program
which writes a recording down (item 626) is one that does not exist too, so that no test builds Swift, opens Apple's
frameworks or asks the owner's developer tools whether this Mac can write down: every page a browser test opens asks
``GET /api/voice``, and answers that the Mac cannot. The tests of the microphone's recording point it at a stand-in.

The web server of Dot looks ten times a second whether it was asked to stop, and closes in steps as long; a test that
serves Dot waited a fifth to a third of a second for that, most of what many of them take. Here it looks every 10 ms
(:class:`_QuickTicks`). Each such test makes Dot's app anew, with its 391 routes and the schemas of its tools: what is
the same each time, how a value is checked and what a tool's arguments are, is made once for the run
(:func:`_kept_adapters`, :func:`_kept_schemas`), a sixth of what an ordinary test took. On a Mac each start also tries
the profiles of the sandbox by eight starts of ``sandbox-exec``, a quarter of such a test: the first start of a run
does, and every one of the sandbox's own tests (:func:`_sandbox_tried_at_first`).

``--part k/n`` keeps the files of one part of n (item 944), ``--part j,k/n`` those of two: the gate runs the smoke tests
on two runners at once, the files of the tests' folders dealt to the parts in turn by their sorted paths, so that a new
file joins a part by itself and a retry of the failed tests alone keeps each in its part."""

import asyncio
import fcntl
import functools
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import get_args

import fastapi._compat.v2
import pytest
import uvicorn.server
from pydantic import BaseModel, ConfigDict, TypeAdapter

from dotagent import runtime
from dotagent.connections import mac
from dotagent.connections.mac import AutomationState
from dotagent.core.errors import DesktopPermissionError
from dotagent.core.types import JsonObject
from dotagent.desktop import perms
from dotagent.policy.sandbox import Sandbox, check_sandbox
from dotagent.tools import base
from dotagent.tools.schema import tool_parameters_schema

from .linux_smoke import (
    MACOS_FILES,
    MACOS_IMPORTS,
    install_linux_smoke_stand_ins,
    macos_test_reason,
    needs_macos,
)

MISSING_OPENCODE: str = "/nonexistent/dot-tests/opencode"
MISSING_CLAUDE: str = "/nonexistent/dot-tests/claude"
MISSING_CAFFEINATE: str = "/nonexistent/dot-tests/caffeinate"
MISSING_OPEN: str = "/nonexistent/dot-tests/open"
MISSING_SWIFTC: str = "/nonexistent/dot-tests/swiftc"
# The keychain the accounts of the official sign-ins keep their tokens in (item 422): one that does not exist, which the
# Keychain refuses before ``security`` runs (item 628: ``security`` itself would use the login keychain in its place),
# so that no test reads or writes the owner's login keychain through them; the tests of the sign-ins make their own.
MISSING_KEYCHAIN: str = "/nonexistent/dot-tests/accounts.keychain-db"


class _QuickTicks(ModuleType):
    """The ``asyncio`` that uvicorn's server module sees: everything of the real one, with sleeps of 10 ms at most."""

    def __getattr__(self, name: str) -> object:
        return getattr(asyncio, name)

    @staticmethod
    async def sleep(delay: float) -> None:
        await asyncio.sleep(min(delay, 0.01))


def _kept_adapters() -> Callable[..., TypeAdapter[object]]:
    """The ``TypeAdapter`` FastAPI makes for each value of each route, kept for the next app under the type and the
    words of what it is held to. A function among those has its address in its words, so another one is not taken for
    it: what is kept keeps the function too, and its address stays its own."""
    kept: dict[tuple[object, str, str], TypeAdapter[object]] = {}

    def adapter(kind: object, *, config: ConfigDict | None = None) -> TypeAdapter[object]:
        held, *limits = get_args(kind)
        try:
            key: tuple[object, str, str] = (held, repr(limits), repr(config))
            if key not in kept:
                kept[key] = TypeAdapter(kind, config=config)
            return kept[key]
        except TypeError:  # a type that cannot be a key
            return TypeAdapter(kind, config=config)

    return adapter


def _kept_schemas() -> Callable[[type[BaseModel]], JsonObject]:
    """``tool_parameters_schema``, worked out once for each model and handed out as a copy of the caller's own."""

    @functools.cache
    def written(model: type[BaseModel]) -> str:
        return json.dumps(tool_parameters_schema(model))

    return lambda model: json.loads(written(model))


def _sandbox_tried_at_first() -> Callable[[Sandbox], Awaitable[None]]:
    """``check_sandbox`` for the four profiles of the run's first start and for the tests of the sandbox."""
    left: list[None] = [None] * 4

    async def tried(sandbox: Sandbox) -> None:
        if left or "sandbox" in os.environ.get("PYTEST_CURRENT_TEST", ""):
            del left[-1:]
            await check_sandbox(sandbox)

    return tried


uvicorn.server.asyncio = _QuickTicks("asyncio")
runtime.check_sandbox = _sandbox_tried_at_first()
fastapi._compat.v2.TypeAdapter = _kept_adapters()
base.tool_parameters_schema = _kept_schemas()


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--part", action="store", default=None, help="k/n, or j,k/n: run only the files of these parts of n (item 944)"
    )
    parser.addoption("--linux-smoke", action="store_true", help="run the Linux PR subset of the offline smoke tests")
    parser.addoption(
        "--macos-smoke-only",
        action="store_true",
        help="run only the offline smoke tests the Linux PR subset leaves out (the tsv's and the MACOS_IMPORTS files')",
    )


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    """A file this run keeps no test of is not imported: on a Mac of GitHub's the import of some 330 such files was two
    thirds of the gate's smoke steps (item 4239)."""
    if collection_path.parent != Path(__file__).parent or not collection_path.match("test_*.py"):
        return None
    if config.getoption("--linux-smoke") and collection_path.name in MACOS_IMPORTS:
        return True
    if config.getoption("--macos-smoke-only") and collection_path.name not in MACOS_FILES:
        return True
    dealt: frozenset[str] | None = _files_dealt(config, frozenset({collection_path.parent}))
    return True if dealt is not None and collection_path.relative_to(config.rootpath).as_posix() not in dealt else None


@pytest.fixture(scope="session", autouse=True)
def _linux_smoke_services(pytestconfig: pytest.Config) -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patch:
        if pytestconfig.getoption("--linux-smoke"):
            install_linux_smoke_stand_ins(patch)
        yield


@pytest.fixture(scope="session", autouse=True)
def _no_banners() -> Iterator[None]:
    """A run that asks something shows a banner on the Mac's screen: no test puts one before the owner (item 4239). A
    test of what is shown gives its daemon a notifier of its own."""

    async def unseen(_title: str, _message: str) -> None:
        return

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(runtime, "show_notification", unseen)
        yield


def files_of_part(files: list[str], part: int, parts: int) -> set[str]:
    """The files part ``part`` (from 1) of ``parts`` runs: every ``parts``-th of the sorted paths, from its own."""
    if not 1 <= part <= parts:
        raise ValueError(f"part {part} is not one of 1 to {parts}")
    return set(sorted(set(files))[part - 1 :: parts])


@functools.cache
def _files_dealt(config: pytest.Config, folders: frozenset[Path]) -> frozenset[str] | None:
    """The files of the parts ``--part`` names, as node ids name them; None without it. The parts are dealt from every
    test file (pytest's ``python_files``) in the folders the tests come from rather than from what was collected, so
    that a run of the failed tests alone (``--last-failed``, the gate's retry) keeps each file in the part it ran in.
    Dealt from the collected files, a retry of one file of part 2 dealt it to part 1, and the retry ran no test and
    failed (exit 5)."""
    said: str | None = config.getoption("--part")
    if said is None:
        return None
    chosen, _, parts = said.partition("/")
    beside: list[str] = [
        path.relative_to(config.rootpath).as_posix()
        for folder in folders
        for pattern in config.getini("python_files")
        for path in folder.glob(pattern)
    ]
    return frozenset(file for part in chosen.split(",") for file in files_of_part(beside, int(part), int(parts)))


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--macos-smoke-only"):
        if config.getoption("--linux-smoke"):
            raise pytest.UsageError("--macos-smoke-only and --linux-smoke are the two halves: give one")
        macos: list[pytest.Item] = [item for item in items if needs_macos(item.nodeid)]
        left: list[pytest.Item] = [item for item in items if not needs_macos(item.nodeid)]
        config.hook.pytest_deselected(items=left)
        items[:] = macos
    if config.getoption("--linux-smoke"):
        for item in items:
            if reason := macos_test_reason(item.nodeid):
                item.add_marker(pytest.mark.skip(reason=reason))
    # A file named on the command line is collected whatever part it is of.
    kept_files: frozenset[str] | None = _files_dealt(config, frozenset(item.path.parent for item in items))
    if kept_files is None:
        return
    kept: list[pytest.Item] = [item for item in items if item.nodeid.split("::")[0] in kept_files]
    dropped: list[pytest.Item] = [item for item in items if item.nodeid.split("::")[0] not in kept_files]
    config.hook.pytest_deselected(items=dropped)
    items[:] = kept


@pytest.fixture(autouse=True)
def _no_screen_capture(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Screen tab of a run's panel watches the Mac's screen as it comes into sight (item 1322): no test captures the
    owner's screen, or has macOS ask for its permission. Where the frameworks are not there (Linux) the route answers
    an error by itself."""
    try:
        from dotagent.desktop import live
    except ImportError:
        return

    def refuse(self: object) -> None:
        raise DesktopPermissionError("tests do not capture the screen", {})

    monkeypatch.setattr(live.LiveScreen, "check_allowed", refuse)


def pytest_configure(config: pytest.Config) -> None:
    if config.getoption("--linux-smoke") and sys.platform != "linux":
        raise pytest.UsageError("--linux-smoke is only for the Linux runner")
    part: str | None = config.getoption("--part")
    if part is not None and not re.fullmatch(r"[0-9]+(?:,[0-9]+)*/[0-9]+", part):
        raise pytest.UsageError(f"--part takes k/n, as 1/2, or j,k/n, as 1,3/3, not {part!r}")
    os.environ["DOT_OPENCODE"] = MISSING_OPENCODE
    os.environ["DOT_CLAUDE"] = MISSING_CLAUDE
    os.environ["DOT_CAFFEINATE"] = MISSING_CAFFEINATE
    os.environ["DOT_OPEN"] = MISSING_OPEN
    os.environ["DOT_SWIFTC"] = MISSING_SWIFTC
    os.environ["DOT_KEYCHAIN"] = MISSING_KEYCHAIN
    # No daemon of a test fetches the public price list (item 1856): a test reaches nothing outside this Mac.
    os.environ["DOT_PRICES_URL"] = ""
    # Nor the memory's model, 574 MB (item 4420).
    os.environ["DOT_MEMORY_MODEL_URL"] = ""


KEYCHAIN_PASSWORD: str = "dot-test"
_SECURITY: str = "/usr/bin/security"
# Held while a test's keychain is made or removed, so that the workers put the owner's search list back one at a time.
_KEYCHAINS_LOCK: Path = Path(tempfile.gettempdir()) / "dot-tests-keychains.lock"


def _search_list() -> list[str]:
    said: str = subprocess.run(
        [_SECURITY, "list-keychains", "-d", "user"], check=True, capture_output=True, text=True
    ).stdout
    return [line.strip().strip('"') for line in said.splitlines() if line.strip()]


def _keeping_search_list(arguments: list[str]) -> None:
    """Run ``security`` with ``arguments`` and put the owner's search list back as it was, should they change it
    (``security``'s manual says making a keychain adds it to the list)."""
    with _KEYCHAINS_LOCK.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            before: list[str] = _search_list()
            subprocess.run([_SECURITY, *arguments], check=True, capture_output=True)
            if _search_list() != before:
                subprocess.run(
                    [_SECURITY, "list-keychains", "-d", "user", "-s", *before], check=True, capture_output=True
                )
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


@pytest.fixture
def keychain_file(tmp_path: Path) -> Iterator[str]:
    """A keychain file of the test's own, unlocked, removed at the end; the owner's search list is left as it was."""
    file: str = str(tmp_path / "test.keychain-db")
    _keeping_search_list(["create-keychain", "-p", KEYCHAIN_PASSWORD, file])
    subprocess.run([_SECURITY, "unlock-keychain", "-p", KEYCHAIN_PASSWORD, file], check=True, capture_output=True)
    try:
        yield file
    finally:
        _keeping_search_list(["delete-keychain", file])


def _not_running(bundle_id: str) -> AutomationState:
    return "not_open"


def _installed(bundle_id: str) -> Path:
    return Path("/Applications") / f"{bundle_id}.app"


def _dot_app() -> Path:
    return Path("/Users/someone/Library/Application Support/Dot/Dot.app")


@pytest.fixture
def mac_at_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    """macOS as a Mac at rest answers the Connectors page: every application installed and none running, Dot.app the
    program responsible. The page reads these once and at once, whatever else the Mac is doing."""
    monkeypatch.setattr(mac, "automation_state", _not_running)
    monkeypatch.setattr(mac, "installed_app", _installed)
    monkeypatch.setattr(perms, "responsible_program", _dot_app)
