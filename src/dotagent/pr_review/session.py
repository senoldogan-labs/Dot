"""The review session (item 2428): headless Claude Code on the owner's plan (no API key: the environment of
:func:`dotagent.claude_code.env.claude_env`), a new session each round, knowing nothing of the author's sessions, in the
pull request's worktree. It may only read and search (``Read``, ``Grep``, ``Glob``) the worktree and the brief's
folder, both outside the home folder and ``DOT_HOME``: no shell, no network, no MCP server, no slash command, no other
file, and nothing of the worktree's own Claude Code configuration, as the worktree holds what the pull request's author
wrote. What it reads goes into the findings Dot posts in public, so what it can read is all it could leak."""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path

from dotagent.claude_code.env import claude_env
from dotagent.claude_code.session import NO_MCP, ClaudeOutcome, limited, run_claude
from dotagent.core.errors import RepairError

# The tools of a review session: it reads the checkout, and can change nothing.
REVIEW_TOOLS: tuple[str, ...] = ("Read", "Grep", "Glob")

# The review: the prompt, the worktree, the brief's folder and a scratch folder for Claude Code's own; its
# answer.
type Reviewer = Callable[[str, Path, Path, Path], Awaitable[str]]


def _scoped(folders: Sequence[Path]) -> tuple[str, ...]:
    """The rules that let each review tool reach only ``folders`` (absolute: Claude Code's ``//`` form)."""
    return tuple(f"{tool}(/{folder}/**)" for folder in folders for tool in REVIEW_TOOLS)


def review_argv(program: str, prompt: str, model: str, effort: str, worktree: Path, brief: Path) -> tuple[str, ...]:
    """The command of one review session: ``prompt`` to a new session at ``model`` and ``effort`` (``default``: Claude
    Code's own) that may only read and search the ``worktree`` and the ``brief`` folder. ``--restricted`` confines the
    file tools to those working directories, the allow rules name them alone (``dontAsk`` refuses the rest), and the
    home folder is denied outright; nothing of the worktree's own configuration is taken."""
    chosen: tuple[str, ...] = () if model == "default" else ("--model", model)
    thinking: tuple[str, ...] = () if effort == "default" else ("--effort", effort)
    return (
        program,
        "-p",
        prompt,
        *chosen,
        *thinking,
        "--restricted",
        "--add-dir",
        str(brief),
        "--tools",
        ",".join(REVIEW_TOOLS),
        "--allowedTools",
        *_scoped((worktree, brief)),
        "--disallowedTools",
        *(f"{tool}(~/**)" for tool in REVIEW_TOOLS),
        "--setting-sources",
        "",
        "--strict-mcp-config",
        "--mcp-config",
        NO_MCP,
        "--disable-slash-commands",
        "--no-session-persistence",
        "--permission-mode",
        "dontAsk",
        "--permission-prompts",
        "none",
        "--output-format",
        "stream-json",
        "--verbose",
    )


def claude_reviewer(program: str, model: str, effort: str, timeout_s: float, env: Mapping[str, str]) -> Reviewer:
    """A :data:`Reviewer` that runs the session with Claude Code (``program``) in ``env``, the owner's shell
    environment (under launchd the daemon's own ``PATH`` holds no ``claude``) as :func:`claude_env` strips it, and
    gives its answer's words. Raises :class:`RepairError` when the session fails, the plan's window refused it, or it
    ran past ``timeout_s``."""

    async def review(prompt: str, worktree: Path, brief: Path, scratch: Path) -> str:
        outcome: ClaudeOutcome = await run_claude(
            review_argv(program, prompt, model, effort, worktree, brief),
            worktree,
            claude_env(env, scratch),
            timeout_s,
        )
        if limited(outcome):
            raise RepairError("the Claude plan's window refused the review session", {"text": outcome.text[:500]})
        if not outcome.ok:
            raise RepairError(
                "the review session failed",
                {"text": outcome.text[:500], "timed_out": outcome.timed_out, "exit_code": outcome.exit_code},
            )
        return outcome.text

    return review
