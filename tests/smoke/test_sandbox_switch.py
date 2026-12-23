"""The switch of the sandbox of a run's commands (item 262), on a daemon served by a real server: the API says the
sandbox is on, a shell command of a run that is not yolo is refused Dot's own key file; switched off, the next command
of the same run reads it, the config file keeps ``[shell] sandbox = false``, and switched on again the command is
refused again, all without a restart. A daemon whose sandbox program does not start refuses to switch it on and stays as
it was. Before, the sandbox was chosen by the config file alone, read at start.

No network and no model service is used."""

import asyncio
import dataclasses
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest
import pytest_asyncio

import dotagent.policy.sandbox
from dotagent.agent.gate import RunGate
from dotagent.agent.manager import RunManager
from dotagent.agent.owner_words import typed_words
from dotagent.agent.review import ReviewRequest, ReviewVerdict
from dotagent.agent.verify import new_facts
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import ConfigError
from dotagent.core.notify import Notifier
from dotagent.core.paths import vapid_path, workspace_dir
from dotagent.evals.runner import eval_config, eval_environment, scratch_home
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.models import RunRecord, ThreadRecord
from dotagent.tools.base import PreparedCall
from dotagent.tools.context import ToolContext
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "sandbox-switch-test-token"
GOAL: str = "Read a file."
REFUSED: str = "operation not permitted"
# The first line of the private key an older Dot kept in its home, which is one of Dot's own files.
KEY_HEAD: str = "-----BEGIN"


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


def _config(sandbox: bool, unattended: bool) -> AppConfig:
    base: AppConfig = eval_config(load_default_config())
    return base.model_copy(
        update={"shell": base.shell.model_copy(update={"sandbox": sandbox, "sandbox_unattended": unattended})}
    )


async def _untold(title: str, message: str) -> None:
    """The notifier of a daemon that must tell the Mac nothing."""
    raise AssertionError(f"the Mac was told {title!r}: {message!r}")


@asynccontextmanager
async def _daemon(login_env: dict[str, str], sandbox: bool, notify: Notifier) -> AsyncIterator[tuple[Runtime, str]]:
    """The daemon in the home of the environment, its sandbox on or off at start, its notifications to the Mac going to
    ``notify``, served at the address it yields. The
    runs nobody started (item 2016) keep it as the switch says, so that a start with it off checks no profile, as
    before; :func:`test_a_start_that_keeps_the_runs_nobody_started_in_a_sandbox_that_does_not_start_is_refused` holds
    the start with ``[shell] sandbox_unattended`` on."""
    config: AppConfig = _config(sandbox, sandbox)
    runtime: Runtime = dataclasses.replace(await open_runtime(config, login_env), notify=notify)
    try:
        manager: RunManager = RunManager(runtime)
        stopping: asyncio.Event = asyncio.Event()
        listener = bind_listener("127.0.0.1", 0)
        port: int = listener.getsockname()[1]
        context: ServerContext = ServerContext(
            runtime=runtime,
            manager=manager,
            scheduler=None,
            token=TOKEN,
            host="127.0.0.1",
            port=port,
            started_at=time.time(),
            stopping=stopping,
        )
        server: DotServer = DotServer(serving_config(create_app(context)), stopping)
        serving: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
        while not server.started:
            assert not serving.done(), "the server stopped while starting"
            await asyncio.sleep(0.05)
        try:
            yield runtime, f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            stopping.set()
            await serving
            await manager.shutdown()
    finally:
        await close_runtime(runtime)


async def _nobody(request: ReviewRequest) -> ReviewVerdict:
    raise AssertionError(f"the review model must not be asked about this: {request.action.summary}")


async def _auto_run(runtime: Runtime) -> ToolContext:
    """The tools of a task run whose questions go to the review model: a run that is not yolo."""
    thread: ThreadRecord = await runtime.store.create_thread("sandbox switch", "test")
    run: RunRecord = await runtime.store.create_run(
        thread.id,
        GOAL,
        "task",
        "ollama:none",
        None,
        "test",
        "medium",
        "standard",
        None,
        "auto",
        False,
        None,
        None,
    )
    return ToolContext(
        runtime=runtime,
        browser=runtime.browser,
        run_id=run.id,
        agent_id=None,
        thread_id=thread.id,
        mode="task",
        approvals="auto",
        questions="leave",
        workspace=workspace_dir(),
        gate=RunGate(
            runtime.store,
            runtime.bus,
            runtime.approvals,
            run.id,
            "task",
            "aggressive",
            runtime.config.policy.pace,
            runtime.config.policy.spend,
            "auto",
            _nobody,
            typed_words(GOAL),
            runtime.site_locks,
        ),
        cancel=asyncio.Event(),
        output_chars=runtime.config.agent.tool_output_chars,
        facts=new_facts,
    )


async def _read_key(ctx: ToolContext) -> str:
    """What a shell command of the run printed when it read the key file in the daemon's home, run as the executor runs
    it once the gate has let it through."""
    await asyncio.to_thread(vapid_path().write_text, f"{KEY_HEAD} PRIVATE KEY-----\n", encoding="utf-8")
    prepared: PreparedCall = await ctx.runtime.registry.tools["shell"].prepare(
        {"command": f"head -1 '{vapid_path()}'"}, ctx
    )
    return (await prepared.run(ctx)).text


async def test_the_sandbox_is_switched_off_and_on_through_the_api_and_the_next_command_follows(
    login_env: dict[str, str],
) -> None:
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, True, _untold) as (runtime, address):
            run: ToolContext = await _auto_run(runtime)
            async with httpx.AsyncClient(
                base_url=f"{address}/api", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=30.0
            ) as client:
                assert (await client.get("/shell/sandbox")).json() == {"sandbox": True}
                sealed: str = await _read_key(run)
                assert REFUSED in sealed.casefold() and KEY_HEAD not in sealed
                off: httpx.Response = await client.put("/shell/sandbox", json={"sandbox": False})
                assert (off.status_code, off.json()) == (200, {"sandbox": False})
                assert "[shell]\nsandbox = false\n" in (home / "config.toml").read_text(encoding="utf-8")
                assert KEY_HEAD in await _read_key(run)
                on: httpx.Response = await client.put("/shell/sandbox", json={"sandbox": True})
                assert (on.status_code, on.json()) == (200, {"sandbox": True})
                assert "[shell]\nsandbox = true\n" in (home / "config.toml").read_text(encoding="utf-8")
                again: str = await _read_key(run)
                assert REFUSED in again.casefold() and KEY_HEAD not in again


async def test_a_sandbox_that_does_not_start_is_not_switched_on(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    with scratch_home() as home, eval_environment(home, {}):
        monkeypatch.setattr(dotagent.policy.sandbox, "SANDBOX_EXEC", str(home / "no-sandbox-exec"))
        async with _daemon(login_env, False, _untold) as (runtime, address):
            run: ToolContext = await _auto_run(runtime)
            async with httpx.AsyncClient(
                base_url=f"{address}/api", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=30.0
            ) as client:
                refused: httpx.Response = await client.put("/shell/sandbox", json={"sandbox": True})
                assert refused.status_code == 422 and "cannot start" in refused.text
                assert (await client.get("/shell/sandbox")).json() == {"sandbox": False}
                assert not (home / "config.toml").exists() or "[shell]" not in (home / "config.toml").read_text(
                    encoding="utf-8"
                )
                assert KEY_HEAD in await _read_key(run)


async def test_a_start_that_keeps_the_runs_nobody_started_in_a_sandbox_that_does_not_start_is_refused(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2016: with the owner's sandbox off, the runs nobody started still keep it, so a start whose sandbox does not
    start stops there rather than running them without it."""
    with scratch_home() as home, eval_environment(home, {}):
        monkeypatch.setattr(dotagent.policy.sandbox, "SANDBOX_EXEC", str(home / "no-sandbox-exec"))
        with pytest.raises(ConfigError, match="cannot start"):
            await open_runtime(_config(False, True), login_env)
