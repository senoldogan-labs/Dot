"""The daemon and the phone open a post's link on the same sites (``_POST_HOSTS`` and ``postPlatforms``)."""

import json
import re
from pathlib import Path

from dotagent.tools.cards import _POST_HOSTS

_PHONE: Path = Path(__file__).parents[2] / "ios/DotEngine/Sources/DotEngine/Contract/ShownPosts.swift"


def test_post_cards_allow_the_same_platform_hosts_in_python_and_on_the_phone() -> None:
    rows: list[tuple[str, str]] = re.findall(
        r'^\s*"(\w+)": PostPlatform\(name: "[^"]+", hosts: (\[[^\]]*\])\),$', _PHONE.read_text(encoding="utf-8"), re.M
    )
    assert {platform: tuple(json.loads(hosts)) for platform, hosts in rows} == _POST_HOSTS
