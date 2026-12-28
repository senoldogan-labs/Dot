"""The commands Dot runs of git and of GitHub's CLI: one at a time, with a list of words, never a shell, in a
repository's folder; one that fails raises :class:`~dotagent.core.errors.RepairError` with what it said. The check
after an update (:mod:`dotagent.health.deploy`) and the issues of a review's findings (:mod:`dotagent.review_issues`)
run theirs through it."""

import asyncio
from collections.abc import Mapping, Sequence
from pathlib import Path

from dotagent.core.errors import RepairError
from dotagent.tools.shell import kill_group

# What is kept of a command's output, for a failure's context.
_OUTPUT_KEPT: int = 4000


async def command_within(argv: Sequence[str], cwd: Path, env: Mapping[str, str], timeout_s: float) -> str:
    """Run ``argv`` in ``cwd`` and give what it printed. Raises :class:`RepairError` when it fails or takes longer than
    ``timeout_s`` (then it is ended with everything it started)."""
    try:
        process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(cwd),
            env=dict(env),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as error:
        raise RepairError("a command could not start", {"argv": list(argv), "error": str(error)}) from error
    try:
        async with asyncio.timeout(timeout_s):
            out, err = await process.communicate()
    except TimeoutError as error:
        raise RepairError("a command took too long", {"argv": list(argv), "timeout_s": timeout_s}) from error
    finally:
        # However it ended (a time limit, the emergency stop's cancel, the daemon's stop), nothing it started goes on.
        kill_group(process.pid)
        if process.returncode is None:
            await asyncio.shield(process.wait())
    if process.returncode != 0:
        raise RepairError(
            "a command failed",
            {
                "argv": list(argv),
                "code": process.returncode,
                "stderr": err.decode("utf-8", errors="replace")[-_OUTPUT_KEPT:],
                "stdout": out.decode("utf-8", errors="replace")[-_OUTPUT_KEPT:],
            },
        )
    return out.decode("utf-8", errors="replace")
