"""How Dot watches its own health in use (items 2486 and 2487), against the real store and run manager with a stand-in
model: the nightly report is kept as a line of the chat "Dot'un sağlığı" and its first line is told to the owner; the
check after an update runs once per code, tells nothing when the doctor and the canary pass, and tells at once, with
what failed, when one does. Nothing here reaches a model service or a provider."""

import asyncio
import re
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_config
from dotagent.core.paths import db_path
from dotagent.core.types import JsonObject
from dotagent.doctor import CheckResult
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.events import SYSTEM_RUN_ID
from dotagent.health.deploy import CANARY_FOLDER, CODE_KEY, TITLE, DeployCheck, Doctor, check_after_deploy
from dotagent.health.night import CHAT_KEY, REPORT_AT_KEY, nightly_report, report_of
from dotagent.health.report import TITLE as REPORT_TITLE
from dotagent.health.report import HealthReport
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.notify.owner import OWNER_TOLD_EVENT
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.scheduler.plans import UNSET_OPTIONS
from dotagent.server import routes_about
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.store.db import Store
from dotagent.store.health import WindowFacts, read_health
from dotagent.store.models import EventRecord, RunRecord

OPUS: str = "anthropic:claude-opus-5-5"
_WORD: re.Pattern[str] = re.compile(r"kanarya-[0-9a-f]{8}")


class Reader:
    """A model that reads the file a run's goal names with ``read_file`` and then finishes with the canary's word it
    read, or with ``wrong`` when that is set; it keeps the efforts it was asked at."""

    def __init__(self) -> None:
        self.wrong: str = ""
        self.efforts: list[str | None] = []

    @property
    def name(self) -> str:
        return "anthropic"

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.efforts.append(request.effort)
        # What this run read: the chat's earlier canaries read files too, before its own message.
        opening: int = max(index for index, message in enumerate(request.messages) if message.role == "user")
        read: str = next(
            (message.content for message in request.messages[opening:] if message.tool_name == "read_file"), ""
        )
        if not read and any(tool.name == "read_file" for tool in request.tools):
            turn: ScriptedTurn = ScriptedTurn(
                text="", calls=(ScriptedCall(tool="read_file", arguments={"path": f"{CANARY_FOLDER}/canary.txt"}),)
            )
        else:
            found: re.Match[str] | None = _WORD.search(read)
            answer: str = self.wrong or (found.group(0) if found is not None else "nothing")
            finish: ScriptedCall = ScriptedCall(tool="finish", arguments={"answer": answer, "success": True})
            turn = ScriptedTurn(text="", calls=(finish,))
        return await ScriptedProvider(self.name, [turn]).complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return ModelInfo(
            id=model,
            vision=False,
            tools=True,
            thinking=True,
            efforts=("low", "medium", "high"),
            free=False,
        )

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return (await self.model_info("claude-opus-5-5"),)

    async def aclose(self) -> None:
        return None


READER: Reader = Reader()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{OPUS}"\n\n[agent]\ngoal_mode = false\n',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register("anthropic", READER)
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def manager(runtime: Runtime) -> AsyncIterator[RunManager]:
    built: RunManager = RunManager(runtime)
    try:
        yield built
    finally:
        await built.shutdown()


class Told:
    """What Dot told the owner while it listens."""

    def __init__(self) -> None:
        self.owner: list[JsonObject] = []
        self.heard: asyncio.Event = asyncio.Event()

    async def listen(self, runtime: Runtime, ready: asyncio.Event) -> None:
        async with runtime.bus.subscribe(SYSTEM_RUN_ID) as events:
            ready.set()
            while True:
                event: EventRecord = await events.queue.get()
                if event.kind == OWNER_TOLD_EVENT:
                    self.owner.append(event.data)
                    self.heard.set()


@pytest_asyncio.fixture(loop_scope="module")
async def told(runtime: Runtime) -> AsyncIterator[Told]:
    listener: Told = Told()
    ready: asyncio.Event = asyncio.Event()
    task: asyncio.Task[None] = asyncio.create_task(listener.listen(runtime, ready))
    await ready.wait()
    try:
        yield listener
    finally:
        task.cancel()


async def _settled(told: Told) -> None:
    """Wait until the bus has carried a tell to the listener."""
    async with asyncio.timeout(10):
        await told.heard.wait()


def _doctor(rows: list[CheckResult]) -> Doctor:
    """A stand-in of the doctor's checks that gives ``rows``: the real ones ask the providers."""

    async def checks(config: AppConfig) -> list[CheckResult]:
        return rows

    return checks


GOOD: list[CheckResult] = [CheckResult(name="home", ok=True, required=True, detail="writable")]
BAD: list[CheckResult] = [
    CheckResult(name="main model", ok=False, required=True, detail="the key is refused"),
    CheckResult(name="ollama", ok=False, required=False, detail="not running"),
]


@pytest.mark.asyncio(loop_scope="module")
async def test_the_nightly_report_is_kept_in_its_chat_and_its_first_line_told(
    runtime: Runtime, manager: RunManager, told: Told
) -> None:
    failed: RunRecord = await runtime.store.create_run(
        (await runtime.store.create_thread("work", "ui")).id,
        "a task that fails",
        "task",
        OPUS,
        None,
        "ui",
        "medium",
        "standard",
        None,
        "ask",
        False,
        None,
        None,
    )
    await runtime.store.finish_run(failed.id, "failed", "The model service refused the call.")
    now: float = time.time() + 1
    report: HealthReport = await nightly_report(runtime, manager, now)
    assert "Görevler: 1 başladı, 0 bitti, 1 başarısız" in report.text()
    await _settled(told)
    (tell,) = told.owner
    assert tell["title"] == REPORT_TITLE
    assert tell["text"] == report.headline
    line: RunRecord = await runtime.store.get_run(str(tell["url"]).removeprefix("#/runs/"))
    assert line.result == report.text()
    assert line.thread_id == await runtime.store.kv_get(CHAT_KEY)
    assert await runtime.store.kv_get(REPORT_AT_KEY) == repr(now)


@pytest.mark.asyncio(loop_scope="module")
async def test_an_update_that_passes_is_checked_once_and_tells_nothing(
    runtime: Runtime, manager: RunManager, told: Told
) -> None:
    READER.wrong = ""
    READER.efforts.clear()
    check: DeployCheck | None = await check_after_deploy(runtime, manager, _doctor(GOOD), "commit-a")
    assert check is not None and check.passed(), check
    assert check.canary is not None and check.canary.run_id is not None
    canary: RunRecord = await runtime.store.get_run(check.canary.run_id)
    assert (canary.source, canary.mode, canary.status) == (EVAL_SOURCE, "research", "done")
    # The main model at its lowest level, in the health chat, and the file it read is gone.
    assert set(READER.efforts) == {"low"}
    assert canary.thread_id == await runtime.store.kv_get(CHAT_KEY)
    assert not (runtime.workspace / CANARY_FOLDER).exists()
    assert await runtime.store.kv_get(CODE_KEY) == "commit-a"
    assert await check_after_deploy(runtime, manager, _doctor(BAD), "commit-a") is None
    # The canary's tool calls are an eval's: the health report leaves them out, as it leaves out its run.
    facts: WindowFacts = await asyncio.to_thread(read_health, db_path(), 0.0, time.time() + 1)
    assert facts.tool_calls == 0
    await asyncio.sleep(0.1)
    assert told.owner == []


@pytest.mark.asyncio(loop_scope="module")
async def test_an_update_that_fails_is_told_at_once_with_what_failed(
    runtime: Runtime, manager: RunManager, told: Told
) -> None:
    READER.wrong = "something else"
    check: DeployCheck | None = await check_after_deploy(runtime, manager, _doctor(BAD), "commit-b")
    assert check is not None and not check.passed()
    assert check.failed_checks == ("main model",)
    assert check.canary is not None and not check.canary.passed
    await _settled(told)
    (tell,) = told.owner
    assert tell["title"] == TITLE
    assert "main model" in str(tell["text"]) and "ollama" not in str(tell["text"])
    assert "kelimeyi yazmadı" in str(tell["text"])
    assert str(tell["url"]).startswith("#/runs/")


@pytest.mark.asyncio(loop_scope="module")
async def test_checks_that_could_not_run_are_told_as_a_failed_check(
    runtime: Runtime, manager: RunManager, told: Told
) -> None:
    async def broken(config: AppConfig) -> list[CheckResult]:
        raise OSError("the login shell did not answer")

    READER.wrong = ""
    check: DeployCheck | None = await check_after_deploy(runtime, manager, broken, "commit-c")
    assert check is not None and check.failed_checks == ("doktor çalışmadı (OSError: the login shell did not answer)",)
    assert check.canary is not None and check.canary.passed
    await _settled(told)
    assert "doktor çalışmadı" in str(told.owner[0]["text"])


@pytest.mark.asyncio(loop_scope="module")
async def test_phone_health_counts_all_findings_and_never_exposes_store_details(
    runtime: Runtime, manager: RunManager, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "health.sqlite3"
    store = await Store.open(db, tmp_path / "images")
    costliest: list[str] = []
    try:
        # Four costly runs out of twelve: a cheap median, five failed schedules, seven enabled ones currently skipping.
        for n in range(11):
            thread = await store.create_thread("health", "schedule")
            sch = await store.add_schedule(
                f"routine-{n:02}", None, None, "health", "task", None, UNSET_OPTIONS, None, n != 7
            )
            await store.link_schedule_thread(thread.id, sch.id)
            if n < 8:
                await store.count_schedule_skip(sch.id, "busy")
            for attempt in range(2 if n == 0 else 1):
                goal = f"private-goal-{n}"
                run = await store.create_run(
                    thread.id, goal, "task", OPUS, None, "schedule", "low", "standard", None, "ask", False, None, None
                )
                await store.add_run_tokens(run.id, 400_000 - n if n < 4 and attempt == 0 else 20, 0)
                await store.finish_run(run.id, "failed" if n < 5 else "done", "")
                if n < 3 and attempt == 0:
                    costliest.append(run.id)
    finally:
        await store.close()
    monkeypatch.setattr(routes_about, "db_path", lambda: db)
    monkeypatch.setattr(routes_about, "log_dir", lambda: tmp_path)
    ctx = ServerContext(runtime, manager, None, "health-token", "127.0.0.1", 8765, time.time(), asyncio.Event())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(ctx)),
        base_url="http://127.0.0.1:8765",
        headers={"Authorization": "Bearer health-token"},
    ) as client:
        route = "/api/diagnostics/health"
        response = await client.get(route)
        assert response.status_code == 200
        body = response.json()
        assert (body["skipping_schedules"], body["schedule_failures"], body["outliers"]) == (7, 6, 4)
        assert body["started"] == 12 and body["read_at"] > 0
        assert "private-goal" not in response.text and str(tmp_path) not in response.text
        report = report_of(db, tmp_path / "dotx.log", body["read_at"], runtime.schedule_zone)
        assert "routine-02" in report.text() and "routine-03" not in report.text()
        # The three costliest are told by their ids, which the phone names (item 4372).
        assert re.findall(r"run_\w+", report.text()) == costliest
        assert "private-goal" not in report.text()
        monkeypatch.setattr(routes_about, "db_path", lambda: tmp_path / "unavailable")
        error = await client.get(route)
        assert error.status_code == 500
        assert error.json() == {"message": "The health summary could not be read.", "context": {"source": "store"}}
