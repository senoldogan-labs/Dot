"""Documents as text for the model: HTML becomes headings, lists, tables and links; other formats are decoded."""

import codecs
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Literal
from urllib.parse import urljoin, urlsplit

from dotagent.core.errors import WebError
from dotagent.core.text import without_trailing_blanks
from dotagent.core.types import FrozenModel

type DocumentKind = Literal["html", "pdf", "text", "binary"]
type _PieceKind = Literal["text", "raw", "marker", "break"]
type _TokenKind = Literal["text", "raw", "marker", "break", "link_open", "link_close"]


class ReadablePage(FrozenModel):
    title: str
    description: str
    text: str


@dataclass(frozen=True)
class _Token:
    kind: _TokenKind
    value: str


@dataclass(frozen=True, slots=True)
class _RenderState:
    # The index of the last part that holds more than white space: a link has words when one stands after its own part,
    # which is asked once per link without joining what follows it (item 692).
    last_words: int = -1
    last: str = ""
    newlines: int = 0
    at_marker: bool = False


_HTML_TYPES: frozenset[str] = frozenset({"text/html", "application/xhtml+xml"})
_TEXT_TYPES: frozenset[str] = frozenset(
    {
        "application/json",
        "application/xml",
        "application/javascript",
        "application/x-javascript",
        "application/yaml",
        "application/x-yaml",
        "application/toml",
        "application/sql",
        "application/csv",
        "application/x-sh",
    }
)
_SNIFF_BYTES: int = 4096
_META_CHARSET: re.Pattern[bytes] = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([\w.:-]+)""", re.IGNORECASE)
_BOMS: tuple[tuple[bytes, str], ...] = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)

_SKIPPED_TAGS: frozenset[str] = frozenset(
    {
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "canvas",
        "iframe",
        "object",
        "embed",
        "select",
        "textarea",
        "button",
        "dialog",
        "nav",
        "footer",
        "aside",
        "audio",
        "video",
        "map",
    }
)
# ARIA landmarks and widgets that are page furniture, the counterpart of the skipped tags above.
_SKIPPED_ROLES: frozenset[str] = frozenset(
    {"navigation", "contentinfo", "complementary", "search", "dialog", "alertdialog", "menu", "menubar"}
)
_VOID_TAGS: frozenset[str] = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
)
_PARAGRAPH_TAGS: frozenset[str] = frozenset(
    {
        "p",
        "section",
        "article",
        "main",
        "blockquote",
        "table",
        "figure",
        "address",
        "details",
        "fieldset",
        "dl",
        "center",
    }
)
_LINE_TAGS: frozenset[str] = frozenset(
    {"div", "header", "hgroup", "summary", "figcaption", "dt", "dd", "caption", "thead", "tbody", "tfoot", "form"}
)
_HEADINGS: frozenset[str] = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_HEADING_ENDERS: frozenset[str] = _PARAGRAPH_TAGS | _HEADINGS | {"ul", "ol", "li", "tr", "pre", "hr"}
_BLOCK_TAGS: frozenset[str] = _HEADINGS | _PARAGRAPH_TAGS | _LINE_TAGS | {"br", "hr", "pre"}
_LIST_TAGS: frozenset[str] = frozenset({"ul", "ol", "li"})
_TABLE_TAGS: frozenset[str] = frozenset({"tr", "td", "th"})
_INLINE_TAGS: frozenset[str] = frozenset({"a", "img", "code"})
_METADATA_TAGS: frozenset[str] = frozenset({"title", "base", "meta"})
_CLOSE_DOUBLE_BREAKS: frozenset[str] = _PARAGRAPH_TAGS | _HEADINGS
_CLOSE_SINGLE_BREAKS: frozenset[str] = _LINE_TAGS | _LIST_TAGS | {"tr"}
_MAIN_TAGS: frozenset[str] = frozenset({"main", "article"})
_UNUSABLE_LINKS: tuple[str, ...] = ("#", "javascript:", "data:", "tel:", "sms:", "about:", "vbscript:")
_LINK_SCHEMES: frozenset[str] = frozenset({"http", "https", "mailto"})
_MAX_LINK_CHARS: int = 500
_MAX_ALT_CHARS: int = 120
_MIN_ALT_CHARS: int = 3
_MAX_DESCRIPTION_CHARS: int = 400
_MIN_MAIN_CHARS: int = 500
_MIN_MAIN_SHARE: float = 0.2
_SPACES: re.Pattern[str] = re.compile(r"\s+")
_BLANK_RUNS: re.Pattern[str] = re.compile(r"\n{3,}")
_HIDDEN_STYLE: re.Pattern[str] = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.IGNORECASE)
# Soft hyphens, zero-width spaces and joiners, direction marks and byte-order marks: invisible, and used by pages to
# decorate anchors or to hide text.
_INVISIBLE: re.Pattern[str] = re.compile("[\u00ad\u200b\u200e\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]")


def document_kind(media_type: str, head: bytes) -> DocumentKind:
    """How to read a document: by its declared type, or by its first bytes when the type says nothing useful."""
    if media_type in _HTML_TYPES:
        return "html"
    if media_type == "application/pdf":
        return "pdf"
    if media_type.startswith("text/") or media_type.endswith(("+json", "+xml")) or media_type in _TEXT_TYPES:
        return "text"
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.lstrip()[:15].lower().startswith((b"<!doctype html", b"<html")):
        return "html"
    return "text" if _looks_like_text(head) else "binary"


def _looks_like_text(head: bytes) -> bool:
    sample: bytes = head[:_SNIFF_BYTES]
    if b"\x00" in sample:
        return False
    try:
        codecs.getincrementaldecoder("utf-8")(errors="strict").decode(sample, final=False)
    except UnicodeDecodeError:
        return False
    return True


def decode_body(body: bytes, header_charset: str | None) -> str:
    """The document as text: the character set from the header, a byte-order mark or a ``<meta>`` tag, else UTF-8."""
    label: str = header_charset or _bom_charset(body) or _meta_charset(body) or "utf-8"
    try:
        return body.decode(label, errors="replace")
    except LookupError as exc:
        raise WebError("the document declares a character set that is not known", {"charset": label}) from exc
    except UnicodeError as exc:
        # A codec that takes no ``replace`` (``idna``): its error was no ``WebError``, so a page's own label ended the
        # whole crawl it was read in (the code review of 2026-11-19, item 1238).
        raise WebError("the document declares a character set that cannot read it", {"charset": label}) from exc


def _bom_charset(body: bytes) -> str | None:
    return next((label for mark, label in _BOMS if body.startswith(mark)), None)


def _meta_charset(body: bytes) -> str | None:
    found: re.Match[bytes] | None = _META_CHARSET.search(body[:_SNIFF_BYTES])
    return found.group(1).decode("ascii", errors="replace") if found is not None else None


def _is_hidden(attributes: dict[str, str]) -> bool:
    return (
        "hidden" in attributes
        or attributes.get("aria-hidden", "").lower() == "true"
        or _HIDDEN_STYLE.search(attributes.get("style", "")) is not None
    )


def _is_furniture(tag: str, attributes: dict[str, str]) -> bool:
    """Parts that are not the content: hidden ones, landmarks such as navigation and search, and the links of a
    language switcher (a link that names the language of its target with ``hreflang``)."""
    role: str = attributes.get("role", "").lower().partition(" ")[0]
    return _is_hidden(attributes) or role in _SKIPPED_ROLES or (tag == "a" and "hreflang" in attributes)


def _is_content(token: _Token) -> bool:
    return token.kind in ("text", "raw") and bool(token.value.strip())


def _usable_link(base: str, target: str) -> str:
    """The absolute address a link points to, or an empty string for anchors, scripts and unparsable targets."""
    cleaned: str = target.strip()
    if not cleaned or cleaned.lower().startswith(_UNUSABLE_LINKS):
        return ""
    try:
        absolute: str = urljoin(base, cleaned)
        scheme: str = urlsplit(absolute).scheme
    except ValueError:
        # A target that cannot be parsed has no destination; the text of the link stays.
        return ""
    return absolute if scheme in _LINK_SCHEMES and len(absolute) <= _MAX_LINK_CHARS else ""


def _tag_break(tag: str) -> int:
    """The line breaks a plain block or break tag asks for when it opens, or ``0`` for other tags."""
    if tag in _PARAGRAPH_TAGS or tag == "hr":
        return 2
    if tag in _LINE_TAGS or tag == "br":
        return 1
    return 0


def _close_break(tag: str) -> int:
    """The line breaks a closing block, heading, row or list tag asks for, or ``0`` for other tags."""
    if tag in _CLOSE_DOUBLE_BREAKS:
        return 2
    if tag in _CLOSE_SINGLE_BREAKS:
        return 1
    return 0


def _close_code(tag: str, pre_depth: int) -> tuple[int, _Token | None, int]:
    """Updated ``pre`` depth, closing token and trailing break count for ``</pre>`` or ``</code>``."""
    if tag == "pre" and pre_depth > 0:
        return pre_depth - 1, _Token("raw", "\n```"), 2
    if tag == "code" and pre_depth == 0:
        return 0, _Token("text", "`"), 0
    return pre_depth, None, 0


def _meta_description(attributes: dict[str, str]) -> str:
    """The page description carried by a ``<meta>`` tag, or an empty string when it carries none."""
    wanted: str = (attributes.get("name") or attributes.get("property") or "").lower()
    if wanted not in ("description", "og:description"):
        return ""
    return _SPACES.sub(" ", attributes.get("content", "")).strip()[:_MAX_DESCRIPTION_CHARS]


def _trailing_newlines(value: str, before: int) -> int:
    """The number of line breaks at the end of the output once ``value`` is appended to output that ended in
    ``before`` of them."""
    stripped: str = value.rstrip("\n")
    return before + len(value) if not stripped else len(value) - len(stripped)


def _closed_link(href: str, start: int, state: _RenderState, index: int) -> tuple[str | None, _RenderState]:
    """The closing Markdown tail for a link opened at ``start``, or ``None`` when no words stood inside it."""
    if state.last_words <= start:
        return None, state
    return f"]({href})", _RenderState(last_words=index, last=state.last, newlines=0, at_marker=state.at_marker)


def _render_break(value: str, state: _RenderState) -> tuple[str | None, _RenderState]:
    """The missing line breaks ``value`` asks for at this point, suppressed right after a list marker."""
    missing: int = int(value) - state.newlines
    if missing <= 0 or state.at_marker:
        return None, state
    newlines: int = state.newlines + missing
    return "\n" * missing, _RenderState(last_words=state.last_words, last="\n", newlines=newlines, at_marker=False)


def _render_marker(value: str, state: _RenderState, index: int) -> tuple[str, _RenderState]:
    """A list item marker and the state that keeps the item's first line on the marker's line."""
    last_words: int = index if value.strip() else state.last_words
    return value, _RenderState(last_words=last_words, last=" ", newlines=0, at_marker=True)


def _render_raw(value: str, state: _RenderState, index: int) -> tuple[str, _RenderState]:
    """Literal preformatted or structural text and the state after appending it."""
    last_words: int = index if value.strip() else state.last_words
    newlines: int = _trailing_newlines(value, state.newlines)
    last: str = value[-1:] or state.last
    return value, _RenderState(last_words=last_words, last=last, newlines=newlines, at_marker=False)


def _render_text(value: str, state: _RenderState, index: int) -> tuple[str | None, _RenderState]:
    """Normalised inline text with leading spaces dropped at the start or after whitespace."""
    trimmed: str = value.lstrip(" ") if state.last in ("", " ", "\n") else value
    if not trimmed:
        return None, state
    last_words: int = index if trimmed.strip() else state.last_words
    return trimmed, _RenderState(last_words=last_words, last=trimmed[-1], newlines=0, at_marker=False)


def _render_piece(kind: _PieceKind, value: str, state: _RenderState, index: int) -> tuple[str | None, _RenderState]:
    """The piece a non-link token appends at ``index`` and the state after it."""
    match kind:
        case "break":
            return _render_break(value, state)
        case "marker":
            return _render_marker(value, state, index)
        case "raw":
            return _render_raw(value, state, index)
        case "text":
            return _render_text(value, state, index)


def _render(tokens: Sequence[_Token]) -> str:
    """Text from tokens. A break asks for at least that many line breaks at this point rather than adding them, and
    the first line of a list item stays on the line of its marker."""
    parts: list[str] = []
    open_links: list[int] = []
    state: _RenderState = _RenderState()
    for token in tokens:
        if token.kind == "link_open":
            open_links.append(len(parts))
            parts.append("")
        elif token.kind == "link_close":
            if open_links:
                start: int = open_links.pop()
                tail, state = _closed_link(token.value, start, state, len(parts))
                if tail is not None:
                    parts[start] = "["
                    parts.append(tail)
        else:
            piece, state = _render_piece(token.kind, token.value, state, len(parts))
            if piece is not None:
                parts.append(piece)
    joined: str = "".join(parts)
    return _BLANK_RUNS.sub("\n\n", without_trailing_blanks(joined)).strip()


class _Reader(HTMLParser):
    """Collects the readable parts of an HTML page; the text inside ``<main>``/``<article>`` is kept apart so a page
    that has a main region can be reduced to it."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self._base: str = base_url
        self.everything: list[_Token] = []
        self.main_region: list[_Token] = []
        self.title_parts: list[str] = []
        self.description: str = ""
        self._main_stack: list[str] = []
        self._skip_stack: list[str] = []
        # How many of each tag are in the skipped stack, so that an end tag asks without scanning it (item 692).
        self._skipped: Counter[str] = Counter()
        self._link_stack: list[str] = []
        self._list_stack: list[int] = []
        self._pre_depth: int = 0
        self._in_heading: bool = False
        self._row_cells: int = 0
        self._in_title: bool = False
        self._title_done: bool = False
        # The marker of a list item and what follows it, held back until the item shows content: an item whose
        # parts were all left out (a language switcher, a row of icons) leaves no empty bullet behind.
        self._pending_item: list[tuple[_Token, bool]] | None = None

    def _store(self, token: _Token, in_main: bool) -> None:
        self.everything.append(token)
        if in_main:
            self.main_region.append(token)

    def _emit(self, token: _Token) -> None:
        in_main: bool = bool(self._main_stack)
        if self._pending_item is None:
            self._store(token, in_main)
            return
        self._pending_item.append((token, in_main))
        if _is_content(token):
            held: list[tuple[_Token, bool]] = self._pending_item
            self._pending_item = None
            for held_token, held_in_main in held:
                self._store(held_token, held_in_main)

    def _break(self, lines: int) -> None:
        """A line break in the output; inside a heading (anchor boxes and wrappers are blocks) it is a space."""
        self._emit(_Token("text", " ") if self._in_heading else _Token("break", str(lines)))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes: dict[str, str] = {name: value or "" for name, value in attrs}
        if self._skip_stack or tag in _SKIPPED_TAGS or _is_furniture(tag, attributes):
            if tag not in _VOID_TAGS:
                self._skip_stack.append(tag)
                self._skipped[tag] += 1
            return
        self._open(tag, attributes)
        if tag in _MAIN_TAGS or attributes.get("role") == "main":
            self._main_stack.append(tag)

    def _open(self, tag: str, attributes: dict[str, str]) -> None:
        if tag in _HEADING_ENDERS:
            self._in_heading = False
        if tag in _BLOCK_TAGS:
            self._open_block(tag)
        elif tag in _LIST_TAGS:
            self._open_list(tag)
        elif tag in _TABLE_TAGS:
            self._open_table(tag)
        elif tag in _INLINE_TAGS:
            self._open_inline(tag, attributes)
        elif tag in _METADATA_TAGS:
            self._open_metadata(tag, attributes)

    def _open_block(self, tag: str) -> None:
        if lines := _tag_break(tag):
            self._break(lines)
        elif tag in _HEADINGS:
            self._break(2)
            self._emit(_Token("raw", "#" * int(tag[1]) + " "))
            self._in_heading = True
        elif tag == "pre":
            self._break(2)
            self._emit(_Token("raw", "```\n"))
            self._pre_depth += 1

    def _open_list(self, tag: str) -> None:
        if tag == "li":
            self._open_item()
            return
        self._break(1)
        self._list_stack.append(-1 if tag == "ul" else 0)

    def _open_table(self, tag: str) -> None:
        if tag == "tr":
            self._break(1)
            self._row_cells = 0
            return
        if self._row_cells:
            self._emit(_Token("text", " | "))
        self._row_cells += 1

    def _open_inline(self, tag: str, attributes: dict[str, str]) -> None:
        if tag == "a":
            self._open_link(attributes.get("href", ""))
        elif tag == "img":
            self._image(attributes.get("alt", ""))
        elif not self._pre_depth:
            self._emit(_Token("text", "`"))

    def _open_metadata(self, tag: str, attributes: dict[str, str]) -> None:
        if tag == "title" and not self._title_done:
            self._in_title = True
        elif tag == "base" and attributes.get("href"):
            self._base = urljoin(self._base, attributes["href"])
        elif tag == "meta" and not self.description:
            self.description = _meta_description(attributes)

    def _open_item(self) -> None:
        self._pending_item = None  # the previous item had no content, so its marker is dropped
        self._break(1)
        indent: str = "  " * max(len(self._list_stack) - 1, 0)
        if self._list_stack and self._list_stack[-1] >= 0:
            self._list_stack[-1] += 1
            marker: str = f"{self._list_stack[-1]}. "
        else:
            marker = "- "
        self._pending_item = [(_Token("marker", indent + marker), bool(self._main_stack))]

    def _open_link(self, target: str) -> None:
        href: str = _usable_link(self._base, target)
        self._link_stack.append(href)
        if href:
            self._emit(_Token("link_open", ""))

    def _image(self, alt: str) -> None:
        description: str = _SPACES.sub(" ", alt).strip()
        if len(description) >= _MIN_ALT_CHARS:
            self._emit(_Token("text", f"[image: {description[:_MAX_ALT_CHARS]}]"))

    def handle_endtag(self, tag: str) -> None:
        if self._skip_stack:
            if self._skipped[tag] > 0:
                while (closed := self._skip_stack.pop()) != tag:
                    self._skipped[closed] -= 1
                self._skipped[tag] -= 1
            return
        self._close(tag)
        if self._main_stack and self._main_stack[-1] == tag:
            self._main_stack.pop()

    def _close(self, tag: str) -> None:
        if lines := _close_break(tag):
            self._close_structure(tag, lines)
        elif tag in ("pre", "code"):
            self._close_code_tag(tag)
        elif tag == "a":
            self._close_link()
        elif tag == "title" and self._in_title:
            self._in_title = False
            self._title_done = True

    def _close_structure(self, tag: str, lines: int) -> None:
        if tag in _LIST_TAGS:
            self._pending_item = None
            if tag in ("ul", "ol") and self._list_stack:
                self._list_stack.pop()
        elif tag in _HEADINGS:
            self._in_heading = False
        self._break(lines)

    def _close_code_tag(self, tag: str) -> None:
        self._pre_depth, token, lines = _close_code(tag, self._pre_depth)
        if token is not None:
            self._emit(token)
        if lines:
            self._break(lines)

    def _close_link(self) -> None:
        if self._link_stack and (href := self._link_stack.pop()):
            self._emit(_Token("link_close", href))

    def handle_data(self, data: str) -> None:
        visible: str = _INVISIBLE.sub("", data)
        if self._skip_stack or not visible:
            return
        if self._in_title:
            self.title_parts.append(visible)
        elif self._pre_depth:
            self._emit(_Token("raw", visible))
        else:
            self._emit(_Token("text", _SPACES.sub(" ", visible)))


def html_to_text(html: str, base_url: str) -> ReadablePage:
    """The readable content of an HTML page. Navigation, scripts, forms controls and hidden parts are left out, links
    keep their (absolute) addresses, and a page with a main region is reduced to it."""
    reader: _Reader = _Reader(base_url)
    reader.feed(html)
    reader.close()
    everything: str = _render(reader.everything)
    main: str = _render(reader.main_region)
    chosen: str = (
        main if len(main) >= _MIN_MAIN_CHARS and len(main) >= len(everything) * _MIN_MAIN_SHARE else everything
    )
    return ReadablePage(
        title=_SPACES.sub(" ", "".join(reader.title_parts)).strip(), description=reader.description, text=chosen
    )
