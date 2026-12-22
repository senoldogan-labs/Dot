"""A window of OpenCode Go's quota as the gateway tells it: what it leaves out is unknown, never 0% used (item 3764)."""

import pytest

from dotagent.core.types import JsonObject
from dotagent.llm.opencode_go import GoUsage, parse_usage


@pytest.mark.parametrize(
    ("entry", "described"),
    [
        (
            {"status": "ok", "percent": 41.5, "resetsAt": "2026-12-23T00:00:00Z"},
            "rolling 41.5% (ok, resets 2026-12-23T00:00:00Z)",
        ),
        ({"status": "ok", "percent": 0}, "rolling 0% (ok)"),
        ({"status": "limited"}, "rolling unknown (limited)"),
        ({"percent": "a lot"}, "rolling unknown"),
        ({"percent": True, "resetsAt": "2026-12-23"}, "rolling unknown (resets 2026-12-23)"),
        ({"percent": 7}, "rolling 7%"),
    ],
)
def test_a_window_says_what_the_gateway_told_and_that_the_rest_is_unknown(entry: JsonObject, described: str) -> None:
    usage: GoUsage = parse_usage({"usage": {"rolling": entry}})
    assert [window.described() for window in usage.windows] == [described]
