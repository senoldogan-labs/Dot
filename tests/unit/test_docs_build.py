"""The docs site builds under ``mkdocs build --strict`` because its files agree with ``mkdocs.yml`` (item 2705).

The ``Docs`` workflow builds the site with ``--strict`` on every push to main, so a page that no ``nav`` entry lists, or
a link that points at a file ``docs/`` does not hold, turned the run red on main after it had merged (two pushes of
2026-12-04: ``phone.md`` linked an anchor the page lacked, ``development.md`` linked ``../CLAUDE.md#checks``). This
reads the files and fails on the pull request instead, with no network and no MkDocs:

- a page of ``docs/`` that is in neither ``nav`` nor ``exclude_docs``, and a ``nav`` entry whose page is not there;
- a relative link (or image) of a page whose target is not a file under ``docs/``, with the file's case as written (a
  Mac's file system forgives ``Safety.md``, the Linux runner does not), so a link to ``../REVIEW.md`` or to a source
  file fails: it is plain text or its URL on GitHub;
- a link to an anchor the target page does not have, a heading's slug as Python-Markdown's ``toc`` makes it, or an
  ``<a id="...">`` the page writes.

The build itself runs in the workflow, on pull requests too (``docs/**`` and ``mkdocs.yml`` trigger it).
"""

from __future__ import annotations

import posixpath
import re
import unicodedata
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
import yaml

ROOT: Path = Path(__file__).resolve().parents[2]

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_CODE_SPAN = re.compile(r"(`+)(?:(?!\1).)+?\1")
# A link or an image: `[text](target "title")`, the target bare or in angle brackets.
_INLINE_LINK = re.compile(r"\]\(\s*(?:<([^>]*)>|([^)\s]*))(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")
# A reference definition: `[id]: target`.
_REFERENCE = re.compile(r"^ {0,3}\[[^\]]+\]:\s*<?([^\s>]+)>?", re.MULTILINE)
_ATX_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_SETEXT_UNDERLINE = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_ANCHOR_TAG = re.compile(r"<a\s[^>]*?\b(?:id|name)=[\"']([^\"']+)[\"']", re.IGNORECASE)
_NUMBERED_ID = re.compile(r"^(.*)_([0-9]+)$")


def _nav_pages(nav: object) -> list[str]:
    """The pages a ``nav`` value lists, in order, from its nested sections."""
    if isinstance(nav, str):
        return [nav]
    if isinstance(nav, list):
        return [page for item in nav for page in _nav_pages(item)]
    if isinstance(nav, dict):
        return [page for item in nav.values() for page in _nav_pages(item)]
    return []


def _pattern_regex(pattern: str) -> re.Pattern[str]:
    """A ``exclude_docs`` line (gitignore's rules: ``*``, ``**`` and ``?``; no negation, no character class, no escape)
    as a regex over a page's path."""
    if pattern.startswith("!"):
        raise ValueError(f"exclude_docs pattern {pattern!r}: a negation is not read here; list what is excluded")
    if "[" in pattern or "\\" in pattern:
        raise ValueError(
            f"exclude_docs pattern {pattern!r}: a character class or an escape is not read here; use * ** or ? only"
        )
    directory_only = pattern.endswith("/")
    body = pattern.strip("/")
    anchored = pattern.startswith("/") or "/" in body
    parts: list[str] = []
    i = 0
    while i < len(body):
        if body.startswith("**/", i):
            parts.append("(?:.*/)?")
            i += 3
        elif body.startswith("**", i):
            parts.append(".*")
            i += 2
        elif body[i] == "*":
            parts.append("[^/]*")
            i += 1
        elif body[i] == "?":
            parts.append("[^/]")
            i += 1
        else:
            parts.append(re.escape(body[i]))
            i += 1
    prefix = "" if anchored else "(?:.*/)?"
    ending = "/.*" if directory_only else "(?:/.*)?"
    return re.compile(f"^{prefix}{''.join(parts)}{ending}$")


def _excluded(page: str, patterns: list[re.Pattern[str]]) -> bool:
    return any(pattern.match(page) for pattern in patterns)


def unlisted_pages(root: Path) -> list[str]:
    """Pages of ``docs/`` that ``nav`` does not list nor ``exclude_docs`` exclude, and the nav's missing pages."""
    config = yaml.safe_load((root / "mkdocs.yml").read_text(encoding="utf-8"))
    listed = set(_nav_pages(config.get("nav")))
    lines = [line.strip() for line in (config.get("exclude_docs") or "").splitlines() if line.strip()]
    excluded = [_pattern_regex(line) for line in lines]
    docs = root / "docs"
    pages = {path.relative_to(docs).as_posix() for path in docs.rglob("*.md")}
    problems = [
        f"{page}: in neither nav nor exclude_docs"
        for page in sorted(pages)
        if page not in listed and not _excluded(page, excluded)
    ]
    problems += [f"{page}: nav names a page docs/ does not have" for page in sorted(listed - pages)]
    return problems


def _prose(text: str) -> str:
    """``text`` without fenced code blocks and inline code spans, which hold no links."""
    kept: list[str] = []
    fence: str | None = None
    for line in text.split("\n"):
        match = _FENCE.match(line)
        if fence is None and match:
            fence = match.group(1)[0]
            kept.append("")
        elif fence is not None:
            if match and match.group(1)[0] == fence:
                fence = None
            kept.append("")
        else:
            kept.append(_CODE_SPAN.sub("", line))
    return "\n".join(kept)


def _slugify(text: str) -> str:
    """Python-Markdown's ``toc`` slug, which MkDocs uses for a heading's anchor."""
    value = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    value = re.sub(r"[^\w\s-]", "", value).strip().lower()
    return re.sub(r"[-\s]+", "-", value)


def _heading_text(raw: str) -> str:
    """A heading's words as the browser shows them: links, emphasis, code marks and tags removed."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", raw)
    text = re.sub(r"</?[A-Za-z][^>]*>", "", text)
    text = text.replace("`", "")
    text = re.sub(r"(\*+)(\S(?:.*?\S)?)\1", r"\2", text)
    return re.sub(r"(?<!\w)_+(\S(?:.*?\S)?)_+(?!\w)", r"\1", text)


def anchors(text: str) -> set[str]:
    """The ids a page has: each heading's slug, the toc's ``_1`` suffix for a repeat, and every ``<a id>``."""
    found: set[str] = set(_ANCHOR_TAG.findall(text))
    used: set[str] = set(found)
    fence: str | None = None
    previous = ""
    for line in text.split("\n"):
        match = _FENCE.match(line)
        if fence is None and match:
            fence = match.group(1)[0]
        elif fence is not None:
            if match and match.group(1)[0] == fence:
                fence = None
            continue
        heading: str | None = None
        atx = _ATX_HEADING.match(line)
        if atx:
            heading = atx.group(2)
        elif (
            _SETEXT_UNDERLINE.match(line)
            and previous.strip()
            and not previous.lstrip().startswith(("#", "-", "*", ">"))
        ):
            heading = previous.strip()
        previous = line
        if heading is None:
            continue
        slug = _slugify(_heading_text(heading))
        while slug in used or not slug:
            numbered = _NUMBERED_ID.match(slug)
            slug = f"{numbered.group(1)}_{int(numbered.group(2)) + 1}" if numbered else f"{slug}_1"
        used.add(slug)
        found.add(slug)
    return found


def _targets(text: str) -> list[str]:
    prose = _prose(text)
    links = [m.group(1) if m.group(1) is not None else m.group(2) for m in _INLINE_LINK.finditer(prose)]
    return [*links, *_REFERENCE.findall(prose)]


def broken_links(root: Path) -> list[str]:
    """Relative links of ``docs/`` pages whose file or anchor is not in ``docs/``."""
    docs = root / "docs"
    files = {path.relative_to(docs).as_posix() for path in docs.rglob("*") if path.is_file()}
    pages = sorted(name for name in files if name.endswith(".md"))
    texts = {name: (docs / name).read_text(encoding="utf-8") for name in pages}
    cache: dict[str, set[str]] = {}
    problems: list[str] = []
    for page in pages:
        for raw in _targets(texts[page]):
            parts = urlsplit(raw)
            if parts.scheme or parts.netloc or raw == "":
                continue  # a URL, a mailto: or a link to the same host: not a file of docs/
            if raw.startswith("/"):
                problems.append(
                    f"{page}: `{raw}` is an absolute path; link a page of docs/ relatively or use its GitHub URL"
                )
                continue
            path = unquote(parts.path)
            target = page if path == "" else posixpath.normpath(posixpath.join(posixpath.dirname(page), path))
            if target.startswith("../") or target == "..":
                problems.append(f"{page}: `{raw}` leaves docs/; point to its URL on GitHub or write it as plain text")
            elif target not in files:
                problems.append(f"{page}: `{raw}` points to {target}, which docs/ does not have (the case counts)")
            elif parts.fragment and target.endswith(".md"):
                if target not in cache:
                    cache[target] = anchors(texts[target])
                if unquote(parts.fragment) not in cache[target]:
                    problems.append(f"{page}: `{raw}` points to an anchor {target} does not have")
    return problems


def test_every_page_of_docs_is_in_the_nav_or_excluded_on_purpose() -> None:
    assert unlisted_pages(ROOT) == []


def test_every_relative_link_of_a_docs_page_reaches_a_file_and_an_anchor_of_docs() -> None:
    assert broken_links(ROOT) == []


def _site(tmp_path: Path, nav: str, pages: dict[str, str], extra: str = "") -> Path:
    (tmp_path / "docs").mkdir()
    (tmp_path / "mkdocs.yml").write_text(f"site_name: Test\n{extra}nav:\n{nav}", encoding="utf-8")
    for name, text in pages.items():
        (tmp_path / "docs" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "docs" / name).write_text(text, encoding="utf-8")
    return tmp_path


def test_a_page_the_nav_does_not_list_fails_and_a_page_excluded_on_purpose_passes(tmp_path: Path) -> None:
    root = _site(
        tmp_path,
        "  - Home: index.md\n  - Group:\n      - Deep: deep/page.md\n",
        {
            "index.md": "# Home\n",
            "deep/page.md": "# Deep\n",
            "orphan.md": "# Orphan\n",
            "drafts/x.md": "# X\n",
            "y.tmp.md": "",
        },
        extra="exclude_docs: |\n  drafts/\n  *.tmp.md\n",
    )
    assert unlisted_pages(root) == ["orphan.md: in neither nav nor exclude_docs"]


def test_a_nav_entry_without_its_page_fails(tmp_path: Path) -> None:
    root = _site(tmp_path, "  - Home: index.md\n  - Gone: gone.md\n", {"index.md": "# Home\n"})
    assert unlisted_pages(root) == ["gone.md: nav names a page docs/ does not have"]


def test_a_negated_exclude_docs_pattern_is_refused_so_the_check_cannot_pass_by_misreading_it(tmp_path: Path) -> None:
    root = _site(tmp_path, "  - Home: index.md\n", {"index.md": "# Home\n"}, extra="exclude_docs: |\n  !index.md\n")
    with pytest.raises(ValueError, match="negation"):
        unlisted_pages(root)


@pytest.mark.parametrize("pattern", ["[ab].md", "a\\\\b.md"])
def test_a_class_or_an_escape_in_an_exclude_docs_pattern_is_refused(tmp_path: Path, pattern: str) -> None:
    root = _site(tmp_path, "  - Home: index.md\n", {"index.md": "# Home\n"}, extra=f"exclude_docs: |\n  {pattern}\n")
    with pytest.raises(ValueError, match="character class or an escape"):
        unlisted_pages(root)


def test_links_that_leave_docs_or_miss_a_file_or_an_anchor_fail_and_good_ones_pass(tmp_path: Path) -> None:
    root = _site(
        tmp_path,
        "  - Home: index.md\n  - Other: other.md\n",
        {
            "index.md": (
                "# Home\n\n"
                "[ok](other.md#a-second-heading) [same page](#home) [url](https://example.com/x.md)\n"
                "[mail](mailto:a@b.c)\n"
                '[asset](img/pic.png) ![image](img/pic.png) [spaced](<other.md#a-second-heading> "title")\n'
                "[outside](../CLAUDE.md#checks) [source](../src/dotagent/x.py) [case](Other.md) [gone](gone.md)\n"
                "[anchor](other.md#nope) [own](#missing) [abs](/other.md)\n\n"
                "```\n[in a fence](../nowhere.md)\n```\n\nand `[in code](../nowhere.md)` is not a link\n\n"
                "[ref]: other.md#nope\n"
            ),
            "other.md": '# Other\n\n## A second heading\n\n<a id="explicit"></a>\n',
            "img/pic.png": "",
        },
    )
    assert broken_links(root) == [
        "index.md: `../CLAUDE.md#checks` leaves docs/; point to its URL on GitHub or write it as plain text",
        "index.md: `../src/dotagent/x.py` leaves docs/; point to its URL on GitHub or write it as plain text",
        "index.md: `Other.md` points to Other.md, which docs/ does not have (the case counts)",
        "index.md: `gone.md` points to gone.md, which docs/ does not have (the case counts)",
        "index.md: `other.md#nope` points to an anchor other.md does not have",
        "index.md: `#missing` points to an anchor index.md does not have",
        "index.md: `/other.md` is an absolute path; link a page of docs/ relatively or use its GitHub URL",
        "index.md: `other.md#nope` points to an anchor other.md does not have",
    ]


def test_a_heading_makes_the_anchor_python_markdown_makes() -> None:
    text = (
        "# Settings & vault: `dotx` (the 2nd) — Ünï\n\n## Same\n\n## Same\n\n## Same\n\n"
        "Setext title\n============\n\n### [A link](x.md) and **bold**\n\n"
        '```\n# not a heading\n```\n\n<a id="settings--vault"></a>\n'
    )
    assert anchors(text) == {
        "settings-vault-dotx-the-2nd-uni",
        "same",
        "same_1",
        "same_2",
        "setext-title",
        "a-link-and-bold",
        "settings--vault",
    }
