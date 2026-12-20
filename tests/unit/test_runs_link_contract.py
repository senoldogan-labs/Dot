"""Contract between the engine's `#/runs` writers and DotEngine's link decoders (item 3396).

Push payloads, owner tells and `/api/activity` rows use `#/runs/<id>` (and `#/runs` on a daemon restart) as the
daemon-to-phone wire contract that opens a run's chat in Dot Next, independent of the web interface.
"""

import ast
import re
from pathlib import Path

from dotagent.core.ids import new_id
from dotagent.events import DAEMON_RESTARTED_EVENT, SYSTEM_RUN_ID, DaemonRestarted
from dotagent.notify.apns import alert_payload, approval_payload, localized_alert_payload, localized_approval_payload
from dotagent.notify.owner import OWNER_TOLD_EVENT, told
from dotagent.notify.private_preview import TaskPreview, private_alert
from dotagent.notify.push import DRAFT_CREATED_EVENT, finished_message, notice_message, push_message, task_notice
from dotagent.notify.tells import run_of_route
from dotagent.server.activity import _approval_row, _run_row, _working_row
from dotagent.store.models import ApprovalRecord, DraftRecord, EventRecord, RunRecord

_ROOT: Path = Path(__file__).resolve().parents[2]
_SRC_ROOT: Path = _ROOT / "src" / "dotagent"
_PUSH_SWIFT: Path = _ROOT / "ios" / "DotEngine" / "Sources" / "DotEngine" / "Wire" / "DaemonAPI+Push.swift"
_OPENING_SWIFT: Path = _ROOT / "ios" / "DotEngine" / "Sources" / "DotEngine" / "Sync" / "RunOpening.swift"
_SWIFT_TESTS: Path = _ROOT / "ios" / "DotEngine" / "Tests" / "DotEngineTests" / "RunOpeningTests.swift"
_PHONE_RUN_ID: re.Pattern[str] = re.compile(r"^run_[0-9A-Za-z_-]{1,60}$")
_PUSH_AND_ACTIVITY_SHAPES: frozenset[str] = frozenset({"#/runs/<id>", "#/runs"})
_CHANNEL_SHAPES: frozenset[str] = frozenset({"<base>#/runs/<id>"})
_NON_WRITER_CONSTANTS: frozenset[tuple[str, str]] = frozenset(
    {
        ("src/dotagent/notify/owner.py", "a tell opens a route of Dot's own pages (#/runs/<id>)"),
        ("src/dotagent/notify/tells.py", "#/runs/"),
    }
)


def _docstring_ids(tree: ast.AST) -> set[int]:
    scopes = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, scopes) and node.body and isinstance(node.body[0], ast.Expr):
            value: ast.expr = node.body[0].value
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                found.add(id(value))
    return found


def _fstring_shape(node: ast.JoinedStr) -> str:
    parts: list[str] = []
    for index, value in enumerate(node.values):
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            parts.append(value.value)
        else:
            parts.append("<base>" if index == 0 else "<id>")
    return "".join(parts)


def _file_runs_shapes(rel: str, tree: ast.Module) -> set[str]:
    docs: set[int] = _docstring_ids(tree)
    fstring_parts: set[int] = {id(p) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for p in n.values}
    shapes: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            shape: str = _fstring_shape(node)
            if "#/runs" in shape:
                shapes.add(shape)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            ignored: bool = id(node) in docs or id(node) in fstring_parts or (rel, node.value) in _NON_WRITER_CONSTANTS
            if not ignored and "#/runs" in node.value:
                shapes.add(node.value)
    return shapes


def _emitted_shapes_by_file() -> dict[str, set[str]]:
    by_file: dict[str, set[str]] = {}
    for path in sorted(_SRC_ROOT.rglob("*.py")):
        rel: str = path.relative_to(_ROOT).as_posix()
        if rel.startswith("src/dotagent/server/static/"):
            continue
        shapes: set[str] = _file_runs_shapes(rel, ast.parse(path.read_text(encoding="utf-8"), filename=rel))
        if shapes:
            by_file[rel] = shapes
    return by_file


def _swift_string_array(source: str, name: str) -> set[str]:
    match: re.Match[str] | None = re.search(rf"static let {re.escape(name)}: \[String\] = \[([^\]]+)\]", source)
    assert match is not None, f"{name} missing from RunOpeningTests.swift"
    return set(re.findall(r'"([^"]+)"', match.group(1)))


def _sample_run(run_id: str, thread_id: str, parent_run_id: str | None = None) -> RunRecord:
    return RunRecord(
        id=run_id,
        thread_id=thread_id,
        goal="Check the notification contract",
        mode="task",
        model="scripted",
        status="running",
        created_at=1_700_000_000.0,
        finished_at=None,
        result="",
        steps=0,
        input_tokens=0,
        output_tokens=0,
        parent_run_id=parent_run_id,
        source="ui",
        effort=None,
        speed="standard",
        once=None,
        approvals="ask",
        goal_mode=False,
        agent_id=None,
        rewindable=False,
    )


def test_new_run_ids_and_swift_decoders_share_the_phone_run_link_contract() -> None:
    for _ in range(32):
        run_id: str = new_id("run")
        assert _PHONE_RUN_ID.fullmatch(run_id) is not None
        assert 4 < len(run_id) <= 64
    push_swift: str = _PUSH_SWIFT.read_text(encoding="utf-8")
    opening_swift: str = _OPENING_SWIFT.read_text(encoding="utf-8")
    assert 'let prefix: String = "#/runs/"' in push_swift
    assert 'run.hasPrefix("run_")' in push_swift
    assert "PhoneRunLink.run(inRoute: row.href)" in opening_swift


def test_every_engine_runs_link_writer_emits_a_shape_pinned_in_dot_engine_tests() -> None:
    by_file: dict[str, set[str]] = _emitted_shapes_by_file()
    channel_rel: str = "src/dotagent/channels/router.py"
    emitted_push_and_activity: set[str] = {s for rel, shapes in by_file.items() if rel != channel_rel for s in shapes}
    assert emitted_push_and_activity == _PUSH_AND_ACTIVITY_SHAPES
    assert by_file.get(channel_rel) == _CHANNEL_SHAPES
    assert by_file["src/dotagent/notify/push.py"] == {"#/runs/<id>", "#/runs"}
    assert by_file["src/dotagent/server/activity.py"] == {"#/runs/<id>"}
    swift_tests: str = _SWIFT_TESTS.read_text(encoding="utf-8")
    assert _swift_string_array(swift_tests, "enginePushAndActivityShapes") == _PUSH_AND_ACTIVITY_SHAPES
    assert _swift_string_array(swift_tests, "engineChannelShapes") == _CHANNEL_SHAPES


def test_push_tell_and_activity_builders_emit_the_pinned_routes() -> None:
    run_id: str = new_id("run")
    helper_id: str = new_id("run")
    route: str = f"#/runs/{run_id}"
    run: RunRecord = _sample_run(run_id, "thr_root")
    helper: RunRecord = _sample_run(helper_id, "thr_helper", parent_run_id=run_id)
    assert task_notice("A task is done", run_id, "done").route == route
    assert finished_message("done", "All set.", run_id).route == route

    draft: DraftRecord = DraftRecord(
        id="drf_1",
        run_id=run_id,
        channel="mail",
        to=("a@example.com",),
        cc=(),
        subject="Invoice",
        body="Paid.",
        status="waiting",
        created_at=1_700_000_000.0,
        decided_at=None,
        error=None,
        mailbox=None,
    )
    draft_data = draft.model_dump(mode="json")
    draft_push = push_message(EventRecord(id=1, run_id=run_id, ts=1.0, kind=DRAFT_CREATED_EVENT, data=draft_data), run)
    assert draft_push is not None and draft_push.route == route

    tell_data = told("Morning brief", "Nothing needs you.", route, "brief", "").model_dump(mode="json")
    tell_push = notice_message(EventRecord(id=0, run_id=SYSTEM_RUN_ID, ts=1.0, kind=OWNER_TOLD_EVENT, data=tell_data))
    assert tell_push is not None and tell_push.route == route

    restart_data = DaemonRestarted(runs_cut_off=1).model_dump(mode="json")
    restart_event = EventRecord(id=0, run_id=SYSTEM_RUN_ID, ts=1.0, kind=DAEMON_RESTARTED_EVENT, data=restart_data)
    restart_push = notice_message(restart_event)
    assert restart_push is not None and restart_push.route == "#/runs"

    preview: TaskPreview = TaskPreview(bot="Dot", outcome="done")
    sealed = private_alert(localized_alert_payload("A task is done", route), preview, b"\x01" * 32, "phn_1", 100)
    for payload in (
        alert_payload("A task is done", route),
        localized_alert_payload("A task is done", route),
        approval_payload("Dot asks for approval", route, "apr_1"),
        localized_approval_payload("Dot asks for approval", route, "apr_1"),
        sealed,
    ):
        assert payload["route"] == route

    assert run_of_route(route) == run_id
    assert run_of_route("#/runs") is None

    approval: ApprovalRecord = ApprovalRecord(
        id="apr_1",
        run_id=helper_id,
        created_at=1_700_000_000.0,
        decided_at=None,
        status="pending",
        tool="shell",
        summary="Run check",
        severity="medium",
        args={},
        decided_by=None,
        note="",
        digest=None,
        kept_until=None,
        permit_until=None,
        used_at=None,
        scope_thread_id=None,
    )
    assert _approval_row(approval, helper, "approval", "waits").href == f"#/runs/{helper_id}"
    assert _run_row({}, {}, run, "recent", "run", "", "Goal").href == route
    delegated = _working_row({helper_id: "thr_root"}, {}, helper)
    assert (delegated.href, delegated.root_thread_id) == (f"#/runs/{helper_id}", "thr_root")
