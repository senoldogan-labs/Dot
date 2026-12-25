"""OpenCode's event stream as a run on one of Zen's free models reads it (item 283): the events of OpenCode's server
(``GET /api/event``) that concern the run's session, read into what the run shows. OpenCode sends many more (its
plugins, its catalog, its watchers, other sessions); those read as ``None``. The shapes are those of OpenCode 2.6.4's
OpenAPI document (``GET /openapi.json``, item 3824); a field missing from an event reads as empty, as the provider
codecs read their JSON."""

from typing import Literal

from pydantic import JsonValue

from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.wire import get_int, get_list, get_obj, get_objects, get_str

type PieceKind = Literal["text", "thinking"]
type ToolStatus = Literal["pending", "running", "completed", "error"]

# The events of a tool call, by what each says of it.
_TOOL_EVENTS: dict[str, ToolStatus] = {
    "session.tool.input.started": "pending",
    "session.tool.called": "running",
    "session.tool.success": "completed",
    "session.tool.failed": "error",
}


class PartSeen(FrozenModel):
    """A part of text or of reasoning as it stands: the run learns from it which kind the part's pieces are."""

    part_id: str
    message_id: str
    kind: PieceKind
    text: str


class Piece(FrozenModel):
    """Text the model added to a part."""

    part_id: str
    message_id: str
    text: str


class ToolSeen(FrozenModel):
    """A call of one of OpenCode's tools as it stands: asked for (``tool`` is its name), at work (``input``), done
    (``output``) or failed (``error``). OpenCode names a tool and gives its input once each, so a later event of a call
    leaves them empty. The times are OpenCode's, in milliseconds since 1970."""

    call_id: str
    message_id: str
    tool: str
    status: ToolStatus
    input: JsonObject
    output: str
    error: str
    started_ms: int | None
    ended_ms: int | None
    patch_paths: tuple[tuple[str, str, str], ...] = ()  # source absolute, resource, status


class StepStarted(FrozenModel):
    part_id: str
    message_id: str


class StepEnded(FrozenModel):
    """A step of the model ended: what it read (``input_tokens``, of which ``cached_tokens`` from the cache) and
    wrote."""

    message_id: str
    part_id: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    reason: str


class StepFailed(FrozenModel):
    """A step of the model that ended with an error; whether the session fails with it, its own event says."""

    message_id: str


class Compacted(FrozenModel):
    """OpenCode summarized the conversation as its context filled: its own notes, never words for the owner; what they
    cost is counted."""

    input_tokens: int
    output_tokens: int


class Delivered(FrozenModel):
    """The session took a prompt into its work."""

    inbox_id: str


class PermissionAsked(FrozenModel):
    """OpenCode asks whether one of its tools may act: ``action`` names the kind (``shell``, ``edit``, ``webfetch``,
    …), ``resources`` what it would act on, ``call_id`` the tool call that asks."""

    request_id: str
    action: str
    resources: tuple[str, ...]
    metadata: JsonObject
    call_id: str | None
    message_id: str = ""


class SessionIdle(FrozenModel):
    """The session has nothing left to do: the agent answered, or stopped."""

    session_id: str


class SessionBusy(FrozenModel):
    """New work or a retry supersedes an earlier idle report."""


class SessionFailed(FrozenModel):
    message: str
    detail: JsonObject


type StepEvent = PartSeen | Piece | ToolSeen | StepStarted | StepEnded | StepFailed
type SessionEvent = StepEvent | Compacted | Delivered | PermissionAsked | SessionIdle | SessionBusy | SessionFailed


def session_of(raw: JsonObject) -> str:
    """The session an event of OpenCode's stream concerns; empty for an event of no session."""
    return get_str(get_obj(raw, "data"), "sessionID")


def _ms(obj: JsonObject, key: str) -> int | None:
    value: JsonValue = obj.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _input_tokens(tokens: JsonObject) -> int:
    return get_int(tokens, "input") + get_int(get_obj(tokens, "cache"), "read")


def _output_tokens(tokens: JsonObject) -> int:
    return get_int(tokens, "output") + get_int(tokens, "reasoning")


def _part(data: JsonObject, kind: PieceKind) -> PartSeen | None:
    message_id: str = get_str(data, "assistantMessageID")
    if message_id == "":
        return None
    return PartSeen(
        part_id=f"{kind}:{get_int(data, 'ordinal')}", message_id=message_id, kind=kind, text=get_str(data, "text")
    )


def _piece(data: JsonObject, kind: PieceKind) -> Piece | None:
    message_id: str = get_str(data, "assistantMessageID")
    if message_id == "":
        return None
    return Piece(part_id=f"{kind}:{get_int(data, 'ordinal')}", message_id=message_id, text=get_str(data, "delta"))


def _patch_paths(data: JsonObject) -> tuple[tuple[str, str, str], ...]:
    paths: list[tuple[str, str, str]] = []
    for entry in get_list(get_obj(data, "metadata"), "files"):
        if not isinstance(entry, dict):
            return ()
        resource, status = get_str(entry, "file"), get_str(entry, "status")
        header, sep, _ = get_str(entry, "patch")[:4096].partition("\n")
        if (
            not resource
            or resource.splitlines() != [resource]
            or "\0" in resource
            or status not in ("added", "modified", "deleted")
        ):
            return ()
        if not sep or not header.startswith("Index: /") or "\0" in header:
            return ()
        paths.append((header.removeprefix("Index: "), resource, status))
    return tuple(paths)


def _tool(data: JsonObject, status: ToolStatus, created: int | None) -> ToolSeen | None:
    call_id: str = get_str(data, "id")
    message_id: str = get_str(data, "assistantMessageID")
    if call_id == "" or message_id == "":
        return None
    content: str = "\n".join(
        get_str(part, "text") for part in get_objects(data, "content") if get_str(part, "type") == "text"
    )
    return ToolSeen(
        call_id=call_id,
        message_id=message_id,
        tool=get_str(data, "name"),
        status=status,
        input=get_obj(data, "input"),
        output=content if status == "completed" else "",
        error=get_str(get_obj(data, "error"), "message") if status == "error" else "",
        started_ms=created if status == "running" else None,
        ended_ms=created if status in ("completed", "error") else None,
        patch_paths=_patch_paths(data) if status == "completed" else (),
    )


def _step_ended(data: JsonObject) -> StepEnded | None:
    message_id: str = get_str(data, "assistantMessageID")
    if message_id == "":
        return None
    tokens: JsonObject = get_obj(data, "tokens")
    return StepEnded(
        message_id=message_id,
        part_id="step",
        input_tokens=_input_tokens(tokens),
        output_tokens=_output_tokens(tokens),
        cached_tokens=get_int(get_obj(tokens, "cache"), "read"),
        reason=get_str(data, "finish"),
    )


def _asked(data: JsonObject) -> PermissionAsked | None:
    request_id: str = get_str(data, "id")
    if request_id == "":
        return None
    source: JsonObject = get_obj(data, "source")
    call_id: str = get_str(source, "id")
    return PermissionAsked(
        request_id=request_id,
        action=get_str(data, "action"),
        resources=tuple(str(item) for item in get_list(data, "resources") if isinstance(item, str)),
        metadata=get_obj(data, "metadata"),
        call_id=call_id if call_id != "" else None,
        message_id=get_str(source, "messageID"),
    )


def _failed(data: JsonObject) -> SessionFailed:
    error: JsonObject = get_obj(data, "error")
    message: str = get_str(error, "message") or get_str(error, "type")
    return SessionFailed(message=message or "OpenCode's session failed", detail=error)


def _content(kind: str, data: JsonObject) -> PartSeen | Piece | None:
    """A ``session.text.*`` or ``session.reasoning.*`` event: the part as it starts and ends, or a piece of it."""
    piece: PieceKind = "text" if kind.startswith("session.text.") else "thinking"
    match kind.rsplit(".", 1)[1]:
        case "started" | "ended":
            return _part(data, piece)
        case "delta":
            return _piece(data, piece)
        case _:
            return None


def _execution(kind: str, data: JsonObject, session_id: str) -> SessionIdle | SessionBusy | SessionFailed | None:
    """What the session as a whole does."""
    match kind:
        case "session.execution.started" | "session.retry.scheduled":
            return SessionBusy()
        case "session.execution.succeeded":
            return SessionIdle(session_id=session_id)
        case "session.execution.failed":
            return _failed(data)
        case "session.execution.interrupted":
            # Dot interrupts a session only once it follows it no more: any interruption seen here is another's.
            reason: str = get_str(data, "reason")
            return SessionFailed(message=f"OpenCode's session was interrupted ({reason})", detail=data)
        case _:
            return None


def _progress(kind: str, data: JsonObject) -> SessionEvent | None:
    """An event of a step, of a compaction, of a prompt taken in or of a permission."""
    message_id: str = get_str(data, "assistantMessageID")
    match kind:
        case "session.step.started":
            return StepStarted(part_id="step", message_id=message_id) if message_id else None
        case "session.step.ended":
            return _step_ended(data)
        case "session.step.failed":
            return StepFailed(message_id=message_id) if message_id else None
        case "session.compaction.ended":
            tokens: JsonObject = get_obj(data, "tokens")
            return Compacted(input_tokens=_input_tokens(tokens), output_tokens=_output_tokens(tokens))
        case "session.inbox.delivered":
            return Delivered(inbox_id=get_str(data, "inboxID"))
        case "permission.asked":
            return _asked(data)
        case _:
            return None


def read_event(raw: JsonObject, session_id: str) -> SessionEvent | None:
    """The event ``raw`` of OpenCode's stream as the run of the session ``session_id`` reads it; ``None`` for an event
    of another session or of a kind the run does not show."""
    if session_of(raw) != session_id:
        return None
    data: JsonObject = get_obj(raw, "data")
    kind: str = get_str(raw, "type")
    if kind.startswith(("session.text.", "session.reasoning.")):
        return _content(kind, data)
    status: ToolStatus | None = _TOOL_EVENTS.get(kind)
    if status is not None:
        return _tool(data, status, _ms(raw, "created"))
    if kind.startswith("session.execution.") or kind == "session.retry.scheduled":
        return _execution(kind, data, session_id)
    return _progress(kind, data)
