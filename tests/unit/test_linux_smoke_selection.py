"""The Linux smoke exclusions name existing tests and keep mixed modules precise."""

import ast
import sys
from pathlib import Path

import pytest
from tests.smoke.linux_smoke import (
    MACOS_IMPORTS,
    MACOS_TESTS,
    _linux_folder_path,
    _linux_opened_path,
    install_linux_smoke_stand_ins,
    macos_test_reason,
)

from dotagent.policy.sandbox import SANDBOX_EXEC, build_sandbox

_SMOKE = Path(__file__).resolve().parents[1] / "smoke"


def test_linux_smoke_exclusions_name_existing_cases_and_reasons() -> None:
    for name, reason in MACOS_IMPORTS.items():
        assert (_SMOKE / name).is_file()
        assert reason.strip()
    for node, reason in MACOS_TESTS.items():
        file, _, test = node.partition("::")
        module = ast.parse((_SMOKE / file).read_text(encoding="utf-8"))
        assert reason.strip()
        if test:
            assert test.split("[", 1)[0] in {
                found.name for found in ast.walk(module) if isinstance(found, (ast.FunctionDef, ast.AsyncFunctionDef))
            }, node


def test_a_native_case_does_not_skip_its_portable_neighbors() -> None:
    native = "tests/smoke/test_draft_sending.py::test_the_scripts_compile[mail]"
    assert macos_test_reason(native) == "macOS osacompile"
    assert macos_test_reason("tests/smoke/test_draft_sending.py::test_some_other_case") is None
    assert macos_test_reason(native.replace("/smoke/", "/unit/")) is None
    assert macos_test_reason("tests/smoke/test_chat_routing.py::test_a_move_that_fails_loses_nothing") is None


@pytest.mark.skipif(sys.platform != "linux", reason="the smoke stand-in uses Linux's opened descriptor path")
def test_linux_smoke_resolves_the_open_descriptor_and_refuses_a_deleted_file_or_final_symlink(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    assert _linux_folder_path(real.as_posix()) == real
    assert _linux_folder_path(link.as_posix()) is None
    note = real / "note"
    with note.open("w") as stream:
        assert _linux_opened_path(stream.fileno()) == note
        note.unlink()
        assert _linux_opened_path(stream.fileno()) is None


@pytest.mark.skipif(sys.platform != "linux", reason="the test-runner stand-ins are for Linux only")
def test_the_linux_test_runner_does_not_replace_seatbelt_with_an_unrestricted_shell(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_linux_smoke_stand_ins(monkeypatch)
    sandbox = build_sandbox((), (), (), Path("/nonexistent/LaunchAgents"), phone_ports=(), daemon_port=8765)
    assert sandbox.commands[0] == sandbox.search[0] == SANDBOX_EXEC
