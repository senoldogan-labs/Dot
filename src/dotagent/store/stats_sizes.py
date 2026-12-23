"""How large Dot took its prompts to be against what each model's provider counted (item 3654): ``dotx stats`` prints
it. Read from the ``model_call`` events of the runs' steps: numbers and the model's name, no text of a run."""

import sqlite3
import statistics
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path

from dotagent.core.errors import StoreError
from dotagent.core.types import FrozenModel
from dotagent.llm.calls import CALL_EVENT

_BUSY_TIMEOUT_S: float = 30.0
# One row per step's call that recorded what it sent: a call made before item 3654 did not.
_SIZES_SQL: str = """
SELECT json_extract(data, '$.model'), json_extract(data, '$.request_bytes'), json_extract(data, '$.estimated_tokens'),
       json_extract(data, '$.input_tokens'), json_extract(data, '$.cached_tokens'),
       COALESCE(json_extract(data, '$.over_window'), 0)
FROM events WHERE kind = ? AND ts >= ? AND json_extract(data, '$.purpose') = 'step'
  AND (json_extract(data, '$.request_bytes') IS NOT NULL OR json_extract(data, '$.estimated_tokens') IS NOT NULL)
"""


class SizedCall(FrozenModel):
    """One step's call: the model that was asked, the bytes and the estimate of what it was sent (``None`` for the one
    not measured), the tokens its provider counted and served from its cache (0 for a call that did not answer), and
    whether the provider refused it as longer than its window."""

    model: str
    request_bytes: int | None
    estimated_tokens: int | None
    input_tokens: int
    cached_tokens: int
    over_window: bool


class PromptSizes(FrozenModel):
    """The calls of one model (``provider:model``). The medians and ``counted_share``, the tokens the provider counted
    for each one Dot estimated (the median call's, and the furthest call's below and above it), are over the calls
    that answered; ``None`` where no such call was measured. ``over_window`` counts the calls refused as too long."""

    model: str
    calls: int
    bytes_median: int | None
    estimated_median: int | None
    counted_median: int | None
    counted_share: float | None
    share_lowest: float | None
    share_highest: float | None
    cached_share: float | None
    over_window: int


def _median(values: Sequence[int]) -> int | None:
    return round(statistics.median(values)) if values else None


def _sizes_of(model: str, calls: Sequence[SizedCall]) -> PromptSizes:
    answered: list[SizedCall] = [call for call in calls if call.input_tokens > 0]
    counted: int = sum(call.input_tokens for call in answered)
    shares: list[float] = [call.input_tokens / call.estimated_tokens for call in answered if call.estimated_tokens]
    return PromptSizes(
        model=model,
        calls=len(calls),
        bytes_median=_median([call.request_bytes for call in answered if call.request_bytes is not None]),
        estimated_median=_median([call.estimated_tokens for call in answered if call.estimated_tokens is not None]),
        counted_median=_median([call.input_tokens for call in answered]),
        counted_share=statistics.median(shares) if shares else None,
        share_lowest=min(shares, default=None),
        share_highest=max(shares, default=None),
        cached_share=sum(call.cached_tokens for call in answered) / counted if counted else None,
        over_window=sum(1 for call in calls if call.over_window),
    )


def prompt_sizes(calls: Sequence[SizedCall]) -> tuple[PromptSizes, ...]:
    """The sizes of each model's calls, the model with the most calls first."""
    models: list[str] = list(dict.fromkeys(call.model for call in calls))
    sizes: list[PromptSizes] = [_sizes_of(model, [call for call in calls if call.model == model]) for model in models]
    return tuple(sorted(sizes, key=lambda entry: entry.calls, reverse=True))


def _whole(value: object) -> int | None:
    """A whole number that SQLite read out of an event's JSON, or ``None`` for one that was not measured."""
    if value is None or isinstance(value, int):
        return value
    raise StoreError("a model call holds no whole number where the statistics need one", {"value": str(value)})


def collect_prompt_sizes(database: Path, since: float) -> tuple[PromptSizes, ...]:
    """:func:`prompt_sizes` of the steps called since ``since``, read on a read-only connection. Blocking."""
    try:
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=_BUSY_TIMEOUT_S)) as connection:
            rows: list[tuple[object, ...]] = connection.execute(_SIZES_SQL, (CALL_EVENT, since)).fetchall()
    except sqlite3.Error as error:
        raise StoreError("the store could not be read", {"database": str(database), "error": str(error)}) from error
    return prompt_sizes(
        [
            SizedCall(
                model=str(row[0]),
                request_bytes=_whole(row[1]),
                estimated_tokens=_whole(row[2]),
                input_tokens=_whole(row[3]) or 0,
                cached_tokens=_whole(row[4]) or 0,
                over_window=row[5] == 1,
            )
            for row in rows
        ]
    )
