"""What the ``claude`` program gives a model that runs for Dot, read from the first line it writes, with no model called
(item 3894). A version that brings a built-in Dot does not know passes ``--version`` and the list of models, and then
ends every run on the plan at its first line, as 2.1.352 did (item 3481). So an update is held to a run's own rule
before runs meet it."""

import socket
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

from dotagent.claude_code.env import claude_env
from dotagent.claude_code.models import catalog_argv, first_answer
from dotagent.claude_code.stream import ClaudeEvent, Init, added_to_a_run, read_line, user_line


@contextmanager
def _no_model() -> Iterator[str]:
    """An address of this Mac nobody answers at, in place of Anthropic's. The program writes its first line only once
    it has a message, and asks the model next, with the owner's sign-in. The port is held and never listened on, so that
    call is refused and no other program can take the port and read it. Measured on 2.1.355 on 2026-12-22: the line
    comes after 0.1 seconds and lists the built-ins a run's does."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as held:
        held.bind(("127.0.0.1", 0))
        yield f"http://127.0.0.1:{held.getsockname()[1]}"


def _without_proxy(env: Mapping[str, str]) -> dict[str, str]:
    """``env`` with no proxy named: one would be handed the call that is to reach nobody."""
    return {name: value for name, value in env.items() if not name.lower().endswith("_proxy")}


def _init_of_line(line: str) -> Init | None:
    event: ClaudeEvent | None = read_line(line)
    return event if isinstance(event, Init) else None


async def first_line_problem(program: Path, login_env: Mapping[str, str]) -> str | None:
    """Why a run on ``program`` would end at its first line, ``None`` when it would not. Dot's own tools are not
    looked for: this start has no door. Raises :class:`~dotagent.core.errors.ClaudeCodeError` when no first line
    comes."""

    with _no_model() as address:

        def env_in(scratch: Path) -> dict[str, str]:
            return _without_proxy(claude_env(login_env, scratch)) | {"ANTHROPIC_BASE_URL": address}

        init: Init = await first_answer(catalog_argv(str(program)), env_in, user_line(".", ()), _init_of_line)
    added: list[str] = added_to_a_run(init, "")
    return "; ".join(added) if added else None
