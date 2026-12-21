"""Which screenshots a history keeps (item 3651): the newest ones, counted as images, not as the messages holding
them. The live trim (:func:`dotagent.agent.compact.drop_old_images`) and the reload
(:meth:`dotagent.store.db.Store.load_messages`) share this selection and its note, so a history reads the same
before and after it is stored."""

import re
from collections.abc import Sequence

# The note a trimmed message carries where its dropped screenshots stood, at its content's end. It names how many
# went and why, never the limit: a later trim merges into it, and ``kept_as`` derives it from the counts alone.
_OMITTED: re.Pattern[str] = re.compile(r"\n\[(\d+) screenshots? omitted: only the newest screenshots are sent\]\Z")


def recent_image_drops(counts: Sequence[int], keep: int) -> list[int]:
    """How many of each message's images go, keeping the newest ``keep`` images of the whole history: older images
    drop first, so a message can keep a suffix of its images while an older one loses all of its."""
    drops: list[int] = [0] * len(counts)
    left: int = max(0, keep)
    for index in range(len(counts) - 1, -1, -1):
        kept: int = min(counts[index], left)
        drops[index] = counts[index] - kept
        left -= kept
    return drops


def omitted_image_note(dropped: int) -> str:
    """The line that stands where ``dropped`` screenshots were left out of what the model is sent."""
    return f"[{dropped} screenshot{'s' if dropped != 1 else ''} omitted: only the newest screenshots are sent]"


def without_omitted_note(content: str) -> tuple[str, int]:
    """``content`` without a trailing omitted-screenshots note, and how many that note said went (0 with none), so a
    further trim merges its drops into one note instead of stacking a second."""
    match: re.Match[str] | None = _OMITTED.search(content)
    if match is None:
        return content, 0
    return content[: match.start()], int(match.group(1))


def with_omitted_note(content: str, dropped: int) -> str:
    """``content`` saying ``dropped`` more screenshots were left out, merged into any note it already ends with."""
    base, already = without_omitted_note(content)
    return f"{base}\n{omitted_image_note(already + dropped)}"
