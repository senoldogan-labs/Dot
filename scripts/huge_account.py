"""Build a throwaway Dot home holding a huge synthetic account (item 4186, step 1 of the 10x win hunt).

The account is made only through the store's own functions (``Store.open``, ``create_agent``,
``create_thread``, ``create_run``, ``add_event``, ``end_run``, ``append_messages``, ``add_schedule``,
``add_memory``, ``save_images``), from a fixed seed and made-up words: no real data, and nothing is
written by hand into the tables, so what the measurements of step 2 read is what a real account of
this size would hold. One chat is the big one: thousands of finished runs and their events, long tool
results, pictures and a continuity note at the head of its recent history. The other chats carry the
messages the chat search indexes.

Usage::

    uv run python scripts/huge_account.py                 # the full size, into ./huge-account-home
    uv run python scripts/huge_account.py --home /tmp/big # somewhere else
    uv run python scripts/huge_account.py --chats 6 --big-runs 5 --big-events 100 \\
        --bots 2 --schedules 3 --notes 20 --search-messages 60 --home /tmp/small   # a smoke build

Every size is a flag, and each flag's default can come from the environment (``HUGE_ACCOUNT_CHATS``
and so on). The home is kept between runs: a second run with the same sizes reuses it and only prints
the summary, ``--rebuild`` makes it again, and different sizes without ``--rebuild`` are refused, so a
measurement never silently reads an account of another size. A home this script did not make (no
``huge-account.json`` in it) is never deleted.

Two things a real account has that this one does not, because the store stamps its own times: every
row is as old as the build, so nothing here is a week old, and the big chat's stored history is its
recent part behind one continuity note, as compaction would leave it, not one message per run.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import random
import shutil
import sqlite3
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from dotagent.llm.types import ImageData, Message, ToolCall
from dotagent.store.db import Store
from dotagent.store.models import ScheduleOptions

MANIFEST: str = "huge-account.json"
MODEL: str = "synthetic:perf"
# A real run's tool_result event keeps at most this much of the result (the executor's cap); the long
# results live whole in the chat's stored history, so the builder does the same.
EVENT_TEXT_CHARS: int = 4000
WORDS: tuple[str, ...] = (
    "harbour",
    "ledger",
    "meadow",
    "signal",
    "timber",
    "velvet",
    "orchard",
    "compass",
    "granite",
    "lantern",
    "meridian",
    "notebook",
    "passport",
    "quarry",
    "ribbon",
    "saddle",
    "tidewater",
    "umbrella",
    "voyage",
    "willow",
    "yardstick",
    "zephyr",
    "anchor",
    "bracket",
    "cinder",
    "dovetail",
    "ember",
    "fable",
    "garnet",
    "hollow",
    "inkwell",
    "juniper",
    "keepsake",
    "lattice",
    "mosaic",
    "nectar",
    "obsidian",
    "pebble",
    "quilt",
    "rowan",
    "saffron",
    "thicket",
    "upland",
    "verdict",
    "walnut",
    "yonder",
    "zircon",
    "atlas",
    "birchwood",
    "cobalt",
    "driftwood",
)
TOOLS: tuple[str, ...] = ("read_file", "search_files", "run_command", "open_page", "list_folder", "write_file")
CRONS: tuple[str, ...] = ("0 7 * * *", "30 8 * * 1-5", "0 */6 * * *", "15 21 * * 0", "45 6 1 * *", "*/30 * * * *")


@dataclass(frozen=True)
class Sizes:
    """How big the account is; the defaults are item 4186's numbers."""

    seed: int = 4186
    chats: int = 500
    big_runs: int = 3000
    big_events: int = 150_000
    big_recent_messages: int = 240
    pictures: int = 120
    runs_per_chat: int = 3
    bots: int = 40
    schedules: int = 200
    notes: int = 5000
    search_messages: int = 50_000


class Words:
    """Made-up text from the seed: the same account every build, of any length asked for."""

    def __init__(self, seed: int) -> None:
        self._rng: random.Random = random.Random(seed)
        self._made: int = 0

    def text(self, chars: int, topic: int) -> str:
        """About ``chars`` characters of sentences; ``topic`` is a word the chat search can be timed on."""
        self._made += 1
        parts: list[str] = [f"topic{topic} entry{self._made}."]
        length: int = len(parts[0])
        while length < chars:
            sentence: str = " ".join(self._rng.choices(WORDS, k=self._rng.randint(6, 14))).capitalize() + "."
            parts.append(sentence)
            length += len(sentence) + 1
        return " ".join(parts)

    def pick(self, options: tuple[str, ...]) -> str:
        return self._rng.choice(options)

    def between(self, low: int, high: int) -> int:
        return self._rng.randint(low, high)

    def picture(self, index: int) -> ImageData:
        """A distinct picture of about 48 KB; distinct, or the store's content name would keep one file."""
        rng: random.Random = random.Random(f"picture-{index}")
        raw: bytes = bytes(rng.getrandbits(8) for _ in range(48_000))
        return ImageData(media_type="image/png", data_b64=base64.b64encode(raw).decode("ascii"))


def _message(
    role: str,
    content: str,
    *,
    images: tuple[ImageData, ...] = (),
    tool_calls: tuple[ToolCall, ...] = (),
    tool_call_id: str | None = None,
    tool_name: str | None = None,
) -> Message:
    return Message(
        role=role,
        content=content,
        images=images,
        tool_calls=tool_calls,
        tool_call_id=tool_call_id,
        tool_name=tool_name,
        thinking=None,
        raw=(),
        raw_origin=None,
    )


async def _finished_run(store: Store, thread_id: str, goal: str, agent_id: str | None, words: Words, topic: int) -> str:
    """One finished run of a chat, with its steps and tokens; returns its id, still open for its events."""
    run = await store.create_run(
        thread_id, goal, "task", MODEL, None, "ui", "medium", "standard", None, "ask", False, agent_id, None
    )
    await store.add_run_tokens(run.id, words.between(2_000, 60_000), words.between(200, 6_000))
    return run.id


async def _end(store: Store, run_id: str, words: Words, topic: int, steps: int) -> None:
    await store.set_run_steps(run_id, steps)
    result: str = words.text(words.between(200, 900), topic)
    await store.end_run(run_id, "done", result, {"status": "done", "result": result, "needs": ""})


async def _step_events(
    store: Store, run_id: str, step: int, words: Words, topic: int, result_chars: int, picture_file: str | None
) -> int:
    """The three events one step of a run leaves: the reply, the call, its result."""
    tool: str = words.pick(TOOLS)
    call_id: str = f"call-{run_id[-6:]}-{step}"
    await store.add_event(
        run_id,
        "assistant",
        {
            "step": step,
            "text": words.text(words.between(80, 500), topic),
            "thinking": words.text(words.between(0, 600), topic),
            "thinking_chars": words.between(0, 600),
            "tool_calls": [tool],
            "input_tokens": words.between(2_000, 60_000),
            "output_tokens": words.between(100, 3_000),
            "cached_tokens": words.between(0, 40_000),
            "seconds": round(words.between(200, 9_000) / 1000, 3),
            "finish": "tool_calls",
        },
    )
    await store.add_event(
        run_id,
        "tool_call",
        {
            "call_id": call_id,
            "tool": tool,
            "args": {"path": f"folder{topic}/file{step}.txt", "query": words.text(60, topic)},
            "timeout_s": 120.0,
        },
    )
    await store.add_event(
        run_id,
        "tool_result",
        {
            "call_id": call_id,
            "tool": tool,
            "ok": True,
            "refused": False,
            "steered": False,
            "text": words.text(min(result_chars, EVENT_TEXT_CHARS), topic),
            "images": [] if picture_file is None else [picture_file],
            "seconds": round(words.between(10, 4_000) / 1000, 2),
            "waited_s": 0.0,
            "ran_s": round(words.between(10, 4_000) / 1000, 2),
            "ran": True,
            "summary": words.text(70, topic),
            "kind": "read",
            "risk": "low",
            "target": f"folder{topic}/file{step}.txt",
            "steps": [],
            "tally": None,
            "channel": "local",
            "tainted": False,
            "decision": None,
            "flags": [],
        },
    )
    return 3


async def _big_chat(store: Store, sizes: Sizes, words: Words, started: float) -> str:
    """The one big chat: ``big_runs`` finished runs holding ``big_events`` events between them, the
    run_finished event of each run counted in, then its recent history behind a continuity note."""
    thread = await store.create_thread("The big synthetic chat", "ui")
    per_run, spare = divmod(sizes.big_events, sizes.big_runs)
    picture_every: int = max(1, sizes.big_runs // max(1, sizes.pictures))
    pictures_made: int = 0
    for index in range(sizes.big_runs):
        wanted: int = per_run + (1 if index < spare else 0)
        if wanted < 1:
            raise SystemExit("big-events must be at least big-runs: every run ends with its run_finished event")
        topic: int = index % 997
        run_id: str = await _finished_run(store, thread.id, words.text(160, topic), None, words, topic)
        # Steps of three events, then plain replies for what is left, then the end: exactly `wanted`.
        steps: int = (wanted - 1) // 3
        made: int = 0
        for step in range(1, steps + 1):
            picture_file: str | None = None
            if step == 1 and index % picture_every == 0 and pictures_made < sizes.pictures:
                picture_file = (await store.save_images([words.picture(pictures_made)]))[0]
                pictures_made += 1
            long_result: bool = (index * steps + step) % 10 == 0
            made += await _step_events(
                store,
                run_id,
                step,
                words,
                topic,
                words.between(3_000, EVENT_TEXT_CHARS) if long_result else words.between(300, 1_500),
                picture_file,
            )
        while made < wanted - 1:
            await store.add_event(
                run_id,
                "assistant",
                {
                    "step": steps + 1,
                    "text": words.text(words.between(200, 900), topic),
                    "thinking": "",
                    "thinking_chars": 0,
                    "tool_calls": [],
                    "input_tokens": words.between(2_000, 60_000),
                    "output_tokens": words.between(100, 3_000),
                    "cached_tokens": 0,
                    "seconds": 1.0,
                    "finish": "stop",
                },
            )
            made += 1
        await _end(store, run_id, words, topic, max(steps, 1))
        if (index + 1) % max(1, sizes.big_runs // 10) == 0:
            print(f"big chat: {index + 1}/{sizes.big_runs} runs, {time.monotonic() - started:.0f}s", flush=True)
    await _big_history(store, thread.id, sizes, words)
    return thread.id


async def _big_history(store: Store, thread_id: str, sizes: Sizes, words: Words) -> None:
    """What compaction leaves of the big chat: one long continuity note, then the recent messages,
    among them long tool results whole and pictures."""
    sections: str = "\n\n".join(
        f"## {name}\n" + words.text(4_000, 4186) for name in ("GOAL", "DONE", "STATE", "DECISIONS", "PROBLEMS", "NEXT")
    )
    note: str = (
        f"[Continuity note: the earlier conversation, folded.]\n\n## Summary of the earlier conversation\n\n{sections}"
    )
    messages: list[Message] = [_message("user", note)]
    for index in range(sizes.big_recent_messages):
        topic: int = index % 997
        kind: int = index % 6
        if kind == 0:
            messages.append(_message("user", words.text(words.between(100, 700), topic)))
        elif kind in (1, 4):
            messages.append(_message("assistant", words.text(words.between(300, 2_500), topic)))
        elif kind == 2:
            call = ToolCall(
                id=f"recent-{index}", name=words.pick(TOOLS), arguments={"path": f"folder{topic}/file{index}.txt"}
            )
            messages.append(_message("assistant", words.text(200, topic), tool_calls=(call,)))
        elif kind == 3:
            long_result: bool = index % 30 == 3
            messages.append(
                _message(
                    "tool",
                    words.text(words.between(20_000, 60_000) if long_result else words.between(500, 4_000), topic),
                    tool_call_id=f"recent-{index - 1}",
                    tool_name=words.pick(TOOLS),
                )
            )
        else:
            messages.append(
                _message(
                    "tool",
                    words.text(300, topic),
                    images=(words.picture(10_000 + index),),
                    tool_call_id=f"recent-{index - 3}",
                    tool_name="open_page",
                )
            )
    for at in range(0, len(messages), 100):
        await store.append_messages(thread_id, messages[at : at + 100])


async def _other_chats(store: Store, sizes: Sizes, words: Words, bot_ids: list[str]) -> None:
    """The rest of the chats, the first of them each bot's own, with a few finished runs each and,
    between them, the messages the chat search indexes."""
    others: int = sizes.chats - 1
    if others < 1:
        return
    per_chat, spare = divmod(sizes.search_messages, others)
    for index in range(others):
        topic: int = index % 997
        agent_id: str | None = bot_ids[index] if index < len(bot_ids) else None
        thread = await store.create_thread(words.text(60, topic).split(".")[0], "ui", None, agent_id)
        for run_index in range(sizes.runs_per_chat):
            run_id: str = await _finished_run(store, thread.id, words.text(140, topic), agent_id, words, topic)
            await _step_events(store, run_id, 1, words, topic, words.between(300, 2_000), None)
            await _end(store, run_id, words, topic, 1)
            del run_index
        wanted: int = per_chat + (1 if index < spare else 0)
        batch: list[Message] = []
        for at in range(wanted):
            long_one: bool = at % 50 == 49
            chars: int = words.between(4_000, 9_000) if long_one else words.between(120, 1_200)
            batch.append(_message("user" if at % 2 == 0 else "assistant", words.text(chars, topic)))
            if len(batch) == 500:
                await store.append_messages(thread.id, batch)
                batch = []
        if batch:
            await store.append_messages(thread.id, batch)


async def _bots_schedules_notes(store: Store, sizes: Sizes, words: Words) -> list[str]:
    bot_ids: list[str] = []
    for index in range(sizes.bots):
        agent = await store.create_agent(
            f"Bot {index + 1} {words.pick(WORDS)}",
            words.text(90, index),
            words.text(1_500, index),
            None,
            None,
            list(TOOLS),
            None,
            None,
        )
        bot_ids.append(agent.id)
    now: float = time.time()
    options = ScheduleOptions(
        model=None,
        effort=None,
        speed=None,
        approvals=None,
        goal_mode=None,
        timezone=None,
        history_runs=None,
        same_chat=None,
        stop_after_failures=None,
        notify=None,
        agent_id=None,
        made_by_run=None,
    )
    for index in range(sizes.schedules):
        owned = (
            options.model_copy(update={"agent_id": bot_ids[index % len(bot_ids)]}) if bot_ids and index % 2 else options
        )
        await store.add_schedule(
            f"Schedule {index + 1} {words.pick(WORDS)}",
            CRONS[index % len(CRONS)],
            None,
            words.text(220, index % 997),
            "task",
            now + 3_600 * (1 + index % 168),
            owned,
            None,
            index % 5 != 4,
        )
    for index in range(sizes.notes):
        agent_id: str | None = bot_ids[index % len(bot_ids)] if bot_ids and index % 3 == 0 else None
        await store.add_memory(
            words.text(words.between(120, 900), index % 997),
            [f"topic{index % 97}", words.pick(WORDS)],
            None,
            agent_id,
            None,
            False,
        )
    return bot_ids


def _counts(home: Path, big_thread_id: str) -> dict[str, int]:
    """What the built home holds, read back from its database file."""
    queries: dict[str, str] = {
        "chats": "SELECT COUNT(*) FROM threads",
        "runs": "SELECT COUNT(*) FROM runs",
        "big_chat_runs": "SELECT COUNT(*) FROM runs WHERE thread_id = ?",
        "events": "SELECT COUNT(*) FROM events",
        "big_chat_events": "SELECT COUNT(*) FROM events WHERE run_id IN (SELECT id FROM runs WHERE thread_id = ?)",
        "bots": "SELECT COUNT(*) FROM agents",
        "schedules": "SELECT COUNT(*) FROM schedules",
        "notes": "SELECT COUNT(*) FROM memories",
        "messages": "SELECT COUNT(*) FROM messages",
        "search_messages": "SELECT COUNT(*) FROM messages WHERE thread_id != ?"
        " AND json_extract(body, '$.role') IN ('user', 'assistant')",
        "search_index_rows": "SELECT COUNT(*) FROM chat_index",
    }
    counts: dict[str, int] = {}
    with sqlite3.connect(f"file:{home / 'dot.sqlite3'}?mode=ro", uri=True) as connection:
        for name, sql in queries.items():
            params: tuple[str, ...] = (big_thread_id,) if "?" in sql else ()
            counts[name] = int(connection.execute(sql, params).fetchone()[0])
    shots: Path = home / "screenshots"
    counts["picture_files"] = sum(1 for path in shots.iterdir() if path.is_file()) if shots.is_dir() else 0
    return counts


def _sizes_on_disk(home: Path) -> dict[str, int]:
    found: dict[str, int] = {}
    for path in sorted(home.iterdir()):
        if path.is_file():
            found[path.name] = path.stat().st_size
        elif path.is_dir():
            found[path.name + "/"] = sum(one.stat().st_size for one in path.rglob("*") if one.is_file())
    return found


def _check(sizes: Sizes, counts: dict[str, int]) -> list[str]:
    wanted: dict[str, int] = {
        "chats": sizes.chats,
        "big_chat_runs": sizes.big_runs,
        "big_chat_events": sizes.big_events,
        "bots": sizes.bots,
        "schedules": sizes.schedules,
        "notes": sizes.notes,
        "search_messages": sizes.search_messages,
    }
    return [f"{name}: wanted {want}, built {counts[name]}" for name, want in wanted.items() if counts[name] != want]


def _print_summary(home: Path, sizes: Sizes, counts: dict[str, int], build_seconds: float, reused: bool) -> None:
    print(f"\nhome: {home} ({'reused' if reused else 'built'} in {build_seconds:.1f}s, seed {sizes.seed})")
    for name, value in counts.items():
        print(f"  {name:<18} {value:>10,}")
    for name, value in _sizes_on_disk(home).items():
        print(f"  {name:<18} {value:>10,} bytes")


async def _build(home: Path, sizes: Sizes) -> dict[str, Any]:
    started: float = time.monotonic()
    words: Words = Words(sizes.seed)
    store: Store = await Store.open(home / "dot.sqlite3", home / "screenshots")
    try:
        bot_ids: list[str] = await _bots_schedules_notes(store, sizes, words)
        print(f"bots, schedules, notes done, {time.monotonic() - started:.0f}s", flush=True)
        big_thread_id: str = await _big_chat(store, sizes, words, started)
        await _other_chats(store, sizes, words, bot_ids)
        print(f"chats done, {time.monotonic() - started:.0f}s", flush=True)
    finally:
        await store.close()
    build_seconds: float = time.monotonic() - started
    counts: dict[str, int] = _counts(home, big_thread_id)
    manifest: dict[str, Any] = {
        "sizes": asdict(sizes),
        "big_thread_id": big_thread_id,
        "counts": counts,
        "build_seconds": round(build_seconds, 1),
        "built_at": time.time(),
    }
    (home / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    wrong: list[str] = _check(sizes, counts)
    _print_summary(home, sizes, counts, build_seconds, reused=False)
    if wrong:
        raise SystemExit("the built account is not the size asked for:\n  " + "\n  ".join(wrong))
    return manifest


def _env_int(name: str, fallback: int) -> int:
    raw: str | None = os.environ.get(name)
    return fallback if raw is None or raw == "" else int(raw)


def _parse(argv: list[str]) -> tuple[Path, Sizes, bool]:
    defaults: Sizes = Sizes()
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--home",
        type=Path,
        default=Path(os.environ.get("HUGE_ACCOUNT_HOME") or "huge-account-home"),
        help="the throwaway Dot home to build or reuse (default: %(default)s)",
    )
    parser.add_argument("--rebuild", action="store_true", help="make the home again, deleting the one there")
    for field in (
        "seed",
        "chats",
        "big-runs",
        "big-events",
        "big-recent-messages",
        "pictures",
        "runs-per-chat",
        "bots",
        "schedules",
        "notes",
        "search-messages",
    ):
        name: str = field.replace("-", "_")
        parser.add_argument(
            f"--{field}", type=int, default=_env_int(f"HUGE_ACCOUNT_{name.upper()}", getattr(defaults, name))
        )
    args: argparse.Namespace = parser.parse_args(argv)
    sizes: Sizes = Sizes(**{field: getattr(args, field) for field in asdict(defaults)})
    if sizes.chats < 1 or sizes.big_runs < 1 or sizes.big_events < sizes.big_runs:
        parser.error("chats and big-runs must be at least 1, and big-events at least big-runs")
    return args.home.expanduser(), sizes, args.rebuild


def main(argv: list[str] | None = None) -> int:
    home, sizes, rebuild = _parse(sys.argv[1:] if argv is None else argv)
    manifest_path: Path = home / MANIFEST
    if manifest_path.is_file() and not rebuild:
        manifest: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest["sizes"] != asdict(sizes):
            raise SystemExit(
                f"{home} holds an account of another size ({manifest['sizes']}); "
                f"pass --rebuild to make the one asked for ({asdict(sizes)})"
            )
        counts: dict[str, int] = _counts(home, str(manifest["big_thread_id"]))
        _print_summary(home, sizes, counts, float(manifest["build_seconds"]), reused=True)
        wrong: list[str] = _check(sizes, counts)
        if wrong:
            raise SystemExit("the kept account is not the size its manifest says:\n  " + "\n".join(wrong))
        return 0
    if home.exists() and any(home.iterdir()):
        if not manifest_path.is_file():
            raise SystemExit(f"{home} is not empty and holds no {MANIFEST}: refusing to delete a home not made here")
        shutil.rmtree(home)
    home.mkdir(parents=True, exist_ok=True)
    asyncio.run(_build(home, sizes))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
