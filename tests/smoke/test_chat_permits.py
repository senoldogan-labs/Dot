"""The owner's "don't ask again in this chat" (item 866). On a real server and a scripted model, in yolo in a chat the
owner opened (where mail asks them, item 860): their yes with the box ticked on a mail lets the same line go unasked
again, recorded as answered from that yes; a line to another recipient is asked; another chat asks again. On the gate: a
yes of the kind answers in the chat and not in another; money, a hand-off and a step of a chat of Dot's own initiative
are never answered from it, and the route refuses the box on such a card. The mailers are at paths that are not there:
every command fails at once and nothing is sent."""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.authorization import Authorization
from dotagent.agent.gate import RunGate, SiteLocks
from dotagent.agent.manager import RunManager
from dotagent.agent.review import Reviewer, ReviewRequest, ReviewVerdict
from dotagent.config import PaceConfig, load_config
from dotagent.core.errors import ApprovalRejected
from dotagent.core.paths import ensure_layout
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.policy.chat_permits import (
    CHAT_PERMIT_DECIDER,
    EVERY_CHAT,
    key_of_action,
    may_remember,
    names_money,
    permit_key,
    site_kind,
    voice_kind,
    web_site,
)
from dotagent.policy.engine import VOICE_REASON
from dotagent.policy.types import ActionInfo
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server import VOICE_SOURCE
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.models import ApprovalRecord, RunRecord
from dotagent.tools.meta import FINISH_TOOL

pytestmark = pytest.mark.asyncio

TOKEN: str = "chat-permits-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_WAIT_S: float = 30.0
FIRST: str = "/nonexistent/dot-item-866/sendmail press-one@example.invalid"
SECOND: str = "/nonexistent/dot-item-866/sendmail press-two@example.invalid"


def _shell(command: str) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": command}),))


_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Sent.", "success": True}),)
)


@pytest_asyncio.fixture
async def served(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[Runtime, RunManager, httpx.AsyncClient]]:
    home: Path = tmp_path / "home"
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    ensure_layout()
    (home / "config.toml").write_text(
        "[browser]\nheadless = true\n\n[agent]\ngoal_mode = false\n\n"
        f'[models]\nmain = "{SCRIPTED_MODEL}"\n\n[memory]\nembed_enabled = false\n\n'
        "[policy]\nyolo_taint_check = false\n",
        encoding="utf-8",
    )
    runtime: Runtime = await build_runtime(load_config(home / "config.toml"))
    turns: list[ScriptedTurn] = [_shell(FIRST), _shell(FIRST), _shell(SECOND), _FINISH, _shell(FIRST), _FINISH]
    await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, turns))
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
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=_WAIT_S
        ) as client:
            yield runtime, manager, client
    finally:
        server.should_exit = True
        stopping.set()
        await serving
        await manager.shutdown()
        await close_runtime(runtime)


async def _card(client: "httpx.AsyncClient | _Local", seen: set[str]) -> dict[str, object]:
    async with asyncio.timeout(_WAIT_S):
        while True:
            for found in (await client.get("/api/approvals", params={"status": "pending", "limit": 10})).json():
                if found["id"] not in seen:
                    seen.add(found["id"])
                    return found
            await asyncio.sleep(0.05)


async def test_a_yes_with_the_box_lets_the_steps_of_its_kind_go_in_that_chat_alone(
    served: tuple[Runtime, RunManager, httpx.AsyncClient],
) -> None:
    runtime, manager, client = served
    started = await client.post("/api/runs", json={"goal": "Send the five press mails", "approvals": "ask"})
    assert started.status_code == 201, started.text
    run_id: str = started.json()["id"]
    seen: set[str] = set()
    first = await _card(client, seen)
    assert "sendmail" in str(first["summary"])
    given = await client.post(f"/api/approvals/{first['id']}/decision", json={"approve": True, "remember": True})
    assert given.status_code == 200, given.text
    # The same line again goes unasked; another line (another recipient) is another step, asked, and refused here.
    other = await _card(client, seen)
    assert "press-two" in str(other["summary"])
    await client.post(f"/api/approvals/{other['id']}/decision", json={"approve": False})
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(run_id)
    records: list[ApprovalRecord] = [r for r in await runtime.store.list_approvals(None, 20) if r.run_id == run_id]
    answered: list[ApprovalRecord] = [r for r in records if r.decided_by == CHAT_PERMIT_DECIDER]
    assert len(answered) == 1 and "press-one" in answered[0].summary
    assert first["id"] in answered[0].note
    # The page of the rules lists the yes, once, with its chat (item 4385).
    chat: str = (await runtime.store.get_run(run_id)).thread_id
    listed = (await client.get("/api/policy/yeses")).json()
    assert [(yes["id"], yes["thread_id"], yes["summary"], yes["site"]) for yes in listed] == [
        (first["id"], chat, first["summary"], None)
    ]
    # Another chat asks again for the same kind.
    again = await client.post("/api/runs", json={"goal": "Send one more", "approvals": "ask"})
    elsewhere = await _card(client, seen)
    assert elsewhere["run_id"] == again.json()["id"] and "press-one" in str(elsewhere["summary"])
    await client.post(f"/api/approvals/{elsewhere['id']}/decision", json={"approve": False})
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(again.json()["id"])


async def test_a_yes_taken_back_holds_no_more_and_leaves_the_others(
    served: tuple[Runtime, RunManager, httpx.AsyncClient],
) -> None:
    """Item 4385: a yes was gone only with its chat. Taking one back takes the kind a voice task held with it too, and
    neither another yes nor a site opened in every chat."""
    runtime, _, client = served
    store = runtime.store
    kinds: tuple[str, str] = (
        permit_key("browser_act", "browser_click", ["message_send"], "https://www.social.example/feed", "click 'Send'"),
        permit_key("browser_act", "browser_click", ["publish"], "https://news.example/new", "click 'Post'"),
    )
    chat: str = (await store.create_thread("Launch", "ui")).id
    await store.add_chat_permit(chat, kinds[0], "apr_send")
    await store.add_chat_permit(chat, voice_kind(kinds[0]), "apr_send")
    await store.add_chat_permit(chat, kinds[1], "apr_post")
    await store.add_chat_permit(EVERY_CHAT, site_kind("social.example"), "apr_site")
    listed = {yes["id"]: (yes["chat"], yes["site"]) for yes in (await client.get("/api/policy/yeses")).json()}
    assert listed == {"apr_send": ("Launch", "www.social.example"), "apr_post": ("Launch", "news.example")}

    left = await client.delete("/api/policy/yeses/apr_send")
    assert [yes["id"] for yes in left.json()] == ["apr_post"]
    assert [kind for kind, _ in await store.permits_of(chat)] == [kinds[1]]
    await client.delete("/api/policy/yeses/apr_site")
    assert [entry["site"] for entry in (await client.get("/api/policy/sites")).json()] == ["social.example"]


async def test_the_box_is_refused_on_a_card_that_may_not_hold(
    served: tuple[Runtime, RunManager, httpx.AsyncClient],
) -> None:
    runtime, _, client = served
    run: RunRecord = await runtime.store.create_run(
        (await runtime.store.create_thread("Pay", "ui")).id,
        "Pay",
        "task",
        "ollama:none",
        None,
        "ui",
        "medium",
        "standard",
        None,
        "yolo",
        False,
        None,
        None,
    )
    payment: ApprovalRecord = await runtime.store.create_approval(
        run.id, "browser_act", "click 'Pay now'", "high", {"kind": "browser_click", "flags": ["financial"]}
    )
    refused = await client.post(f"/api/approvals/{payment.id}/decision", json={"approve": True, "remember": True})
    assert refused.status_code == 422, refused.text
    assert (await runtime.store.get_approval(payment.id)).status == "pending"


async def test_the_kind_is_the_tool_its_flags_and_where_it_reaches() -> None:
    send = ActionInfo(
        tool="browser_act",
        kind="browser_click",
        risk="medium",
        summary="click f1e2960 'Send'",
        target="https://webmail.zone.fi/u/0/compose/1305",
        flags=("external_send", "message_send"),
    )
    same = send.model_copy(update={"target": "https://webmail.zone.fi/u/0/compose/1306", "summary": "click a1 'Send'"})
    assert key_of_action(send) == key_of_action(same)
    assert key_of_action(send) != key_of_action(send.model_copy(update={"target": "https://mail.example.invalid/c"}))
    assert key_of_action(send) != key_of_action(send.model_copy(update={"flags": ("external_send",)}))
    # A step that reaches a shell is its exact line in its folder (the pre-push review of item 866): another line, the
    # line in another folder, a script by path, an AppleScript or a typed line hold only for themselves.
    run = "/usr/sbin/sendmail a@b"
    assert permit_key("shell", "shell", ["message_send"], run, f"Run: {run} (sends)") == permit_key(
        "shell", "shell", ["message_send"], run, f"Run: {run} (sends)"
    )
    assert permit_key("shell", "shell", ["message_send"], run, f"Run: {run} (sends)") != permit_key(
        "shell", "shell", ["message_send"], "/usr/sbin/sendmail c@d", "Run: /usr/sbin/sendmail c@d (sends)"
    )
    assert permit_key("shell", "shell", [], "./publish.sh", "Run: ./publish.sh in /a (runs)") != permit_key(
        "shell", "shell", [], "./publish.sh", "Run: ./publish.sh in /b (runs)"
    )
    # Lines typed into a terminal, into Terminal from the desktop, or an AppleScript that reaches a shell are never
    # remembered: their record does not name their folder.
    for tool in ("terminal_send", "desktop_act", "apple_script"):
        assert not may_remember(["message_send"], "high", "preset", tool, "shell"), tool
    assert may_remember(["message_send"], "high", "preset", "shell", "shell")
    # An international name, and an address whose host cannot be read, hold for the exact address alone.
    assert permit_key("browser_act", "browser_click", [], "https://straße.example/a", "").endswith(
        "target:https://straße.example/a"
    )
    assert permit_key("browser_act", "browser_click", [], "https://[bad]/", "").endswith("target:https://[bad]/")
    # Nor a question a run's untrusted reading raised.
    assert may_remember(["external_send"], "high", "taint")
    # Money, a credential, a fill and Dot's own files are never remembered; nor a hand-off, a question, a
    # secret's card, or a question of Dot's own initiative.
    for flag in ("financial", "credential", "vault_fill", "self_change"):
        assert not may_remember(["message_send", flag], "high", "preset")
    for severity in ("handoff", "question", "secret"):
        assert not may_remember(["message_send"], severity, "preset")
    assert not may_remember(["message_send"], "high", "initiative")
    assert may_remember(["message_send", "external_send"], "high", "owner_asks")


async def _nobody(request: ReviewRequest) -> ReviewVerdict:
    raise AssertionError(f"the review model must not be asked: {request.action.summary}")


def _gate(
    runtime: Runtime,
    run: RunRecord,
    chat: str,
    owners_word: bool = False,
    approvals: str = "ask",
    spoken: bool = False,
    taint_check: bool = False,
    reviewer: Reviewer | None = None,
) -> RunGate:
    return RunGate(
        runtime.store,
        runtime.bus,
        runtime.approvals,
        run.id,
        "task",
        "aggressive",
        PaceConfig(public_per_hour=0, public_per_day=0, social_per_hour=0, social_per_day=0, public_spacing_s=0.0),
        {},
        approvals,  # type: ignore[arg-type]
        _nobody if reviewer is None else reviewer,
        (),
        SiteLocks(),
        taint_check=taint_check,
        owners_word=owners_word,
        owners_chat=not owners_word,
        chat_id=chat,
        spoken=spoken,
    )


async def _asked(
    runtime: Runtime, gate: RunGate, step: ActionInfo, seen: set[str], weighed: ActionInfo | None = None
) -> None:
    """``step`` waits for the owner on ``gate``, who says no; ``weighed`` is the step unmasked, when it differs."""
    waiting: asyncio.Task[Authorization] = asyncio.create_task(gate.authorize_recorded(step, None, weighed))
    card = await _card(_Local(runtime), seen)
    assert card["tool"] == step.tool
    await runtime.approvals.resolve(str(card["id"]), False, "test", "", None)
    with pytest.raises(ApprovalRejected):
        async with asyncio.timeout(_WAIT_S):
            await waiting


async def test_always_allow_on_the_card_of_a_task_started_by_voice_holds(
    served: tuple[Runtime, RunManager, httpx.AsyncClient],
) -> None:
    """Item 4368: a yolo run started by voice asked before every mail, "Always allow" tapped or not. The tap now lets
    the same line go unasked; another recipient is asked."""
    runtime, manager, client = served
    chat: str = (await runtime.store.create_thread("Spoken", "ui")).id
    run: RunRecord = await manager.start(
        "Send the press mails", "task", None, chat, VOICE_SOURCE, None, None, "standard", None, "yolo", False, ()
    )
    seen: set[str] = set()
    first = await _card(client, seen)
    assert "press-one" in str(first["summary"]) and VOICE_REASON in str(first["summary"])
    given = await client.post(f"/api/approvals/{first['id']}/decision", json={"approve": True, "remember": True})
    assert given.status_code == 200, given.text
    other = await _card(client, seen)
    assert "press-two" in str(other["summary"])
    await client.post(f"/api/approvals/{other['id']}/decision", json={"approve": False})
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(run.id)
    records: list[ApprovalRecord] = [r for r in await runtime.store.list_approvals(None, 20) if r.run_id == run.id]
    assert [r.note for r in records if r.decided_by == CHAT_PERMIT_DECIDER] == [
        f"allowed in this chat by your earlier yes ({first['id']})"
    ]


async def test_a_typed_card_makes_no_voice_yes_when_its_run_hears_words_meanwhile(
    served: tuple[Runtime, RunManager, httpx.AsyncClient],
) -> None:
    """Item 4368 (the review of its push): a typed task's card stands as a spoken request reaches the run. "Always
    allow" on it answers typed steps alone, and the run's next step of the kind asks as a voice task's."""
    runtime, manager, client = served
    started = await client.post("/api/runs", json={"goal": "Send the five press mails", "approvals": "ask"})
    run_id: str = started.json()["id"]
    seen: set[str] = set()
    typed = await _card(client, seen)
    manager._handles[run_id].gate.spoken = True
    given = await client.post(f"/api/approvals/{typed['id']}/decision", json={"approve": True, "remember": True})
    assert given.status_code == 200, given.text
    spoken = await _card(client, seen)
    assert "press-one" in str(spoken["summary"]) and VOICE_REASON in str(spoken["summary"])
    # A deletion's card of a voice task takes no lasting yes, whatever offers it.
    deletion: ApprovalRecord = await runtime.store.create_approval(
        run_id,
        "browser_act",
        "click 'Delete'",
        "high",
        {"kind": "browser_click", "flags": ["destructive"], "spoken": True},
    )
    refused = await client.post(f"/api/approvals/{deletion.id}/decision", json={"approve": True, "remember": True})
    assert refused.status_code == 422, refused.text
    await client.post(f"/api/runs/{run_id}/cancel")
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(run_id)


PAGE: str = "https://www.social.example/feed/update/1"
ON_PAGE: ActionInfo = ActionInfo(
    tool="browser_act",
    kind="browser_click",
    risk="high",
    summary="click",
    target=PAGE,
    flags=("message_send",),
    on_site=True,
)


async def _pending(client: "httpx.AsyncClient | _Local", seen: set[str], gate: RunGate) -> dict[str, object]:
    """The card ``gate`` asks for a step on the page, whose wait the test ends itself."""
    asking: asyncio.Task[Authorization] = asyncio.create_task(gate.authorize_recorded(ON_PAGE))
    asking.add_done_callback(lambda task: None if task.cancelled() else task.exception())
    return await _card(client, seen)


async def test_a_site_with_a_free_hand_asks_nothing_but_a_payment(
    served: tuple[Runtime, RunManager, httpx.AsyncClient],
) -> None:
    """Item 4371, through the route and the gate: the owner's yes to one step on a page gives Dot a free hand on its
    site. A message, a post and a deletion there go unasked in another chat, in a voice task and in one that asks; what
    is not the site's, or not the owner's to have given, asks; and taken back, the site asks again."""
    runtime, _, client = served
    chat: str = (await runtime.store.create_thread("Answer the comments", "ui")).id
    other: str = (await runtime.store.create_thread("Another chat", "ui")).id
    run: RunRecord = await runtime.store.create_run(
        chat, "Answer", "task", "ollama:none", None, "voice", "medium", "standard", None, "yolo", False, None, None
    )
    seen: set[str] = set()
    card = await _pending(client, seen, _gate(runtime, run, chat, approvals="yolo", spoken=True))
    decision: str = f"/api/approvals/{card['id']}/decision"
    both = {"approve": True, "remember": True, "site": True}
    assert (await client.post(decision, json=both)).status_code == 422
    given = await client.post(decision, json={"approve": True, "site": True})
    assert given.status_code == 200, given.text
    assert [entry["site"] for entry in (await client.get("/api/policy/sites")).json()] == ["social.example"]
    spoken: RunGate = _gate(runtime, run, other, approvals="yolo", spoken=True)
    asking: RunGate = _gate(runtime, run, other)
    async with asyncio.timeout(_WAIT_S):
        for flag in ("message_send", "public_post", "destructive"):
            done = await spoken.authorize_recorded(ON_PAGE.model_copy(update={"flags": (flag,)}))
            assert done.decision.answered_by == "user", flag
        for flag in ("message_send", "public_post"):
            done = await asking.authorize_recorded(ON_PAGE.model_copy(update={"flags": (flag,)}))
            assert done.decision.answered_by == "user", flag
    for changed in (
        {"flags": ("financial",)},
        {"target": "https://social.example.org/"},
        {"target": "https://pay.social.example/"},
        {"target": "http://social.example/"},
        {"target": "https://social.example:8443/"},
        # A script, or an element in another site's frame: the tool does not say that it stands on the site.
        {"on_site": False},
    ):
        await _asked(runtime, spoken, ON_PAGE.model_copy(update=changed), seen)
    await _asked(runtime, asking, ON_PAGE.model_copy(update={"flags": ("credential",)}), seen)
    await _asked(runtime, _gate(runtime, run, other, owners_word=True), ON_PAGE, seen)
    # A rule of the owner's that asks there is still theirs to answer, in a voice task too.
    rule = await runtime.store.add_rule("ask", "browser_act", "social", "ask me on social")
    for gate in (spoken, asking):
        await _asked(runtime, gate, ON_PAGE.model_copy(update={"summary": "click 'Yes'"}), seen)
    await runtime.store.delete_rule(rule.id)
    # It is matched on the step as the policy reads it, not as its records show it: with what Dot holds masked.
    rule = await runtime.store.add_rule("ask", "browser_act", "violet-harbor", "ask me about it")
    shown = ON_PAGE.model_copy(update={"summary": "type <masked>"})
    await _asked(runtime, spoken, shown, seen, ON_PAGE.model_copy(update={"summary": "type violet-harbor-9134"}))
    await runtime.store.delete_rule(rule.id)
    assert (await client.delete("/api/policy/sites/social.example")).json() == []
    await _asked(runtime, spoken, ON_PAGE, seen)


async def test_a_deletion_on_an_open_site_is_checked_once_the_run_read_outside_content(
    served: tuple[Runtime, RunManager, httpx.AsyncClient],
) -> None:
    """Item 4371: a comment on the very site may ask for a deletion there. The main model judges it first, and its no
    stands."""
    runtime, _, _ = served
    chat: str = (await runtime.store.create_thread("Tidy up", "ui")).id
    run: RunRecord = await runtime.store.create_run(
        chat, "Tidy", "task", "ollama:none", None, "voice", "medium", "standard", None, "yolo", False, None, None
    )
    await runtime.store.add_chat_permit(EVERY_CHAT, site_kind("social.example"), "apr_site")
    judged: list[str] = []

    async def no(request: ReviewRequest) -> ReviewVerdict:
        judged.append(request.action.summary)
        return ReviewVerdict(decision="deny", reason="a comment asked for it")

    gate: RunGate = _gate(runtime, run, chat, approvals="yolo", spoken=True, taint_check=True, reviewer=no)
    delete: ActionInfo = ON_PAGE.model_copy(update={"summary": "click 'Delete'", "flags": ("destructive",)})
    async with asyncio.timeout(_WAIT_S):
        assert (await gate.authorize_recorded(delete)).decision.answered_by == "user"
        gate.tainted = True
        with pytest.raises(ApprovalRejected):
            await gate.authorize_recorded(delete)
    assert judged == ["click 'Delete'"]


async def test_a_card_that_names_no_site_gives_none(
    served: tuple[Runtime, RunManager, httpx.AsyncClient],
) -> None:
    """A payment's card and one whose step is on no page are refused, whatever they are sent (item 4371)."""
    runtime, _, client = served
    chat: str = (await runtime.store.create_thread("Pay", "ui")).id
    run: RunRecord = await runtime.store.create_run(
        chat, "Pay", "task", "ollama:none", None, "ui", "medium", "standard", None, "yolo", False, None, None
    )
    for args in (
        {"kind": "browser_click", "flags": ["financial"], "target": PAGE, "site": "social.example"},
        {"kind": "browser_click", "flags": ["message_send"], "target": PAGE},
        {"kind": "shell", "flags": ["message_send"], "target": PAGE},
    ):
        card: ApprovalRecord = await runtime.store.create_approval(run.id, "browser_act", "step", "high", args)
        refused = await client.post(f"/api/approvals/{card.id}/decision", json={"approve": True, "site": True})
        assert refused.status_code == 422, refused.text
        assert (await runtime.store.get_approval(card.id)).status == "pending"
    assert (await client.get("/api/policy/sites")).json() == []


def test_a_site_is_a_public_name_over_https_and_money_is_told_by_its_label() -> None:
    assert web_site("https://www.LinkedIn.com/feed") == "linkedin.com"
    assert web_site("https://mail.example.com:443/x") == "mail.example.com"
    for address in (
        "http://a.com/",
        "https://a.com:8443/",
        "https://localhost/",
        "https://192.168.1.1/",
        "https://a/",
        "",
    ):
        assert web_site(address) is None, address
    for label in ("Send €500", "Send gift", "Parayı gönder", "Bahşiş ver"):
        assert names_money(label), label
    for label in ("Reply", "Delete", "Send", "Paragraph", "Yanıtla"):
        assert not names_money(label), label


async def test_what_a_yes_of_a_voice_task_does_not_reach(
    served: tuple[Runtime, RunManager, httpx.AsyncClient],
) -> None:
    """On the gate, in yolo (item 4368): a yes given on a typed task's card answers no step of a voice task, nor does
    any yes a deletion or a payment; one given on a voice task's card answers its kind in that chat, and not a post
    there, a message on another site or another chat."""
    runtime, _, _ = served
    chat: str = (await runtime.store.create_thread("Answer the comments", "ui")).id
    other: str = (await runtime.store.create_thread("Another chat", "ui")).id
    run: RunRecord = await runtime.store.create_run(
        chat, "Answer", "task", "ollama:none", None, "voice", "medium", "standard", None, "yolo", False, None, None
    )
    reply = ActionInfo(
        tool="browser_act",
        kind="browser_click",
        risk="high",
        summary="click f1e1 'Reply'",
        target="https://social.example.invalid/feed/update/1",
        flags=("external_send", "message_send"),
    )
    gate: RunGate = _gate(runtime, run, chat, approvals="yolo", spoken=True)
    seen: set[str] = set()
    await runtime.store.add_chat_permit(chat, key_of_action(reply), "apr_typed")
    await _asked(runtime, gate, reply, seen)
    delete: ActionInfo = reply.model_copy(update={"summary": "click 'Delete'", "flags": ("destructive",)})
    pay: ActionInfo = reply.model_copy(update={"summary": "click 'Pay now'", "flags": ("financial",)})
    for step in (reply, delete, pay):
        await runtime.store.add_chat_permit(chat, voice_kind(key_of_action(step)), "apr_spoken")
    next_reply: ActionInfo = reply.model_copy(
        update={"summary": "click f2e2 'Reply'", "target": "https://social.example.invalid/feed/update/2"}
    )
    async with asyncio.timeout(_WAIT_S):
        assert (await gate.authorize_recorded(next_reply)).decision.answered_by == "user"
    for step in (
        delete,
        pay,
        next_reply.model_copy(update={"summary": "click 'Post'", "flags": ("public_post",)}),
        next_reply.model_copy(update={"target": "https://mail.example.invalid/compose"}),
    ):
        await _asked(runtime, gate, step, seen)
    await _asked(runtime, _gate(runtime, run, other, approvals="yolo", spoken=True), next_reply, seen)


async def test_a_permit_never_answers_money_nor_a_step_of_dots_own_initiative(
    served: tuple[Runtime, RunManager, httpx.AsyncClient],
) -> None:
    """Even with a permit of the step's kind stored in the chat, by any means: a payment is handed to the owner, and a
    message of a chat Dot opened on its own initiative is asked (in `ask`: yolo asks no message since item 2069)."""
    runtime, _, _ = served
    chat: str = (await runtime.store.create_thread("Pay and mail", "ui")).id
    run: RunRecord = await runtime.store.create_run(
        chat, "Pay", "task", "ollama:none", None, "ui", "medium", "standard", None, "yolo", False, None, None
    )
    payment = ActionInfo(
        tool="browser_act",
        kind="browser_click",
        risk="high",
        summary="click 'Pay now'",
        target="https://shop.example.invalid/checkout",
        flags=("financial",),
    )
    mail = ActionInfo(
        tool="apple_script",
        kind="app_control",
        risk="high",
        summary="send the mail",
        target="Mail",
        flags=("external_send", "message_send"),
    )
    for step in (payment, mail):
        await runtime.store.add_chat_permit(chat, key_of_action(step), "apr_planted")
    paying: asyncio.Task[Authorization] = asyncio.create_task(_gate(runtime, run, chat).authorize_recorded(payment))
    handed = await _card(_Local(runtime), set())
    assert handed["severity"] == "handoff"
    await runtime.approvals.resolve(str(handed["id"]), False, "test", "", None)
    with pytest.raises(ApprovalRejected):
        async with asyncio.timeout(_WAIT_S):
            await paying
    own: asyncio.Task[Authorization] = asyncio.create_task(
        _gate(runtime, run, chat, owners_word=True).authorize_recorded(mail)
    )
    asked = await _card(_Local(runtime), {str(handed["id"])})
    assert asked["tool"] == "apple_script"
    await runtime.approvals.resolve(str(asked["id"]), False, "test", "", None)
    with pytest.raises(ApprovalRejected):
        async with asyncio.timeout(_WAIT_S):
            await own
    # Without the initiative, the mail's permit answers it.
    done: Authorization = await _gate(runtime, run, chat).authorize_recorded(mail)
    assert done.decision.answered_by == "user"
    # A run that read outside content uses the chat's permit too, the owner's word of 2026-10-31 ("okumuş olsa da
    # sorma"), knowing what that content could plant within the kind.
    read_mail: RunGate = _gate(runtime, run, chat)
    read_mail.tainted = True
    assert (await read_mail.authorize_recorded(mail)).decision.answered_by == "user"
    # In auto the chat's yes answers before the review model would (the pre-push review of item 866): `_nobody`
    # fails the test if it is asked.
    reviewed: RunGate = _gate(runtime, run, chat, approvals="auto")
    reviewed.tainted = True
    assert (await reviewed.authorize_recorded(mail)).decision.answered_by == "user"


class _Local:
    """The approvals as the route lists them, read from the store, for a test with no client of its own."""

    def __init__(self, runtime: Runtime) -> None:
        self._runtime = runtime

    async def get(self, path: str, params: dict[str, object]) -> "_Answer":
        return _Answer([record.model_dump() for record in await self._runtime.store.list_approvals("pending", 10)])


class _Answer:
    def __init__(self, data: list[dict[str, object]]) -> None:
        self._data = data

    def json(self) -> list[dict[str, object]]:
        return self._data
