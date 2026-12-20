"""The nightly health report (item 2486): green tests are not a healthy Dot, so once a night Dot reads what its store
and its log say of the last 24 hours and writes the owner a short report, in Turkish, with what got worse than the 24
hours before. Pure: :mod:`dotagent.store.health` and :mod:`dotagent.health.logread` read the facts, and
:mod:`dotagent.health.night` keeps the report in its chat and tells the owner.

A number got worse when it rose by at least its floor and by half of what it was (:func:`rose`); the share of tool calls
that failed, when it rose by :data:`RATE_FLOOR` and the failed calls are at least :data:`RATE_LEAST`."""

from collections.abc import Sequence
from datetime import datetime
from zoneinfo import ZoneInfo

from dotagent.core.types import FrozenModel
from dotagent.health.logread import LogFacts
from dotagent.store.health import Counted, MemoryStoreFootprint, Skipping, WindowFacts

TITLE: str = "Dot'un gece sağlık raporu"
RATE_FLOOR: float = 0.03
RATE_LEAST: int = 5
_RISE: float = 1.5
_HEADLINE_CHARS: int = 380
# The endings of a run other than done, as the owner reads them (``store.endings.Ending``).
_ENDINGS: dict[str, str] = {
    "owner_wait": "sahibini bekliyor",
    "handed_back": "geri verildi",
    "failed": "başarısız",
    "goal_check_refused": "hedef kontrolü kabul etmedi",
    "goal_check_unavailable": "hedef kontrolü çalışmadı",
    "unverified": "doğrulanamadı",
    "partial": "kısmen bitti",
    "stalled": "ilerleme bekçisi durdurdu",
    "limit": "süre ya da token sınırı",
    "empty_replies": "model boş yanıt verdi",
    "cut_short": "model yanıtı kesildi",
    "model_refused": "model görevi reddetti",
    "internal_error": "iç hata",
    "daemon_restarted": "Dot çökünce kesildi",
    "stopped": "durduruldu",
    "daemon_shutdown": "Dot kapanınca kesildi",
    "process_ended": "komut kapatıldı",
    "process_died": "komut öldü",
    "emergency_stop": "acil durdurma",
}


class Health(FrozenModel):
    """What one window said: the store's facts and the log's."""

    store: WindowFacts
    log: LogFacts


class HealthReport(FrozenModel):
    """The report: its lines, what got worse, and the one line the owner's phone shows."""

    lines: tuple[str, ...]
    worse: tuple[str, ...]
    headline: str

    def text(self) -> str:
        return "\n".join(self.lines)


class HealthSummary(FrozenModel):
    """Rolling 24-hour counts with an optional current memory footprint, no goals or paths."""

    read_at: float
    started: int
    done: int
    failed: int
    tool_calls: int
    tool_errors: int
    schedule_failures: int
    skipping_schedules: int
    stalls: int
    stuck: int
    unclean_starts: int
    watchdog_restarts: int
    log_errors: int
    outliers: int
    worse_count: int
    memory_store: MemoryStoreFootprint | None = None


def rose(now: int, before: int, floor: int) -> bool:
    """Whether a count rose by at least ``floor`` and by half of what it was. Pure."""
    return now - before >= floor and now >= before * _RISE


def _share(part: int, whole: int) -> float:
    return part / whole if whole else 0.0


def _percent(share: float) -> str:
    return f"%{share * 100:.1f}".replace(".", ",")


def _tokens(count: int) -> str:
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f} milyon".replace(".", ",")
    if count >= 1_000:
        return f"{round(count / 1_000)} bin"
    return str(count)


def _listed(items: Sequence[Counted], names: dict[str, str]) -> str:
    return ", ".join(f"{names.get(item.name, item.name) or '?'} {item.count}" for item in items)


def worse_than(now: Health, before: Health) -> tuple[str, ...]:
    """What got worse in ``now`` than in ``before``, each as a few words with both numbers. Pure."""
    found: list[str] = []
    counts: tuple[tuple[str, int, int, int], ...] = (
        ("başarısız görev", now.store.failed, before.store.failed, 2),
        (
            "başarısız zamanlama çalışması",
            now.store.schedule_failure_count,
            before.store.schedule_failure_count,
            1,
        ),
        ("ilerleme bekçisi uyarısı", now.store.stalls, before.store.stalls, 2),
        ("takılan görev", now.log.stuck, before.log.stuck, 1),
        ("temiz kapanmamış başlangıç", now.store.unclean_starts, before.store.unclean_starts, 1),
        ("bekçinin yeniden başlatması", now.log.watchdog_restarts, before.log.watchdog_restarts, 1),
        ("logdaki hata", now.log.errors, before.log.errors, 5),
        ("aşırı token harcayan görev", now.store.outlier_count, before.store.outlier_count, 1),
    )
    for name, count, earlier, floor in counts:
        if rose(count, earlier, floor):
            found.append(f"{name} {count} (önceki gün {earlier})")
    rate: float = _share(now.store.tool_errors, now.store.tool_calls)
    earlier_rate: float = _share(before.store.tool_errors, before.store.tool_calls)
    if rate - earlier_rate >= RATE_FLOOR and now.store.tool_errors >= RATE_LEAST:
        found.append(f"araç hatası {_percent(rate)} (önceki gün {_percent(earlier_rate)})")
    if now.store.median_tokens and rose(now.store.median_tokens, before.store.median_tokens, 20_000):
        found.append(
            f"görev başına token {_tokens(now.store.median_tokens)} (önceki gün {_tokens(before.store.median_tokens)})"
        )
    return tuple(found)


def _runs_lines(facts: WindowFacts) -> list[str]:
    lines: list[str] = [
        f"Görevler: {facts.started} başladı, {facts.done} bitti, {facts.failed} başarısız, "
        f"{facts.stopped} durduruldu, {facts.active} sürüyor."
    ]
    if facts.endings:
        lines.append(f"Bitemeyenlerin nedeni: {_listed(facts.endings, _ENDINGS)}.")
    tools: str = (
        f"Araç çağrıları: {facts.tool_calls}, {facts.tool_errors} hatalı "
        f"({_percent(_share(facts.tool_errors, facts.tool_calls))})."
    )
    if facts.failing_tools:
        tools += f" En çok hata: {_listed(facts.failing_tools, {})}."
    lines.append(tools)
    return lines


def _schedules_line(facts: WindowFacts, skipping: Sequence[Skipping]) -> str:
    if not facts.schedule_failures and not skipping:
        return "Zamanlamalar: başarısız ya da atlanan yok."
    parts: list[str] = []
    if facts.schedule_failures:
        parts.append(f"başarısız çalışmalar: {_listed(facts.schedule_failures, {})}")
    if skipping:
        parts.append("atlanıyor: " + ", ".join(f"{item.name} ({item.in_row} kez üst üste)" for item in skipping))
    return "Zamanlamalar: " + "; ".join(parts) + "."


def _tokens_line(facts: WindowFacts) -> str:
    line: str = f"Token: görev başına ortanca {_tokens(facts.median_tokens)}."
    if facts.outliers:
        line += " Aşırı harcayan: " + ", ".join(
            f"{item.run_id} {_tokens(item.tokens)}" + (f" ({item.goal})" if item.goal else "")
            for item in facts.outliers
        )
        line += "."
    return line


def compose(
    now: Health, before: Health, skipping: Sequence[Skipping], window: tuple[float, float], zone: ZoneInfo
) -> HealthReport:
    """The report of the window ``window`` (start, end) from what it said (``now``), the 24 hours before it
    (``before``) and the schedules skipped now. Pure."""
    start: datetime = datetime.fromtimestamp(window[0], zone)
    end: datetime = datetime.fromtimestamp(window[1], zone)
    worse: tuple[str, ...] = worse_than(now, before)
    store: WindowFacts = now.store
    log: LogFacts = now.log
    errors: str = f"Logdaki hatalar: {log.errors}" + (f" ({_listed(log.top_errors, {})})" if log.top_errors else "")
    lines: list[str] = [
        f"{TITLE}: {start:%d.%m %H:%M} – {end:%d.%m %H:%M}",
        ("Kötüleşen: " + "; ".join(worse) + ".") if worse else "Önceki güne göre kötüleşen bir şey yok.",
        *_runs_lines(store),
        _schedules_line(store, skipping),
        f"Takılan görevler: bekçi {log.stuck} görevi bildirdi; ilerleme bekçisi {store.stalls} uyarı verdi.",
        _tokens_line(store),
        f"Başlangıçlar: Dot {store.starts} kez başladı ({store.unclean_starts} tanesi temiz kapanmamıştı); "
        f"bekçi {log.watchdog_restarts} kez yeniden başlattı.",
        errors + ".",
    ]
    headline: str = (
        lines[1]
        if worse
        else (
            f"Her şey yolunda: {store.started} görev, {store.failed} başarısız, araç hatası "
            f"{_percent(_share(store.tool_errors, store.tool_calls))}, logda {log.errors} hata."
        )
    )
    return HealthReport(lines=tuple(lines), worse=worse, headline=headline[:_HEADLINE_CHARS])


def summarize_health(now: Health, before: Health, skipping: int, read_at: float) -> HealthSummary:
    """Typed summary of the rolling 24-hour window ``now`` against ``before`` and ``skipping`` at ``read_at``. Pure."""
    store: WindowFacts = now.store
    log: LogFacts = now.log
    return HealthSummary(
        read_at=read_at,
        started=store.started,
        done=store.done,
        failed=store.failed,
        tool_calls=store.tool_calls,
        tool_errors=store.tool_errors,
        schedule_failures=store.schedule_failure_count,
        skipping_schedules=skipping,
        stalls=store.stalls,
        stuck=log.stuck,
        unclean_starts=store.unclean_starts,
        watchdog_restarts=log.watchdog_restarts,
        log_errors=log.errors,
        outliers=store.outlier_count,
        worse_count=len(worse_than(now, before)),
    )
