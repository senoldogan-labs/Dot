"""Item 2647: which elements a batch's approval card names, which batches check them right before they act, and how a
new snapshot is read for one."""

import asyncio
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from dotagent.browser.safety import element_in
from dotagent.browser.types import Approved, Step
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import DotError
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.policy.elements import Element
from dotagent.policy.types import ApprovalMode
from dotagent.tools.base import PreparedCall, RegisteredTool
from dotagent.tools.browser import build_browser_tools, checks_approved, named_on_card
from dotagent.tools.context import ToolContext

_CANCEL: Element = Element(role="button", name="Cancel")
_LIST: Element = Element(role="listitem", name="Done")


def test_the_card_names_each_steps_own_ref_and_where_a_drag_drops() -> None:
    steps: list[Step] = [
        Step(action="click", ref="e2"),
        Step(action="drag", ref="e3", to_ref="e4"),
        Step(action="click_at", x=10, y=20),
        Step(action="press", key="Enter"),
    ]
    elements: list[Element | None] = [_CANCEL, _LIST, Element(role="button", name="Pay"), _CANCEL]
    targets: list[Element | None] = [None, Element(role="list", name="Done"), None, None]
    assert named_on_card(steps, elements, targets) == {
        "e2": _CANCEL,
        "e3": _LIST,
        "e4": Element(role="list", name="Done"),
    }


@pytest.mark.parametrize(
    ("approved", "approvals", "free", "checks"),
    [
        (True, "ask", False, True),
        (True, "auto", False, True),
        (True, "supervised", False, True),
        (False, "ask", False, False),
        # Yolo and free mode stay as they were (the freedom contract), a payment the owner said yes to among them.
        (True, "yolo", False, False),
        (True, "ask", True, False),
    ],
)
def test_only_a_batch_said_yes_to_outside_yolo_and_free_mode_checks(
    approved: bool, approvals: ApprovalMode, free: bool, checks: bool
) -> None:
    ctx: Any = SimpleNamespace(
        approved=approved,
        approvals=approvals,
        allowance=None,
        runtime=SimpleNamespace(approvals=SimpleNamespace(free=free)),
    )
    assert checks_approved(cast(ToolContext, ctx)) is checks


def test_a_new_snapshot_reads_the_ref_and_a_renamed_one_is_gone() -> None:
    before: str = '- generic [ref=e1]:\n  - button "Cancel" [ref=e2]\n  - generic [ref=e3] [cursor=pointer]: Keep\n'
    after: str = (
        '- generic [ref=e1]:\n  - button "Delete account" [ref=e5]\n  - generic [ref=e3] [cursor=pointer]: Go\n'
    )
    assert element_in(before, "e2") == _CANCEL
    assert element_in(before, "e3") == Element(role="generic", name="Keep")
    assert element_in(after, "e2") is None
    assert element_in(after, "e3") == Element(role="generic", name="Go")


class _Browser:
    """A browser whose last snapshot shows one button, and that records how each batch was sent."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Approved] | None] = []
        self.sites_asked: int = 0

    def current_url(self, thread_id: str) -> str:
        return "https://example.com/account"

    async def document_addresses(self, thread_id: str, refs: tuple[str, ...]) -> dict[str, str | None]:
        self.sites_asked += 1
        return dict.fromkeys(refs, "https://example.com/account")

    def held_back(self, thread_id: str, text: str) -> str:
        return text

    def peek_lines(self, thread_id: str) -> None:
        # No snapshot to read a site action's locators from (item 2638): the batch is not noted for one.
        return None

    def holds_back(self, thread_id: str) -> bool:
        return False

    def peek_line(self, thread_id: str, ref: str) -> str | None:
        return '- button "Cancel" [ref=e2]' if ref == "e2" else None

    def peek_near(self, thread_id: str, ref: str) -> tuple[str, ...]:
        return ()

    def mask_held(self, thread_id: str, error: DotError) -> None:
        return None

    def peek_at(self, thread_id: str, x: float, y: float) -> tuple[str, ...]:
        return ()

    async def act(self, *args: object) -> None:
        self.sent.append(None)
        raise _Sent("sent", {})

    async def act_as_approved(self, *args: object) -> None:
        approved: object = args[-1]
        assert isinstance(approved, dict)
        self.sent.append(cast(dict[str, Approved], approved))
        raise _Sent("sent", {})


async def _judge_click(facts: object, run_id: str) -> object:
    return SimpleNamespace(reasons=(), note="")


class _Sent(DotError):
    """The batch went to the browser: what the test reads ends there."""


@pytest.mark.parametrize(
    ("approved", "approvals", "free", "sent"),
    [
        (True, "ask", False, {"e2": Approved(_CANCEL, "https://example.com/account")}),
        (False, "ask", False, None),
        (True, "yolo", False, None),
        (True, "auto", True, None),
    ],
)
async def test_the_names_the_card_showed_go_with_a_batch_said_yes_to(
    tmp_path: Path, approved: bool, approvals: ApprovalMode, free: bool, sent: dict[str, Approved] | None
) -> None:
    browser: _Browser = _Browser()
    config: AppConfig = load_default_config()
    runtime: Any = SimpleNamespace(
        config=config,
        approvals=SimpleNamespace(free=free),
        judge=SimpleNamespace(judge_click=_judge_click),
        desktop=SimpleNamespace(remote_hold=RemoteHold(lambda *_: False)),
    )
    ctx: ToolContext = ToolContext(
        runtime=cast(Any, runtime),
        browser=cast(Any, browser),
        run_id="run_card",
        agent_id=None,
        thread_id="thr_card",
        mode="task",
        approvals=approvals,
        questions="leave",
        workspace=tmp_path,
        gate=cast(Any, None),
        cancel=asyncio.Event(),
        output_chars=20_000,
        facts=cast(Any, lambda: None),
    )
    tool: RegisteredTool = next(tool for tool in build_browser_tools() if tool.spec.name == "browser_act")
    prepared: PreparedCall = await tool.prepare({"steps": [{"action": "click", "ref": "e2"}]}, ctx)
    assert "'Cancel'" in prepared.action.summary
    with pytest.raises(_Sent):
        await prepared.run(replace(ctx, approved=approved))
    assert browser.sent == [sent]
    # Yolo and free mode show no card for a click that pays nothing: the page is not asked for its site (item 4292).
    assert browser.sites_asked == (0 if free or approvals == "yolo" else 1)
