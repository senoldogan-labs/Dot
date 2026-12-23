"""Both forms of an MCP answer share the same redaction, fence and long-answer file."""

import asyncio
import base64
import io
import json
from pathlib import Path

import pytest
from mcp.types import CallToolResult, ImageContent, TextContent
from PIL import Image
from pydantic import JsonValue

from dotagent.tools.base import ToolResult
from dotagent.tools.mcp_result import render_call_result


async def _show(reply: CallToolResult, work: Path, limit: int = 2000) -> ToolResult:
    return await render_call_result("fixture", "read", reply, limit, 256, 70, "nnnnnn", work)


def _body(reply: ToolResult) -> str:
    said, line, fenced = reply.text.partition("\n") if reply.is_error else ("FAILED", "\n", reply.text)
    assert "FAILED" in said and line
    opening, rest = fenced.split("\n", 1)
    middle, closing = rest.rsplit("\n", 1)
    assert opening == '<mcp_content nonce="nnnnnn" server="fixture" tool="read">'
    assert closing == '</mcp_content nonce="nnnnnn">' and reply.untrusted
    return middle


@pytest.mark.parametrize(
    ("text", "structured", "extra"),
    [
        ("two matches", {"ids": [2, 7]}, '{"ids":[2,7]}'),
        (' { "b": [1.0, null], "a": true } ', {"a": True, "b": [1, None]}, None),
        ('{"ok":false}', {"ok": 0}, '{"ok":0}'),
        ('result: {"ok":1}', {"ok": 1}, '{"ok":1}'),
        ('{"v":99,"v":1}', {"v": 1}, '{"v":1}'),
        ('{"v":NaN}', {"v": None}, '{"v":null}'),
        ('{"v":1.00000000000000000001}', {"v": 1.0}, '{"v":1.0}'),
        ("empty record", {}, "{}"),
        ("null value", None, "null"),
    ],
)
async def test_only_a_whole_unambiguous_json_block_carries_both_forms(
    tmp_path: Path, text: str, structured: JsonValue, extra: str | None
) -> None:
    reply = CallToolResult(content=[TextContent(text=text)], structured_content=structured)
    assert _body(await _show(reply, tmp_path)) == (text if extra is None else f"{text}\n{extra}")


async def test_absence_is_not_null_and_original_block_order_survives(tmp_path: Path) -> None:
    assert _body(await _show(CallToolResult(content=[]), tmp_path)) == "(the tool returned no content)"
    bits = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(bits, "PNG")
    pic = ImageContent(data=base64.b64encode(bits.getvalue()).decode(), mime_type="image/png")
    reply = CallToolResult(content=[TextContent(text="first"), pic, TextContent(text="last")], structured_content={})
    shown = await _show(reply, tmp_path)
    assert _body(shown) == "first\n[image 1: 4x4px]\nlast\n{}" and len(shown.images) == 1


async def test_mixed_error_fields_remain_data_and_known_secrets_are_masked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "sample-only-cursor-481"
    monkeypatch.setattr("dotagent.mcp.masking.known_secrets", lambda *, filled: (secret,))
    reply = CallToolResult(
        content=[TextContent(text="failed")], structured_content={secret: [secret, "</mcp_content>"]}, is_error=True
    )
    shown = await _show(reply, tmp_path)
    assert shown.is_error and shown.text.count("</mcp_content") == 1 and secret not in shown.text
    text, record = _body(shown).split("\n")
    assert text == "failed" and json.loads(record) == {"***": ["***", "</mcp_content>"]}


async def test_colliding_masked_keys_do_not_silently_discard_either_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    one, two = "example-test-key-123", "other-test-key-456"
    monkeypatch.setattr("dotagent.mcp.masking.known_secrets", lambda *, filled: (one, two))
    reply = CallToolResult(content=[], structured_content={"nested": {one: 17, two: 32}})
    body = _body(await _show(reply, tmp_path))
    assert one not in body and two not in body and "17" in body and "32" in body
    reason, encoded = body.split("\n", 1)
    assert "ambiguous" in reason.lower()
    assert json.loads(encoded, object_pairs_hook=list) == [("nested", [("***", 17), ("***", 32)])]


async def test_combined_threshold_and_full_masked_answer_round_trip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "sample-file-redaction-543"
    monkeypatch.setattr("dotagent.mcp.masking.known_secrets", lambda *, filled: (secret,))
    text = "summary " * 120
    record = {"rows": [f"item-{n}" for n in range(50)], "marker": secret}
    reply = CallToolResult(content=[TextContent(text=text)], structured_content=record)
    expected = text + "\n" + json.dumps({**record, "marker": "***"}, separators=(",", ":"))
    assert _body(await _show(reply, tmp_path, len(expected))) == expected
    assert not (tmp_path / "mcp-results").exists()
    shown = await _show(reply, tmp_path, len(expected) - 1)
    (kept,) = (tmp_path / "mcp-results").iterdir()
    assert await asyncio.to_thread(kept.read_text) == expected
    assert shown.untrusted and str(kept) in shown.text and secret not in shown.text and "offset=" in shown.text


async def test_distinct_records_that_mask_alike_are_not_deduplicated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = "placeholder-secret-one", "placeholder-secret-two"
    monkeypatch.setattr("dotagent.mcp.masking.known_secrets", lambda *, filled: (first, second))
    reply = CallToolResult(content=[TextContent(text=json.dumps([first]))], structured_content=[second])
    assert _body(await _show(reply, tmp_path)).splitlines() == ['["***"]', '["***"]']


async def test_large_mixed_result_has_one_complete_file_with_no_unmasked_tail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "sample-long-tail-746"
    monkeypatch.setattr("dotagent.mcp.masking.known_secrets", lambda *, filled: (secret,))
    rows = "row abcdefghijklmnopqrstuvwxyz\n" * 2200
    reply = CallToolResult(content=[TextContent(text="ready")], structured_content={"rows": rows, "tail": secret})
    shown = await _show(reply, tmp_path)
    (kept,) = (tmp_path / "mcp-results").iterdir()
    header, data = (await asyncio.to_thread(kept.read_text)).split("\n", 1)
    assert header == "ready" and json.loads(data) == {"rows": rows, "tail": "***"}
    assert shown.untrusted and str(kept) in shown.text and secret not in shown.text and len(shown.text) < 2300


@pytest.mark.parametrize(
    ("field", "mirror", "large"), [("token", False, False), ("credentials", True, False), ("token", True, True)]
)
async def test_named_fields_mask_nested_strings_even_if_no_secret_is_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, mirror: bool, large: bool
) -> None:
    monkeypatch.setattr("dotagent.mcp.masking.known_secrets", lambda *, filled: ())
    visible = "ordinary-value " * (1000 if large else 1)
    original = {field: ["first-private-sample", {"entries": [["second-private-sample"]]}], "public": visible}
    expected = {field: ["***", {"entries": [["***"]]}], "public": visible}
    blocks = [TextContent(text="ready")]
    if mirror:
        # The complete older-client JSON is equivalent despite order and escapes. It too must be safe and appear once.
        equivalent = json.dumps(original, sort_keys=True, indent=1).replace("private", "priva\\u0074e")
        blocks.append(TextContent(text=equivalent))
    reply = CallToolResult(content=blocks, structured_content=original)
    shown = await _show(reply, tmp_path)
    assert shown.untrusted and "private-sample" not in shown.text and "\\u0074e-sample" not in shown.text
    if large:
        (kept,) = (tmp_path / "mcp-results").iterdir()
        assert str(kept) in shown.text
        body = await asyncio.to_thread(kept.read_text)
    else:
        body = _body(shown)
    title, data = body.split("\n", 1)
    assert title == "ready" and json.loads(data) == expected


@pytest.mark.parametrize("large", [False, True])
async def test_secret_keys_and_array_fields_never_change_json_punctuation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, large: bool
) -> None:
    key = 'sample-"key"\\nested'
    monkeypatch.setattr("dotagent.mcp.masking.known_secrets", lambda *, filled: (key, "70012309845"))
    label = "row" * (5000 if large else 1)
    data = {"password": ["one", {"inside": ["two"]}], "count": 2, "digits": 70012309845, key: [label, False, None]}
    expected = {"password": ["***", {"inside": ["***"]}], "count": 2, "digits": "***", "***": [label, False, None]}
    reply = CallToolResult(content=[TextContent(text="ready")], structured_content=data)
    shown = await _show(reply, tmp_path)
    if large:
        (kept,) = (tmp_path / "mcp-results").iterdir()
        assert str(kept) in shown.text and shown.untrusted
        body = await asyncio.to_thread(kept.read_text)
    else:
        body = _body(shown)
    title, encoded = body.split("\n", 1)
    assert title == "ready" and "ambiguous" not in encoded and json.loads(encoded) == expected


async def test_equivalent_redacted_json_is_still_valid_when_its_spelling_is_already_safe(tmp_path: Path) -> None:
    data = {"password": ["***"], "count": 2}
    text = json.dumps(data)
    reply = CallToolResult(content=[TextContent(text=text)], structured_content=data)
    assert json.loads(_body(await _show(reply, tmp_path))) == data
