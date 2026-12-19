"""Write ``src/dotagent/agent/template_catalogue.json``, the catalogue of bot templates Dot ships (item 2286), from
two collections of Grok Bot profiles at pinned commits:

- Cobus Greyling's grok-bot-templates (MIT): each ``templates/<category>/<id>/template.yaml``.
- mergisi's awesome-grokbot (CC0 1.0): each profile ``bots.json`` lists, its ``PROFILE.md``.

The repositories are fetched as archives of the pinned commits into a temporary folder, read with
:mod:`dotagent.agent.template_profile` (the reader an import uses), and only the JSON is written; nothing of the
downloads is kept. A template is left out, and the run says why, when Dot ships a template of the same job (its id or
name), when it is about Grok Bot itself (making or sharing Grok Bot templates, its fleet, its memory), when the other
collection has the same bot (grok-bot-templates' is kept: it has the longer instructions), or when its instructions are
too short to work from, or when its job is a connector Dot no longer lists.

    uv run python scripts/build_template_catalogue.py
"""

import io
import json
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import yaml

from dotagent.agent.template_profile import (
    BotDraft,
    CatalogueTemplate,
    GreylingTemplate,
    TemplateSource,
    catalogue_entry,
    category_of,
    draft_of_greyling,
    draft_of_markdown,
)
from dotagent.agent.templates import TEMPLATES


@dataclass(frozen=True)
class Collection:
    """A collection of profiles at a pinned commit."""

    name: str
    repo: str
    commit: str
    author: str
    licence: str
    prefix: str


GREYLING: Final[Collection] = Collection(
    name="Grok Bot Templates",
    repo="cobusgreyling/grok-bot-templates",
    commit="4f3f28b4e6578cd227ff7f4b78ec91d15fd091b5",
    author="Cobus Greyling",
    licence="MIT",
    prefix="gbt",
)
AWESOME: Final[Collection] = Collection(
    name="Awesome Grok Bot",
    repo="mergisi/awesome-grokbot",
    commit="6210f2034c5737d1be100e227c8d308d9757ecf4",
    author="mergisi",
    licence="CC0-1.0",
    prefix="agb",
)

# Templates about Grok Bot itself, which a bot on this Mac has nothing to do with.
ABOUT_GROK_BOT: Final[frozenset[str]] = frozenset(
    {"foundry", "gardener", "installer", "roster", "router", "sanitizer", "bot-team-coach"}
)
# Templates whose job is a connector Dot no longer lists (item 3416 removed the Google reporting ones).
NEEDS_REMOVED_CONNECTOR: Final[frozenset[str]] = frozenset({"seo-pages"})
# awesome-grokbot's bots that grok-bot-templates has under another id, with that id.
SAME_JOB: Final[dict[str, str]] = {
    "focus-defender": "calendar-defender",
    "feature-ask-finder": "feature-ask-collator",
    "what-did-we-promise": "promise-log",
    "trip-concierge": "travel-desk",
    "subscription-pruner": "subscription-audit",
    "changelog-bot": "changelog",
    "viral-tweet-scout": "thread-scout",
    "outbound-voice": "sales-outbound",
}
# The fewest words of instructions a template keeps: a profile of a sentence or two is not one to work from.
FEWEST_WORDS: Final[int] = 80
OUT: Final[Path] = Path(__file__).resolve().parent.parent / "src" / "dotagent" / "agent" / "template_catalogue.json"
_ATTEMPTS: Final[int] = 4
_MOST_ARCHIVE_BYTES: Final[int] = 50 * 1024 * 1024


def fetch_archive(collection: Collection, into: Path) -> Path:
    """The repository at its pinned commit, unpacked under ``into``: its root folder. A failed download is tried
    again with a growing wait, and the last failure raised."""
    url: str = f"https://codeload.github.com/{collection.repo}/tar.gz/{collection.commit}"
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(url, timeout=60) as answer:
                body: bytes = answer.read(_MOST_ARCHIVE_BYTES + 1)
            break
        except (urllib.error.URLError, TimeoutError) as exc:
            print(f"warning: fetching {url} failed (attempt {attempt}): {exc}", file=sys.stderr)
            if attempt == _ATTEMPTS:
                raise
            time.sleep(2**attempt)
    if len(body) > _MOST_ARCHIVE_BYTES:
        raise RuntimeError(f"{url} is larger than {_MOST_ARCHIVE_BYTES} bytes")
    with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as archive:
        archive.extractall(into, filter="data")
    roots: list[Path] = [path for path in into.iterdir() if path.is_dir()]
    if len(roots) != 1:
        raise RuntimeError(f"{url} unpacked into {len(roots)} folders, not one")
    return roots[0]


def source_of(collection: Collection, path: str) -> TemplateSource:
    return TemplateSource(
        collection=collection.name,
        repo=collection.repo,
        path=path,
        commit=collection.commit,
        author=collection.author,
        licence=collection.licence,
        url=f"https://github.com/{collection.repo}/blob/{collection.commit}/{path}",
    )


def dots_own() -> frozenset[str]:
    """The ids and names of Dot's own templates, in lower case."""
    return frozenset({template.id for template in TEMPLATES} | {template.name.casefold() for template in TEMPLATES})


def skipped_for(template_id: str, draft: BotDraft, kept_ids: frozenset[str]) -> str | None:
    """Why a template is left out, or ``None`` to keep it."""
    if template_id in ABOUT_GROK_BOT:
        return "about Grok Bot itself"
    if template_id in NEEDS_REMOVED_CONNECTOR:
        return "works from a connector Dot no longer lists"
    own: frozenset[str] = dots_own()
    if template_id in own or draft.name.casefold() in own:
        return "Dot ships a template of this job"
    if template_id in kept_ids:
        return "grok-bot-templates has the same bot"
    if template_id in SAME_JOB:
        return f"grok-bot-templates has the same job as {SAME_JOB[template_id]}"
    if len(draft.instructions.split()) < FEWEST_WORDS:
        return "too short to work from"
    return None


def greyling_entries(root: Path) -> tuple[list[CatalogueTemplate], dict[str, str]]:
    kept: list[CatalogueTemplate] = []
    skipped: dict[str, str] = {}
    for path in sorted(root.glob("templates/*/*/template.yaml")):
        template: GreylingTemplate = GreylingTemplate.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        relative: str = path.relative_to(root).as_posix()
        source: TemplateSource = source_of(GREYLING, relative)
        draft: BotDraft = draft_of_greyling(template, source.url)
        why: str | None = skipped_for(template.id, draft, frozenset())
        if why is not None:
            skipped[template.id] = why
            continue
        cadence: str = "" if template.routine is None else template.routine.cadence
        kept.append(
            catalogue_entry(f"{GREYLING.prefix}-{template.id}", draft, category_of(template.category), source, cadence)
        )
    return kept, skipped


def awesome_entries(root: Path, greyling_ids: frozenset[str]) -> tuple[list[CatalogueTemplate], dict[str, str]]:
    index: object = json.loads((root / "bots.json").read_text(encoding="utf-8"))
    if not isinstance(index, dict) or not isinstance(index.get("bots"), list):
        raise RuntimeError("awesome-grokbot's bots.json has no list of bots")
    kept: list[CatalogueTemplate] = []
    skipped: dict[str, str] = {}
    for bot in index["bots"]:
        bot_id, path, category, specialty = (str(bot["id"]), str(bot["path"]), str(bot["category"]), bot["specialty"])
        source: TemplateSource = source_of(AWESOME, path)
        draft: BotDraft = draft_of_markdown((root / path).read_text(encoding="utf-8"), source.url)
        # bots.json says in a few words what each does: the role line, as the gallery's card shows it.
        draft = draft.model_copy(update={"role": str(specialty)[:1].upper() + str(specialty)[1:]})
        why: str | None = skipped_for(bot_id, draft, greyling_ids)
        if why is not None:
            skipped[bot_id] = why
            continue
        kept.append(catalogue_entry(f"{AWESOME.prefix}-{bot_id}", draft, category_of(category), source, ""))
    return kept, skipped


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        greyling_root: Path = fetch_archive(GREYLING, Path(folder) / "greyling")
        awesome_root: Path = fetch_archive(AWESOME, Path(folder) / "awesome")
        greyling, greyling_skipped = greyling_entries(greyling_root)
        greyling_ids: frozenset[str] = frozenset(
            path.parent.name for path in greyling_root.glob("templates/*/*/template.yaml")
        )
        awesome, awesome_skipped = awesome_entries(awesome_root, greyling_ids)
    entries: list[CatalogueTemplate] = [*greyling, *awesome]
    OUT.write_text(
        json.dumps([entry.model_dump(mode="json") for entry in entries], indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    for collection, kept, skipped in ((GREYLING, greyling, greyling_skipped), (AWESOME, awesome, awesome_skipped)):
        print(f"{collection.repo}: {len(kept)} kept, {len(skipped)} left out")
        for template_id, why in sorted(skipped.items()):
            print(f"  - {template_id}: {why}")
    print(f"wrote {len(entries)} templates to {OUT}")


if __name__ == "__main__":
    main()
