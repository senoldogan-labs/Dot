"""The typed judge and the judge_items tool on Gemini's wire, against a local stand-in that answers as the Gemini
Decision 2 API documents (``POST /v1beta/decisions``, the key in ``x-goog-api-key``, Noul and Score answers, 400 for a
body it rejects): a click
on a control no pattern knows gets the flag the judge finds while a known one is left to the patterns, a refused key
makes the judge unavailable for the cooldown until a new key, judge_items ranks a list with one question per item in one
request, and a rejected request is an error event that pauses nothing. A real headless Chrome is used; no model is
called.
"""

import asyncio
import json
import re
import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import pytest_asyncio
from pydantic import JsonValue

from dotagent.agent.gate import RunGate
from dotagent.agent.judge import (
    CLAIM_QUESTION,
    JUDGE_ERROR_EVENT,
    JUDGE_UNAVAILABLE_EVENT,
    ClickFacts,
    ClickJudgment,
    GeminiJudge,
    JudgeService,
)
from dotagent.agent.manager import RunManager
from dotagent.agent.owner_words import typed_words
from dotagent.agent.review import GOAL_TOOL, ReviewRequest, ReviewVerdict
from dotagent.agent.stepmodel import STEP_ROUTED_EVENT
from dotagent.agent.verify import new_facts
from dotagent.config import JudgeConfig, load_config
from dotagent.core.errors import ProviderCreditError, ProviderQuotaError
from dotagent.core.paths import workspace_dir
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.policy.types import ActionInfo
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.store.models import ApprovalMode, EventRecord, RunRecord, ThreadRecord
from dotagent.tools.base import PreparedCall, ToolResult
from dotagent.tools.context import ToolContext
from dotagent.tools.judge_items import JUDGE_ITEMS_TOOL
from dotagent.tools.meta import FINISH_TOOL

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

GOAL: str = "Grow the list of leads to 50."
KEY: str = "stand-in-key"
KEY_ENV: str = "DOT_TEST_GEMINI_KEY"
REFUSED_ENV: str = "DOT_TEST_GEMINI_REFUSED_KEY"
# The probability of yes the stand-in gives, by the label of the control and the question; anything else gets 0.05.
_YES: dict[str, dict[str, float]] = {"Boost": {"public_post": 0.95}}
_CLAIM_PROBABILITY: float = 0.1
# The stand-in finds a candidate of judge_items on topic when its text has this word; a question with this mark is a
# body it rejects, as Gemini does with HTTP 400.
_TOPIC: str = "python"
_REJECTED: str = "[reject]"
_LEVELS: tuple[str, ...] = ("unrelated", "mentions Python in passing", "about Python")
# The models of the step router in the scripted runs: the scripted provider answers under any model name.
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
HELPER_MODEL: str = f"{_PROVIDER}:helper-scripted"
_PAGE: bytes = b"""<!doctype html><title>Timeline</title><h1>Timeline</h1><p>A post worth sharing.</p>
<button type="button">Boost</button> <button type="button">Post</button> <a href="/next">Next page</a>
<a href="/posted">Posted</a> <a href="/login">Sign in</a> <a href="/error">Broken</a>"""
# The pages a click can land on, judged after a browser_act that names what it expects: a posted reply, a login wall and
# an error page.
_PAGES: dict[str, bytes] = {
    "/next": b"<!doctype html><p>Next</p>",
    "/posted": b"<!doctype html><title>Timeline</title><h1>Timeline</h1><p>Your reply was posted.</p>"
    b"<p>Reply by @dot: uv locks per platform.</p>",
    "/login": b"<!doctype html><title>Sign in</title><h1>Sign in to Timeline</h1><form><label>Username <input></label>"
    b"<label>Password <input type=password></label><button>Sign in</button></form>",
    "/error": b"<!doctype html><title>Error</title><h1>Something went wrong</h1><p>Error 500. Try again later.</p>",
}


class _Service(ThreadingHTTPServer):
    """The fixture page and a stand-in for Gemini's API, which keeps the path, the key header and the body of every
    request it receives."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.requests: list[tuple[str, str, JsonObject]] = []

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


def _candidate(state: JsonValue, question: str) -> str | None:
    candidates: JsonValue = state.get("candidates") if isinstance(state, dict) else None
    text: JsonValue = candidates.get(question) if isinstance(candidates, dict) else None
    return text if isinstance(text, str) else None


def _page_answer(state: dict[str, JsonValue], question: str) -> float:
    """The page check's stand-in: the expectation shows when its words are on the page; a sign-in, a CAPTCHA or an
    error in the text makes the wall, the puzzle or the error page."""
    page: JsonValue = state["page"]
    assert isinstance(page, dict)
    text: str = str(page["text"]).lower()
    if question == "expected":
        return 0.9 if all(word in text for word in str(state["expected"]).lower().split()) else 0.1
    if question == "login_wall":
        return 0.95 if "sign in" in text else 0.05
    if question == "captcha":
        return 0.9 if "captcha" in text else 0.05
    return 0.9 if "error" in text else 0.05


def _choice(state: JsonValue, criteria: dict[str, JsonValue]) -> JsonObject:
    """The stand-in's choices. Over the models of a step (the options hold ``main``) it reads a marker in the last
    result, ``ROUTE:helper``, and gives that option 0.9, else ``main``; over anything else it picks
    the longest option, with probabilities that follow the lengths."""
    if "main" in criteria and isinstance(state, dict):
        marker: str = str(state.get("last_result", ""))
        best: str = "helper" if "ROUTE:helper" in marker and "helper" in criteria else "main"
        rest: float = 0.1 / max(1, len(criteria) - 1)
        probabilities: dict[str, float] = {option: (0.9 if option == best else rest) for option in criteria}
        return {"type": "choice", "choice": best, "confidence": 0.9, "probabilities": probabilities}
    lengths: dict[str, int] = {option: len(str(text)) for option, text in criteria.items()}
    total: int = sum(lengths.values())
    by_length: dict[str, float] = {option: length / total for option, length in lengths.items()}
    longest: str = max(lengths, key=lengths.__getitem__)
    return {"type": "choice", "choice": longest, "confidence": by_length[longest], "probabilities": by_length}


def _answer(state: JsonValue, question: str) -> float:
    if question == "targets_reached":
        return _CLAIM_PROBABILITY
    if isinstance(state, dict) and isinstance(state.get("page"), dict):
        return _page_answer(state, question)
    candidate: str | None = _candidate(state, question)
    if candidate is not None:
        return 0.9 if _TOPIC in candidate.lower() else 0.1
    control: JsonValue = state.get("control") if isinstance(state, dict) else None
    label: JsonValue = control.get("label") if isinstance(control, dict) else None
    return _YES.get(label, {}).get(question, 0.05) if isinstance(label, str) else 0.05


def _score(state: JsonValue, question: str, criteria: list[str]) -> JsonObject:
    candidate: str | None = _candidate(state, question)
    on_topic: bool = candidate is not None and _TOPIC in candidate.lower()
    weights: list[float] = [0.1, 0.1, 0.8] if on_topic else [0.7, 0.3, 0.0]
    return {
        "type": "score",
        "score": sum(level * weight for level, weight in enumerate(weights)),
        "confidence": max(weights),
        "legend": {str(level): text for level, text in enumerate(criteria)},
        "probabilities": {str(level): weight for level, weight in enumerate(weights)},
    }


class _Handler(BaseHTTPRequestHandler):
    server: _Service

    def do_GET(self) -> None:
        path: str = self.path.partition("?")[0]
        page: bytes = _PAGE if path == "/" else _PAGES.get(path, b"<!doctype html><p>Nothing here</p>")
        self._send(200, "text/html; charset=utf-8", page)

    def do_POST(self) -> None:
        body: JsonObject = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        api_key: str = self.headers.get("x-goog-api-key", "")
        self.server.requests.append((self.path, api_key, body))
        if api_key != KEY:
            # As Google itself answers a key it does not know (measured, item 3191): HTTP 400, not 401, with the
            # API_KEY_INVALID reason the classification reads — so this stand-in proves the real wire pauses the
            # judge, and fails if that branch goes (item 3996).
            refused: bytes = json.dumps(
                {
                    "error": {
                        "code": 400,
                        "message": "API key not valid. Please pass a valid API key.",
                        "status": "INVALID_ARGUMENT",
                        "details": [{"reason": "API_KEY_INVALID"}],
                    }
                }
            ).encode()
            self._send(400, "application/json", refused)
            return
        state: JsonValue = json.loads(str(body["input"]))
        questions: JsonValue = body["questions"]
        assert isinstance(questions, dict)
        if any(isinstance(spec, dict) and _REJECTED in str(spec["instructions"]) for spec in questions.values()):
            detail: bytes = json.dumps({"error": {"code": 400, "message": "rejected"}}).encode()
            self._send(400, "application/json", detail)
            return
        answers: JsonObject = {}
        for question, spec in questions.items():
            assert isinstance(spec, dict)
            if spec["type"] == "score":
                criteria: JsonValue = spec["criteria"]
                assert isinstance(criteria, list) and all(isinstance(level, str) for level in criteria)
                answers[question] = _score(state, question, [str(level) for level in criteria])
            elif spec["type"] == "choice":
                options: JsonValue = spec["criteria"]
                assert isinstance(options, dict)
                answers[question] = _choice(state, options)
            else:
                answers[question] = {"type": "noul", "noul": _answer(state, question)}
        reply: JsonObject = {
            "model": "gemini-decision-2",
            "answers": answers,
            "usage": {"input_tokens": 40, "output_tokens": 4},
        }
        self._send(200, "application/json", json.dumps(reply).encode())

    def _send(self, status: int, kind: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


class _Recorder:
    """The scripted model under any name, registered once for the module: each run sets the ``script`` it plays, and
    the recorder keeps the model name of every request."""

    def __init__(self) -> None:
        self.script: ScriptedProvider | None = None
        self.models: list[str] = []

    @property
    def name(self) -> str:
        return _PROVIDER

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        assert self.script is not None, "the test did not set a script"
        self.models.append(request.model)
        return await self.script.complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return await ScriptedProvider(_PROVIDER, ()).model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await ScriptedProvider(_PROVIDER, ()).list_models()

    async def aclose(self) -> None:
        return None


MODEL: _Recorder = _Recorder()


@pytest.fixture(scope="module")
def service() -> Iterator[_Service]:
    server: _Service = _Service()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(service: _Service, tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n'
        f'helpers = ["{HELPER_MODEL}"]\n\n[judge]\nprovider = "gemini"\n'
        f'base_url = "{service.base}"\napi_key_env = "{KEY_ENV}"\nitems_per_request = 3\n\n'
        "[agent]\ngoal_mode = false\nstep_router = true",
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    # Both keys come from the environment, so no lookup reaches the Keychain.
    patch.setenv(KEY_ENV, KEY)
    patch.setenv(REFUSED_ENV, "a-key-the-stand-in-refuses")
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(_PROVIDER, MODEL)
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


async def _nobody(request: ReviewRequest) -> ReviewVerdict:
    raise AssertionError(f"the review model must not be asked about this: {request.action.summary}")


async def _context(runtime: Runtime) -> ToolContext:
    """A run in the store and the context its tools get."""
    return await _context_in(runtime, "ask")


async def _context_in(runtime: Runtime, approvals: ApprovalMode) -> ToolContext:
    thread: ThreadRecord = await runtime.store.create_thread("typed judge", "test")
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
        approvals,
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
        approvals=approvals,
        questions="wait",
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
            approvals,
            _nobody,
            typed_words(GOAL),
            runtime.site_locks,
        ),
        cancel=asyncio.Event(),
        output_chars=runtime.config.agent.tool_output_chars,
        facts=new_facts,
    )


async def _classified(ctx: ToolContext, name: str, arguments: JsonObject) -> ActionInfo:
    prepared: PreparedCall = await ctx.runtime.registry.tools[name].prepare(arguments, ctx)
    return prepared.action


def _ref(snapshot: str, role: str, name: str) -> str:
    match: re.Match[str] | None = re.search(rf'{role} "{name}"[^\n]*?\[ref=([^\]]+)\]', snapshot)
    assert match is not None, (role, name, snapshot)
    return match.group(1)


async def test_a_click_no_pattern_knows_gets_the_flag_the_judge_finds_and_a_known_one_is_left_to_the_patterns(
    runtime: Runtime, service: _Service
) -> None:
    ctx: ToolContext = await _context(runtime)
    opened: PreparedCall = await runtime.registry.tools["browser_open"].prepare(
        {"url": f"{service.base}/?session=stand-in-session#top"}, ctx
    )
    page: ToolResult = await opened.run(ctx)
    refs: dict[str, str] = {
        name: _ref(page.text, role, name)
        for role, name in (("button", "Boost"), ("button", "Post"), ("link", "Next page"))
    }
    before: int = len(service.requests)
    boost: ActionInfo = await _classified(ctx, "browser_act", {"steps": [{"action": "click", "ref": refs["Boost"]}]})
    following: ActionInfo = await _classified(
        ctx, "browser_act", {"steps": [{"action": "click", "ref": refs["Next page"]}]}
    )
    asked: list[tuple[str, str, JsonObject]] = service.requests[before:]
    post: ActionInfo = await _classified(ctx, "browser_act", {"steps": [{"action": "click", "ref": refs["Post"]}]})
    assert (boost.risk, boost.flags) == ("medium", ("public_post",))
    assert boost.summary.endswith("(judge: public_post 0.95)"), boost.summary
    assert (following.risk, following.flags) == ("low", ())
    assert "judge" not in following.summary
    # The label a pattern knows is the patterns' alone: no third request.
    assert (post.flags, len(service.requests)) == (("public_post",), before + 2)
    path, api_key, body = asked[0]
    assert (path, api_key, body["model"]) == ("/v1beta/decisions", KEY, runtime.config.judge.model)
    # The page's query and fragment stay home.
    assert json.loads(str(body["input"])) == {
        "control": {"label": "Boost", "role": "button"},
        "page": f"{service.base}/",
    }
    questions: JsonValue = body["questions"]
    assert isinstance(questions, dict)
    assert set(questions) == {"public_post", "external_send", "financial", "destructive"}
    assert all(isinstance(question, dict) and question["type"] == "noul" for question in questions.values())


async def test_a_refused_key_makes_the_judge_unavailable_for_the_cooldown_until_a_new_key(
    runtime: Runtime, service: _Service
) -> None:
    ctx: ToolContext = await _context(runtime)
    config: JudgeConfig = runtime.config.judge.model_copy(update={"api_key_env": REFUSED_ENV})
    judge: GeminiJudge = GeminiJudge(JudgeService(config, 600.0, runtime.bus), config)
    facts: ClickFacts = ClickFacts(label="Boost", role="button", url=f"{service.base}/")
    before: int = len(service.requests)
    try:
        first: ClickJudgment = await judge.judge_click(facts, ctx.run_id)
        second: ClickJudgment = await judge.judge_click(facts, ctx.run_id)
        while_paused: int = len(service.requests) - before
        # A key saved or removed in Settings retires the judge's connection and ends the pause.
        await judge.retire()
        third: ClickJudgment = await judge.judge_click(facts, ctx.run_id)
    finally:
        await judge.aclose()
    events: list[EventRecord] = await runtime.store.events_of_kind(ctx.run_id, JUDGE_UNAVAILABLE_EVENT, 10)
    assert first == second == third == ClickJudgment(reasons=(), note="judge off")
    # A refused key is not retried, and nothing is asked while the judge is unavailable.
    assert (while_paused, len(service.requests) - before) == (1, 2)
    assert [event.data["reason"] for event in events] == ["key refused", "key refused"]
    assert all(str(event.data["error"]).startswith("provider answered HTTP 400") for event in events)


@pytest.mark.parametrize(
    "refusal",
    [
        ProviderQuotaError("not included in the plan", 402, None, {}),
        ProviderCreditError("Your prepayment credits are depleted.", 402, None, {}, None),
    ],
    ids=["not-in-the-plan", "spent-credit"],
)
async def test_a_judge_nobody_pays_for_pauses_without_a_line_in_the_chat(
    runtime: Runtime, refusal: ProviderQuotaError
) -> None:
    """Items 4304 and 4487: it fails the same way after each pause, until the owner pays."""
    ctx: ToolContext = await _context(runtime)
    service: JudgeService = JudgeService(runtime.config.judge, 600.0, runtime.bus)
    await service._failed(refusal, ctx.run_id, {}, 1)
    assert service.unavailable()
    assert await runtime.store.events_of_kind(ctx.run_id, JUDGE_UNAVAILABLE_EVENT, 10) == []


_POSTS: list[JsonObject] = [
    {"id": "p1", "text": "uv 0.5 ships a lockfile format that replaces requirements.txt (Python)"},
    {"id": "p2", "text": "My cat learned to open the fridge"},
    {"id": "p3", "text": "Why Python wheels beat sdists: a packaging story"},
    {"id": "p4", "text": "Weekend hike photos from the Alps"},
]


async def test_judge_items_ranks_a_list_with_one_question_per_item_in_requests_of_the_configured_size(
    runtime: Runtime, service: _Service
) -> None:
    ctx: ToolContext = await _context(runtime)
    before: int = len(service.requests)
    question: str = "Is this post about Python?"
    prepared: PreparedCall = await runtime.registry.tools[JUDGE_ITEMS_TOOL].prepare(
        {"question": question, "items": _POSTS}, ctx
    )
    assert (prepared.action.kind, prepared.action.risk, prepared.action.flags) == ("network", "low", ())
    assert prepared.action.summary == f"Judge 4 items with Gemini: {question}"
    result: ToolResult = await prepared.run(ctx)
    assert not result.is_error
    lines: list[str] = result.text.splitlines()
    # Four items at three per request: two requests, the on-topic posts first.
    assert lines[0] == f"4 items judged on “{question}” in 2 requests; the probability of yes, the likeliest yes first:"
    assert [line.split()[1] for line in lines[1:]] == ["p1", "p3", "p2", "p4"]
    assert lines[1] == "1. p1 0.90 — uv 0.5 ships a lockfile format that replaces requirements.t…"
    assert len(service.requests) == before + 2
    path, api_key, body = service.requests[before]
    assert (path, api_key, body["model"]) == ("/v1beta/decisions", KEY, runtime.config.judge.model)
    assert json.loads(str(body["input"])) == {"candidates": {post["id"]: post["text"] for post in _POSTS[:3]}}
    questions: JsonValue = body["questions"]
    assert isinstance(questions, dict) and list(questions) == ["p1", "p2", "p3"]
    assert questions["p3"] == {"type": "noul", "instructions": f"About the candidate at `candidates.p3`: {question}"}
    _, _, second = service.requests[before + 1]
    assert json.loads(str(second["input"])) == {"candidates": {"p4": _POSTS[3]["text"]}}
    # With levels the same list is rated: a Score question per item, its criteria the levels, the likeliest named.
    rated: PreparedCall = await runtime.registry.tools[JUDGE_ITEMS_TOOL].prepare(
        {"question": "How much is this post about Python?", "items": _POSTS[:3], "levels": [*_LEVELS]}, ctx
    )
    scores: ToolResult = await rated.run(ctx)
    assert not scores.is_error
    scored: list[str] = scores.text.splitlines()
    assert scored[0].startswith(
        "3 items rated on “How much is this post about Python?” in 1 request; the expected level"
    )
    assert scored[1:] == [
        "1. p1 1.70 (about Python) — uv 0.5 ships a lockfile format that replaces requirements.t…",
        "2. p3 1.70 (about Python) — Why Python wheels beat sdists: a packaging story",
        "3. p2 0.30 (unrelated) — My cat learned to open the fridge",
    ]
    _, _, rated_body = service.requests[-1]
    rated_questions: JsonValue = rated_body["questions"]
    assert isinstance(rated_questions, dict)
    assert rated_questions["p2"] == {
        "type": "score",
        "instructions": "About the candidate at `candidates.p2`: How much is this post about Python?",
        "criteria": [*_LEVELS],
    }


async def test_a_request_gemini_rejects_is_an_error_event_and_pauses_neither_the_tool_nor_the_judge(
    runtime: Runtime, service: _Service
) -> None:
    ctx: ToolContext = await _context(runtime)
    rejected: PreparedCall = await runtime.registry.tools[JUDGE_ITEMS_TOOL].prepare(
        {"question": f"{_REJECTED} Is this about Python?", "items": _POSTS[:2]}, ctx
    )
    result: ToolResult = await rejected.run(ctx)
    assert result.is_error
    assert result.text.startswith("The service rejected the request or answered outside its reference"), result.text
    assert "HTTP 400" in result.text
    errors: list[EventRecord] = await runtime.store.events_of_kind(ctx.run_id, JUDGE_ERROR_EVENT, 10)
    paused: list[EventRecord] = await runtime.store.events_of_kind(ctx.run_id, JUDGE_UNAVAILABLE_EVENT, 10)
    assert len(errors) == 1 and paused == []
    assert str(errors[0].data["error"]).startswith("provider answered HTTP 400")
    # The next request goes out: the judge still answers, and so does the tool.
    before: int = len(service.requests)
    facts: ClickFacts = ClickFacts(label="Boost", role="button", url=f"{service.base}/")
    judgment: ClickJudgment = await runtime.judge.judge_click(facts, ctx.run_id)
    assert judgment.reasons == ("post",)
    again: PreparedCall = await runtime.registry.tools[JUDGE_ITEMS_TOOL].prepare(
        {"question": "Is this about Python?", "items": _POSTS[:2]}, ctx
    )
    assert not (await again.run(ctx)).is_error
    assert len(service.requests) == before + 2


async def _act(ctx: ToolContext, ref: str, expect: str | None) -> ToolResult:
    arguments: JsonObject = {"steps": [{"action": "click", "ref": ref}]}
    if expect is not None:
        arguments["expect"] = expect
    prepared: PreparedCall = await ctx.runtime.registry.tools["browser_act"].prepare(arguments, ctx)
    return await prepared.run(ctx)


async def _open(ctx: ToolContext, url: str) -> dict[str, str]:
    """The fixture page, opened, and the refs of its links."""
    opened: PreparedCall = await ctx.runtime.registry.tools["browser_open"].prepare({"url": url}, ctx)
    page: ToolResult = await opened.run(ctx)
    return {name: _ref(page.text, "link", name) for name in ("Posted", "Sign in", "Broken")}


async def test_an_action_that_names_what_it_expects_gets_the_judges_numbers_about_the_page_after_it(
    runtime: Runtime, service: _Service
) -> None:
    ctx: ToolContext = await _context(runtime)
    expect: str = "reply was posted"
    refs: dict[str, str] = await _open(ctx, f"{service.base}/")
    before: int = len(service.requests)
    posted: ToolResult = await _act(ctx, refs["Posted"], expect)
    first, rest = posted.text.split("\n", 1)
    assert first == (
        "Typed check of the page after the steps: what you expected shows 0.90; login wall 0.05, CAPTCHA 0.05, error "
        "page 0.05."
    )
    assert rest.startswith("Steps: 1 done, 0 failed, 0 skipped")
    # The link's label is not a click any pattern knows, so the judge was asked about it, then about the page.
    assert len(service.requests) == before + 2
    _, _, body = service.requests[-1]
    questions: JsonValue = body["questions"]
    assert isinstance(questions, dict) and list(questions) == ["expected", "login_wall", "captcha", "error_page"]
    state: JsonValue = json.loads(str(body["input"]))
    assert isinstance(state, dict) and state["expected"] == expect
    page: JsonValue = state["page"]
    assert isinstance(page, dict) and page["url"] == f"{service.base}/posted" and page["title"] == "Timeline"
    assert "Your reply was posted." in str(page["text"]) and "uv locks per platform" in str(page["text"])
    refs = await _open(ctx, f"{service.base}/")
    wall: ToolResult = await _act(ctx, refs["Sign in"], expect)
    assert wall.text.startswith(
        "Typed check of the page after the steps: what you expected shows 0.10; login wall 0.95, CAPTCHA 0.05, error "
        "page 0.05."
    )
    refs = await _open(ctx, f"{service.base}/")
    broken: ToolResult = await _act(ctx, refs["Broken"], expect)
    assert "login wall 0.05, CAPTCHA 0.05, error page 0.90." in broken.text.split("\n", 1)[0]
    # Without an expectation nothing is asked about the page.
    refs = await _open(ctx, f"{service.base}/")
    before = len(service.requests)
    plain: ToolResult = await _act(ctx, refs["Posted"], None)
    assert plain.text.startswith("Steps: 1 done") and len(service.requests) == before + 1


async def test_in_yolo_a_click_no_pattern_knows_is_judged_too(runtime: Runtime, service: _Service) -> None:
    # A post the judge finds is the user's in yolo as well (item 429), so the click is judged in every mode.
    ctx: ToolContext = await _context_in(runtime, "yolo")
    opened: PreparedCall = await runtime.registry.tools["browser_open"].prepare({"url": f"{service.base}/"}, ctx)
    page: ToolResult = await opened.run(ctx)
    before: int = len(service.requests)
    boost: ActionInfo = await _classified(
        ctx, "browser_act", {"steps": [{"action": "click", "ref": _ref(page.text, "button", "Boost")}]}
    )
    assert (boost.risk, boost.flags) == ("medium", ("public_post",))
    assert boost.summary.endswith("(judge: public_post 0.95)"), boost.summary
    assert len(service.requests) > before


async def test_in_goal_mode_the_judge_sends_a_claim_back_once_and_then_the_review_model_decides(
    runtime: Runtime, service: _Service
) -> None:
    """Item 2613: the judge's stand-in gives 0.10 for the claim, below target_threshold, so the first finish is sent
    back with the judge's number without the review model; the second is not judged again, and the review model (the
    same scripted model) decides it: achieved, so the run ends done. Before, the judge alone sent every finish back
    until the patience was spent and the run ended failed, the review model never asked (6 sound runs on the owner's
    Dot)."""
    finish: ScriptedTurn = ScriptedTurn(
        text="",
        calls=(
            ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "All 50 leads are in leads.csv.", "success": True}),
        ),
    )
    verdict: ScriptedTurn = ScriptedTurn(
        text="",
        calls=(
            ScriptedCall(
                tool=GOAL_TOOL,
                arguments={
                    "decision": "achieved",
                    "reason": "The answer is the goal.",
                    "unproven_steps": [],
                    "answer_only": True,
                },
            ),
        ),
    )
    MODEL.script = ScriptedProvider(_PROVIDER, [finish, finish, verdict])
    before: int = len(service.requests)
    manager: RunManager = RunManager(runtime)
    try:
        run: RunRecord = await manager.start(
            GOAL, "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "ask", True, ()
        )
        async with asyncio.timeout(60.0):
            ended: RunRecord = await manager.wait(run.id)
    finally:
        await manager.shutdown()
    checks: list[EventRecord] = await runtime.store.events_of_kind(run.id, "goal_check", 20)
    assert ended.status == "done", ended
    assert [check.data["decision"] for check in checks] == ["continue", "achieved"]
    assert str(checks[0].data["reason"]).startswith(
        "The typed judge gives 0.10 for the goal being reached as the answer claims"
    )
    claims: list[JsonObject] = [
        body for _, _, body in service.requests[before:] if CLAIM_QUESTION.id in json.dumps(body)
    ]
    assert len(claims) == 1


def _shell(command: str) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": command}),))


async def test_a_paused_helper_is_not_offered_to_the_step_router(runtime: Runtime, service: _Service) -> None:
    """Item 255: while the helper is paused (its provider's plan does not include it), no other model is left to offer,
    so the judge is not asked and the step the stand-in would send to the helper stays on the run's model."""
    turns: list[ScriptedTurn] = [
        _shell("echo ROUTE:helper"),
        _shell("echo plain"),
        ScriptedTurn(
            text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Echoed.", "success": True}),)
        ),
    ]
    MODEL.script = ScriptedProvider(_PROVIDER, turns)
    MODEL.models.clear()
    before: int = len(service.requests)
    # The pause a 402 of the helper's provider leaves (item 254); the router's own method, as a call would.
    runtime.router._pause(parse_model_ref(HELPER_MODEL), ProviderQuotaError("not included in the plan", 402, None, {}))
    manager: RunManager = RunManager(runtime)
    try:
        run: RunRecord = await manager.start(
            "Echo two markers.", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "ask", False, ()
        )
        async with asyncio.timeout(60.0):
            ended: RunRecord = await manager.wait(run.id)
    finally:
        await manager.shutdown()
        await runtime.router.retire(_PROVIDER)
    assert ended.status == "done", ended
    assert MODEL.models == ["scripted", "scripted", "scripted"]
    assert await runtime.store.events_of_kind(run.id, STEP_ROUTED_EVENT, 10) == []
    assert [body for _, _, body in service.requests[before:] if "step_model" in json.dumps(body)] == []


async def test_a_typed_judgment_sends_a_hard_step_to_the_helper_and_the_others_stay_on_the_runs_model(
    runtime: Runtime, service: _Service
) -> None:
    """Three steps of a scripted run with the step router on: the stand-in routes by a marker the previous step echoed,
    so step 2 goes to the helper and the others stay on the run's model."""
    turns: list[ScriptedTurn] = [
        _shell("echo ROUTE:helper"),
        _shell("echo plain"),
        ScriptedTurn(
            text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Echoed.", "success": True}),)
        ),
    ]
    MODEL.script = ScriptedProvider(_PROVIDER, turns)
    MODEL.models.clear()
    before: int = len(service.requests)
    manager: RunManager = RunManager(runtime)
    try:
        run: RunRecord = await manager.start(
            "Echo two markers.", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "ask", False, ()
        )
        async with asyncio.timeout(60.0):
            ended: RunRecord = await manager.wait(run.id)
    finally:
        await manager.shutdown()
    assert ended.status == "done", ended
    assert MODEL.models == ["scripted", "helper-scripted", "scripted"]
    routed: list[EventRecord] = await runtime.store.events_of_kind(run.id, STEP_ROUTED_EVENT, 10)
    assert [(event.data["step"], event.data["model"], event.data["option"]) for event in routed] == [
        (2, HELPER_MODEL, "helper"),
    ]
    # One judgment per step, over the run's model and the helper, from the step's state.
    asked: list[JsonObject] = [body for _, _, body in service.requests[before:]]
    assert len(asked) == 3
    second: JsonObject = asked[1]
    questions: JsonValue = second["questions"]
    assert isinstance(questions, dict) and list(questions) == ["step_model"]
    question: JsonValue = questions["step_model"]
    assert isinstance(question, dict) and question["type"] == "choice"
    assert isinstance(question["criteria"], dict) and list(question["criteria"]) == ["main", "helper"]
    state: JsonValue = json.loads(str(second["input"]))
    assert isinstance(state, dict) and state["step"] == 2 and state["failures"] == 0
    assert "ROUTE:helper" in str(state["last_result"])
    assert state["goal"] == "Echo two markers."
