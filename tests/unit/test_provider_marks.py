"""Every provider id Dot knows draws a mark of its own on the phone, and OpenCode's providers wear OpenCode's mark (item
2121)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from dotagent.llm.types import KNOWN_PROVIDERS

_ROOT: Path = Path(__file__).resolve().parents[2]
_SWIFT: str = (_ROOT / "ios/Next/App/ChatSettingsRules.swift").read_text(encoding="utf-8")
_CATALOG: Path = _ROOT / "ios/Next/Resources/Assets.xcassets"
_OPENCODE: tuple[str, ...] = ("opencode", "opencode_go")


def _swift_asset(provider: str) -> str:
    cases: str = re.search(r"func providerMarkAsset.*?switch provider \{(.*?)\n    \}", _SWIFT, re.DOTALL).group(1)  # type: ignore[union-attr]  # the pattern is in the file
    for line in cases.splitlines():
        match = re.match(r'\s*case (.*): "(provider-[a-z_]+)"', line)
        if match is not None and f'"{provider}"' in match.group(1).split(", "):
            return match.group(2)
    return "provider-generic"


@pytest.mark.parametrize("provider", KNOWN_PROVIDERS)
def test_a_known_provider_has_a_phone_mark_asset(provider: str) -> None:
    asset: str = _swift_asset(provider)
    assert asset != "provider-generic", f"{provider} wears the generic mark on the phone; add it to providerMarkAsset"
    assert (_CATALOG / f"{asset}.imageset" / "Contents.json").is_file()


@pytest.mark.parametrize("provider", _OPENCODE)
def test_opencode_providers_wear_opencodes_mark(provider: str) -> None:
    assert _swift_asset(provider) == "provider-opencode_go"
