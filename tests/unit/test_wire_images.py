"""Screenshots a tool result cannot hold on a chat-style wire (item 3651): they follow the run of tool results in
one user message, each labelled in order with its tool and the call it answers, so two screenshots from two calls
of one tool stay told apart."""

from dotagent.llm.types import ImageData, Message, ToolCall, tool_message, user_message
from dotagent.llm.wire import hoist_tool_images


def _image(seed: str) -> ImageData:
    return ImageData(media_type="image/png", data_b64=seed)


def test_hoisted_images_are_labelled_per_image_with_their_call_in_order() -> None:
    first, second = _image("first"), _image("second")
    call_a = ToolCall(id="call_a", name="screenshot", arguments={})
    call_b = ToolCall(id="call_b", name="screenshot", arguments={})
    history: list[Message] = [
        user_message("look twice", ()),
        tool_message(call_a, "the first page", (first,)),
        tool_message(call_b, "the second page", (second,)),
    ]
    hoisted: list[Message] = hoist_tool_images(history)
    assert [message.role for message in hoisted] == ["user", "tool", "tool", "user"]
    assert [message.images for message in hoisted[1:3]] == [(), ()]
    assert hoisted[3].images == (first, second)
    assert hoisted[3].content == (
        "[Images returned by tool calls, in order: 1. screenshot (call call_a), 2. screenshot (call call_b)]"
    )


def test_two_images_of_one_call_each_get_a_label() -> None:
    call = ToolCall(id="call_a", name="screenshot", arguments={})
    images: tuple[ImageData, ...] = (_image("top"), _image("bottom"))
    [packed] = [message for message in hoist_tool_images([tool_message(call, "the page", images)]) if message.images]
    assert packed.images == images
    assert packed.content == (
        "[Images returned by tool calls, in order: 1. screenshot (call call_a), 2. screenshot (call call_a)]"
    )
