"""What each chat's browser did that a site action can be saved from, and where a replay that missed may go on
(item 2638). Kept in the browser session's memory, by chat, and gone with the daemon: the last
:data:`TRAIL_ENTRIES` ``browser_act`` calls of a chat whose steps all went through, and the one resume each chat holds
after a replay stopped at a step it could not find. The same calls are kept by run as well (item 2742), the first
:data:`RUN_ENTRIES` of each, which a schedule's run that ended done is recorded from and which its end lets go."""

from dataclasses import dataclass

from dotagent.browser.site_actions import TrailEntry
from dotagent.browser.snapshot import SnapshotLine

TRAIL_ENTRIES: int = 30
# A job's recording is its first batches (item 2742): the ones after these are never part of it.
RUN_ENTRIES: int = 40


@dataclass(frozen=True, slots=True)
class PeekedLines:
    """A tab's snapshot lines as its last view read them, the address they were read at, and whether they were of a
    part of the page only."""

    url: str
    lines: tuple[SnapshotLine, ...]
    partial: bool


@dataclass(frozen=True, slots=True)
class Resume:
    """Where a replay that missed a step goes on: the action and its version, the batch and step (from 0) it stopped
    before, the tab's address then, and the values it was given. ``token`` is what the model hands back with its fix;
    a resume is claimed once."""

    token: str
    site: str
    name: str
    version: int
    batch: int
    step: int
    url: str
    values: tuple[tuple[str, str], ...]


class SiteTrail:
    """The trail and the resumes of every chat of a browser session."""

    def __init__(self) -> None:
        self._entries: dict[str, tuple[TrailEntry, ...]] = {}
        self._resumes: dict[str, Resume] = {}
        self._runs: dict[str, tuple[TrailEntry, ...]] = {}

    def note(self, thread_id: str, entry: TrailEntry) -> None:
        kept: tuple[TrailEntry, ...] = (*self._entries.get(thread_id, ()), entry)
        self._entries[thread_id] = kept[-TRAIL_ENTRIES:]

    def note_for_run(self, run_id: str, thread_id: str, entry: TrailEntry) -> None:
        """:meth:`note`, and the entry kept under the run too while it has fewer than :data:`RUN_ENTRIES`."""
        self.note(thread_id, entry)
        held: tuple[TrailEntry, ...] = self._runs.get(run_id, ())
        if len(held) < RUN_ENTRIES:
            self._runs[run_id] = (*held, entry)

    def take_run(self, run_id: str) -> tuple[TrailEntry, ...]:
        """The entries kept under the run, oldest first, let go: a run takes them once, as it ends."""
        return self._runs.pop(run_id, ())

    def last(self, thread_id: str, count: int) -> tuple[TrailEntry, ...]:
        """The chat's last ``count`` entries, oldest first; fewer when it has fewer."""
        return self._entries.get(thread_id, ())[-count:] if count > 0 else ()

    def keep_resume(self, thread_id: str, resume: Resume) -> None:
        """Keep ``resume`` as the chat's one resume, in place of any before it."""
        self._resumes[thread_id] = resume

    def held_resume(self, thread_id: str, token: str) -> Resume | None:
        """The chat's resume when ``token`` is its own, left where it is; ``None`` otherwise."""
        held: Resume | None = self._resumes.get(thread_id)
        return None if held is None or held.token != token.strip() else held

    def claim_resume(self, thread_id: str, resume: Resume) -> bool:
        """Take ``resume`` so that it is never used twice: whether it was still the chat's."""
        if self._resumes.get(thread_id) != resume:
            return False
        del self._resumes[thread_id]
        return True


def resume_token(name: str, version: int, batch: int, step: int) -> str:
    """The name of a resume, as the model hands it back: the action, its version, the batch and the step it stopped
    before (from 1). It is no secret: what binds a resume is that it is the chat's one resume, claimed once, with the
    tab still where the replay stopped (:meth:`SiteTrail.claim_resume` and the replay's own check)."""
    return f"{name}@v{version}:{batch + 1}.{step + 1}"
