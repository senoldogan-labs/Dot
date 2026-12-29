"""``dotx setup``: what this Mac has for Dot, the model Dot runs on with the key of its provider, and the service that
keeps Dot running. Flags give each step, for a setup without a terminal; in a terminal what they leave out is asked."""

import asyncio
import os
import sys
from collections.abc import Sequence

from dotagent.cli_commands import AuthSetCommand, Command, ServiceInstallCommand, SetupCommand
from dotagent.cli_daemon import cmd_service_install
from dotagent.cli_doctor import check_line
from dotagent.cli_models import cmd_auth_set
from dotagent.cli_ui import read_line
from dotagent.config import AppConfig, EmbedProvider, MemoryConfig, load_user_config
from dotagent.config_edit import set_default_model, set_embeddings
from dotagent.core.errors import ConfigError, DotError, InvalidValueError, MissingSecretError
from dotagent.core.paths import config_path, models_dir
from dotagent.core.types import FrozenModel
from dotagent.doctor import CheckResult, model_is_installed, setup_checks
from dotagent.llm.calls import log_model_call
from dotagent.llm.ollama import OllamaProvider
from dotagent.llm.router import ModelRef, ModelRouter, parse_model_ref
from dotagent.llm.types import WHOLE_RUN_AGENTS, ChatProvider, ModelInfo, answers_single_question
from dotagent.memory.embedder import embeds_with
from dotagent.memory.own_model import DOWNLOAD_MB, files_ready
from dotagent.secrets import resolve_secret


class ProviderChoice(FrozenModel):
    """A provider as the setup offers it: its id, the name people know it by and what its models need."""

    provider: str
    label: str
    needs: str


# The providers in the order the setup offers them.
CHOICES: tuple[ProviderChoice, ...] = (
    ProviderChoice(provider="ollama", label="Ollama", needs="local models, and cloud models with an Ollama account"),
    ProviderChoice(provider="openai", label="OpenAI", needs="an OpenAI API key"),
    ProviderChoice(provider="anthropic", label="Anthropic", needs="an Anthropic API key (the Claude models)"),
    ProviderChoice(provider="opencode_go", label="OpenCode Go", needs="an OpenCode Go API key"),
    ProviderChoice(provider="openrouter", label="OpenRouter", needs="an OpenRouter API key (the models of many labs)"),
    ProviderChoice(
        provider="google",
        label="Google",
        needs="a Google AI Studio API key (the Gemini models, free within their daily limits)",
    ),
)


def _key_name(config: AppConfig, provider: str) -> str | None:
    """The variable that holds the API key of ``provider``'s models, or ``None`` when they need none: Ollama's server
    runs them."""
    match provider:
        case "openai":
            return config.providers.openai.api_key_env
        case "anthropic":
            return config.providers.anthropic.api_key_env
        case "opencode_go":
            return config.providers.opencode_go.api_key_env
        case "openrouter":
            return config.providers.openrouter.api_key_env
        case "google":
            return config.providers.google.api_key_env
        case _:
            return None


def _unread_fix(provider: str) -> str:
    """What to do when ``provider`` lists no models."""
    match provider:
        case "ollama":
            return "install Ollama (ollama.com) and open it, then run 'dotx setup' again"
        case _:
            return "check the network and the key; 'dotx setup --key-stdin' stores another key"


def _unlisted_fix(ref: ModelRef) -> str:
    """What to do when ``ref``'s provider does not list it."""
    if ref.provider == "ollama":
        return f"pull it first: ollama pull {ref.model} (a cloud model needs 'ollama signin' once)"
    return f"'dotx models {ref.provider}' lists the models it serves"


def _toolless_fix(provider: str) -> str:
    """What to do when the model chosen, or every model ``provider`` lists, cannot call tools."""
    marked: str = f"'dotx models {provider}' shows [tools] beside each model that calls them"
    if provider == "ollama":
        return f"pull one that does: ollama pull MODEL (a cloud model needs 'ollama signin' once); {marked}"
    return marked


async def _ask(prompt: str) -> str:
    """The line typed at ``prompt``; Ctrl-C stops the wait at once (:func:`dotagent.cli_ui.read_line`)."""
    answer: str | None = await read_line(prompt)
    if answer is None:
        raise ConfigError("the terminal closed before an answer", {"prompt": prompt})
    return answer.strip()


async def _pick(question: str, options: Sequence[str], suggested: int) -> int:
    """The index of the option whose number the person types; Enter takes ``suggested``."""
    sys.stdout.write(f"\n{question}\n")
    for number, option in enumerate(options, start=1):
        sys.stdout.write(f"  {number}. {option}\n")
    while True:
        answer: str = await _ask(f"Number [{suggested + 1}]: ")
        if answer == "":
            return suggested
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return int(answer) - 1
        sys.stdout.write(f"Type a number from 1 to {len(options)}.\n")


async def _listed(config: AppConfig, provider: str) -> tuple[ModelInfo, ...]:
    """The models ``provider`` lists to its key."""
    router: ModelRouter = ModelRouter(config, log_model_call, os.environ)
    try:
        return await (await router.provider(provider)).list_models()
    except DotError as exc:
        raise ConfigError(
            f"the models of {provider} could not be listed: {exc.message}",
            {**exc.context, "provider": provider, "fix": _unread_fix(provider)},
        ) from exc
    finally:
        await router.aclose()


def _served(ref: ModelRef, listed: Sequence[ModelInfo]) -> ModelInfo:
    """The model ``ref`` names among those its provider ``listed``; a run needs one that can call tools."""
    found: ModelInfo | None = next((info for info in listed if info.id == ref.model), None)
    if found is None:
        raise ConfigError(
            f"{ref.provider} does not list {ref.model}",
            {"model": ref.label, "listed": len(listed), "fix": _unlisted_fix(ref)},
        )
    if not found.tools:
        raise ConfigError(
            "a run needs a model that can call tools", {"model": ref.label, "fix": _toolless_fix(ref.provider)}
        )
    return found


def _refuse_whole_run_agent(provider: str, label: str) -> None:
    """Refuse ``label``, a model or a provider, when it answers only as its own agent: one of Zen's free models answers
    only as OpenCode's own agent, so no single call of Dot's (a summary, a review) can use it, and it cannot be the main
    model (item 2725)."""
    if not answers_single_question(provider):
        raise ConfigError(
            f"{label} answers only as {WHOLE_RUN_AGENTS[provider]}, so it cannot do Dot's own work",
            {"model": label, "fix": "choose another model, and pick this one in the message box for a task"},
        )


def _write_models(ref: ModelRef) -> None:
    """Make ``ref`` the model new chats start on, and the model of Dot's own work (item 2725: one model for every
    task); one that answers only as its own agent is refused (:func:`_refuse_whole_run_agent`)."""
    _refuse_whole_run_agent(ref.provider, ref.label)
    set_default_model(config_path(), ref.label)


# The embedding model to name when the notes are to be embedded by OpenAI instead.
_OPENAI_EMBEDDER: str = "text-embedding-3-small"


async def _ollama_models(config: AppConfig) -> tuple[str, ...] | None:
    """The names of the models the Ollama server on this Mac has, or ``None`` when none answers (item 558)."""
    router: ModelRouter = ModelRouter(config, log_model_call, os.environ)
    try:
        provider: ChatProvider = await router.provider("ollama")
        return await provider.installed_names() if isinstance(provider, OllamaProvider) else None
    except DotError:
        return None
    finally:
        await router.aclose()


async def _keep_notes_working(config: AppConfig, provider: str, ollama: tuple[str, ...] | None) -> str | None:
    """Notes are embedded by Dot's own model, which the daemon fetches once: say so before it does (item 4420). Where
    Ollama embeds them (an Intel Mac, or the config says so), nothing moves them
    when that server is not there (item 558): with the models of another provider on a Mac whose Ollama does not
    answer, or has not the embedding model, ``dotx doctor`` would fail and every run would wait out the embedder and
    warn. Switch the embeddings off there, so that the notes are found by their words alone, and say so; the other
    ways are the person's to choose (OpenAI's embedder is sent the text of every note). ``ollama`` is what
    :func:`_ollama_models` found. The lines to print, ``None`` when there is nothing to say."""
    memory: MemoryConfig = config.memory
    who: EmbedProvider = embeds_with(memory)
    if memory.embed_enabled and who == "builtin" and not await asyncio.to_thread(files_ready, models_dir()):
        return (
            "\nNotes\n  found by meaning with a model that runs on this Mac: Dot fetches it once, as it starts "
            f"({DOWNLOAD_MB} MB from huggingface.co).\n  Until then they are found by their words alone, and always "
            "with [memory] embed_enabled = false.\n"
        )
    if provider == "ollama" or not memory.embed_enabled or who != "ollama":
        return None
    if ollama is not None and model_is_installed(ollama, memory.embed_model):
        return None
    await asyncio.to_thread(set_embeddings, config_path(), False)
    why: str = "no Ollama answers on this Mac" if ollama is None else f"Ollama has no {memory.embed_model}"
    return (
        f"\nNotes\n  found by their words alone: {why} ([memory] embed_enabled = false).\n"
        f"  To find them by meaning as well, run Ollama with 'ollama pull {memory.embed_model}' and set "
        f'embed_enabled = true, or set embed_provider = "openai" and embed_model = "{_OPENAI_EMBEDDER}" '
        "(OpenAI is then sent the text of every note and search).\n"
    )


async def _choose_provider(asked: ModelRef | None) -> str:
    """The provider of the model asked for, or the one the person picks."""
    if asked is not None:
        return asked.provider
    options: list[str] = [f"{choice.label}: {choice.needs}" for choice in CHOICES]
    return CHOICES[await _pick("Which models should Dot run on?", options, 0)].provider


async def _keep_key(name: str) -> None:
    """The API key ``name`` as it is set, or, while it is set nowhere, the one the terminal asks for, stored in Dot's
    ``.env`` file as ``dotx auth set`` stores it."""
    if await asyncio.to_thread(resolve_secret, name) is not None:
        sys.stdout.write(f"{name} is set and kept; 'dotx auth set {name}' replaces it.\n")
        return
    if not sys.stdin.isatty():
        raise MissingSecretError(
            "the provider's API key is not set",
            {"name": name, "fix": f"pipe it in with --key-stdin, or run: dotx auth set {name}"},
        )
    await cmd_auth_set(AuthSetCommand(name="auth-set", key=name))


async def _choose_model(config: AppConfig, provider: str, asked: ModelRef | None) -> ModelInfo:
    """The model asked for, which ``provider`` must list and which must call tools, or the one the person picks among
    those it lists that do; Enter takes the configured main model when it is one of them."""
    listed: tuple[ModelInfo, ...] = await _listed(config, provider)
    if asked is not None:
        return _served(asked, listed)
    usable: list[ModelInfo] = [info for info in listed if info.tools]
    if not usable:
        raise ConfigError(
            f"{provider} lists no model that can call tools", {"listed": len(listed), "fix": _toolless_fix(provider)}
        )
    refs: list[str] = [f"{provider}:{info.id}" for info in usable]
    suggested: int = refs.index(config.models.main) if config.models.main in refs else 0
    return usable[await _pick("Which model should new chats start on?", [info.id for info in usable], suggested)]


async def cmd_setup(command: SetupCommand) -> int:
    asked: ModelRef | None = None if command.model is None else parse_model_ref(command.model)
    if asked is None and not sys.stdin.isatty():
        raise ConfigError("no model was chosen", {"fix": "choose one with --model provider:model"})
    sys.stdout.write("This Mac\n")
    rows: list[CheckResult] = await asyncio.to_thread(setup_checks, not command.no_service)
    for row in rows:
        sys.stdout.write(f"  {check_line(row)}")
    if any(not row.ok and row.required for row in rows):
        sys.stdout.write("Fix what is marked FAIL, then run 'dotx setup' again.\n")
        return 1
    config: AppConfig = load_user_config()
    provider: str = await _choose_provider(asked)
    # Before a key is kept or a model listed: none of the provider's models could be the main model.
    _refuse_whole_run_agent(provider, provider if asked is None else asked.label)
    key: str | None = _key_name(config, provider)
    if key is None and command.key_stdin:
        raise ConfigError("the models of this provider need no key", {"provider": provider, "flag": "--key-stdin"})
    if key is not None and command.key_stdin:
        await cmd_auth_set(AuthSetCommand(name="auth-set", key=key))
    elif key is not None:
        await _keep_key(key)
    info: ModelInfo = await _choose_model(config, provider, asked)
    ref: ModelRef = ModelRef(provider=provider, model=info.id)
    await asyncio.to_thread(_write_models, ref)
    ollama: tuple[str, ...] | None = None if provider == "ollama" else await _ollama_models(config)
    sys.stdout.write(f"\nModels\n  main      {ref.label}\n")
    notes: str | None = await _keep_notes_working(config, provider, ollama)
    if notes is not None:
        sys.stdout.write(notes)
    if command.no_service:
        sys.stdout.write(
            "\nThe service is left as it is. Start Dot with 'dotx daemon' (in this terminal) or 'dotx service install' "
            "(in the background, from every login), then pair your iPhone with Dot Pair. A daemon that already runs "
            "keeps its models until it starts again.\n"
        )
        return 0
    sys.stdout.write("\nService\n")
    return await cmd_service_install(ServiceInstallCommand(name="service-install"))


async def dispatch(command: Command) -> int:
    """Carry out one of this module's commands."""
    match command:
        case SetupCommand():
            return await cmd_setup(command)
        case _:
            raise InvalidValueError("not a command of this module", {"name": command.name})
