"""The catalogue of ready-made bots from outside Dot (item 2286): what a card and its bot need, checked where a click
cannot reach it. Every template names its source at a pinned commit under a licence Dot may ship, a category the
gallery groups by, the tools its bot is made with (never a terminal, AppleScript or the desktop: its words are a third
party's), instructions long enough to work from in Dot's words rather than Grok Bot's, and a schedule only in full.
And the reader that made it reads a ``template.yaml`` and a ``PROFILE.md`` as the two collections write them."""

from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from dotagent.agent.template_catalogue import catalogue, find_any_template
from dotagent.agent.template_profile import (
    CATEGORIES,
    BotDraft,
    GreylingTemplate,
    category_of,
    draft_of_greyling,
    draft_of_markdown,
    profile_address,
    readable_type,
    schedule_of,
)
from dotagent.agent.templates import BROWSER_TOOLS, MAILBOX_TOOLS, TEMPLATES, TEXT_TOOLS, WEB_TOOLS
from dotagent.config import load_default_config
from dotagent.core.errors import InvalidValueError, NotFoundError
from dotagent.core.text import redact_known
from dotagent.scheduler.timing import plan_cron
from dotagent.server.views import ScheduleCreateRequest
from dotagent.store.models import REFUSES_CHARS

# The two collections, their pinned commits and licences.
SOURCES: dict[str, tuple[str, str, str]] = {
    "gbt": ("cobusgreyling/grok-bot-templates", "4f3f28b4e6578cd227ff7f4b78ec91d15fd091b5", "MIT"),
    "agb": ("mergisi/awesome-grokbot", "6210f2034c5737d1be100e227c8d308d9757ecf4", "CC0-1.0"),
}
# What a catalogue bot may be made with: the sets a template from outside Dot draws on.
ALLOWED: frozenset[str] = frozenset({*TEXT_TOOLS, *WEB_TOOLS, *BROWSER_TOOLS, *MAILBOX_TOOLS, "calendar_events"})
# What only Grok Bot has, which no catalogue text may still say.
GROK_ONLY: tuple[str, ...] = ("Grok", "/workspace", "Share as Template", "Week one is L1", "shared computer", "Plugins")
NOTICE: Path = Path(__file__).resolve().parents[2] / "src" / "dotagent" / "agent" / "LICENSE-template-catalogue.txt"


def test_every_template_has_an_id_of_its_own_beside_dots_own() -> None:
    templates = catalogue()
    assert len(templates) == 52
    ids: list[str] = [template.id for template in templates]
    assert len(set(ids)) == len(ids)
    own_names: set[str] = {template.name.casefold() for template in TEMPLATES}
    for template in templates:
        assert template.id.split("-", 1)[0] in SOURCES, template.id
        assert template.name.casefold() not in own_names, f"{template.id} repeats one of Dot's own"
        assert find_any_template(template.id) is template
    assert find_any_template(TEMPLATES[0].id) is TEMPLATES[0]
    with pytest.raises(NotFoundError):
        find_any_template("gbt-no-such-template")


def test_every_template_names_its_source_at_a_pinned_commit_under_its_licence() -> None:
    for template in catalogue():
        repo, commit, licence = SOURCES[template.id.split("-", 1)[0]]
        assert (template.source.repo, template.source.commit, template.source.licence) == (repo, commit, licence)
        assert template.source.url == f"https://github.com/{repo}/blob/{commit}/{template.source.path}"
        assert template.source.path.endswith(("template.yaml", "PROFILE.md")), template.id
    notice: str = NOTICE.read_text(encoding="utf-8")
    assert "Copyright (c) 2026 Cobus Greyling" in notice
    assert "The above copyright notice and this permission notice shall be included" in notice
    assert "CC0 1.0" in notice


def test_every_template_is_in_a_category_of_the_gallery() -> None:
    assert {template.category for template in catalogue()} <= set(CATEGORIES)
    assert category_of("ops") == "operations"
    assert category_of("Development") == "engineering"
    with pytest.raises(InvalidValueError):
        category_of("meta")


def test_a_catalogue_bot_is_made_with_the_tools_its_job_leans_on_and_never_a_terminal() -> None:
    for template in catalogue():
        assert template.tools, template.id
        assert set(TEXT_TOOLS) <= set(template.tools), template.id
        assert set(template.tools) <= ALLOWED, f"{template.id}: {sorted(set(template.tools) - ALLOWED)}"
        assert template.needs, template.id


def test_every_template_works_from_instructions_in_dots_words() -> None:
    for template in catalogue():
        assert len(template.instructions.split()) >= 80, template.id
        assert 0 < len(template.role) <= 120, template.id
        assert 0 < len(template.name) <= 60, template.id
        for said in GROK_ONLY:
            assert said not in template.instructions, f"{template.id} says {said!r}"
        assert redact_known(template.instructions, ()) == template.instructions, template.id
        assert len("\n".join(template.refuses)) <= REFUSES_CHARS, template.id
        assert template.questions == (), template.id


def test_a_template_that_suggests_a_schedule_carries_it_whole() -> None:
    least_gap: int = load_default_config().scheduler.min_interval_s
    suggesting: list[str] = []
    for template in catalogue():
        assert (template.cron == "") == (template.schedule == "") == (template.task == ""), template.id
        if template.cron == "":
            continue
        suggesting.append(template.id)
        plan_cron(template.cron, ZoneInfo("Europe/Istanbul"), least_gap, 1_800_000_000.0)
        ScheduleCreateRequest(
            name=template.name, goal=template.task, cron=template.cron, agent_id="agt_x", enabled=False
        )
    assert len(suggesting) == 9, suggesting


def test_a_routine_cadence_is_read_into_a_schedule() -> None:
    assert schedule_of("weekdays 09:00 in the Bot timezone") == ("Weekdays at 09:00", "0 9 * * 1-5")
    assert schedule_of("Mondays 10:30") == ("Mondays at 10:30", "30 10 * * 1")
    assert schedule_of("weeknights 18:00 in the Bot timezone") == ("Weeknights at 18:00", "0 18 * * 1-5")
    assert schedule_of("every other full moon") is None
    assert schedule_of("Mondays 25:00") is None


GREYLING_YAML: dict[str, object] = {
    "id": "social-queue",
    "name": "Social Queue",
    "title": "One idea into a week of unsent posts",
    "category": "creator",
    "job": "Own turning one idea into a week's posts in a review queue.",
    "soul": "You write in the attached voice.",
    "plugins": ["Notion", "X"],
    "sources": ["The idea the owner names"],
    "working_style": ["Label DRAFT"],
    "deliverable": "Queue table, pointer to the /workspace file.",
    "approval_never": ["publish or schedule on X"],
    "approval_ask": ["creating a new Notion database"],
    "first_task": "Write drafts to /workspace/social-queue.md. Week one is L1.",
    "no_data": "If Notion is unavailable, say so.",
    "never": ["Do not invent testimonials"],
    "routine": None,
    "share_safe": True,
}


def test_a_template_yaml_is_read_in_dots_words_with_its_edges_and_its_services() -> None:
    draft: BotDraft = draft_of_greyling(GreylingTemplate.model_validate(GREYLING_YAML), "https://example.com/t.yaml")
    assert draft.name == "Social Queue"
    assert draft.role == "One idea into a week of unsent posts"
    assert draft.instructions.startswith("You are Social Queue. Own turning one idea")
    assert "Write drafts to social-queue.md." in draft.instructions
    assert "file in your folder" in draft.instructions
    assert "L1" not in draft.instructions
    assert "draft_message" in draft.instructions, "Dot's rule that what leaves the Mac is a draft"
    assert draft.refuses == ("Publish or schedule on X", "Invent testimonials")
    assert set(BROWSER_TOOLS) <= set(draft.tools), "X is read in Dot's Chrome"
    assert "Notion connected to Dot" in draft.needs
    assert "X in Dot's Chrome, signed in" in draft.needs
    assert draft.source == "https://example.com/t.yaml"


PROFILE_MD: str = """---
name: Competitor Watch
category: marketing
integrations: [Slack, Gmail, Fax]
---

# Competitor Watch

You are Competitor Watch, a Grok Bot that watches competitor sites and posts a short digest when something ships.

## What you do

Check the competitor URLs the user names. Prefer a connector from Settings → Plugins.

## How you work
- English, brief

## Never
- Do not invent launches

## Shared computer

Keep durable files under `/workspace/competitor-watch/`.
"""


def test_a_profile_in_markdown_is_read_without_its_title_and_what_only_grok_bot_has() -> None:
    draft: BotDraft = draft_of_markdown(PROFILE_MD, "")
    assert draft.name == "Competitor Watch"
    assert draft.role == "Watches competitor sites and posts a short digest when something ships"
    assert draft.instructions.startswith("You are Competitor Watch, a bot that watches")
    assert "# Competitor Watch" not in draft.instructions
    assert "Shared computer" not in draft.instructions and "/workspace" not in draft.instructions
    assert "Settings › Connect apps" in draft.instructions
    assert "- Brief" in draft.instructions
    assert draft.refuses == ("Invent launches",)
    assert set(MAILBOX_TOOLS) <= set(draft.tools)
    assert set(WEB_TOOLS) <= set(draft.tools), "its words read the web"
    assert "Fax (Dot has no way to it yet)" in draft.needs
    assert draft.source == ""


def test_plain_instructions_are_read_with_no_name_for_the_owner_to_give() -> None:
    draft: BotDraft = draft_of_markdown("Summarise the notes I paste into three bullet points.", "")
    assert draft.name == ""
    assert draft.role == "Summarise the notes I paste into three bullet points"
    assert draft.tools == TEXT_TOOLS
    assert draft.needs == "What you give it in the chat"


def test_an_address_is_read_as_its_raw_file_and_another_kind_is_refused() -> None:
    """Item 2287: a file's page on GitHub is read as its raw file; an http(s) address as it is, without its fragment;
    another scheme, an address with a password, or none at all is refused."""
    assert (
        profile_address("https://github.com/mergisi/awesome-grokbot/blob/main/bots/marketing/x/PROFILE.md#top")
        == "https://raw.githubusercontent.com/mergisi/awesome-grokbot/main/bots/marketing/x/PROFILE.md"
    )
    assert profile_address(" https://example.com/bots/a.md?v=1#x ") == "https://example.com/bots/a.md?v=1"
    for refused in ("file:///etc/hosts", "ftp://example.com/a.md", "https://user:secret@example.com/a.md", "a.md"):
        with pytest.raises(InvalidValueError):
            profile_address(refused)
    assert readable_type("text/plain") and readable_type("text/markdown") and readable_type("application/x-yaml")
    assert not readable_type("text/html")
