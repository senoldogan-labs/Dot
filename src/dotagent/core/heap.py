"""The daemon's heap on macOS (items 730 and 4161). Its malloc keeps the blocks a process frees, dirty, to hand them out
again: a run's step builds and drops megabytes (the conversation sent to the model, the JSON of the request and the
reply, tool output), and what was freed stayed in the daemon's footprint, which Activity Monitor shows as its memory.
With ``MallocSpaceEfficient`` set, malloc gives freed pages back to the system.

Python has an allocator of its own for small objects, in arenas of 1 MB, and gives one back only once it is empty: one
object that lives on among those of a busy hour holds the whole of it. A daemon that had grown to 6 GB stayed there
while it used 250 MB. With ``PYTHONMALLOC=malloc`` the objects live in malloc's own pages, which go back one by one.

Both are read once, when the process starts, so the daemon starts itself again with them: the same process, the same id
and arguments, the variables set. A macOS that does not know the first ignores it, and the processes the daemon starts
(its MCP servers, the desktop helper) inherit it; the second is taken out of what they inherit, as a Python program of
the owner's keeps its own allocator.

Measured on the owner's Mac (macOS 26.6, Python 3.13). Item 730: a process that built and dropped 120 conversations of
400 messages kept 1.1 GB without the first and 9 MB with it. Item 4161, with the first: a page that made 7,000 requests
in Dot's browser took the process to 225 MB, and 210 MB stayed after the browser closed; with the second 180 MB and
87 MB. The runtime alone takes 104 MB and not 126 MB, and three runs of 130 steps took as long as before, though work
on small objects alone (JSON, models) takes a third more of the processor's time.
"""

import os
import sys
from collections.abc import Callable, Mapping, Sequence

SPACE_EFFICIENT_ENV: str = "MallocSpaceEfficient"
_ON: str = "1"
PYTHON_ALLOCATOR_ENV: str = "PYTHONMALLOC"
_SYSTEMS: str = "malloc"

type Exec = Callable[[str, list[str]], object]


def heap_restart(environ: Mapping[str, str], executable: str, argv: Sequence[str]) -> list[str] | None:
    """The arguments to start this process again with, ``executable`` first, when ``environ`` lacks one of the two
    switches; ``None`` when it has both. ``argv`` is the process's own (``sys.orig_argv``), the interpreter's options
    and the module or script included."""
    if len(argv) == 0:
        return None
    if environ.get(SPACE_EFFICIENT_ENV) == _ON and environ.get(PYTHON_ALLOCATOR_ENV) == _SYSTEMS:
        return None
    return [executable, *argv[1:]]


def ensure_space_efficient_heap(exec_process: Exec = os.execv) -> None:
    """Start this process again with both switches, unless it runs with them already. Nothing comes back from a
    restart: the process goes on from its start."""
    arguments: list[str] | None = heap_restart(os.environ, sys.executable, sys.orig_argv)
    if arguments is None:
        os.environ.pop(PYTHON_ALLOCATOR_ENV, None)
        return
    os.environ[SPACE_EFFICIENT_ENV] = _ON
    os.environ[PYTHON_ALLOCATOR_ENV] = _SYSTEMS
    sys.stdout.flush()
    sys.stderr.flush()
    exec_process(sys.executable, arguments)
