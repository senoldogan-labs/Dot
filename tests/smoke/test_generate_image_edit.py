"""``generate_image`` editing an attached picture (item 2911) through the real router, connector and attachment store,
against a stand-in of the Gemini API on this machine that answers with the recorded shape of its answer: the request
carries the attached picture and the instruction, the edited PNG is saved and shown, the call is recorded as an
``image`` call, and a picture that is no attachment of the owner's, or an attachment that is no picture, is refused
before anything is sent. No live call is made."""

import asyncio
import base64
import hashlib
import io
import json
import sys
import threading
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import pytest_asyncio
from PIL import Image
from test_browser_eval import _run_context

from dotagent.agent.attachments import (
    StoredAttachment,
    UserInput,
    attachment_summary,
    steer_event,
    store_attachment,
    store_attachment_stream,
)
from dotagent.agent.loop import RunOpening, _emit_opening_events
from dotagent.config import load_config
from dotagent.core.errors import ToolInputError
from dotagent.core.types import JsonObject
from dotagent.llm.google import GoogleProvider
from dotagent.llm.types import assistant_message, user_message
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.store.models import NO_PICKS, BranchedChat, EventRecord, RunRecord
from dotagent.tools.base import PreparedCall, ToolResult
from dotagent.tools.context import ToolContext

pytestmark = pytest.mark.asyncio(loop_scope="module")

_ANSWER: bytes = (Path(__file__).parents[1] / "fixtures" / "gemini_image_answer.json").read_bytes()
_seen: list[tuple[str, dict[str, str], JsonObject]] = []


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        body: JsonObject = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _seen.append((self.path, {name.lower(): value for name, value in self.headers.items()}, body))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(_ANSWER)))
        self.end_headers()
        self.wfile.write(_ANSWER)

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture(scope="module")
def gemini() -> Iterator[str]:
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread: threading.Thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    server.shutdown()
    server.server_close()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory, gemini: str) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[providers.google]\nimage_base_url = "{gemini}"\n[image_generation]\nenabled = true\n', encoding="utf-8"
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    patch.delenv("GOOGLE_API_KEY", raising=False)
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register("google", GoogleProvider(built.config.providers.google, "key-for-the-test"))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


def _attached(runtime: Runtime, name: str, media_type: str, data: bytes) -> StoredAttachment:
    return store_attachment(runtime.workspace, name, media_type, data)


async def _record(runtime: Runtime, ctx: ToolContext, attachment: StoredAttachment) -> None:
    run: RunRecord = await runtime.store.get_run(ctx.run_id)
    opening: RunOpening = RunOpening(
        text=run.goal, files=(attachment,), resumed=None, once=None, carried=(), picks=NO_PICKS, owner_words=()
    )
    await _emit_opening_events(runtime, run, opening)


def _png(colour: tuple[int, int, int] = (10, 120, 200)) -> bytes:
    buffer: io.BytesIO = io.BytesIO()
    Image.new("RGB", (20, 10), colour).save(buffer, format="PNG")
    return buffer.getvalue()


def _written(path: Path) -> Path:
    path.write_bytes(_png())
    return path


async def test_an_attached_picture_is_sent_with_the_instruction_and_the_edit_is_saved_shown_and_recorded(
    runtime: Runtime,
) -> None:
    original: bytes = _png()
    attached: StoredAttachment = _attached(runtime, "him.png", "image/png", original)
    ctx: ToolContext = await _run_context(runtime)
    await _record(runtime, ctx, attached)
    sent: int = len(_seen)
    prepared: PreparedCall = await runtime.registry.tools["generate_image"].prepare(
        {"path": "photos/him-hat.png", "photo": "put a hat on him", "image": attached.path}, ctx
    )
    assert (prepared.action.kind, prepared.action.risk, prepared.action.flags) == ("write", "medium", ("upload",))
    result: ToolResult = await prepared.run(ctx)
    assert not result.is_error, result.text
    assert len(_seen) == sent + 1
    path, headers, body = _seen[-1]
    assert path == "/v1/models/gemini-3.1-flash-lite-image:generateContent"
    assert headers["x-goog-api-key"] == "key-for-the-test"
    assert body == {
        "contents": [
            {
                "parts": [
                    {"text": "put a hat on him"},
                    {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(original).decode()}},
                ]
            }
        ],
        "generationConfig": {"responseModalities": ["IMAGE"]},
    }
    saved: Image.Image = Image.open(ctx.workspace / "photos" / "him-hat.png")
    assert saved.format == "PNG" and saved.size == (12, 8)
    assert len(result.shown_images) == 1
    assert "an edit of him.png from google:gemini-3.1-flash-lite-image" in result.text
    calls: list[EventRecord] = await runtime.store.events_of_kind(ctx.run_id, "model_call", 10)
    assert [(event.data["purpose"], event.data["model"]) for event in calls] == [
        ("image", "google:gemini-3.1-flash-lite-image")
    ]
    assert (await runtime.store.get_run(ctx.run_id)).output_tokens == 1120


async def test_the_run_is_told_of_the_pictures_that_were_not_kept(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer: JsonObject = json.loads(_ANSWER)
    parts: list[JsonObject] = answer["candidates"][0]["content"]["parts"]  # type: ignore[index, call-overload]
    parts.append(parts[-1])
    monkeypatch.setattr(sys.modules[__name__], "_ANSWER", json.dumps(answer).encode())
    ctx: ToolContext = await _run_context(runtime)
    prepared: PreparedCall = await runtime.registry.tools["generate_image"].prepare(
        {"path": "photos/two.png", "photo": "a red fox"}, ctx
    )
    result: ToolResult = await prepared.run(ctx)
    assert not result.is_error, result.text
    assert "Google sent 1 more picture(s), which were not kept." in result.text


async def test_the_attachments_id_names_it_as_well_as_its_path(runtime: Runtime) -> None:
    attached: StoredAttachment = _attached(runtime, "by-id.png", "image/png", _png())
    ctx: ToolContext = await _run_context(runtime)
    await runtime.store.add_event(ctx.run_id, "steer", {"files": attachment_summary([attached])})
    sent: int = len(_seen)
    prepared: PreparedCall = await runtime.registry.tools["generate_image"].prepare(
        {"path": "photos/by-id.png", "photo": "make it brighter", "image": attached.id}, ctx
    )
    result: ToolResult = await prepared.run(ctx)
    assert not result.is_error, result.text
    assert len(_seen) == sent + 1


async def test_a_file_that_is_no_attachment_of_the_owner_is_never_sent(runtime: Runtime, tmp_path: Path) -> None:
    elsewhere: Path = _written(tmp_path / "private.png")
    inside: Path = _written(runtime.workspace / "made.png")
    ctx: ToolContext = await _run_context(runtime)
    sent: int = len(_seen)
    for ref in (str(elsewhere), str(inside), "made.png", "att_nope_abcdef"):
        with pytest.raises(ToolInputError):
            await runtime.registry.tools["generate_image"].prepare(
                {"path": "photos/no.png", "photo": "brighter", "image": ref}, ctx
            )
    assert len(_seen) == sent
    assert not (ctx.workspace / "photos" / "no.png").exists()


async def test_an_unbound_file_or_attachment_from_another_chat_is_not_sent(runtime: Runtime) -> None:
    unbound: StoredAttachment = _attached(runtime, "unbound.png", "image/png", _png())
    elsewhere: StoredAttachment = _attached(runtime, "elsewhere.png", "image/png", _png())
    other: ToolContext = await _run_context(runtime)
    await _record(runtime, other, elsewhere)
    ctx: ToolContext = await _run_context(runtime)
    await runtime.store.add_event(ctx.run_id, "steer", {"vouches": False, "files": attachment_summary([unbound])})
    sent: int = len(_seen)
    for ref in (unbound.id, unbound.path, elsewhere.id, elsewhere.path):
        with pytest.raises(ToolInputError, match="ask the owner to attach the picture") as refused:
            await runtime.registry.tools["generate_image"].prepare(
                {"path": "photos/unbound.png", "photo": "brighter", "image": ref}, ctx
            )
        assert refused.value.context["attachment_id"] in (unbound.id, elsewhere.id)
    assert len(_seen) == sent
    assert not (ctx.workspace / "photos" / "unbound.png").exists()


async def test_an_attachment_that_is_no_picture_is_refused_and_nothing_is_sent(runtime: Runtime) -> None:
    note: StoredAttachment = _attached(runtime, "plan.txt", "text/plain", b"the plan")
    ctx: ToolContext = await _run_context(runtime)
    await _record(runtime, ctx, note)
    sent: int = len(_seen)
    with pytest.raises(ToolInputError, match="only a picture can be edited"):
        await runtime.registry.tools["generate_image"].prepare(
            {"path": "photos/plan.png", "photo": "brighter", "image": note.path}, ctx
        )
    assert len(_seen) == sent


async def test_a_branch_inherits_attachments_but_a_rewound_run_does_not_authorize_them(runtime: Runtime) -> None:
    attached: StoredAttachment = _attached(runtime, "branch.png", "image/png", _png())
    ctx: ToolContext = await _run_context(runtime)
    await _record(runtime, ctx, attached)
    run: RunRecord = await runtime.store.get_run(ctx.run_id)
    await runtime.store.append_messages(
        ctx.thread_id, [user_message(run.goal, ()), assistant_message("Done.", None, ())]
    )
    await runtime.store.finish_run(ctx.run_id, "done", "Done.")
    branch: BranchedChat = await runtime.store.branch_thread(ctx.thread_id, ctx.run_id, "image-edit-branch", "ui")
    branch_ctx: ToolContext = replace(ctx, run_id=branch.run_id, thread_id=branch.thread_id)
    await runtime.store.rewind_chat(ctx.run_id, [ctx.run_id])
    fresh: RunRecord = await runtime.store.create_run(
        ctx.thread_id,
        "Edit again",
        "task",
        "ollama:none",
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
    tool = runtime.registry.tools["generate_image"]
    args: JsonObject = {"path": "photos/branch.png", "photo": "brighter", "image": attached.id}
    with pytest.raises(ToolInputError, match="ask the owner to attach the picture"):
        await tool.prepare(args, replace(ctx, run_id=fresh.id))
    assert not (await (await tool.prepare(args, branch_ctx)).run(branch_ctx)).is_error


async def test_a_helper_in_another_chat_can_edit_its_parents_picture(runtime: Runtime) -> None:
    attached: StoredAttachment = _attached(runtime, "helper.png", "image/png", _png())
    parent: ToolContext = await _run_context(runtime)
    await _record(runtime, parent, attached)
    thread = await runtime.store.create_thread("Helper", "delegate")
    helper: RunRecord = await runtime.store.create_run(
        thread.id,
        "Edit the picture",
        "task",
        "ollama:none",
        parent.run_id,
        "delegate",
        "medium",
        "standard",
        None,
        "ask",
        False,
        None,
        None,
    )
    ctx: ToolContext = replace(parent, run_id=helper.id, thread_id=thread.id)
    prepared: PreparedCall = await runtime.registry.tools["generate_image"].prepare(
        {"path": "photos/helper.png", "photo": "brighter", "image": attached.id}, ctx
    )
    assert not (await prepared.run(ctx)).is_error


@pytest.mark.parametrize("mismatch", ["name", "size", "bytes"])
async def test_changed_attachment_metadata_or_bytes_is_refused_before_approval(runtime: Runtime, mismatch: str) -> None:
    attached: StoredAttachment = _attached(runtime, "changed.png", "image/png", _png())
    ctx: ToolContext = await _run_context(runtime)
    await _record(runtime, ctx, attached)
    file: Path = Path(attached.path)
    if mismatch == "bytes":
        await asyncio.to_thread(file.write_bytes, _png() + b"extra")
    else:
        meta: Path = file.with_name("meta.json")
        changes: JsonObject = {"name": "other.png"} if mismatch == "name" else {"size": attached.size + 1}
        await asyncio.to_thread(
            meta.write_text, attached.model_copy(update=changes).model_dump_json(), encoding="utf-8"
        )
    with pytest.raises(ToolInputError, match="differs from the chat's attachment record") as refused:
        await runtime.registry.tools["generate_image"].prepare(
            {"path": "photos/changed.png", "photo": "brighter", "image": attached.id}, ctx
        )
    assert refused.value.context["attachment_id"] == attached.id


async def test_an_owner_follow_up_can_carry_a_picture_from_the_queue(runtime: Runtime) -> None:
    attached: StoredAttachment = _attached(runtime, "follow-up.png", "image/png", _png())
    ctx: ToolContext = await _run_context(runtime)
    sent: UserInput = UserInput(
        text="A queued follow-up",
        files=(attached,),
        question_id=None,
        vouches=False,
        said="",
        owner_text="Edit this picture",
    )
    await runtime.store.add_event(ctx.run_id, "steer", steer_event(sent, False))
    prepared: PreparedCall = await runtime.registry.tools["generate_image"].prepare(
        {"path": "photos/follow-up.png", "photo": "brighter", "image": attached.id}, ctx
    )
    assert not (await prepared.run(ctx)).is_error


async def test_an_attachment_changed_after_preparation_is_not_sent(runtime: Runtime) -> None:
    attached: StoredAttachment = _attached(runtime, "after-prepare.png", "image/png", _png())
    ctx: ToolContext = await _run_context(runtime)
    await _record(runtime, ctx, attached)
    args: JsonObject = {"path": "photos/after-prepare.png", "photo": "brighter", "image": attached.id}
    prepared: PreparedCall = await runtime.registry.tools["generate_image"].prepare(args, ctx)
    await asyncio.to_thread(Path(attached.path).write_bytes, _png() + b"extra")
    sent: int = len(_seen)
    with pytest.raises(ToolInputError, match="picture size differs"):
        await prepared.run(ctx)
    assert len(_seen) == sent


@pytest.mark.parametrize("after_prepare", [False, True])
async def test_an_edit_refuses_replaced_bytes_at_the_same_length(runtime: Runtime, after_prepare: bool) -> None:
    data: bytes = _png()
    other: bytes = _png((11, 120, 200))
    assert data != other and len(data) == len(other)
    attached: StoredAttachment = _attached(runtime, "kept.png", "image/png", data)
    ctx: ToolContext = await _run_context(runtime)
    await _record(runtime, ctx, attached)
    tool = runtime.registry.tools["generate_image"]
    args: JsonObject = {"path": "photos/kept.png", "photo": "brighter", "image": attached.id}
    prepared = await tool.prepare(args, ctx) if after_prepare else None
    await asyncio.to_thread(Path(attached.path).write_bytes, other)
    sent: int = len(_seen)
    with pytest.raises(ToolInputError, match="picture digest differs"):
        if prepared is None:
            await tool.prepare(args, ctx)
        else:
            await prepared.run(ctx)
    assert len(_seen) == sent


async def test_an_old_picture_without_a_digest_needs_a_fresh_attachment(runtime: Runtime) -> None:
    attached: StoredAttachment = _attached(runtime, "old.png", "image/png", _png())
    ctx: ToolContext = await _run_context(runtime)
    await _record(runtime, ctx, attached.model_copy(update={"sha256": None}))
    with pytest.raises(ToolInputError, match="older attachment has no recorded picture digest"):
        await runtime.registry.tools["generate_image"].prepare(
            {"path": "photos/old.png", "photo": "brighter", "image": attached.id}, ctx
        )


async def test_an_image_stream_keeps_the_digest_of_what_the_owner_sent(runtime: Runtime) -> None:
    data: bytes = _png()

    async def chunks() -> AsyncIterator[bytes]:
        yield data[:19]
        yield data[19:]

    attached: StoredAttachment = await store_attachment_stream(runtime.workspace, "sent.png", "image/png", chunks())
    assert attached.sha256 == hashlib.sha256(data).hexdigest()
    ctx: ToolContext = await _run_context(runtime)
    await _record(runtime, ctx, attached)
    recorded = await runtime.store.run_attachment(ctx.run_id, attached.id)
    assert recorded is not None and recorded.sha256 == attached.sha256
