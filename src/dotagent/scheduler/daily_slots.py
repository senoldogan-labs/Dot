"""Restart-safe admission of Dot's own daily and weekly maintenance, separate from successful outcomes."""

from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import FiniteFloat, ValidationError

from dotagent.core.errors import StoreError
from dotagent.core.types import FrozenModel
from dotagent.scheduler.timing import next_firing
from dotagent.store.db import Store

DailyJob = Literal["plugin_scout", "repair_look", "program_update", "health_report"]


class DailyWindow(FrozenModel):
    cron: str | None
    zone: str
    first_seen: FiniteFloat
    through: FiniteFloat | None  # Everything up to this instant was attempted or belonged to an earlier setting.


class DailySlots:
    """One reader per scheduler; only initialization, a setting change or a due attempt needs a transaction."""

    def __init__(self, store: Store, zone: ZoneInfo) -> None:
        self._store = store
        # The scheduler sets it again when the Mac is set to another zone (item 3689).
        self.zone = zone
        self._seen: dict[DailyJob, DailyWindow] = {}
        self._settings: dict[DailyJob, tuple[str | None, float]] = {}

    def _read(self, raw: str | None, key: str) -> DailyWindow | None:
        if raw is None:
            return None
        try:
            return DailyWindow.model_validate_json(raw)
        except ValidationError as exc:
            raise StoreError("cannot read the saved daily schedule window; no slot was claimed", {"key": key}) from exc

    def _step(
        self, kept: DailyWindow | None, cron: str | None, since: float, last: float | None, now: float
    ) -> tuple[DailyWindow, float | None]:
        if kept is None:
            kept = DailyWindow(cron=cron, zone=self.zone.key, first_seen=since, through=None)
        elif (kept.cron, kept.zone) != (cron, self.zone.key):
            # The prior setting (including off) is not evidence that the new setting was enabled then.
            if since < kept.first_seen:
                return kept, None  # An older daemon must not overwrite a later setting.
            floor = max(since, kept.through) if kept.through is not None else since
            kept = DailyWindow(cron=cron, zone=self.zone.key, first_seen=since, through=floor)
        if cron is None:
            return kept, None
        anchor = kept.first_seen if last is None else last
        if kept.through is not None:
            anchor = max(anchor, kept.through)
        first = next_firing(cron, anchor, self.zone)
        if first is None or first > now:
            return kept, None
        # Coalesce all outstanding slots into the one attempt that starts now, even when it later fails.
        return kept.model_copy(update={"through": now}), anchor

    async def claim(
        self, job: DailyJob, cron: str | None, started: float, last: float | None, now: float
    ) -> float | None:
        """Return the anchor for logging only to the caller that durably claimed the window; otherwise return None."""
        key = f"scheduler.daily.{job}"
        kept = self._seen.get(job)
        # A fresh scheduler loaded its settings at boot; a change actually seen during a tick starts at that tick.
        previous, since = self._settings.get(job, (cron, started))
        if previous != cron:
            since = now
        self._settings[job] = cron, since
        if kept is None:
            kept = self._read(await self._store.kv_get(key), key)
        future, _ = self._step(kept, cron, since, last, now)
        if kept == future:
            self._seen[job] = future
            return None
        winner: float | None = None

        def update(raw: str | None) -> str:
            nonlocal winner
            current, winner = self._step(self._read(raw, key), cron, since, last, now)
            return current.model_dump_json()

        # kv_update serializes separate store connections. Publish no local outcome before it commits.
        saved = await self._store.kv_update(key, update)
        self._seen[job] = DailyWindow.model_validate_json(saved)
        return winner
