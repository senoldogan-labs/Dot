"""The icon a skill shows (item 408): the ``icon`` of its frontmatter when it names one of the interface's icons
(``static/js/icons.js``, Lucide's shapes), else one read from its name and description by the words they use, else
the spark every skill wore before. The names are the interface's, read from it."""

import re
from collections.abc import Iterable
from pathlib import Path

# The interface's icons by name, read from icons.js's SHAPES, so that an icon added there is one a skill may name with
# no second list to keep in step (item 540: an icon added to the interface without it turned a unit test red on main).
_ICONS_JS: Path = Path(__file__).resolve().parents[1] / "server" / "static" / "js" / "icons.js"
_SHAPE: re.Pattern[str] = re.compile(r'^  "?([A-Za-z][A-Za-z0-9]*)"?: \[', re.MULTILINE)


def icon_names_in(path: Path) -> frozenset[str]:
    """The icon names ``path`` declares, and none when it is not there: the daemon starts without the web
    interface's files, and a skill's declared icon then falls back to the one its words name (item 3399)."""
    try:
        return frozenset(_SHAPE.findall(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return frozenset()


ICON_NAMES: frozenset[str] = icon_names_in(_ICONS_JS)
# What a skill is about, by the words of its name and description, and the icon that says so; the first match wins.
_BY_WORDS: tuple[tuple[frozenset[str], str], ...] = (
    (
        frozenset(
            {
                "mail",
                "email",
                "e-mail",
                "gmail",
                "outlook",
                "inbox",
                "newsletter",
            }
        ),
        "mail",
    ),
    (
        frozenset(
            {
                "calendar",
                "meeting",
                "meetings",
                "schedule",
                "appointment",
                "event",
                "events",
                "agenda",
            }
        ),
        "calendar",
    ),
    (
        frozenset(
            {
                "excel",
                "xlsx",
                "spreadsheet",
                "spreadsheets",
                "sheet",
                "sheets",
                "csv",
                "workbook",
                "table",
            }
        ),
        "columns",
    ),
    (
        frozenset(
            {
                "powerpoint",
                "pptx",
                "slides",
                "slide",
                "presentation",
                "deck",
                "keynote",
            }
        ),
        "layers",
    ),
    (
        frozenset(
            {
                "word",
                "docx",
                "document",
                "documents",
                "letter",
                "contract",
                "report",
                "memo",
                "pdf",
                "invoice",
            }
        ),
        "file",
    ),
    (
        frozenset(
            {
                "git",
                "commit",
                "commits",
                "branch",
                "merge",
                "release",
                "github",
                "gitlab",
                "pr",
                "pull",
            }
        ),
        "branch",
    ),
    (
        frozenset(
            {
                "test",
                "tests",
                "testing",
                "review",
                "lint",
                "debug",
                "debugging",
                "verify",
                "qa",
            }
        ),
        "squareCheck",
    ),
    (
        frozenset(
            {
                "code",
                "coding",
                "script",
                "scripts",
                "shell",
                "terminal",
                "command",
                "cli",
                "deploy",
                "build",
            }
        ),
        "terminal",
    ),
    (
        frozenset(
            {
                "browser",
                "web",
                "website",
                "site",
                "scrape",
                "scraping",
                "crawl",
                "page",
                "url",
            }
        ),
        "globe",
    ),
    (
        frozenset(
            {
                "search",
                "find",
                "lookup",
                "research",
                "investigate",
                "discover",
            }
        ),
        "search",
    ),
    (
        frozenset(
            {
                "image",
                "images",
                "photo",
                "photos",
                "picture",
                "screenshot",
                "design",
                "designs",
                "logo",
                "figma",
                "canva",
            }
        ),
        "image",
    ),
    (
        frozenset(
            {
                "message",
                "messages",
                "slack",
                "chat",
                "sms",
                "imessage",
                "whatsapp",
                "telegram",
                "discord",
            }
        ),
        "message",
    ),
    (
        frozenset(
            {
                "database",
                "sql",
                "postgres",
                "sqlite",
                "query",
                "queries",
                "data",
                "analytics",
            }
        ),
        "database",
    ),
    (
        frozenset(
            {
                "password",
                "passwords",
                "secret",
                "secrets",
                "key",
                "keys",
                "security",
                "auth",
                "login",
            }
        ),
        "lock",
    ),
    (
        frozenset(
            {
                "cloud",
                "drive",
                "onedrive",
                "dropbox",
                "icloud",
                "sync",
                "backup",
                "upload",
            }
        ),
        "cloud",
    ),
    (
        frozenset(
            {
                "memory",
                "remember",
                "notes",
                "note",
                "journal",
                "learn",
                "knowledge",
            }
        ),
        "brain",
    ),
    (
        frozenset(
            {
                "write",
                "writing",
                "draft",
                "blog",
                "post",
                "posts",
                "article",
                "copy",
                "tweet",
                "linkedin",
            }
        ),
        "pencil",
    ),
    (
        frozenset(
            {
                "plan",
                "planning",
                "project",
                "projects",
                "task",
                "tasks",
                "todo",
                "todoist",
                "linear",
                "jira",
            }
        ),
        "squareCheck",
    ),
    (
        frozenset(
            {
                "phone",
                "iphone",
                "mobile",
                "ios",
                "android",
                "app",
            }
        ),
        "smartphone",
    ),
    (
        frozenset(
            {
                "mac",
                "macos",
                "finder",
                "desktop",
                "window",
                "windows",
                "screen",
                "automation",
                "applescript",
            }
        ),
        "monitor",
    ),
    (
        frozenset(
            {
                "user",
                "users",
                "customer",
                "customers",
                "contact",
                "contacts",
                "people",
                "crm",
                "team",
            }
        ),
        "users",
    ),
    (
        frozenset(
            {
                "money",
                "payment",
                "payments",
                "stripe",
                "paypal",
                "budget",
                "finance",
                "accounting",
                "tax",
            }
        ),
        "sliders",
    ),
)
_DEFAULT_ICON: str = "sparkle"
_WORD: re.Pattern[str] = re.compile(r"[a-z0-9][a-z0-9+#-]*")


def skill_icon(declared: str | None, texts: Iterable[str]) -> str:
    """The icon of a skill: ``declared`` when it is one of the interface's, else the first of ``_BY_WORDS`` whose words
    meet those of ``texts`` (the name, then the description), else the spark."""
    if declared is not None and declared in ICON_NAMES:
        return declared
    for text in texts:
        words: set[str] = set(_WORD.findall(text.lower()))
        words |= {part for word in words for part in word.split("-")}
        for about, icon in _BY_WORDS:
            if words & about:
                return icon
    return _DEFAULT_ICON
