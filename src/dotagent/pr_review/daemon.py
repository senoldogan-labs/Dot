"""The reviewer as the daemon runs it (item 2428): ``gh`` and ``git`` with the daemon's shell environment (the
owner's ``gh`` sign-in), Claude Code with that of the programs Dot starts for itself (a ``PATH`` that finds
``claude``) and as ``[pr_review]`` says, the state under ``DOT_HOME`` and the worktrees in the system's temporary
folder."""

import asyncio
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from dotagent.config import PrReviewConfig
from dotagent.core.command import command
from dotagent.core.errors import ConfigError
from dotagent.pr_review.github import GitHub
from dotagent.pr_review.job import PassReport, PassSettings, review_pass
from dotagent.pr_review.session import claude_reviewer
from dotagent.pr_review.state import state_file


def checkout_of(configured: str) -> Path | None:
    """The git checkout ``[pr_review] repo`` names, or ``None`` when it names none."""
    if not configured:
        return None
    repo: Path = Path(configured).expanduser()
    return repo if (repo / ".git").exists() else None


def scratch_root() -> Path:
    """Where each round's worktree, its brief and Claude Code's own folders are made, and removed once it ends: the
    system's temporary folder, outside the home folder and ``DOT_HOME``, which the session must not reach."""
    return Path(tempfile.gettempdir()).resolve() / "dot-pr-review"


async def daemon_pass(config: PrReviewConfig, env: Mapping[str, str], claude: Mapping[str, str]) -> PassReport:
    """One pass of the reviewer over the open pull requests of ``config.repo``: ``gh`` and ``git`` in ``env``, Claude
    Code in ``claude``, which holds none of the tokens ``[shell] pass_env`` may give the other two."""
    repo: Path | None = await asyncio.to_thread(checkout_of, config.repo)
    if repo is None:
        raise ConfigError("[pr_review] repo is no git checkout", {"repo": config.repo})

    async def run(argv: Sequence[str], cwd: Path) -> str:
        return await command(argv, cwd, env)

    root: Path = scratch_root()
    await asyncio.to_thread(root.mkdir, parents=True, exist_ok=True)
    return await review_pass(
        GitHub(repo, run),
        claude_reviewer(config.claude, config.model, config.effort, config.session_minutes * 60.0, claude),
        state_file(),
        root,
        PassSettings(
            full_rounds=config.full_rounds, max_rounds=config.max_rounds, max_failed_tries=config.max_failed_tries
        ),
    )
