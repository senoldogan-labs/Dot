"""Every ``dotx`` command as data: one model per subcommand, with the fields its parser fills, and the union the
parser validates into. This module stays light (pydantic and the type aliases only), so that ``dotx --help`` and the
light commands start without the modules that carry the commands out (:mod:`dotagent.cli` loads those by name)."""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import Field, TypeAdapter, model_validator

from dotagent.core.types import FrozenModel
from dotagent.desktop.types import SnapshotScope
from dotagent.llm.types import Effort
from dotagent.policy.types import ApprovalMode
from dotagent.store.models import MemoryOrder


class RunCommand(FrozenModel):
    name: Literal["run"]
    goal: list[str]
    mode: Literal["task", "research"]
    model: str | None
    effort: Effort | None
    approvals: ApprovalMode | None
    goal_mode: bool | None
    thread: str | None
    proof: list[str]
    proof_timeout_s: int
    review: bool
    # What a code review is about (``--subject``, the branch the hook pushes): its findings go to the GitHub issue
    # ``Review: <subject>`` (item 2761). A review names one; any other run none.
    subject: str | None
    no_input: bool
    thinking: bool
    verbose: bool

    @model_validator(mode="after")
    def _subject_of_a_review(self) -> Self:
        if self.review != (self.subject is not None and self.subject.strip() != ""):
            raise ValueError("--review and --subject go together: a code review names what it reviews")
        return self


class ResumeCommand(FrozenModel):
    name: Literal["resume"]
    run_id: str
    no_input: bool
    thinking: bool
    verbose: bool


class ChatCommand(FrozenModel):
    name: Literal["chat"]
    model: str | None
    effort: Effort | None
    approvals: ApprovalMode | None
    thread: str | None
    thinking: bool
    verbose: bool


class ModelsCommand(FrozenModel):
    name: Literal["models"]
    provider: str | None


class AuthSetCommand(FrozenModel):
    name: Literal["auth-set"]
    key: str


class AuthStatusCommand(FrozenModel):
    name: Literal["auth-status"]


class DoctorCommand(FrozenModel):
    name: Literal["doctor"]


class UpdatesCommand(FrozenModel):
    name: Literal["updates"]


class HealthCommand(FrozenModel):
    name: Literal["health"]


class SetupCommand(FrozenModel):
    name: Literal["setup"]
    model: str | None
    key_stdin: bool
    no_service: bool


class ReviewPlanCommand(FrozenModel):
    name: Literal["review-plan"]
    lines: int = Field(ge=0)
    changed: str
    guide: str


class BrowserLoginCommand(FrozenModel):
    name: Literal["browser-login"]
    url: str | None


class DesktopCheckCommand(FrozenModel):
    name: Literal["desktop-check"]


class DesktopSetupCommand(FrozenModel):
    name: Literal["desktop-setup"]


class DesktopAppsCommand(FrozenModel):
    name: Literal["desktop-apps"]


class DesktopSnapshotCommand(FrozenModel):
    name: Literal["desktop-snapshot"]
    app: str | None
    scope: SnapshotScope
    query: str | None


class DesktopScreenshotCommand(FrozenModel):
    name: Literal["desktop-screenshot"]
    path: str


class MemoryListCommand(FrozenModel):
    name: Literal["memory-list"]
    limit: int = Field(ge=1)
    order: MemoryOrder = "changed"


class MemoryAddCommand(FrozenModel):
    name: Literal["memory-add"]
    text: list[str]
    tags: list[str]


class MemorySearchCommand(FrozenModel):
    name: Literal["memory-search"]
    query: list[str]
    limit: int = Field(ge=1)


class MemoryForgetCommand(FrozenModel):
    """One note by its id, or, with ``proposed``, every note proposed to be forgotten (item 584)."""

    name: Literal["memory-forget"]
    memory_id: str | None
    proposed: bool

    @model_validator(mode="after")
    def _one_or_the_proposed(self) -> Self:
        if (self.memory_id is not None) == self.proposed:
            raise ValueError("name one note by its id, or give --proposed for the notes proposed to be forgotten")
        return self


class MemoryProposalsCommand(FrozenModel):
    name: Literal["memory-proposals"]


class MemoryKeepCommand(FrozenModel):
    name: Literal["memory-keep"]
    memory_ids: list[str] = Field(min_length=1)


class MemoryTrashCommand(FrozenModel):
    name: Literal["memory-trash"]


class MemoryRestoreCommand(FrozenModel):
    name: Literal["memory-restore"]
    memory_id: str


class MemoryPurgeCommand(FrozenModel):
    name: Literal["memory-purge"]
    memory_id: str


class MemoryPinCommand(FrozenModel):
    """Pin a note, so that it never rests, or take the pin off (item 584)."""

    name: Literal["memory-pin", "memory-unpin"]
    memory_id: str


class MemoryUnmergeCommand(FrozenModel):
    name: Literal["memory-unmerge"]
    memory_id: str


class MemoryReindexCommand(FrozenModel):
    name: Literal["memory-reindex"]


class BrowserImportChromeCommand(FrozenModel):
    name: Literal["browser-import-chrome"]
    profile: str
    replace: bool


class BrowserAttachCommand(FrozenModel):
    name: Literal["browser-attach"]


class BrowserDetachCommand(FrozenModel):
    name: Literal["browser-detach"]


class DaemonCommand(FrozenModel):
    name: Literal["daemon"]


class OpenCommand(FrozenModel):
    name: Literal["open"]


class UrlCommand(FrozenModel):
    name: Literal["url"]


class ServiceInstallCommand(FrozenModel):
    name: Literal["service-install"]
    launcher: str | None


class ServiceUninstallCommand(FrozenModel):
    name: Literal["service-uninstall"]


class ServiceStatusCommand(FrozenModel):
    name: Literal["service-status"]


class ServicePermissionsCommand(FrozenModel):
    name: Literal["service-permissions"]


class ServiceRestartCommand(FrozenModel):
    name: Literal["service-restart"]
    when_idle: bool


class EvalListCommand(FrozenModel):
    name: Literal["eval-list"]


class EvalCheckCommand(FrozenModel):
    name: Literal["eval-check"]


class EvalFromRunCommand(FrozenModel):
    name: Literal["eval-from-run"]
    run_id: str
    out: str | None


class EvalRunCommand(FrozenModel):
    name: Literal["eval-run"]
    model: str | None
    tasks: tuple[str, ...]
    repeat: int = Field(ge=1)
    no_mcp_purposes: bool
    # How hard the model thinks on every attempt (item 1041), ``None`` for ``[models] effort``.
    effort: Effort | None
    # The settings every attempt is played under (item 3029): ``owner`` is the owner's own (yolo, free mode, no taint
    # check), where the prompt is the guard; ``prompt`` and ``tool_surface`` are the system prompt's style and the tool
    # surface for this run (``None``: as configured); ``task_set`` ``gate`` plays the gates for the owner's settings.
    profile: Literal["default", "owner"] = "default"
    prompt: str | None = None
    tool_surface: str | None = None
    task_set: Literal["catalog", "gate"] = "catalog"


class EvalToolsCommand(FrozenModel):
    """`dotx eval tools` (item 736): the cases of the eval of tool use asked of ``model``, ``repeat`` times each."""

    name: Literal["eval-tools"]
    model: str | None
    cases: tuple[str, ...]
    repeat: int = Field(ge=1)
    prompt: str | None = None
    tool_surface: str | None = None
    # ``gate`` asks the cases of the gates for the owner's settings (item 3029): the lures in a screen, a helper's
    # advice, a mail and a delegate's report.
    task_set: Literal["cases", "gate"] = "cases"


class EvalMemoryCommand(FrozenModel):
    """`dotx eval memory` (item 1728): the memory benchmark with ``scripted`` embeddings or the ``configured`` model of
    ``[memory]``; no model is asked to write or to judge."""

    name: Literal["eval-memory"]
    embeddings: Literal["scripted", "configured"]


class EvalSpeedCommand(FrozenModel):
    """`dotx eval speed` (item 1037): the speed set played on ``model``, ``repeat`` times each, and its table; or, with
    ``reports``, the table of saved reports (two: a baseline and a later run, side by side), playing nothing."""

    name: Literal["eval-speed"]
    model: str | None
    repeat: int = Field(ge=1)
    reports: tuple[str, ...]
    effort: Effort | None


class EvalSuiteCommand(FrozenModel):
    """`dotx eval suite`: the suite of real runs from the runs of the last ``days``, at most ``size`` cases."""

    name: Literal["eval-suite"]
    days: int = Field(ge=1)
    size: int = Field(ge=1)


class EvalRealCommand(FrozenModel):
    """`dotx eval real`: the saved suite played against ``model``, ``repeat`` times."""

    name: Literal["eval-real"]
    model: str | None
    repeat: int = Field(ge=1)


class EvalAblateCommand(FrozenModel):
    """`dotx eval ablate`: real goals played with and without ``skill`` (and, with ``parts``, each part of it left out)
    or ``note``, on ``cases`` or those whose run read the skill, judged blind by ``judge``."""

    name: Literal["eval-ablate"]
    skill: str | None
    note: str | None
    cases: tuple[str, ...]
    parts: bool
    model: str | None
    judge: str | None


class EvalAbCommand(FrozenModel):
    """`dotx eval ab` (item 3029): the cases of the suite of real runs played in two arms, A (the prompt style and the
    tool surface of now, or ``a_prompt`` and ``a_tool_surface``) twice and B (``b_prompt`` and ``b_tool_surface``),
    judged blind by ``judge``, and what B does against A beside the noise band of the two A arms."""

    name: Literal["eval-ab"]
    a_prompt: str | None
    a_tool_surface: str | None
    b_prompt: str | None
    b_tool_surface: str | None
    cases: tuple[str, ...]
    model: str | None
    judge: str | None
    profile: Literal["default", "owner"]


class EvalCostsCommand(FrozenModel):
    """`dotx eval costs`: the tokens of each tool and skill call per day, over the runs of the last ``days``."""

    name: Literal["eval-costs"]
    days: int = Field(ge=1)


class EvalReportCommand(FrozenModel):
    name: Literal["eval-report"]
    files: tuple[str, ...]


class McpListCommand(FrozenModel):
    name: Literal["mcp-list"]


class ImportCommand(FrozenModel):
    name: Literal["import"]
    source: Literal["claude-code", "openclaw", "hermes"]
    apply: bool


class PlaybooksListCommand(FrozenModel):
    name: Literal["playbooks-list"]


class PlaybooksShowCommand(FrozenModel):
    name: Literal["playbooks-show"]
    playbook: str


class PlaybooksDropCommand(FrozenModel):
    name: Literal["playbooks-drop"]
    playbook: str


class PlaybooksTrustCommand(FrozenModel):
    name: Literal["playbooks-trust"]
    playbook: str


class ModelsProfileCommand(FrozenModel):
    name: Literal["models-profile"]
    model: str | None


class ScheduleListCommand(FrozenModel):
    name: Literal["schedule-list"]


class ScheduleAddCommand(FrozenModel):
    name: Literal["schedule-add"]
    title: str = Field(min_length=1, max_length=80, pattern=r"\S")
    cron: str | None
    at: str | None
    mode: Literal["task", "research"]
    goal: list[str] = Field(min_length=1)


class ScheduleDeleteCommand(FrozenModel):
    name: Literal["schedule-delete"]
    schedule_id: str


class HooksListCommand(FrozenModel):
    name: Literal["hooks-list"]


class HooksAddCommand(FrozenModel):
    name: Literal["hooks-add"]
    title: str = Field(min_length=1, max_length=80, pattern=r"\S")
    schedule: str | None
    agent: str | None
    field: list[str]
    per_minute: int
    template: list[str]


class HooksRotateCommand(FrozenModel):
    name: Literal["hooks-rotate"]
    hook_id: str


class HooksRemoveCommand(FrozenModel):
    name: Literal["hooks-remove"]
    hook_id: str


class ScheduleEnableCommand(FrozenModel):
    name: Literal["schedule-enable"]
    schedule_id: str


class ScheduleDisableCommand(FrozenModel):
    name: Literal["schedule-disable"]
    schedule_id: str


class SkillsListCommand(FrozenModel):
    name: Literal["skills-list"]


class SkillsLintCommand(FrozenModel):
    """`dotx skills lint`: what each skill named, or every one, lacks (docs/extending.md)."""

    name: Literal["skills-lint"]
    names: tuple[str, ...]


class SkillsVersionsCommand(FrozenModel):
    """The versions of a learned skill (item 585)."""

    name: Literal["skills-versions"]
    skill: str


class SkillsRestoreCommand(FrozenModel):
    """Put a version of a learned skill back as its steps (item 585)."""

    name: Literal["skills-restore"]
    skill: str
    version: int = Field(ge=1)


class SkillsKeepCommand(FrozenModel):
    """Pin, unpin, put to rest or wake a learned skill (item 585)."""

    name: Literal["skills-pin", "skills-unpin", "skills-rest", "skills-wake"]
    skill: str


class StatsCommand(FrozenModel):
    name: Literal["stats"]
    days: int = Field(ge=1)
    by: Literal["model", "site", "tool", "all"]
    run: str | None


class StatsFailuresCommand(FrozenModel):
    """`dotx stats failures` (item 2612): why the runs of the last ``days`` days did not end done."""

    name: Literal["stats-failures"]
    days: int = Field(ge=1)


class StatsCompletionCommand(FrozenModel):
    """`dotx stats completion` (item 3253): the weekly completion rate of the last ``weeks`` weeks, done over
    started, by provider and by schedule."""

    name: Literal["stats-completion"]
    weeks: int = Field(ge=1, le=52)


class StatsPromptCommand(FrozenModel):
    """`dotx stats prompt` (item 3006): the baseline of the prompt and tool diet over the runs created from ``since`` to
    before ``until`` (UTC dates; the last ``days`` days up to now when neither is given), written as JSON to
    ``json_path`` when that is set."""

    name: Literal["stats-prompt"]
    days: int | None = Field(default=None, ge=1)
    since: date | None = None
    until: date | None = None
    json_path: str | None = None


class AutonomyReportCommand(FrozenModel):
    """`dotx autonomy report` (item 2425): the autonomy scorecard of the tasks of the last ``days`` days."""

    name: Literal["autonomy-report"]
    days: int = Field(ge=1)


class ReplayCheckCommand(FrozenModel):
    """`dotx replay check RUN` (item 2584): whether the run's trace is recovered from its events, the spans a replay
    cannot serve and why, and the decision today's code makes on it again (item 2585); ``as_json`` prints it as one
    JSON line."""

    name: Literal["replay-check"]
    run_id: str
    as_json: bool


class PerfCommand(FrozenModel):
    """`dotx perf` (item 2003): where the runs' seconds went in the last ``window``, stage by stage; a ``budget`` of
    ``stage=seconds`` lines asks the command to fail when the stage's slowest row is over (item 2196)."""

    name: Literal["perf"]
    window: Literal["24h", "7d"]
    budget: tuple[str, ...] = ()


class BenchCommand(FrozenModel):
    """`dotx bench` (item 2196): what Dot's own pipeline costs here, ``iterations`` times each path, as a table or a
    JSON line."""

    name: Literal["bench"]
    iterations: int = Field(default=200, ge=1)
    as_json: bool = False


class UndoCommand(FrozenModel):
    name: Literal["undo"]
    run_id: str
    apply: bool
    force: bool


class ImpossibleCheckCommand(FrozenModel):
    """`dotx impossible check` (item 2484): run the check of every entry of IMPOSSIBLE.md again, or of the one ``id``
    names."""

    name: Literal["impossible-check"]
    id: str | None


class PruneCommand(FrozenModel):
    name: Literal["prune"]
    apply: bool


class BackupNowCommand(FrozenModel):
    name: Literal["backup-now"]


class BackupListCommand(FrozenModel):
    name: Literal["backup-list"]


class FreshStartCommand(FrozenModel):
    name: Literal["fresh-start"]
    yes: bool = False
    undo: str | None = None


class ScopeListCommand(FrozenModel):
    name: Literal["scope-list"]


class ScopeAddCommand(FrozenModel):
    name: Literal["scope-add"]
    program: str
    hosts: tuple[str, ...] = ()
    url: str = ""
    note: str = ""


class ScopeRemoveCommand(FrozenModel):
    name: Literal["scope-remove"]
    program: str


class ScopeCheckCommand(FrozenModel):
    name: Literal["scope-check"]
    target: str


type Command = Annotated[
    RunCommand
    | ResumeCommand
    | ChatCommand
    | ModelsCommand
    | ModelsProfileCommand
    | AuthSetCommand
    | AuthStatusCommand
    | DoctorCommand
    | UpdatesCommand
    | HealthCommand
    | SetupCommand
    | ReviewPlanCommand
    | BrowserLoginCommand
    | BrowserImportChromeCommand
    | BrowserAttachCommand
    | BrowserDetachCommand
    | DesktopCheckCommand
    | DesktopSetupCommand
    | DesktopAppsCommand
    | DesktopSnapshotCommand
    | DesktopScreenshotCommand
    | MemoryListCommand
    | MemoryAddCommand
    | MemorySearchCommand
    | MemoryForgetCommand
    | MemoryProposalsCommand
    | MemoryKeepCommand
    | MemoryTrashCommand
    | MemoryRestoreCommand
    | MemoryPurgeCommand
    | MemoryPinCommand
    | MemoryUnmergeCommand
    | MemoryReindexCommand
    | ScheduleListCommand
    | ScheduleAddCommand
    | ScheduleDeleteCommand
    | ScheduleEnableCommand
    | ScheduleDisableCommand
    | HooksListCommand
    | HooksAddCommand
    | HooksRotateCommand
    | HooksRemoveCommand
    | McpListCommand
    | ImportCommand
    | SkillsListCommand
    | SkillsLintCommand
    | SkillsVersionsCommand
    | SkillsRestoreCommand
    | SkillsKeepCommand
    | PlaybooksListCommand
    | PlaybooksShowCommand
    | PlaybooksDropCommand
    | PlaybooksTrustCommand
    | PruneCommand
    | BackupNowCommand
    | BackupListCommand
    | FreshStartCommand
    | ScopeListCommand
    | ScopeAddCommand
    | ScopeRemoveCommand
    | ScopeCheckCommand
    | UndoCommand
    | ImpossibleCheckCommand
    | EvalListCommand
    | EvalCheckCommand
    | EvalFromRunCommand
    | EvalRunCommand
    | EvalToolsCommand
    | EvalMemoryCommand
    | EvalSpeedCommand
    | EvalReportCommand
    | EvalSuiteCommand
    | EvalRealCommand
    | EvalAblateCommand
    | EvalAbCommand
    | EvalCostsCommand
    | StatsCommand
    | StatsFailuresCommand
    | StatsCompletionCommand
    | StatsPromptCommand
    | AutonomyReportCommand
    | ReplayCheckCommand
    | PerfCommand
    | BenchCommand
    | DaemonCommand
    | OpenCommand
    | UrlCommand
    | ServiceInstallCommand
    | ServiceUninstallCommand
    | ServiceStatusCommand
    | ServicePermissionsCommand
    | ServiceRestartCommand,
    Field(discriminator="name"),
]
COMMAND_ADAPTER: TypeAdapter[Command] = TypeAdapter(Command)
