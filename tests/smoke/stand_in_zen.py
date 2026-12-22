"""A stand-in for Zen's model service under the real OpenCode (item 3824), for what a free model cannot be told to do:
each ``CALL <tool> <json>`` line of the last user message is a call of the model, in order, and then it answers "All
done."; ``*<suffix>`` names the offered tool that ends with ``suffix``. It keeps the tools each request offered and
the words the model was sent."""

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from pydantic import JsonValue

from dotagent.core.jsonutil import parse_json_object
from dotagent.core.types import JsonObject
from dotagent.llm.wire import get_list, get_obj, get_objects, get_str
from dotagent.opencode import server as opencode_server

_USAGE: JsonObject = {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}


class StandInZen:
    """What the stand-in was sent."""

    def __init__(self) -> None:
        self.offered: list[frozenset[str]] = []
        self.heard: list[str] = []


def _text(content: JsonValue) -> str:
    if isinstance(content, str):
        return content
    parts: list[JsonValue] = content if isinstance(content, list) else []
    return " ".join(get_str(part, "text") for part in parts if isinstance(part, dict))


def _next_call(messages: list[JsonObject]) -> str | None:
    """The ``CALL`` line of the last user message that no tool result answers yet."""
    calls: list[str] = []
    answered: int = 0
    for message in messages:
        if get_str(message, "role") == "user":
            lines: list[str] = _text(message.get("content")).splitlines()
            calls = [line.removeprefix("CALL ") for line in lines if line.startswith("CALL ")]
            answered = 0
        elif get_str(message, "role") == "tool":
            answered += 1
    return calls[answered] if answered < len(calls) else None


def _answer(body: JsonObject, seen: StandInZen) -> list[tuple[JsonObject, str | None]]:
    """The chunks of the answer to one request, each a delta and why the answer ends with it."""
    messages: list[JsonObject] = get_objects(body, "messages")
    offered: frozenset[str] = frozenset(
        get_str(get_obj(tool, "function"), "name") for tool in get_objects(body, "tools")
    )
    call: str | None = _next_call(messages) if get_list(body, "tools") else None
    if offered:
        seen.offered.append(offered)
    seen.heard.extend(_text(message.get("content")) for message in messages if get_str(message, "role") != "tool")
    if call is None:
        return [({"role": "assistant", "content": "All done."}, None), ({}, "stop")]
    name, arguments = call.split(" ", 1)
    if name.startswith("*"):
        name = next(tool for tool in offered if tool.endswith(name.removeprefix("*")))
    asked: JsonObject = {
        "index": 0,
        "id": f"call_{len(seen.offered)}",
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }
    return [({"role": "assistant", "tool_calls": [asked]}, None), ({}, "tool_calls")]


@contextmanager
def stand_in_zen(monkeypatch: pytest.MonkeyPatch) -> Iterator[StandInZen]:
    """Serve the stand-in while the block runs, and have the servers started meanwhile send Zen's models to it."""
    seen: StandInZen = StandInZen()

    class Model(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body: JsonObject = parse_json_object(
                self.rfile.read(int(self.headers["Content-Length"])).decode(), "stand-in request"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for delta, finish in _answer(body, seen):
                chunk: JsonObject = {
                    "id": "c",
                    "object": "chat.completion.chunk",
                    "model": get_str(body, "model"),
                    "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
                    "usage": None if finish is None else _USAGE,
                }
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

        def log_message(self, format: str, *args: object) -> None:
            return

    service: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=service.serve_forever, daemon=True).start()
    managed = opencode_server.managed_config
    settings: JsonObject = {"baseURL": f"http://127.0.0.1:{service.server_address[1]}/v1", "apiKey": "public"}
    monkeypatch.setattr(
        opencode_server,
        "managed_config",
        lambda: {**managed(), "providers": {opencode_server.ZEN_PROVIDER: {"settings": settings}}},
    )
    try:
        yield seen
    finally:
        monkeypatch.setattr(opencode_server, "managed_config", managed)
        service.shutdown()
        service.server_close()
