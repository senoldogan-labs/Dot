"""The flags of ``dotx run`` and ``dotx prune`` as the parser takes and describes them (item 558)."""

import argparse
import hashlib

import pytest

from dotagent.cli import _action_arguments, _models_arguments, build_parser, parse_command
from dotagent.cli_commands import (
    EvalAblateCommand,
    EvalFromRunCommand,
    RunCommand,
    ServiceInstallCommand,
    SkillsLintCommand,
    StatsCommand,
)


def test_stats_takes_the_tool_health_view() -> None:
    command = parse_command(build_parser(), ["stats", "--by", "tool", "--days", "7"])
    assert isinstance(command, StatsCommand)
    assert command.by == "tool"
    assert command.days == 7


def test_eval_from_run_takes_a_run_and_an_out_path() -> None:
    command = parse_command(build_parser(), ["eval", "from-run", "run-799", "--out", "/tmp/eval-draft.md"])
    assert isinstance(command, EvalFromRunCommand)
    assert command.run_id == "run-799"
    assert command.out == "/tmp/eval-draft.md"


def test_skills_lint_takes_the_skills_it_lints() -> None:
    linted = parse_command(build_parser(), ["skills", "lint", "memo", "learned-x"])
    assert isinstance(linted, SkillsLintCommand)
    assert linted.names == ("memo", "learned-x")


def test_eval_ablate_takes_what_it_ablates_and_the_cases() -> None:
    command = parse_command(
        build_parser(), ["eval", "ablate", "--skill", "memo", "--parts", "--case", "real-1", "--case", "owner-2"]
    )
    assert isinstance(command, EvalAblateCommand)
    assert (command.skill, command.note, command.parts, command.cases) == ("memo", None, True, ("real-1", "owner-2"))


def test_a_run_takes_no_campaign_flags(capsys: pytest.CaptureFixture[str]) -> None:
    """Item 2309 removed campaigns: ``--standing`` and ``--browser`` are no flags of ``dotx run`` any more."""
    for flags in (["--standing"], ["--browser", "own"]):
        with pytest.raises(SystemExit):
            parse_command(build_parser(), ["run", *flags, "tidy the downloads"])
        assert "unrecognized arguments" in capsys.readouterr().err
    assert isinstance(parse_command(build_parser(), ["run", "tidy the downloads"]), RunCommand)


def test_service_install_takes_the_launcher_the_desktop_app_carries() -> None:
    """Item 575: ``--launcher`` names the prebuilt program for Dot.app; left out, it is none (and DOT_APP_LAUNCHER, or
    clang, decides)."""
    named = parse_command(build_parser(), ["service", "install", "--launcher", "/Applications/Dot.app/launcher"])
    assert isinstance(named, ServiceInstallCommand) and named.launcher == "/Applications/Dot.app/launcher"
    plain = parse_command(build_parser(), ["service", "install"])
    assert isinstance(plain, ServiceInstallCommand) and plain.launcher is None


def test_the_help_of_prune_names_everything_that_apply_deletes(capsys: pytest.CaptureFixture[str]) -> None:
    """An owner who reads ``--help`` to free screenshot space must see that the timelines of old runs and the journals
    that ``dotx undo`` takes changes back from go too."""
    with pytest.raises(SystemExit):
        build_parser().parse_args(["prune", "--help"])
    said: str = " ".join(capsys.readouterr().out.split())
    for part in ("events", "retention_days", "screenshot", "undo_keep_days", "no longer be taken back", "free space"):
        assert part in said, part


def test_models_arguments_folds_profile_and_provider_without_mutating() -> None:
    profile_raw: dict[str, object] = {"name": "models", "models_action": "profile", "model": "openai:gpt-5.5"}
    assert _models_arguments(profile_raw) == {"name": "models-profile", "model": "openai:gpt-5.5"}
    assert profile_raw == {"name": "models", "models_action": "profile", "model": "openai:gpt-5.5"}

    provider_raw: dict[str, object] = {"name": "models", "models_action": "openai"}
    assert _models_arguments(provider_raw) == {"name": "models", "provider": "openai"}
    assert provider_raw == {"name": "models", "models_action": "openai"}

    other_raw: dict[str, object] = {"name": "doctor", "models_action": None}
    assert _models_arguments(other_raw) == {"name": "doctor"}
    assert other_raw == {"name": "doctor", "models_action": None}


def test_every_command_help_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3121: the command builders keep every parser's ``--help`` text byte-identical to the parser before the
    split."""
    monkeypatch.setenv("COLUMNS", "80")
    texts: list[str] = []

    def collect(parser: argparse.ArgumentParser, path: str) -> None:
        texts.append(f"{path}\n{parser.format_help()}")
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                for name, child in action.choices.items():
                    collect(child, f"{path} {name}".strip())

    collect(build_parser(), "")
    assert len(texts) == 119
    assert hashlib.sha256("\n".join(texts).encode()).hexdigest() == (
        "172aa5dfb597a247e186ed84911db5f2eb4df5881fd1426b1e1b9cbc065cf27d"
    )


def test_action_arguments_folds_family_actions_and_drops_action_keys_without_mutating() -> None:
    raw: dict[str, object] = {"name": "auth", "auth_action": "set", "replay_action": None, "key": "OPENAI_API_KEY"}
    assert _action_arguments(raw) == {"name": "auth-set", "key": "OPENAI_API_KEY"}
    assert raw == {"name": "auth", "auth_action": "set", "replay_action": None, "key": "OPENAI_API_KEY"}

    plain: dict[str, object] = {"name": "doctor", "auth_action": None, "autonomy_action": None}
    assert _action_arguments(plain) == {"name": "doctor"}
    assert plain == {"name": "doctor", "auth_action": None, "autonomy_action": None}
