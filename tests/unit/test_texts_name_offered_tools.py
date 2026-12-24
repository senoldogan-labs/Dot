"""What a model reads names only the tools of its run (item 4100): the system prompt, in both styles, the note of how
the run was started and the descriptions of the tools it is offered are built for the kinds of run Dot starts, from the
real registry, and no tool the run does not have is named in them. A name is looked for only when it holds a ``_``: a
one-word tool name (shell, memory, delegate) is also an English word."""

import json
import re
from collections.abc import Callable
from pathlib import Path

import pytest

from dotagent.agent.loop import NOT_FOR_DELEGATED_RUNS
from dotagent.agent.prompt import CHARACTER, PromptInputs, build_system_prompt, collect_prompt_inputs, started_note
from dotagent.config import PromptStyle
from dotagent.llm.types import ToolSpec
from dotagent.store.models import RunMode

# Every built-in tool, the desktop's among them, as ``test_prompt_surface.py`` holds it current. It is read from the
# file because building the desktop's tools needs macOS's frameworks, and this test runs anywhere.
_SURFACE: Path = Path(__file__).resolve().parent.parent / "fixtures" / "prompt_surface" / "tools.json"
_SPECS: tuple[ToolSpec, ...] = tuple(
    ToolSpec.model_validate(tool) for tool in json.loads(_SURFACE.read_text(encoding="utf-8"))
)
_NAMES: frozenset[str] = frozenset(spec.name for spec in _SPECS if "_" in spec.name)
_NAMED: re.Pattern[str] = re.compile(r"(?<![\w.])(" + "|".join(sorted(_NAMES, key=len, reverse=True)) + r")(?![\w])")


def _inputs(mode: RunMode, source: str, tools: list[str], style: PromptStyle) -> PromptInputs:
    return collect_prompt_inputs(
        mode,
        source,
        "balanced",
        "ask",
        "wait",
        False,
        False,
        Path("/tmp/work"),
        (),
        0,
        tools,
        (),
        0,
        (),
        None,
        (),
        (),
        None,
        style,
    )


def _without(*gone: str) -> Callable[[list[str]], list[str]]:
    return lambda names: [name for name in names if name not in gone]


def _prefixed(*prefixes: str) -> Callable[[list[str]], list[str]]:
    return lambda names: [name for name in names if not name.startswith(prefixes)]


# Each kind of run: its mode, how it was started, the tools it is left with, and whether the descriptions of those
# tools are read too (a list of a bot's own cuts through what a description says of its neighbours).
_KINDS: dict[str, tuple[RunMode, str, Callable[[list[str]], list[str]], bool]] = {
    "task": ("task", "ui", _without(), True),
    "chat": ("chat", "ui", _without("finish"), True),
    "schedule": ("task", "schedule", _without(), True),
    "voice": ("task", "voice", _without(), True),
    "desktop off": ("task", "ui", _prefixed("desktop_", "apple_script"), True),
    "browser off": ("task", "ui", _prefixed("browser_"), True),
    "no saved login": ("task", "ui", _without("browser_logins", "browser_fill_login"), True),
    "helper": ("task", "delegate", _without(*NOT_FOR_DELEGATED_RUNS), False),
    "research": (
        "research",
        "ui",
        _without(
            "write_file", "edit_file", "shell", "schedule_create", "schedule_delete", "browser_act", "desktop_act"
        ),
        False,
    ),
    "bot with memory": ("task", "ui", lambda names: ["memory", "finish", "ask_user", "ask_secret", "recall"], False),
    "bot that reads": ("task", "ui", lambda names: ["web_search", "web_fetch", "finish", "recall"], False),
}


def _read(kind: str, style: PromptStyle) -> str:
    mode, source, left, described = _KINDS[kind]
    names: list[str] = left([spec.name for spec in _SPECS])
    inputs: PromptInputs = _inputs(mode, source, names, style)
    # The character is the owner's own words (``workspace/dot-character.md``), sent whole to every run.
    texts: list[str] = [build_system_prompt(inputs).replace(CHARACTER, ""), started_note(inputs)]
    if described:
        texts.extend(
            f"{spec.name}: {spec.description} {json.dumps(spec.parameters)}" for spec in _SPECS if spec.name in names
        )
    return "\n".join(texts)


@pytest.mark.parametrize("style", ["full", "lean"])
@pytest.mark.parametrize("kind", list(_KINDS))
def test_a_run_reads_of_no_tool_it_does_not_have(kind: str, style: PromptStyle) -> None:
    offered: frozenset[str] = frozenset(_KINDS[kind][2]([spec.name for spec in _SPECS]))
    told: str = _read(kind, style)
    absent: dict[str, str] = {}
    for found in _NAMED.finditer(told):
        if found.group(1) not in offered:
            absent.setdefault(found.group(1), told[max(0, found.start() - 90) : found.end() + 60])
    assert not absent, "\n".join(f"{name}: …{near}…" for name, near in absent.items())
