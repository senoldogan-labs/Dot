"""Item 3716: a login that cannot be taken back after a failed fill does not take the place of the fill's failure and
its warning, or of a cancel, and an account with more than one login is left as it is."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from dotagent.core.errors import BrowserError, DotError, ToolExecutionError, ToolInputError
from dotagent.core.types import JsonObject
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.tools.base import PreparedCall, RegisteredTool
from dotagent.tools.browser import build_browser_tools
from dotagent.tools.context import ToolContext
from dotagent.vault.secretstore import VaultStoreError

_URL: str = "https://shop.example/signup"
_CALL: JsonObject = {"password": "e2", "username": "ada@example.com"}


class _Browser:
    """A sign-up page whose fill fails as the test says."""

    def __init__(self, fill_failure: BaseException) -> None:
        self.fill_failure: BaseException = fill_failure

    def current_url(self, thread_id: str) -> str:
        return _URL

    def held_back(self, thread_id: str, text: str) -> str:
        return text

    def holds_back(self, thread_id: str) -> bool:
        return False

    def mask_held(self, thread_id: str, error: DotError) -> None:
        return None

    def before_login(self, thread_id: str, fills_on: object) -> None:
        return None

    async def fill_from_vault(self, *args: object) -> None:
        raise self.fill_failure


class _Vault:
    """The logins the vault holds, what was written to it, and a removal that fails when the test says."""

    def __init__(self, standing: int, undo_failure: Exception | None) -> None:
        self.standing: list[SimpleNamespace] = [
            SimpleNamespace(id=f"vlt_{number}", website=_URL, username="ada@example.com") for number in range(standing)
        ]
        self.undo_failure: Exception | None = undo_failure
        self.written: list[str] = []

    async def of_kind(self, kind: str) -> list[SimpleNamespace]:
        return self.standing

    async def create(self, draft: object) -> SimpleNamespace:
        self.written.append("create")
        return SimpleNamespace(id="vlt_new")

    async def remove(self, item_id: str) -> None:
        if self.undo_failure is not None:
            raise self.undo_failure
        self.written.append(f"remove {item_id}")


async def _create(browser: _Browser, vault: _Vault, workspace: Path) -> None:
    runtime: Any = SimpleNamespace(
        vault_items=vault,
        approvals=SimpleNamespace(free=False),
        desktop=SimpleNamespace(remote_hold=RemoteHold(lambda *_: False)),
    )
    ctx: ToolContext = ToolContext(
        runtime=runtime,
        browser=cast(Any, browser),
        run_id="run_undo",
        agent_id=None,
        thread_id="thr_undo",
        mode="task",
        approvals="yolo",
        questions="leave",
        workspace=workspace,
        gate=cast(Any, None),
        cancel=asyncio.Event(),
        output_chars=20_000,
        facts=cast(Any, lambda: None),
    )
    tool: RegisteredTool = next(tool for tool in build_browser_tools() if tool.spec.name == "browser_create_login")
    prepared: PreparedCall = await tool.prepare(_CALL, ctx)
    await prepared.run(ctx)


async def test_an_undo_that_fails_is_told_beside_the_fills_failure_and_its_warning(tmp_path: Path) -> None:
    browser: _Browser = _Browser(BrowserError("the field is gone", {}))
    vault: _Vault = _Vault(0, VaultStoreError("the Keychain is locked", {}))
    with pytest.raises(ToolExecutionError) as told:
        await _create(browser, vault, tmp_path)
    said: str = told.value.message
    assert "the field is gone" in said and "could not be taken back either (the Keychain is locked)" in said
    assert "vlt_new) may stand in the vault" in said and "Do not send this form; tell the owner" in said


async def test_the_words_of_another_error_of_the_undo_are_not_told(tmp_path: Path) -> None:
    vault: _Vault = _Vault(0, ToolExecutionError("cannot write 'Sup3rSecretPass!'", {}))
    with pytest.raises(ToolExecutionError) as told:
        await _create(_Browser(BrowserError("the field is gone", {})), vault, tmp_path)
    said: str = told.value.message
    assert "could not be taken back either (ToolExecutionError)" in said and "Sup3rSecretPass" not in said


async def test_an_undo_that_works_says_that_dot_did_not_keep_the_login(tmp_path: Path) -> None:
    vault: _Vault = _Vault(0, None)
    with pytest.raises(ToolExecutionError, match="Dot did not keep it: do not send this form"):
        await _create(_Browser(BrowserError("the field is gone", {})), vault, tmp_path)
    assert vault.written == ["create", "remove vlt_new"]


async def test_a_cancel_stays_a_cancel_when_the_undo_fails(tmp_path: Path) -> None:
    vault: _Vault = _Vault(0, BrowserError("the Keychain is locked", {}))
    with pytest.raises(asyncio.CancelledError):
        await _create(_Browser(asyncio.CancelledError()), vault, tmp_path)


async def test_two_logins_of_one_account_are_named_and_nothing_is_written(tmp_path: Path) -> None:
    vault: _Vault = _Vault(2, None)
    with pytest.raises(ToolInputError, match=r"2 logins .*ids vlt_0, vlt_1\): nothing was made or changed"):
        await _create(_Browser(BrowserError("unused", {})), vault, tmp_path)
    assert vault.written == []
