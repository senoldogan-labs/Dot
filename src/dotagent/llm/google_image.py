"""Gemini's picture generation (``generate_image``'s photo path): the request body of
``models/<id>:generateContent`` and the picture read out of its answer.

The Gemini API generates pictures on the same ``generateContent`` route as text. The prompt is one text part, and for an
edit (item 2911) a second part holds the picture to change as ``inlineData`` beside it. The answer holds the picture as
an ``inlineData`` part (base64 bytes and their media type), and may hold text parts and, for a model that thinks first,
thought parts (``"thought": true``) whose pictures are drafts and are not the answer. Pictures
are not on the free tier of a Google AI Studio key: the project needs billing (docs/image-generation.md).
"""

import base64
import binascii

from pydantic import JsonValue

from dotagent.core.errors import ProviderFilterError, ProviderProtocolError
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.types import Usage
from dotagent.llm.wire import (
    GEMINI_SAFETY_FINISHES,
    gemini_block_reason,
    get_int,
    get_obj,
    get_objects,
    get_str,
)

# A shape as the API reads it, "16:9": which ones a model serves is Google's to say, and it answers a shape it does not
# serve with an error that names it.
ASPECT_RATIO_PATTERN: str = r"^\d{1,2}:\d{1,2}$"


class SourceImage(FrozenModel):
    """The picture an edit changes, as the API takes it: its bytes and their media type (``image/png``, ``image/jpeg``
    or ``image/webp``)."""

    media_type: str
    data: bytes


class ImageRequest(FrozenModel):
    """One picture to generate: the words that describe it and, when the caller cares, its shape (``None`` leaves the
    shape to the model). With a ``source`` the words are the change asked of that picture, and the shape, if none is
    given, is the picture's own."""

    model: str
    prompt: str
    aspect_ratio: str | None
    source: SourceImage | None = None


class GeneratedImage(FrozenModel):
    """What came back: the picture's bytes as the API sent them, their media type, any words the model wrote beside
    the picture, how many more pictures the answer held, which are not kept, and the tokens the call used."""

    data: bytes
    media_type: str
    note: str
    dropped: int
    usage: Usage


def image_body(request: ImageRequest) -> JsonObject:
    """The JSON body of the call: the words, then the picture to edit when there is one. Only the picture is asked for,
    so the model does not spend tokens on words."""
    config: JsonObject = {"responseModalities": ["IMAGE"]}
    if request.aspect_ratio is not None:
        config["imageConfig"] = {"aspectRatio": request.aspect_ratio}
    parts: list[JsonValue] = [{"text": request.prompt}]
    if request.source is not None:
        encoded: str = base64.b64encode(request.source.data).decode("ascii")
        parts.append({"inlineData": {"mimeType": request.source.media_type, "data": encoded}})
    return {"contents": [{"parts": parts}], "generationConfig": config}


def _usage(answer: JsonObject) -> Usage:
    """The tokens the call used: what was sent, and what was written, the model's thinking among it."""
    meta: JsonObject = get_obj(answer, "usageMetadata")
    written: int = get_int(meta, "candidatesTokenCount") + get_int(meta, "thoughtsTokenCount")
    return Usage(
        input_tokens=get_int(meta, "promptTokenCount"),
        output_tokens=written,
        cached_tokens=get_int(meta, "cachedContentTokenCount"),
    )


def _answer_parts(candidate: JsonObject) -> list[JsonObject]:
    """The parts of a candidate that are its answer, without the model's thoughts."""
    return [part for part in get_objects(get_obj(candidate, "content"), "parts") if part.get("thought") is not True]


def _pictures(parts: list[JsonObject]) -> list[JsonObject]:
    return [get_obj(part, "inlineData") for part in parts if get_str(get_obj(part, "inlineData"), "data")]


def image_from_answer(answer: JsonObject, context: JsonObject) -> GeneratedImage:
    """The picture of the answer. A prompt Google blocked, or a reply it stopped for safety (even one that holds a
    picture), raises the filter error; an answer with no picture raises the protocol error with what the model wrote
    instead, so the caller can say why."""
    blocked: str = gemini_block_reason(answer)
    if blocked:
        raise ProviderFilterError("Google blocked the prompt", {**context, "block_reason": blocked})
    candidates: list[JsonObject] = get_objects(answer, "candidates")
    first: JsonObject = candidates[0] if candidates else {}
    finish: str = get_str(first, "finishReason")
    if finish in GEMINI_SAFETY_FINISHES:
        raise ProviderFilterError("Google stopped the picture for safety", {**context, "finish_reason": finish})
    parts: list[JsonObject] = _answer_parts(first)
    notes: list[str] = [get_str(part, "text") for part in parts if get_str(part, "text")]
    pictures: list[JsonObject] = _pictures(parts)
    if not pictures:
        raise ProviderProtocolError(
            "the answer holds no picture",
            {**context, "finish_reason": finish, "said": " ".join(notes)[:500], "parts": len(parts)},
        )
    found: JsonObject = pictures[0]
    dropped: int = sum(len(_pictures(_answer_parts(candidate))) for candidate in candidates) - 1
    try:
        data: bytes = base64.b64decode(get_str(found, "data"), validate=True)
    except (binascii.Error, ValueError) as error:
        raise ProviderProtocolError(
            "the picture in the answer is not base64", {**context, "error": str(error)}
        ) from error
    media_type: str = get_str(found, "mimeType") or "image/png"
    return GeneratedImage(data=data, media_type=media_type, note=" ".join(notes), dropped=dropped, usage=_usage(answer))
