"""``watch_video`` (item 1212): a video file of this Mac or a video at a link, given to the model as frames of what it
shows and a transcript of what is said in it, by the minute, for a model of any kind (:mod:`dotagent.video.watch`).

A link is read with yt-dlp: its own captions when the uploader wrote some or the site recognised the speech (no
download then, unless frames are asked for), else its video, downloaded. What is said in a file, or in a link with no
captions, is written down by the Mac's own dictation model (:class:`dotagent.voice.helper.Transcriber`), a minute at a
time: nothing leaves the Mac and no key is needed. Frames are taken by ffmpeg in every scene of the part looked at, the
moments the picture changes found by :func:`dotagent.video.media.scene_cuts` and the frames placed by
:func:`dotagent.video.watch.frame_plan` (item 1214).

A file is read as ``read_file`` reads it: refused in a protected location. A link is an address as ``web_fetch``'s is
(:func:`dotagent.tools.web.checked_address`), so ``[browser] allowed_hosts`` and ``blocked_hosts`` bind it and a long
one earns ``exfiltration``, and its host must be on the public internet unless ``[web] allow_private_hosts``; yt-dlp
connects and follows the site's redirects itself, which are not checked. The programs start in the run's sandbox. What a
video says and shows is anyone's, so the result marks the run untrusted, and the title and the transcript are fenced as
a page is.
"""

import asyncio
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated
from urllib.parse import SplitResult, urlsplit

from pydantic import Field

from dotagent.browser.snapshot import fence_untrusted
from dotagent.core.errors import (
    DotError,
    InvalidValueError,
    PrivateHostRefused,
    ToolExecutionError,
    ToolInputError,
    VoiceError,
    WebError,
    WebTransportError,
)
from dotagent.core.logs import get_logger
from dotagent.core.text import truncate_middle
from dotagent.llm.types import ImageData
from dotagent.phone.ports import DEFAULT_PHONE_PORTS
from dotagent.policy.sandbox import Sandbox
from dotagent.policy.types import ActionInfo
from dotagent.tools.base import (
    ALL_MODES,
    RegisteredTool,
    ToolArgs,
    ToolResult,
    at_most,
    fail,
    make_path_tool,
    mark_untrusted,
)
from dotagent.tools.context import ToolContext, run_sandbox
from dotagent.tools.files import read_action, resolve_path
from dotagent.tools.web import checked_address
from dotagent.video import media
from dotagent.video.media import Probe
from dotagent.video.watch import (
    CaptionTrack,
    Cue,
    FramePlan,
    Span,
    VideoInfo,
    caption_blocks,
    choose_track,
    clock,
    frame_plan,
    frame_plan_line,
    parse_vtt,
    scenes_of,
    span_error,
    span_of,
    speech_pieces,
    transcript_text,
)
from dotagent.voice.helper import LANGUAGE_TAG, Transcriber
from dotagent.voice.wav import MAX_PIECE_BYTES
from dotagent.web.client import checked_addresses

log = get_logger(__name__)

WATCH_VIDEO_TOOL: str = "watch_video"
MAX_FRAMES: int = 40
# A download of up to fifteen minutes, then an hour of sound written down a minute at a time (about 2.5 s each,
# measured on the owner's Mac), and the frames.
_TIMEOUT_S: float = 1800.0
_HEADROOM_CHARS: int = 1500
_NONCE_BYTES: int = 16
# How long a look waits for the Mac's dictation model while two other streams hold it, and how often it asks again.
_BUSY_WAIT_S: float = 300.0
_BUSY_PAUSE_S: float = 2.0
_LINK_SCHEMES: tuple[str, ...] = ("http://", "https://")


class WatchVideoArgs(ToolArgs):
    source: str = Field(min_length=1, description="A video file or page address.")
    start: float = Field(default=0.0, ge=0, description="Seconds from the video's start.")
    end: float | None = Field(default=None, gt=0, description="Seconds where it ends (default: the end).")
    frames: Annotated[int, at_most(MAX_FRAMES)] = Field(default=16, ge=0, description="Frames over the part (max 40).")
    # Checked by _spoken (LANGUAGE_TAG) when the Mac writes the sound down: a pattern here costs every run's prompt.
    language: str | None = Field(default=None, description="Language spoken: en-US, tr-TR…")


def is_link(source: str) -> bool:
    return source.strip().lower().startswith(_LINK_SCHEMES)


def _classify(args: WatchVideoArgs, ctx: ToolContext) -> ActionInfo:
    if is_link(args.source):
        url, flags = checked_address(args.source.strip(), ctx.runtime.config)
        return ActionInfo(
            tool=WATCH_VIDEO_TOOL, kind="network", risk="low", summary=f"Watch {url}", target=url, flags=flags
        )
    return read_action(
        WATCH_VIDEO_TOOL,
        resolve_path(args.source, ctx),
        ctx.workspace,
        ctx.runtime.protected,
        ctx.runtime.dot_paths,
        "Watch",
    )


def _span(duration: float, args: WatchVideoArgs) -> Span:
    problem: str | None = span_error(duration, args.start, args.end)
    if problem is not None:
        raise ToolInputError(f"watch_video: {problem}", {"start": args.start, "end": args.end, "duration": duration})
    return span_of(duration, args.start, args.end)


def _spoken(language: str | None, tracks: str) -> str:
    """The language the Mac writes the sound down in; the call must name one when neither it nor the link does.
    ``tracks`` names the caption tracks a link has, for the call to name one of them; empty for a file."""
    if language is None or LANGUAGE_TAG.fullmatch(language) is None:
        raise ToolInputError(
            "watch_video: name the language spoken in the video (language='en-US', 'tr-TR'…) so the Mac can write "
            f"down what is said{tracks}",
            {"language": language},
        )
    return language


async def _frames(sandbox: Sandbox, env: dict[str, str], path: Path, times: tuple[float, ...]) -> tuple[ImageData, ...]:
    """The frames at ``times``, a few at once; the first that fails stops the others."""
    turns: asyncio.Semaphore = asyncio.Semaphore(media.FRAMES_AT_ONCE)

    async def one(at: float) -> ImageData:
        async with turns:
            return await media.frame(sandbox.search, env, path, at)

    tasks: list[asyncio.Task[ImageData]] = []
    try:
        async with asyncio.TaskGroup() as group:
            tasks.extend(group.create_task(one(at)) for at in times)
    except ExceptionGroup as failed:
        # The first failure is the one to tell, as the error it is (the executor shows a DotError to the model).
        raise failed.exceptions[0] from failed
    return tuple(task.result() for task in tasks)


def _heard_error(error: VoiceError, language: str) -> ToolExecutionError:
    """What the Mac's dictation model could not do, in words for a run (its own are for the owner at the composer)."""
    if error.context.get("code") == "unsupported-language":
        return ToolExecutionError(
            f"watch_video: this Mac cannot write down {language}; name the language spoken as another tag",
            error.context,
        )
    return ToolExecutionError(f"watch_video: the Mac's dictation model failed: {error.message}", error.context)


async def _opened(transcriber: Transcriber, language: str) -> str:
    """A stream of the Mac's dictation model. While two others hold it (the owner's microphone, another look), the
    same open is tried again after a pause, for up to :data:`_BUSY_WAIT_S`; then the last refusal is raised."""
    waited: float = 0.0
    while True:
        try:
            return await transcriber.open(language)
        except VoiceError as error:
            if error.context.get("code") != "busy" or waited >= _BUSY_WAIT_S:
                raise
            log.warning("video_dictation_busy", waited_s=waited)
            await asyncio.sleep(_BUSY_PAUSE_S)
            waited += _BUSY_PAUSE_S


async def _written(transcriber: Transcriber, pcm: bytes, language: str) -> str:
    """What the Mac's dictation model writes down of ``pcm``."""
    try:
        name: str = await _opened(transcriber, language)
    except InvalidValueError as error:
        raise ToolInputError(
            f"watch_video: {language!r} is not a language tag: write it as en-US", error.context
        ) from error
    except VoiceError as error:
        raise _heard_error(error, language) from error
    try:
        for index, at in enumerate(range(0, len(pcm), MAX_PIECE_BYTES)):
            await transcriber.feed(name, index, pcm[at : at + MAX_PIECE_BYTES])
        return await transcriber.end(name)
    except VoiceError as error:
        await transcriber.drop(name)
        raise _heard_error(error, language) from error
    except BaseException:
        await transcriber.drop(name)
        raise


async def _dictated(
    transcriber: Transcriber, sandbox: Sandbox, env: dict[str, str], path: Path, span: Span, language: str
) -> tuple[Cue, ...]:
    """What is said in ``span`` of the file at ``path``, a minute at a time."""
    cues: list[Cue] = []
    for piece in speech_pieces(span):
        pcm: bytes = await media.sound(sandbox.search, env, path, piece)
        cues.append(Cue(start=piece.start, text=(await _written(transcriber, pcm, language)).strip()))
    return tuple(cues)


@dataclass(frozen=True)
class _Seen:
    """What a look saw and heard of a file: how its frames were chosen and the frames (no plan when its picture was not
    looked at), and what the Mac wrote down of its sound (``None`` when it was not asked)."""

    plan: FramePlan | None
    images: tuple[ImageData, ...]
    cues: tuple[Cue, ...] | None


@dataclass(frozen=True)
class _Look:
    """What one look found: the video's length, its part, how its frames were chosen and the frames, the transcript,
    the line that says where the transcript came from, and the video's title (the uploader's words)."""

    duration: float
    span: Span
    plan: FramePlan | None
    images: tuple[ImageData, ...]
    transcript: str
    heard_by: str
    title: str


async def _see_and_hear(
    ctx: ToolContext, sandbox: Sandbox, path: Path, probe: Probe, span: Span, frames: int, language: str | None
) -> _Seen:
    """The frames of ``span``, one or more in each of its scenes (item 1214), and, when ``language`` is given, what the
    Mac writes down of its sound, at once."""
    env: dict[str, str] = ctx.runtime.shell_env
    hearing: asyncio.Future[tuple[Cue, ...]] | None = (
        asyncio.ensure_future(_dictated(ctx.runtime.transcriber, sandbox, env, path, span, language))
        if language is not None and probe.has("audio")
        else None
    )
    try:
        plan: FramePlan | None = None
        if frames > 0 and probe.has("video"):
            plan = frame_plan(span, frames, scenes_of(span, await media.scene_cuts(sandbox.search, env, path, span)))
        images: tuple[ImageData, ...] = await _frames(sandbox, env, path, () if plan is None else plan.times)
    except BaseException:
        if hearing is not None:
            hearing.cancel()
            # Its stream is dropped and its ffmpeg killed before the call ends; its own error is not the one to tell.
            await asyncio.wait([hearing])
        raise
    return _Seen(plan, images, None if hearing is None else await hearing)


def _dictation_note(probe: Probe, cues: tuple[Cue, ...] | None, language: str | None) -> tuple[str, str]:
    """The transcript of the Mac's dictation and the line that says where it came from."""
    if not probe.has("audio"):
        return "", "The video has no sound."
    return transcript_text(
        cues or ()
    ), f"Transcript: written down by this Mac's dictation model ({language}), by the minute."


async def _watch_file(ctx: ToolContext, args: WatchVideoArgs, path: Path) -> _Look:
    sandbox: Sandbox = run_sandbox(ctx)
    probe: Probe = await media.probe(sandbox.search, ctx.runtime.shell_env, path)
    duration: float | None = probe.format.duration
    if duration is None or duration <= 0 or not (probe.has("video") or probe.has("audio")):
        raise ToolExecutionError(
            f"watch_video: {path.name} is not a video or a sound ffmpeg can read", {"path": str(path)}
        )
    span: Span = _span(duration, args)
    language: str | None = _spoken(args.language, "") if probe.has("audio") else None
    seen: _Seen = await _see_and_hear(ctx, sandbox, path, probe, span, args.frames, language)
    transcript, heard_by = _dictation_note(probe, seen.cues, language)
    return _Look(duration, span, seen.plan, seen.images, transcript, heard_by, path.name)


# How much of the link's own answer is read to learn where its redirects end: none of it is wanted.
_CHAIN_PROBE_BYTES: int = 1


async def _hops_are_public(ctx: ToolContext, url: str) -> None:
    """Follow the redirects of ``url`` through the web client, whose connection to every hop checks the addresses it is
    about to connect to (item 1319), and refuse the link when any hop is not public. yt-dlp resolves and follows
    redirects by itself, where nothing can stop one that leads to the local network, so the chain is walked first, in
    the client the other web tools use. A chain that could not be walked to its end (more hops than the client
    follows, a hop the address rules turn away, a hop that cannot be reached) is refused: the hop nobody looked at may
    be the private one, and yt-dlp follows more hops than this client does. Only the link's own first request failing
    in transit (a timeout, a connection that cannot be made, a handshake this client's does not get through) leaves
    the link to yt-dlp, logged: no redirect was seen, so there is no hop to judge.

    What this does not cover: the addresses yt-dlp's extractor for the site picks out of the page (the media's own
    address) are chosen by the site and are not seen here."""
    if ctx.runtime.config.web.allow_private_hosts:
        return
    try:
        await ctx.runtime.web.get(url, _CHAIN_PROBE_BYTES)
    except PrivateHostRefused as error:
        raise ToolExecutionError(
            "watch_video: the link, or a page it redirects to, is on a private or local network address; the web tools "
            "only reach the public internet (web.allow_private_hosts)",
            {"url": url, "addresses": error.context.get("addresses")},
        ) from error
    except WebTransportError as error:
        if error.hops_followed:
            raise _chain_not_walked(url, error) from error
        log.info("video_chain_unchecked", url=truncate_middle(url, 200), error=error.message)
    except WebError as error:
        raise _chain_not_walked(url, error) from error


def _chain_not_walked(url: str, error: WebError) -> ToolExecutionError:
    return ToolExecutionError(
        f"watch_video: the link's redirects could not be followed to their end ({error.message}), so the address "
        "they lead to cannot be checked, and the link is not opened",
        {"url": url, "hops_followed": error.hops_followed},
    )


async def _watch_link(ctx: ToolContext, args: WatchVideoArgs, url: str) -> _Look:
    sandbox: Sandbox = run_sandbox(ctx)
    env: dict[str, str] = ctx.runtime.shell_env
    # The host must be on the public internet, as web_fetch's is, and so must every hop of its redirects: yt-dlp
    # connects by itself, so what it would follow is looked at before it runs.
    parts: SplitResult = urlsplit(url)
    port: int = parts.port or (443 if parts.scheme == "https" else 80)
    await checked_addresses(
        parts.hostname or "",
        port,
        allow_private_hosts=ctx.runtime.config.web.allow_private_hosts,
        phone_ports=DEFAULT_PHONE_PORTS,
    )
    await _hops_are_public(ctx, url)
    info: VideoInfo = await media.link_info(sandbox.commands, env, url)
    if info.duration is None or info.duration <= 0:
        raise ToolExecutionError("watch_video: the link is a live stream or has no length to watch", {"url": url})
    span: Span = _span(info.duration, args)
    track: CaptionTrack | None = choose_track(info, args.language)
    title: str = info.title if info.uploader is None else f"{info.title} — {info.uploader}"
    async with media.download_folder() as folder:
        transcript: str = ""
        heard_by: str = ""
        if track is not None:
            vtt: str = await media.captions(sandbox.commands, env, url, track, folder)
            transcript = transcript_text(caption_blocks(parse_vtt(vtt), span))
            made: str = "the site's speech recognition" if track.automatic else "the uploader"
            heard_by = f"Transcript: the video's own captions ({track.language}, made by {made})."
        if args.frames == 0 and track is not None:
            return _Look(info.duration, span, None, (), transcript, heard_by, title)
        written: str = ", ".join(info.subtitles)
        tracks: str = f"; the link has captions in {written}, which naming the language takes" if written else ""
        language: str | None = None if track is not None else _spoken(args.language or info.language, tracks)
        path: Path = await media.download(sandbox.commands, env, url, folder)
        probe: Probe = await media.probe(sandbox.search, env, path)
        seen: _Seen = await _see_and_hear(ctx, sandbox, path, probe, span, args.frames, language)
    if track is None:
        transcript, heard_by = _dictation_note(probe, seen.cues, language)
    return _Look(info.duration, span, seen.plan, seen.images, transcript, heard_by, title)


def _render(look: _Look, where: str, output_chars: int) -> ToolResult:
    """The look as the model reads it: Dot's lines, then the title and the transcript in a fence, then the frames."""
    lines: list[str] = [
        f"{where}: {clock(look.duration)} long; this look covers {clock(look.span.start)}-{clock(look.span.end)}."
    ]
    if look.span.cut:
        lines.append(f"One look covers at most an hour: call again with start={look.span.end:g} for what comes after.")
    lines.append(look.heard_by)
    if look.plan is not None and look.plan.times:
        moments: str = ", ".join(f"{index}) {clock(at)}" for index, at in enumerate(look.plan.times, start=1))
        lines.append(f"{len(look.plan.times)} frames follow as images, in this order: {moments}.")
        lines.append(frame_plan_line(look.plan))
    else:
        lines.append("No frames were taken.")
    lines.append(
        "For a closer look at a moment, call again with start and end around it: the same frames over a shorter part."
    )
    budget: int = max(1000, output_chars - _HEADROOM_CHARS - sum(len(line) for line in lines))
    said: str = look.transcript if look.transcript else "(nothing is said in this part)"
    shown: str = truncate_middle(said, budget)
    if shown != said:
        lines.append("The middle of the transcript was cut to fit: look at a shorter part to read all of it.")
    body: str = f"Title: {look.title}\n\n{shown}"
    fenced: str = fence_untrusted(where, body, secrets.token_hex(_NONCE_BYTES))
    return mark_untrusted(ToolResult(text="\n".join([*lines, fenced]), images=look.images, is_error=False))


def _failed(where: str, error: DotError) -> ToolResult:
    """A look that failed, as the model reads it: what yt-dlp or ffmpeg said, or what the site answered, may be the
    site's words (an HTTP reason phrase, the site's own error), so every failure of a running look is fenced and the
    run is marked untrusted, as a web_fetch that read the site's error is (item 551). Dot's own refusals while a look
    runs (a host on the local network, a program not installed) are fenced and mark the run too: one rule for every
    failure, on the safe side. A refusal of the call's arguments (ToolInputError) is raised as it is."""
    said: str = fence_untrusted(where, error.message, secrets.token_hex(_NONCE_BYTES))
    return mark_untrusted(fail(f"watch_video could not watch {where}; what was said is inside the fence:\n{said}"))


def _watch_tool() -> RegisteredTool:
    async def run(args: WatchVideoArgs, ctx: ToolContext, authorized: ActionInfo) -> ToolResult:
        where: str = authorized.target
        try:
            if authorized.kind == "network":
                return _render(await _watch_link(ctx, args, where), where, ctx.output_chars)
            # The path as it was checked (item 681), not resolved again.
            return _render(await _watch_file(ctx, args, Path(where)), where, ctx.output_chars)
        except ToolInputError:
            raise
        except (ToolExecutionError, WebError) as error:
            return _failed(where, error)

    return make_path_tool(
        name=WATCH_VIDEO_TOOL,
        description=(
            "Watch a video file or page: frames with their moments and a timestamped transcript, an hour per call "
            "(start/end to look closer, frames=0 for the transcript alone)."
        ),
        args_model=WatchVideoArgs,
        modes=ALL_MODES,
        parallel_safe=True,
        timeout_s=_TIMEOUT_S,
        classify=_classify,
        run=run,
    )


def build_video_tools() -> tuple[RegisteredTool, ...]:
    return (_watch_tool(),)
