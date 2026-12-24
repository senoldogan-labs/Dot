"""OpenCode Go's catalog against the gateway's own model list (item 4140): the chat models the list named on
2026-12-24 are known with their route, pictures and output limit, and the list's decision and embedding models,
which do not chat, are not offered as chat models."""

import pytest

from dotagent.config import OpenCodeGoConfig
from dotagent.core.types import JsonObject
from dotagent.llm import opencode_go
from dotagent.llm.opencode_go import CATALOG, OpenCodeGoProvider

# id: (route, vision, max output tokens, thinking switch, temperature), from
# https://opencode.ai/inference/go/v1/models verified 2026-12-24. No reasoning labels: a label is offered only
# where the gateway honours it, which the list alone does not show.
_NEW: dict[str, tuple[str, bool, int, bool, bool]] = {
    "beam-contributor": ("chat", False, 131_072, False, True),
    "deepseek-v4.1-flash-fast": ("chat", True, 384_000, False, True),
    "glm-5.3-fast": ("chat", False, 131_072, False, True),
    "glm-5.4": ("chat", True, 131_072, False, True),
    "hy4": ("chat", True, 65_536, False, True),
    "hy4-flash": ("chat", True, 65_536, False, True),
    "kimi-k3.1-pro": ("chat", True, 1_048_576, False, False),
    "kimi-k3.1-pro-fast": ("chat", True, 1_048_576, False, False),
    "kimi-k3.2-flash": ("chat", True, 1_048_576, False, False),
    "longcat-2.5": ("chat", True, 262_144, False, False),
    "minimax-m3.1-flash": ("chat", True, 524_288, False, True),
    "minimax-m4": ("chat", True, 262_144, False, False),
    "muse-ember-1.1": ("responses", True, 270_000, False, True),
    "qwen4-max": ("messages", True, 262_144, True, True),
    "step-5": ("chat", True, 65_536, False, True),
    "subq-savant-1.4": ("responses", True, 4_194_304, False, False),
    "subq-savant-1.5": ("responses", True, 4_194_304, False, False),
}


def test_the_models_go_lists_today_are_known() -> None:
    for name, (route, vision, max_output, toggle, temperature) in _NEW.items():
        model = CATALOG[name]
        assert model.route == route, name
        assert model.traits.vision is vision, name
        assert model.traits.max_output_tokens == max_output, name
        assert model.traits.efforts == (), name
        assert model.traits.thinking_toggle is toggle, name
        assert model.traits.temperature is temperature, name


def test_minimax_m3_sees_pictures_and_kimi_k3_writes_a_million_tokens() -> None:
    assert CATALOG["minimax-m3"].traits.vision is True
    assert CATALOG["kimi-k3"].traits.max_output_tokens == 1_048_576


async def test_the_list_of_go_holds_only_models_that_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    listed: JsonObject = {
        "data": [
            {"id": "glm-5.4", "type": "chat"},
            {"id": "jev-1.16", "type": "decision"},
            {"id": "text-embedding-3-small", "type": "embedding"},
            {"id": "a-model-without-a-type"},
        ]
    }

    async def fake_get_json(*_args: object, **_kwargs: object) -> JsonObject:
        return listed

    monkeypatch.setattr(opencode_go, "get_json", fake_get_json)
    # The provider builds an HTTP client, which reads the ambient proxy settings; the test needs none of them.
    for name in (
        "NO_PROXY",
        "no_proxy",
        "HTTP_PROXY",
        "http_proxy",
        "HTTPS_PROXY",
        "https_proxy",
        "ALL_PROXY",
        "all_proxy",
    ):
        monkeypatch.delenv(name, raising=False)
    config = OpenCodeGoConfig(
        base_url="https://opencode.ai/zen/go/v1",
        api_key_env="OPENCODE_API_KEY",
        route_overrides={},
        models_ttl_s=3600.0,
        connect_timeout_s=5.0,
        read_timeout_s=30.0,
        attempts=1,
        max_concurrent=1,
    )
    provider = OpenCodeGoProvider(config, "test-key")
    try:
        infos = await provider.list_models()
    finally:
        await provider.aclose()
    assert [info.id for info in infos] == ["a-model-without-a-type", "glm-5.4"]
