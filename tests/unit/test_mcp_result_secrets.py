"""No secret an MCP server's answer carries is shown to the model or written to the file of a long answer (item 3701):
not in a JSON text of a block or a resource, not as a number or a flag under a secret's name, not as a media type."""

import asyncio
import collections
import json
import pprint
import random
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from mcp.types import (
    AudioContent,
    BlobResourceContents,
    CallToolResult,
    ContentBlock,
    EmbeddedResource,
    ImageContent,
    ResourceLink,
    TextContent,
    TextResourceContents,
)
from pydantic import JsonValue

from dotagent.mcp import structured as mcp_structured
from dotagent.tools.mcp_result import render_call_result

HELD: str = "sample-held-value-3701"
LIMIT: int = 2000
ROWS: list[JsonValue] = [f"row-{n}" for n in range(600)]


def _hold(monkeypatch: pytest.MonkeyPatch, known: tuple[str, ...]) -> None:
    monkeypatch.setattr("dotagent.mcp.masking.known_secrets", lambda *, filled: known)


async def _shown(reply: CallToolResult, work: Path) -> str:
    """What the model reads inside the fence, or the whole file of a long answer."""
    result = await render_call_result("fixture", "read", reply, LIMIT, 256, 70, "nnnnnn", work)
    assert HELD not in result.text
    if (work / "mcp-results").exists():
        (kept,) = (work / "mcp-results").iterdir()
        return await asyncio.to_thread(kept.read_text)
    return result.text.split("\n", 1)[1].rsplit("\n", 1)[0]


def _resource(text: str) -> EmbeddedResource:
    return EmbeddedResource(resource=TextResourceContents(uri="memo://answer", text=text))


# The payload as the server sends it, and as it may be shown.
PAYLOADS: dict[str, tuple[dict[str, JsonValue], dict[str, JsonValue]]] = {
    "list": ({"credentials": ["first-private-sample"]}, {"credentials": ["***"]}),
    "scalars": (
        {"password": 483920, "credentials": {"pin": 1234, "token": True}},
        {"password": "***", "credentials": {"pin": "***", "token": "***"}},
    ),
}


@pytest.mark.parametrize("large", [False, True])
@pytest.mark.parametrize("known", [(), (HELD,)])
@pytest.mark.parametrize("way", ["alone", "beside", "mirror", "structured", "resource"])
@pytest.mark.parametrize("payload", list(PAYLOADS))
async def test_a_json_answer_is_masked_by_its_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, payload: str, way: str, known: tuple[str, ...], large: bool
) -> None:
    _hold(monkeypatch, known)
    sent, safe = PAYLOADS[payload]
    plain: dict[str, JsonValue] = {"count": 2, "has_more": False, "rows": ROWS if large else []}
    note: str = HELD if known else "ready"
    original: dict[str, JsonValue] = {**sent, **plain, "note": note}
    expected: dict[str, JsonValue] = {**safe, **plain, "note": "***" if known else "ready"}
    text: str = json.dumps(original, indent=1)
    replies: dict[str, CallToolResult] = {
        "alone": CallToolResult(content=[TextContent(text=text)]),
        "beside": CallToolResult(content=[TextContent(text=text)], structured_content={"found": 1}),
        "mirror": CallToolResult(content=[TextContent(text=text)], structured_content=original),
        "structured": CallToolResult(content=[], structured_content=original),
        "resource": CallToolResult(content=[_resource(text)]),
    }
    body: str = await _shown(replies[way], tmp_path)
    if way == "resource":
        title, body = body.split("\n", 1)
        assert title == "[resource memo://answer]"
    if way == "beside":
        body, record = body.rsplit("\n", 1)
        assert record == '{"found":1}'
    # One whole JSON value: a mirrored block still stands for the structured record.
    assert json.loads(body) == expected
    assert (tmp_path / "mcp-results").exists() is large


async def test_a_member_given_twice_hides_both_values(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _hold(monkeypatch, ())
    reply = CallToolResult(content=[TextContent(text='{"password":["first-private-sample"],"password":""}')])
    assert json.loads(await _shown(reply, tmp_path)) == [{"password": ["***"]}, {"password": ""}]


async def test_a_name_of_two_words_is_masked_beside_a_password_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _hold(monkeypatch, ())
    text: str = '{"password": {"pin": 1234}, "API token": "first-private-sample"}'
    body: str = await _shown(CallToolResult(content=[TextContent(text=text)]), tmp_path)
    assert json.loads(body) == {"password": {"pin": "***"}, "API token": "***"}


KEY_OPENS: str = "-----BEGIN PRIVATE KEY-----"


@pytest.mark.parametrize("structured", [False, True])
@pytest.mark.parametrize(
    "answer",
    [
        [KEY_OPENS, "MIIEvQIBADANBgkq", "-----END PRIVATE KEY-----"],
        [KEY_OPENS, "MIIEvQIBADANBgkq"],
        {"a": [KEY_OPENS], "b": "MIIEvQIBADANBgkq"},
    ],
)
async def test_a_private_key_written_over_several_fields_is_not_shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: JsonValue, structured: bool
) -> None:
    _hold(monkeypatch, ())
    reply = CallToolResult(content=[TextContent(text=json.dumps(answer))])
    if structured:
        reply = CallToolResult(content=[], structured_content=answer)
    body: str = await _shown(reply, tmp_path)
    assert body == "[A JSON text whose secret stands over several of its fields; not shown.]"


RECORD: str = '{"credentials": ["first-private-sample"], "count": 2}'


@pytest.mark.parametrize(
    "text",
    [
        f"\ufeff{RECORD}",
        f"\xa0{RECORD}",
        f"Result: {RECORD} (cached)",
        f"```json\n{RECORD}\n```",
        f'{{"credentials": []}}\n{RECORD}',
        json.dumps({"note": RECORD}),
        json.dumps({"note": json.dumps({"note": RECORD})}),
        f'{{"n": {"9" * 5000}, "credentials": ["first-private-sample"], "count": 2}}',
        f'["{KEY_OPENS}"]\n["first-private-sample"]',
    ],
)
async def test_json_among_other_words_or_in_a_string_is_masked_by_its_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    _hold(monkeypatch, ())
    blocks: list[ContentBlock] = [TextContent(text=text), ResourceLink(name=text, uri=f"memo://{text}")]
    body: str = await _shown(CallToolResult(content=blocks), tmp_path)
    assert "first-private-sample" not in body and "***" in body


def _nested(text: str, levels: int) -> str:
    """``text`` in a field of a record in the words of a field, and so on."""
    for _ in range(levels):
        text = f"note: {json.dumps({'a': text})} end"
    return text


FIELD: str = "first-private-sample"
ESCAPED: str = json.dumps(json.dumps({"password": FIELD, "count": 2}))
PYTHON: str = f"{{'signing_key': '{FIELD}', 'name': 'a'}}"
PRETTY: str = json.dumps(json.dumps({"password": FIELD, "count": 2}, indent=2))


@pytest.mark.parametrize(
    "text",
    [
        ESCAPED,
        f"note: {ESCAPED} (cached)",
        json.dumps(json.dumps({"credentials": [FIELD]})),
        json.dumps(json.dumps(ESCAPED)),
        json.dumps({"payload": ESCAPED}),
        PRETTY,
        f"note: {PRETTY} (cached)",
        json.dumps({"payload": PRETTY}),
        PRETTY.replace('\\"', "\\u0022"),
        json.dumps(json.dumps({"credentials": [FIELD]}, indent=2)),
        PRETTY[: PRETTY.index(FIELD) + len(FIELD)].replace('\\"', "\\u0022"),
        f'note: {{\\"password\\": \\"{FIELD}\\"}}',
        f'{{"password": "{FIELD}',
        f'{{"password": "{FIELD}}}',
        f'{{"signing_key": "{FIELD}", "count": 2',
        f'{{"\\u0070assword": "{FIELD}"',
        f'{{"pass\\"word": "{FIELD}"}}',
        # Cut off inside a string that holds a record of its own.
        f'{{"payload": "{{\\"password\\": \\"{FIELD}',
        f'{{"payload": "{{\\"password\\": \\"{FIELD}\\"',
        f'{{"payload": "{{\\"inner\\": \\"{{\\\\\\"password\\\\\\": \\\\\\"{FIELD}',
        PYTHON,
        json.dumps({"payload": PYTHON}),
        json.dumps({"payload": f'"signing_key": "{FIELD}"'}),
        # A list or an object under the name, in a record that was cut off.
        f'{{"recovery_codes": ["{FIELD}", "ijkl"], "count": 2',
        f'{{"recovery_codes": ["a]", "{FIELD}',
        f'{{"passwords": {{"main": "{FIELD}"}}, "count": 2',
        f'{{"passwords": [{{"a": "b\\"]"}}, {{"main": "{FIELD}"}}], "count": 2',
        f"{{'passwords': {{'main': '{FIELD}'}}, 'count': 2}}",
        json.dumps(json.dumps({"passwords": {"main": FIELD}, "count": 2}))[:-6],
        # A record written in the string of a secret field.
        f"{{'password': 'aa{{\"x\": 1}}{FIELD}'}}",
        f'{{\'signing_key\': \'{{"kty": "oct", "k": "{FIELD}"}}\'}}',
        " " * 9000 + f"{{'password': 'aa{{\"x\": {FIELD}'}}",
        # A record in a string, after more text than is kept before a beginning, whole and cut off.
        "x" * 9000 + " " + json.dumps(json.dumps({"credentials": repr({"user": "bob", "key": FIELD})})),
        "x" * 9000 + " " + json.dumps(json.dumps({"credentials": repr({"user": "bob", "key": FIELD})}))[:-3],
        "x" * 9000
        + " "
        + json.dumps(json.dumps({"msg": "'a': 'b'", "password": 7001230984}))
        + f' "password": "{FIELD}"',
        json.dumps(json.dumps({"credentials": repr({"password": "b", "key": FIELD})}))[:-3],
        # A part cut out of the middle: the quote that ends one string opens or closes the next field's name.
        f'{{"body": "{{\\"id\\": 1, … "signing_key": "{FIELD}"}}',
        f'{{"body": "{{\\"id\\": 1, … "recovery_codes": ["{FIELD}"]}}',
        f'{{"body": "{{\\"password\\": \\"b\\", … "signing_key": "{FIELD}"}}',
        f'{{"body": "{{\\"signing_key": "{FIELD}"}}',
        f'{{"body": "{{\\"id\\": …signing_key\\": \\"{FIELD}\\"}}"}}',
        f'{{"recovery_codes": ["ab…, "c]d", "{FIELD}"], "count": 2',
        f'{{"signing_key": "ab…, "k": "{FIELD}"}}',
        # Python writes a string that holds an apostrophe in the other quotes.
        f"{{'signing_key': \"it's {FIELD}\"}}",
        f"{{'passwords': [\"it's a ]\", '{FIELD}'], 'count': 2}}",
        # It writes bytes with a letter before the quote, and a tuple in round brackets (item 3899).
        f"{{'signing_key': b'{FIELD}', 'count': 2}}",
        f"{{'password': b'{FIELD}'}}",
        f"{{'recovery_codes': ('a)', '{FIELD}'), 'count': 2}}",
        f"{{'recovery_codes': (('a', 1), (b'{FIELD}', 2)), 'count': 2}}",
        f"{{'password': (None, '{FIELD}'), 'count': 2}}",
        f"{{'password': (True, '{FIELD}'), 'count': 2}}",
        f"{{'password': (-1, '{FIELD}'), 'count': 2}}",
        f"{{'password': (nan, '{FIELD}'), 'count': 2}}",
        f"{{'password': (SecretStr('{FIELD}'),), 'count': 2}}",
        f"{{'password': (<Kind.KEY: 1>, '{FIELD}'), 'count': 2}}",
        f"{{'password': (CODE_A, '{FIELD}'), 'count': 2}}",
        f"{{'password': (+1, u'{FIELD}'), 'count': 2}}",
        # Most other values are a call or stand in angle brackets, and a string has more spellings (item 3902).
        repr({"signing_key": bytearray(FIELD.encode()), "count": 2}),
        repr({"recovery_codes": frozenset({FIELD}), "count": 2}),
        repr({"recovery_codes": collections.deque([FIELD], maxlen=3), "count": 2}),
        f"{{'signing_key': mod.Key(id=(1, 2), value='{FIELD}'), 'count': 2}}",
        f"{{'signing_key': <Kind.KEY: '{FIELD}'>, 'count': 2}}",
        f"{{'signing_key': B'{FIELD}', 'count': 2}}",
        f"{{'signing_key': rb'{FIELD}', 'count': 2}}",
        f"{{'signing_key': b'''{FIELD}''', 'count': 2}}",
        f'{{"signing_key": """a "word" and {FIELD}""", "count": 2}}',
        # A long one is broken up over several lines.
        pprint.pformat({"signing_key": b"0123456789" * 12 + FIELD.encode(), "count": 2}),
        pprint.pformat({"signing_key": "some words " * 12 + FIELD, "count": 2}),
        f"password: b'{FIELD}'",
        # A string of a program has a letter more (item 3912).
        f"{{'signing_key': f'{FIELD}', 'count': 2}}",
        f"{{'password': (Rf'{FIELD}',), 'count': 2}}",
        f'{{\'password\': fr"""{FIELD}"""}}',
        f"password: F'{FIELD}'",
        # A call or a list with no quotes around the name (item 3917).
        f"password: bytearray(b'{FIELD}')",
        f"password: ['one', '{FIELD}']",
        # The same with its end cut off, and with other words after it.
        f"{{'signing_key': 'some words '\n                '{FIELD}",
        f"{{'signing_key': b'some words '\n                b\"it's {FIELD}\\",
        f"{{'signing_key': 'some words '\n                '{FIELD}' ...[12 more chars]",
        f"{{'signing_key': 'some words '\n                'and {FIELD}\n 'count': 2}}",
        # A line of it that ends in a backslash, and all of it in a string of JSON.
        pprint.pformat(
            {"signing_key": b"0123456789012345678901234567890123456789012345678901234567\\" + FIELD.encode()}
        ),
        f"{{'signing_key': b'abc\\\\'\n b'{FIELD}'}}",
        json.dumps(pprint.pformat({"signing_key": "some words " * 12 + FIELD})),
        json.dumps(pprint.pformat({"signing_key": "it's some words " * 12 + FIELD})),
        json.dumps({"log": pprint.pformat({"signing_key": "some words " * 12 + FIELD})})[:-1],
    ],
)
async def test_a_record_in_an_escaped_or_a_broken_json_text_is_masked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    _hold(monkeypatch, ())
    body: str = await _shown(CallToolResult(content=[TextContent(text=text)]), tmp_path)
    assert FIELD not in body and "***" in body


@pytest.mark.parametrize(
    "text",
    [
        '{\\"' + '\\"a\\", ' * 120_000,
        '{\\"' + "".join('{0}"pin{0}":{0}"'.format("\\" * depth) for depth in range(1, 560)),
        _nested("just some words here " * 4_000, 10),
        "'pin':'" * 60_000,
        '"passwords":[' * 40_000,
        '"names":[' * 60_000,
        '"names":["passwords' * 30_000,
        '{"passwords":[],' * 30_000,
        '"passwords":[\'\\' * 30_000,
        '"passwords":(1' * 40_000,
        '"passwords":f(' * 40_000,
        '"passwords":<a' * 40_000,
        "'password': 'a' " * 40_000,
        "'password': 'a\\\\' " * 40_000,
        "'password': '" + "\\'" * 200_000,
        '\\"password\\": \\"a\\"\\n' * 40_000,
    ],
)
def test_a_text_made_to_be_read_again_is_read_once(text: str) -> None:
    """Each takes about a second or less; read again from each quote or field, or twice at each level of strings in
    strings, from ten seconds to minutes."""
    began: float = time.process_time()
    mcp_structured.masked_text(text, ())
    assert time.process_time() - began < 5


@pytest.mark.parametrize("held", [ESCAPED, PYTHON, f'"signing_key": "{FIELD}"', f'{{"passwords": ["{FIELD}"'])
async def test_a_record_in_a_string_of_structured_data_is_masked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, held: str
) -> None:
    _hold(monkeypatch, ())
    body: str = await _shown(CallToolResult(content=[], structured_content={"payload": held}), tmp_path)
    assert FIELD not in body and "***" in body


@pytest.mark.parametrize(
    "text",
    [
        'He said "open" and wrote {"name": "a", "size": ',
        json.dumps(json.dumps({"name": "a", "tokens": 12})),
        '"password": "" and "pin": "top"',
        '{"passwords": [], "names": ["a", {"b": "c"}], "size": ',
        'const labels = { \\"title\\": \\"Password\\" };',
        "{'passwords': (), 'names': ('a', b'b')}",
        "{'passwords': frozenset(), 'names': bytearray(b'b'), 'pin': None}",
    ],
)
async def test_an_escaped_or_a_broken_text_with_no_secret_is_shown_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    _hold(monkeypatch, ())
    assert await _shown(CallToolResult(content=[TextContent(text=text)]), tmp_path) == text


async def test_a_held_number_in_more_digits_than_a_number_keeps_is_hidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _hold(monkeypatch, ("70012309845",))
    reply = CallToolResult(content=[TextContent(text='{"rate": 0.10000000000000000070012309845}')])
    assert await _shown(reply, tmp_path) == '{"rate":0.1}'


async def test_a_held_value_that_is_itself_json_is_masked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    blob: str = '{"kind": "account", "seed": "first-private-sample"}'
    _hold(monkeypatch, (blob,))
    body: str = await _shown(CallToolResult(content=[TextContent(text=blob)]), tmp_path)
    assert body == "***"


async def test_a_held_number_leaves_the_json_readable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _hold(monkeypatch, ("70012309845",))
    reply = CallToolResult(content=[TextContent(text='{"digits": 70012309845, "count": 2}')])
    assert json.loads(await _shown(reply, tmp_path)) == {"digits": "***", "count": 2}


def test_a_secret_after_many_broken_beginnings_is_masked() -> None:
    log: str = '{"level": info}\n' * 3000
    assert mcp_structured.masked_text(log + '{"credentials": ["first-private-sample"]}', ()) == (
        log + '{"credentials":["***"]}'
    )


def test_a_text_with_too_much_broken_json_ends_in_words_that_say_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_structured, "_MOST_WASTED", 1000)
    text: str = "Log:" + '{"a":["cut",' * 100 + '{"credentials": ["first-private-sample"]}'
    masked: str = mcp_structured.masked_text(text, ())
    assert masked.startswith("Log:") and "first-private-sample" not in masked
    assert masked.endswith("[The rest of this text holds too much broken JSON to mask; not shown.]")


async def test_json_nested_too_deeply_to_read_is_not_shown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _hold(monkeypatch, ())
    deep: str = "[" * 100_000 + '{"credentials": ["first-private-sample"]}' + "]" * 100_000
    body: str = await _shown(CallToolResult(content=[TextContent(text=deep)]), tmp_path)
    assert body == "[A JSON text nested too deeply to mask; not shown.]"


@pytest.mark.parametrize("large", [False, True])
@pytest.mark.parametrize("secret", ["token=first-private-sample", HELD])
@pytest.mark.parametrize("kind", ["link", "audio", "image", "binary"])
async def test_a_media_type_is_masked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, secret: str, large: bool
) -> None:
    _hold(monkeypatch, (HELD,) if secret == HELD else ())
    mime: str = f"application/x-fixture; {secret}"
    blocks: dict[str, ContentBlock] = {
        "link": ResourceLink(name="report", uri="memo://report", mime_type=mime),
        "audio": AudioContent(data="AAAA", mime_type=mime),
        "image": ImageContent(data="AAAA", mime_type=mime),
        "binary": EmbeddedResource(resource=BlobResourceContents(uri="memo://report", blob="AAAA", mime_type=mime)),
    }
    pad: list[ContentBlock] = [TextContent(text="ordinary words " * 200)] if large else []
    body: str = await _shown(CallToolResult(content=[blocks[kind], *pad]), tmp_path)
    assert "application/x-fixture" in body and "first-private-sample" not in body and HELD not in body


@pytest.mark.parametrize(
    "text",
    [
        '{\n  "count": 3,\n  "max_tokens": 4096,\n  "ok": true,\n  "next": null,\n  "rate": 1.50\n}',
        '{"password": [], "secret": null, "token": ""}',
        '{"password": ["***"]}',
        '[1, 2.0, "three"]',
        "[INFO] ready: 12 rows, none skipped",
        'See [the notes](https://example.org) and {"a": [1, 2]}, then {go on}.',
        '{"note": "{\\"a\\":  [1]}"}',
        '{"a": 1}\n{"a": 2}',
        "Found 1 record.",
    ],
)
async def test_an_answer_with_no_secret_is_shown_as_the_server_wrote_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    _hold(monkeypatch, (HELD,))
    reply = CallToolResult(content=[TextContent(text=text), _resource(text)])
    assert await _shown(reply, tmp_path) == f"{text}\n[resource memo://answer]\n{text}"


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("{b'password': b'first-private-sample', 'count': 2}", "{b'password': b'***', 'count': 2}"),
        ("{'pin': 1234, 'signing_key': True, 'count': 2}", "{'pin': '***', 'signing_key': '***', 'count': 2}"),
        ("{'signing_key': bytearray(b'first-private-sample')}", "{'signing_key': '***'}"),
        ("{'count': 2, 'pin': 1234\n[truncated]", "{'count': 2, 'pin': '***'\n[truncated]"),
        ("{'count': 2, 'pin': 1234 ...[12 more]", "{'count': 2, 'pin': '***' ...[12 more]"),
        ("{'count': 2, 'pin': 1234 … cut", "{'count': 2, 'pin': '***' … cut"),
        ('{\\"password\\": 483920\\n', '{\\"password\\": \\"***\\"\\n'),
        ("{'recovery_codes': frozenset({123456, 789012})}", "{'recovery_codes': '***'}"),
        ("{'recovery_codes': deque([123456], maxlen=3)}", "{'recovery_codes': '***'}"),
        ("{'signing_key': <Kind.KEY: 483920>}", "{'signing_key': '***'}"),
        ("{'signing_key': <Key object at 0x10f3a>}", "{'signing_key': <Key object at 0x10f3a>}"),
        ("{'password': 'ab\\\\', 'count': 2}", "{'password': '***', 'count': 2}"),
        ("{'signing_key': 'first'\n 'second', 'names': 'a'\n 'b'}", "{'signing_key': '***', 'names': 'a'\n 'b'}"),
        ("{'log': \"'password': 'first'\", 'count': 2}", "{'log': \"'password': '***'\", 'count': 2}"),
    ],
)
def test_a_record_in_pythons_spelling_stays_readable_around_what_is_hidden(text: str, masked: str) -> None:
    assert mcp_structured.masked_text(text, ()) == masked


@pytest.mark.parametrize("after", ["}", ",", ":", "': '", "]", ")", " ", "\\", '"', "'", "\n", ", ", "', '", "],"])
@pytest.mark.parametrize(
    "record",
    [
        lambda secret: {"password": secret},
        lambda secret: {"password": secret, "count": 2},
        lambda secret: {"recovery_codes": [secret, "x"], "count": 2},
        lambda secret: {"recovery_codes": (secret, 7)},
        lambda secret: {"signing_key": bytearray(secret.encode())},
        lambda secret: {"password": f"{'long line ' * 12}{secret}"},
        lambda secret: {"password": f"{'long line ' * 12}{secret} {'more words ' * 12}{FIELD}"},
        lambda secret: {"password": f"{f'long line {secret} ' * 12}{FIELD}", "count": 2},
    ],
)
@pytest.mark.parametrize("cut", [0, 1, 3])
def test_an_apostrophe_in_a_secret_does_not_end_it_in_a_json_string(
    after: str, record: Callable[[str], dict[str, str | int | list[str] | tuple[str, int] | bytearray]], cut: int
) -> None:
    for form in (repr, pprint.pformat):
        text: str = json.dumps(form(record(f"Xy9'{after}Qm\"7{FIELD}")))
        shown: str = mcp_structured.masked_text(text[: len(text) - cut], ())
        assert FIELD not in shown and "Qm" not in shown


@pytest.mark.parametrize("before", ['5"', 'say " twice', '"', 'a", b', ': "', "it's 5\""])
@pytest.mark.parametrize(
    "secret", [f"it's-{FIELD}", f"-it's {FIELD}", f'ab"{FIELD}', f'ab", {FIELD}', f"ab\"-'{FIELD}"]
)
@pytest.mark.parametrize("padding", [0, 9000])
def test_a_stray_quote_before_a_secret_does_not_hide_its_name(before: str, secret: str, padding: int) -> None:
    for between in ({}, {"path": "C:\\tmp"}, {"path": "C:\\tmp", "password": "short"}):
        for value in (secret, [secret], (secret, 1), secret.encode()):
            record = {"note": "x " * (padding // 2), "size": before, **between, "signing_key": value, "count": 2}
            for text in (repr(record), f"[{record!r}, {record!r}]"):
                assert FIELD not in mcp_structured.masked_text(text, ()), text[padding:]


_BITS: tuple[str, ...] = (
    *("'", '"', "\\", "\n", ", ", "}", "]", ":", " ", "a", "7", "': '", '", "', "(", "{", "=", "-", "b'", "\t", "word"),
)


def _made_up_record(rng: random.Random) -> dict[str, str | int | bytes | list[str] | tuple[str, int]]:
    def words(most: int) -> str:
        return "".join(rng.choice(_BITS) for _ in range(rng.randrange(most)))

    record: dict[str, str | int | bytes | list[str] | tuple[str, int]] = {}
    for _ in range(rng.randrange(1, 5)):
        secret: str = f"{words(6)}{FIELD}{words(6)}{rng.choice(['', ' more' * 25, FIELD])}"
        value: str | bytes | list[str] | tuple[str, int] = rng.choice(
            [secret, secret, [secret, "x"], (secret, 1), secret.encode()]
        )
        record[rng.choice(["size", "note", "path"])] = rng.choice([words(7), 3, [words(4)]])
        record[rng.choice(["password", "signing_key", "recovery_codes", "api_key"])] = value
    return record


@pytest.mark.parametrize("seed", range(4))
def test_no_mix_of_quotes_and_brackets_shows_a_secret(seed: int) -> None:
    """Each review of item 3902 found one more mix by hand; these are 6000 made-up ones, raw and in a string of JSON,
    whole and cut off."""
    rng: random.Random = random.Random(seed)
    for _ in range(1500):
        text: str = rng.choice([repr, pprint.pformat])(_made_up_record(rng))
        form: str = rng.choice(["raw", "json", "cut", "log"])
        if form == "json":
            text = json.dumps(text)
        elif form == "cut":
            text = json.dumps({"log": text})[: -rng.randrange(1, 4)]
        elif form == "log":
            text = f"log {text} and {text}\n{text}"
        assert FIELD not in mcp_structured.masked_text(text, ()), text
