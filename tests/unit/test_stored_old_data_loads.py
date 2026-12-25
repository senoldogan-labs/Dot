"""Old stored data still loads (item 2706): what Dot wrote in its first shape is read by the model of today.

Dot keeps state in its store and in files, as JSON that a pydantic model reads back. ``FrozenModel`` forbids extra
fields, so a field taken out of a model, or a value taken out of a ``Literal``, makes what an older Dot wrote fail to
load: on 2026-12-06 the owner's stored team review stopped loading because ``OverloadKind`` lost ``"routines"``
(PR #1841 repaired it). Each file of ``tests/fixtures/stored_old`` is the OLDEST shape of one stored model that git
history holds, named ``<Model>__<commit>.json`` after the commit that introduced the model (found with
``git log -S 'class <Model>('``). This file loads each through the model as it is now. A failure names the model, the
fixture and each field that does not load, so that it is read as what it is: a change that strands the owner's data.

``test_every_model_read_from_storage_has_a_fixture_or_a_reason`` walks the source for each model that is read with
``model_validate_json`` and fails for one that is in none of :data:`MODELS`, :data:`NOT_YET` and :data:`OUTSIDE`: a
model that is added, or that begins to be read from storage, has to be decided here.
"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from dotagent.agent.attachments import AttachedFile, StoredAttachment
from dotagent.agent.context_parts import ContextParts
from dotagent.agent.handover import ChatSession
from dotagent.agent.prompt_pin import PromptPin
from dotagent.agent.team_review import TeamReviewState
from dotagent.agent.templates import AgentFile
from dotagent.browser.job_replay import JobRecording
from dotagent.browser.site_actions import SiteAction
from dotagent.channels.handles import ImessageState
from dotagent.channels.imessage import SentLog, SentPictures
from dotagent.channels.seen import SeenCommand
from dotagent.claude_code.models import PlanModels
from dotagent.cli_stats import CliCommandLine
from dotagent.evals.real_runs import Suite
from dotagent.evals.results import EvalReport
from dotagent.help.added import AddedServers
from dotagent.help.elsewhere import SkillCopy
from dotagent.llm.pricing import PriceBook
from dotagent.mcp.connected import ConnectedServers
from dotagent.mcp.signin import StoredSignIn
from dotagent.memory.service import OwnerSection
from dotagent.notify.settings import PushSettings
from dotagent.payments.keys import KeysFile
from dotagent.payments.proof import PaymentProof
from dotagent.phone.access import KeptReports
from dotagent.plugins.approval import PluginApprovals
from dotagent.plugins.gallery import GalleryMarker
from dotagent.plugins.scout_types import ScoutState
from dotagent.pr_review.model import ReviewState
from dotagent.proactive.brief import BriefState
from dotagent.proactive.checkin import CheckinState
from dotagent.proactive.defaults import Given
from dotagent.proactive.todos import InitiativeState
from dotagent.proactive.watchers import Book
from dotagent.process_groups import GroupRecord
from dotagent.restart_flag import RestartFlag
from dotagent.scheduler.daily_slots import DailyWindow
from dotagent.scheduler.failures import FiringFailures
from dotagent.scheduler.idle import IdleState
from dotagent.scheduler.notes import ScheduleNotes
from dotagent.scheduler.recovery import ScheduleRetries
from dotagent.scheduler.watch import WatchState
from dotagent.server.phone_metrics import _Kept
from dotagent.store.daily import DailyMetric
from dotagent.store.models import (
    AgentLook,
    ChatChoices,
    DraftMailbox,
    EventRecord,
    FollowUpOf,
    GalleryAsset,
    MemoryRecord,
    ModeAudit,
    QueuedMessage,
    RunPicks,
    ScheduleCommand,
)
from dotagent.undo.journal import JournalEntry
from dotagent.updates.state import UpdatesState
from dotagent.watchdog import WatchdogState

ROOT: Path = Path(__file__).resolve().parents[2]
FIXTURES: Path = ROOT / "tests" / "fixtures" / "stored_old"
SOURCE: Path = ROOT / "src" / "dotagent"

# The models that have a fixture: by name, the model of today. The file is ``<name>__<commit>.json``.
MODELS: dict[str, type[BaseModel]] = {
    "AddedServers": AddedServers,
    "AgentFile": AgentFile,
    "AgentLook": AgentLook,
    "AttachedFile": AttachedFile,
    "Book": Book,
    "BriefState": BriefState,
    "ChatChoices": ChatChoices,
    "ChatSession": ChatSession,
    "CheckinState": CheckinState,
    "CliCommandLine": CliCommandLine,
    "ConnectedServers": ConnectedServers,
    "ContextParts": ContextParts,
    "DailyMetric": DailyMetric,
    "DailyWindow": DailyWindow,
    "DraftMailbox": DraftMailbox,
    "EvalReport": EvalReport,
    "EventRecord": EventRecord,
    "FiringFailures": FiringFailures,
    "FollowUpOf": FollowUpOf,
    "GalleryAsset": GalleryAsset,
    "GalleryMarker": GalleryMarker,
    "Given": Given,
    "GroupRecord": GroupRecord,
    "IdleState": IdleState,
    "ImessageState": ImessageState,
    "InitiativeState": InitiativeState,
    "JobRecording": JobRecording,
    "JournalEntry": JournalEntry,
    "KeptReports": KeptReports,
    "KeysFile": KeysFile,
    "MemoryRecord": MemoryRecord,
    "ModeAudit": ModeAudit,
    "OwnerSection": OwnerSection,
    "PaymentProof": PaymentProof,
    "PlanModels": PlanModels,
    "PluginApprovals": PluginApprovals,
    "PriceBook": PriceBook,
    "PromptPin": PromptPin,
    "PushSettings": PushSettings,
    "QueuedMessage": QueuedMessage,
    "RestartFlag": RestartFlag,
    "ReviewState": ReviewState,
    "RunPicks": RunPicks,
    "ScheduleCommand": ScheduleCommand,
    "ScheduleNotes": ScheduleNotes,
    "ScheduleRetries": ScheduleRetries,
    "ScoutState": ScoutState,
    "SeenCommand": SeenCommand,
    "SentLog": SentLog,
    "SentPictures": SentPictures,
    "SiteAction": SiteAction,
    "SkillCopy": SkillCopy,
    "StoredAttachment": StoredAttachment,
    "StoredSignIn": StoredSignIn,
    "Suite": Suite,
    "TeamReviewState": TeamReviewState,
    "UpdatesState": UpdatesState,
    "WatchState": WatchState,
    "WatchdogState": WatchdogState,
    "_Kept": _Kept,
}

# Read from storage by Dot, no fixture yet: empty as of item 2928.
NOT_YET: frozenset[str] = frozenset()

# Read from storage by Dot but not kept by it across releases: what another program or server answered, and a
# message between two processes that start together, or a phone and the daemon (the control socket's hello and
# batches are sent and read live and kept nowhere). Each is read as it is written in the same release.
OUTSIDE: frozenset[str] = frozenset(
    {
        "AnswerBody", "ApnsRefusal", "BridgeRequest", "ControlBatch", "ControlHello", "HealthView", "OAuthMetadata",
        "OAuthToken", "PermissionsView", "PointerCommand", "Probe", "ProofView",
        "ProtectedResourceMetadata", "RoutedMessage", "model", "_Answer", "_AnthropicMessage", "_CrateAnswer",
        "_DaemonNight", "_Health", "_Listing", "_ModelList", "_OllamaAnswer", "_PullRecord", "_PypiAnswer", "_Reply",
        "_Message", "_NpmVersion", "_RevokeAnswer", "_SearxAnswer", "_Serve", "_Status",
    }
)  # fmt: skip


def _fixtures() -> list[Path]:
    return sorted(FIXTURES.glob("*.json"))


def _model_of(fixture: Path) -> str:
    return fixture.name.split("__", 1)[0]


def problems(model: type[BaseModel], raw: str) -> list[str]:
    """What keeps ``raw`` from loading through ``model``, one line for each field: its path, why and the value."""
    try:
        model.model_validate_json(raw)
    except ValidationError as error:
        return [
            f"{model.__name__}.{'.'.join(str(part) for part in found['loc'])}: {found['msg']}"
            f" (input {found.get('input')!r})"
            for found in error.errors()
        ]
    return []


def read_from_storage(source: Path) -> dict[str, list[str]]:
    """Each name that ``<name>.model_validate_json(...)`` is called on in the files under ``source``, with the files."""
    found: dict[str, list[str]] = {}
    for path in sorted(source.rglob("*.py")):
        text: str = path.read_text(encoding="utf-8")
        if "model_validate_json" not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "model_validate_json"
            ):
                name: str = ast.unparse(node.func.value)
                found.setdefault(name, []).append(str(path.relative_to(source)))
    return found


def undecided(read: Mapping[str, list[str]]) -> list[str]:
    """The models of ``read`` that are in none of the three tables, with where they are read."""
    return [
        f"{name} (read in {', '.join(sorted(set(files)))})"
        for name, files in sorted(read.items())
        if name not in MODELS and name not in NOT_YET and name not in OUTSIDE
    ]


# ------------------------------------------------------------------------------------------------------------- tests


@pytest.mark.parametrize("fixture", _fixtures(), ids=lambda path: path.stem)
def test_what_an_older_dot_stored_loads_through_the_model_of_today(fixture: Path) -> None:
    model: type[BaseModel] = MODELS[_model_of(fixture)]
    found: list[str] = problems(model, fixture.read_text(encoding="utf-8"))
    assert found == [], (
        f"{fixture.name}: the oldest shape of {model.__name__} no longer loads, so what an older Dot stored is lost:\n"
        + "\n".join(found)
    )


def test_every_fixture_names_a_model_here_and_every_model_here_has_a_fixture() -> None:
    named: set[str] = {_model_of(fixture) for fixture in _fixtures()}
    assert named == set(MODELS), sorted(named ^ set(MODELS))
    for fixture in _fixtures():
        _, commit = fixture.stem.split("__", 1)
        assert 7 <= len(commit) <= 12 and commit.isalnum(), f"{fixture.name} does not end in the commit that made it"


def test_the_three_tables_do_not_share_a_model() -> None:
    assert not (set(MODELS) & NOT_YET) and not (set(MODELS) & OUTSIDE) and not (NOT_YET & OUTSIDE)


def test_every_model_read_from_storage_has_a_fixture_or_a_reason() -> None:
    found: list[str] = undecided(read_from_storage(SOURCE))
    assert found == [], (
        "a model is read with model_validate_json and tests/unit/test_stored_old_data_loads.py does not know it: "
        "add its oldest shape to tests/fixtures/stored_old and to MODELS, or say in NOT_YET or OUTSIDE why not:\n"
        + "\n".join(found)
    )
    # A name in a table that nothing reads any more is a table that rots.
    read: set[str] = set(read_from_storage(SOURCE))
    stale: list[str] = sorted((NOT_YET | OUTSIDE | set(MODELS)) - read)
    assert stale == [], f"in a table of this file and read nowhere any more: {stale}"


def test_a_model_the_tables_do_not_know_is_named_by_the_walk() -> None:
    assert undecided({"TeamReviewState": ["a.py"], "ANewModel": ["b.py", "b.py", "c.py"]}) == [
        "ANewModel (read in b.py, c.py)"
    ]


def test_a_value_that_a_literal_lost_fails_naming_the_model_and_the_field() -> None:
    class Reason(BaseModel):
        kind: str

    found: list[str] = problems(TeamReviewState, '{"review": {"findings": [{"kind": "nope"}]}}')
    assert found and found[0].startswith("TeamReviewState.review."), found
    assert problems(Reason, '{"kind": "x"}') == []
