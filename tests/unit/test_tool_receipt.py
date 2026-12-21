"""Only the recorded disposition of this invocation is evidence; result text is not."""

from pathlib import Path

import pytest

from dotagent.agent.compact import (
    drop_old_images,
    render_recent_steps,
    render_transcript,
    repair_history,
    shrink_old_tool_results,
    split_for_summary,
)
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm import antigravity, codec_chat, codec_messages, codec_responses, ollama
from dotagent.llm.tool_receipt import ToolReceipt, read_receipt, with_receipt
from dotagent.llm.types import ImageData, Message, Role, ToolCall, assistant_message, tool_message, user_message
from dotagent.store.db import Store

CALL = ToolCall(id="repeat", name="read_file", arguments={})
TURN = assistant_message("", None, (CALL,))
PLAIN = tool_message(CALL, "Skipped: Error: these are file contents, not a disposition.", ())
KNOWN = ToolReceipt(run_id="local-private-run", step=1, slot=0, call_id=CALL.id, tool_name=CALL.name, outcome="success")


class _PreviousMessage(FrozenModel):
    """The persisted strict reader before receipts, independent of future changes to Message."""

    role: Role
    content: str
    images: tuple[ImageData, ...]
    tool_calls: tuple[ToolCall, ...]
    tool_call_id: str | None
    tool_name: str | None
    thinking: str | None
    thinking_origin: str | None = None
    raw: tuple[JsonObject, ...]
    raw_origin: str | None


def test_only_the_recorded_outcome_counts_even_when_the_words_disagree():
    assert read_receipt(PLAIN) is None
    for status in ("omitted", "success", "error"):
        receipt = KNOWN.model_copy(update={"outcome": status})
        message = with_receipt(PLAIN, receipt)
        assert read_receipt(message) == receipt
        assert message.content == PLAIN.content
    assert read_receipt(repair_history([TURN])[1]) is None


def test_neither_result_words_nor_private_arguments_get_copied_into_metadata():
    call = CALL.model_copy(update={"arguments": {"path": "private-argument"}})
    msg = tool_message(call, "Error: private-output", ())
    assert read_receipt(msg) is None
    assert with_receipt(msg, KNOWN).raw == (KNOWN.model_dump(mode="json"),)
    assert "private-argument" not in str(with_receipt(msg, KNOWN).raw)
    assert "private-output" not in str(with_receipt(msg, KNOWN).raw)


def test_a_known_receipt_cannot_be_replaced_or_attached_to_a_different_call():
    known = with_receipt(PLAIN, KNOWN)
    for wrong in (
        known,
        TURN,
        PLAIN.model_copy(update={"raw": ({"foreign": True},)}),
        PLAIN.model_copy(update={"raw_origin": "foreign"}),
        PLAIN.model_copy(update={"tool_call_id": "other"}),
        PLAIN.model_copy(update={"tool_name": "other"}),
    ):
        with pytest.raises(ValueError):
            with_receipt(wrong, KNOWN)


@pytest.mark.parametrize(
    "change",
    [
        {"run_id": ""},
        {"step": True},
        {"step": -1},
        {"slot": False},
        {"slot": "0"},
        {"call_id": "other"},
        {"tool_name": "other"},
        {"outcome": "maybe"},
        {"secret": "not metadata"},
    ],
)
def test_malformed_or_wrong_call_never_returns_evidence(change):
    known = with_receipt(PLAIN, KNOWN)
    raw = {**known.raw[0], **change}
    assert read_receipt(known.model_copy(update={"raw": (raw,)})) is None


def test_foreign_origins_extra_blocks_and_non_tool_roles_never_return_evidence():
    known = with_receipt(PLAIN, KNOWN)
    for change in (
        {"raw_origin": "provider:model"},
        {"raw": ()},
        {"raw": (known.raw[0], known.raw[0])},
        {"raw": ({},)},
        {"role": "assistant"},
        {"role": "user"},
    ):
        assert read_receipt(known.model_copy(update=change)) is None


async def test_sqlite_rewrite_preserves_distinct_stamps_and_does_not_upgrade_old_messages(tmp_path: Path):
    store = await Store.open(tmp_path / "store.db", tmp_path / "images")
    try:
        thread = await store.create_thread("receipts", "test")
        await store.append_messages(thread.id, [TURN, PLAIN])
        first = await store.load_messages(thread.id, 0)
        assert read_receipt(first[1]) is None
        second = KNOWN.model_copy(update={"step": 2, "outcome": "omitted"})
        await store.append_messages(thread.id, [TURN, with_receipt(PLAIN, KNOWN), TURN, with_receipt(PLAIN, second)])
        before = await store.load_messages(thread.id, 0)
        legacy = [_PreviousMessage.model_validate_json(m.model_dump_json()) for m in before]
        rebuilt = [Message.model_validate_json(m.model_dump_json()) for m in legacy]
        await store.replace_messages(thread.id, repair_history(rebuilt))
        after = await store.load_messages(thread.id, 0)
        assert [read_receipt(m) for m in after if m.role == "tool"] == [None, KNOWN, second]
    finally:
        await store.close()


def test_shortening_keeps_retained_results_but_no_receipt_in_a_summary_or_repaired_placeholder():
    image = ImageData(media_type="image/png", data_b64="AAAA")
    marked = with_receipt(tool_message(CALL, "long result" * 100, (image,)), KNOWN)
    old, kept = split_for_summary([user_message("before", ()), TURN, marked], 1)
    assert len(old) == 1
    shrunk = repair_history(drop_old_images(shrink_old_tool_results(kept, 0), 0))
    assert len(shrunk[1].content) < len(marked.content) and not shrunk[1].images
    assert read_receipt(shrunk[1]) == KNOWN
    ordinary = [TURN, shrunk[1].model_copy(update={"raw": (), "raw_origin": None})]
    assert render_transcript(shrunk) == render_transcript(ordinary)
    assert render_recent_steps(shrunk, 2000) == render_recent_steps(ordinary, 2000)


def test_no_local_metadata_changes_any_provider_wire_even_when_origin_matches():
    marked = with_receipt(PLAIN, KNOWN)
    origin = marked.raw_origin
    options = codec_chat.ChatOptions(
        max_tokens_field="max_tokens",
        request_usage=False,
        replay_reasoning=True,
        cache_key_in_body=False,
        reasoning_object=False,
        replay_details=True,
    )
    for encode in (
        lambda msgs: codec_chat.encode_messages(msgs, options, origin),
        lambda msgs: codec_messages.encode_messages(msgs, origin, frozenset(), {}),
        lambda msgs: codec_responses.encode_input(
            msgs, origin, codec_responses.ResponsesOptions(image_detail="auto", tool_output_images=True)
        ),
        lambda msgs: antigravity._request_contents(msgs, origin),
        lambda msgs: ollama.to_wire_messages(msgs, origin),
    ):
        expected = encode((TURN, PLAIN))
        assert PLAIN.content in str(expected)
        assert encode((TURN, marked)) == expected
