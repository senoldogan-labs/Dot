"""The prompt cache past the elision point (item 237). Past 60 % of a run's budget each step shortens the tool result
that leaves the newest six, further back from the end of the prompt than the 20 positions Anthropic looks back from a
cache mark (a run of tool_use blocks, or of tool_result blocks, is one position), so a mark at the end alone found
nothing to read and every such step read the whole prompt anew. A step's request now also marks the end of the part
of the run the next step sends unchanged."""

from collections.abc import Callable

from dotagent.agent.compact import (
    before_shortening,
    drop_old_images,
    last_settled,
    shrink_old_tool_results,
)
from dotagent.agent.loop import cache_read_point, extra_mark
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.text import truncate_middle
from dotagent.core.types import JsonObject
from dotagent.llm.anthropic import claude_traits
from dotagent.llm.codec_messages import MessagesOptions, build_messages_body
from dotagent.llm.traits import ModelTraits
from dotagent.llm.types import (
    ChatRequest,
    ImageData,
    Message,
    ToolCall,
    assistant_message,
    system_message,
    tool_message,
    user_message,
)

_LOOKBACK: int = 20
# The defaults of [agent] keep_recent_tool_results and keep_recent_screenshots.
_KEEP_RESULTS: int = 6
_KEEP_IMAGES: int = 2
_ORIGIN: str = "anthropic"
_CLAUDE: MessagesOptions = MessagesOptions(
    thinking_form="adaptive",
    prompt_cache=True,
    settled_mark=True,
    default_max_tokens=None,
    long_ttl=True,
    system_mark=True,
)
_GATEWAY: MessagesOptions = MessagesOptions(
    thinking_form="switch",
    prompt_cache=True,
    settled_mark=False,
    default_max_tokens=32768,
    long_ttl=False,
    system_mark=False,
)
_OPUS: ModelTraits = claude_traits(
    {
        "id": "claude-opus-5-5",
        "max_input_tokens": 1_000_000,
        "max_tokens": 128_000,
        "capabilities": {
            "image_input": {"supported": True},
            "effort": {"supported": True, "low": {"supported": True}, "high": {"supported": True}},
            "thinking": {"supported": True, "types": {"adaptive": {"supported": True}}},
        },
    }
)
_SCREENSHOT: ImageData = ImageData(media_type="image/png", data_b64="iVBORw0KGgo=")

type Position = tuple[JsonObject, ...]


def _step(number: int) -> list[Message]:
    """One step as Dot keeps it: the model's turn as Anthropic sent it (thinking, text, a call), and a long result."""
    call: ToolCall = ToolCall(id=f"toolu_{number}", name="read_file", arguments={"path": f"notes/{number}.md"})
    turn: Message = Message(
        role="assistant",
        content=f"Reading part {number}.",
        images=(),
        tool_calls=(call,),
        tool_call_id=None,
        tool_name=None,
        thinking="Next part.",
        raw=(
            {"type": "thinking", "thinking": "Next part.", "signature": f"sig-{number}"},
            {"type": "text", "text": f"Reading part {number}."},
            {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments},
        ),
        raw_origin=_ORIGIN,
    )
    return [turn, tool_message(call, f"A line of part {number}.\n" * 200, ())]


def _request(history: list[Message]) -> ChatRequest:
    """A step's request as the loop makes it: the system message, then the history, marked where it settles."""
    settled: int | None = last_settled(history, _KEEP_RESULTS, _KEEP_IMAGES)
    return ChatRequest(
        model="claude-opus-5-5",
        messages=(system_message("You are Dot."), *history),
        tools=(),
        temperature=None,
        max_output_tokens=None,
        effort="high",
        speed="standard",
        session_key="thread",
        cache_mark=None if settled is None else settled + 1,
        prompt_reuse="conversation",
    )


def _positions(body: JsonObject) -> list[Position]:
    """The blocks of the body's messages as Anthropic's lookback counts them."""
    positions: list[Position] = []
    messages: object = body["messages"]
    assert isinstance(messages, list)
    for turn in messages:
        for block in turn["content"]:
            kind: str = block["type"]
            if positions and kind in ("tool_use", "tool_result") and positions[-1][-1]["type"] == kind:
                positions[-1] = (*positions[-1], block)
            else:
                positions.append((block,))
    return positions


def _plain(position: Position) -> Position:
    return tuple({key: value for key, value in block.items() if key != "cache_control"} for block in position)


def _marks(positions: list[Position]) -> list[int]:
    return [index for index, position in enumerate(positions) if any("cache_control" in block for block in position)]


def _marked(request: ChatRequest) -> tuple[int, ...]:
    """The places in ``request``'s messages that it marks, as the loop keeps them for the next step."""
    return tuple(mark for mark in (request.cache_read, request.cache_mark) if mark is not None)


def _written(bodies: list[JsonObject]) -> list[int]:
    """The characters each request in turn writes to a model of Anthropic's documented cache: an entry for the exact
    prefix at each mark, the automatic one at the end too, and a mark that reads the longest prefix with an entry at
    most 20 positions back from it. The steps follow each other within the five minutes."""
    entries: set[tuple[str, ...]] = set()
    written: list[int] = []
    for body in bodies:
        positions: list[Position] = _positions(body)
        keys: tuple[str, ...] = tuple(dumps_compact(list(_plain(position))) for position in positions)
        marks: list[int] = [*_marks(positions), len(positions) - 1]
        read: int = 0
        for mark in marks:
            for end in range(mark, max(-1, mark - _LOOKBACK), -1):
                if keys[: end + 1] in entries:
                    read = max(read, end + 1)
                    break
        written.append(sum(len(key) for key in keys[read : marks[-1] + 1]))
        entries.update(keys[: mark + 1] for mark in marks)
    return written


def _run(
    steps: list[list[Message]], trim: Callable[[list[Message]], list[Message]]
) -> tuple[list[JsonObject], list[ChatRequest]]:
    """The requests of a run whose steps add ``steps`` in turn, each trimmed by ``trim`` before it asks the model,
    marked as the loop marks them: where the history settles, and the place the previous step's cache holds before a
    shortening far back or the one before the oldest output still to be shortened."""
    history: list[Message] = [user_message("Work through it.", ())]
    previous: ChatRequest | None = None
    requests: list[ChatRequest] = []
    for step in steps:
        history = trim([*history, *step])
        request: ChatRequest = _request(history)
        shortening: int | None = before_shortening(history, _KEEP_RESULTS)
        other: int | None = extra_mark(
            None if previous is None else cache_read_point(previous.messages, _marked(previous), request.messages),
            None if previous is None else previous.cache_mark,
            None if shortening is None else shortening + 1,
        )
        request = request.model_copy(update={"cache_read": other})
        requests.append(request)
        previous = request
    return [build_messages_body(request, _OPUS, _ORIGIN, _CLAUDE) for request in requests], requests


def test_the_step_after_a_shortening_reads_the_run_before_it_from_the_cache() -> None:
    # Every step past the elision point, as the loop trims the history before it asks the model.
    history: list[Message] = [user_message("Summarize the notes.", ())]
    for number in range(1, 13):
        history = shrink_old_tool_results([*history, *_step(number)], _KEEP_RESULTS)
    before: list[Position] = _positions(build_messages_body(_request(history), _OPUS, _ORIGIN, _CLAUDE))
    history = shrink_old_tool_results([*history, *_step(13)], _KEEP_RESULTS)
    after: list[Position] = _positions(build_messages_body(_request(history), _OPUS, _ORIGIN, _CLAUDE))
    # The step changed the prompt 20 positions or more before its end, out of reach of a mark at the end alone.
    changed: int = next(
        index for index, (old, new) in enumerate(zip(before, after, strict=False)) if _plain(old) != _plain(new)
    )
    assert len(after) - 1 - changed >= _LOOKBACK
    # What the step before wrote to the cache at its mark is where this step starts, within the reach of this mark.
    (mark_before,) = _marks(before)
    (mark_after,) = _marks(after)
    assert mark_before < changed
    assert [_plain(position) for position in before[: mark_before + 1]] == [
        _plain(position) for position in after[: mark_before + 1]
    ]
    assert 0 < mark_after - mark_before < _LOOKBACK


def test_the_settled_part_ends_before_what_a_later_step_may_still_shorten_or_strip() -> None:
    steps: list[Message] = [message for number in range(1, 9) for message in _step(number)]
    # A screenshot older than the newest six results is stripped once two newer ones come.
    shot: Message = tool_message(
        ToolCall(id="toolu_shot", name="screenshot", arguments={}), "The page.", (_SCREENSHOT,)
    )
    # Past the elision point, where the old results are shortened already.
    history: list[Message] = shrink_old_tool_results(
        [user_message("Look.", ()), *steps[:2], shot, *steps[2:]], _KEEP_RESULTS
    )
    assert last_settled(history, _KEEP_RESULTS, _KEEP_IMAGES) == 2
    assert before_shortening(history, _KEEP_RESULTS) is None
    # Before it, the first old result is still whole, and the step that passes the point shortens it (item 2636).
    whole: list[Message] = [user_message("Look.", ()), *steps[:2], shot, *steps[2:]]
    assert last_settled(whole, _KEEP_RESULTS, _KEEP_IMAGES) == 2
    assert before_shortening(whole, _KEEP_RESULTS) == 1
    # With no result and no screenshot yet, the whole run is settled.
    assert last_settled(history[:1], _KEEP_RESULTS, _KEEP_IMAGES) == 0
    # The gateway takes no mark inside the conversation, and a mark on the newest message is the automatic one.
    gateway_body: JsonObject = build_messages_body(_request(history), _OPUS, _ORIGIN, _GATEWAY)
    gateway: list[Position] = _positions(gateway_body)
    assert _marks(gateway) == [] and gateway_body["system"] == "You are Dot."
    alone: list[Position] = _positions(build_messages_body(_request(history[:1]), _OPUS, _ORIGIN, _CLAUDE))
    assert _marks(alone) == []


def test_a_message_holding_several_of_the_newest_images_is_still_open() -> None:
    """Item 3651: the image limit counts images, so a message keeping only a suffix of its screenshots can still
    be stripped by a later step, and one whose screenshots all went is settled even inside the newest holders."""

    def holder(number: int, count: int) -> Message:
        call: ToolCall = ToolCall(id=f"toolu_holder_{number}", name="screenshot", arguments={})
        return tool_message(call, f"Holder {number}.", (_SCREENSHOT,) * count)

    # 3 + 1 + 2 images, two kept: only the last holder still holds any, so all before it is settled.
    history: list[Message] = [user_message("Look.", ()), holder(1, 3), holder(2, 1), holder(3, 2)]
    assert last_settled(history, 0, _KEEP_IMAGES) == 2
    # Four kept: the first holder keeps one of its three and may lose it later, so nothing before it settles.
    assert last_settled(history, 0, 4) == 0
    # None kept: every screenshot is already out, so the whole history is settled.
    assert last_settled(history, 0, 0) == len(history) - 1


def test_the_step_that_passes_the_elision_point_reads_the_run_before_what_it_shortens() -> None:
    """Item 2636: below the elision point no old result is shortened, and the step that passes it shortens every old
    one at once, the oldest far back. On the owner's metered Claude runs of 2026-11-28 to 12-04, 46 such steps read
    nothing from the cache (3.9 million tokens written again): the settled mark stood after results that were still to
    be cut, and the step's own mark stood further on than Anthropic looks back. Each step now also marks the place
    before the first of them, the step that cuts them marks that place again, and the instructions end with a mark of
    their own."""
    # Twelve steps below the elision point, the history kept as it is; the thirteenth passes it.
    bodies, requests = _run(
        [_step(number) for number in range(1, 14)],
        lambda history: history if len(history) < 26 else shrink_old_tool_results(history, _KEEP_RESULTS),
    )
    previous: ChatRequest = requests[-2]
    request: ChatRequest = requests[-1]
    assert previous.cache_read is not None and request.cache_read == previous.cache_read
    after: list[Position] = _positions(bodies[-1])
    before: list[Position] = _positions(bodies[-2])
    changed: int = next(
        index for index, (old, new) in enumerate(zip(before, after, strict=False)) if _plain(old) != _plain(new)
    )
    assert len(after) - 1 - changed >= _LOOKBACK
    # Every step since a result went old marked the same place, before the first result the step would cut.
    marks: list[int] = [_marks(_positions(body))[0] for body in bodies[6:-1]]
    assert len(set(marks)) == 1 and marks[0] < changed
    # The step marks that place again, so it reads the run up to it, and where the history now settles, too far on to
    # read from but where the next step reads from.
    unread: JsonObject = build_messages_body(request.model_copy(update={"cache_read": None}), _OPUS, _ORIGIN, _CLAUDE)
    alone: list[Position] = _positions(unread)
    assert _marks(after) == [marks[0], _marks(alone)[0]]
    assert [_plain(position) for position in before[: marks[0] + 1]] == [
        _plain(position) for position in after[: marks[0] + 1]
    ]
    assert _marks(alone)[0] - marks[0] >= _LOOKBACK and len(alone) - 1 - marks[0] >= _LOOKBACK
    assert _written(bodies)[-1] < _written([*bodies[:-1], unread])[-1]
    # A step that only adds reads the previous request to its end; with no earlier step, or a history changed from its
    # start (a compaction), no place is held.
    grown: tuple[Message, ...] = (*request.messages, *_step(14))
    assert cache_read_point(request.messages, _marked(request), grown) == len(request.messages) - 1
    assert cache_read_point((), (), request.messages) is None
    folded: tuple[Message, ...] = (request.messages[0], user_message("The summary.", ()), *request.messages[-4:])
    assert cache_read_point(request.messages, _marked(request), folded) is None
    # The instructions are the same block, marked, in every step: read even where the conversation changed at its start.
    ephemeral: JsonObject = {"type": "ephemeral"}
    assert {str(body["system"]) for body in bodies} == {
        str([{"type": "text", "text": "You are Dot.", "cache_control": ephemeral}])
    }
    # Four marks at most: the instructions, the place read, the settled part and the automatic one at the end.
    assert len(_marks(after)) + 2 <= 4


def test_old_output_is_shortened_once_and_then_left_as_it_is() -> None:
    # The mark of what was dropped used to come on top of the size, so each of the next steps shortened it again.
    once: str = truncate_middle("A line of output.\n" * 300, 700)
    assert len(once) <= 700
    assert truncate_middle(once, 700) == once


def test_a_question_asked_once_writes_no_cache_and_a_step_does() -> None:
    # A review or a summary is asked once: a cache written for it is paid for and never read (item 1010).
    history: list[Message] = [user_message("Is this step what the owner asked for?", ())]
    step: ChatRequest = _request(history)
    once: ChatRequest = step.model_copy(update={"prompt_reuse": "single", "cache_mark": None})
    for options in (_CLAUDE, _GATEWAY):
        asked: JsonObject = build_messages_body(once, _OPUS, _ORIGIN, options)
        assert "cache_control" not in asked
        assert asked["system"] == "You are Dot."
        assert _marks(_positions(asked)) == []
        assert build_messages_body(step, _OPUS, _ORIGIN, options)["cache_control"] == {"type": "ephemeral"}


def _screenshot_step(number: int) -> list[Message]:
    """One step of a desktop or browser run: a call that looks at the screen, and the screenshot it returned with the
    page's text, longer than a shortening leaves an old result."""
    call: ToolCall = ToolCall(id=f"toolu_shot_{number}", name="screenshot", arguments={})
    turn: Message = assistant_message(f"Looking again, {number}.", None, (call,))
    picture: ImageData = ImageData(media_type="image/png", data_b64=f"iVBORw0KGgo{number:04d}" * 300)
    return [turn, tool_message(call, f"The page's text at step {number}.\n" * 40, (picture,))]


def test_steps_that_trim_one_after_another_write_only_what_is_new() -> None:
    """Item 2636: a desktop or browser run strips a screenshot on every step, below the elision point, and past it
    every step cuts the result that just went old, each after where the previous step's history settled. The settled
    mark moves on with the history and the next step reads from it; the place before the oldest output still to be
    shortened is marked beside it. A first version stood the settled mark itself at that place: on a browser run, whose
    old page texts wait whole for the elision point, the mark stood still at the run's start and each step wrote the
    whole run since."""
    shots: list[list[Message]] = [_screenshot_step(number) for number in range(1, 31)]
    shot_bodies, shot_requests = _run(shots, lambda history: drop_old_images(history, _KEEP_IMAGES))
    # Below the elision point for twelve steps, then past it: the first step past it cuts six results at once, each
    # one after it cuts the one that just went old.
    reads: list[list[Message]] = [_step(number) for number in range(1, 33)]
    read_bodies, read_requests = _run(
        reads,
        lambda history: history if len(history) < 26 else shrink_old_tool_results(history, _KEEP_RESULTS),
    )
    for steps, bodies, requests in ((shots, shot_bodies, shot_requests), (reads, read_bodies, read_requests)):
        step_chars: int = max(len(dumps_compact(list(_plain(position)))) for position in _positions(bodies[-1]))
        trimming: list[int] = [
            index
            for index in range(1, len(steps))
            if requests[index].messages[: len(requests[index - 1].messages)] != requests[index - 1].messages
        ]
        # Ten steps or more trimmed one after another.
        assert len(trimming) >= 10 and trimming == list(range(trimming[0], len(steps)))
        settled: list[int] = [_marks(_positions(body))[-1] for body in bodies]
        written: list[int] = _written(bodies)
        # From the step after the first trimming that keeps more results than the newest six.
        for index in [index for index in trimming[1:] if index > _KEEP_RESULTS]:
            # The mark moves on with the history; what the step writes is its newest messages, the ones still to be
            # trimmed, the same each step: never the run since a mark that stood still.
            assert settled[index] > settled[index - 1]
            assert written[index] <= (_KEEP_RESULTS + 2) * 2 * step_chars
        assert max(written[trimming[-5] :]) <= max(written[trimming[1] : trimming[1] + 5]) * 1.1
    # The browser run's old page texts wait whole for the elision point: their place stays marked, before the first.
    assert {request.cache_read for request in shot_requests[_KEEP_RESULTS:]} == {2}
