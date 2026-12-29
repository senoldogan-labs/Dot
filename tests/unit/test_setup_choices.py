"""What ``dotx setup`` leaves in the config for the parts of Dot that follow its model choice (item 558): the model
chosen is the one model of every task (item 2725), a model that answers only as its own agent (one of Zen's free
models) cannot be it, and the models of another provider on a Mac whose Ollama does not serve the embedding model
switch the notes to be found by their words, unless the owner chose their embedder already. Ollama's answer is the
argument of these functions, so no server is asked."""

import socket
from pathlib import Path

import pytest

from dotagent import cli_setup
from dotagent.config import AppConfig, load_config
from dotagent.core.errors import ConfigError
from dotagent.llm.router import ModelRef


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    return tmp_path


def _closed_port() -> int:
    """A port of this Mac nothing listens on."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_the_model_chosen_in_setup_is_the_one_model_of_every_task_and_the_rest_of_the_file_stays(home: Path) -> None:
    path: Path = home / "config.toml"
    path.write_text('[models]\nmain = "ollama:old"  # mine\nstandby = ["openai:gpt-5.5-mini"]\n', encoding="utf-8")
    ref: ModelRef = ModelRef(provider="openai", model="gpt-5.5")
    cli_setup._write_models(ref)
    models = load_config(path).models
    assert models.main == ref.label and models.standby == ["openai:gpt-5.5-mini"]
    assert "# mine" in path.read_text(encoding="utf-8")


def test_a_model_that_answers_only_as_its_own_agent_cannot_be_the_model_of_dots_own_work(home: Path) -> None:
    ref: ModelRef = ModelRef(provider="opencode", model="big-pickle")
    with pytest.raises(ConfigError, match="cannot do Dot's own work"):
        cli_setup._write_models(ref)
    assert not (home / "config.toml").exists()
    # The Claude plan answers a single question (a summary, a check), so its model can be the one.
    cli_setup._write_models(ModelRef(provider="claude_code", model="sonnet"))
    assert load_config(home / "config.toml").models.main == "claude_code:sonnet"


def _config(home: Path, text: str) -> AppConfig:
    """The config file with ``text`` in it, read as Dot reads it."""
    (home / "config.toml").write_text(text, encoding="utf-8")
    return load_config(home / "config.toml")


def _file(home: Path) -> str:
    return (home / "config.toml").read_text(encoding="utf-8")


_WITH_OLLAMA: str = '[models]\nmain = "openai:gpt-5.5"\n\n[memory]\nembed_provider = "ollama"\n'


async def test_setup_says_that_dot_fetches_the_notes_model_and_asks_no_ollama(home: Path) -> None:
    config: AppConfig = _config(home, '[models]\nmain = "openai:gpt-5.5"\n')
    said: str | None = await cli_setup._keep_notes_working(config, "openai", None)
    assert said is not None and "574 MB from huggingface.co" in said
    assert load_config(home / "config.toml").memory.embed_enabled


async def test_the_notes_are_found_by_their_words_where_this_mac_has_no_embedder(home: Path) -> None:
    config: AppConfig = _config(home, _WITH_OLLAMA)
    assert config.memory.embed_enabled and config.memory.embed_provider == "ollama"
    said: str | None = await cli_setup._keep_notes_working(config, "openai", None)
    assert said is not None and "no Ollama answers on this Mac" in said and "embed_enabled = false" in said
    assert not load_config(home / "config.toml").memory.embed_enabled
    # Ollama answers without the embedding model: its name is in the way back.
    config = _config(home, _WITH_OLLAMA)
    said = await cli_setup._keep_notes_working(config, "anthropic", ("llama3:8b",))
    assert said is not None and "Ollama has no bge-m3" in said and "ollama pull bge-m3" in said
    assert not load_config(home / "config.toml").memory.embed_enabled


async def test_the_notes_stay_with_ollama_where_it_serves_them_or_the_models_are_its_own(home: Path) -> None:
    config: AppConfig = _config(home, _WITH_OLLAMA)
    for provider, installed in (("openai", ("bge-m3:latest",)), ("ollama", None)):
        assert await cli_setup._keep_notes_working(config, provider, installed) is None
    assert load_config(home / "config.toml").memory.embed_enabled


async def test_an_embedder_the_owner_chose_is_left_as_it_is(home: Path) -> None:
    for memory in ('embed_provider = "openai"\nembed_model = "text-embedding-3-small"\n', "embed_enabled = false\n"):
        text: str = f'[models]\nmain = "openai:gpt-5.5"\n\n[memory]\n{memory}'
        config: AppConfig = _config(home, text)
        assert await cli_setup._keep_notes_working(config, "openai", None) is None
        assert _file(home) == text


async def test_an_ollama_that_does_not_answer_is_none(home: Path) -> None:
    # The key is one no source has, so that no key of the owner is looked for or sent.
    ollama: str = f'base_url = "http://127.0.0.1:{_closed_port()}"\napi_key_env = "DOT_TEST_SURELY_UNSET_SECRET"\n'
    config: AppConfig = _config(home, f"[providers.ollama]\n{ollama}")
    assert await cli_setup._ollama_models(config) is None
