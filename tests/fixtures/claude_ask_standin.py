"""A stand-in for ``claude -p --output-format json`` as a single call of Dot's starts it (item 1017): it writes what it
was started with (its arguments, its environment's names, the mode of its system prompt file, its input) to the folder
of its first argument, and answers as the program does, a JSON list of its lines, as the file ``mode`` there says:
``tool`` (the model was given a tool of the program's own),
``limit`` (the plan's window refused the call), ``text`` (a text answer) or ``broken`` (a text answer, then an exit
with 1). A request for its models (item 1367: no
system prompt file, an ``initialize`` control request on its input) gets the list Claude Code 2.1.330 gave
(``claude_models_response.json``) and nothing is written."""

import json
import os
import stat
import sys
import time
from pathlib import Path

record: Path = Path(sys.argv[1])
argv: list[str] = sys.argv[2:]
if argv == ["--version"]:
    # The version Dot was measured on (item 1673).
    sys.stdout.write("2.1.331 (Claude Code)\n")
    sys.exit(0)
if "--system-prompt-file" not in argv:
    sys.stdin.readline()
    sys.stdout.write((Path(__file__).parent / "claude_models_response.json").read_text(encoding="utf-8"))
    sys.stdout.flush()
    sys.exit(0)
system_file: Path = Path(argv[argv.index("--system-prompt-file") + 1])
asked: str = sys.stdin.read()
(record / "started.json").write_text(
    json.dumps(
        {
            "argv": argv,
            "env": sorted(os.environ),
            "system_mode": stat.S_IMODE(system_file.stat().st_mode),
            "system": system_file.read_text(encoding="utf-8"),
            "stdin": asked,
            "cwd": os.getcwd(),
        }
    ),
    encoding="utf-8",
)
mode: str = (record / "mode").read_text(encoding="utf-8").strip()
built_in: list[dict[str, str]] = [
    {"name": "cc-plugin-privacy", "path": "builtin", "source": "cc-plugin-privacy@builtin"}
]
tools: list[str] = (["StructuredOutput"] if "--json-schema" in argv else []) + (["Bash"] if mode == "tool" else [])
init: dict[str, object] = {
    "type": "system",
    "subtype": "init",
    "tools": tools,
    "mcp_servers": [],
    "slash_commands": [],
    "skills": [],
    "plugins": built_in,
}
status: str = "rejected" if mode == "limit" else "allowed"
window: dict[str, object] = {
    "type": "rate_limit_event",
    "rate_limit_info": {"status": status, "resetsAt": int(time.time()) + 7200, "rateLimitType": "five_hour"},
}
usage: dict[str, int] = {
    "input_tokens": 2,
    "cache_creation_input_tokens": 1200,
    "cache_read_input_tokens": 300,
    "output_tokens": 80,
}
plain: bool = mode in ("text", "broken")
structured: dict[str, object] = {"answer": "A structured answer."}
result: dict[str, object] = (
    {"type": "result", "subtype": "error", "is_error": True, "result": "You've hit your limit"}
    if mode == "limit"
    else {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": "A plain answer." if plain else json.dumps(structured),
        "stop_reason": "end_turn" if plain else "tool_use",
        "usage": usage,
        **({} if plain else {"structured_output": structured}),
    }
)
sys.stdout.write(json.dumps([init, window, result]))
if mode == "broken":
    sys.exit("the session could not be closed")
