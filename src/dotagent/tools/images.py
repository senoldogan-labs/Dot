"""``generate_image`` (item 1969): a picture the run makes and saves as a PNG in its workspace, shown in the chat.

Three ways, and no key of its own:

- **Drawn**: the run writes an SVG or a static HTML page and Dot's own browser draws it at the size asked
  (:meth:`dotagent.browser.session.BrowserSession.render_image`). It works for every model and needs nothing: logos,
  diagrams, social cards, covers, simple illustrations, charts.
- **Photo**: a picture model's, only through the key the owner already has: Gemini's picture model on
  ``GOOGLE_API_KEY`` (:meth:`dotagent.llm.google.GoogleProvider.generate_image`). With no key the tool says so and names
  the drawn way; it never draws instead by itself, and never asks for another key.
- **Edit** (item 2911): the photo path with ``image``, a picture the owner attached to a message. The same Gemini model
  and key are sent that picture with the words of ``photo`` as the change asked of it, and the answer is saved and shown
  like a photo. The image must be recorded in this chat or a parent run's chat. The stored file is
  read without following links. The chat record checks its name, size and digest before sending.

The page of a drawn picture is the run's own writing: its scripts are barred by a content security policy put first in
the page, and the browser refuses every request it makes, so a page loads what it holds inline only (``data:``
addresses for pictures and fonts). An SVG is drawn as a picture (``<img>``), which loads nothing and runs nothing.
"""

import asyncio
import base64
import hashlib
import os
import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Self

from pydantic import Field, StringConstraints, ValidationError, model_validator

from dotagent.core.errors import (
    MissingSecretError,
    ProviderAccessError,
    ProviderAuthError,
    ProviderQuotaError,
    ToolExecutionError,
    ToolInputError,
)
from dotagent.core.held import open_regular, workspace_folder
from dotagent.core.images import EncodedImage, encode_image, png_of, png_size
from dotagent.core.types import JsonObject
from dotagent.llm.calls import CallOrigin
from dotagent.llm.google_image import ASPECT_RATIO_PATTERN, GeneratedImage, ImageRequest, SourceImage
from dotagent.llm.types import ImageData
from dotagent.policy.paths import expand_path
from dotagent.policy.types import ActionInfo
from dotagent.tools.base import (
    ACTING_MODES,
    PreparedCall,
    RegisteredTool,
    ToolArgs,
    ToolResult,
    fail,
    make_path_tool,
    ok_with_images,
)
from dotagent.tools.context import ToolContext
from dotagent.tools.files import atomic_write_bytes, journal_for, write_action
from dotagent.tools.write_turn import in_write_turn
from dotagent.undo.journal import JournalTarget

if TYPE_CHECKING:
    from dotagent.agent.attachments import AttachedFile, StoredAttachment

GENERATE_IMAGE_TOOL: str = "generate_image"
# The most a drawn picture is on a side, and the most characters of the drawing the run writes.
MAX_SIDE: int = 4096
MIN_SIDE: int = 64
DRAWING_MAX_CHARS: int = 400_000
PHOTO_PROMPT_MAX_CHARS: int = 4_000
# What the model that made the picture is shown of it: the longest side and the JPEG quality, so that a 4096-pixel card
# does not fill its window; the owner and the file keep the picture whole.
_MODEL_VIEW_EDGE: int = 1024
_MODEL_VIEW_QUALITY: int = 80
# An edit sends the attached picture as it is when it is a kind Gemini reads and no larger than this (a request holds
# the picture as base64, a third larger, and Google takes about 20 MB of one); else it is redrawn as a JPEG of at most
# ``_EDIT_EDGE`` pixels a side.
_EDIT_MAX_BYTES: int = 7 * 1024 * 1024
_EDIT_EDGE: int = 2048
_EDIT_QUALITY: int = 90
_EDIT_TYPES: frozenset[str] = frozenset({"image/png", "image/jpeg", "image/webp"})
_ATTACHMENT_ID: re.Pattern[str] = re.compile(r"att_[0-9a-z]+_[0-9a-f]+")
# A page may load nothing but what it holds: no script, no network, pictures and fonts only as data: addresses.
_POLICY: str = (
    "default-src 'none'; script-src 'none'; img-src data:; font-src data:; style-src 'unsafe-inline'; "
    "media-src 'none'; connect-src 'none'; object-src 'none'; frame-src 'none'; form-action 'none'"
)

_DESCRIPTION: str = (
    "Save and show a PNG. Give one of svg (viewBox), html (static, inline), or photo "
    "(requires a billed GOOGLE_API_KEY). Draw by default."
)


class GenerateImageArgs(ToolArgs):
    path: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(
        description="Where to save it: a .png path."
    )
    svg: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=DRAWING_MAX_CHARS)] | None = (
        Field(default=None, description="An SVG document.")
    )
    html: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=DRAWING_MAX_CHARS)] | None
    ) = Field(default=None, description="A static HTML page.")
    photo: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=PHOTO_PROMPT_MAX_CHARS)] | None
    ) = Field(default=None, description="The photo, described.")
    image: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1_000)] | None = Field(
        default=None,
        description="With photo: a picture attached to a message in this chat, by path or ID.",
    )
    width: int = Field(default=1024, ge=MIN_SIDE, le=MAX_SIDE, description="Pixels, for svg or html.")
    height: int = Field(default=1024, ge=MIN_SIDE, le=MAX_SIDE, description="Pixels, for svg or html.")
    aspect_ratio: Annotated[str, StringConstraints(pattern=ASPECT_RATIO_PATTERN)] | None = Field(
        default=None, description="A photo's shape: 1:1, 16:9, 9:16, 4:3, 3:2."
    )

    @model_validator(mode="after")
    def one_source(self) -> Self:
        given: int = sum(source is not None for source in (self.svg, self.html, self.photo))
        if given != 1:
            raise ValueError("give exactly one of svg, html or photo")
        if not self.path.lower().endswith(".png"):
            raise ValueError("path must end in .png: pictures are saved as PNG")
        sized: bool = bool({"width", "height"} & self.model_fields_set)
        if self.photo is not None and sized:
            raise ValueError("width and height are for a drawn picture; a photo takes aspect_ratio")
        if self.image is not None and self.photo is None:
            raise ValueError("image is the picture to change: give the change asked of it as photo")
        if self.photo is None and self.aspect_ratio is not None:
            raise ValueError("aspect_ratio is for a photo; a drawn picture takes width and height")
        return self


def _svg_page(svg: str, width: int, height: int) -> str:
    """The SVG as a picture of the page's size: an ``<img>``, which neither loads nor runs anything the SVG names."""
    if "<svg" not in svg[:2000].lower():
        raise ToolInputError("svg is not an SVG document: it must hold an <svg> element", {"start": svg[:80]})
    encoded: str = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f'<img src="data:image/svg+xml;base64,{encoded}" width="{width}" height="{height}" alt="">'


def drawn_page(svg: str | None, html: str | None, width: int, height: int) -> str:
    """The page the browser draws for a drawn picture: the policy that bars scripts and requests first, a white
    ground of the picture's size, then the run's SVG (as an image) or its HTML as it wrote it. A policy of the run's own
    can only narrow this one: every policy of a page applies."""
    if (svg is None) == (html is None):
        raise ToolInputError("give the drawing as svg or as html, one of the two", {})
    body: str = _svg_page(svg, width, height) if svg is not None else (html or "")
    return (
        f'<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{_POLICY}">'
        f"<style>html,body{{margin:0;padding:0;background:#fff}}"
        f"body{{width:{width}px;height:{height}px;overflow:hidden}}img{{display:block}}</style>"
        f"{body}"
    )


def _model_view(png: bytes) -> ImageData:
    encoded: EncodedImage = encode_image(png, _MODEL_VIEW_EDGE, _MODEL_VIEW_QUALITY)
    return encoded.image


def _png_image(png: bytes) -> ImageData:
    return ImageData(media_type="image/png", data_b64=base64.b64encode(png).decode("ascii"))


def _no_key_words(env_name: str) -> str:
    return (
        f"No photo was made: {env_name} is not set, and a photo comes only from Google's picture model on that key "
        f"(`dotx auth set {env_name}`, from aistudio.google.com; the project needs billing, since pictures are not on "
        "the free tier). Nothing else was tried. Draw the picture instead with svg or html if a drawing will do, or "
        "tell the user a photo needs the key."
    )


def _attachment_id(ref: str, ctx: ToolContext) -> str:
    """The id of the attachment ``ref`` names: the id itself, or the path the attachment was shown with
    (``<workspace>/attachments/<id>/<name>``). Any other path is refused: the picture goes to Google."""
    if _ATTACHMENT_ID.fullmatch(ref):
        return ref
    path: Path = expand_path(ref, ctx.workspace)
    # Imported here: the attachments module imports the runtime, which builds this tool.
    from dotagent.agent.attachments import attachments_root

    root: Path = expand_path(str(attachments_root(ctx.workspace)), ctx.workspace)
    if path.parent.parent != root or _ATTACHMENT_ID.fullmatch(path.parent.name) is None:
        raise ToolInputError(
            "image must name a picture attached to a message in this chat: its id (att_...) or the path shown with it",
            {"image": ref[:200]},
        )
    return path.parent.name


def _attachment_error(reason: str, attachment_id: str) -> ToolInputError:
    return ToolInputError(
        f"{reason}; ask the owner to attach the picture to a message in this chat",
        {"attachment_id": attachment_id},
    )


def _read_attachment(workspace: Path, recorded: "AttachedFile") -> "tuple[StoredAttachment, bytes]":
    """Read the recorded file through its held directory, checking its metadata and length."""
    from dotagent.agent.attachments import ATTACHMENTS_DIR, MAX_ATTACHMENT_BYTES, StoredAttachment

    folder: int = workspace_folder(workspace, (ATTACHMENTS_DIR, recorded.id), make=False)
    try:
        with os.fdopen(open_regular(folder, "meta.json"), "rb") as handle:
            stored: StoredAttachment = StoredAttachment.model_validate_json(handle.read(8192))
        if (stored.id, stored.kind, stored.name, stored.size, Path(stored.path).name) != (
            recorded.id,
            recorded.kind,
            recorded.name,
            recorded.size,
            recorded.name,
        ):
            raise _attachment_error("the picture metadata differs from the chat's attachment record", recorded.id)
        if recorded.size > MAX_ATTACHMENT_BYTES:
            raise _attachment_error("the attached picture is too large to edit", recorded.id)
        with os.fdopen(open_regular(folder, recorded.name), "rb") as handle:
            data: bytes = handle.read(recorded.size + 1)
    finally:
        os.close(folder)
    if len(data) != recorded.size:
        raise _attachment_error("the picture size differs from the chat's attachment record", recorded.id)
    if hashlib.sha256(data).hexdigest() != recorded.sha256:
        raise _attachment_error("the picture digest differs from the chat's attachment record", recorded.id)
    return stored, data


def _source_of(stored: "StoredAttachment", data: bytes) -> SourceImage:
    """The attached picture as Gemini takes it: as it is when it is a PNG, JPEG or WebP of a size a request holds, else
    redrawn as a JPEG (a GIF, or a picture too large). Raises when the bytes are no picture."""
    png_size(data)
    if stored.media_type in _EDIT_TYPES and len(data) <= _EDIT_MAX_BYTES:
        return SourceImage(media_type=stored.media_type, data=data)
    redrawn: EncodedImage = encode_image(data, _EDIT_EDGE, _EDIT_QUALITY)
    return SourceImage(media_type=redrawn.image.media_type, data=base64.b64decode(redrawn.image.data_b64))


async def _checked_attachment(ref: str, ctx: ToolContext) -> "tuple[StoredAttachment, bytes]":
    attachment_id: str = _attachment_id(ref, ctx)
    recorded: AttachedFile | None = await ctx.runtime.store.run_attachment(ctx.run_id, attachment_id)
    if recorded is None:
        raise _attachment_error("only a picture attached to a message in this chat can be edited", attachment_id)
    if recorded.kind != "image":
        raise _attachment_error("only a picture can be edited", attachment_id)
    if recorded.sha256 is None:
        raise _attachment_error("this older attachment has no recorded picture digest", attachment_id)
    try:
        return await asyncio.to_thread(_read_attachment, ctx.workspace, recorded)
    except (OSError, ValidationError) as error:
        raise _attachment_error(f"the attached picture could not be read ({error})", attachment_id) from error


async def _photo(args: GenerateImageArgs, ctx: ToolContext) -> tuple[bytes, str]:
    """The PNG of a photo from Google's picture model, and the words that say how it was made. Raises
    :class:`MissingSecretError` with no key."""
    if args.photo is None:
        raise ToolInputError("no photo prompt was given", {})
    google = ctx.runtime.config.providers.google
    attached: StoredAttachment | None = None
    source: SourceImage | None = None
    if args.image is not None:
        attached, data = await _checked_attachment(args.image, ctx)
        source = await asyncio.to_thread(_source_of, attached, data)
    request: ImageRequest = ImageRequest(
        model=google.image_model, prompt=args.photo, aspect_ratio=args.aspect_ratio, source=source
    )
    try:
        made: GeneratedImage = await ctx.runtime.router.generate_image(
            request, CallOrigin(run_id=ctx.run_id, purpose="image")
        )
    except (ProviderAccessError, ProviderQuotaError, ProviderAuthError) as error:
        raise ToolExecutionError(
            f"Google would not make the picture with {google.image_model}: {error.message}. A picture model is not on "
            "the free tier: the key's project needs billing (aistudio.google.com), or its key is wrong. Nothing else "
            "was tried; draw it with svg or html if a drawing will do.",
            {"model": google.image_model, **error.context},
        ) from error
    png, width, height = await asyncio.to_thread(png_of, made.data)
    said: str = f" The model also wrote: {made.note[:300]}" if made.note else ""
    if made.dropped:
        said += f" Google sent {made.dropped} more picture(s), which were not kept."
    kind: str = "a photo" if attached is None else f"an edit of {attached.name}"
    return (
        png,
        f"{kind} from google:{google.image_model} ({width}x{height}px, {made.usage.output_tokens} tokens).{said}",
    )


async def _drawing(args: GenerateImageArgs, ctx: ToolContext) -> tuple[bytes, str]:
    """The PNG of the drawing, and the words that say how it was made."""
    page: str = drawn_page(args.svg, args.html, args.width, args.height)
    png: bytes = await ctx.browser.render_image(page, args.width, args.height)
    width, height = await asyncio.to_thread(png_size, png)
    return png, f"a drawing of {width}x{height}px, drawn by Dot's browser."


def _generate_image_tool() -> RegisteredTool:
    def classify(args: GenerateImageArgs, ctx: ToolContext) -> ActionInfo:
        path: Path = expand_path(args.path, ctx.workspace)
        action: ActionInfo = write_action(
            GENERATE_IMAGE_TOOL, path, ctx.workspace, ctx.runtime.protected, ctx.runtime.dot_paths, "Make a picture at"
        )
        if args.image is None:
            return action
        return action.model_copy(
            update={
                "flags": (*action.flags, "upload"),
                "risk": "medium" if action.risk == "low" else action.risk,
                "summary": f"{action.summary} by sending an attached picture for editing",
            }
        )

    async def run(args: GenerateImageArgs, ctx: ToolContext, authorized: ActionInfo) -> ToolResult:
        path: Path = Path(authorized.target)
        try:
            png, how = await (_photo(args, ctx) if args.photo is not None else _drawing(args, ctx))
        except MissingSecretError as error:
            return fail(_no_key_words(str(error.context.get("name", "GOOGLE_API_KEY"))))
        journal: JournalTarget = journal_for(ctx, GENERATE_IMAGE_TOOL)
        # Before the write: a call that runs out of time here has saved nothing, and says so (item 3836).
        view, whole = await asyncio.to_thread(lambda: (_model_view(png), _png_image(png)))
        written: int = await in_write_turn(path, lambda turn: atomic_write_bytes(path, png, journal, turn))
        text: str = f"Saved {path} ({written:,} bytes): {how} It is shown in the conversation."
        return ok_with_images(text, (view,), (whole,))

    tool: RegisteredTool = make_path_tool(
        name=GENERATE_IMAGE_TOOL,
        description=_DESCRIPTION,
        args_model=GenerateImageArgs,
        modes=ACTING_MODES,
        parallel_safe=False,
        timeout_s=180.0,
        classify=classify,
        run=run,
    )

    async def prepare(raw: JsonObject, ctx: ToolContext) -> PreparedCall:
        prepared: PreparedCall = await tool.prepare(raw, ctx)
        image = raw.get("image")
        if isinstance(image, str):
            await _checked_attachment(image.strip(), ctx)
        return prepared

    return replace(tool, prepare=prepare)


def build_image_tools() -> tuple[RegisteredTool, ...]:
    return (_generate_image_tool(),)
