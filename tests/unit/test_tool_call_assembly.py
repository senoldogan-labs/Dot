"""Tool calls put together as their pieces come, and replies gathered in linear work (item 3757): a name sent in pieces
or said again in every piece, calls a server gives no index, and 50,000 small deltas folded by each wire format."""

import gc
import time
from collections.abc import Callable

import pytest

from dotagent.core.jsonutil import dumps_compact
from dotagent.core.types import JsonObject
from dotagent.llm.codec_chat import ChatOptions, chat_codec
from dotagent.llm.codec_messages import messages_codec
from dotagent.llm.codec_responses import responses_codec
from dotagent.llm.connector import StreamCodec
from dotagent.llm.http import SseEvent
from dotagent.llm.provider_errors import classify_generic
from dotagent.llm.types import ModelReply

_OPTIONS: ChatOptions = ChatOptions(
    max_tokens_field="max_tokens",
    request_usage=False,
    replay_reasoning=False,
    cache_key_in_body=False,
    reasoning_object=False,
    replay_details=True,
    cache_marks=False,
)


def _event(data: JsonObject) -> SseEvent:
    return SseEvent(event=None, data=dumps_compact(data))


def _reply[S](codec: StreamCodec[S], events: list[SseEvent]) -> ModelReply:
    state: S = codec.initial("m")
    for event in events:
        state, _deltas = codec.fold(state, event, {})
    return codec.to_reply(state)


def _chat(*deltas: list[JsonObject]) -> list[tuple[str, JsonObject]]:
    events: list[SseEvent] = [_event({"choices": [{"delta": {"tool_calls": entries}}]}) for entries in deltas]
    events.append(_event({"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}))
    reply: ModelReply = _reply(chat_codec(classify_generic, _OPTIONS), events)
    return [(call.name, dict(call.arguments)) for call in reply.tool_calls]


def _piece(name: str, arguments: str) -> JsonObject:
    """A call entry with no index and no id."""
    function: JsonObject = {"arguments": arguments}
    return {"function": {**function, "name": name} if name else function}


def _indexed(index: int, name: str, arguments: str) -> JsonObject:
    return {**_piece(name, arguments), "index": index}


@pytest.mark.parametrize("entry", [_piece, lambda name, arguments: _indexed(0, name, arguments)])
def test_a_name_sent_in_pieces_is_put_together(entry: Callable[[str, str], JsonObject]) -> None:
    calls = _chat([entry("read_", "")], [entry("file", "")], [entry("", '{"path":"a"}')])
    assert calls == [("read_file", {"path": "a"})]


@pytest.mark.parametrize("entry", [_piece, lambda name, arguments: _indexed(0, name, arguments)])
def test_a_name_said_again_in_every_piece_is_given_once(entry: Callable[[str, str], JsonObject]) -> None:
    calls = _chat(
        [entry("read", '{"path":')], [entry("read", '"a","more":')], [entry("read", '{"x":1}}')], [entry("read", "")]
    )
    assert calls == [("read", {"path": "a", "more": {"x": 1}})]


@pytest.mark.parametrize(
    ("first", "second"),
    [("read", "write"), ("read", "read")],
    ids=["two names", "one name"],
)
def test_two_calls_without_index_or_id_in_one_delta_stay_two(first: str, second: str) -> None:
    calls = _chat([_piece(first, '{"p":1}'), _piece(second, '{"p":2}')])
    assert calls == [(first, {"p": 1}), (second, {"p": 2})]


def test_two_calls_listed_in_one_delta_stay_two_without_arguments() -> None:
    calls = _chat([_piece("look", ""), _piece("read", '{"p":1}')])
    assert calls == [("look", {}), ("read", {"p": 1})]


@pytest.mark.parametrize("second", ["write", "read"])
def test_a_whole_call_without_index_in_a_later_delta_is_a_call_of_its_own(second: str) -> None:
    calls = _chat([_piece("read", '{"p":1}')], [_piece(second, '{"p":2}')])
    assert calls == [("read", {"p": 1}), (second, {"p": 2})]


def test_argument_pieces_without_an_index_go_on_with_the_last_call() -> None:
    calls = _chat(
        [_indexed(0, "read", '{"p":1}'), _indexed(1, "write", "")],
        [_piece("", '{"text":')],
        [_piece("", '"a"}')],
    )
    assert calls == [("read", {"p": 1}), ("write", {"text": "a"})]


def test_an_id_finds_its_call_when_no_index_comes() -> None:
    first: JsonObject = {**_piece("read", '{"p":'), "id": "a"}
    second: JsonObject = {**_piece("write", "{}"), "id": "b"}
    calls = _chat([first], [second], [{**_piece("", "1}"), "id": "a"}])
    assert calls == [("read", {"p": 1}), ("write", {})]


_PIECE: str = "x" * 100
_OPEN_ARGUMENTS: str = '{"a":"'
_CLOSE_ARGUMENTS: str = '"}'


def _chat_words(field: str) -> Callable[[int], list[SseEvent]]:
    def events(count: int) -> list[SseEvent]:
        delta: SseEvent = _event({"choices": [{"delta": {field: _PIECE}}]})
        return [*[delta] * count, _event({"choices": [{"delta": {}, "finish_reason": "stop"}]})]

    return events


def _chat_arguments(count: int) -> list[SseEvent]:
    def entry(name: str, arguments: str) -> SseEvent:
        return _event({"choices": [{"delta": {"tool_calls": [_indexed(0, name, arguments)]}}]})

    return [entry("w", _OPEN_ARGUMENTS), *[entry("", _PIECE)] * count, entry("", _CLOSE_ARGUMENTS)]


def _chat_details(count: int) -> list[SseEvent]:
    detail: JsonObject = {"type": "reasoning.text", "text": _PIECE, "index": 0}
    return [_event({"choices": [{"delta": {"reasoning_details": [detail]}}]})] * count


def _messages(block: JsonObject, delta: JsonObject, count: int) -> list[SseEvent]:
    return [
        _event({"type": "content_block_start", "index": 0, "content_block": block}),
        *[_event({"type": "content_block_delta", "index": 0, "delta": delta})] * count,
    ]


def _messages_words(kind: str) -> Callable[[int], list[SseEvent]]:
    def events(count: int) -> list[SseEvent]:
        delta: JsonObject = {"type": f"{kind}_delta", kind: _PIECE}
        return [*_messages({"type": kind}, delta, count), _event({"type": "message_stop"})]

    return events


def _messages_arguments(count: int) -> list[SseEvent]:
    def piece(text: str) -> SseEvent:
        delta: JsonObject = {"type": "input_json_delta", "partial_json": text}
        return _event({"type": "content_block_delta", "index": 0, "delta": delta})

    block: JsonObject = {"type": "tool_use", "id": "c", "name": "w"}
    return [
        _event({"type": "content_block_start", "index": 0, "content_block": block}),
        piece(_OPEN_ARGUMENTS),
        *[piece(_PIECE)] * count,
        piece(_CLOSE_ARGUMENTS),
        _event({"type": "message_stop"}),
    ]


def _responses_words(kind: str) -> Callable[[int], list[SseEvent]]:
    def events(count: int) -> list[SseEvent]:
        delta: SseEvent = _event({"type": kind, "delta": _PIECE, "output_index": 0, "item_id": "m"})
        return [*[delta] * count, _event({"type": "response.completed", "response": {}})]

    return events


def _arguments_of(reply: ModelReply) -> str:
    return str(reply.tool_calls[0].arguments["a"])


_GATHERED: dict[str, tuple[Callable[[], StreamCodec], Callable[[int], list[SseEvent]], Callable[[ModelReply], str]]] = {
    "chat text": (lambda: chat_codec(classify_generic, _OPTIONS), _chat_words("content"), lambda r: r.text),
    "chat thinking": (
        lambda: chat_codec(classify_generic, _OPTIONS),
        _chat_words("reasoning_content"),
        lambda r: r.thinking,
    ),
    "chat arguments": (lambda: chat_codec(classify_generic, _OPTIONS), _chat_arguments, _arguments_of),
    "chat details": (lambda: chat_codec(classify_generic, _OPTIONS), _chat_details, lambda r: str(r.raw[0]["text"])),
    "messages text": (lambda: messages_codec(classify_generic), _messages_words("text"), lambda r: r.text),
    "messages thinking": (lambda: messages_codec(classify_generic), _messages_words("thinking"), lambda r: r.thinking),
    "messages arguments": (lambda: messages_codec(classify_generic), _messages_arguments, _arguments_of),
    "responses text": (
        lambda: responses_codec(classify_generic),
        _responses_words("response.output_text.delta"),
        lambda r: r.text,
    ),
    "responses thinking": (
        lambda: responses_codec(classify_generic),
        _responses_words("response.reasoning_summary_text.delta"),
        lambda r: r.thinking,
    ),
}


def _seconds(codec: StreamCodec, events: list[SseEvent]) -> tuple[float, ModelReply]:
    """The processor time of folding ``events``, with the collector off, whose pauses grow with the whole heap."""
    gc.collect()
    gc.disable()
    try:
        started: float = time.process_time()
        reply: ModelReply = _reply(codec, events)
        return time.process_time() - started, reply
    finally:
        gc.enable()


@pytest.mark.parametrize("kind", list(_GATHERED))
def test_fifty_thousand_small_deltas_are_gathered_in_linear_work(kind: str) -> None:
    codec, events, gathered = _GATHERED[kind]
    few: list[SseEvent] = events(5_000)
    short: float = min(_seconds(codec(), few)[0] for _ in range(3))
    long, reply = _seconds(codec(), events(50_000))
    assert gathered(reply) == _PIECE * 50_000
    # Ten times the deltas: about ten times the work when linear, about a hundred times its copying when not.
    assert long < 30 * short, f"5,000 deltas took {short:.3f} s and 50,000 took {long:.3f} s"
