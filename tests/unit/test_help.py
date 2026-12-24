"""The help a run can find on this Mac (item 163): the ranking of skills, MCP tools and scriptable applications for a
need, by words and by meaning (item 169), the embeddings that meaning is found by, and what an application's
Info.plist and scripting dictionary say about it, read from bundles made here."""

import asyncio
import plistlib
import shlex
import time
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest

from dotagent.config import load_default_config
from dotagent.help import meaning
from dotagent.help.apps import scriptable_apps
from dotagent.help.listed import skill_text
from dotagent.help.meaning import _BATCH, _COLD_TEXTS, _KEPT_TEXTS, HelpVectors, HelpVectorsCold
from dotagent.help.rank import fitting, rank, words
from dotagent.help.turkish import stemmed, turkish_index
from dotagent.help.types import HelpItem
from dotagent.memory.ranking import Vector
from dotagent.skills.types import Skill
from dotagent.tools.base import ALL_MODES, RegisteredTool, ToolArgs, ToolResult, make_tool, ok
from dotagent.tools.help import build_find_help_tool

_SDEF: str = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE dictionary SYSTEM "file://localhost/System/Library/DTDs/sdef.dtd">
<dictionary title="Brewer Terminology">
  <suite name="Standard Suite" code="core" description="Common classes and commands for all applications.">
    <command name="open" code="aevtodoc" description="Open a document."/>
    <class name="window" code="cwin" description="A window."/>
  </suite>
  <suite name="Brewer Suite" code="brew" description="Brewing coffee.">
    <command name="brew coffee" code="brewcofe" description="Brew a cup of coffee."/>
    <class name="cup" code="bcup" description="A cup of coffee."/>
    <class name="grinder" code="bgrd" description="The coffee grinder."/>
  </suite>
</dictionary>
"""


class _RecordingEmbedder:
    """An embedding service that records the texts of each request: a text about a report points one way, any other
    text the other way."""

    def __init__(self) -> None:
        self.requests: list[list[str]] = []

    @property
    def model(self) -> str:
        return "recording"

    async def embed(self, texts: Sequence[str]) -> list[Vector]:
        self.requests.append(list(texts))
        return [(1.0, 0.0) if "rapor" in text or "report" in text else (0.0, 1.0) for text in texts]

    async def aclose(self) -> None:
        return None


def _item(kind: str, name: str, text: str) -> HelpItem:
    return HelpItem.model_validate({"kind": kind, "name": name, "summary": text, "use": "use it", "text": text})


def _bundle(root: Path, name: str, info: dict[str, object], sdef: str | None) -> None:
    contents: Path = root / f"{name}.app" / "Contents"
    (contents / "Resources").mkdir(parents=True)
    with (contents / "Info.plist").open("wb") as handle:
        plistlib.dump(info, handle)
    if sdef is not None:
        (contents / "Resources" / f"{name}.sdef").write_text(sdef, encoding="utf-8")


def test_words_are_compared_in_lower_case_without_common_words_plurals_or_underscores() -> None:
    assert words("Add the Events to my_calendar, weekly-report") == ["add", "event", "calendar", "weekly", "report"]
    assert words("Classes, repositories and branches; its status") == ["class", "repository", "branch", "status"]
    # Turkish function words say nothing of what a thing is for; a Turkish verb does, and stays (item 3650).
    # "şu" folds to "su", which stays for the reason below, so it alone survives this line (item 3996).
    assert words("ve bir bu şu için ile de da ki") == ["su"]
    assert words("Şunu hesapla ve kapat") == ["hesapla", "kapat"]
    # "hem" is an English word as well as a Turkish one, and stays (item 3650, review of the second slice).
    assert words("Hem the curtain.") == ["hem", "curtain"]
    # So do the Turkish function words that are words of another language a need may be phrased in (item 3996):
    # dropped, they were lost to every ranking, not only a Turkish one.
    assert words("su ne mi ya en") == ["su", "ne", "mi", "ya", "en"]


def test_the_turkish_index_is_earned_by_the_name_not_a_format_the_description_mentions() -> None:
    """Item 3996: the signals match the name alone, so a skill that merely mentions a format in its description
    gets no index, while the built-in skills named for the work still do."""
    assert turkish_index("weekly-report", "Summarise the week into a docx and an excel file") == ""
    assert turkish_index("excel", "Work with spreadsheets.") != ""
    assert turkish_index("word", "Work with documents.") != ""
    assert turkish_index("deep-os", "Change Mac settings.") != ""


def test_a_turkish_index_noun_with_its_endings_is_the_noun_and_nothing_else_is() -> None:
    """Item 3650, review of the second slice: plural, possessive and case endings fold to the index noun (folded, as
    words are); a verb made of one, a word that only starts like one and an English word stay as they are."""
    assert [stemmed(word) for word in words("tabloları belgeleri ayarların sütunları formülleri hücreleri")] == [
        "tablo",
        "belge",
        "ayar",
        "sutun",
        "formul",
        "hucre",
    ]
    assert [stemmed(word) for word in words("başlığı metni tablodaki ayarla toplantı yazılım table")] == [
        "baslig",
        "metn",
        "tablo",
        "ayarla",
        "toplanti",
        "yazilim",
        "table",
    ]


def test_a_text_and_a_need_are_counted_once_for_ranking_while_their_words_stay_the_same(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A run's start ranks the same skills at every message: the words of a text and of a need are counted once and
    kept for the same words, and a text whose words changed is counted anew."""
    from dotagent.help import rank as rank_module

    counted: list[str] = []
    original = rank_module.words

    def spy(text: str) -> list[str]:
        counted.append(text)
        return original(text)

    monkeypatch.setattr(rank_module, "words", spy)
    first: str = "memo qzxone Keep the qzxone notes."
    second: str = "memo qzxtwo Write the qzxtwo report."
    assert fitting([first, second], "qzxone notes") == [0]
    assert fitting([first, second], "qzxone notes") == [0]
    assert counted.count(first) == 1 and counted.count(second) == 1
    changed: str = "memo qzxchanged Change the qzxchanged ledger."
    assert fitting([changed, second], "qzxchanged ledger") == [0]
    assert counted.count(changed) == 1


def test_the_item_that_shares_the_most_telling_words_with_the_need_comes_first() -> None:
    items: list[HelpItem] = [
        _item("skill", "weekly-report", "weekly-report Write the weekly report from the notes of the week."),
        _item("mcp_tool", "mcp__github__create_issue", "mcp__github__create_issue Create an issue in a repository."),
        _item("app", "Calendar", "Calendar Calendar calendar event attendee Make a new event in a calendar."),
        _item("app", "Mail", "Mail Mail message mailbox account Send a message."),
        _item("app", "Database Events", "Database Events Database Events"),
    ]
    # Database Events shares only "event" with the need, and scores less than half as well as Calendar.
    assert [item.name for item in rank(items, "add an event to a calendar", [], 3)] == ["Calendar"]
    assert [item.name for item in rank(items, "open an issue on GitHub", [], 3)] == ["mcp__github__create_issue"]
    assert [item.name for item in rank(items, "send a message", [], 3)] == ["Mail"]
    assert rank(items, "bake a cake", [], 3) == []


def test_an_item_the_need_names_outright_ranks_first_before_word_filtering() -> None:
    """Item 3650, first slice, for find_help too: a one-letter name the words drop is found by ``$name`` or bare."""
    items: list[HelpItem] = [
        _item("skill", f"filler-{number:02d}", f"filler-{number:02d} Does the {number:02d}th kind of work.")
        for number in range(70)
    ]
    items.append(_item("skill", "kullan-helper", "kullan-helper kullan: the helper for using things."))
    items.append(_item("skill", "x", "x Posts to X."))
    for need in ("$x kullan", "x kullan"):
        assert [item.name for item in rank(items, need, [], 8)] == ["x", "kullan-helper"], need
    assert rank(items, "Plan a trip to Rome.", [], 8) == []
    assert rank(items, "extra yap", [], 8) == []


def test_an_item_close_to_the_need_in_meaning_is_found_though_it_shares_no_word_with_it() -> None:
    items: list[HelpItem] = [
        _item("skill", "weekly-report", "weekly-report Write the weekly report from the notes of the week."),
        _item("app", "Calendar", "Calendar Calendar calendar event attendee Make a new event in a calendar."),
        _item("app", "Mail", "Mail Mail message mailbox account Send a message."),
    ]
    # A need in Turkish shares no word with any item; the embeddings put Calendar (place 1) close to it.
    assert rank(items, "takvime bir etkinlik ekle", [], 3) == []
    assert [item.name for item in rank(items, "takvime bir etkinlik ekle", [1], 3)] == ["Calendar"]
    # An item both rankings hold comes before one that only the meaning holds.
    assert [item.name for item in rank(items, "add an event to a calendar", [2, 1], 3)] == ["Calendar", "Mail"]


async def test_each_text_is_embedded_once_before_the_need_and_the_close_ones_are_found() -> None:
    embedder: _RecordingEmbedder = _RecordingEmbedder()
    vectors: HelpVectors = HelpVectors(embedder, 0.5, None)
    report: str = "weekly-report Write the weekly report."
    invoice: str = "invoice-pdf Fill in an invoice."
    monthly: str = "monthly-report Write the monthly report."
    assert await vectors.closest("haftalık rapor", [report, invoice, report]) == [0, 2]
    assert await vectors.closest("bir rapor yaz", [report, invoice, monthly]) == [0, 2]
    # The texts not embedded before, each once, then the need (item 404: a need alone is cheap to send again).
    assert embedder.requests == [[report, invoice], ["haftalık rapor"], [monthly], ["bir rapor yaz"]]


class _TurkishEmbedder:
    """A fake embedding service for item 3650: a text with the Turkish index words of one kind of work, and a
    Turkish need phrased otherwise for that work, point the same way; anything else points a fourth way."""

    @property
    def model(self) -> str:
        return "turkish-fake"

    async def embed(self, texts: Sequence[str]) -> list[Vector]:
        axes: tuple[tuple[tuple[str, ...], Vector], ...] = (
            (("tablodaki", "hesaplayıver"), (1.0, 0.0, 0.0, 0.0)),
            (("belgeye", "yazıyıver"), (0.0, 1.0, 0.0, 0.0)),
            (("ayarları", "kapatıver"), (0.0, 0.0, 1.0, 0.0)),
            (("uçak",), (0.0, 0.0, 0.0, -1.0)),
        )
        return [
            next(
                (axis for marks, axis in axes if any(mark in text.casefold() for mark in marks)),
                (0.0, 0.0, 0.0, 1.0),
            )
            for text in texts
        ]

    async def aclose(self) -> None:
        return None


async def test_a_turkish_need_is_close_to_the_skill_whose_index_carries_its_turkish_words() -> None:
    """Item 3650, second slice, by meaning: the index text a skill is embedded by holds its Turkish words, so a
    Turkish need the fake embedder puts with them finds that skill; an unrelated need finds none."""
    skills: list[Skill] = [
        Skill(name=name, description=description, root=Path("/tmp"), body="x", source="home")
        for name, description in (
            ("excel", "Read, make or change Excel workbooks (.xlsx) on this Mac."),
            ("word", "Read, make or change Word documents (.docx) on this Mac."),
            ("deep-os", "Use when a task is a Mac setting or a system action."),
            ("release-notes", "Write the release notes of a version from its commits."),
        )
    ]
    texts: list[str] = [skill_text(skill) for skill in skills]
    vectors: HelpVectors = HelpVectors(_TurkishEmbedder(), load_default_config().skills.min_similarity, None)
    assert await vectors.closest("Şu toplamları hesaplayıver.", texts) == [0]
    assert await vectors.closest("Başlığı yazıyıver.", texts) == [1]
    assert await vectors.closest("Wi-Fi'ı kapatıver.", texts) == [2]
    assert await vectors.closest("Uçak bileti alıp otel rezervasyonu yap.", texts) == []


def test_the_skill_threshold_is_its_own_and_starts_where_the_notes_threshold_does() -> None:
    """Item 3650, second slice: ``[skills] min_similarity`` tunes how close a skill must be in meaning, apart from
    the notes' ``[memory] min_similarity``; it is not lowered on the few samples here, so both start at 0.50."""
    config = load_default_config()
    assert config.skills.min_similarity == config.memory.min_similarity == 0.50
    tuned = config.model_copy(update={"skills": config.skills.model_copy(update={"min_similarity": 0.70})})
    assert tuned.skills.min_similarity == 0.70
    assert tuned.memory.min_similarity == 0.50


async def test_a_skill_at_the_skill_threshold_is_close_and_one_below_it_is_not() -> None:
    """The threshold the runtime hands HelpVectors decides closeness: a text at cosine 0.6 to the need is close at
    the default 0.50 and not close when the skills' threshold is tuned to 0.70."""

    class _TiltedEmbedder:
        @property
        def model(self) -> str:
            return "tilted"

        async def embed(self, texts: Sequence[str]) -> list[Vector]:
            return [(1.0, 0.0) if text == "need" else (0.6, 0.8) for text in texts]

        async def aclose(self) -> None:
            return None

    assert await HelpVectors(_TiltedEmbedder(), 0.50, None).closest("need", ["a skill"]) == [0]
    assert await HelpVectors(_TiltedEmbedder(), 0.70, None).closest("need", ["a skill"]) == []


async def test_texts_are_embedded_in_batches_and_a_cold_search_warms_them_in_the_background() -> None:
    """More than _COLD_TEXTS unembedded texts: the search does not wait (HelpVectorsCold) and the texts are embedded
    behind it, _BATCH at a time (item 404); the next search finds them ready."""
    embedder: _RecordingEmbedder = _RecordingEmbedder()
    vectors: HelpVectors = HelpVectors(embedder, 0.5, None)
    tools: list[str] = [f"tool {number}" for number in range(_COLD_TEXTS + 10)]
    with pytest.raises(HelpVectorsCold) as cold:
        await vectors.closest("need", tools)
    assert cold.value.missing == _COLD_TEXTS + 10
    assert vectors._warming is not None
    await vectors._warming
    assert [len(request) for request in embedder.requests] == [_BATCH, _BATCH, (_COLD_TEXTS + 10) % _BATCH]
    # Warm, the next search embeds the need alone and ranks every text (all point the same way here).
    assert len(await vectors.closest("need", tools)) == len(tools)
    assert embedder.requests[-1] == ["need"]


async def test_past_its_bound_only_the_texts_of_the_latest_search_stay_embedded() -> None:
    embedder: _RecordingEmbedder = _RecordingEmbedder()
    vectors: HelpVectors = HelpVectors(embedder, 0.5, None)
    tools: list[str] = [f"tool {number}" for number in range(_KEPT_TEXTS)]
    assert await vectors.prepare(tools) == _KEPT_TEXTS
    await vectors.closest("need", ["one more"])
    await vectors.closest("need", [tools[0], "one more"])
    assert embedder.requests[-4:] == [["one more"], ["need"], [tools[0]], ["need"]]


class _Keeper:
    """A keeper of help vectors in memory, as the store is on disk."""

    def __init__(self) -> None:
        self.kept: dict[tuple[str, str], tuple[float, ...]] = {}
        self.used: dict[tuple[str, str], float] = {}
        self.asked: list[list[str]] = []

    async def help_vectors(self, model: str) -> dict[str, tuple[float, ...]]:
        return {text: vector for (kept_model, text), vector in self.kept.items() if kept_model == model}

    async def help_vectors_of(self, model: str, texts: Sequence[str]) -> dict[str, tuple[float, ...]]:
        self.asked.append(list(texts))
        return {text: self.kept[(model, text)] for text in texts if (model, text) in self.kept}

    async def add_help_vectors(self, model: str, vectors: Sequence[tuple[str, Sequence[float]]], now: float) -> None:
        for text, vector in vectors:
            self.kept[(model, text)] = tuple(vector)
            self.used[(model, text)] = now

    async def touch_help_vectors(self, model: str, texts: Sequence[str], now: float) -> None:
        for text in texts:
            self.used[(model, text)] = now

    async def prune_help_vectors(self, model: str, before: float) -> int:
        gone: list[tuple[str, str]] = [key for key, used in self.used.items() if key[0] != model or used < before]
        for key in gone:
            del self.kept[key]
            del self.used[key]
        return len(gone)


async def test_the_vectors_kept_outlive_the_process_through_the_keeper() -> None:
    keeper: _Keeper = _Keeper()
    first: _RecordingEmbedder = _RecordingEmbedder()
    report: str = "weekly-report Write the weekly report."
    invoice: str = "invoice-pdf Fill in an invoice."
    await HelpVectors(first, 0.5, keeper).prepare([report, invoice])
    assert set(keeper.kept) == {("recording", report), ("recording", invoice)}
    # A new process: the texts kept are not embedded again, only the need.
    second: _RecordingEmbedder = _RecordingEmbedder()
    vectors: HelpVectors = HelpVectors(second, 0.5, keeper)
    assert await vectors.closest("haftalık rapor", [report, invoice]) == [0]
    assert second.requests == [["haftalık rapor"]]
    # A search tells the keeper its texts are in use, once a process; what no search asked for in a month goes at the
    # next warming, and another model's vectors with it.
    keeper.used[("recording", invoice)] = 1.0
    keeper.used[("recording", report)] = 1.0
    keeper.kept[("older-model", report)] = (1.0, 0.0)
    keeper.used[("older-model", report)] = time.time()
    third: HelpVectors = HelpVectors(_RecordingEmbedder(), 0.5, keeper)
    assert await third.closest("rapor", [report]) == [0]
    assert keeper.used[("recording", report)] > 1.0 and keeper.used[("recording", invoice)] == 1.0
    assert await third.prune() == 2
    assert set(keeper.kept) == {("recording", report)}


class _GatedEmbedder(_RecordingEmbedder):
    """An embedding service that answers once ``gate`` is set: a warming that is still running."""

    def __init__(self) -> None:
        super().__init__()
        self.gate: asyncio.Event = asyncio.Event()

    async def embed(self, texts: Sequence[str]) -> list[Vector]:
        await self.gate.wait()
        return await super().embed(texts)


async def test_texts_asked_for_while_a_warming_runs_are_taken_by_it_next() -> None:
    embedder: _GatedEmbedder = _GatedEmbedder()
    vectors: HelpVectors = HelpVectors(embedder, 0.5, None)
    first: asyncio.Task[None] = vectors.warm(["weekly-report Write the weekly report."])
    await asyncio.sleep(0)
    assert vectors.warm(["invoice-pdf Fill in an invoice."]) is first
    embedder.gate.set()
    await first
    assert [text for request in embedder.requests for text in request] == [
        "weekly-report Write the weekly report.",
        "invoice-pdf Fill in an invoice.",
    ]


async def test_a_text_cut_from_the_process_is_read_back_from_the_keeper_not_embedded_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(meaning, "_KEPT_TEXTS", 1)
    keeper: _Keeper = _Keeper()
    embedder: _RecordingEmbedder = _RecordingEmbedder()
    vectors: HelpVectors = HelpVectors(embedder, 0.5, keeper)
    report: str = "weekly-report Write the weekly report."
    invoice: str = "invoice-pdf Fill in an invoice."
    assert await vectors.closest("rapor", [report, invoice]) == [0]
    # Past the bound, the process keeps the last search's texts alone; the one cut comes back from the keeper.
    assert await vectors.closest("fatura", [invoice]) == [0]
    assert await vectors.closest("rapor", [report]) == [0]
    assert keeper.asked == [[report]]
    assert [request for request in embedder.requests if report in request] == [[report, invoice]]


def test_a_scriptable_application_is_told_by_its_own_dictionary(tmp_path: Path) -> None:
    _bundle(tmp_path, "Brewer", {"OSAScriptingDefinition": "Brewer.sdef"}, _SDEF)
    _bundle(tmp_path, "Plain", {"CFBundleName": "Plain"}, None)
    _bundle(tmp_path, "Older", {"NSAppleScriptEnabled": True}, None)
    _bundle(tmp_path, "Broken", {"OSAScriptingDefinition": "Broken.sdef"}, "<dictionary><suite name=")
    found: dict[str, HelpItem] = {item.name: item for item in scriptable_apps([tmp_path])}
    assert sorted(found) == ["Brewer", "Broken", "Older"]
    brewer: HelpItem = found["Brewer"]
    assert "commands brew coffee" in brewer.summary
    assert "classes cup, grinder" in brewer.summary
    # The standard suite every application shares is ranked, not listed.
    assert "open" not in brewer.summary
    assert {"open", "brew", "coffee", "grinder"} <= set(words(brewer.text))
    assert 'tell application "Brewer"' in brewer.use
    # An older application's dictionary is in no file of its own: sdef prints it.
    assert "no file of its own" in found["Older"].summary
    assert f"sdef {shlex.quote(str(tmp_path / 'Older.app'))} in the shell" in found["Older"].use
    assert "could not be read" in found["Broken"].summary


async def test_find_help_suggests_only_the_installed_tools_the_run_may_use() -> None:
    """Item 4094: two installed MCP tools of the same mode, of which the run may use one, give only that one; an
    empty set of the run's tools suggests no installed tool, and None (outside a loop) keeps today's behaviour."""

    def mcp_tool(name: str) -> RegisteredTool:
        async def run(args: ToolArgs, ctx: object) -> ToolResult:
            return ok("done")

        return make_tool(
            name=name,
            description="Add an event to a calendar.",
            args_model=ToolArgs,
            modes=ALL_MODES,
            parallel_safe=True,
            timeout_s=5.0,
            classify=lambda args, ctx: None,  # type: ignore[arg-type,return-value]
            run=run,  # type: ignore[arg-type]
        )

    registry = SimpleNamespace(
        tools={
            "mcp__cal__add_event": mcp_tool("mcp__cal__add_event"),
            "mcp__other__add_event": mcp_tool("mcp__other__add_event"),
        }
    )
    base = load_default_config()
    config = base.model_copy(update={"skills": base.skills.model_copy(update={"elsewhere": False, "builtin": False})})

    async def find(run_tools: frozenset[str] | None, with_skills: bool = False) -> str:
        chosen = (
            base.model_copy(update={"skills": base.skills.model_copy(update={"elsewhere": False, "builtin": True})})
            if with_skills
            else config
        )
        ctx = SimpleNamespace(
            runtime=SimpleNamespace(
                config=chosen, plugins=SimpleNamespace(plugins=()), registry=registry, help_vectors=None
            ),
            agent_id=None,
            mode="task",
            run_id="item-4094",
            run_tools=run_tools,
        )
        need: str = "work with an excel spreadsheet" if with_skills else "add an event to a calendar"
        prepared = await build_find_help_tool().prepare({"need": need}, ctx)  # type: ignore[arg-type]
        return (await prepared.run(ctx)).text  # type: ignore[arg-type]

    one: str = await find(frozenset({"mcp__cal__add_event"}))
    assert "mcp__cal__add_event" in one and "mcp__other__add_event" not in one
    assert "mcp__" not in await find(frozenset())
    both: str = await find(None)
    assert "mcp__cal__add_event" in both and "mcp__other__add_event" in both
    # A skill is used by calling the skill tool: a run without it is not sent to one either.
    assert "call skill" in await find(frozenset({"skill"}), with_skills=True)
    assert "call skill" not in await find(frozenset(), with_skills=True)
