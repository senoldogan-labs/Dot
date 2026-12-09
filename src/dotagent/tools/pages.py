"""Showing the user a page of HTML in the conversation (``show_page``): a chart, a table, a diagram, a 3D view or a
mockup that the run writes, or a page it made in its workspace, by its path (item 598). The store keeps the page under
an id nobody can guess, the run's ``page_shown`` event names it, and the pages of the UI show it in a sandboxed frame
(``static/js/pageframe.js``)."""

import asyncio
from pathlib import Path
from typing import Annotated, Self

from pydantic import Field, StringConstraints, field_validator, model_validator

from dotagent.agent.pages import (
    LIBRARY_HOSTS,
    PAGE_EVENT,
    PAGE_MAX_CHARS,
    PAGE_TITLE_MAX_CHARS,
    THEME_VARIABLES,
    page_address,
)
from dotagent.core.errors import ToolInputError
from dotagent.core.held import read_regular
from dotagent.policy.paths import expand_path, within
from dotagent.policy.types import ActionInfo
from dotagent.store.models import ShownPage
from dotagent.tools.base import ALL_MODES, RegisteredTool, ToolArgs, ToolResult, make_path_tool, ok
from dotagent.tools.context import ToolContext
from dotagent.tools.files import read_action
from dotagent.tools.page_files import PageFiles, remote_media, with_its_files
from dotagent.tools.third_party import holds_third_party

SHOW_PAGE_TOOL: str = "show_page"
# The files of the workspace shown by their path (item 598): a page, and a drawing in SVG, which a page's body holds.
PAGE_SUFFIXES: frozenset[str] = frozenset({".html", ".htm", ".xhtml", ".svg"})
# The bytes a page file may hold before it is read: four for each character a page may have, UTF-8's most.
_PAGE_MAX_BYTES: int = PAGE_MAX_CHARS * 4

# What the tool says of a page; since item 521 it asks for one that lives: animated, with values on hover.
_DESCRIPTION: str = (
    "Show an interactive HTML page inline in the conversation (chart, table, diagram, 3D view, mockup, document): "
    "one page per question. It renders frameless: html, body and root get no "
    "background, border or side padding; inner boxes 16px padding and var(--radius); keep the top-right 72x40px "
    "free. Pass a full document, a body fragment or a workspace file path "
    f"({', '.join(sorted(PAGE_SUFFIXES))}) instead of html; relative workspace assets are inlined. No external "
    f"media, frames, embeds or script fetches except pinned libraries from {', '.join(LIBRARY_HOSTS)}. Size "
    "charts and 3D in px, not vh. Theme vars: "
    f"{', '.join(name for name, _ in THEME_VARIABLES if not name.startswith('--chart-'))}; charts: --chart-1..-8, "
    "--chart-seq-1..-5, --chart-div-neg/-mid/-pos, --chart-pos/-neg."
)


def too_long(name: str, chars: int) -> str:
    """What a page longer than :data:`PAGE_MAX_CHARS` is refused with: how long it is and how to make it shorter
    (item 1721). Every picture or video in it counts, written in by Dot (a file named by its path) or by the run."""
    return (
        f"{name} is {chars:,} characters, longer than a page may be ({PAGE_MAX_CHARS:,}). A picture or a video written "
        "in (as data: base64, or a workspace file named by its path, which is written in the same way) takes a third "
        "more than its file: make pictures smaller (fewer pixels, JPEG or WebP at a lower quality), show a video as a "
        "few frames or a short low-resolution clip, draw a chart or a table from its data rather than a picture of it, "
        "or show the parts as pages of their own."
    )


# Where a page given as html stands for the files it names: in the workspace, its relative paths resolving there.
_INLINE_PAGE: str = "shown-page.html"


class ShowPageArgs(ToolArgs):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=PAGE_TITLE_MAX_CHARS)] = (
        Field(description="A few words that name it.")
    )
    html: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=PAGE_MAX_CHARS)] | None = (
        Field(default=None)
    )
    path: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] | None = Field(
        default=None,
        description="Instead of html: a page file in the workspace.",
    )

    @field_validator("html", mode="before")
    @classmethod
    def fits(cls, value: object) -> object:
        """A page too long is refused with how to make it shorter, before the length constraint says only its limit."""
        if isinstance(value, str) and len(value.strip()) > PAGE_MAX_CHARS:
            raise ValueError(too_long("The page", len(value.strip())))
        return value

    @model_validator(mode="after")
    def one_page(self) -> Self:
        if (self.html is None) == (self.path is None):
            raise ValueError("give the page as html or by its path, one of the two")
        return self


def page_file(path: Path, workspace: Path) -> str:
    """The text of the page at the resolved ``path`` that a run shows by its path (item 598): a file of
    :data:`PAGE_SUFFIXES` in ``workspace`` once its links are followed, which no third party wrote (a crawl's page, an
    MCP answer: item 494), of :data:`PAGE_MAX_CHARS` at most. The page is drawn for the owner, sandboxed, and the run's
    browser may open it (item 601): it holds only what the run could read with read_file, so it can name no file outside
    its workspace, nor a page another wrote."""
    if not within(path, expand_path(str(workspace), workspace)):
        raise ToolInputError(
            f"{path} is not in the workspace: a page is shown by its path when you made it there; give another as html",
            {"path": str(path)},
        )
    if holds_third_party(path, workspace):
        raise ToolInputError(
            f"{path} holds what a crawl or an MCP service wrote, not a page you made: it is not shown",
            {"path": str(path)},
        )
    if path.suffix.lower() not in PAGE_SUFFIXES:
        raise ToolInputError(
            f"{path.name} is no page: a file of {', '.join(sorted(PAGE_SUFFIXES))} is shown by its path",
            {"path": str(path)},
        )
    # Read along the path it was judged by, with no link followed on the way (item 681): one a command put there since
    # leaves the page unread, not another file shown in the conversation.
    try:
        data: bytes = read_regular(path)
    except OSError as exc:
        raise ToolInputError(f"there is no page at {path}", {"path": str(path), "error": str(exc)}) from exc
    if len(data) > _PAGE_MAX_BYTES:
        raise ToolInputError(too_long(path.name, len(data)), {"path": str(path)})
    try:
        text: str = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ToolInputError(f"{path.name} is not text in UTF-8", {"path": str(path)}) from exc
    if len(text) > PAGE_MAX_CHARS:
        raise ToolInputError(too_long(path.name, len(text)), {"path": str(path)})
    if not text.strip():
        raise ToolInputError(f"{path.name} is empty", {"path": str(path)})
    return text


def whole_page_file(path: Path, workspace: Path, protected: tuple[Path, ...], dot_paths: tuple[Path, ...]) -> PageFiles:
    """The page at the resolved ``path`` (:func:`page_file`) with the files beside it that it names written in while
    they fit in one page (item 600), and the names of those written in and left out."""
    return with_its_files(page_file(path, workspace), path, workspace, protected, dot_paths)


def shown_words(page: ShownPage, address: str, files: PageFiles | None) -> str:
    """What show_page tells the run: the page is shown, at ``address`` on this Mac, which its browser may open to see
    it as the owner does (item 601), and the workspace's files written into it and those left out (items 600 and
    1007)."""
    words: str = (
        f"The page “{page.title}” is shown to the user in the conversation. It is at {address}, which your browser may "
        "open to see it as they do."
    )
    if files is None:
        return words
    if files.written:
        words += f" Written into it: {', '.join(dict.fromkeys(files.written))}."
    if files.left_out:
        words += (
            f" Not written in, so not loaded: {', '.join(dict.fromkeys(files.left_out))} (outside the workspace, "
            "protected, kept from a crawl or an MCP answer, or missing)."
        )
    if files.too_large:
        words += (
            f" Left out as the page would have been longer than {PAGE_MAX_CHARS:,} characters with them: "
            f"{', '.join(dict.fromkeys(files.too_large))} (make them smaller to show them: fewer pixels, JPEG or WebP, "
            "a video as a few frames or a short low-resolution clip)."
        )
    if files.framed:
        words += (
            " Not loaded, as a shown page loads no frame, object or embed (write what they hold into the page): "
            f"{', '.join(dict.fromkeys(files.framed))}."
        )
    if files.cut:
        words += f" {files.cut}"
    return words


def _show_page_tool() -> RegisteredTool:
    def classify(args: ShowPageArgs, ctx: ToolContext) -> ActionInfo:
        if args.path is not None:
            # A page shown by its path is a read of that file, which the rules on files judge as read_file's.
            shown: ActionInfo = read_action(
                SHOW_PAGE_TOOL,
                expand_path(args.path, ctx.workspace),
                ctx.workspace,
                ctx.runtime.protected,
                ctx.runtime.dot_paths,
                f"Show the page “{args.title}” from",
            )
            return shown
        return ActionInfo(
            tool=SHOW_PAGE_TOOL,
            kind="meta",
            risk="safe",
            summary=f"Show the page “{args.title}”",
            target="",
            flags=(),
        )

    async def run(args: ShowPageArgs, ctx: ToolContext, authorized: ActionInfo) -> ToolResult:
        files: PageFiles | None = None
        if args.path is not None:
            # The file that was judged (item 598's review): classified again as the call starts and refused if a link
            # moved since, then read where it was found, not by its path resolved once more.
            files = await asyncio.to_thread(
                whole_page_file, Path(authorized.target), ctx.workspace, ctx.runtime.protected, ctx.runtime.dot_paths
            )
            html: str = files.html
        elif args.html is not None:
            # A page given as html names the workspace's files as a page there would (item 1007): a picture Dot made
            # (`<img src="cv/shot.png">`) is written in as the files of a page by its path are, under the same rules,
            # since a shown page is sandboxed and loads nothing of this Mac; before, it stood empty.
            files = await asyncio.to_thread(
                with_its_files,
                args.html,
                ctx.workspace / _INLINE_PAGE,
                ctx.workspace,
                ctx.runtime.protected,
                ctx.runtime.dot_paths,
            )
            html = files.html
        else:
            raise ToolInputError("give the page as html or by its path", {})
        # A picture, a sound or a video named by a web address stands empty in a shown page (item 1721): refused, so
        # that the run writes it in rather than the owner seeing a broken picture or an empty player.
        remote: tuple[str, ...] = remote_media(html)
        if remote:
            raise ToolInputError(
                "The page was not shown: a shown page loads pictures, sound and video only written into it, so these "
                f"would stand empty: {', '.join(remote)}. Save each in the workspace and name it by its relative path "
                "(it is written in), write it in as a data: address, or leave it out; then show the page again.",
                {"remote": list(remote)},
            )
        page: ShownPage = await ctx.runtime.store.add_shown_page(ctx.run_id, args.title, html)
        # A page shown again under the title of an output the owner saved from this chat is that output's next
        # revision (item 2858); the owner can restore any earlier one.
        await ctx.runtime.store.revise_saved_output(page)
        await ctx.runtime.bus.emit(ctx.run_id, PAGE_EVENT, {"page_id": page.id, "title": page.title}, True)
        server = ctx.runtime.config.server
        return ok(shown_words(page, page_address(server.host, server.port, page.id), files))

    return make_path_tool(
        name=SHOW_PAGE_TOOL,
        description=_DESCRIPTION,
        args_model=ShowPageArgs,
        modes=ALL_MODES,
        # The pages of one step stand in the conversation in the order of the calls (item 1721): each is placed as its
        # call ends, so calls run at once would place them as they happen to end.
        parallel_safe=False,
        timeout_s=30.0,
        classify=classify,
        run=run,
    )


def build_page_tools() -> tuple[RegisteredTool, ...]:
    return (_show_page_tool(),)
