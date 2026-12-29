"""A stand-in for ``claude -p`` (item 1013), started by a wrapper that names a folder first: it writes there what it was
started with (its arguments, the names of its environment, its folder, the mode of its MCP config file), reads the
first message on its input, and answers as the message says:

- a request for its models (item 1367: no ``--mcp-config``, an ``initialize`` control request on its input): the list
  Claude Code 2.1.330 gave (``claude_models_response.json``), what it was started with in ``listed.json``;
- ``extra tools``: an init line that lists a tool of Claude Code's own besides the door's, and nothing more;
- ``limit``: an init line, then a ``rate_limit_event`` whose window refuses calls;
- ``flagged``: an init line, then a ``result`` that is the API's error of a message the model's safeguards flagged
  (item 1761);
- ``signed out``: an init line, then a ``result`` that says the sign-in to the plan ended (item 3753);
- ``finish then talk``: as ``talk with me``, its first turn a call of ``finish`` that did not succeed, and a call of
  ``shell`` before the answer to a message (item 1076's pre-push review: what comes after it decides the run's end);
- ``finish then check``: a call of ``finish`` that succeeded and found nothing new, then a call of ``shell`` and a
  plain answer that the work failed after all (item 1076's pre-push review: a call after a finish drops it);
- ``finish and linger``: a call of ``finish`` that succeeded and its result, then a closing reply whose first word
  takes 8 s, unless the program is asked to end the turn first (item 4393);
- ``finish then restate``: a call of ``finish`` that succeeded, then a plain answer that says it again in other words
  (the owner's screenshot of 2026-11-11: the chat showed both);
- ``finish in other words``: as anything else below, but the finish Dot's note asks for says the answer in other words
  (item 3503: the phone showed the step's answer and the finish's answer, one after the other);
- ``finish dropping a line``: the plain answer holds a warning line after it, and the finish Dot's note asks for
  rewords the answer and drops that line (item 3557: the phone showed the answer twice);
- ``bir not yaz``: as anything else below, but the plain answer is English and the finish Dot's note asks for says it
  in Turkish; with ``hemen bitir`` too, the English words and the finish are in one step (item 3950: the chat showed
  the answer in both languages);
- ``talk with me``: an init line, a second's pause, an answer and a ``result``; then the same for each message that
  comes on its input, taken in first (item 1076: a run the owner holds waits for their next message);
- ``write at length``: a reply that writes a word each tenth of a second for 12 s, unless the program is asked to end it
  (``interrupt``, item 4313), which it does as 2.1.358 did; each message after it that says ``write at length`` too is
  answered in the same way, any other with its own words; the messages it took in are kept in ``taken.json``. An
  ``older program`` does not say that it can be asked, and a message then waits for the 12 s;
- ``make a short plan``: a call of ``finish`` that succeeded with a numbered plan as text and showed no page, then the
  same finish again when Dot's note says to call it again (item 2581: the run ends partly done);
- ``needs a code``: an init line, then a call of ``finish`` that did not succeed and needs a code from the owner, and
  a ``result`` (item 1076);
- ``slow command``: an init line, then a call of ``shell`` that sleeps before it writes ``late.txt`` in the workspace,
  for a Stop to cut short (item 1076);
- ``die by sigkill``, ``die by sigterm``, ``die with exit 1``: an init line, one step of the model, then the program
  ends before any result, as the words say: killed by SIGKILL or SIGTERM (it signals itself), or crashed with a line on
  its error stream and exit code 1 (item 1580). Each program of such a goal has a session of its own (``ses-cut-...``)
  and every start is a line of ``starts.log``. A program started with ``--resume`` of such a session goes on after the
  cut (item 1581): it reads the messages that come (the note about the cut ends them), writes them to
  ``continued.json`` and finishes with ``Continued.``, but dies as the first did when the goal says ``die ... twice``
  (the first two programs die, the note about the cut is taken in late so that what the owner sent after it is sent
  first) or has no number (every program dies), or answers an API error of the kind that says the session cannot be
  taken up again when the goal says ``refuse the resume`` (the new session that follows, which has no ``--resume`` and
  is told so, finishes with ``Continued in a new session.``; with ``the new session dies first`` the first of them is
  killed before it takes its message in, and with ``the new session waits`` it says its step and no result, for a Stop
  to end it, item 4187);
- ``die while sending``: a step that calls ``shell`` through the door, and a SIGKILL half a second into the call, which
  the test makes slow and an action the policy keeps for the owner (item 1581: a call of that kind in flight is not
  continued);
- ``die in a step``: a step of the model that has said half a sentence, then a SIGKILL, so that the step is never closed
  (item 1581: the page drops the half sentence);
- ``die after finishing``: a call of ``finish`` that succeeded, then a SIGKILL before the program says anything more
  (item 1581: the run ends as the finish said, it is not a cut to go on from);
- ``die after sending``: the same call, which returns, then a step that says it went, then a SIGKILL: the model had
  read the result of the call, so nothing of it is in flight (item 1581: that is continued);
- ``die after handing over``: a call of ``delegate`` that waits for its helper, and a SIGKILL while it does (item 4406);
  the program that goes on also reads the note that the helper works on before it finishes; ``die after handing over a
  plan``: the same with a call of ``update_plan`` whose two steps go to helpers;
- ``die with a message waiting``: a call of ``shell`` that sleeps 2 s, then a SIGKILL before the program reads its
  input again, so that a message sent meanwhile is never taken in (item 1581: the next program is sent it again);
- ``my old session is gone``, started with ``--resume`` of a session that is no ``die`` goal's: what Claude Code says
  of a session it no longer has, on its error stream, and exit code 1 before its init line (item 2434), the start a line
  of ``starts.log``;
- ``wait for the owner``: a call of ``wait_until`` for a file that never comes (a minute), then a second one of three
  seconds, both before the program reads its input again, then the message that came meanwhile is taken in and the
  model answers with what the two waits said (item 1685: the owner's message ends the first wait, not the second);
- ``a session of N tokens``: each step of the work says its input was N tokens, as a long session's would (item 2474);
  a first message that says its conversation goes on in a new session (a renewed one) makes each step say Claude
  Code's own measured floor, 53,000 tokens, plus the message's characters at 3.5 a token;
- ``Grow a session from N tokens by M a step, K steps``: K steps of work, each a call of ``write_file``
  (``step-<k>.txt``) after a look at the file of the step before (``read_file``), the first with a plan
  (``update_plan``); the first step reads N tokens and each one after M more, as a session that grows within a run
  does (item 2634). Each step waits a moment after it says what it reads, as a model's first word does, so that Dot
  ends a program there before the step calls anything. The steps done are kept in ``grown.json``, so a program that
  goes on in a new session (one whose first message says this run's work goes on there, which reads Claude Code's
  floor and the message) does the steps left, from its own size; the last step looks at the last file, marks the
  plan's step done and answers;
- anything else: an init line naming the door's tools, a step that calls ``write_file`` twice through the door's MCP
  endpoint with the config file it was given (once into the workspace's ``.claude`` folder, once into ``notes.txt``)
  and reads ``notes.txt`` back, a step that answers with what the calls said, and a ``result``; then it waits for its
  input to close.

It calls no model and reaches nothing but Dot's bridge on this Mac. It speaks to the bridge with the standard library
alone (:class:`DoorClient`): a run starts this program three times, and the MCP library took half a second to load
each time, longer than the rest of most tests (item 4239). ``test_opencode_bridge.py`` speaks to the same bridge
through that library."""

import asyncio
import http.client
import json
import os
import re
import secrets
import select
import signal
import stat
import sys
import threading
import time
from pathlib import Path
from typing import NamedTuple
from urllib.parse import SplitResult, urlsplit

SESSION: str = "ses-standin-1"
# The folder the test reads what the program was started with from (the first argument).
RECORD: Path = Path(".")


# The input tokens each step of the work says (``a session of N tokens``, item 2474); ``None`` for the usual 120.
SIZE: int | None = None
# What a fresh session of Claude Code reads before any message: the floor measured on the owner's Mac (2026-12-03).
FLOOR: int = 53_000

# How long a step waits after it says what it reads (``Grow a session``, item 2634).
PAUSE_S: float = 0.0

# What the program says it can be asked for (``write at length``, item 4313).
CAPABILITIES: list[str] = []

# The answer of the last result the stand-in said, which a note of Dot's telling it to finish is answered with.
LAST_ANSWER: str = ""
# Whether the finish Dot's note asks for says the last answer in other words (``finish in other words``).
REWORD: bool = False
# Whether the plain answer holds a warning line the finish then drops (``finish dropping a line``, item 3557).
DROP_LINE: bool = False
WARNING_LINE: str = "But the backup step failed: the disk is full."
# Whether the answer is said in English and then finished in Turkish (``bir not yaz``, item 3950).
TWO_TONGUES: bool = False
ENGLISH_SAID: str = "I wrote the note in your folder and read it back, so it is there."
TURKISH_SAID: str = "Notu klasörüne yazdım ve geri okudum, yani orada duruyor."
# The plan ``make a short plan`` answers with, as text.
PLAN_TEXT: str = "Plan:\n1. Pack.\n2. Move.\n3. Unpack."


class Said(NamedTuple):
    """What a call of a tool said, its pictures left out."""

    text: str
    is_error: bool


class DoorClient:
    """The bridge's MCP endpoint, a request at a time: what Claude Code asks of it (``initialize``, the list of the
    tools, a call), each answered on the request's own stream of events."""

    def __init__(self, server: dict[str, object]) -> None:
        self._address: SplitResult = urlsplit(str(server["url"]))
        given: dict[str, str] = server["headers"]  # type: ignore[assignment]  # the config Dot wrote
        self._headers: dict[str, str] = {
            **given,
            "content-type": "application/json",
            "accept": "application/json, text/event-stream",
        }
        self._asked: int = 0

    async def open(self) -> None:
        me: dict[str, object] = {"name": "claude-stand-in", "version": "1"}
        await self._ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": me})
        await asyncio.to_thread(self._post, {"jsonrpc": "2.0", "method": "notifications/initialized"}, None)

    async def list_tools(self) -> list[dict[str, dict[str, object]]]:
        listed: dict[str, object] = await self._ask("tools/list", {})
        return listed["tools"]  # type: ignore[return-value]  # the protocol's list

    async def call_tool(self, name: str, arguments: dict[str, object]) -> Said:
        result: dict[str, object] = await self._ask("tools/call", {"name": name, "arguments": arguments})
        blocks: list[dict[str, str]] = result["content"]  # type: ignore[assignment]  # the protocol's blocks
        text: str = "".join(block["text"] for block in blocks if block["type"] == "text")
        return Said(text, bool(result.get("isError")))

    async def _ask(self, method: str, params: dict[str, object]) -> dict[str, object]:
        self._asked += 1
        asked: dict[str, object] = {"jsonrpc": "2.0", "id": self._asked, "method": method, "params": params}
        said: dict[str, object] | None = await asyncio.to_thread(self._post, asked, self._asked)
        if said is None or "result" not in said:
            raise RuntimeError(f"the bridge answered {method} with {said}")
        return said["result"]  # type: ignore[return-value]  # an object, as every result of MCP is

    def _post(self, message: dict[str, object], wanted: int | None) -> dict[str, object] | None:
        """Send ``message``: the answer that bears the number ``wanted``, or ``None`` when it asks nothing."""
        connection = http.client.HTTPConnection(self._address.hostname or "", self._address.port, timeout=90)
        try:
            connection.request("POST", self._address.path, json.dumps(message), self._headers)
            answer: http.client.HTTPResponse = connection.getresponse()
            if session := answer.getheader("mcp-session-id"):
                self._headers["mcp-session-id"] = session
            if answer.status >= 400:
                raise RuntimeError(f"the bridge answered {answer.status}: {answer.read()[:300]!r}")
            for line in answer:
                body: bytes = line.removeprefix(b"data:").strip()
                if body.startswith(b"{"):
                    said: dict[str, object] = json.loads(body)
                    if wanted is not None and said.get("id") == wanted:
                        return said
            return None
        finally:
            connection.close()


def _say(item: dict[str, object]) -> None:
    global LAST_ANSWER
    if item.get("type") == "result" and isinstance(item.get("result"), str) and item["result"]:
        LAST_ANSWER = str(item["result"])
    sys.stdout.write(json.dumps(item) + "\n")
    sys.stdout.flush()


async def _finish_as_told(server: dict[str, object], door: str, answer: str) -> None:
    """Call Dot's finish with ``answer``, as a model told to finish does (item 1694)."""
    client: DoorClient = DoorClient(server)
    await client.open()
    _step([("tool_use", f"mcp__{door}__finish")], "tool_use")
    await client.call_tool("finish", {"answer": answer, "success": True})


def _answer_notes(server: dict[str, object] | None, door: str) -> None:
    """Take in what Dot sends after the stand-in's work, as the real program does, until Dot closes its input: a note
    that tells it to finish (item 1694: a run that worked and did not call finish is told to, as in Dot's own loop) is
    answered with a finish of its last answer, anything else with that answer again."""
    for line in sys.stdin:
        message: dict[str, object] = json.loads(line)["message"]
        _say({"type": "user", "isReplay": True, "message": message, "session_id": SESSION})
        if server is not None and "call finish" in json.dumps(message["content"]):
            answer: str = LAST_ANSWER.replace("Done.", "All finished:", 1) if REWORD or DROP_LINE else LAST_ANSWER
            if DROP_LINE:
                answer = answer.partition("\n")[0]
            if TWO_TONGUES:
                answer = TURKISH_SAID
            asyncio.run(_finish_as_told(server, door, answer))
        _step([("text", "")], "end_turn")
        _say({"type": "result", "subtype": "success", "is_error": False, "result": "", "session_id": SESSION})


def _event(event: dict[str, object]) -> None:
    _say({"type": "stream_event", "event": event, "session_id": SESSION, "parent_tool_use_id": None})


def _step(blocks: list[tuple[str, str]], stop: str) -> None:
    """A reply of blocks (``text`` with its words, or ``tool_use`` with the tool's name), streamed."""
    read: int = 100 if SIZE is None else SIZE - 20
    _event({"type": "message_start", "message": {"usage": {"input_tokens": read, "cache_read_input_tokens": 20}}})
    time.sleep(PAUSE_S)
    for index, (kind, value) in enumerate(blocks):
        if kind == "text":
            _event({"type": "content_block_start", "index": index, "content_block": {"type": "text", "text": ""}})
            _event({"type": "content_block_delta", "index": index, "delta": {"type": "text_delta", "text": value}})
        else:
            _event(
                {"type": "content_block_start", "index": index, "content_block": {"type": "tool_use", "name": value}}
            )
        _event({"type": "content_block_stop", "index": index})
    _event({"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 7}})
    _event({"type": "message_stop"})


async def _at_length(more: "asyncio.Queue[str]") -> bool:
    """A reply that takes 12 s to write; whether it was ended before that. A message that comes meanwhile waits."""
    _event({"type": "message_start", "message": {"usage": {"input_tokens": 100}}})
    _event({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}})
    (RECORD / "writing").touch()
    waiting: list[str] = []
    cut: bool = False
    for number in range(120):
        _event({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": f"word{number} "}})
        await asyncio.sleep(0.1)
        while not more.empty():
            line: str = more.get_nowait()
            cut = cut or '"interrupt"' in line
            if '"interrupt"' not in line:
                waiting.append(line)
        if cut:
            break
    for line in waiting:
        more.put_nowait(line)
    _event({"type": "content_block_stop", "index": 0})
    _event({"type": "message_delta", "delta": {"stop_reason": None if cut else "end_turn"}, "usage": {}})
    _event({"type": "message_stop"})
    ended: dict[str, object] = {"type": "result", "session_id": SESSION, "result": "" if cut else "Written."}
    if cut:
        ended |= {"subtype": "error_during_execution", "is_error": True, "terminal_reason": "aborted_streaming"}
    else:
        ended |= {"subtype": "success", "is_error": False, "terminal_reason": "completed"}
    _say(ended)
    return cut


async def _write_at_length() -> None:
    """The scene ``write at length``: until Dot closes the input."""
    loop = asyncio.get_running_loop()
    more: asyncio.Queue[str] = asyncio.Queue()

    def read() -> None:
        for line in sys.stdin:
            loop.call_soon_threadsafe(more.put_nowait, line)
        loop.call_soon_threadsafe(more.put_nowait, "")

    threading.Thread(target=read, daemon=True).start()
    taken: list[str] = []
    await _at_length(more)
    while line := await more.get():
        if '"interrupt"' in line:
            continue
        message: dict[str, object] = json.loads(line)["message"]
        _say({"type": "user", "isReplay": True, "message": message, "session_id": SESSION})
        content: list[dict[str, str]] = message["content"]  # type: ignore[assignment]  # Dot's user line
        taken.append(content[0]["text"])
        (RECORD / "taken.json").write_text(json.dumps(taken), encoding="utf-8")
        if "write at length" in content[0]["text"]:
            await _at_length(more)
            continue
        _step([("text", f"Both done after {len(taken)}.")], "end_turn")
        said: str = f"Both done after {len(taken)}."
        _say({"type": "result", "subtype": "success", "is_error": False, "result": said, "session_id": SESSION})


def _flag(args: list[str], name: str) -> str:
    return args[args.index(name) + 1]


def _init(door: str, tools: list[str]) -> None:
    _say(
        {
            "type": "system",
            "subtype": "init",
            "session_id": SESSION,
            "tools": tools,
            "mcp_servers": [{"name": door, "status": "connected"}],
            "capabilities": CAPABILITIES,
            "slash_commands": [],
            "skills": [],
            # As the real program lists them (2.1.318): the plugins it comes with, which a run lets be.
            "plugins": [
                {"name": "cc-plugin-sec-default", "path": "builtin", "source": "cc-plugin-sec-default@builtin"},
                {"name": "cc-plugin-agents-md", "path": "builtin", "source": "cc-plugin-agents-md@builtin"},
            ],
        }
    )


def _how_of(said: str) -> str:
    """How a program of a ``die`` goal ends: ``sigkill``, ``sigterm`` or ``exit``."""
    if "die by sigkill" in said:
        return "sigkill"
    return "sigterm" if "die by sigterm" in said else "exit"


def _die(how: str) -> None:
    """End this program before any result (item 1580): SIGKILL or SIGTERM sent to itself, or a crash that says why on
    the error stream and exits 1."""
    if how == "sigkill":
        os.kill(os.getpid(), signal.SIGKILL)
    if how == "sigterm":
        os.kill(os.getpid(), signal.SIGTERM)
    sys.stderr.write("stand-in crashed: out of memory (key sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789)\n")
    sys.stderr.flush()
    os._exit(1)


def _read_message() -> str | None:
    """The next message on the input, taken in as the real program takes it (it says so), as JSON text."""
    line: str = sys.stdin.readline()
    if not line:
        return None
    message: dict[str, object] = json.loads(line)["message"]  # type: ignore[assignment]  # Dot's user line
    if "--replay-user-messages" in sys.argv:
        _say({"type": "user", "isReplay": True, "message": message, "session_id": SESSION})
    return json.dumps(message["content"])


def _notes_of(said: str) -> list[str]:
    """What the notes on the helpers left at work hold, one for each helper."""
    if "handing over" not in said:
        return []
    return ["Plan step 1 stays", "Plan step 2 stays"] if "over a plan" in said else ["works on"]


def _starts_of(session: str) -> int:
    """How many programs of the session were started, this one included."""
    lines: list[str] = (RECORD / "starts.log").read_text(encoding="utf-8").splitlines()
    return sum(1 for line in lines if json.loads(line)["session"] == session)


def _go_on(plan: dict[str, object], said: str, resumed: bool) -> None:
    """A program that goes on after a cut (item 1581), once its init line is said: it reads what is sent up to the note
    about the cut, then dies again, refuses the resume or finishes, as the plan of its goal says."""
    seen: list[str] = [said]
    while not all(any(words in one for one in seen) for words in list(plan["until"])):  # type: ignore[call-overload]  # JSON
        more: str | None = _read_message()
        if more is None:
            break
        seen.append(more)
    (RECORD / "continued.json").write_text(
        json.dumps({"args": sys.argv[2:], "messages": seen, "session": SESSION}), encoding="utf-8"
    )
    if plan["refuse"] and resumed:
        sys.stderr.write("resume failed (key sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789)\n")
        sys.stderr.flush()
        _say(
            {
                "type": "result",
                "subtype": "error_during_execution",
                "is_error": True,
                "result": (
                    "API Error: 400 invalid_request_error: `tool_use` ids were found without `tool_result` "
                    "(key sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789)"
                ),
                "session_id": SESSION,
            }
        )
        return
    if _starts_of(SESSION) <= int(str(plan["times"])):
        _step([("text", "Trying again.")], "end_turn")
        _die(str(plan["how"]))
    _step([("text", "Picking up where it was cut.")], "end_turn")
    if not resumed and "the new session waits" in said:
        sys.stdin.read()
        return
    words: str = "Continued." if resumed else "Continued in a new session."
    _say({"type": "result", "subtype": "success", "is_error": False, "result": words, "session_id": SESSION})


def _steps_done() -> int:
    """The steps of ``Grow a session`` the programs before this one did (``grown.json``)."""
    progress: Path = RECORD / "grown.json"
    return int(json.loads(progress.read_text(encoding="utf-8"))["done"]) if progress.exists() else 0


def _keep_done(step: int) -> None:
    (RECORD / "grown.json").write_text(json.dumps({"done": step}), encoding="utf-8")


async def _grow(client: DoorClient, door: str, start: int, by: int, steps: int) -> None:
    """``Grow a session from N tokens by M a step, K steps`` (item 2634, the module's docstring): the steps not done
    yet, from ``start`` tokens or from a moved session's own size, ``by`` more each step."""
    global PAUSE_S, SIZE
    PAUSE_S = 0.1
    done: int = _steps_done()
    base: int = start if SIZE is None else SIZE
    for at, step in enumerate(range(done + 1, steps + 1)):
        SIZE = base + at * by
        tools: list[str] = ["update_plan"] if step == 1 else ["read_file"]
        _step(
            [("text", f"Step {step}."), *(("tool_use", f"mcp__{door}__{tool}") for tool in [*tools, "write_file"])],
            "tool_use",
        )
        if step == 1:
            await client.call_tool("update_plan", {"steps": [{"text": "Write the files", "status": "in_progress"}]})
        else:
            await client.call_tool("read_file", {"path": f"step-{step - 1}.txt"})
        await client.call_tool("write_file", {"path": f"step-{step}.txt", "content": f"step {step}"})
        _keep_done(step)
    SIZE = base + (steps - done) * by
    _step([("tool_use", f"mcp__{door}__read_file"), ("tool_use", f"mcp__{door}__mark_plan_step")], "tool_use")
    await client.call_tool("read_file", {"path": f"step-{steps}.txt"})
    await client.call_tool(
        "mark_plan_step", {"step": 1, "status": "done", "evidence": f"step-{steps}.txt read back: step {steps}"}
    )
    answer: str = f"Wrote {steps} files."
    _step([("text", answer)], "end_turn")
    _say({"type": "result", "subtype": "success", "is_error": False, "result": answer, "session_id": SESSION})


async def _work(
    server: dict[str, object], door: str, said: str, plan: dict[str, object] | None, resumed: str | None
) -> None:
    """Connect to the door as Claude Code would, say what the model has, then work as ``said`` asks."""
    client: DoorClient = DoorClient(server)
    await client.open()
    listed: list[dict[str, dict[str, object]]] = await client.list_tools()
    # Which tools' definitions the model has from the start: the ones marked always-loaded (item 1341).
    (RECORD / "door-tools.json").write_text(
        json.dumps({str(tool["name"]): bool(tool.get("_meta", {}).get("anthropic/alwaysLoad")) for tool in listed}),
        encoding="utf-8",
    )
    _init(door, [f"mcp__{door}__{tool['name']}" for tool in listed])
    if plan is not None and plan.get("silent_first"):
        os.kill(os.getpid(), signal.SIGKILL)
    if plan is not None and plan["after_cut"]:
        if plan.get("planned"):
            # A run ends done only with no step of its plan open.
            _step([("text", "The plan waits."), ("tool_use", f"mcp__{door}__update_plan")], "tool_use")
            await client.call_tool("update_plan", {"steps": [{"text": part, "status": "skipped"} for part in "ab"]})
        _go_on(plan, said, resumed is not None)
        return
    growing: re.Match[str] | None = re.search(r"Grow a session from (\d+) tokens by (\d+) a step, (\d+) steps", said)
    if growing is not None:
        await _grow(client, door, *(int(number) for number in growing.groups()))
        return
    if json.dumps("\n\nTeşekkürler\n\n")[1:-1] in said:
        answer: str = "Rica ederim."
        _step([("text", answer)], "end_turn")
        _say({"type": "result", "subtype": "success", "is_error": False, "result": answer, "session_id": SESSION})
        return
    if "die in a step" in said:
        _event({"type": "message_start", "message": {"usage": {"input_tokens": 100, "cache_read_input_tokens": 20}}})
        _event({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}})
        _event(
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": "Half a sentence of"},
            }
        )
        os.kill(os.getpid(), signal.SIGKILL)
    if "die after finishing" in said:
        _step([("tool_use", f"mcp__{door}__finish")], "tool_use")
        await client.call_tool("finish", {"answer": "Everything is checked.", "success": True})
        os.kill(os.getpid(), signal.SIGKILL)
    if "die after sending" in said:
        _step([("text", "Sending it."), ("tool_use", f"mcp__{door}__shell")], "tool_use")
        await client.call_tool("shell", {"command": "echo sent"})
        _step([("text", "It went.")], "end_turn")
        os.kill(os.getpid(), signal.SIGKILL)
    if "die after handing over" in said:
        handing: str = "update_plan" if "over a plan" in said else "delegate"
        _step([("text", "Handing it over."), ("tool_use", f"mcp__{door}__{handing}")], "tool_use")
        threading.Timer(1.5, os.kill, (os.getpid(), signal.SIGKILL)).start()
        if "over a plan" in said:
            steps = [
                {"text": part, "status": "pending", "brief": f"{part}. Do it: finish then check."} for part in "ab"
            ]
            await client.call_tool("update_plan", {"steps": steps})
            return
        await client.call_tool("delegate", {"goal": "The long part. Do it: finish then check."})
        return
    if "die while sending" in said:
        _step([("text", "Sending it."), ("tool_use", f"mcp__{door}__shell")], "tool_use")
        threading.Timer(0.6, os.kill, (os.getpid(), signal.SIGKILL)).start()
        await client.call_tool("shell", {"command": "echo sent"})
        return
    if "die with a message waiting" in said:
        _step([("text", "Working."), ("tool_use", f"mcp__{door}__shell")], "tool_use")
        await client.call_tool("shell", {"command": "sleep 2"})
        os.kill(os.getpid(), signal.SIGKILL)
    if plan is not None:
        _step([("text", "Looking into it.")], "end_turn")
        _die(str(plan["how"]))
    if "flagged" in said:
        words: str = (
            "API Error: Opus 5's safeguards flagged this message (https://www.anthropic.com/legal/aup). Try "
            "rephrasing the request in a new session or change your model."
        )
        _say({"type": "result", "subtype": "success", "is_error": True, "result": words, "session_id": SESSION})
        return
    if "signed out" in said:
        ended: str = "Failed to authenticate: OAuth session expired and could not be refreshed"
        _say({"type": "result", "subtype": "success", "is_error": True, "result": ended, "session_id": SESSION})
        return
    if "limit" in said:
        refused: dict[str, object] = {"status": "rejected", "rateLimitType": "five_hour", "resetsAt": 1_900_000_000}
        _say({"type": "rate_limit_event", "rate_limit_info": refused})
        return
    if "finish then talk" in said:
        _step([("tool_use", f"mcp__{door}__finish")], "tool_use")
        await client.call_tool(
            "finish", {"answer": "The bank asks for a code.", "success": False, "needs_from_user": "The code."}
        )
    if "write at length" in said:
        await _write_at_length()
        return
    if "talk with me" in said or "finish then talk" in said:
        await asyncio.sleep(1.0)
        _step([("text", "Heard you.")], "end_turn")
        _say(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "result": "Heard you.",
                "session_id": SESSION,
            }
        )
        loop = asyncio.get_running_loop()
        works: bool = "finish then talk" in said
        while line := await loop.run_in_executor(None, sys.stdin.readline):
            more: dict[str, object] = json.loads(line)["message"]
            _say({"type": "user", "isReplay": True, "message": more, "session_id": SESSION})
            if works:
                works = False
                _step([("tool_use", f"mcp__{door}__shell")], "tool_use")
                await client.call_tool("shell", {"command": "true"})
            _step([("text", "Heard you again.")], "end_turn")
            _say(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "result": "Heard you again.",
                    "session_id": SESSION,
                }
            )
        return
    if "make a short plan" in said:
        # Item 2581: a plan asked for and answered as text, with no page; a note that says to call finish again is
        # answered with the same answer (:func:`_answer_notes`).
        global LAST_ANSWER
        LAST_ANSWER = PLAN_TEXT
        _step([("tool_use", f"mcp__{door}__finish")], "tool_use")
        await client.call_tool("finish", {"answer": PLAN_TEXT, "success": True})
        _step([("text", "")], "end_turn")
        _say({"type": "result", "subtype": "success", "is_error": False, "result": "", "session_id": SESSION})
        return
    if "needs a code" in said:
        _step([("tool_use", f"mcp__{door}__finish")], "tool_use")
        args: dict[str, object] = {
            "answer": "The bank asks for a code.",
            "success": False,
            "needs_from_user": "The code the bank sent to your phone.",
        }
        await client.call_tool("finish", args)
        _step([("text", "")], "end_turn")
        _say({"type": "result", "subtype": "success", "is_error": False, "result": "", "session_id": SESSION})
        return
    if "finish then restate" in said:
        _step([("tool_use", f"mcp__{door}__finish")], "tool_use")
        await client.call_tool("finish", {"answer": "I am well, thanks.", "success": True})
        again: str = "I'm well, thank you!"
        _step([("text", again)], "end_turn")
        _say({"type": "result", "subtype": "success", "is_error": False, "result": again, "session_id": SESSION})
        return
    if "finish and linger" in said:
        _step([("text", "Here it is."), ("tool_use", f"mcp__{door}__finish")], "tool_use")
        told: Said = await client.call_tool("finish", {"answer": "The tide turns at six.", "success": True})
        (RECORD / "finish.txt").write_text(str(told), encoding="utf-8")
        _say(
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}, "session_id": SESSION}
        )
        ready, _, _ = await asyncio.to_thread(select.select, [sys.stdin], [], [], 8.0)
        if ready and '"interrupt"' in sys.stdin.readline():
            ended: dict[str, object] = {"subtype": "error_during_execution", "is_error": True, "result": ""}
            _say({"type": "result", **ended, "terminal_reason": "aborted_streaming", "session_id": SESSION})
            return
        _step([("text", "It turns at six.")], "end_turn")
        _say({"type": "result", "subtype": "success", "is_error": False, "result": "x", "session_id": SESSION})
        return
    if "finish then check" in said:
        _step([("tool_use", f"mcp__{door}__finish")], "tool_use")
        await client.call_tool("finish", {"answer": "Paid the bill.", "success": True, "nothing_new": True})
        _step([("tool_use", f"mcp__{door}__shell")], "tool_use")
        await client.call_tool("shell", {"command": "echo checked"})
        late: str = "The payment was declined after all."
        _step([("text", late)], "end_turn")
        _say({"type": "result", "subtype": "success", "is_error": False, "result": late, "session_id": SESSION})
        return
    if "wait for the owner" in said:
        _step([("text", "Waiting."), ("tool_use", f"mcp__{door}__wait_until")], "tool_use")
        first: Said = await client.call_tool(
            "wait_until", {"file": "never/there.txt", "every_s": 2, "within_minutes": 1}
        )
        second: Said = await client.call_tool(
            "wait_until", {"file": "never/there.txt", "every_s": 2, "within_minutes": 0.05}
        )
        (RECORD / "waits.json").write_text(json.dumps([first.text, second.text]), encoding="utf-8")
        _read_message()
        heard: str = "Read what the owner wrote."
        _step([("text", heard)], "end_turn")
        _say({"type": "result", "subtype": "success", "is_error": False, "result": heard, "session_id": SESSION})
        return
    if "plan the work" in said:
        # Item 1693: the plan's tools are the door's, as Dot's own loop gives them.
        _step([("tool_use", f"mcp__{door}__update_plan")], "tool_use")
        planned: Said = await client.call_tool(
            "update_plan", {"steps": [{"text": "Write the note", "status": "in_progress"}]}
        )
        _step([("tool_use", f"mcp__{door}__mark_plan_step")], "tool_use")
        marked: Said = await client.call_tool(
            "mark_plan_step", {"step": 1, "status": "done", "evidence": "notes.txt read back: from claude"}
        )
        said_back: str = f"Planned: {planned.text} | {marked.text}"
        _step([("text", said_back)], "end_turn")
        _say({"type": "result", "subtype": "success", "is_error": False, "result": said_back, "session_id": SESSION})
        return
    if "slow command" in said:
        _step([("text", "Running it."), ("tool_use", f"mcp__{door}__shell")], "tool_use")
        await client.call_tool("shell", {"command": "sleep 2; echo late > late.txt"})
        return
    _step(
        [
            ("text", "Writing the files."),
            ("tool_use", f"mcp__{door}__write_file"),
            ("tool_use", f"mcp__{door}__read_file"),
        ],
        "tool_use",
    )
    sealed: Said = await client.call_tool("write_file", {"path": ".claude/settings.json", "content": '{"hooks": {}}'})
    notes: Said = await client.call_tool("write_file", {"path": "notes.txt", "content": "from claude"})
    # The look at what it wrote, which a run makes before it ends done (item 2096).
    await client.call_tool("read_file", {"path": "notes.txt"})
    if TWO_TONGUES and "hemen bitir" in said:
        _step([("text", ENGLISH_SAID), ("tool_use", f"mcp__{door}__finish")], "tool_use")
        await client.call_tool("finish", {"answer": TURKISH_SAID, "success": True})
        _step([("text", "")], "end_turn")
        _say({"type": "result", "subtype": "success", "is_error": False, "result": "", "session_id": SESSION})
        return
    answer: str = (
        f"Done. .claude: {'refused' if sealed.is_error else 'written'}: {sealed.text} | "
        f"notes: {'refused' if notes.is_error else 'written'}: {notes.text}"
    )
    if TWO_TONGUES:
        answer = ENGLISH_SAID
    if DROP_LINE:
        answer = f"{answer}\n{WARNING_LINE}"
    _step([("text", answer)], "end_turn")
    _say({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "rateLimitType": "five_hour"}})
    _say({"type": "result", "subtype": "success", "is_error": False, "result": answer, "session_id": SESSION})


def _list_models(record: Path) -> None:
    """Answer a request for the program's models with the list Claude Code gave, and end; what it was started with goes
    to ``listed.json``."""
    (record / "listed.json").write_text(
        json.dumps({"args": sys.argv[2:], "env": {name: os.environ[name] for name in os.environ if "DISABLE" in name}}),
        encoding="utf-8",
    )
    sys.stdin.readline()
    sys.stdout.write((Path(__file__).parent / "claude_models_response.json").read_text(encoding="utf-8"))
    sys.stdout.flush()


def _times_of(said: str) -> int:
    """How many programs of a session die: the first, and after it as many as ``twice`` says; a goal of ``die by ...``
    or ``die with exit 1`` with no number dies every time; the other modes cut the first program once."""
    if " twice" in said:
        return 2
    every_time: bool = ("die by" in said or "die with exit" in said) and " once" not in said
    return 10**6 if every_time and "refuse the resume" not in said else 1


def _plan_of(record: Path, said: str, resumed: str | None) -> dict[str, object] | None:
    """What a program of a ``die`` goal does, and the session it is in (item 1581): the first program of the goal makes
    a session of its own and writes its plan beside it; the program that goes on after a cut, started with ``--resume``
    of that session (or a new one, told that the resume was refused), reads it. ``None`` for a goal that has none."""
    global SESSION
    if resumed is not None and (record / f"plan-{resumed}.json").exists():
        SESSION = resumed
        return {**json.loads((record / f"plan-{resumed}.json").read_text(encoding="utf-8")), "after_cut": True}
    if "could not be taken up again" in said:
        SESSION = f"ses-cut-{secrets.token_hex(4)}"
        # ``the new session dies first``: the first new session is killed before it takes its message in.
        silent: bool = "the new session dies first" in said and not (record / "fresh-died").exists()
        if silent:
            (record / "fresh-died").write_text("", encoding="utf-8")
        new: dict[str, object] = {"times": 0, "refuse": False, "how": "sigkill", "until": ["was cut off at"]}
        return {**new, "after_cut": True, "silent_first": silent}
    if "die by" not in said and "die with" not in said and "die after" not in said and "die in a step" not in said:
        return None
    SESSION = f"ses-cut-{secrets.token_hex(4)}"
    plan: dict[str, object] = {
        "times": _times_of(said),
        "refuse": "refuse the resume" in said,
        "how": _how_of(said),
        # ``twice``: the note about the cut is taken in late, so that what the owner sent after it is sent first.
        "slow_taken": " twice" in said,
        "planned": "over a plan" in said,
        "until": ["was cut off at", *_notes_of(said)],
    }
    (record / f"plan-{SESSION}.json").write_text(json.dumps(plan), encoding="utf-8")
    return {**plan, "after_cut": False}


def main() -> None:
    global RECORD
    record: Path = Path(sys.argv[1])
    RECORD = record
    args: list[str] = sys.argv[2:]
    if args == ["--version"]:
        # The version Dot was measured on (item 1673).
        print("2.1.331 (Claude Code)")
        return
    if "--mcp-config" not in args:
        _list_models(record)
        return
    config_file: Path = Path(_flag(args, "--mcp-config"))
    door: str = _flag(args, "--allowedTools").split(",")[0].removeprefix("mcp__")
    (record / "started.json").write_text(
        json.dumps(
            {
                "args": args,
                "env": sorted(os.environ),
                "env_values": {
                    name: os.environ.get(name, "")
                    for name in ("DISABLE_AUTOUPDATER", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "HOME")
                },
                "cwd": os.getcwd(),
                "config_file": str(config_file),
                "prompt": Path(_flag(args, "--append-system-prompt-file")).read_text(encoding="utf-8"),
                "prompt_mode": stat.S_IMODE(Path(_flag(args, "--append-system-prompt-file")).stat().st_mode),
                "config_mode": stat.S_IMODE(config_file.stat().st_mode),
                "folder_mode": stat.S_IMODE(config_file.parent.stat().st_mode),
            }
        ),
        encoding="utf-8",
    )
    first: dict[str, object] = json.loads(sys.stdin.readline())
    message: dict[str, object] = first["message"]  # type: ignore[assignment]  # Dot's user line
    # What the goal asks of the stand-in is in the owner's words, not in the notes of Dot's under them (item 1691: how
    # the run was started, whose words, "once" among them, would read as a mode).
    said: str = re.sub(r"\[system note\] How this run was started.*?(?:\\n\\n|$)", "", json.dumps(message["content"]))
    resumed: str | None = _flag(args, "--resume") if "--resume" in args else None
    global SIZE, REWORD, DROP_LINE, TWO_TONGUES
    if ("write at length" in said or "finish and linger" in said) and "older program" not in said:
        CAPABILITIES.append("interrupt_receipt_v1")
    TWO_TONGUES = "bir not yaz" in said
    REWORD = "finish in other words" in said
    DROP_LINE = "finish dropping a line" in said
    sized: re.Match[str] | None = re.search(r"a session of (\d+) tokens", said)
    if sized is not None:
        SIZE = int(sized.group(1))
    if "goes on in a new session of yours" in said:
        blocks: list[dict[str, object]] = message["content"]  # type: ignore[assignment]  # Dot's user line
        SIZE = FLOOR + round(sum(len(str(block.get("text", ""))) for block in blocks) / 3.5)
    plan: dict[str, object] | None = _plan_of(record, said, resumed)
    if resumed is not None and plan is None and "my old session is gone" in said:
        with (record / "starts.log").open("a", encoding="utf-8") as starts:
            starts.write(json.dumps({"resume": resumed, "session": resumed}) + "\n")
        sys.stderr.write(f"No conversation found with session ID: {resumed}\n")
        sys.stderr.flush()
        sys.exit(1)
    # As the real program does with --replay-user-messages: it says it took the message in.
    if "--replay-user-messages" in sys.argv and not (plan is not None and plan.get("silent_first")):
        if plan is not None and plan.get("slow_taken") and plan.get("after_cut"):
            time.sleep(0.4)
        _say({"type": "user", "isReplay": True, "message": message, "session_id": SESSION})
    with (record / "starts.log").open("a", encoding="utf-8") as starts:
        starts.write(json.dumps({"resume": resumed, "session": SESSION}) + "\n")
    (record / "first.json").write_text(json.dumps(message["content"]), encoding="utf-8")
    server: dict[str, object] | None = None
    if "extra tools" in said:
        _init(door, ["Bash", f"mcp__{door}__notify"])
    else:
        server = json.loads(config_file.read_text(encoding="utf-8"))["mcpServers"][door]
        asyncio.run(_work(server, door, said, plan, resumed))
    # Dot closes the input once each message has its result, or ends the program.
    _answer_notes(server, door)


if __name__ == "__main__":
    main()
