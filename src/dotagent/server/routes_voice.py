"""Routes for the composer's microphone: whether this Mac can write down what the owner says, and writing it down as
it is said (items 626, 969).

The page records the voice itself and streams it here while the owner speaks: it opens a stream as the microphone is
pressed, sends the sound in numbered pieces, and ends the stream with the tick, which answers with the words a moment
later; the cross drops it. The Mac writes it down on the device
(:mod:`dotagent.voice`). The routes are behind the API token like every other: a phone paired with Settings › Devices
reaches them as it reaches the composer. The sound and the words are never logged and never kept.
"""

import asyncio
import base64
import binascii

from fastapi import APIRouter

from dotagent.core.errors import InvalidValueError
from dotagent.core.logs import get_logger
from dotagent.runtime import Runtime
from dotagent.server.views import (
    TranscriptView,
    VoiceCorrection,
    VoicePiece,
    VoiceStreamOpen,
    VoiceStreamView,
)
from dotagent.voice.correction import correct
from dotagent.voice.helper import Ability, Transcriber
from dotagent.voice.turkish import projects

log = get_logger(__name__)


async def _ability(transcriber: Transcriber) -> Ability:
    """Whether this Mac can write a recording down, building the program in the background when it can."""
    ability: Ability = await transcriber.ability()
    if ability.transcribe:
        transcriber.warm()
    return ability


async def _open_stream(transcriber: Transcriber, request: VoiceStreamOpen) -> VoiceStreamView:
    """Open a stream in the asked language, starting the program that writes it down."""
    return VoiceStreamView(id=await transcriber.open(request.language))


def _decode_piece(request: VoicePiece) -> bytes:
    """The piece's sound as 16-bit samples, refusing what is not valid base64 or not whole samples."""
    try:
        data: bytes = base64.b64decode(request.data_b64, validate=True)
    except binascii.Error as error:
        raise InvalidValueError("the sound is not valid base64", {"piece": request.piece}) from error
    if len(data) % 2 != 0:
        raise InvalidValueError("the sound is not 16-bit samples", {"piece": request.piece, "bytes": len(data)})
    return data


async def _feed_stream(transcriber: Transcriber, stream_id: str, request: VoicePiece) -> None:
    """Give the stream its next piece of sound, decoded and checked first."""
    await transcriber.feed(stream_id, request.piece, _decode_piece(request))


async def _end_stream(transcriber: Transcriber, stream_id: str) -> TranscriptView:
    """End the stream and answer with its words, empty when nothing was heard."""
    text, plain = await transcriber.hearings(stream_id)
    return TranscriptView(text=text, plain=plain if text else None)


async def _drop_stream(transcriber: Transcriber, stream_id: str) -> None:
    """Drop the stream, writing nothing down."""
    await transcriber.drop(stream_id)


def _add_voice(router: APIRouter, transcriber: Transcriber) -> None:
    """Register ``GET /voice``."""

    @router.get("/voice")
    async def voice() -> Ability:
        """Whether this Mac can write a recording down and, when it cannot, why in plain words and what to do. A page
        asks as it starts, in the background; when the Mac can, the program that does it is built now in the background,
        so that the first recording does not wait for the compiler. What the Mac has to build with is asked of the Mac
        once and remembered (``Transcriber``), not at each ask."""
        return await _ability(transcriber)


def _add_open_stream(router: APIRouter, transcriber: Transcriber) -> None:
    """Register ``POST /voice/streams``."""

    @router.post("/voice/streams")
    async def open_stream(request: VoiceStreamOpen) -> VoiceStreamView:
        """Open a stream in ``language``: the program that writes down starts now, while the microphone opens. 422 with
        what to do when the Mac cannot (``context.code``: ``unavailable``, ``busy``, ``failed``) or the language is no
        tag."""
        return await _open_stream(transcriber, request)


def _add_feed_stream(router: APIRouter, transcriber: Transcriber) -> None:
    """Register ``POST /voice/streams/{stream_id}/audio``."""

    @router.post("/voice/streams/{stream_id}/audio", status_code=204)
    async def feed_stream(stream_id: str, request: VoicePiece) -> None:
        """The stream's next piece of sound. 404 for a stream that is no longer open; 422 for a piece out of turn, one
        past five minutes, or a program that could not go on (``unsupported-language``)."""
        await _feed_stream(transcriber, stream_id, request)


def _add_end_stream(router: APIRouter, transcriber: Transcriber) -> None:
    """Register ``POST /voice/streams/{stream_id}/end``."""

    @router.post("/voice/streams/{stream_id}/end", response_model_exclude_none=True)
    async def end_stream(stream_id: str) -> TranscriptView:
        """The owner's tick: the words of the stream, empty when nothing was heard. 404 for a stream that is no longer
        open; 422 with what to do when the Mac could not write it down."""
        return await _end_stream(transcriber, stream_id)


def _add_drop_stream(router: APIRouter, transcriber: Transcriber) -> None:
    """Register ``DELETE /voice/streams/{stream_id}``."""

    @router.delete("/voice/streams/{stream_id}", status_code=204)
    async def drop_stream(stream_id: str) -> None:
        """The owner's cross, or a page that leaves: the stream ends and nothing is written down."""
        await _drop_stream(transcriber, stream_id)


def voice_router(runtime: Runtime) -> APIRouter:
    """The voice routes. The runtime's ``transcriber`` is the one ``watch_video`` writes down with too (item 1212)."""
    router: APIRouter = APIRouter(prefix="/api")
    transcriber = runtime.transcriber

    @router.post("/voice/correct", response_model_exclude_none=True)
    async def correction(request: VoiceCorrection) -> TranscriptView:
        """The words with their misheard technical names repaired, or as they were when that fails (item 4424)."""
        names = await asyncio.to_thread(projects, runtime.workspace)
        text = await correct(runtime.router, runtime.main_model.current(), request.text, request.plain, names)
        return TranscriptView(text=text)

    _add_voice(router, transcriber)
    _add_open_stream(router, transcriber)
    _add_feed_stream(router, transcriber)
    _add_end_stream(router, transcriber)
    _add_drop_stream(router, transcriber)
    return router
