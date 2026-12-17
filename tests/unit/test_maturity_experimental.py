"""An unproven feature of the maturity scorecard is labelled Experimental in three places (item 2492): its row in
docs/maturity.md, its page under docs/, and the web screen that switches it on or offers it. A proven row carries no
label, and a page labels nothing that is proven. ``EXPERIMENTAL`` names each labelled feature's page and screen: a
feature proven again leaves it (and its row, page and screen drop the label), a new unproven one joins it. A row whose
How says "Not built" has nothing to label.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCORECARD = "docs/maturity.md"
LABEL = "Experimental"
PAGE_LABEL = "Experimental (Deneysel)"
# What a screen shows: the badge of js/experimental.js, or the word in a tool's name.
SCREEN_LABELS: tuple[str, ...] = ("experimentalBadge()", "(experimental)")
NOT_BUILT = "Not built"


@dataclass(frozen=True)
class Place:
    """Where an experimental feature is labelled beside its row: its page and its web screen (repository paths)."""

    page: str
    screen: str


_PHONE_SCREEN = "src/dotagent/server/static/js/views/phone.js"
_TOOLS_SCREEN = "src/dotagent/server/static/js/tools.js"
EXPERIMENTAL: dict[str, Place] = {
    "The owner's iPhone (`phone_*` tools)": Place("docs/phone-control.md", _PHONE_SCREEN),
    "The iPhone app (DotNext)": Place("docs/phone.md", _PHONE_SCREEN),
    "Pages and chart cards shown in a DotNext chat": Place("docs/phone.md", _PHONE_SCREEN),
    "Products row, product sheet and Dot's bubble in a DotNext chat (items 2122 to 2124)": Place(
        "docs/phone.md", _PHONE_SCREEN
    ),
    "The iPhone's contacts (`phone_contacts_search`, item 2621)": Place("docs/phone.md", _PHONE_SCREEN),
    "DotNext APNs and lock-screen Live Activity": Place("docs/phone.md", _PHONE_SCREEN),
    "Ahrefs connector (item 2461)": Place("docs/extending.md", "src/dotagent/server/static/js/views/connectors.js"),
    "Canva connector (item 2461)": Place("docs/extending.md", "src/dotagent/server/static/js/views/connectors.js"),
    "Datadog connector (item 2461)": Place("docs/extending.md", "src/dotagent/server/static/js/views/connectors.js"),
    "Higgsfield connector (item 2461)": Place("docs/extending.md", "src/dotagent/server/static/js/views/connectors.js"),
    "Otter.ai connector (item 2461)": Place("docs/extending.md", "src/dotagent/server/static/js/views/connectors.js"),
    "Plaid Dashboard connector (item 2461)": Place(
        "docs/extending.md", "src/dotagent/server/static/js/views/connectors.js"
    ),
    "Railway connector (item 2461)": Place("docs/extending.md", "src/dotagent/server/static/js/views/connectors.js"),
    "Google Ads connector (item 2147)": Place("docs/extending.md", "src/dotagent/server/static/js/views/connectors.js"),
    "Google Analytics 4 connector (item 2147)": Place(
        "docs/extending.md", "src/dotagent/server/static/js/views/connectors.js"
    ),
    "Google Search Console connector (item 2147)": Place(
        "docs/extending.md", "src/dotagent/server/static/js/views/connectors.js"
    ),
    "Charts and product cards (`show_cards`, items 1967 and 2123)": Place(
        "docs/phone.md", "src/dotagent/server/static/js/chatcardchart.js"
    ),
    "Talk to Dot (item 2652)": Place("docs/voice.md", "src/dotagent/server/static/js/views/system.js"),
    "Making pictures (`generate_image`, item 1969)": Place(
        "docs/image-generation.md", "src/dotagent/server/static/js/tools.js"
    ),
    "Command schedules (item 2323)": Place(
        "docs/memory-and-schedules.md", "src/dotagent/server/static/js/views/schedules.js"
    ),
    "Schedule pre-check scripts (item 1855)": Place(
        "docs/memory-and-schedules.md", "src/dotagent/server/static/js/views/schedules.js"
    ),
    "Cua background driver (items 2007 and 2489)": Place(
        "docs/browser-and-computer-use.md", "src/dotagent/server/static/js/tools.js"
    ),
    "Custom providers (`[providers.*]`, item 1949)": Place(
        "docs/models.md", "src/dotagent/server/static/js/views/keys.js"
    ),
    "Loading a browser extension (`browser_extension_load`, item 2322)": Place(
        "docs/browser-and-computer-use.md", "src/dotagent/server/static/js/tools.js"
    ),
    "MCP resource reads (`mcp_resource`, item 2029)": Place(
        "docs/extending.md", "src/dotagent/server/static/js/tools.js"
    ),
    "Objectives (`objective_*`, item 2068)": Place("docs/proactive.md", "src/dotagent/server/static/js/tools.js"),
    "Morning brief": Place("docs/proactive.md", "src/dotagent/server/static/js/briefcard.js"),
    "Evening check-in": Place("docs/proactive.md", "src/dotagent/server/static/js/checkincard.js"),
    "Proof checks (`add_proof`, item 1853)": Place("docs/autonomy.md", "src/dotagent/server/static/js/tools.js"),
    "Safari read and act (item 1959)": Place(
        "docs/browser-and-computer-use.md", "src/dotagent/server/static/js/tools.js"
    ),
    "Webhook routines (`POST /api/hooks/<id>`, item 1970)": Place(
        "docs/hooks.md", "src/dotagent/server/static/js/views/hooks.js"
    ),
    "One-time codes from Mail and Messages (`code_fetch`)": Place("docs/safety.md", _TOOLS_SCREEN),
    "Recon (`recon`)": Place("docs/recon.md", _TOOLS_SCREEN),
    "Security scan (`security_scan`)": Place("docs/security.md", _TOOLS_SCREEN),
    "Solving human checks (`browser_captcha`)": Place("docs/captcha.md", _TOOLS_SCREEN),
    "Skills (`skill`, `skill_save`)": Place("docs/extending.md", _TOOLS_SCREEN),
    "Plugins": Place("docs/extending.md", _TOOLS_SCREEN),
    "Pages shown in chat (`show_page`)": Place("docs/runs.md", _TOOLS_SCREEN),
}


@dataclass(frozen=True)
class Row:
    """A scorecard row's cells: the feature, its date (or ``unproven``), how it was proven and its known gaps."""

    feature: str
    proven: str
    how: str
    gaps: str


def rows(scorecard: str) -> list[Row]:
    """The rows between the scorecard's markers (scripts/check_maturity.py checks their shape)."""
    table = scorecard.split("<!-- maturity:start -->", 1)[1].split("<!-- maturity:end -->", 1)[0]
    found: list[Row] = []
    for line in table.strip().splitlines()[2:]:
        feature, proven, how, gaps = (cell.strip() for cell in line.strip().strip("|").split("|"))
        found.append(Row(feature=feature, proven=proven, how=how, gaps=gaps))
    return found


def label_errors(scorecard: str, texts: dict[str, str], places: dict[str, Place]) -> list[str]:
    """What breaks the three-places rule: ``texts`` holds every docs page and screen by its repository path."""
    errors: list[str] = []
    table = rows(scorecard)
    unproven = {row.feature for row in table if row.proven == "unproven" and not row.how.startswith(NOT_BUILT)}
    errors.extend(
        f"unproven, so Experimental: label its row and name its page and screen in EXPERIMENTAL: {name}"
        for name in sorted(unproven - places.keys())
    )
    errors.extend(
        f"proven or gone: drop its label from its row, page and screen, and its EXPERIMENTAL entry: {name}"
        for name in sorted(places.keys() - unproven)
    )
    for row in table:
        if row.feature in places and LABEL not in row.gaps:
            errors.append(f"its row's Known gaps lack **{LABEL}**: {row.feature}")
        if row.feature not in unproven and LABEL in row.gaps:
            errors.append(f"a row that is not unproven says {LABEL}: {row.feature}")
    for name, place in sorted(places.items()):
        if PAGE_LABEL not in texts[place.page]:
            errors.append(f"{place.page} lacks {PAGE_LABEL!r}, the label of {name}")
        if not any(label in texts[place.screen] for label in SCREEN_LABELS):
            errors.append(f"{place.screen} shows no {SCREEN_LABELS}, the label of {name}")
    labelled_pages = {place.page for place in places.values()}
    errors.extend(
        f"{path} says {PAGE_LABEL!r}, and no unproven feature in EXPERIMENTAL has it as its page"
        for path, text in sorted(texts.items())
        if path.startswith("docs/") and path != SCORECARD and PAGE_LABEL in text and path not in labelled_pages
    )
    return errors


def _texts() -> dict[str, str]:
    paths = {str(path.relative_to(ROOT)) for path in (ROOT / "docs").glob("*.md")}
    paths |= {place.screen for place in EXPERIMENTAL.values()}
    return {path: (ROOT / path).read_text(encoding="utf-8") for path in paths}


def test_every_unproven_feature_is_labelled_experimental_in_three_places() -> None:
    texts = _texts()
    assert label_errors(texts[SCORECARD], texts, EXPERIMENTAL) == []


def test_a_label_missing_or_left_behind_is_found() -> None:
    scorecard = (
        "<!-- maturity:start -->\n| Feature | Last proven | How | Known gaps |\n| --- | --- | --- | --- |\n"
        "| Labelled | unproven | a stand-in | **Experimental** |\n"
        "| Unlabelled | unproven | a stand-in | |\n"
        "| Proven again | 2026-12-01 | a real run | **Experimental** |\n"
        "| Teams | unproven | Not built | |\n<!-- maturity:end -->\n"
    )
    places = {
        "Labelled": Place("docs/a.md", "js/a.js"),
        "Proven again": Place("docs/b.md", "js/b.js"),
    }
    texts = {
        "docs/a.md": "# A\n\n**Experimental (Deneysel).** Not yet.\n",
        "docs/b.md": "# B\n",
        "docs/c.md": "# C\n\n**Experimental (Deneysel).** Left behind.\n",
        "js/a.js": "title: [name, experimentalBadge()]",
        "js/b.js": "title: name",
    }
    assert label_errors(scorecard, texts, places) == [
        "unproven, so Experimental: label its row and name its page and screen in EXPERIMENTAL: Unlabelled",
        "proven or gone: drop its label from its row, page and screen, and its EXPERIMENTAL entry: Proven again",
        "a row that is not unproven says Experimental: Proven again",
        "docs/b.md lacks 'Experimental (Deneysel)', the label of Proven again",
        "js/b.js shows no ('experimentalBadge()', '(experimental)'), the label of Proven again",
        "docs/c.md says 'Experimental (Deneysel)', and no unproven feature in EXPERIMENTAL has it as its page",
    ]


# Features audit #1959 found with no scorecard row at all (item 3131): a row each, proven or unproven, so a feature
# cannot be missing from the scorecard silently. The backticked tool names of every row must be tools Dot really has
# (the prompt-surface fixture), except the conditional ones the fixture never carries.
REQUIRED_ROWS: tuple[str, ...] = (
    "One-time codes from Mail and Messages (`code_fetch`)",
    "Recon (`recon`)",
    "Security scan (`security_scan`)",
    "Solving human checks (`browser_captcha`)",
    "Skills (`skill`, `skill_save`)",
    "Plugins",
    "Pages shown in chat (`show_page`)",
)
# generate_image joins them with item 3259: it is built only while [image_generation] is on, so the default surface
# the fixture renders does not carry it.
CONDITIONAL_TOOLS: frozenset[str] = frozenset({"claude_code", "code_fetch", "generate_image", "mcp_resource"})


def test_the_audited_features_have_rows_naming_real_tools() -> None:
    table = rows((ROOT / SCORECARD).read_text(encoding="utf-8"))
    features = {row.feature for row in table}
    assert [name for name in REQUIRED_ROWS if name not in features] == []
    fixture = json.loads((ROOT / "tests/fixtures/prompt_surface/tools.json").read_text(encoding="utf-8"))
    real = {tool["name"] for tool in fixture} | CONDITIONAL_TOOLS
    named = {name for row in table for name in re.findall(r"`([a-z][a-z0-9_]*)`", row.feature)}
    assert sorted(named - real) == []
