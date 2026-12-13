"""The records of the timing harness (item 3031): a task as data, and what one sample of it left behind."""

from typing import Annotated, Literal, get_args

from pydantic import Field

from dotagent.core.types import FrozenModel, JsonObject
from dotagent.evals.types import SiteEndpoint, SitePage

type Surface = Literal["browser", "mac"]
# ``new``: the first time the task is done in a home. ``repeated``: the same task again, in a home where its base task
# was done once before. ``ui_changed``: the same goal against a page or window whose labels and layout changed, in a
# home where the base task was done once before on the unchanged one.
type Group = Literal["new", "repeated", "ui_changed"]
GROUPS: tuple[Group, ...] = get_args(Group.__value__)
# How a Mac task is judged: a preferences file read back through ``defaults``, or what the fixture window logged.
type MacKind = Literal["defaults", "window"]
type Variant = Literal["a", "b"]


class ActStep(FrozenModel):
    """One step of a reference act call: ``target`` is the role and accessible name of the element as the snapshot
    prints them (``textbox "Full name"``), found in the page the solver last read."""

    action: str
    target: str | None
    text: str | None
    expect_text: str | None


class Open(FrozenModel):
    kind: Literal["open"]
    path: str


class Act(FrozenModel):
    kind: Literal["act"]
    steps: tuple[ActStep, ...]


class Finish(FrozenModel):
    kind: Literal["finish"]
    answer: str


type Op = Annotated[Open | Act | Finish, Field(discriminator="kind")]


class Expect(FrozenModel):
    """What a local page's server took at one endpoint: exactly ``count`` requests, the first of which sent exactly
    ``fields`` (no field more, none different)."""

    at: str
    count: int = Field(ge=1)
    fields: dict[str, str]


class BrowserTask(FrozenModel):
    """A browser task on a local site. ``base`` is the task a repeated or changed one follows. ``marker`` is the text a
    tool result holds once the agent has read the page the work starts from: the first useful result. ``plan`` is the
    reference solution the offline solver plays (:mod:`dotagent.evals.perf.solver`)."""

    id: str = Field(pattern=r"^b[0-9]{2}$")
    group: Group
    base: str | None
    title: str
    goal: str
    marker: str
    pages: tuple[SitePage, ...]
    endpoints: tuple[SiteEndpoint, ...]
    expect: tuple[Expect, ...]
    plan: tuple[Op, ...]


class MacTask(FrozenModel):
    """A local Mac task, judged by a read-back. ``defaults`` tasks work on a preferences file in the run's workspace
    (``{plist}`` in the goal), seeded with ``seed`` and expected to hold ``expected`` afterwards; ``window`` tasks drive
    the fixture window of ``tests/fixtures/dot_perf_app.py`` in ``variant`` and expect its Save to log ``expected``."""

    id: str = Field(pattern=r"^m[0-9]{2}$")
    group: Group
    base: str | None
    kind: MacKind
    variant: Variant
    title: str
    goal: str
    marker: str
    seed: JsonObject
    expected: JsonObject
    reference: tuple[str, ...]
