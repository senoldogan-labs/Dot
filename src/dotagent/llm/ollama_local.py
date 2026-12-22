"""The models of the Ollama on this Mac as the owner manages them from Dot's pages: the models Dot's configuration names
that the server no longer has, and a pull the owner starts with a click (``POST /api/pull``, which Ollama answers with
its progress as newline-delimited JSON). A pull is a local install the owner asks for; no run calls it, it is not a
tool (docs/models.md)."""

import re

from pydantic import JsonValue

from dotagent.config import CodeReviewConfig, ModelsConfig
from dotagent.core.types import FrozenModel, JsonObject

OLLAMA_PREFIX: str = "ollama:"
# A model name as Ollama takes it: a namespace and a tag are optional (``qwen3:8b``, ``jaahas/qwen3.5:9b``,
# ``gemma4:cloud``, ``hf.co/user/repo:Q4_K_M``). Anything else, a space or a shell's character, is refused before it
# reaches the server.
_PULL_NAME: re.Pattern[str] = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\-/]{0,199}(:[A-Za-z0-9][A-Za-z0-9._\-]{0,127})?")
# What Ollama's last line of a pull says.
_SUCCESS: str = "success"


class PullState(FrozenModel):
    """One pull as the pages show it: the ``model`` asked for, Ollama's last ``status`` line, the bytes ``completed``
    of the ``total`` of the part it downloads now (0 and 0 between parts), the ``error`` it ended on (``None`` while it
    runs and when it succeeded), whether it is ``done`` and when it began and ended (seconds since the epoch)."""

    model: str
    status: str
    completed: int
    total: int
    error: str | None
    done: bool
    started_at: float
    ended_at: float | None


def is_pull_name(name: str) -> bool:
    """Whether ``name`` is a model name Ollama's pull takes."""
    return _PULL_NAME.fullmatch(name) is not None


def started_pull(model: str, now: float) -> PullState:
    """A pull of ``model`` asked for at ``now``, before Ollama said anything."""
    return PullState(
        model=model, status="starting", completed=0, total=0, error=None, done=False, started_at=now, ended_at=None
    )


def _count(value: JsonValue) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def ends_pull(line: JsonObject) -> bool:
    """Whether ``line`` is the last word of a pull: that it succeeded, or an error."""
    error: JsonValue = line.get("error")
    return line.get("status") == _SUCCESS or (isinstance(error, str) and error != "")


def apply_pull_line(state: PullState, line: JsonObject, now: float) -> PullState:
    """The pull after one line of Ollama's progress: an ``error`` ends it with that error, ``status: success`` ends it
    well, any other status is the step it is on, with the bytes of the part it downloads when the line gives them. A
    pull that ended stays as it ended."""
    if state.done:
        return state
    error: JsonValue = line.get("error")
    if isinstance(error, str) and error != "":
        return state.model_copy(update={"error": error, "done": True, "ended_at": now})
    status: JsonValue = line.get("status")
    if not isinstance(status, str) or status == "":
        return state
    if status == _SUCCESS:
        return state.model_copy(update={"status": status, "done": True, "ended_at": now})
    return state.model_copy(
        update={"status": status, "completed": _count(line.get("completed")), "total": _count(line.get("total"))}
    )


def failed_pull(state: PullState, error: str, now: float) -> PullState:
    """The pull ended on ``error`` that came from no line of Ollama's (the connection broke, the server refused);
    one that had ended stays as it ended."""
    if state.done:
        return state
    return state.model_copy(update={"error": error, "done": True, "ended_at": now})


def unfinished_pull(state: PullState, now: float) -> PullState:
    """The pull whose stream ended without Ollama's last line: a failure, not a success."""
    return failed_pull(state, "Ollama's progress ended before it said the model was pulled", now)


def named_ollama_models(models: ModelsConfig, review: CodeReviewConfig) -> tuple[str, ...]:
    """The Ollama models Dot's configuration names, by their name on the server, each once, in the order they come: the
    main model, the helpers, the standby models and the pre-push review's."""
    refs: list[str] = [
        models.main,
        *models.helpers,
        *models.standby,
        review.model,
        *review.fallback,
        *review.high_risk,
        review.small_model,
    ]
    names: list[str] = []
    for ref in refs:
        if ref.startswith(OLLAMA_PREFIX):
            name: str = ref.removeprefix(OLLAMA_PREFIX)
            if name != "" and name not in names:
                names.append(name)
    return tuple(names)


def _full_name(name: str) -> str:
    """``name`` as Ollama lists it: a name without a tag is ``:latest``. The colon of a registry's port
    (``localhost:5000/model``) is no tag's."""
    return name if ":" in name.rpartition("/")[2] else f"{name}:latest"


def missing_models(named: tuple[str, ...], installed: tuple[str, ...]) -> tuple[str, ...]:
    """The models of ``named`` the server's ``installed`` list lacks."""
    have: set[str] = {_full_name(one) for one in installed}
    return tuple(name for name in named if _full_name(name) not in have)
