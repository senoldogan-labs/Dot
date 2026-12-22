"""A bot has one profile page on the phone, the same from every place it is opened (item 3647)."""

import re
from pathlib import Path

NEXT: Path = Path(__file__).resolve().parents[2] / "ios" / "Next"


def _constructed_in(view: str) -> dict[str, int]:
    """How often each of the app's Swift files builds ``view``, by the file's path under ios/Next."""
    pattern = re.compile(rf"\b{view}\(")
    counts = {
        path.relative_to(NEXT).as_posix(): len(pattern.findall(path.read_text(encoding="utf-8")))
        for path in NEXT.rglob("*.swift")
    }
    return {name: count for name, count in counts.items() if count}


def test_every_entry_opens_the_one_profile_page() -> None:
    # The chat's header draws the page itself; the lists push it through one wrapper, which the fixture scene uses too.
    assert _constructed_in("BotProfile") == {"App/BotChat.swift": 1, "App/BotProfile.swift": 1}
    assert _constructed_in("PushedBotProfile") == {
        "Agents/AgentsHome.swift": 2,  # a bot's row, Dot's included, and a bot just made
        "App/Teams.swift": 1,  # a team's Bots
        "App/DotNextApp.swift": 1,
    }
    assert _constructed_in("AgentProfilePage") == {}
