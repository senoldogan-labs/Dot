"""A throwaway Dot daemon for DotNext's end-to-end check from the simulator (wave N1-client).

It serves the real app (routes, stores, streams, the revision watch) on 127.0.0.1 in a home of its own, with a model
that replies by a script instead of a service, so no model is called and nothing leaves this Mac. The owner's words
choose the script:

- "helper: ...": the run starts a helper (``delegate``, wait false) that waits 90 s, then ends;
- "waithelper: ...": a helper that waits 5 min, which the run waits on (``delegate``, wait true), so its row says so
  (item 1920);
- "wait: ...": the run waits 2 min in ``wait_until`` (a steer meanwhile shows "read after this step", and ends it);
- "slow: ...": the reply takes 8 s (a run at work, for the queue);
- "hold: ...": the daemon takes the phone's sending of the message only after 3 s (it shows pending meanwhile);
- "approve: ...": the run touches a file in /tmp with the shell, which the supervised mode asks the owner about;
- "question: ...": the run asks the owner a question with options and waits for the answer (``ask_user``);
- "secret: ...": the run asks for a secret (``ask_secret``), which the phone types in a secure field;
- "tools: ...": the run reads two files and keeps a plan, so a finished run folds its steps;
- "contacts: <words>": the run turns on the phone's tools and looks the words up in the iPhone's contacts
  (``phone_contacts_search``, the numbers alone), then answers with what Dot Next said (item 2621);
- "fail: ...": the model fails, so the run fails with one line of cause;
- "write: ...": the run writes a file of its workspace, a change the inspector can undo;
- "draft: ...": the run drafts an email, a card with Send, Edit and Discard;
- "files: ...": the run writes a note of its workspace, then answers naming it and two web links (one the local play
  page), for the file chip and the sources row under an answer (backlog LF1);
- "bg: ...": the run opens a terminal command in the background (``sleep 600``), which the inspector can stop;
- "stream: ...": four steps that each think aloud for about 4 s and read a file, then a long markdown answer, all
  streamed word by word at about 40 words a second, the pace of a hosted model (the chat's streaming is measured on it);
  "stream long: ..." the same with ten steps, a file of its own each;
- "heavy: ...": the clients' load check: a thought of about 1,500 words and an answer of about 3,000 (headings, lists,
  a table and code), streamed a word every 10 ms, faster than a hosted model, so what each delta costs shows;
- "bigcmd: ...": the run runs a command that prints 50,000 lines, then answers (approved with ``--approvals yolo``);
- "helpers: ...": the run starts six helpers at once, each streaming a thought and an answer of its own;
- "quiet: ...": the model takes 15 minutes to answer and says nothing meanwhile: a run at work that streams nothing, for
  a check that feeds the page a recorded stream of its own;
- "browse: ...": the run opens a local page in its (headless) browser, then waits 8 min with the tab open, so the phone
  can follow the browser live and take its page over (items 1839-1840); the page counts its clicks and shows what is
  typed in its field, and a clock on it ticks so the cast keeps sending frames;
- anything else: an answer at once, after a few words streamed.

The home's approval mode is ``supervised``, so every acting step asks (reads do not). With ``--seed`` the home also
holds a note the owner wrote and a run's proposed rewrite of it (item 1711), for Settings › Access › Memory's Use and Drop,
and a finished run for the notification link.
With ``--seed-activity`` it holds what the Activity tab shows (item 1826): runs two schedules did today (one done, one
failed), the decisions made for the owner in them, drafts that wait (one whose send failed) and a thing a run put on
Dot's own list; ``e2e_activity.sh`` marks "while you were away" read from before them. With ``--seed-work`` it
holds an agent, Scribe, with two messages between Dot and Scribe, one of them answered, and a
group chat, Writers, of Scribe with a chat and that chat's routine (``e2e_bots.sh``). With
``--model <ref>`` (``claude_code:haiku``) the runs go to that real model instead of the script, for a real-model run of
the phone's flows; the throwaway home has no key of its own, so only a provider that brings its own sign-in (the Claude
plan's ``claude`` command) answers.

With ``--talk`` Talk to Dot is on (item 2743) with a stand-in for Gemini Live: it hears the phone's microphone and logs
each second the frames, bytes and loudness it got (``talk_stand_in_heard``), and plays half a second of a tone at the
start, so the phone's microphone and player can be checked from the simulator with no Google key and nothing leaving
this Mac.

Usage (the three folders are throwaway, ``mktemp -d``)::

    DOT_HOME=$t/home DOT_LOG_DIR=$t/logs DOT_CHROME_DIR=$t/chrome \\
        uv run python ios/Next/scripts/e2e_daemon.py 8765 [--seed] [--seed-activity] [--seed-work] \\
            [--slow-deletes <s>] [--chat-tasks <n>] [--talk]

It prints ``READY <port> <token>`` once it serves; a pairing code is made with
``curl -X POST -H "Authorization: Bearer <token>" http://127.0.0.1:<port>/api/phone/pairing``.
"""

import asyncio
import json
import math
import os
import sys
import threading
import time
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import SplitResult, parse_qs, urlsplit

from fastapi import FastAPI, HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from dotagent.agent.manager import RunManager
from dotagent.config import VoiceConfig, load_config
from dotagent.core.logs import get_logger
from dotagent.core.paths import ensure_layout
from dotagent.llm.types import (
    ChatRequest,
    DeltaSink,
    ModelInfo,
    ModelReply,
    StreamDelta,
    ToolCall,
    Usage,
)
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.scheduler.plans import UNSET_OPTIONS
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.thread_sync import watch_revisions
from dotagent.store.db import Store
from dotagent.store.models import (
    ApprovalRecord,
    DraftRecord,
    RunRecord,
    RunStatus,
    ScheduleRecord,
    ThreadRecord,
)
from dotagent.voice.talk_choice import TalkChoice
from dotagent.voice.talk_session import Conversation, ConversationFactory, SendBytes, SendText, Work
from dotagent.voice.talk_words import TalkWords

log = get_logger(__name__)
TOKEN: str = "dotnext-e2e-token"
MODEL: str = "ollama:scripted"
# The first line of the config this script writes: a home that holds it is this script's own, and may be used again.
CONFIG_MARK: str = "# A throwaway home of ios/Next/scripts/e2e_daemon.py"

# The files the "stream long:" script reads, one a step, all on every Mac.
LONG_READS: tuple[str, ...] = (
    "/etc/shells",
    "/etc/protocols",
    "/etc/services",
    "/etc/group",
    "/etc/networks",
    "/etc/paths",
    "/etc/manpaths",
    "/etc/zshrc",
)

# The "stream:" script's words: a thought of about 40 words said four times a step, and an answer of about 300 words.
THOUGHT: str = (
    "Enough for a status summary, but the money line schedule at 06:40 failed last night. Let me check why quickly, "
    "that is a detail worth one look: the log of the run, the schedule's last output and whether the key expired."
)
ANSWER: str = "\n\n".join(
    [
        "## Where things stand",
        "The morning brief ran at 07:00 and reached you. The money line schedule failed at 06:40 because the "
        "exchange answered with a timeout three times; the next run at 18:40 will try again on its own.",
        "- **Clients:** two new replies in the pipeline, both asking for a quote by Friday.\n"
        "- **Builds:** the iPhone app's last build passed its checks; one pull request waits on your look.\n"
        "- **Money:** nothing was spent today; the paper trades are flat.",
        "### What I would do next",
        "1. Answer the two clients with the approved price list.\n2. Look at the pull request together.\n"
        "3. Leave the money line alone until tonight's run shows whether the timeout repeats.",
        " ".join(["The rest of the day is quiet: no meeting, no ask waiting on you, the queue is empty."] * 8),
    ]
)


# The "heavy:" script's answer: the "stream:" answer with a table and a block of code, ten times over.
HEAVY_TABLE: str = "| Client | Asked | Quote | Due |\n| --- | --- | --- | --- |\n" + "\n".join(
    f"| Client {n} | a site and its shop | {1200 + n * 50} EUR | Friday |" for n in range(12)
)
HEAVY_CODE: str = (
    "```python\n" + "\n".join(f"def step_{n}(value: int) -> int:\n    return value * {n}" for n in range(8)) + "\n```"
)
HEAVY_ANSWER: str = (
    "\n\n".join(f"{ANSWER}\n\n{HEAVY_TABLE}\n\n{HEAVY_CODE}" for _ in range(10)) + "\n\nThat is the whole report."
)
# The command "bigcmd:" runs: 50,000 lines of a build's log.
BIG_COMMAND: str = "seq -f 'line %g of the build log: compiling the module and linking its objects' 1 50000"
# The goal of each of the six helpers "helpers:" starts, which the script streams for.
HELPER_GOAL: str = "stream a report for the load check"


# The page "browse:" opens: a button that counts its clicks, a field, and a clock that ticks so the cast sends frames.
# What the page received (its clicks, its field's text) it reports to its own server at /state, which keeps it in
# $DOT_HOME/play-page.json: the end-to-end check reads the page's own state, not Dot's count of what was sent.
PLAY_PAGE: bytes = b"""<!doctype html><html><head><title>DotNext play</title>
<meta name="viewport" content="width=device-width"><style>
body { font: 20px -apple-system, sans-serif; margin: 40px; background: #f4f4f2; color: #222; }
button { font-size: 28px; padding: 24px 48px; border-radius: 16px; border: 0; background: #222; color: #fff; }
input { font-size: 24px; padding: 12px; width: 60%; margin-top: 24px; }
#clock { font-size: 64px; font-variant-numeric: tabular-nums; margin: 24px 0; }
.tall { height: 1600px; background: linear-gradient(#f4f4f2, #c9d3dd); }
</style></head><body>
<h1>Play page</h1><div id="clock">0.0</div>
<button id="press" type="button">Press me</button> <span id="count">0 clicks</span><br>
<input id="field" placeholder="Type here" autocomplete="off"><p id="echo"></p><div class="tall"></div>
<script>
let clicks = 0; const t0 = Date.now();
setInterval(() => { document.getElementById("clock").textContent = ((Date.now() - t0) / 1000).toFixed(1); }, 100);
const count = document.getElementById("count");
const field = document.getElementById("field");
const report = () => fetch("/state?clicks=" + clicks + "&text=" + encodeURIComponent(field.value));
document.getElementById("press").onclick = () => { clicks += 1; count.textContent = clicks + " clicks"; report(); };
field.oninput = () => { document.getElementById("echo").textContent = field.value; report(); };
</script></body></html>"""


class _PlayPage(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parts: SplitResult = urlsplit(self.path)
        if parts.path == "/state":
            asked: dict[str, list[str]] = parse_qs(parts.query, keep_blank_values=True)
            state: dict[str, int | str] = {"clicks": int(asked["clicks"][0]), "text": asked["text"][0]}
            (Path(os.environ["DOT_HOME"]) / "play-page.json").write_text(json.dumps(state), encoding="utf-8")
            self.send_response(204)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(PLAY_PAGE)))
        self.end_headers()
        self.wfile.write(PLAY_PAGE)

    def log_message(self, format: str, *args: object) -> None:
        return None


def serve_play_page() -> str:
    """The play page on a free port of this Mac, served on a thread for the life of the script; its address."""
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _PlayPage)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}/"


class ScriptProvider:
    """Replies by the owner's last words (module docstring); a tool's result is answered with a closing text."""

    def __init__(self, play_page: str) -> None:
        self._calls: int = 0
        self._play_page: str = play_page

    @property
    def name(self) -> str:
        return "ollama"

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self._calls += 1
        # The newest owner's words: the run adds its own notes as user messages that start with "[system note]".
        owners: list[int] = [
            i for i, m in enumerate(request.messages) if m.role == "user" and not m.content.startswith("[")
        ]
        at: int = owners[-1] if owners else -1
        latest: str = request.messages[at].content.strip() if at >= 0 else ""
        owner: str = latest
        # A tool already answered since the owner's words: the step is over, the run ends with a text.
        steps: int = sum(1 for m in request.messages[at + 1 :] if m.role == "tool")
        tools_since: list[str] = [m.tool_name or "" for m in request.messages[at + 1 :] if m.role == "tool"]
        answered: bool = bool(tools_since)
        calls: tuple[ToolCall, ...] = ()
        text: str = ""
        if any(tool.name == "goal_verdict" for tool in request.tools):
            # The goal check asks the same model: the work is taken as done. A run whose record lists no call is
            # reached only as an answer alone (``answer_only``, item 2097), else the check refuses the verdict and the
            # run fails (item 3310: the phone's new chat asks for a one-word reply).
            calls = (
                ToolCall(
                    id=f"call_{self._calls}",
                    name="goal_verdict",
                    arguments={
                        "decision": "achieved",
                        "reason": "The scripted step is done.",
                        "unproven_steps": [],
                        "answer_only": True,
                    },
                ),
            )
        elif latest.startswith("The need:"):
            # Describe what you need (item 2688): the fast model's answer to a sentence, two picks of Dot's own with
            # their why and a one-job bot with two questions, as template_match's prompt asks for.
            text = json.dumps(
                {
                    "picks": [
                        {"id": "copy-editor", "why": "It polishes the draft you describe."},
                        {"id": "research-desk", "why": "It reads the sources and sums them up."},
                    ],
                    "name": "Inbox triager",
                    "questions": ["Which inbox?", "How often?"],
                }
            )
        elif latest.startswith("stream:"):
            return await self._stream(request, sink, steps, 4)
        elif latest.startswith("stream long:"):
            return await self._stream(request, sink, steps, 10)
        elif latest.startswith("heavy:") or latest.startswith(HELPER_GOAL):
            return await self._heavy(request, sink, latest.startswith("heavy:"))
        elif latest.startswith("bigcmd:") and not answered:
            calls = (ToolCall(id=f"call_{self._calls}", name="shell", arguments={"command": BIG_COMMAND}),)
        elif latest.startswith("helpers:") and not answered:
            calls = tuple(
                ToolCall(
                    id=f"call_{self._calls}_{n}",
                    name="delegate",
                    arguments={"goal": f"{HELPER_GOAL} number {n}", "wait": False},
                )
                for n in range(6)
            )
        elif latest.startswith("browse:") and tools_since == ["browser_new_tab"]:
            calls = (
                ToolCall(
                    id=f"call_{self._calls}",
                    name="wait_until",
                    arguments={"command": "test -f /nonexistent-dotnext", "every_s": 5, "within_minutes": 8},
                ),
            )
        elif latest.startswith("files:") and answered:
            text = (
                "I wrote `dotnext-e2e-report.md`. The page is at "
                f"{self._play_page} and the source at https://example.com/dotnext."
            )
        elif latest.startswith("contacts:") and "use_tools" not in tools_since:
            calls = (ToolCall(id=f"call_{self._calls}", name="use_tools", arguments={"group": "phone_app"}),)
        elif latest.startswith("contacts:") and "phone_contacts_search" not in tools_since:
            calls = (
                ToolCall(
                    id=f"call_{self._calls}",
                    name="phone_contacts_search",
                    arguments={"query": latest.removeprefix("contacts:").strip(), "fields": ["phones"]},
                ),
            )
        elif answered:
            text = f"Done: {owner[:60]}"
        elif latest.startswith("helper:"):
            calls = (
                ToolCall(
                    id=f"call_{self._calls}",
                    name="delegate",
                    arguments={"goal": "wait for the test, then say done", "wait": False},
                ),
            )
        elif latest.startswith("waithelper:"):
            calls = (
                ToolCall(
                    id=f"call_{self._calls}",
                    name="delegate",
                    arguments={"goal": "wait for the test, a long one, then say done", "wait": True},
                ),
            )
        elif "wait for the test" in latest:
            calls = (
                ToolCall(
                    id=f"call_{self._calls}",
                    name="wait_until",
                    arguments={
                        "command": "test -f /nonexistent-dotnext",
                        "every_s": 5,
                        "within_minutes": 5 if "a long one" in latest else 1.5,
                    },
                ),
            )
        elif latest.startswith("browse:"):
            calls = (ToolCall(id=f"call_{self._calls}", name="browser_new_tab", arguments={"url": self._play_page}),)
        elif latest.startswith("wait:"):
            calls = (
                ToolCall(
                    id=f"call_{self._calls}",
                    name="wait_until",
                    arguments={"command": "test -f /nonexistent-dotnext", "every_s": 5, "within_minutes": 2},
                ),
            )
        elif latest.startswith("approve:"):
            calls = (
                ToolCall(
                    id=f"call_{self._calls}", name="shell", arguments={"command": "touch /tmp/dotnext-e2e-approved"}
                ),
            )
        elif latest.startswith("question:"):
            calls = (
                ToolCall(
                    id=f"call_{self._calls}",
                    name="ask_user",
                    arguments={
                        "question": "Which day suits you for the test?",
                        "options": [{"label": "Monday", "recommended": True}, {"label": "Tuesday"}],
                        "wait": True,
                    },
                ),
            )
        elif latest.startswith("secret:"):
            calls = (
                ToolCall(
                    id=f"call_{self._calls}",
                    name="ask_secret",
                    arguments={
                        "name": "DOTNEXT_E2E_TOKEN",
                        "label": "A test token",
                        "why": "The e2e check gives a made-up value.",
                    },
                ),
            )
        elif latest.startswith("tools:"):
            calls = (
                ToolCall(
                    id=f"call_{self._calls}a",
                    name="update_plan",
                    arguments={
                        "steps": [
                            {"text": "Read the notes", "status": "in_progress"},
                            {"text": "Answer", "status": "pending"},
                        ]
                    },
                ),
                ToolCall(id=f"call_{self._calls}b", name="read_file", arguments={"path": "/etc/hosts"}),
                ToolCall(
                    id=f"call_{self._calls}c", name="read_file", arguments={"path": "/nonexistent/dotnext-e2e.txt"}
                ),
            )
        elif latest.startswith("files:"):
            calls = (
                ToolCall(
                    id=f"call_{self._calls}",
                    name="write_file",
                    arguments={
                        "path": "dotnext-e2e-report.md",
                        "content": "# E2E report\n\nWritten by the e2e check.\n",
                    },
                ),
            )
        elif latest.startswith("write:"):
            calls = (
                ToolCall(
                    id=f"call_{self._calls}",
                    name="write_file",
                    arguments={"path": "dotnext-e2e-note.txt", "content": "Written by the e2e check.\n"},
                ),
            )
        elif latest.startswith("draft:"):
            calls = (
                ToolCall(
                    id=f"call_{self._calls}",
                    name="draft_message",
                    arguments={
                        "channel": "mail",
                        "to": ["owner@example.com"],
                        "subject": "E2E draft",
                        "body": "Hello from the e2e check.",
                    },
                ),
            )
        elif latest.startswith("bg:"):
            calls = (
                ToolCall(
                    id=f"call_{self._calls}",
                    name="terminal_open",
                    arguments={"command": "sleep 600", "background": True},
                ),
            )
        elif latest.startswith("fail:"):
            raise RuntimeError("the scripted model failed on purpose")
        elif latest.startswith("quiet:"):
            await asyncio.sleep(900)
            text = f"Quietly: {owner[:60]}"
        elif latest.startswith("slow:"):
            await asyncio.sleep(8)
            text = f"Slowly: {owner[:60]}"
        elif latest.startswith("<<OWNER"):
            # The bot instructions writer's question (item 2150): a draft its check passes.
            text = (
                "## Role and goal\nYou watch what the owner named and report it.\n\n"
                "## Way of working\n1. Read what is new. Check: every new item is listed.\n\n"
                "## When something fails\n| Failure | Fix |\n|---|---|\n| A source does not open | Report it and stop |"
            )
        else:
            text = f"Echo: {owner[:80]}"
        for word in text.split(" "):
            await sink(StreamDelta(kind="text", text=word + " "))
        return ModelReply(
            model=request.model,
            text=text,
            thinking="",
            tool_calls=calls,
            usage=Usage(input_tokens=100, output_tokens=10, cached_tokens=0),
            finish="tool_calls" if calls else "stop",
            raw_finish="tool_calls" if calls else "stop",
            raw=(),
        )

    async def _stream(self, request: ChatRequest, sink: DeltaSink, steps: int, reads: int) -> ModelReply:
        """One step of the "stream:" script: thinking and a file read for the first ``reads`` steps (4, or 12 for
        "stream long:", about 45 s, which outlasts the app's time away in the check of what an unseen run costs),
        then the long answer."""
        thinking: str = " ".join(THOUGHT for _ in range(4))
        for word in thinking.split(" "):
            await sink(StreamDelta(kind="thinking", text=word + " "))
            await asyncio.sleep(0.025)
        calls: tuple[ToolCall, ...] = ()
        text: str = ""
        if steps < reads:
            # A file of its own each step past the fourth: the loop stops a step repeated four times as no progress.
            path: str = "/etc/hosts" if steps < 4 else LONG_READS[steps % len(LONG_READS)]
            calls = (ToolCall(id=f"call_{self._calls}", name="read_file", arguments={"path": path}),)
        else:
            text = ANSWER
            for word in text.split(" "):
                await sink(StreamDelta(kind="text", text=word + " "))
                await asyncio.sleep(0.025)
        return ModelReply(
            model=request.model,
            text=text,
            thinking=thinking,
            tool_calls=calls,
            usage=Usage(input_tokens=100, output_tokens=400, cached_tokens=0),
            finish="tool_calls" if calls else "stop",
            raw_finish="tool_calls" if calls else "stop",
            raw=(),
        )

    async def _heavy(self, request: ChatRequest, sink: DeltaSink, whole: bool) -> ModelReply:
        """The "heavy:" script (``whole``: a thought of about 1,500 words and the long answer) or a helper's report (a
        tenth of each), a word every 10 ms."""
        thinking: str = " ".join(THOUGHT for _ in range(40 if whole else 4))
        text: str = HEAVY_ANSWER if whole else f"{ANSWER}\n\n{HEAVY_TABLE}"
        for kind, words in (("thinking", thinking), ("text", text)):
            for word in words.split(" "):
                await sink(StreamDelta(kind=kind, text=word + " "))
                await asyncio.sleep(0.01)
        return ModelReply(
            model=request.model,
            text=text,
            thinking=thinking,
            tool_calls=(),
            usage=Usage(input_tokens=100, output_tokens=4000, cached_tokens=0),
            finish="stop",
            raw_finish="stop",
            raw=(),
        )

    async def model_info(self, model: str) -> ModelInfo:
        return ModelInfo(
            id=model,
            vision=False,
            tools=True,
            thinking=False,
            efforts=(),
            free=False,
        )

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return (await self.model_info("scripted"),)

    async def aclose(self) -> None:
        return None


def prepare_home(model: str, approvals: str, chat_tasks: int, talk: bool) -> None:
    """Refuses a home that may be the owner's, then writes the throwaway home's config (``model``, ``approvals``, the
    tasks a chat may hold at once, ``chat_tasks``, and Talk switched on when ``talk``)."""
    for name in ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR"):
        if name not in os.environ:
            raise SystemExit(f"{name} must name a throwaway folder")
    # A throwaway home never fetches the memory's model, 574 MB (item 4420).
    os.environ.setdefault("DOT_MEMORY_MODEL_URL", "")
    home: Path = Path(os.environ["DOT_HOME"])
    config: Path = home / "config.toml"
    # Only a throwaway home: one that does not exist yet, an empty one, or one this script made before (its config
    # starts with the mark). Anything else may be the owner's own Dot, whose config this would replace.
    made_here: bool = config.exists() and config.read_text(encoding="utf-8").startswith(CONFIG_MARK)
    if home.exists() and any(home.iterdir()) and not made_here:
        raise SystemExit(f"DOT_HOME={home} is not empty and was not made by this script: give it a mktemp -d folder")
    ensure_layout()
    config.write_text(
        f'{CONFIG_MARK}\n[models]\nmain = "{model}"\n\n[browser]\nheadless = true\n\n'
        # No floor of free space: a check of the phone is not refused (507) by how full the Mac it runs on is.
        f'[policy]\napprovals = "{approvals}"\n\n[store]\nmin_free_gb = 0\n\n[agent]\nchat_tasks = {chat_tasks}\n'
        # The walks check every control, so developer mode (item 3020) is on: the phone shows them all.
        "\n[assistant]\ndeveloper_mode = true\n" + ("\n[voice]\nlive = true\n" if talk else ""),
        encoding="utf-8",
    )


async def seed(runtime: Runtime) -> None:
    """A note the owner wrote and a tainted run's rewrite of it, which waits for the owner as a proposal."""
    note = await runtime.store.add_memory(
        "The owner prefers short answers.", ("owner",), source_run=None, agent_id=None, vector=None, tainted=False
    )
    await runtime.store.update_memory(
        note.id,
        "The owner prefers short answers, with the commands written out in full.",
        ("owner",),
        vector=None,
        source_run="run_e2e_seed",
        tainted=True,
        new_expiry=None,
        seen=None,
    )
    notification_chat: ThreadRecord = await runtime.store.create_thread("E2E Notified Chat", "ui")
    notification_run: RunRecord = await runtime.store.create_run(
        notification_chat.id,
        "Check the notification link.",
        "task",
        MODEL,
        None,
        "ui",
        "medium",
        "standard",
        None,
        "supervised",
        False,
        None,
        None,
    )
    await runtime.store.finish_run(notification_run.id, "done", "The notification link was checked.")


async def seed_work(runtime: Runtime) -> None:
    """An agent, Scribe, with two messages between Dot and Scribe, one answered and one still at work, and a group chat
    of Scribe, Writers, with a chat and its routine: what a group chat's profile lists."""
    store: Store = runtime.store
    scribe = await store.create_agent(
        "Scribe", "Writes the weekly note", "Write the weekly note, short.", None, None, (), None, None
    )
    chat: ThreadRecord = await store.create_thread("Weekly note", "ui")
    lead: RunRecord = await store.create_run(
        chat.id,
        "Hand out the weekly note",
        "task",
        MODEL,
        None,
        "ui",
        "medium",
        "standard",
        None,
        "supervised",
        False,
        None,
        None,
    )
    await store.finish_run(lead.id, "done", "Handed out.")
    asked: RunRecord = await store.create_run(
        chat.id,
        "Which topics fit this week?",
        "task",
        MODEL,
        lead.id,
        "team",
        "medium",
        "standard",
        None,
        "supervised",
        False,
        scribe.id,
        None,
    )
    await store.finish_run(asked.id, "done", "Launch, the offsite and the new price list.")
    scribe_run: RunRecord = await store.create_run(
        chat.id,
        "Scribe's own run",
        "task",
        MODEL,
        None,
        "ui",
        "medium",
        "standard",
        None,
        "supervised",
        False,
        scribe.id,
        None,
    )
    await store.create_run(
        chat.id,
        "Is the offsite date final?",
        "task",
        MODEL,
        scribe_run.id,
        "team",
        "medium",
        "standard",
        None,
        "supervised",
        False,
        None,
        None,
    )
    # A group chat of Scribe (item 2289), with a chat the team led and a routine of that chat: a group's profile has
    # what Scribe's has.
    writers = await store.create_team("Writers", "Writes what goes out each week", (scribe.id,), None)
    team_chat: ThreadRecord = await store.create_thread("Launch plan", "ui", writers.id)
    led: RunRecord = await store.create_run(
        team_chat.id,
        "Plan the launch note",
        "task",
        MODEL,
        None,
        "ui",
        "medium",
        "standard",
        None,
        "supervised",
        False,
        None,
        None,
    )
    await store.finish_run(led.id, "done", "Scribe drafts it by Friday.")
    routine: ScheduleRecord = await store.add_schedule(
        "Friday launch note",
        "0 9 * * 5",
        None,
        "Draft the launch note",
        "task",
        time.time() + 86_400,
        UNSET_OPTIONS,
        team_chat.id,
        True,
    )
    await store.link_schedule_thread(team_chat.id, routine.id)


async def _schedule_run(store: Store, name: str, goal: str, status: RunStatus, answer: str) -> RunRecord:
    """A run of a schedule of ``name`` that ended ``status`` with ``answer``, in the schedule's own chat."""
    schedule: ScheduleRecord = await store.add_schedule(
        name, "0 7 * * *", None, goal, "task", time.time() + 86_400, UNSET_OPTIONS, None, True
    )
    chat: ThreadRecord = await store.create_thread(name, "schedule")
    await store.link_schedule_thread(chat.id, schedule.id)
    run: RunRecord = await store.create_run(
        chat.id, goal, "task", MODEL, None, "schedule", "medium", "standard", None, "yolo", False, None, None
    )
    await store.finish_run(run.id, status, answer)
    return run


async def seed_activity(runtime: Runtime) -> None:
    """What the Activity tab shows (module docstring): runs of schedules, decisions made for the owner, drafts, a thing
    on Dot's list."""
    store: Store = runtime.store
    mail: RunRecord = await _schedule_run(
        store,
        "Client mail check",
        "Read new client mail and draft replies.",
        "done",
        "Two clients wrote; both replies are drafted for you.",
    )
    await _schedule_run(
        store, "Nightly backup", "Back up the projects folder.", "failed", "The backup disk was not mounted."
    )
    for decided_by in ("yolo", "yolo", "reviewer"):
        asked: ApprovalRecord = await store.create_approval(mail.id, "shell", "Run a command", "medium", {})
        await store.decide_approval(asked.id, "approved", decided_by, "")
    await store.add_draft(
        mail.id,
        "mail",
        ["ayse@example.com"],
        [],
        "Re: The March invoice",
        "Hi Ayşe,\n\nThanks, the invoice is paid; the receipt is attached.\n\nŞenol",
        None,
    )
    refused: DraftRecord = await store.add_draft(
        mail.id, "message", ["+90 555 111 22 33"], [], "", "Running ten minutes late, see you at the café.", None
    )
    await store.claim_draft(refused.id, list(refused.to), [], "", refused.body)
    await store.settle_draft(refused.id, "Messages could not reach the number.")
    await store.add_todo(
        "Tidy the Downloads folder",
        "tidy the downloads folder",
        "It holds 2,000 files from the last year.",
        "run",
        mail.id,
        False,
    )


class TalkSetupGate:
    """Only for the throwaway simulator daemon: the test, not a timer, releases each pending provider setup."""

    def __init__(self) -> None:
        self.waiting = asyncio.Event()
        self.mic = asyncio.Event()
        self.pending: asyncio.Future[str | None] | None = None

    async def wait(self) -> str:
        self.pending = asyncio.get_running_loop().create_future()
        self.mic.clear()
        self.waiting.set()
        try:
            state = await asyncio.wait_for(self.pending, 45)
            if state is None:
                raise RuntimeError("Gemini Live refused the setup (fixture denied setup)")
            return state
        finally:
            self.waiting.clear()
            self.pending = None

    def decide(self, state: str | None) -> None:
        if self.pending is None or self.pending.done():
            raise HTTPException(409, "no pending voice setup")
        self.pending.set_result(state)

    def mount(self, app: FastAPI) -> None:
        @app.get("/api/fixture/talk/waiting", status_code=204)
        async def waiting() -> None:
            await asyncio.wait_for(self.waiting.wait(), 10)

        @app.get("/api/fixture/talk/microphone", status_code=204)
        async def microphone() -> None:
            await asyncio.wait_for(self.mic.wait(), 8)

        @app.post("/api/fixture/talk/{answer}", status_code=204)
        async def release(answer: str) -> None:
            states = {"accept": "listening", "greet": "speaking", "think": "thinking", "refuse": None}
            if answer not in states:
                raise HTTPException(400, "unknown voice fixture action")
            self.decide(states[answer])


class ListeningConversation:
    """Gemini Live's stand-in for ``--talk`` (item 2743): it logs, each second, the microphone frames it got, their
    bytes and the loudest frame's level (``talk_stand_in_heard``), and at the start says a caption and plays half a
    second of a 440 Hz tone at the voice's 24 kHz, so the phone's player runs too."""

    def __init__(self, send_bytes: SendBytes, send_text: SendText, work: Work, gate: TalkSetupGate | None) -> None:
        self.gate = gate
        self.send_bytes: SendBytes = send_bytes
        self.send_text: SendText = send_text
        self.second: int = int(time.monotonic())
        self.frames: int = 0
        self.bytes: int = 0
        self.loudest: float = 0.0
        self.total: int = 0

    async def start(self) -> None:
        first_state = "listening" if self.gate is None else await self.gate.wait()
        await self.send_text(json.dumps({"type": "state", "state": first_state}))
        caption: dict[str, str | bool] = {"type": "caption", "who": "agent", "text": "stand-in hears", "final": True}
        await self.send_text(json.dumps(caption))
        tone: bytes = b"".join(
            int(0.3 * 32767 * math.sin(2 * math.pi * 440 * n / 24_000)).to_bytes(2, "little", signed=True)
            for n in range(12_000)
        )
        for start in range(0, len(tone), 4800):
            await self.send_bytes(tone[start : start + 4800])

    async def feed_mic(self, pcm: bytes) -> None:
        if self.gate is not None and pcm:
            self.gate.mic.set()
        now: int = int(time.monotonic())
        if now != self.second:
            self.flush()
            self.second = now
        samples: int = len(pcm) // 2
        energy: float = sum(
            int.from_bytes(pcm[i : i + 2], "little", signed=True) ** 2 for i in range(0, samples * 2, 2)
        )
        self.loudest = max(self.loudest, math.sqrt(energy / max(1, samples)) / 32768)
        self.frames += 1
        self.bytes += len(pcm)
        self.total += 1

    def flush(self) -> None:
        if self.frames:
            log.info(
                "talk_stand_in_heard",
                frames=self.frames,
                bytes=self.bytes,
                loudest=round(self.loudest, 4),
                total_frames=self.total,
            )
        self.frames, self.bytes, self.loudest = 0, 0, 0.0

    async def say(self, text: str) -> int:
        return 0

    async def aclose(self) -> None:
        self.flush()


async def listening_factory(
    voice: VoiceConfig, words: TalkWords, key: str, choice: TalkChoice, *, gate: TalkSetupGate | None = None
) -> ConversationFactory:
    def make(send_bytes: SendBytes, send_text: SendText, work: Work) -> Conversation:
        return ListeningConversation(send_bytes, send_text, work, gate)

    return make


class HoldAccepts:
    """Holds for 3 s the phone's sending of a message whose words start with "hold:" (item 1927), so that a test sees
    it pending under the owner's bubble before the daemon takes it; with ``slow_deletes`` above 0, holds a delete of
    chats that long (item 1985), as a Mac far away or busy answers."""

    def __init__(self, app: ASGIApp, slow_deletes: float) -> None:
        self.app: ASGIApp = app
        self.slow_deletes: float = slow_deletes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope.get("method") == "DELETE"
            and scope.get("path") == "/api/threads"
            and self.slow_deletes > 0
        ):
            await asyncio.sleep(self.slow_deletes)
        if scope["type"] != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return
        chunks: list[bytes] = []
        more: bool = True
        while more:
            message: Message = await receive()
            chunks.append(message.get("body", b""))
            more = bool(message.get("more_body", False))
        body: bytes = b"".join(chunks)
        if b'"hold:' in body:
            await asyncio.sleep(3)
        replayed: bool = False

        async def replay() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


async def serve(
    port: int, seeded: bool, activity: bool, work: bool, scripted: bool, slow_deletes: float, talk: bool
) -> None:
    home: Path = Path(os.environ["DOT_HOME"])
    if talk:
        # The stand-in sends nothing to Google: the key only lets the daemon's readiness check pass.
        os.environ["GOOGLE_API_KEY"] = "e2e-talk-stand-in"
    runtime: Runtime = await build_runtime(load_config(home / "config.toml"))
    play_page: str = serve_play_page()
    print(f"PLAY {play_page}", flush=True)
    if scripted:
        await runtime.router.register("ollama", ScriptProvider(play_page))
    if seeded:
        await seed(runtime)
    if activity:
        await seed_activity(runtime)
    if work:
        await seed_work(runtime)
    manager: RunManager = RunManager(runtime)
    stopping: asyncio.Event = asyncio.Event()
    listener = bind_listener("127.0.0.1", port)
    gate = TalkSetupGate() if talk and "--hold-talk" in sys.argv[2:] else None
    context: ServerContext = ServerContext(
        runtime=runtime,
        manager=manager,
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=port,
        started_at=time.time(),
        stopping=stopping,
        talk=partial(listening_factory, gate=gate) if talk else None,
    )
    app = create_app(context)
    if gate is not None:
        gate.mount(app)
    server: DotServer = DotServer(serving_config(HoldAccepts(app, slow_deletes)), stopping)
    serving: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
    watching: asyncio.Task[None] = asyncio.create_task(watch_revisions(runtime.store, runtime.bus))
    # As the smoke tests wait for it: the server says it started by a flag, not an event.
    while not server.started:  # noqa: ASYNC110
        await asyncio.sleep(0.05)
    print(f"READY {port} {TOKEN}", flush=True)
    try:
        await serving
    finally:
        watching.cancel()
        await manager.shutdown()
        await close_runtime(runtime)


def slow_deletes_argument(args: list[str]) -> float:
    """The seconds ``--slow-deletes <s>`` holds a delete of chats, else none."""
    if "--slow-deletes" not in args:
        return 0.0
    at: int = args.index("--slow-deletes")
    if at + 1 >= len(args):
        raise SystemExit("--slow-deletes needs a number of seconds")
    return float(args[at + 1])


def model_argument(args: list[str]) -> str:
    """The model ``--model <ref>`` names, else the script's own."""
    if "--model" not in args:
        return MODEL
    at: int = args.index("--model")
    if at + 1 >= len(args):
        raise SystemExit("--model needs a model reference, such as claude_code:haiku")
    return args[at + 1]


def approvals_argument(args: list[str]) -> str:
    """The approval mode ``--approvals <mode>`` names (``yolo`` for the load check's command), else supervised."""
    if "--approvals" not in args:
        return "supervised"
    at: int = args.index("--approvals")
    if at + 1 >= len(args):
        raise SystemExit("--approvals needs a mode, such as yolo")
    return args[at + 1]


def chat_tasks_argument(args: list[str]) -> int:
    """The tasks a chat may hold at once, ``--chat-tasks <n>`` (above 1, a message's router sends ``/new <words>`` to a
    task of its own, item 2012), else one."""
    if "--chat-tasks" not in args:
        return 1
    at: int = args.index("--chat-tasks")
    if at + 1 >= len(args):
        raise SystemExit("--chat-tasks needs a number, such as 3")
    return int(args[at + 1])


if __name__ == "__main__":
    chosen: str = model_argument(sys.argv[2:])
    prepare_home(chosen, approvals_argument(sys.argv[2:]), chat_tasks_argument(sys.argv[2:]), "--talk" in sys.argv[2:])
    asyncio.run(
        serve(
            int(sys.argv[1]),
            "--seed" in sys.argv[2:],
            "--seed-activity" in sys.argv[2:],
            "--seed-work" in sys.argv[2:],
            chosen == MODEL,
            slow_deletes_argument(sys.argv[2:]),
            "--talk" in sys.argv[2:],
        )
    )
