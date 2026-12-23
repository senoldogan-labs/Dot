"""Print the counts that can prove again the maturity rows whose proof lapses soon (``docs/maturity.md``, item 3976).

The scorecard's proven rows were seeded from the owner's store, read only: the runs by source and by model and how
they ended, the tools' successful calls, the schedules' firings. When a row's proof passes
:data:`check_maturity.LIMIT_DAYS` days it is proven again the same way or turned unproven, so this prints, for each
row that lapses within ``--within-days``, exactly the aggregate count it needs since the day after it was last
proven: how many, and the newest date. It reads no content: every query selects counts and timestamps alone (a tool
call's name, whether it worked, and for ``memory`` and ``web_fetch`` the action or mode it asked for), and the store
is opened read-only, so a run of this changes nothing. A count is a lead, not the proof itself: the row is written
from a newest success that is a real run of the owner's Dot, as the scorecard says.

Usage: uv run python scripts/maturity_proof.py [--db PATH] [--today YYYY-MM-DD] [--within-days N]

``--db`` defaults to ``$DOT_HOME/dot.sqlite3``, else the owner's Dot home on this Mac. Exit codes: 0 when the counts
are printed (also when no row lapses soon), 2 when the scorecard or the store cannot be read.
"""

import argparse
import os
import sqlite3
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from urllib.parse import quote

from check_maturity import LIMIT_DAYS, SCORECARD, Row, read_rows

EXIT_UNREADABLE: int = 2


@dataclass(frozen=True)
class Probe:
    """One aggregate count a row needs: its ``kind`` of query, the ``label`` printed and the name it counts."""

    kind: str
    label: str
    name: str = ""


def _runs_source(source: str) -> Probe:
    return Probe("runs_source", f"runs source={source}", source)


def _runs_model(provider: str) -> Probe:
    return Probe("runs_model", f"runs model {provider}:*", provider)


def _tool(name: str) -> Probe:
    return Probe("tool", name, name)


# The count each lapsing row needs, by its feature name in the scorecard. The source and tool names are the ones the
# store records: a run's ``source`` and the provider before the colon of its ``model`` (``dotagent.server``,
# ``dotagent.scheduler``, ``dotagent.tools.delegate``, ``dotagent.tools.team``, ``dotagent.llm.types``), and a
# successful call is a ``tool_result`` event whose ``ok`` is true.
PROBES: dict[str, tuple[Probe, ...]] = {
    "Chats and tasks": (_runs_source("ui"),),
    "Schedules": (_runs_source("schedule"), Probe("schedules_fired", "schedules fired (latest firing each)")),
    "Helpers (delegate)": (_runs_source("delegate"),),
    "Teams of agents": (_runs_source("team"),),
    "The pre-push code review through Dot": (_runs_source("review"),),
    "Runs on the Claude plan (`claude_code`)": (_runs_model("claude_code"),),
    "Runs on OpenCode Go": (_runs_model("opencode_go"),),
    "Runs on the Anthropic API": (_runs_model("anthropic"),),
    "Runs on Antigravity": (_runs_model("antigravity"),),
    "Shell and files": (_tool("shell"), _tool("read_file"), _tool("edit_file"), _tool("write_file")),
    "Terminal sessions": (_tool("terminal_open"),),
    "Dot's Chrome (browser tools)": (
        _tool("browser_act"),
        _tool("browser_open"),
        _tool("browser_eval"),
        _tool("browser_upload"),
    ),
    "Logins from Dot's vault into the browser": (_tool("browser_fill_login"),),
    "Web search, fetch and crawl": (
        _tool("web_search"),
        Probe("fetch", "web_fetch (mode text or fields, or none)", "fetch"),
        Probe("fetch", "web_fetch mode crawl", "crawl"),
    ),
    "Mail and calendar": (_tool("mail_search"), _tool("calendar_events")),
    "Memory": (Probe("memory_save", "memory action save"), _tool("memory_search")),
    "The Mac's desktop and AppleScript": (_tool("desktop_screenshot"), _tool("apple_script")),
    "Python with Dot's tools (`code_run`)": (_tool("code_run"),),
    "Videos (`watch_video`)": (_tool("watch_video"),),
    "Notices to the owner over iMessage": (Probe("imessage", "iMessage notices sent (last 20 kept)"),),
}

# A successful call of one tool, counted with its newest time. Only the call's name and whether it worked are read.
_TOOL_SQL: str = """
SELECT COUNT(*), MAX(ts) FROM events
WHERE kind = 'tool_result' AND ts >= ? AND json_extract(data, '$.tool') = ? AND json_extract(data, '$.ok') = 1
"""
# The same, for a call whose kind is in its arguments: ``memory`` action save (the tool ``memory_save`` before item
# 2775) and ``web_fetch`` by mode (the tool ``web_crawl`` before item 2773). The join reads the action or mode alone.
_TOOL_ARG_SQL: str = """
SELECT COUNT(*), MAX(e.ts) FROM events e
WHERE e.kind = 'tool_result' AND e.ts >= ? AND json_extract(e.data, '$.ok') = 1 AND (
    json_extract(e.data, '$.tool') = ?
    OR (json_extract(e.data, '$.tool') = ? AND EXISTS (
        SELECT 1 FROM events c
        WHERE c.run_id = e.run_id AND c.kind = 'tool_call'
          AND json_extract(c.data, '$.call_id') = json_extract(e.data, '$.call_id')
          AND {arg}
    ))
)
"""
_RUNS_SQL: str = """
SELECT COUNT(*), COALESCE(SUM(status = 'done'), 0),
       MAX(CASE WHEN status = 'done' THEN COALESCE(finished_at, created_at) END)
FROM runs WHERE created_at >= ? AND {match}
"""


def _day(stamp: float | None) -> str:
    return "none" if stamp is None else datetime.fromtimestamp(stamp).date().isoformat()


def _count(db: sqlite3.Connection, probe: Probe, since: float) -> str:
    """The one line for ``probe`` over the window starting at ``since`` (a local midnight, as a timestamp)."""
    if probe.kind in ("runs_source", "runs_model"):
        match: str = "source = ?" if probe.kind == "runs_source" else "substr(model, 1, length(?) + 1) = ? || ':'"
        params: tuple[object, ...] = (
            (since, probe.name) if probe.kind == "runs_source" else (since, probe.name, probe.name)
        )
        total, done, newest = db.execute(_RUNS_SQL.format(match=match), params).fetchone()
        return f"{probe.label}: {done} done of {total}, newest done {_day(newest)}"
    if probe.kind == "schedules_fired":
        # Each schedule keeps only its latest firing, so this counts the schedules that fired in the window.
        count, newest = db.execute(
            "SELECT COUNT(*), MAX(last_run_at) FROM schedules WHERE last_run_at >= ?", (since,)
        ).fetchone()
        return f"{probe.label}: {count}, newest {_day(newest)}"
    if probe.kind == "imessage":
        # The sent log keeps the last 20 sends with their words; only each send's time is read here.
        count, newest = db.execute(
            "SELECT COUNT(*), MAX(json_extract(each.value, '$.at')) FROM kv, json_each(kv.value, '$.sent') AS each"
            " WHERE kv.key = 'imessage.sent' AND json_extract(each.value, '$.at') >= ?",
            (since,),
        ).fetchone()
        return f"{probe.label}: {count}, newest {_day(newest)}"
    if probe.kind == "tool":
        count, newest = db.execute(_TOOL_SQL, (since, probe.name)).fetchone()
    elif probe.kind == "memory_save":
        sql: str = _TOOL_ARG_SQL.format(arg="json_extract(c.data, '$.args.action') = 'save'")
        count, newest = db.execute(sql, (since, "memory_save", "memory")).fetchone()
    else:  # fetch: the crawl mode, or every other mode of web_fetch
        arg: str = (
            "json_extract(c.data, '$.args.mode') = 'crawl'"
            if probe.name == "crawl"
            else "COALESCE(json_extract(c.data, '$.args.mode'), 'text') != 'crawl'"
        )
        legacy: str = "web_crawl" if probe.name == "crawl" else ""
        count, newest = db.execute(_TOOL_ARG_SQL.format(arg=arg), (since, legacy, "web_fetch")).fetchone()
    return f"{probe.label}: {count} successful, newest {_day(newest)}"


def report(db_path: Path, rows: list[Row], today: date, within_days: int) -> list[str]:
    """The counts for the rows whose proof lapses within ``within_days`` of ``today``, read from the store at
    ``db_path`` opened read-only. Raises ``sqlite3.Error`` when the store cannot be read."""
    lapsing: list[Row] = [
        row for row in rows if row.proven is not None and (today - row.proven).days > LIMIT_DAYS - within_days
    ]
    lines: list[str] = [
        f"Maturity proof counts as of {today.isoformat()}: each row below lapses within {within_days} days"
        f" (the limit is {LIMIT_DAYS}). Counts and dates only, since the day after the row was last proven,"
        " read from the store read-only. Write a row again only from a newest success that is a real run of the"
        " owner's Dot, with its date and how; with no such success, mark it unproven with the date it was last proven."
    ]
    db: sqlite3.Connection = sqlite3.connect(f"file:{quote(str(db_path))}?mode=ro", uri=True)
    try:
        db.execute("PRAGMA query_only = ON")
        # Read the store even when nothing lapses (item 3994): connecting alone does not, and a store that
        # cannot be read is exit 2 either way, not masked until a row lapses.
        db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        if not lapsing:
            return [f"no feature's proof lapses within {within_days} days of {today.isoformat()}"]
        for row in lapsing:
            assert row.proven is not None
            since_day: date = row.proven + timedelta(days=1)
            since: float = datetime.combine(since_day, time.min).timestamp()
            lines.append("")
            lines.append(f"{row.feature} (last proven {row.proven.isoformat()}, since {since_day.isoformat()})")
            probes: tuple[Probe, ...] = PROBES.get(row.feature, ())
            if not probes:
                lines.append("  no count probe: prove it by a real run, or mark it unproven")
            lines.extend(f"  {_count(db, probe, since)}" for probe in probes)
    finally:
        db.close()
    return lines


def _default_db() -> Path:
    home: str = os.environ.get("DOT_HOME", "")
    root: Path = Path(home).expanduser() if home else Path.home() / "Library" / "Application Support" / "Dot"
    return root / "dot.sqlite3"


def main(argv: list[str] | None = None) -> int:
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=_default_db(), help="the owner's store (default: %(default)s)")
    parser.add_argument("--scorecard", type=Path, default=SCORECARD, help="docs/maturity.md (default: %(default)s)")
    parser.add_argument("--today", type=date.fromisoformat, default=date.today())
    parser.add_argument("--within-days", type=int, default=7, help="rows lapsing within this many days (default: 7)")
    args: argparse.Namespace = parser.parse_args(argv)
    try:
        rows: list[Row] = read_rows(args.scorecard.read_text(encoding="utf-8"))
        lines: list[str] = report(args.db, rows, args.today, args.within_days)
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"maturity_proof: {error}", file=sys.stderr)
        return EXIT_UNREADABLE
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
