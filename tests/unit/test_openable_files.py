"""Item 4037: a name in a chat opens wherever its chat made the file, and the phone asks which names it can show
before it draws them as files. Item 4471: what one such question reads."""

import asyncio
import os
from collections import Counter
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from dotagent.core.errors import InvalidValueError, NotFoundError
from dotagent.core.types import JsonObject
from dotagent.server.context import ServerContext
from dotagent.server.routes_files import files_router
from dotagent.store.db import FileCall, Store
from dotagent.store.models import RunRecord


@dataclass(frozen=True)
class _Mac:
    home: Path
    workspace: Path
    store: Store
    client: httpx.AsyncClient

    async def run(self, title: str) -> RunRecord:
        chat = await self.store.create_thread(title, "ui")
        return await self._run_in(chat.id, title, None)

    async def helper(self, parent: RunRecord) -> RunRecord:
        chat = await self.store.create_thread("Helper", "ui")
        return await self._run_in(chat.id, "Helper", parent.id)

    async def _run_in(self, thread_id: str, title: str, parent: str | None) -> RunRecord:
        return await self.store.create_run(
            thread_id, title, "task", "scripted:chat", parent, "ui", "off", "standard", None, "ask", False, None, None
        )

    def file(self, relative: str) -> Path:
        path: Path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(relative)
        return path

    async def call(self, run: RunRecord, call_id: str, tool: str, args: JsonObject, target: str) -> None:
        """A call that worked, as the executor records one: its ``tool_call``, then its ``tool_result``."""
        await self.store.add_event(run.id, "tool_call", {"call_id": call_id, "tool": tool, "args": args})
        await self.store.add_event(
            run.id, "tool_result", {"call_id": call_id, "tool": tool, "target": target, "ok": True, "ran": True}
        )

    async def shell(self, run: RunRecord, call_id: str, command: str, cwd: Path | None) -> None:
        args: JsonObject = {"command": command} if cwd is None else {"command": command, "cwd": str(cwd)}
        await self.call(run, call_id, "shell", args, command)

    async def preview(self, path: str, run: RunRecord) -> httpx.Response:
        return await self.client.get("/api/files/preview", params={"path": path, "thread": run.thread_id})

    async def openable(self, paths: list[str], thread: str | None) -> httpx.Response:
        return await self.client.post("/api/files/openable", json={"paths": paths, "thread": thread})


@pytest.fixture
async def mac(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[_Mac]:
    home: Path = tmp_path / "home"
    workspace: Path = home / "workspace"
    await asyncio.to_thread(workspace.mkdir, parents=True)
    monkeypatch.setenv("HOME", str(home))
    # The preview says where a file is with its links followed.
    real_home: Path = await asyncio.to_thread(home.resolve)
    store: Store = await Store.open(tmp_path / "db", tmp_path / "images")
    ctx = cast(ServerContext, SimpleNamespace(runtime=SimpleNamespace(store=store, workspace=workspace)))
    app = FastAPI()
    app.include_router(files_router(ctx))

    @app.exception_handler(NotFoundError)
    async def not_found(_: Request, error: NotFoundError) -> JSONResponse:
        return JSONResponse({"message": error.message}, status_code=404)

    @app.exception_handler(InvalidValueError)
    async def refused(_: Request, error: InvalidValueError) -> JSONResponse:
        return JSONResponse({"message": error.message}, status_code=422)

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:18766"
        ) as client:
            yield _Mac(real_home, real_home / "workspace", store, client)
    finally:
        await store.close()


async def test_a_bare_name_opens_from_the_folder_a_command_ran_in_or_named(mac: _Mac) -> None:
    ours: RunRecord = await mac.run("Here")
    ran_in: Path = mac.file("Desktop/ran/ran.md")
    named: Path = mac.file("Desktop/named/named.md")
    from_home: Path = mac.file("Desktop/homed/homed.md")
    terminal: Path = mac.file("Desktop/terminal/terminal.md")
    await mac.shell(ours, "1", "python gen.py", ran_in.parent)
    await mac.shell(ours, "2", f"cd {named.parent} && cat > named.md", None)
    await mac.shell(ours, "3", 'cd "$HOME/Desktop/homed" && make', None)
    await mac.call(ours, "4", "terminal_open", {"command": "python3 -i", "cwd": "~/Desktop/terminal"}, "python3 -i")
    for file in (ran_in, named, from_home, terminal):
        shown: httpx.Response = await mac.preview(file.name, ours)
        assert shown.status_code == 200, (file.name, shown.text)
        assert shown.json()["path"] == str(file)


async def test_a_file_made_where_a_command_ran_is_not_taken_for_one_a_command_looked_at(mac: _Mac) -> None:
    ours: RunRecord = await mac.run("Here")
    made: Path = mac.file("workspace/report.md")
    old: Path = mac.file("Desktop/old/report.md")
    await mac.shell(ours, "1", "python gen.py > report.md", None)
    await mac.shell(ours, "2", f"grep -r foo {old.parent}", None)
    assert (await mac.preview("report.md", ours)).json()["path"] == str(made)


async def test_a_helper_s_files_opencode_s_writes_and_an_old_call_are_found(mac: _Mac) -> None:
    ours: RunRecord = await mac.run("Here")
    old: Path = mac.file("Documents/old.md")
    await mac.call(ours, "old", "write_file", {}, str(old))
    for number in range(500):
        await mac.call(ours, f"n{number}", "read_file", {}, str(mac.home / "gone" / f"{number}.md"))
    helped: Path = mac.file("Documents/helped.md")
    await mac.shell(await mac.helper(ours), "h", "echo hi > helped.md", helped.parent)
    native: Path = mac.file("Desktop/native.md")
    second: Path = mac.file("Desktop/second.md")
    await mac.call(ours, "o", "opencode_edit", {}, f"{native}\n{second}")
    assert (await mac.openable(["old.md", "helped.md", "native.md", "second.md"], ours.thread_id)).json() == {
        "openable": [True, True, True, True]
    }


async def test_the_mac_says_which_names_it_can_show_and_nothing_more(mac: _Mac) -> None:
    ours, other = await mac.run("Here"), await mac.run("There")
    made: Path = mac.file("Desktop/made.md")
    hidden: Path = mac.file(".secret/hidden.md")
    theirs: Path = mac.file("Desktop/their/theirs.md")
    mac.file("workspace/site/index.html")
    await mac.call(ours, "1", "write_file", {}, str(made))
    await mac.shell(ours, "2", "python gen.py", hidden.parent)
    await mac.shell(other, "3", "python gen.py", theirs.parent)
    names: list[str] = ["made.md", "site/index.html", str(made), "later.md", "hidden.md", "theirs.md", "../made.md"]
    said: httpx.Response = await mac.openable(names, ours.thread_id)
    assert said.status_code == 200, said.text
    assert said.json() == {"openable": [True, True, True, False, False, False, False]}
    # The answers are the preview's: 422 for the refused place, 404 for another chat's file.
    assert (await mac.preview("hidden.md", ours)).status_code == 422
    assert (await mac.preview("theirs.md", ours)).status_code == 404
    assert (await mac.openable(["theirs.md"], other.thread_id)).json() == {"openable": [True]}
    assert (await mac.openable(["made.md"], None)).json() == {"openable": [False]}


async def test_one_question_carries_at_most_fifty_names(mac: _Mac) -> None:
    assert (await mac.openable(["a.md"] * 50, None)).status_code == 200
    assert (await mac.openable(["a.md"] * 51, None)).status_code == 422
    assert (await mac.openable([], None)).status_code == 422


async def test_one_question_walks_the_workspace_once_for_all_its_names(
    mac: _Mac, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4471: each name nobody could find walked the workspace by itself, up to 20,000 entries a name."""
    site: Path = mac.file("workspace/site/index.html").parent
    old: Path = mac.file("workspace/site/old/index.html").parent
    walked: Counter[str] = Counter()
    scandir = os.scandir

    def counted(folder: Path) -> Iterator[os.DirEntry[str]]:
        walked[str(folder)] += 1
        return scandir(folder)

    monkeypatch.setattr(os, "scandir", counted)
    # Two names that end alike are told apart by their folders, though one walk finds the files of both.
    names: list[str] = ["index.html", "old/INDEX.html", "new/index.html", "later.md", "gone.md"]
    said: httpx.Response = await mac.openable(names, None)
    assert said.json() == {"openable": [True, True, False, False, False]}
    assert walked == {str(folder): 1 for folder in (mac.workspace, site, old)}


async def test_names_that_say_their_whole_path_do_not_read_the_chat(mac: _Mac, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 4471: Dot names the files it made by their whole paths, and what the chat did says nothing of those."""
    ours: RunRecord = await mac.run("Here")
    made: Path = mac.file("Desktop/made.md")
    read: list[str] = []
    file_targets = mac.store.thread_file_targets

    async def counted(thread: str) -> list[FileCall]:
        read.append(thread)
        return await file_targets(thread)

    monkeypatch.setattr(mac.store, "thread_file_targets", counted)
    said: httpx.Response = await mac.openable([str(made), "~/Desktop/made.md", "~/Desktop/later.md"], ours.thread_id)
    assert (said.json(), read) == ({"openable": [True, True, False]}, [])


async def test_a_folder_dot_may_not_look_into_hides_no_file_beside_it(mac: _Mac) -> None:
    """Item 4471: a place is passed over at once only when nothing is there. The kernel stops at a closed folder on the
    way, though the path leads out of it again."""
    ours: RunRecord = await mac.run("Here")
    mac.file("Desktop/made.md")
    closed: Path = mac.file("Desktop/closed/inside.md").parent
    await mac.shell(ours, "1", f"cd {closed}/.. && make", None)
    await asyncio.to_thread(closed.chmod, 0)
    try:
        assert (await mac.openable(["made.md"], ours.thread_id)).json() == {"openable": [True]}
    finally:
        await asyncio.to_thread(closed.chmod, 0o700)
