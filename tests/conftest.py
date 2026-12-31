"""What every test shares: the keys of the owner stay out of an offline test (item 558).

A test calls no model and reaches nothing outside this Mac, except those marked ``hosted``, ``internet`` and ``live``.
The keys of the providers are found in the environment, in the ``.env`` file of the home and in the owner's login
Keychain (:func:`dotagent.secrets.resolve_secret`), and the home of a test is a throwaway folder while the first two of
those, and the Keychain, are the owner's: a test that listed the models of every provider, or asked the doctor, sent
the owner's real keys to OpenAI, OpenRouter and OpenCode Go, and one that asked what a key was found to be failed on
the owner's Mac alone. So, in a run where no test needs a key, the owner's values of the variables of the keys are out
of the environment and the Keychain is never asked, from the start (the fixtures of a module build a runtime that looks
for them); in a run that holds tests which do, each of the others goes without them while it runs. The tests that do
need them are marked, and find them as they run (``tests/smoke/test_hosted_services.py``).

Only the owner's values go: a test that sets a key of its own under the name of a provider's (a stand-in of the
provider, a key that is no key) keeps it. A child process that a test starts has the environment of this one, and asks
the Keychain for a key it needs by its own: a test that starts one gives it a key variable no source has, or a key of
its own.

A socket of an unmarked test's process connects to this Mac alone (item 2593), as :func:`_stays_on_this_mac` says.

The MCP server that comes with Dot is out of every test that did not ask for it (item 583), as
:func:`_no_builtin_servers` says. The folder Dot copies the pictures it sends into, ``~/Pictures/Dot``, is the owner's:
no test reaches it (item 617), as :func:`_owners_pictures_stay_theirs` says. Whether a model's server can be connected
to (item 769) is checked on this Mac alone: a server elsewhere counts as one that can be, as
:func:`_connection_checks_stay_on_this_mac` says.

A run of a test says no first words (item 2018) unless the test is marked ``first_words``, and has no live-line words
(item 2555) unless it is marked ``work_words``, as :func:`_no_first_words` and :func:`_no_work_words` say: they would
ask a model.

The owner's own Dot is out of every test too (item 1315): ``DOT_HOME``, ``DOT_LOG_DIR`` and ``DOT_CHROME_DIR`` are
folders of the run's own unless they are set to one already, and a test that reaches ``~/Library/Application
Support/Dot`` or ``~/Library/Logs/Dot`` fails, as :func:`_owners_dot_stays_theirs` and
:func:`_a_test_stays_out_of_the_owners_dot` say. A run that holds ``live``, ``hosted``, ``internet`` or ``desktop``
tests is the owner's own run on their Mac and keeps what it was given.

No test reaches the owner's Tailscale (item 2975): ``DOT_TAILSCALE`` names a program that does not exist
(:data:`MISSING_TAILSCALE`, set by :func:`pytest_configure`), so a test that builds the app and presses Set up of
Settings › Devices finds no Tailscale instead of the one in /Applications, which once pointed the owner's tailnet at a
test's port. A test that needs one names a stand-in of its own.

No test starts the owner's Chrome (item 2774): while any process of the Google Chrome app runs, macOS takes the app for
running, and a click on its Dock icon shows nothing. The configuration a test loads names Playwright's bundled
Chromium (``[browser] channel = "chromium"``, :func:`_keep_the_owners_chrome_out`), and a launch of a real Chrome
channel or of the program in /Applications fails the test that made it.

A test that tests/quarantine.toml lists still runs, but its failure does not fail the run (tests/quarantine_plugin.py,
the owner's decision of 2026-12-06): :func:`pytest_configure` registers the plugin with the list."""

import contextlib
import errno
import functools
import http.server
import importlib.util
import ipaddress
import os
import pwd
import shutil
import socket
import socketserver
import sqlite3
import sys
import tempfile
from collections.abc import Awaitable, Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

import pytest
import structlog
from pydantic import JsonValue

from dotagent import config as config_module
from dotagent import secrets
from dotagent.channels.pictures import Pictures
from dotagent.channels.staging import STAGED_KEPT_S, Staging
from dotagent.config import load_default_config, providers_by_key
from dotagent.core.errors import ProviderAuthError
from dotagent.core.paths import dot_home, log_dir, plugins_dir
from dotagent.core.types import JsonObject
from dotagent.llm import antigravity, reach
from dotagent.llm.antigravity import Credentials
from dotagent.mcp import builtin

# The marks of the tests that send requests with the owner's keys or reach the world.
_NEEDS_KEYS: tuple[str, ...] = ("hosted", "internet", "live")
# The hosts on this Mac, whose connection a test may check (item 769).
_THIS_MAC: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1"})
# The Tailscale command line of every test unless it names a stand-in of its own (item 2975): one that does not exist.
MISSING_TAILSCALE: str = "/nonexistent/dot-tests/tailscale"
# A little web server of a test looks every half second whether it was asked to stop, and the test that stops it waits
# for that look: every 20 ms is soon enough (item 4239).
socketserver.BaseServer.serve_forever.__defaults__ = (0.02,)
# An error that is logged is printed plainly: drawn with the locals of every frame, as the library does by itself, each
# one took up to a second or two (item 4239). Dot sets up its own logs, and a test that reads a line captures it.
structlog.configure(
    processors=[
        *structlog.get_config()["processors"][:-1],
        structlog.dev.ConsoleRenderer(colors=False, exception_formatter=structlog.dev.plain_traceback),
    ]
)
# The name the package of the web-research server is found under, read before any fixture changes it (item 583).
_REAL_WEB_RESEARCH_PACKAGE: str = builtin.WEB_RESEARCH_PACKAGE


def _key_variables() -> tuple[str, ...]:
    """The variables the providers' keys are looked for in, as the defaults name them."""
    config = load_default_config()
    providers = config.providers
    return (
        *providers_by_key(config, config.providers.custom),
        providers.openai.organization_env,
        providers.openai.project_env,
    )


# The marks of the tests that run on the owner's own Mac, with their own Dot (item 1315).
_THEIR_OWN_DOT: tuple[str, ...] = ("live", "hosted", "internet", "desktop")
# The variables that name where Dot keeps its files, and where each one's folder stands when it is not set.
_HOME_VARIABLES: tuple[str, ...] = ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR")


def _owners_home() -> Path:
    """The owner's home folder, from the account database: ``HOME`` is what a test may point elsewhere."""
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


# Where the owner's own Dot keeps its files and logs (read once, as the run began).
_REAL_PLACES: tuple[Path, ...] = tuple(
    Path(os.path.realpath(_owners_home() / part))
    for part in ("Library/Application Support/Dot", "Library/Logs/Dot", "Library/Application Support/Google/Chrome")
)


def _in_the_owners_dot(path: Path) -> bool:
    where: Path = Path(os.path.realpath(path))
    return any(where.is_relative_to(real) for real in _REAL_PLACES)


def _reaching_the_owners_dot() -> list[str]:
    """What Dot would use now that is the owner's own: its home, its logs and its plugins folder."""
    found: dict[str, Path] = {"dot_home()": dot_home(), "log_dir()": log_dir(), "plugins_dir()": plugins_dir()}
    return [f"{name} is {where}" for name, where in found.items() if _in_the_owners_dot(where)]


# What the owner has in those variables, as the run began (read as this file is, before any fixture).
_OWNERS: dict[str, str] = {name: os.environ[name] for name in _key_variables() if name in os.environ}


def _needs_keys(item: pytest.Item) -> bool:
    return any(item.get_closest_marker(name) is not None for name in _NEEDS_KEYS)


# The real read of the Antigravity login, taken before any fixture stands in for it.
_READ_ANTIGRAVITY_LOGIN: Callable[[str], Credentials] = antigravity.read_credentials


def _no_owners_antigravity_login(pattern: str) -> Credentials:
    """The Antigravity login a client keeps under the owner's home is a key too (item 1751): a test that listed the
    models of every provider sent its refresh token to Google and offered the account's models. A login of a test's
    own, in a pytest folder, is read as it is."""
    if Path(os.path.expanduser(pattern)).is_relative_to(_owners_home()):
        raise ProviderAuthError("no Antigravity login was found on this Mac", 0, {"path": pattern})
    return _READ_ANTIGRAVITY_LOGIN(pattern)


@contextmanager
def _without_the_owners_keys() -> Iterator[None]:
    """The owner's keys are not in the environment, the Keychain is not asked and the owner's Antigravity login is not
    read, until the block ends."""
    with pytest.MonkeyPatch.context() as patch:
        for name, value in _OWNERS.items():
            if os.environ.get(name) == value:
                patch.delenv(name)
        patch.setattr(secrets, "_from_keychain", lambda name: None)
        patch.setattr(antigravity, "read_credentials", _no_owners_antigravity_login)
        yield


@pytest.fixture(scope="session", autouse=True)
def _offline_run(request: pytest.FixtureRequest) -> Iterator[bool]:
    """Whether no test of the run needs the owner's keys: then they are out of reach for the whole run."""
    offline: bool = not any(_needs_keys(item) for item in request.session.items)
    if offline:
        with _without_the_owners_keys():
            yield True
    else:
        yield False


@pytest.fixture(autouse=True)
def _offline_test(request: pytest.FixtureRequest, _offline_run: bool) -> Iterator[None]:
    """In a run that holds tests which need the keys, every other test goes without them while it runs."""
    if _offline_run or _needs_keys(request.node):
        yield
        return
    with _without_the_owners_keys():
        yield


def _bind_without_a_name_lookup(self: http.server.HTTPServer) -> None:
    """``HTTPServer.server_bind`` as the standard library has it, without ``socket.getfqdn`` of the address: a stand-in
    page is served on 127.0.0.1 and its name is never asked for, and on GitHub's macOS runners that reverse lookup took
    35 seconds, once in each process that served one (a stand-in's setup in nine smoke and browser files)."""
    socketserver.TCPServer.server_bind(self)
    host, port = self.server_address[:2]
    self.server_name = str(host)
    self.server_port = int(port)


class ReachedOffThisMac(OSError):
    """A test that is not marked ``live``, ``internet`` or ``hosted`` connected to an address off this Mac."""


# What a socket is connected to: a host and a port (and IPv6's flow and scope), or a path for a Unix socket.
type _Address = tuple[str | int, ...] | str | bytes


def _on_this_mac(family: int, address: _Address) -> bool:
    """Whether a connection to `address` stays on this Mac: a Unix socket, ``localhost``, a loopback address, or the
    unspecified one (which the kernel takes as this machine). A name other than ``localhost`` is off it: connecting
    would look it up and reach whatever it names."""
    if family not in (socket.AF_INET, socket.AF_INET6) or not isinstance(address, tuple):
        return True
    host = str(address[0])
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback or ip.is_unspecified


@pytest.fixture(autouse=True)
def _stays_on_this_mac(request: pytest.FixtureRequest) -> Iterator[None]:
    """A test connects to this Mac alone, unless it is marked ``live``, ``internet`` or ``hosted``: a socket of this
    process that connects anywhere else gets :class:`ReachedOffThisMac` (an ``OSError``, as an offline Mac would give),
    and the test fails as it ends, whatever the code did with the error. A child process a test starts is not
    watched."""
    if _needs_keys(request.node):
        yield
        return
    reached: list[str] = []
    connect = socket.socket.connect
    connect_ex = socket.socket.connect_ex

    def guarded_connect(self: socket.socket, address: _Address) -> None:
        if not _on_this_mac(self.family, address):
            reached.append(repr(address))
            raise ReachedOffThisMac(errno.ENETUNREACH, f"a test reached {address!r}, off this Mac")
        connect(self, address)

    def guarded_connect_ex(self: socket.socket, address: _Address) -> int:
        if not _on_this_mac(self.family, address):
            reached.append(repr(address))
            return errno.ENETUNREACH
        return connect_ex(self, address)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket.socket, "connect", guarded_connect)
        patch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
        yield
    if reached:
        pytest.fail(f"the test reached off this Mac without a live, internet or hosted mark: {reached}", pytrace=False)


@pytest.fixture(scope="session", autouse=True)
def _stand_in_servers_ask_no_name() -> Iterator[None]:
    """The stand-in pages the tests serve (``http.server``) bind without looking their address's name up."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(http.server.HTTPServer, "server_bind", _bind_without_a_name_lookup)
        yield


@pytest.fixture(scope="session", autouse=True)
def _connection_checks_stay_on_this_mac() -> Iterator[None]:
    """A model's call that broke has its server's connection checked (item 769, :mod:`dotagent.llm.reach`): a test
    whose stand-in transport fails a call to ``api.example.com`` would look the name up and connect to it. A server on
    this Mac is checked as it is; any other is taken to be there, as before the check was made."""
    checking = reach.reaches

    async def here_only(url: str, timeout_s: float = reach.REACH_TIMEOUT_S) -> bool:
        return await checking(url, timeout_s) if urlsplit(url).hostname in _THIS_MAC else True

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(reach, "reaches", here_only)
        yield


def _start_as_copy(first: Path, database: Path) -> bool:
    """Whether ``database`` is a new one, which starts as a copy of ``first`` once that is there."""
    if database.exists():
        return False
    if first.exists():
        database.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(first, database)
    return True


def _keep_first(database: Path, first: Path) -> None:
    """A whole copy of the new ``database``, which is open, at ``first``, unless that is there."""
    if first.exists():
        return
    part: Path = first.with_suffix(".part")
    with contextlib.closing(sqlite3.connect(database)) as source, contextlib.closing(sqlite3.connect(part)) as target:
        source.backup(target)
    part.rename(first)


@pytest.fixture(scope="session", autouse=True)
def _new_databases_are_copies(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Callable[..., Any] | None]:
    """The first new database of a run is made as Dot makes one, table by table, and each later one starts as a copy of
    it (item 4177): it holds no id and no time, and making it took 0.2 s of nearly every test with a store, where a copy
    opens in 0.03 s. Dot opens the copy as any database that is there: it looks at the version and at each table. A test
    of how a new database is made asks for one that Dot makes (:func:`databases_made_by_dot`)."""
    # A run that never loaded the store has none to make, and is not kept waiting for its import.
    module: ModuleType | None = sys.modules.get("dotagent.store.db")
    if module is None:
        yield None
        return
    made: Callable[..., Awaitable[Any]] = module.Store.open.__func__
    first: Path = tmp_path_factory.mktemp("new_database") / "dot.sqlite3"

    async def opened(cls: type, path: Path, image_dir: Path) -> Any:
        new: bool = _start_as_copy(first, path)
        store: Any = await made(cls, path, image_dir)
        if new:
            _keep_first(path, first)
        return store

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(module.Store, "open", classmethod(opened))
        yield made


@pytest.fixture
def databases_made_by_dot(
    monkeypatch: pytest.MonkeyPatch, _new_databases_are_copies: Callable[..., Any] | None
) -> None:
    """Every new database of this test is made by Dot, table by table, whatever other tests of the run made."""
    if _new_databases_are_copies is not None:
        module: ModuleType = sys.modules["dotagent.store.db"]
        monkeypatch.setattr(module.Store, "open", classmethod(_new_databases_are_copies))


@pytest.fixture(scope="session", autouse=True)
def _the_owners_folders_are_not_searched() -> Iterator[None]:
    """A runtime searches the folders its sandbox seals for a file with a second name (item 3466). Nearly all of them
    are the owner's own, 43,000 files on their Mac, and the search took two thirds of the processor's time of each start
    (item 4180). A test's runtime searches those in the temporary folder alone, where the test's own are; the search
    itself is tested in ``tests/unit/test_sandbox_profile.py``."""
    module: ModuleType | None = sys.modules.get("dotagent.runtime")
    if module is None:
        yield
        return
    search: Callable[[Sequence[Path]], None] = module.refuse_hard_linked
    temporary: Path = Path(tempfile.gettempdir()).resolve()

    def search_the_tests_own(paths: Sequence[Path]) -> None:
        search([path for path in paths if path.is_relative_to(temporary)])

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(module, "refuse_hard_linked", search_the_tests_own)
        yield


@pytest.fixture(scope="session", autouse=True)
def _no_builtin_servers() -> Iterator[None]:
    """The web-research server that comes with Dot (item 583) is not started by a test that did not ask for it: the
    package is installed where the tests run, so every runtime a test builds, and the suite builds hundreds, would
    start a Python process of its own, and its tools would be among those a test counts. Its package is looked for
    under a name nothing has, for the whole run; a test of the server asks for the real name back
    (:func:`web_research_comes`). Only this process is told: a ``dotx`` or a daemon a test starts finds the package, so
    its config says ``[builtin_mcp] web_research = false`` where it counts servers."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(builtin, "WEB_RESEARCH_PACKAGE", "dot_tests_have_no_web_research_package")
        yield


@pytest.fixture(scope="session", autouse=True)
def _owners_pictures_stay_theirs(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """The folder Dot copies the pictures it sends into (``~/Pictures/Dot``, item 617) is the owner's, not Dot's, and a
    channel that loads lists it and removes the old copies in it. No test reaches it, in two ways:

    - ``DOT_STAGING_DIR`` is a folder of the run's own for the whole run, so a ``Channels`` that was given none, and a
      daemon a test starts as a child process, use it (as ``DOT_CHROME_DIR`` keeps the owner's Chrome out of a test);
    - a ``Staging`` built in a test must stand in a pytest folder: one that does not (under the real home, or the
      default of a ``Channels`` given the owner's home) fails the test before the folder is touched, as
      :func:`channel_stand_ins.stop_file` refuses a home that is not a test's own."""
    inside: Path = Path(os.path.realpath(tmp_path_factory.getbasetemp()))
    built = Staging.__init__

    def refusing(self: Staging, root: Path, pictures: Pictures, kept_s: float = STAGED_KEPT_S) -> None:
        where: Path = Path(os.path.realpath(root))
        assert where.is_relative_to(inside), f"a test's staging folder is in a pytest folder, not {where} (the owner's)"
        built(self, root, pictures, kept_s)

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DOT_STAGING_DIR", str(tmp_path_factory.mktemp("staging") / "Dot"))
        patch.setattr(Staging, "__init__", refusing)
        yield


@pytest.fixture
def web_research_comes(monkeypatch: pytest.MonkeyPatch) -> None:
    """For a test of the server that comes with Dot: its package is found where it is installed, as it is for Dot."""
    monkeypatch.setattr(builtin, "WEB_RESEARCH_PACKAGE", _REAL_WEB_RESEARCH_PACKAGE)


@pytest.fixture(scope="session", autouse=True)
def _owners_dot_stays_theirs(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[bool]:
    """Dot's home, its logs and the owner's Chrome are folders of the run's own (item 1315), so a test that asks
    :func:`dotagent.core.paths.dot_home`, ``log_dir`` or ``plugins_dir`` without making a home of its own reads and
    writes nothing of the owner's (two tests had read their plugins and the daemon's log). A variable the run was
    given stays as it is, unless it names the owner's own folder; a run that holds a test of the owner's own Mac
    (``live``, ``hosted``, ``internet``, ``desktop``) is left as it is. A child process a test starts has the same
    environment. Yields whether the guard is on, for :func:`_a_test_stays_out_of_the_owners_dot`."""
    if any(item.get_closest_marker(name) is not None for item in request.session.items for name in _THEIR_OWN_DOT):
        yield False
        return
    with pytest.MonkeyPatch.context() as patch:
        for variable in _HOME_VARIABLES:
            given: str = os.environ.get(variable, "")
            if given == "" or _in_the_owners_dot(Path(given).expanduser()):
                patch.setenv(variable, str(tmp_path_factory.mktemp(variable.lower())))
        # A home that is not the owner's keeps its copy of Chrome in the user's caches (item 4447): a test's goes there
        # neither.
        patch.setenv("DOT_BROWSER_APP_DIR", str(tmp_path_factory.mktemp("browser-app")))
        yield True


@pytest.fixture(autouse=True)
def _no_first_words(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Dot's first words in a chat (item 2018) ask the main model as a run of the owner's chat starts. A test's scripted
    model would answer that call with a reply meant for its run, and a test on the defaults would send it to the fast
    model they name: so a run starts with no first words in every test but those marked ``first_words``."""
    if request.node.get_closest_marker("first_words") is None:
        monkeypatch.setattr("dotagent.agent.manager.tells_first_words", _never_first_words)


@pytest.fixture(autouse=True)
def _no_listening(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """What a message tells of the owner is asked of the main model beside its run (item 4367), which would take a reply
    a test scripted for the run: nothing listens in a test but those marked ``listens``."""
    if request.node.get_closest_marker("listens") is None:
        monkeypatch.setattr("dotagent.agent.manager.notices", _never_listens)


def _never_listens(runtime: object, source: str) -> bool:
    return False


def _never_first_words(source: str, parent_run_id: str | None, on: bool) -> bool:
    return False


@pytest.fixture(autouse=True)
def _no_work_words(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """The live line's words (item 2555) ask the main model as a run of the owner's chat changes its step, which a
    test's scripted model would answer with a reply meant for its run: so a run has none in every test but those marked
    ``work_words``."""
    if request.node.get_closest_marker("work_words") is None:
        monkeypatch.setattr("dotagent.agent.manager.tells_work_words", _never_work_words)


def _never_work_words(source: str, parent_run_id: str | None, on: bool) -> bool:
    return False


@pytest.fixture(autouse=True)
def _no_chat_title(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """A new chat's title (item 2261) asks the main model as its first run starts, which a test's scripted model would
    answer with a reply meant for its run: so no chat is titled by a model in every test but those marked
    ``chat_title``."""
    if request.node.get_closest_marker("chat_title") is None:
        monkeypatch.setattr("dotagent.agent.manager.titles_chat", _never_chat_title)


def _never_chat_title(source: str, parent_run_id: str | None, title: str, first_title: str) -> bool:
    return False


@pytest.fixture(autouse=True)
def _a_test_stays_out_of_the_owners_dot(_owners_dot_stays_theirs: bool) -> Iterator[None]:
    """The test starts with Dot's home, logs and plugins in a folder that is not the owner's (item 1315)."""
    if _owners_dot_stays_theirs:
        assert not (reached := _reaching_the_owners_dot()), f"a test stays out of the owner's own Dot: {reached}"
    yield


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Iterator[None]:
    """The same check as the fixture's, made around the test's own body, where its fixtures and its monkeypatches
    have already set the environment (item 1315)."""
    guarded: bool = bool(item.funcargs.get("_owners_dot_stays_theirs")) if hasattr(item, "funcargs") else False
    if guarded:
        before: list[str] = _reaching_the_owners_dot()
        if before:
            pytest.fail(f"the test begins in the owner's own Dot: {before}", pytrace=False)
    result = yield
    if guarded:
        after: list[str] = _reaching_the_owners_dot()
        if after:
            pytest.fail(f"the test left Dot's folders on the owner's own: {after}", pytrace=False)
    return result


def _plugin_beside(name: str) -> ModuleType:
    """tests/<name>.py, loaded by its path (tests/ is no package)."""
    path: Path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{path} cannot be loaded")
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The channel a test's configuration names for the browser: Playwright's bundled Chromium, which is no app of the
# owner's. Playwright itself is given none (its default is the bundled Chromium, the headless shell when headless).
TEST_BROWSER_CHANNEL: str = "chromium"


def _keep_the_owners_chrome_out() -> None:
    """For the whole run (item 2774): the packaged defaults a test loads name the bundled Chromium instead of the
    owner's Chrome, and Playwright refuses to launch a Chrome app of the owner's (a ``chrome``, ``chrome-beta`` or
    ``chrome-canary`` channel, or a program inside /Applications) with an error that names the test's mistake. A launch
    on the channel the defaults name is made on Playwright's bundled Chromium."""
    from playwright._impl._browser_type import BrowserType

    from dotagent.browser.channels import is_real_chrome

    loading = config_module.load_defaults

    def bundled_defaults() -> JsonObject:
        defaults: JsonObject = loading()
        browser: JsonValue = defaults["browser"]
        assert isinstance(browser, dict)
        return {**defaults, "browser": {**browser, "channel": TEST_BROWSER_CHANNEL}}

    config_module.load_defaults = bundled_defaults

    def guarded(launch: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        @functools.wraps(launch)
        async def launching(self: BrowserType, *args: Any, **kwargs: Any) -> Any:
            channel: str | None = kwargs.get("channel")
            program: str = str(kwargs.get("executable_path") or "")
            if (channel is not None and is_real_chrome(channel)) or program.startswith("/Applications/Google Chrome"):
                raise AssertionError(
                    f"a test launched the owner's Chrome ({channel or program}): it takes macOS's Google Chrome for "
                    "running, so a click on its Dock icon shows nothing. Launch Playwright's bundled Chromium: "
                    "leave the channel out, or use the one the test's configuration names"
                )
            return await launch(self, *args, **kwargs)

        return launching

    BrowserType.launch = guarded(BrowserType.launch)  # type: ignore[method-assign,assignment]
    BrowserType.launch_persistent_context = guarded(BrowserType.launch_persistent_context)  # type: ignore[method-assign,assignment]


def pytest_configure(config: pytest.Config) -> None:
    """The owner's Chrome stays out of the run (:func:`_keep_the_owners_chrome_out`), and the quarantine of flaky tests:
    each test tests/quarantine.toml lists runs as ``xfail(strict=False)``, and the run's summary names how each ended
    (tests/quarantine_plugin.py). The Tailscale of every test is one that does not exist (item 2975)."""
    os.environ["DOT_TAILSCALE"] = MISSING_TAILSCALE
    _keep_the_owners_chrome_out()
    plugin: ModuleType = _plugin_beside("quarantine_plugin")
    listed: str = plugin.quarantine.LIST.read_text()
    config.pluginmanager.register(plugin.QuarantinePlugin(plugin.quarantine.load(listed)), "dot-quarantine")


_FILES_FROM: pytest.StashKey[frozenset[str] | None] = pytest.StashKey()


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--files-from",
        action="store",
        default=None,
        help="a file of test files, one per line from the repository's root: only these are collected under the "
        "folders given (the gate's selected tests, scripts/test_impact.py); the folders' conftests still decide what "
        "runs here",
    )


def _files_from(config: pytest.Config) -> frozenset[str] | None:
    """The files ``--files-from`` lists, or None without it. An empty list, a listed path that is not a test file here,
    or one under none of the folders given stops the run: a shard of nothing, of a misspelt path or of a folder not
    walked must not pass by running nothing."""
    if _FILES_FROM not in config.stash:
        option: str | None = config.getoption("--files-from")
        listed: frozenset[str] | None = None
        if option is not None:
            text: str = Path(option).read_text(encoding="utf-8")
            listed = frozenset(line.strip() for line in text.splitlines() if line.strip())
            walked: list[Path] = [
                (config.invocation_params.dir / arg.split("::", 1)[0]).resolve() for arg in config.args
            ]
            wrong: list[str] = sorted(
                name
                for name in listed
                if not (config.rootpath / name).is_file()
                or not name.startswith("tests/")
                or not any((config.rootpath / name).resolve().is_relative_to(folder) for folder in walked)
            )
            if not listed or wrong:
                raise pytest.UsageError(
                    f"--files-from {option} lists no test file, or ones not here or under no folder given: {wrong[:20]}"
                )
        config.stash[_FILES_FROM] = listed
    return config.stash[_FILES_FROM]


@pytest.hookimpl(tryfirst=True)
def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    """With ``--files-from``, a test file the list does not name is not collected (nor imported). The folders are
    given rather than the files, so that a folder's ``collect_ignore`` and ignore hooks (the tests that need macOS) hold
    for a listed file too, as they do not for a file named on the command line."""
    listed: frozenset[str] | None = _files_from(config)
    if listed is None or collection_path.suffix != ".py" or not collection_path.name.startswith("test_"):
        return None
    return True if collection_path.relative_to(config.rootpath).as_posix() not in listed else None


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """With ``--files-from``, every listed file is a test file under a folder given (:func:`_files_from`), so the walk
    reaches each: a run that collected no test had the folders' own rules leave them all out here (a file that needs
    macOS, tests all marked to leave this machine), not a fault. It passes, and says so."""
    if _files_from(session.config) is not None and exitstatus == pytest.ExitCode.NO_TESTS_COLLECTED:
        session.exitstatus = pytest.ExitCode.OK
        print("\n--files-from: the folders' rules leave every listed file's tests out here")
