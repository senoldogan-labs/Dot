"""Timing marks from a request to the first streamed word on the phone (item 3257)."""

from __future__ import annotations

import contextvars
import time
import uuid
from dataclasses import dataclass, field

from dotagent.core.logs import get_logger

log = get_logger(__name__)

EVENT: str = "first_word_timing"
REQUEST_RECEIVED: str = "request_received"
RUN_STARTED: str = "run_started"
PROMPT_BUILT: str = "prompt_built"
PROVIDER_FIRST_TOKEN: str = "provider_first_token"
FIRST_DELTA_SENT: str = "first_delta_sent"
# A message that went into a run already at work: it has no marks of a run's start, so it says only when it got there.
STEERED: str = "steered"
MARKS: tuple[str, ...] = (
    REQUEST_RECEIVED,
    RUN_STARTED,
    PROMPT_BUILT,
    PROVIDER_FIRST_TOKEN,
    FIRST_DELTA_SENT,
)
KEEP_S: float = 600.0


@dataclass
class FirstWordTrace:
    request_id: str
    received_at: float = field(default_factory=time.monotonic)
    thread_id: str | None = None
    source: str | None = None
    mode: str | None = None
    run_id: str | None = None
    marks: dict[str, float] = field(default_factory=dict)

    def mark(self, mark: str, **fields: object) -> None:
        if mark in self.marks:
            return
        now: float = time.monotonic()
        self.marks[mark] = now
        log.info(
            EVENT,
            mark=mark,
            request_id=self.request_id,
            run_id=self.run_id,
            thread_id=self.thread_id,
            source=self.source,
            mode=self.mode,
            ms=round((now - self.received_at) * 1000.0, 1),
            at=round(time.time(), 3),
            **fields,
        )


_CURRENT: contextvars.ContextVar[FirstWordTrace | None] = contextvars.ContextVar("first_word_trace", default=None)
_TRACES: dict[str, FirstWordTrace] = {}


def begin_request() -> FirstWordTrace:
    trace: FirstWordTrace = FirstWordTrace(request_id=uuid.uuid4().hex[:12])
    _CURRENT.set(trace)
    trace.mark(REQUEST_RECEIVED)
    return trace


def bind_run(run_id: str, thread_id: str, source: str, mode: str) -> None:
    """Bind the request's trace to the first run it stores; a run that run starts (a helper, a sub-run) inherits the
    request's context but never takes the trace over."""
    trace: FirstWordTrace | None = _CURRENT.get()
    if trace is None or trace.run_id is not None:
        return
    trace.run_id, trace.thread_id, trace.source, trace.mode = run_id, thread_id, source, mode
    _TRACES[run_id] = trace
    now: float = time.monotonic()
    for old_id, old in list(_TRACES.items()):
        if now - old.received_at > KEEP_S:
            _TRACES.pop(old_id, None)


def mark_steered(run_id: str, thread_id: str) -> None:
    """Mark that the request's message reached the run at work ``run_id`` (item 3890). The trace is not registered for
    the run's later marks: the run was started by another request, whose own trace may still be open."""
    trace: FirstWordTrace | None = _CURRENT.get()
    if trace is None or trace.run_id is not None:
        return
    trace.run_id, trace.thread_id = run_id, thread_id
    trace.mark(STEERED)


def mark_run(run_id: str | None, mark: str, **fields: object) -> None:
    if run_id is None:
        return
    trace: FirstWordTrace | None = _TRACES.get(run_id)
    if trace is None:
        return
    trace.mark(mark, **fields)
    if mark == FIRST_DELTA_SENT:
        _TRACES.pop(run_id, None)
