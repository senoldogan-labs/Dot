"""Pure helpers for Playwright AI snapshots: parsing, viewport pruning, compaction, diffing, search and fencing.

A snapshot line looks like ``- button "Save" [ref=e12] [cursor=pointer] [box=10,20,80,32]``. The box is in CSS pixels
relative to the viewport of the frame that owns the element, which is why content of an iframe is compared with the
iframe element's size and not with the page viewport.

The rendered view keeps what the model can act on or read and leaves out scaffolding: anonymous layout wrappers
(``generic``, ``table``, ``cell`` …), separator text such as ``|`` and link targets, which ``link_lines`` serves on
demand.

A collapsed native dropdown lists its options under the ``combobox`` line as lines without a ref and without a size,
which the viewport filter would drop. ``fold_options`` moves them onto the dropdown's own line, as
``options "Red" [selected], "Blue"``, so the model sees what it can choose and what is chosen.

What stands in front of the page (a dialog, or a cookie, privacy or newsletter box) is found by ``overlay_lines`` so the
view can show it first: it takes the clicks until it is answered or closed.
"""

import json
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from urllib.parse import urljoin

from dotagent.browser.types import Dropdown, DropdownOption
from dotagent.core.text import unclosing, without_trailing_blanks

_INDENT: re.Pattern[str] = re.compile(r"^( *)- ")
_BOX: re.Pattern[str] = re.compile(r" \[box=(-?[\d.]+),(-?[\d.]+),([\d.]+),([\d.]+)\]")
_REF: re.Pattern[str] = re.compile(r"\[ref=([^\]]+)\]")
_COSMETIC: re.Pattern[str] = re.compile(r" \[cursor=pointer\]")
_ATTRIBUTE: re.Pattern[str] = re.compile(r"\[([^\]]*)\]")
_QUOTED_KEY: re.Pattern[str] = re.compile(r"^(?P<lead>\s*- )'(?P<key>(?:[^']|'')*)'(?P<tail>:.*)?$")
_SHAPE: re.Pattern[str] = re.compile(
    r'^\s*- (?P<role>/?[\w-]+)(?: "(?P<name>(?:[^"\\]|\\.)*)")?(?P<attrs>(?: \[[^\]]*\])*)(?P<tail>:(?: '
    r"(?P<inline>.*))?)?$"
)
_NAMED: re.Pattern[str] = re.compile(r'^\s*- (?!generic\b)([A-Za-z][\w-]*) "((?:[^"\\]|\\.)*)"')
_BLANK_RUNS: re.Pattern[str] = re.compile(r"\n{3,}")
_INVISIBLE_CHARS: re.Pattern[str] = re.compile("[" + chr(0x200B) + chr(0x00AD) + "]")  # zero-width space, soft hyphen
_WORD: re.Pattern[str] = re.compile(r"\w{3,}")
_MAX_LINE_CHARS: int = 400
_MAX_LINK_CHARS: int = 300
_CONTEXT_HOPS: int = 6
_OPTIONS_VIEW_CHARS: int = 240  # leaves room on a dropdown's line, which is cut at _MAX_LINE_CHARS, for its name
_OPTION_JOIN: str = ", "

# Roles that only lay out other elements; without a name or text of their own they are not shown.
_TRANSPARENT_ROLES: frozenset[str] = frozenset({"generic", "table", "rowgroup", "cell", "group", "list"})
# Roles that group related elements (a table row, a list item); shown only when something inside them is shown.
_GROUPING_ROLES: frozenset[str] = frozenset({"row", "listitem"})
_SEPARATOR_CHARS: frozenset[str] = frozenset("|()[]{}<>/\\·•–—-,.:;*~»«›‹…&\"'")
_URL_ROLE: str = "/url"
_HIDDEN_SCHEMES: tuple[str, ...] = ("javascript:", "data:")
_DIALOG_ROLES: frozenset[str] = frozenset({"dialog", "alertdialog"})
# Landmarks that are not dialogs by role but still sit in front of the page when their name says what they ask for.
# Only consent banners: words like "subscribe" or "privacy" also name sidebars, footers and inline forms of the page.
_OVERLAY_LANDMARKS: frozenset[str] = frozenset({"region", "banner", "complementary", "contentinfo", "group", "form"})
_OVERLAY_NAME: re.Pattern[str] = re.compile(r"cookie|consent|gdpr|çerez", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Box:
    x: float
    y: float
    width: float
    height: float


# How far up from a field, and over how many lines, the buttons that Enter in it may press are looked for (item 682):
# a composer's Send sits beside its box, two or three levels up at most; a whole page is no field's surroundings.
_NEAR_LEVELS: int = 3
_NEAR_LINES: int = 80
_PRESSED_ROLES: frozenset[str] = frozenset({"button", "menuitem"})


@dataclass(frozen=True, slots=True)
class SnapshotLine:
    depth: int
    text: str  # the original line without its [box=...] and [cursor=...] suffixes
    ref: str | None
    box: Box | None
    role: str  # empty when the line has no recognisable shape
    name: str  # accessible name as written in the line, empty when there is none
    inline: str | None  # the text after the colon when a single text child is shown inline
    nests: bool  # children follow on deeper lines
    attrs: tuple[str, ...]  # the bracketed properties other than the box, such as ref=e12, selected or disabled


@dataclass(frozen=True, slots=True)
class ViewDiff:
    added: tuple[str, ...]
    removed_refs: tuple[str, ...]
    unchanged: int


def _plain_key(text: str) -> str:
    """The line with its YAML-quoted key written out: Playwright quotes a whole key when the name contains ``: ``."""
    quoted: re.Match[str] | None = _QUOTED_KEY.match(text)
    if quoted is None:
        return text
    return f"{quoted.group('lead')}{quoted.group('key').replace(chr(39) * 2, chr(39))}{quoted.group('tail') or ''}"


def _ref_of(text: str, shape: re.Match[str] | None) -> str | None:
    """The ref of a line: one of the properties after its name, as a page can write ``[ref=…]`` into a name to pass one
    control for another (the code review's Y9); in a line of no known shape, its last one."""
    if shape is not None:
        refs: list[str] = _REF.findall(shape.group("attrs"))
    else:
        refs = _REF.findall(text)
    return refs[-1] if refs else None


def _make_line(raw: str, depth: int) -> SnapshotLine:
    box_match: re.Match[str] | None = _BOX.search(raw)
    box: Box | None = None
    if box_match is not None:
        x, y, width, height = (float(group) for group in box_match.groups())
        box = Box(x=x, y=y, width=width, height=height)
    text: str = _COSMETIC.sub("", _BOX.sub("", raw))
    shape: re.Match[str] | None = _SHAPE.match(_plain_key(text))
    return SnapshotLine(
        depth=depth,
        text=text,
        ref=_ref_of(text, shape),
        box=box,
        role=shape.group("role") if shape is not None else "",
        name=(shape.group("name") or "") if shape is not None else "",
        inline=shape.group("inline") if shape is not None else None,
        nests=shape is not None and shape.group("tail") == ":",
        attrs=tuple(_ATTRIBUTE.findall(shape.group("attrs"))) if shape is not None else (),
    )


def fed_lines(text: str) -> list[str]:
    """The lines of ``text`` as a line feed ends them, and nothing else: ``str.splitlines`` also ends a line at U+0085,
    U+2028, U+2029 and some control characters, which a page can put in an element's name (item 1241)."""
    return text.removesuffix("\n").split("\n") if text else []


def parse_snapshot(snapshot: str) -> tuple[SnapshotLine, ...]:
    """Split a snapshot into lines with their depth, ref, box and shape; lines that are not list items are dropped.
    Playwright ends a line with a line feed and writes an element's name as it is, so a name may hold U+0085, U+2028 or
    another character ``str.splitlines`` also breaks at: a page that put one in a name forged a line of its own, with a
    control's ref, ahead of the control's real line (the code review of 2026-11-19, item 1241): only a line feed
    ends one here (:func:`fed_lines`)."""
    lines: list[SnapshotLine] = []
    for raw in fed_lines(snapshot):
        indent: re.Match[str] | None = _INDENT.match(raw)
        if indent is not None:
            lines.append(_make_line(raw, len(indent.group(1)) // 2))
    return tuple(lines)


def _parents(lines: Sequence[SnapshotLine]) -> list[int | None]:
    """Index of each line's parent (the nearest earlier line with a smaller depth), in one pass."""
    stack: list[int] = []
    parents: list[int | None] = []
    for index, line in enumerate(lines):
        while stack and lines[stack[-1]].depth >= line.depth:
            stack.pop()
        parents.append(stack[-1] if stack else None)
        stack.append(index)
    return parents


def parent_indexes(lines: Sequence[SnapshotLine]) -> tuple[int | None, ...]:
    """Index of each line's parent in ``lines``, ``None`` for a line at the top (item 2638: a site action's locator
    keeps the ancestors of the element it names)."""
    return tuple(_parents(lines))


def _frame_owners(lines: Sequence[SnapshotLine], parents: Sequence[int | None]) -> list[int | None]:
    """Index of the nearest ancestor that is an iframe element, whose viewport the line's box is relative to."""
    owners: list[int | None] = []
    for index in range(len(lines)):
        parent: int | None = parents[index]
        if parent is None:
            owners.append(None)
        elif lines[parent].role == "iframe":
            owners.append(parent)
        else:
            owners.append(owners[parent])
    return owners


def _intersects(box: Box, width: float, height: float, margin: float) -> bool:
    return box.x < width and box.x + box.width > 0 and box.y < height + margin and box.y + box.height > -margin


def viewport_filter(
    lines: Sequence[SnapshotLine], viewport_width: float, viewport_height: float, margin: float
) -> tuple[SnapshotLine, ...]:
    """Keep the lines whose box meets the viewport (plus ``margin``), their ancestors and their text/property lines."""
    parents: list[int | None] = _parents(lines)
    owners: list[int | None] = _frame_owners(lines, parents)
    visible: list[bool] = []
    for index, line in enumerate(lines):
        owner: int | None = owners[index]
        width: float = viewport_width
        height: float = viewport_height
        if owner is not None:
            owner_box: Box | None = lines[owner].box
            if owner_box is None or not visible[owner]:
                visible.append(False)
                continue
            width, height = owner_box.width, owner_box.height
        visible.append(line.box is not None and _intersects(line.box, width, height, margin))
    keep: list[bool] = list(visible)
    for index in range(len(lines) - 1, -1, -1):  # children come after their parents, so one reverse pass suffices
        parent: int | None = parents[index]
        if keep[index] and parent is not None:
            keep[parent] = True
    for index, line in enumerate(lines):
        owner_parent: int | None = parents[index]
        if line.box is None and owner_parent is not None and visible[owner_parent]:
            keep[index] = True
    return tuple(line for line, kept in zip(lines, keep, strict=True) if kept)


def _opens_overlay(line: SnapshotLine, viewport_width: float, viewport_height: float) -> bool:
    if line.box is None or not _intersects(line.box, viewport_width, viewport_height, 0.0):
        return False
    if line.role in _DIALOG_ROLES:
        return True
    return line.role in _OVERLAY_LANDMARKS and _OVERLAY_NAME.search(line.name) is not None


def overlay_lines(
    lines: Sequence[SnapshotLine], viewport_width: float, viewport_height: float
) -> tuple[tuple[SnapshotLine, ...], int]:
    """The dialogs and the cookie consent banners that are open in the viewport, each with everything inside it,
    in page order, and how many there are. A dialog inside another one counts once, as part of the outer one."""
    kept: list[SnapshotLine] = []
    count: int = 0
    inside_depth: int | None = None
    for line in lines:
        if inside_depth is not None and line.depth > inside_depth:
            kept.append(line)
            continue
        inside_depth = None
        if _opens_overlay(line, viewport_width, viewport_height):
            inside_depth = line.depth
            count += 1
            kept.append(line)
    return tuple(kept), count


@dataclass(frozen=True, slots=True)
class _Layout:
    shown: tuple[bool, ...]  # whether the line appears in the rendered view
    indent: tuple[int, ...]  # nesting level among the shown lines
    has_children: tuple[bool, ...]  # whether a shown line has shown children


def _is_separator_text(line: SnapshotLine) -> bool:
    content: str = (line.inline or "").strip()
    return all(char in _SEPARATOR_CHARS or char.isspace() for char in content)


def _hidden_by_itself(line: SnapshotLine) -> bool:
    """Lines that never reach the model: link targets, separator text and anonymous layout wrappers."""
    if line.role == _URL_ROLE:
        return True
    if line.role == "text":
        return _is_separator_text(line)
    if line.role in _TRANSPARENT_ROLES and line.inline is None:
        return not line.name or (line.role == "generic" and line.nests)
    return False


def _layout(lines: Sequence[SnapshotLine]) -> _Layout:
    parents: list[int | None] = _parents(lines)
    shown: list[bool] = [not _hidden_by_itself(line) for line in lines]
    has_content: list[bool] = [False] * len(lines)
    for index in range(len(lines) - 1, -1, -1):  # children before parents
        line: SnapshotLine = lines[index]
        if shown[index] and line.role in _GROUPING_ROLES and not line.name and line.inline is None:
            shown[index] = has_content[index]
        parent: int | None = parents[index]
        if parent is not None and (shown[index] or has_content[index]):
            has_content[parent] = True
    nearest_shown: list[int | None] = []
    indent: list[int] = []
    for index in range(len(lines)):
        parent = parents[index]
        ancestor: int | None = None if parent is None else (parent if shown[parent] else nearest_shown[parent])
        nearest_shown.append(ancestor)
        indent.append(0 if ancestor is None else indent[ancestor] + 1)
    has_children: list[bool] = [False] * len(lines)
    for index in range(len(lines)):
        ancestor = nearest_shown[index]
        if shown[index] and ancestor is not None:
            has_children[ancestor] = True
    return _Layout(shown=tuple(shown), indent=tuple(indent), has_children=tuple(has_children))


def _clip(text: str) -> str:
    return text if len(text) <= _MAX_LINE_CHARS else f"{text[: _MAX_LINE_CHARS - 1]}…"


def _without_open_colon(line: SnapshotLine, opens_block: bool) -> str:
    text: str = line.text.strip()
    return text[:-1] if line.nests and not opens_block and text.endswith(":") else text


def render_lines(lines: Sequence[SnapshotLine]) -> str:
    """Render lines for the model: scaffolding disappears and the remaining elements move up to fill the gap."""
    layout: _Layout = _layout(lines)
    rendered: list[str] = []
    for index, line in enumerate(lines):
        if layout.shown[index]:
            text: str = _without_open_colon(line, layout.has_children[index])
            rendered.append("  " * layout.indent[index] + _clip(text))
    return "\n".join(rendered)


def count_refs(lines: Sequence[SnapshotLine]) -> int:
    layout: _Layout = _layout(lines)
    return sum(1 for index, line in enumerate(lines) if line.ref is not None and layout.shown[index])


def diff_views(previous: str, current: str) -> ViewDiff:
    """Line-level multiset diff of two rendered views. Refs stay stable while an element's role and name do not."""
    before: Counter[str] = Counter(line.strip() for line in fed_lines(previous))
    budget: Counter[str] = Counter(before)
    added: list[str] = []
    current_lines: list[str] = fed_lines(current)
    for line in current_lines:
        key: str = line.strip()
        if budget[key] > 0:
            budget[key] -= 1
        else:
            added.append(line)
    after: Counter[str] = Counter(line.strip() for line in current_lines)
    present: set[str] = {ref for line in after for ref in _refs_in(line)}
    gone: set[str] = {ref for line in (before - after) for ref in _refs_in(line)} - present
    return ViewDiff(added=tuple(added), removed_refs=tuple(sorted(gone)), unchanged=len(current_lines) - len(added))


def _refs_in(line: str) -> list[str]:
    ref: str | None = _ref_of(line, _SHAPE.match(_plain_key(line.strip())))
    return [] if ref is None else [ref]


def render_diff(diff: ViewDiff) -> str:
    """The delta as the model reads it: a header with the counts (one plain line when nothing changed, so an act on a
    page that stayed the same costs the model one line, not the page again) and the new or changed lines."""
    header: str = (
        f"# no change since the last observation ({diff.unchanged} lines unchanged); the refs still hold"
        if not diff.added and not diff.removed_refs
        else f"# changed since the last observation: {len(diff.added)} new/changed lines, {diff.unchanged} unchanged"
    )
    if diff.removed_refs:
        header += f"; removed refs: {', '.join(diff.removed_refs[:20])}"
    return "\n".join((header, *diff.added))


def prefer_diff(diff: ViewDiff, current: str) -> bool:
    """A diff is only worth showing when it is clearly smaller than the whole view."""
    added_chars: int = sum(len(line) for line in diff.added)
    return diff.unchanged > 0 and added_chars * 2 < len(current) and len(diff.added) <= 60


def fit_to_budget(text: str, max_chars: int) -> tuple[str, int]:
    """Cut ``text`` at a line boundary so it fits ``max_chars``; returns the text and how many lines were dropped."""
    if len(text) <= max_chars:
        return text, 0
    lines: list[str] = fed_lines(text)
    used: int = 0
    kept: list[str] = []
    for line in lines:
        if used + len(line) + 1 > max_chars:
            break
        kept.append(line)
        used += len(line) + 1
    return "\n".join(kept), len(lines) - len(kept)


def _context_label(lines: Sequence[SnapshotLine], parents: Sequence[int | None], index: int) -> str | None:
    """The role and name of the nearest named ancestor, so identical buttons can be told apart."""
    ancestor: int | None = parents[index]
    for _ in range(_CONTEXT_HOPS):
        if ancestor is None:
            return None
        named: re.Match[str] | None = _NAMED.match(lines[ancestor].text)
        if named is not None:
            return f'{named.group(1)} "{named.group(2)[:60]}"'
        ancestor = parents[ancestor]
    return None


def find_lines(lines: Sequence[SnapshotLine], needle: str, limit: int) -> tuple[str, ...]:
    """Shown lines with a ref that contain ``needle`` (any case), each followed by the context it sits in."""
    lowered: str = needle.lower()
    parents: list[int | None] = _parents(lines)
    layout: _Layout = _layout(lines)
    hits: list[str] = []
    for index, line in enumerate(lines):
        if line.ref is None or not layout.shown[index] or lowered not in line.text.lower():
            continue
        label: str | None = _context_label(lines, parents, index)
        suffix: str = f"   (in {label})" if label is not None else ""
        hits.append(_clip(_without_open_colon(line, False)) + suffix)
        if len(hits) >= limit:
            break
    return tuple(hits)


def _link_targets(lines: Sequence[SnapshotLine]) -> dict[int, str | None]:
    """The ``/url`` property of each link, by the link's index: the first of its direct children that has one, found in
    one pass over the lines (item 692)."""
    parents: list[int | None] = _parents(lines)
    targets: dict[int, str | None] = {}
    for index, line in enumerate(lines):
        parent: int | None = parents[index]
        if parent is None or line.role != _URL_ROLE or line.depth != lines[parent].depth + 1 or parent in targets:
            continue
        if lines[parent].role == "link":
            targets[parent] = line.inline
    return targets


def link_lines(lines: Sequence[SnapshotLine], base_url: str, needle: str, limit: int) -> tuple[str, ...]:
    """Links of the whole page as ``ref  text -> absolute URL``; ``needle`` filters on text and URL (any case)."""
    lowered: str = needle.lower()
    hits: list[str] = []
    targets: dict[int, str | None] = _link_targets(lines)
    for index, line in enumerate(lines):
        if line.role != "link" or line.ref is None:
            continue
        href: str | None = targets.get(index)
        if href is None or href.lower().startswith(_HIDDEN_SCHEMES):
            continue
        target: str = urljoin(base_url, href)
        shown_target: str = target if len(target) <= _MAX_LINK_CHARS else f"{target[: _MAX_LINK_CHARS - 1]}…"
        label: str = " ".join(line.name.split()) or "(no text)"
        if lowered in f"{label} {target}".lower():
            hits.append(f"{line.ref}  {label} -> {shown_target}")
            if len(hits) >= limit:
                break
    return tuple(hits)


_FRAME_OF_REF: re.Pattern[str] = re.compile(r"^(f\d+)?e")


def redrawn_ref(shown: Sequence[SnapshotLine], now: Sequence[SnapshotLine], ref: str) -> str | None:
    """The ref the control ``ref`` of the view ``shown`` has in the snapshot ``now``, once the page drew it anew
    (item 1199): ``ref`` itself while ``now`` holds it, else the ref of the one line of ``now`` of the same role and the
    same name, in the same frame. ``None`` when ``shown`` has no such line or it has no name, and when ``now`` has no
    alike line or several, which cannot be told apart."""
    before: SnapshotLine | None = next((line for line in shown if line.ref == ref), None)
    if before is None or not before.role or not before.name:
        return None
    if any(line.ref == ref for line in now):
        return ref
    frame: re.Match[str] | None = _FRAME_OF_REF.match(ref)
    alike: list[str] = [
        line.ref
        for line in now
        if line.ref is not None
        and line.role == before.role
        and line.name == before.name
        and (match := _FRAME_OF_REF.match(line.ref)) is not None
        and frame is not None
        and match.group(1) == frame.group(1)
    ]
    return alike[0] if len(alike) == 1 else None


def frame_origins(lines: Sequence[SnapshotLine]) -> tuple[tuple[float, float] | None, ...]:
    """Where each line's box is measured from, in the page's viewport: ``(0, 0)`` for the page itself, and where an
    iframe stands for a line inside it. ``None`` when an iframe holding the line has no box."""
    return tuple(_page_origins(lines))


def _page_origins(lines: Sequence[SnapshotLine]) -> list[tuple[float, float] | None]:
    """Where each line's frame starts in the page's viewport: (0, 0) for the top frame, an iframe's own place plus its
    frame's start for the lines inside it; ``None`` when an iframe holding the line has no box."""
    parents: list[int | None] = _parents(lines)
    owners: list[int | None] = _frame_owners(lines, parents)
    origins: list[tuple[float, float] | None] = []
    for index in range(len(lines)):
        owner: int | None = owners[index]
        if owner is None:
            origins.append((0.0, 0.0))
            continue
        outer: tuple[float, float] | None = origins[owner]
        owner_box: Box | None = lines[owner].box
        origins.append(None if outer is None or owner_box is None else (outer[0] + owner_box.x, outer[1] + owner_box.y))
    return origins


# The roles a click on a part of them presses (a button's icon, a link's text): a pixel is judged by the nearest of them
# above the element under it (item 1252).
_PRESSED_BY_PARTS: frozenset[str] = frozenset(
    {
        "button",
        "link",
        "menuitem",
        "menuitemcheckbox",
        "menuitemradio",
        "checkbox",
        "radio",
        "switch",
        "tab",
        "option",
        "combobox",
        "textbox",
        "searchbox",
        "slider",
    }
)


def _holding_point(lines: Sequence[SnapshotLine], x: float, y: float) -> list[int]:
    """Indices of the lines with a ref whose non-empty box holds the viewport pixel (``x``, ``y``)."""
    holding: list[int] = []
    for index, (line, origin) in enumerate(zip(lines, _page_origins(lines), strict=True)):
        box: Box | None = line.box
        if line.ref is None or box is None or origin is None or box.width <= 0 or box.height <= 0:
            continue
        left: float = origin[0] + box.x
        top: float = origin[1] + box.y
        if left <= x < left + box.width and top <= y < top + box.height:
            holding.append(index)
    return holding


def _ancestors_of(indexes: Sequence[int], parents: Sequence[int | None]) -> set[int]:
    """Indices of every strict ancestor of the lines at ``indexes``."""
    above: set[int] = set()
    for index in indexes:
        parent: int | None = parents[index]
        while parent is not None:
            above.add(parent)
            parent = parents[parent]
    return above


def _pressed_control(lines: Sequence[SnapshotLine], parents: Sequence[int | None], index: int) -> int:
    """Index of the nearest pressable control with a ref at or above ``index``, or ``index`` itself."""
    parent: int | None = index
    while parent is not None:
        if lines[parent].role in _PRESSED_BY_PARTS and lines[parent].ref is not None:
            return parent
        parent = parents[parent]
    return index


def refs_at_point(lines: Sequence[SnapshotLine], x: float, y: float) -> tuple[str, ...]:
    """The refs of the elements a click at the viewport pixel (``x``, ``y``) may land on, as the snapshot drew the page
    (the code review of 2026-11-19, B2-01; a click at a pixel is judged by them, as a click on a ref is): of the boxes
    holding the point, in an iframe too (its boxes count from where the frame stands), each that holds no other of
    them, put in the place of the nearest control above it (a button's icon presses the button), the smallest first.
    The snapshot does not say which of two boxes that overlap is on top, so both are named. Empty when no box holds the
    point (a canvas)."""
    parents: list[int | None] = _parents(lines)
    holding: list[int] = _holding_point(lines, x, y)
    above: set[int] = _ancestors_of(holding, parents)
    found: dict[str, float] = {}
    for index in holding:
        if index in above:
            continue
        chosen: SnapshotLine = lines[_pressed_control(lines, parents, index)]
        if chosen.ref is not None and chosen.box is not None and chosen.ref not in found:
            found[chosen.ref] = chosen.box.width * chosen.box.height
    return tuple(sorted(found, key=lambda ref: found[ref]))


def bare_frame_at(lines: Sequence[SnapshotLine], x: float, y: float) -> bool:
    """Whether the viewport pixel (``x``, ``y``) stands in a frame the snapshot shows nothing of there (item 4284), also
    one inside a button, whose name :func:`refs_at_point` gives for it."""
    holding: list[int] = _holding_point(lines, x, y)
    above: set[int] = _ancestors_of(holding, _parents(lines))
    return any(lines[index].role == "iframe" for index in holding if index not in above)


def line_for_ref(lines: Sequence[SnapshotLine], ref: str) -> str | None:
    for line in lines:
        if line.ref == ref:
            return line.text.strip()
    return None


@dataclass(frozen=True, slots=True)
class OptionEntry:
    """One option as the view shows it: the name already quoted, as the snapshot quotes the names of elements."""

    name: str
    selected: bool
    disabled: bool


def _label_of(text: str) -> str:
    """A label as Playwright compares labels: without zero-width and soft-hyphen characters, whitespace collapsed."""
    return " ".join(_INVISIBLE_CHARS.sub("", text).split())


def has_option(dropdown: Dropdown, wanted: str) -> bool:
    """Whether choosing ``wanted`` finds an option: Playwright takes a value as it is and a label ignoring
    whitespace."""
    target: str = _label_of(wanted)
    return any(wanted == option.value or target == _label_of(option.label) for option in dropdown.options)


def entries_of(options: Sequence[DropdownOption]) -> tuple[OptionEntry, ...]:
    """The options read off a page as entries; a label that is empty is shown by its value."""
    return tuple(
        OptionEntry(
            name=json.dumps(_label_of(option.label) or option.value, ensure_ascii=False),
            selected=option.selected,
            disabled=option.disabled,
        )
        for option in options
    )


def _entry_text(entry: OptionEntry) -> str:
    return entry.name + (" [selected]" if entry.selected else "") + (" [disabled]" if entry.disabled else "")


def render_options(entries: Sequence[OptionEntry], budget: int) -> str:
    """The options in the order given, as many as fit ``budget``; the rest is counted. A choice that does not fit is
    named after the count, so the current value is never hidden."""
    if not entries:
        return "no options"
    shown: list[str] = []
    used: int = 0
    for entry in entries:
        text: str = _entry_text(entry)
        if shown and used + len(text) > budget:
            break
        shown.append(text)
        used += len(text) + len(_OPTION_JOIN)
    listed: str = "options " + _OPTION_JOIN.join(shown)
    hidden: Sequence[OptionEntry] = entries[len(shown) :]
    if not hidden:
        return listed
    chosen: str = _OPTION_JOIN.join(entry.name for entry in hidden if entry.selected)
    return f"{listed}{_OPTION_JOIN}… and {len(hidden)} more" + (f" (selected: {chosen})" if chosen else "")


def closest_first(options: Sequence[DropdownOption], wanted: str) -> tuple[DropdownOption, ...]:
    """The options with those that share the most words with ``wanted`` in front; ties keep the page order."""
    words: list[str] = _WORD.findall(_label_of(wanted).casefold())

    def shared(option: DropdownOption) -> int:
        text: str = f"{_label_of(option.label)} {option.value}".casefold()
        return sum(1 for word in words if word in text)

    return tuple(sorted(options, key=lambda option: -shared(option)))


def _is_hidden_option(line: SnapshotLine) -> bool:
    return line.role == "option" and line.ref is None and not line.nests


def _option_entry(line: SnapshotLine) -> OptionEntry:
    return OptionEntry(name=f'"{line.name}"', selected="selected" in line.attrs, disabled="disabled" in line.attrs)


# What a view the model reads shows of the value of a field the page marks secret (item 467).
HIDDEN_VALUE: str = "[hidden]"
# The roles of the lines that show what a field holds.
_FIELD_ROLES: frozenset[str] = frozenset({"textbox", "searchbox", "spinbutton", "combobox"})
_VALUE_ROLE: str = "text"


def _is_chosen_option(line: SnapshotLine) -> bool:
    """Whether ``line`` is the chosen option of a collapsed dropdown, which lists its options without refs."""
    return line.role == "option" and line.ref is None and "selected" in line.attrs


def filled_fields(lines: Sequence[SnapshotLine]) -> tuple[SnapshotLine, ...]:
    """The lines of fields that show a value: a text box, search box, spin button or combo box with a ref, whose value
    is on its own line or, as a field with a placeholder shows it, on a ``text`` line right under it, or, as a
    collapsed dropdown shows it, as the option marked selected (item 554). An empty field shows nothing, and stays as
    it is."""
    parents: list[int | None] = _parents(lines)
    holding: set[int] = {
        parent
        for index, parent in enumerate(parents)
        if parent is not None and (lines[index].role == _VALUE_ROLE or _is_chosen_option(lines[index]))
    }
    return tuple(
        line
        for index, line in enumerate(lines)
        if line.role in _FIELD_ROLES and line.ref is not None and (bool(line.inline) or index in holding)
    )


def _without_value(line: SnapshotLine) -> SnapshotLine:
    if _is_chosen_option(line):
        return replace(
            line,
            text=line.text.removesuffix(" [selected]"),
            attrs=tuple(attr for attr in line.attrs if attr != "selected"),
        )
    if not line.inline:
        return line
    return replace(line, text=line.text.removesuffix(line.inline) + HIDDEN_VALUE, inline=HIDDEN_VALUE)


def hide_values(lines: Sequence[SnapshotLine], refs: frozenset[str]) -> tuple[SnapshotLine, ...]:
    """``lines`` with the value of each field whose ref is in ``refs`` shown as :data:`HIDDEN_VALUE`, on the field's
    own line and on the ``text`` lines right under it, and a dropdown's choice shown as none of its options being
    selected; its name, its ref and its placeholder stay, so the field can still be found and filled. Done before a
    view is drawn, searched or compared, so none of them sees the value."""
    parents: list[int | None] = _parents(lines)
    hidden: set[int] = {index for index, line in enumerate(lines) if line.ref is not None and line.ref in refs}
    return tuple(
        _without_value(line)
        if index in hidden or ((line.role == _VALUE_ROLE or _is_chosen_option(line)) and parents[index] in hidden)
        else line
        for index, line in enumerate(lines)
    )


def fold_options(lines: Sequence[SnapshotLine]) -> tuple[SnapshotLine, ...]:
    """Write the options of each collapsed native dropdown on its own line and drop the option lines.

    A ``<select>`` that is not open lists its options under the ``combobox`` line without a ref and without a size, so
    the viewport filter would lose them. Elements that list options with refs (list boxes, custom widgets) are left as
    they are, because those options can be acted on.
    """
    parents: list[int | None] = _parents(lines)
    options_of: dict[int, list[int]] = {}
    for index, parent in enumerate(parents):
        if parent is not None:
            options_of.setdefault(parent, []).append(index)
    folded: dict[int, SnapshotLine] = {}
    dropped: set[int] = set()
    for index, line in enumerate(lines):
        children: list[int] = options_of.get(index, [])
        if line.role != "combobox" or not line.nests or not children:
            continue
        if not all(_is_hidden_option(lines[child]) for child in children):
            continue
        listed: str = render_options([_option_entry(lines[child]) for child in children], _OPTIONS_VIEW_CHARS)
        folded[index] = replace(line, text=f"{line.text.rstrip()} {listed}", inline=listed, nests=False)
        dropped.update(children)
    return tuple(folded.get(index, line) for index, line in enumerate(lines) if index not in dropped)


def fence_untrusted(url: str, body: str, nonce: str) -> str:
    """Wrap page-derived text so the prompt can state that everything inside is data and only ``nonce`` closes it."""
    safe: str = unclosing(body, "web_content")
    quoted: str = '"' + url.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return f'<web_content nonce="{nonce}" url={quoted}>\n{safe}\n</web_content nonce="{nonce}">'


def squeeze_text(text: str) -> str:
    """Page text without trailing blanks and with at most one empty line in a row."""
    return _BLANK_RUNS.sub("\n\n", without_trailing_blanks(text.replace("\r\n", "\n"))).strip()


def controls_near(lines: Sequence[SnapshotLine], ref: str) -> tuple[str, ...]:
    """The lines of the buttons that Enter in the field ``ref`` may press (item 682): those of the form the field is in,
    however deep the field sits in it, when the snapshot shows the form; else those under each of its ancestors up to
    :data:`_NEAR_LEVELS` levels, while an ancestor holds at most :data:`_NEAR_LINES` lines, where a page puts the button
    that sends what the field holds (a composer's Send beside its box). Empty when the field is not in the view or no
    button is near it."""
    index: int | None = next((number for number, line in enumerate(lines) if line.ref == ref), None)
    if index is None:
        return ()
    parents: list[int | None] = _parents(lines)
    ancestors: list[int] = []
    ancestor: int | None = parents[index]
    while ancestor is not None:
        ancestors.append(ancestor)
        ancestor = parents[ancestor]
    form: int | None = next((number for number in ancestors if lines[number].role == "form"), None)
    if form is not None:
        return _buttons(_subtree(lines, form))
    found: dict[str, None] = {}
    for number in ancestors[:_NEAR_LEVELS]:
        block: list[SnapshotLine] = _subtree(lines, number)
        if len(block) > _NEAR_LINES:
            break
        found.update(dict.fromkeys(_buttons(block)))
    return tuple(found)


def shown_under(lines: Sequence[SnapshotLine], ref: str) -> str:
    """Every name and text the view shows on the element ``ref`` and within it, as one text (item 4218); empty when the
    view holds no such element."""
    index: int | None = next((number for number, line in enumerate(lines) if line.ref == ref), None)
    if index is None:
        return ""
    return " ".join(word for line in _subtree(lines, index) for word in (line.name, line.inline) if word)


def _buttons(block: Sequence[SnapshotLine]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(line.text.strip() for line in block if line.role in _PRESSED_ROLES))


def _subtree(lines: Sequence[SnapshotLine], index: int) -> list[SnapshotLine]:
    """The line ``index`` and the lines under it."""
    depth: int = lines[index].depth
    block: list[SnapshotLine] = [lines[index]]
    for line in lines[index + 1 :]:
        if line.depth <= depth:
            break
        block.append(line)
    return block
