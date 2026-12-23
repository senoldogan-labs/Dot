"""What the phone's settings and file pages read from a served daemon: Diagnostics (item 370) and Open source licences
(item 371), the owner's own lines of the memory (item 93), a page of a PDF and a file opened on the Mac, and how many
cookies of a browser profile Chrome can read (item 917). Nothing outside this Mac is reached: the logs are a folder of
the test's own, and no application opens."""

import asyncio
import os
from pathlib import Path

import pytest
from phone_stand_ins import own_home_of, pair_phone, served
from PIL import Image

from dotagent.config import BrowserConfig, ServerConfig
from dotagent.server import routes_browser

pytestmark = pytest.mark.asyncio

# A key of the form the masking knows, which must not reach the page.
_SECRET: str = "sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789"


async def test_diagnostics_and_the_licences_say_what_is_there(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home: Path = own_home_of(tmp_path, monkeypatch)
    async with served(home) as (client, _, _):
        _, phone = await pair_phone(client)
        (tmp_path / "logs").mkdir(exist_ok=True)
        (tmp_path / "logs" / "dotx.log").write_text(
            f"first line\nAuthorization: Bearer {_SECRET}\nthe daemon started\n", encoding="utf-8"
        )
        processes = (await client.get("/diagnostics/processes", headers=phone)).json()
        assert processes["daemon_pid"] == os.getpid() == processes["processes"][0]["pid"]
        assert processes["processes"][0]["depth"] == 0
        tail = (await client.get("/diagnostics/logs/dotx.log", params={"lines": 10}, headers=phone)).json()
        assert tail["lines"][0] == "first line" and tail["lines"][-1] == "the daemon started"
        assert _SECRET not in "\n".join(tail["lines"])
        # The guard refuses a path with a dot segment before any route sees it (item 419).
        refused = await client.get("/diagnostics/logs/..%2Fdotx.log", params={"lines": 10}, headers=phone)
        assert refused.status_code == 400 and "segment is refused" in refused.text, refused.text
        none = await client.get("/diagnostics/logs/dotx.log", params={"lines": 0}, headers=phone)
        assert none.status_code == 422
        disk = (await client.get("/diagnostics/disk", headers=phone)).json()
        assert [folder["name"] for folder in disk["folders"]][-1] == "Dot's home in all"
        licences = (await client.get("/licences", headers=phone)).json()
        assert any(item["name"].lower() == "fastapi" and item["licence"] for item in licences["packages"])
        # The fonts and logos the daemon serves keep their notices.
        assert {"Inter", "GeistMono", "ai-service-marks"} <= {notice["name"] for notice in licences["bundled"]}
        assert [tool["name"] for tool in licences["tools"]] == [
            "Google Chrome",
            "Ollama",
            "Node.js",
            "Tailscale",
            "OpenCode",
        ]


async def test_the_owners_lines_are_kept_as_written_and_an_empty_one_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home: Path = own_home_of(tmp_path, monkeypatch)
    async with served(home) as (client, _, _):
        _, phone = await pair_phone(client)
        assert (await client.get("/memories/owner", headers=phone)).json()["owner_lines"] == []
        lines: list[str] = ["I work from Turku.", "Write to me in Turkish."]
        kept = await client.put("/memories/owner", json={"lines": lines}, headers=phone)
        assert kept.status_code == 200 and kept.json()["owner_lines"] == lines, kept.text
        assert (await client.put("/memories/owner", json={"lines": ["  "]}, headers=phone)).status_code == 422
        assert (await client.get("/memories/owner", headers=phone)).json()["owner_lines"] == lines


async def test_a_page_of_a_pdf_is_drawn_and_a_script_is_not_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home: Path = own_home_of(tmp_path, monkeypatch)
    async with served(home) as (client, _, runtime):
        _, phone = await pair_phone(client)
        report: Path = runtime.workspace / "report.pdf"
        await asyncio.to_thread(Image.new("RGB", (595, 842), "white").save, report)
        asked: dict[str, str | int] = {"path": str(report), "number": 1, "width": 600}
        drawn = await client.get("/files/page", params=asked, headers=phone)
        assert drawn.status_code == 200, drawn.text
        assert drawn.headers["content-type"] == "image/png" and drawn.headers["x-content-type-options"] == "nosniff"
        assert drawn.content.startswith(b"\x89PNG\r\n\x1a\n")
        assert (await client.get("/files/page", params={**asked, "width": 601}, headers=phone)).status_code == 422
        outside = await client.get("/files/page", params={**asked, "path": "/etc/hosts"}, headers=phone)
        assert outside.status_code == 422
        assert outside.json()["message"] == "the file is outside your home folder"
        script: Path = runtime.workspace / "tidy.sh"
        await asyncio.to_thread(script.write_text, "echo tidy\n", encoding="utf-8")
        opened = await client.post("/files/open", json={"path": str(script)}, headers=phone)
        assert opened.status_code == 422
        assert opened.json()["message"] == "a .sh file is not opened in an application"


async def test_a_profile_whose_cookies_chrome_cannot_read_is_an_error_that_says_what_to_do(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    readable: list[int] = [3, 0]

    async def read(config: BrowserConfig, server: ServerConfig, profile: Path) -> int:
        assert profile.name == "Signed"
        return readable.pop(0)

    monkeypatch.setattr(routes_browser, "readable_cookies", read)
    home: Path = own_home_of(tmp_path, monkeypatch)
    async with served(home) as (client, _, _):
        _, phone = await pair_phone(client)
        assert (await client.post("/browser/profiles", json={"name": "Signed"}, headers=phone)).status_code == 200
        checked = await client.post("/browser/profiles/Signed/check", headers=phone)
        assert checked.status_code == 200 and checked.json() == {"readable": 3}, checked.text
        unread = await client.post("/browser/profiles/Signed/check", headers=phone)
        assert not unread.is_success and "Always Allow" in unread.text, unread.text
