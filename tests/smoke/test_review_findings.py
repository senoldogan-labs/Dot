"""A code review never reaches the owner, and its findings go to a GitHub issue (item 2761).

``dotx run --review --subject <branch>`` (the pre-push hook's) is run through ``cmd_run`` against a real daemon of a
throwaway home, its model scripted. ``gh`` is a stub on ``PATH`` that records each call and keeps the issues it was told
to open: no test reaches GitHub. A review that BLOCKs with an Important finding opens one issue, the same one again
comments on it, and a PASS files nothing. A review that asks the owner is told nobody answers: none of its questions
is left or waits, and neither the chats, the Needs-you list, the activity nor a push names it.
"""

import asyncio
import json
import os
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

from dotagent.agent.approvals import REVIEW_DECIDER
from dotagent.agent.manager import RunManager
from dotagent.cli_commands import RunCommand
from dotagent.cli_run import cmd_run
from dotagent.config import load_default_config
from dotagent.core.paths import ensure_layout, token_path
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.notify.push import push_message
from dotagent.review_issues import FINDINGS_LABEL
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.guard import read_or_create_token
from dotagent.store.models import ApprovalRecord, EventRecord
from dotagent.tools.meta import ASK_USER_TOOL, FINISH_TOOL

pytestmark = pytest.mark.asyncio

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_BRANCH: str = "feat/colour-buttons"
# A value of the home's .env, which no issue may carry.
_SECRET: str = "owner-secret-value-7f3a9c2e1b"
_BLOCK: str = (
    "1 Important, 0 Nit\n\n**Important**: src/app.py:3 drops the error. The key was " + _SECRET + ".\n\nVERDICT: BLOCK"
)
_PASS: str = "0 Important, 1 Nit\n\n**Nit**: a long line.\n\nVERDICT: PASS"

# The stub of ``gh``: each call's words go on a line of ``calls.jsonl``; ``issue list`` prints the issues it opened,
# ``issue create`` opens one and prints its address.
_STUB: str = """#!{python}
import json, sys
from pathlib import Path
here = Path(__file__).parent
args = sys.argv[1:]
with (here / "calls.jsonl").open("a") as calls:
    calls.write(json.dumps(args) + "\\n")
kept = here / "issues.json"
issues = json.loads(kept.read_text()) if kept.exists() else []
if args[:2] == ["issue", "list"]:
    print(json.dumps(issues))
elif args[:2] == ["issue", "create"]:
    issues.append({{"number": len(issues) + 1, "title": args[args.index("--title") + 1]}})
    kept.write_text(json.dumps(issues))
    print(f"https://github.com/owner/repo/issues/{{len(issues)}}")
"""


@pytest.fixture
def own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home: Path = tmp_path / "home"
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    ensure_layout()
    (home / ".env").write_text(f"REVIEW_TEST_TOKEN={_SECRET}\n", encoding="utf-8")
    return home


@pytest.fixture
def stub_gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A ``gh`` of the test's own first on ``PATH``, and a checkout folder the command runs in; returns the stub's
    folder."""
    folder: Path = tmp_path / "gh"
    folder.mkdir()
    stub: Path = folder / "gh"
    stub.write_text(_STUB.format(python=sys.executable), encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    repo: Path = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.chdir(repo)
    return folder


def _calls(folder: Path) -> list[list[str]]:
    kept: Path = folder / "calls.jsonl"
    if not kept.exists():
        return []
    return [json.loads(line) for line in kept.read_text().splitlines()]


def _finish(answer: str) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": answer, "success": True}),))


def _review() -> RunCommand:
    return RunCommand(
        name="run",
        goal=["Review the change in the diff."],
        mode="research",
        model=SCRIPTED_MODEL,
        effort=None,
        approvals="ask",
        goal_mode=False,
        thread=None,
        proof=[],
        proof_timeout_s=300,
        review=True,
        subject=_BRANCH,
        no_input=True,
        thinking=False,
        verbose=False,
    )


@asynccontextmanager
async def _daemon(home: Path, turns: list[ScriptedTurn]) -> AsyncIterator[tuple[Runtime, httpx.AsyncClient]]:
    """The daemon of ``home`` with the scripted model playing ``turns``, served at a port ``home``'s config.toml names,
    as ``dotx run`` reads it, and a client of its API."""
    runtime: Runtime = await open_runtime(eval_config(load_default_config()), dict(os.environ))
    manager: RunManager = RunManager(runtime)
    try:
        await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, turns))
        token: str = read_or_create_token(token_path())
        stopping: asyncio.Event = asyncio.Event()
        listener = bind_listener("127.0.0.1", 0)
        port: int = listener.getsockname()[1]
        (home / "config.toml").write_text(f'[server]\nhost = "127.0.0.1"\nport = {port}\n', encoding="utf-8")
        context: ServerContext = ServerContext(
            runtime=runtime,
            manager=manager,
            scheduler=None,
            token=token,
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
            async with httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {token}"}, trust_env=False
            ) as client:
                yield runtime, client
        finally:
            server.should_exit = True
            stopping.set()
            await serving
    finally:
        await manager.shutdown()
        await close_runtime(runtime)


async def test_a_blocking_review_opens_one_issue_then_comments_and_a_pass_files_nothing(
    own_home: Path, stub_gh: Path
) -> None:
    async with _daemon(own_home, [_finish(_BLOCK), _finish(_BLOCK), _finish(_PASS)]) as (runtime, _client):
        assert await cmd_run(_review()) == 0
        (first,) = await runtime.store.list_runs(10, None)
        created: list[list[str]] = [call for call in _calls(stub_gh) if call[:2] == ["issue", "create"]]
        assert len(created) == 1
        (create,) = created
        assert create[create.index("--title") + 1] == f"Review: {_BRANCH}"
        assert create[create.index("--label") + 1] == FINDINGS_LABEL
        body: str = create[create.index("--body") + 1]
        assert "Verdict: BLOCK" in body and f"Run: {first.id}" in body and "src/app.py:3 drops the error" in body
        assert _SECRET not in body
        assert _calls(stub_gh)[0][:3] == ["label", "create", FINDINGS_LABEL]

        assert await cmd_run(_review()) == 0
        comments: list[list[str]] = [call for call in _calls(stub_gh) if call[:2] == ["issue", "comment"]]
        assert [call[2] for call in comments] == ["1"]
        assert len([call for call in _calls(stub_gh) if call[:2] == ["issue", "create"]]) == 1

        before: int = len(_calls(stub_gh))
        assert await cmd_run(_review()) == 0
        assert len(_calls(stub_gh)) == before, "a PASS files nothing"


async def test_a_review_that_asks_reaches_no_list_and_no_notification(
    own_home: Path, stub_gh: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[tuple[str, str]] = []

    async def banner(title: str, text: str) -> None:
        shown.append((title, text))

    monkeypatch.setattr("dotagent.runtime.show_notification", banner)
    turns: list[ScriptedTurn] = [
        ScriptedTurn(
            text="", calls=(ScriptedCall(tool=ASK_USER_TOOL, arguments={"question": "Which base?", "wait": True}),)
        ),
        ScriptedTurn(
            text="", calls=(ScriptedCall(tool=ASK_USER_TOOL, arguments={"question": "Merge it?", "wait": False}),)
        ),
        ScriptedTurn(
            text="",
            calls=(
                ScriptedCall(
                    tool=FINISH_TOOL,
                    arguments={"answer": _PASS, "success": True, "questions": [{"question": "Ship it?"}]},
                ),
            ),
        ),
    ]
    async with _daemon(own_home, turns) as (runtime, client):
        assert await cmd_run(_review()) == 0
        (run,) = await runtime.store.list_runs(10, None)
        assert run.source == "review" and run.status == "done"
        asked: list[ApprovalRecord] = [
            approval for approval in await runtime.store.list_approvals(None, 50) if approval.run_id == run.id
        ]
        # ask_user is not offered to a review (item 4100): its two calls are refused as an unknown tool and reach no
        # approval; only the questions of the finish are asked, and denied.
        assert len(asked) == 1
        assert {(approval.status, approval.decided_by) for approval in asked} == {("denied", REVIEW_DECIDER)}
        events: list[EventRecord] = await runtime.store.list_events(run.id, 0, 1000)
        assert not [event for event in events if event.kind in ("approval_requested", "question_left")]
        assert [event for event in events if event.kind == "run_finished"]
        assert [push_message(event, run) for event in events] == [None] * len(events)
        assert shown == []

        threads: httpx.Response = await client.get("/api/threads")
        assert threads.status_code == 200, threads.text
        assert run.thread_id not in [row["id"] for row in threads.json()]
        activity: httpx.Response = await client.get("/api/activity")
        assert activity.status_code == 200, activity.text
        rows: list[dict[str, object]] = [
            row for section in activity.json().values() if isinstance(section, list) for row in section
        ]
        assert run.id not in [row.get("run_id") for row in rows]
    assert _calls(stub_gh) == [], "a PASS files nothing"
