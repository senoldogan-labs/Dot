"""The values of the configuration that would stop the daemon from working are refused when it is read: no run could
start, the scheduler would spin, every call would time out at once, a browser wait would never end, every look at a page
would fail, no request could reach a provider, or a model or a spending cap would name what does not exist."""

import pytest
from pydantic import JsonValue, ValidationError

from dotagent.config import AppConfig, load_default_config
from dotagent.core.types import JsonObject


def _with(path: tuple[str, ...], value: JsonValue) -> JsonObject:
    """The default configuration as read from a file, with the key at ``path`` set to ``value``."""
    data: JsonObject = load_default_config().model_dump(mode="json")
    section: JsonObject = data
    for key in path[:-1]:
        inner = section[key]
        assert isinstance(inner, dict)
        section = inner
    section[path[-1]] = value
    return data


@pytest.mark.parametrize(
    "path",
    [
        ("agent", "parallel_tools"),
        ("agent", "model_call_timeout_s"),
        ("scheduler", "tick_s"),
        ("policy", "approval_timeout_s"),
        ("policy", "parked_hours"),
        ("policy", "permit_hours"),
        ("server", "port"),
        ("providers", "ollama", "max_concurrent"),
        ("providers", "anthropic", "attempts"),
        ("providers", "opencode_go", "read_timeout_s"),
        ("browser", "max_tabs"),
        ("browser", "navigation_attempts"),
        ("browser", "max_batch_steps"),
        ("desktop", "max_batch_steps"),
        ("desktop", "ax_max_nodes"),
        ("desktop", "ax_max_depth"),
        ("desktop", "screenshot_max_edge"),
        ("providers", "ollama", "num_ctx"),
        ("providers", "ollama", "num_ctx_cloud"),
        ("agent", "stall_limit"),
        ("agent", "failure_streak"),
        ("agent", "revisit_window"),
        ("agent", "reminder_every"),
        ("browser", "action_timeout_s"),
        ("agent", "tool_output_chars"),
        ("shell", "login_env_timeout_s"),
        ("shell", "default_timeout_s"),
        ("shell", "max_timeout_s"),
        ("desktop", "ax_timeout_s"),
        ("desktop", "osascript_timeout_s"),
        ("web", "fetch_timeout_s"),
    ],
)
def test_a_number_that_would_stop_the_daemon_is_refused(path: tuple[str, ...]) -> None:
    with pytest.raises(ValidationError) as refused:
        AppConfig.model_validate(_with(path, 0))
    assert [error["loc"] for error in refused.value.errors()] == [path]


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("browser", "viewport_width"), 0),
        (("browser", "viewport_width"), 100_000),
        (("browser", "viewport_height"), 0),
        (("browser", "viewport_height"), 100_000),
        (("browser", "screenshot_quality"), 0),
        (("browser", "screenshot_quality"), 101),
        (("browser", "viewport_margin_px"), -1),
        (("browser", "zoom"), 24),
        (("browser", "zoom"), 501),
    ],
)
def test_a_page_size_or_a_screenshot_quality_chrome_cannot_take_is_refused(path: tuple[str, ...], value: int) -> None:
    """Item 144: a page Chrome cannot open, or a screenshot it cannot take, would fail every run's first look."""
    with pytest.raises(ValidationError) as refused:
        AppConfig.model_validate(_with(path, value))
    assert [error["loc"] for error in refused.value.errors()] == [path]


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("agent", "stall_limit"), 1),
        (("agent", "revisit_window"), 1),
        (("agent", "goal_patience"), -1),
        (("agent", "finish_nudges"), -3),
        (("agent", "keep_recent_tool_results"), -1),
        (("browser", "navigation_attempts"), -1),
        (("browser", "max_batch_steps"), -1),
        (("desktop", "max_batch_steps"), -1),
        (("browser", "settle_quiet_ms"), -1),
        (("desktop", "settle_ms"), -1),
        (("desktop", "jpeg_quality"), 0),
        (("desktop", "jpeg_quality"), 101),
    ],
)
def test_a_count_or_a_wait_below_what_the_loop_can_run_on_is_refused(path: tuple[str, ...], value: int) -> None:
    """Item 558: a try, a batch of steps or a watchdog limit below its floor loaded without a word and then stopped the
    browser, dropped the last step of a batch, or stopped every task run at its third tool step."""
    with pytest.raises(ValidationError) as refused:
        AppConfig.model_validate(_with(path, value))
    assert [error["loc"] for error in refused.value.errors()] == [path]


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("agent", "goal_patience"), 0),
        (("agent", "finish_nudges"), 0),
        (("agent", "failure_streak"), 1),
        (("agent", "stall_limit"), 2),
        (("agent", "revisit_window"), 2),
        (("agent", "keep_recent_screenshots"), 0),
        (("browser", "navigation_attempts"), 1),
        (("browser", "settle_quiet_ms"), 0),
        (("desktop", "jpeg_quality"), 100),
    ],
)
def test_the_floor_of_a_count_is_a_value_that_means_something(path: tuple[str, ...], value: int) -> None:
    """No patience, no nudge, one try: each is a choice the owner may make, and loads."""
    AppConfig.model_validate(_with(path, value))


def test_a_default_shell_timeout_above_the_longest_is_refused() -> None:
    with pytest.raises(ValidationError) as refused:
        AppConfig.model_validate(_with(("shell", "default_timeout_s"), 3600))
    assert [error["loc"] for error in refused.value.errors()] == [("shell",)]


def test_a_model_of_a_provider_neither_built_in_nor_configured_is_refused_by_its_setting() -> None:
    """Item 1949: a lower-case name may be a custom provider's, so the whole configuration says whether one of
    ``[providers.custom]`` has it, and the message names the setting."""
    with pytest.raises(ValidationError) as refused:
        AppConfig.model_validate(_with(("models", "main"), "olama:gpt-oss:20b"))
    assert "models.main names olama:gpt-oss:20b" in str(refused.value)


@pytest.mark.parametrize("site", ["www.example.com", "https://example.com", "Example.com", "example.com/shop"])
def test_a_spending_cap_for_a_site_no_address_matches_is_refused(site: str) -> None:
    """Item 177: a payment step's site is its host in lower case without ``www.``; a cap under another name never
    applied, so its purchases asked although the cap was meant to approve them."""
    caps: JsonValue = {site: {"per_purchase": 50, "per_day": 100}, "example.org": {"per_purchase": 50, "per_day": 100}}
    with pytest.raises(ValidationError) as refused:
        AppConfig.model_validate(_with(("policy", "spend"), caps))
    assert [error["loc"][:3] for error in refused.value.errors()] == [("policy", "spend", site)]
