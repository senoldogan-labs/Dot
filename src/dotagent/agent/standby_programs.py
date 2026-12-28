"""A standby that works whole runs in a program of its own (the Claude plan, OpenCode's agent) takes no step of Dot's
loop (item 1124), so a run whose model's service is spent could not move to it: it ended, and the owner sent it on by
hand. The task goes on there as a run of its own instead (item 4365), as the owner's own tap would have it (item 4048).
This picks the standby; the run manager starts the run."""

from pydantic import JsonValue

from dotagent.agent.helpers import MODEL_SWITCHED_EVENT
from dotagent.agent.resume import RESUMED_EVENT, RESUMES_FOLLOWED, origin_source
from dotagent.config import ResumeMode
from dotagent.core.errors import (
    ClaudeCodeError,
    NotFoundError,
    OpenCodeError,
    OpenCodeLimitError,
    ProviderCreditError,
    ProviderQuotaError,
    ProviderRateLimitError,
)
from dotagent.core.logs import get_logger
from dotagent.llm.claude_code import ClaudeCodeProvider
from dotagent.llm.opencode import OpenCodeProvider
from dotagent.llm.router import ModelRef, parse_model_ref, unavailable_reason
from dotagent.llm.types import WHOLE_RUN_AGENTS, ChatProvider
from dotagent.runtime import Runtime
from dotagent.server import APP_MESSAGE_SOURCES
from dotagent.store.models import EventRecord, RunRecord

log = get_logger(__name__)

# The key of the error a run's ``run_finished`` event keeps: why its model's service had nothing left to answer with.
SPENT: str = "spent"
_PLAN_LACKS_IT: int = 402


def spent_reason(error: BaseException | None) -> str | None:
    """Why the service of the model whose call raised ``error``, or the error it came from, has nothing left to answer
    with: its rate, usage window, quota or credits. ``None`` for any other error: a refusal, a refused key and a model
    the plan lacks move a task nowhere. The Claude plan's own limit is none of these either: such a task goes on by
    itself after the reset (item 4066)."""
    if isinstance(error, OpenCodeLimitError):
        return "quota exhausted"
    if isinstance(error, ProviderCreditError | ProviderRateLimitError):
        return unavailable_reason(error)
    if isinstance(error, ProviderQuotaError):
        return None if error.status == _PLAN_LACKS_IT else unavailable_reason(error)
    return None if error is None else spent_reason(error.__cause__)


def spent_of(finished: EventRecord | None) -> str | None:
    """:func:`spent_reason` as the ``run_finished`` event ``finished`` keeps it."""
    error: JsonValue = None if finished is None else finished.data.get("error")
    reason: JsonValue = error.get(SPENT) if isinstance(error, dict) else None
    return reason if isinstance(reason, str) else None


async def _providers_used(runtime: Runtime, run: RunRecord) -> frozenset[str]:
    """The providers the task of ``run`` has worked on: its models, those it left for a standby, and the same of the
    runs it goes on from. A limit is its provider's, whichever of its models met it."""
    used: set[str] = set()
    for _ in range(RESUMES_FOLLOWED):
        used.add(parse_model_ref(run.model).provider)
        for moved in await runtime.store.events_of_kind(run.id, MODEL_SWITCHED_EVENT, 50):
            left: JsonValue = moved.data.get("from")
            if isinstance(left, str):
                used.add(parse_model_ref(left).provider)
        resumed: EventRecord | None = await runtime.store.last_event(run.id, RESUMED_EVENT)
        before: JsonValue = None if resumed is None else resumed.data.get("from_run_id")
        if not isinstance(before, str):
            break
        try:
            run = await runtime.store.get_run(before)
        except NotFoundError:
            break
    return frozenset(used)


async def _usable(runtime: Runtime, ref: ModelRef) -> bool:
    """Whether the program of ``ref`` can take a run now: installed, signed in, and of a version Dot works with. Asked
    before a run ends for it, which would otherwise have waited for its own model."""
    connector: ChatProvider = await runtime.router.provider(ref.provider)
    try:
        if isinstance(connector, ClaudeCodeProvider):
            await connector.program()
        elif isinstance(connector, OpenCodeProvider):
            await connector.server.usable_program()
    except (ClaudeCodeError, OpenCodeError) as error:
        log.warning("standby_program_unusable", model=ref.label, error=error.message, context=error.context)
        return False
    return True


async def next_program(runtime: Runtime, run: RunRecord, resume: ResumeMode) -> ModelRef | None:
    """The first model of ``[models] standby`` that works whole runs in its own program, can be used now, and whose
    provider the task of ``run`` has not worked on, so that a task tries each once. ``None`` without one, with
    ``resume`` (the manager's, which the owner may change while Dot runs) ``off``, and for a run the owner did not start
    in the app: a schedule has its own tries, a delegated part its parent."""
    programs: list[ModelRef] = [
        ref for ref in map(parse_model_ref, runtime.main_model.standby()) if ref.provider in WHOLE_RUN_AGENTS
    ]
    if not programs or run.parent_run_id is not None or resume == "off":
        return None
    if await origin_source(runtime, run) not in APP_MESSAGE_SOURCES:
        return None
    used: frozenset[str] = await _providers_used(runtime, run)
    for ref in programs:
        if ref.provider not in used and await _usable(runtime, ref):
            return ref
    return None
