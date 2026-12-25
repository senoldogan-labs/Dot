"""A configuration that fails validation says which settings and why: a key this version of Dot does not have is named
as one a newer Dot may add, so that a daemon of an older checkout refusing the file of a newer one reads like that."""

from pathlib import Path

import pytest

from dotagent.config import load_config, load_default_config
from dotagent.core.errors import ConfigError


def _refused(tmp_path: Path, text: str) -> ConfigError:
    path: Path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError) as refused:
        load_config(path)
    assert refused.value.context["path"] == str(path)
    return refused.value


def test_a_key_the_schema_does_not_have_is_named_as_one_a_newer_dot_may_add(tmp_path: Path) -> None:
    error: ConfigError = _refused(tmp_path, '[web]\nsearxng_urls = "http://127.0.0.1:8888"\n')
    assert error.message == (
        "configuration failed validation: web.searxng_urls is not a setting this version of Dot knows "
        "(a newer Dot may add it)"
    )
    assert "extra_forbidden" in str(error.context["errors"])


def test_the_seven_campaign_keys_an_older_file_sets_are_ignored_and_named_in_one_log_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2661: an older ``config.toml`` that still sets the campaign keys loads, and one log line names them."""
    seen: list[tuple[str, object]] = []

    def info(event: str, **kwargs: object) -> None:
        seen.append((event, kwargs.get("keys")))

    monkeypatch.setattr("dotagent.config.log.info", info)
    path: Path = tmp_path / "config.toml"
    path.write_text(
        "\n".join(
            (
                "[agent]",
                "goal_patience = 2",
                "campaign_gap_minutes = 60",
                "campaign_wait_hours = 24",
                "campaign_patience_sessions = 3",
                "campaign_max_sessions = 0",
                "campaign_failed_sessions = 3",
                'campaign_browser = "attach"',
                "",
                "[judge]",
                "draft_check_threshold = 0.5",
                "",
            )
        ),
        encoding="utf-8",
    )
    loaded = load_config(path)
    assert loaded.agent.goal_patience == 2
    assert "campaign_gap_minutes" not in type(loaded.agent).model_fields
    assert "draft_check_threshold" not in type(loaded.judge).model_fields
    assert seen == [
        (
            "config_ignored_removed_keys",
            (
                "agent.campaign_gap_minutes",
                "agent.campaign_wait_hours",
                "agent.campaign_patience_sessions",
                "agent.campaign_max_sessions",
                "agent.campaign_failed_sessions",
                "agent.campaign_browser",
                "judge.draft_check_threshold",
            ),
        )
    ]


def test_the_introduced_key_an_older_file_has_under_assistant_is_ignored_and_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2733: the first conversation is gone, and with it ``[assistant] introduced``: a file that still sets it
    loads, the owner's name beside it is kept, and one log line names the key."""
    seen: list[tuple[str, object]] = []

    def info(event: str, **kwargs: object) -> None:
        seen.append((event, kwargs.get("keys")))

    monkeypatch.setattr("dotagent.config.log.info", info)
    path: Path = tmp_path / "config.toml"
    path.write_text('[assistant]\nname = "Miro"\nowner = "Ada"\nintroduced = true\n', encoding="utf-8")
    loaded = load_config(path)
    assert (loaded.assistant.name, loaded.assistant.owner) == ("Miro", "Ada")
    assert "introduced" not in type(loaded.assistant).model_fields
    assert seen == [("config_ignored_removed_keys", ("assistant.introduced",))]


def test_the_budget_table_an_older_dot_wrote_is_ignored_and_named_in_one_log_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2732: an older ``config.toml`` that still has the caps of ``[budget]`` loads, and one log line names it."""
    seen: list[tuple[str, object]] = []

    def info(event: str, **kwargs: object) -> None:
        seen.append((event, kwargs.get("keys")))

    monkeypatch.setattr("dotagent.config.log.info", info)
    path: Path = tmp_path / "config.toml"
    path.write_text("[agent]\ngoal_patience = 2\n\n[budget]\nrun_tokens = 7000000\nday_tokens = 0\n", encoding="utf-8")
    loaded = load_config(path)
    assert loaded.agent.goal_patience == 2
    assert not hasattr(loaded, "budget")
    assert seen == [("config_ignored_removed_keys", ("budget",))]


def test_the_meetings_table_an_older_file_has_is_ignored_and_named_in_one_log_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2712: Dot no longer joins meetings, and a ``config.toml`` that still has the ``[meetings]`` table loads,
    where a daemon that read it would otherwise refuse to start; the table is dropped and one log line names it."""
    seen: list[tuple[str, object]] = []

    def info(event: str, **kwargs: object) -> None:
        seen.append((event, kwargs.get("keys")))

    monkeypatch.setattr("dotagent.config.log.info", info)
    path: Path = tmp_path / "config.toml"
    path.write_text(
        '[agent]\ngoal_patience = 2\n\n[meetings]\nname = "Dot"\nanswers = false\nkeep_days = 3\n', encoding="utf-8"
    )
    loaded = load_config(path)
    assert loaded.agent.goal_patience == 2
    assert not hasattr(loaded, "meetings")
    assert seen == [("config_ignored_removed_keys", ("meetings",))]


def test_the_mac_apps_table_an_older_file_has_is_ignored_and_named_in_one_log_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3851: the Mac app is gone, and a ``config.toml`` that still has its ``[desktop_app]`` table loads."""
    seen: list[tuple[str, object]] = []

    def info(event: str, **kwargs: object) -> None:
        seen.append((event, kwargs.get("keys")))

    monkeypatch.setattr("dotagent.config.log.info", info)
    path: Path = tmp_path / "config.toml"
    path.write_text(
        '[agent]\ngoal_patience = 2\n\n[desktop_app]\nstart_at_login = false\nlanguage = "tr"\n', encoding="utf-8"
    )
    loaded = load_config(path)
    assert loaded.agent.goal_patience == 2
    assert not hasattr(loaded, "desktop_app")
    assert seen == [("config_ignored_removed_keys", ("desktop_app",))]


def test_the_settings_of_the_web_interface_are_ignored_and_named_in_one_log_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Items 3853 and 3924: the web interface is gone, and a ``config.toml`` that still has its ``[snapshots]`` and
    ``[notify]`` tables or ``[channels] links`` loads."""
    seen: list[tuple[str, object]] = []

    def info(event: str, **kwargs: object) -> None:
        seen.append((event, kwargs.get("keys")))

    monkeypatch.setattr("dotagent.config.log.info", info)
    path: Path = tmp_path / "config.toml"
    path.write_text(
        "[agent]\ngoal_patience = 2\n\n[snapshots]\nenabled = true\n\n"
        '[notify]\nweb_push = true\n\n[channels]\nlinks = "tailnet"\n',
        encoding="utf-8",
    )
    loaded = load_config(path)
    assert loaded.agent.goal_patience == 2
    assert not hasattr(loaded, "snapshots")
    assert not hasattr(loaded.channels, "links")
    assert seen == [("config_ignored_removed_keys", ("snapshots", "notify", "channels.links"))]


def test_the_context_sizes_an_older_file_sets_are_ignored_and_named_in_one_log_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2729: every model has one context, so an older ``config.toml`` that still chooses a context size, gives a
    custom model a window or shares the notes' budget out of the window loads, and one log line names those keys."""
    seen: list[tuple[str, object]] = []

    def info(event: str, **kwargs: object) -> None:
        seen.append((event, kwargs.get("keys")))

    monkeypatch.setattr("dotagent.config.log.info", info)
    path: Path = tmp_path / "config.toml"
    path.write_text(
        "\n".join(
            (
                "[agent]",
                'context_tokens = "most"',
                "context_most_tokens = 200000",
                "",
                "[memory]",
                "inject_tokens = 1200",
                "inject_share = 0.02",
                "",
                "[models.context]",
                '"openai:gpt-5.5" = 300000',
                "",
                "[providers.custom.groq]",
                'base_url = "https://api.groq.com/openai/v1"',
                'protocol = "chat"',
                'api_key_env = "DOT_CUSTOM_GROQ_API_KEY"',
                'models = [{ id = "llama-4-scout", context = 131072 }]',
                "",
            )
        ),
        encoding="utf-8",
    )
    loaded = load_config(path)
    assert loaded.memory.inject_tokens == 1200
    assert [model.id for model in loaded.providers.custom["groq"].models] == ["llama-4-scout"]
    assert seen == [
        (
            "config_ignored_removed_keys",
            (
                "agent.context_tokens",
                "agent.context_most_tokens",
                "models.context",
                "memory.inject_share",
                "providers.custom.groq.models.context",
            ),
        )
    ]


def test_the_table_of_trading_an_older_dot_wrote_says_to_delete_it(tmp_path: Path) -> None:
    error: ConfigError = _refused(tmp_path, '[trading]\nmode = "off"\n')
    assert error.message == (
        "configuration failed validation: trading is a table of an older Dot: Dot no longer trades (item 1286): "
        "delete the [trading] table from config.toml"
    )


def test_another_error_is_named_by_its_path_and_a_long_list_is_cut(tmp_path: Path) -> None:
    assert _refused(tmp_path, "[server]\nport = 0\n").message.startswith(
        "configuration failed validation: server.port: "
    )
    many: ConfigError = _refused(tmp_path, "".join(f"setting_{number} = 1\n" for number in range(7)))
    assert many.message.count(" is not a setting this version of Dot knows") == 5
    assert many.message.endswith("; and 2 more")


def test_the_messages_of_progress_are_steps_or_off_and_any_other_word_is_refused_by_the_name_of_the_setting(
    tmp_path: Path,
) -> None:
    """``[channels] progress`` (item 618): on by default, and off with the one word that says so."""
    assert load_default_config().channels.progress == "steps"
    off: Path = tmp_path / "off.toml"
    off.write_text('[channels]\nprogress = "off"\n', encoding="utf-8")
    assert load_config(off).channels.progress == "off" and load_config(off).channels.imessage is False
    error: ConfigError = _refused(tmp_path, '[channels]\nprogress = "sometimes"\n')
    assert error.message.startswith("configuration failed validation: channels.progress: ")


def test_a_file_that_is_not_utf8_text_is_named_and_not_a_traceback(tmp_path: Path) -> None:
    """Item 1238: a ``config.toml`` with bytes that are no UTF-8 raised a bare ``UnicodeDecodeError``, which the daemon
    and ``dotx`` show as a traceback that names neither the file nor the place."""
    path: Path = tmp_path / "config.toml"
    path.write_bytes(b'[agent]\nname = "\xff"\n')
    with pytest.raises(ConfigError, match="not UTF-8 text") as refused:
        load_config(path)
    assert refused.value.context["path"] == str(path)


def test_the_browser_settings_of_a_file_that_is_not_utf8_text_are_refused_by_name(tmp_path: Path) -> None:
    """The pre-push review of item 1238: ``browser_values`` read the file as ``_edit_all`` does but let the bare
    ``UnicodeDecodeError`` through."""
    from dotagent.config_edit import browser_values

    path: Path = tmp_path / "config.toml"
    path.write_bytes(b'[browser]\nzoom = "\xff"\n')
    with pytest.raises(ConfigError, match="not UTF-8 text"):
        browser_values(path, ("zoom",))


def test_the_configuration_page_names_every_removed_table_and_key_a_file_may_still_hold() -> None:
    from dotagent.config import _IGNORED_TABLES, _REMOVED_KEYS, _REMOVED_TABLES

    page: str = (Path(__file__).resolve().parents[2] / "docs" / "configuration.md").read_text(encoding="utf-8")
    for table in (*_IGNORED_TABLES, *_REMOVED_TABLES, *(table for table, _ in _REMOVED_KEYS)):
        assert f"[{table}]" in page, table
    assert "Seven keys left from campaigns" not in page


def test_an_unchanged_file_is_not_read_again_and_a_callers_edit_does_not_stick(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4170: Dot Pair asks every third second, and each ask read the whole file. The last answer is kept by
    the file's identity, so an unchanged file is parsed once; AppConfig holds lists and tables a caller could
    change in place, so each caller gets its own copy of that answer."""
    import dotagent.config as config_module

    reads: list[Path] = []
    real_read = config_module._read_toml

    def counting_read(path: Path) -> object:
        reads.append(path)
        return real_read(path)

    monkeypatch.setattr(config_module, "_read_toml", counting_read)
    path: Path = tmp_path / "config.toml"
    path.write_text('[server]\nreach = ["one.example"]\n', encoding="utf-8")
    first = load_config(path)
    first.server.reach.append("caller.example")
    second = load_config(path)
    third = load_config(path)
    assert reads == [path]
    assert second.server.reach == ["one.example"]
    assert third.server.reach == ["one.example"]
    assert second is not third


def test_the_ignored_keys_are_told_once_for_the_same_set_even_when_the_file_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4170: the same old keys were told about a thousand times an hour. They are told once per process for
    the same set of keys, even when another setting in the file changes and the file is read again."""
    seen: list[tuple[str, object]] = []

    def info(event: str, **kwargs: object) -> None:
        seen.append((event, kwargs.get("keys")))

    monkeypatch.setattr("dotagent.config.log.info", info)
    path: Path = tmp_path / "config.toml"
    path.write_text(
        '[agent]\ngoal_patience = 2\n\n[budget]\nrun_tokens = 1\n\n[meetings]\nname = "Dot"\n', encoding="utf-8"
    )
    assert load_config(path).agent.goal_patience == 2
    path.write_text(
        '[agent]\ngoal_patience = 3  # changed\n\n[budget]\nrun_tokens = 1\n\n[meetings]\nname = "Dot"\n',
        encoding="utf-8",
    )
    assert load_config(path).agent.goal_patience == 3
    assert load_config(path).agent.goal_patience == 3
    assert seen == [("config_ignored_removed_keys", ("budget", "meetings"))]


def test_a_file_written_twice_within_the_same_second_is_read_both_times(tmp_path: Path) -> None:
    """Item 4170: keeping the last answer must not keep a stale one. Two writes back to back, inside the same
    second, are both seen at the very next read."""
    path: Path = tmp_path / "config.toml"
    path.write_text('[server]\nreach = ["one.example"]\n', encoding="utf-8")
    assert load_config(path).server.reach == ["one.example"]
    path.write_text('[server]\nreach = ["two.example", "three.example"]\n', encoding="utf-8")
    assert load_config(path).server.reach == ["two.example", "three.example"]
    path.write_text('[server]\nreach = ["four.example"]\n', encoding="utf-8")
    assert load_config(path).server.reach == ["four.example"]
