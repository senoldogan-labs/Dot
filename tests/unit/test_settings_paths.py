"""Every settings path Dot's words name is a page the owner finds there (item 4020).

The web and desktop apps are gone and the phone's Settings was regrouped, so a path written for those
surfaces sends the owner to a page that is not there. This holds the paths named under ``src/dotagent``
(texts the owner or the model reads, and comments) and in ``docs`` to the phone's pages: the Settings root rows, the
pages under Access, and the named sections and buttons below them. The always-needs-a-human files of
REVIEW.md are left out and listed in the item's record instead; ``agent/template_profile.py`` is left
out because it rewrites the old names on purpose. A path in another app's settings (macOS, iOS,
1Password) is not Dot's and is skipped by its prefix.
"""

import re
from pathlib import Path

_ROOT: Path = Path(__file__).resolve().parents[2]
_SRC: Path = _ROOT / "src" / "dotagent"

# The phone's Settings, as ios/Next/Settings draws it: the root rows and buttons, and below a page
# the pages, sections and buttons a path may name there. A page not named here ends the path.
_ROOT_PAGES: frozenset[str] = frozenset(
    [
        "Profile",
        "Access",
        "Usage",
        "Saved",
        "Notifications",
        "Appearance",
        "Chat",
        "Voice",
        "General",
        "Channels",
        "Skills",
        "Agents",
        "Devices",
        "Backups",
        "Problems",
    ]
) | {
    "Connect apps",
    "AI services",
    "Web search",
    "Scheduled tasks",
    "Maintenance",
    "Health and version",
    "Release the stop",
}
_BELOW: dict[str, frozenset[str]] = {
    "Access": frozenset({"Plugins", "Memory", "How Dot asks", "Passwords", "Browser", "Devices"}),
    "Memory": frozenset({"Tell Dot something about you"}),
    "How Dot asks": frozenset({"Keep Dot's commands in a safe box", "Tasks register bug bounty scopes"}),
    "Browser": frozenset({"My Chrome", "Use"}),
    "Appearance": frozenset({"App icon", "Theme", "Dot's messages", "Lists", "Steps in chat"}),
    "Chat": frozenset(
        {
            "Reactions",
            "Messages",
            "Show steps",
            "Fold steps",
            "Show working time",
            "Show Dot in chats",
            "Show what ran without asking",
            "Moving faces",
            "Show the day in a new chat",
            "Say a first line at once",
        }
    ),
    "General": frozenset({"Voice", "Language", "Messages", "Problems", "Developer mode"}),
    "Voice": frozenset({"Calls with Dot"}),
    "Connect apps": frozenset({"Authorize", "Manage plugins", "1Password"}),
    "AI services": frozenset({"Google"}),
    "Scheduled tasks": frozenset({"Unscheduled"}),
    "Problems": frozenset({"Shake to report a problem"}),
    "Health and version": frozenset({"Health checks"}),
    "Maintenance": frozenset({"Diagnostics", "Speed", "Open source licences"}),
}

# REVIEW.md's always-needs-a-human paths, and the one file that names the old pages to rewrite them.
_LEFT_OUT: tuple[str, ...] = (
    "policy/",
    "vault/",
    "undo/",
    "agent/approvals.py",
    "agent/review.py",
    "agent/gate.py",
    "agent/template_profile.py",
    "secrets.py",
    "server/guard.py",
    "server/pairing.py",
    "server/routes_keys.py",
)

# The page whose "Settings ›" is GitHub's.
_GITHUB_DOCS: frozenset[str] = frozenset({"operations.md"})

# Another app's settings, named with its owner.
_ELSEWHERE: re.Pattern[str] = re.compile(
    r"(?:System Settings|iOS Settings|iPhone's Settings|1Password app[^\"]*Settings) ›"
)


def _wrong_paths(text: str) -> list[list[str]]:
    """The settings paths ``text`` names that no page answers to; a path split over lines is joined."""
    joined: str = re.sub(r"\s+", " ", text).replace(" # ", " ").replace("**", "").replace('› "', "› ")
    paths: list[list[str]] = []
    for match in re.finditer(r"Settings › ", joined):
        if _ELSEWHERE.search(joined[max(0, match.start() - 40) : match.end()]):
            continue
        rest: str = joined[match.end() :]
        segments: list[str] = []
        allowed: frozenset[str] = _ROOT_PAGES
        while True:
            name: str | None = next(
                (page for page in allowed if rest.startswith(page) and not rest[len(page) :][:1].isalnum()), None
            )
            if name is None:
                # The words after the arrow name no page there: keep them, so the failure says them.
                segments.append(re.split(r"[\"'.,;:)\]]", rest, maxsplit=1)[0].strip())
                paths.append(segments)
                break
            segments.append(name)
            rest = rest[len(name) :]
            if not rest.startswith(" › "):
                break
            rest = rest[3:]
            allowed = _BELOW.get(name, frozenset())
    return paths


def test_every_settings_path_named_in_src_is_a_page_that_exists() -> None:
    wrong: list[str] = []
    for path in sorted(_SRC.rglob("*")):
        if not path.is_file() or path.suffix not in {".py", ".toml", ".md"}:
            continue
        relative: str = path.relative_to(_SRC).as_posix()
        if relative.startswith(_LEFT_OUT):
            continue
        text: str = path.read_text(encoding="utf-8")
        wrong.extend(f"src/dotagent/{relative}: Settings › {' › '.join(segments)}" for segments in _wrong_paths(text))
        wrong.extend(
            f"src/dotagent/{relative}: {old}"
            for old in ("Customize ›", "Connectors page", "Schedules page")
            if old in text
        )
    assert wrong == [], wrong


def test_every_settings_path_named_in_the_docs_is_a_page_that_exists() -> None:
    wrong: list[str] = [
        f"docs/{path.name}: Settings › {' › '.join(segments)}"
        for path in sorted((_ROOT / "docs").glob("*.md"))
        if path.name not in _GITHUB_DOCS
        for segments in _wrong_paths(path.read_text(encoding="utf-8"))
    ]
    assert wrong == [], wrong
