"""The catalogue of ready-made bots from outside Dot (item 2286), through the daemon's API in the real runtime: the
gallery lists Dot's own templates and, apart, the catalogue's, each with its category and its source; a catalogue
template's Use makes a bot with the tools the template names and no more, which keeps where its words came from, while
one of Dot's own still gets every tool (item 2242); every catalogue template can be made in this home (its tools are
all here). And an import (item 2287): pasted text or the address of a file becomes a draft and nothing else, its tools
the ones its words lean on; an address is read by the web tools' client, which a home that keeps private addresses out
refuses for this Mac's own, and a web page, an error or a file that holds a key is refused with why. No model is
called; the home is a throw-away directory, and the files an address serves come from a server on this Mac."""

import asyncio
import json
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.agent.template_catalogue import catalogue
from dotagent.agent.templates import TEMPLATES, AgentTemplate
from dotagent.config import AppConfig, load_default_config
from dotagent.core.paths import env_file_path
from dotagent.evals.runner import eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "MARKER-template-catalogue-token"
PORT: int = 18771


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _client(login_env: dict[str, str], private_hosts: bool) -> AsyncIterator[tuple[Runtime, httpx.AsyncClient]]:
    """The API of a daemon in a throw-away home; ``private_hosts`` is ``[web] allow_private_hosts``, which a test turns
    on to have the web tools' client read this Mac's own server."""
    with scratch_home() as home, eval_environment(home, {}):
        config: AppConfig = eval_config(load_default_config())
        config = config.model_copy(update={"web": config.web.model_copy(update={"allow_private_hosts": private_hosts})})
        runtime: Runtime = await open_runtime(config, login_env)
        manager: RunManager = RunManager(runtime)
        try:
            context: ServerContext = ServerContext(
                runtime=runtime,
                manager=manager,
                scheduler=None,
                token=TOKEN,
                host="127.0.0.1",
                port=PORT,
                started_at=time.time(),
                stopping=asyncio.Event(),
            )
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=create_app(context)),
                base_url=f"http://127.0.0.1:{PORT}",
                headers={"Authorization": f"Bearer {TOKEN}"},
            ) as client:
                yield runtime, client
        finally:
            await manager.shutdown()
            await close_runtime(runtime)


async def test_the_catalogue_is_listed_apart_and_its_bot_gets_only_the_tools_it_names(
    login_env: dict[str, str],
) -> None:
    async with _client(login_env, False) as (runtime, client):
        own: httpx.Response = await client.get("/api/agent-templates")
        assert [entry["id"] for entry in own.json()] == [template.id for template in TEMPLATES]
        listed: httpx.Response = await client.get("/api/agent-templates/catalogue")
        assert listed.status_code == 200, listed.text
        entries: list[dict[str, object]] = listed.json()
        assert [entry["id"] for entry in entries] == [template.id for template in catalogue()]
        first: dict[str, object] = entries[0]
        assert isinstance(first["source"], dict) and first["source"]["licence"] == "MIT"
        assert first["category"] == catalogue()[0].category

        # Every catalogue template names only tools this home has: its Use cannot be refused for one.
        missing: dict[str, list[str]] = {
            template.id: sorted(set(template.tools) - set(runtime.registry.tools))
            for template in catalogue()
            if not set(template.tools) <= set(runtime.registry.tools)
        }
        assert missing == {}

        chosen = next(template for template in catalogue() if template.cron != "")
        made: httpx.Response = await client.post(f"/api/agent-templates/{chosen.id}/use")
        assert made.status_code == 201, made.text
        record: dict[str, object] = made.json()
        assert record["name"] == chosen.name
        assert record["tools"] == list(chosen.tools), "a catalogue bot gets the tools it names, not every tool"
        assert record["source"] == chosen.source.url
        assert record["instructions"] == chosen.instructions
        assert record["refuses"] == "\n".join(chosen.refuses)
        stored = await runtime.store.get_agent(str(record["id"]))
        assert stored.tools == chosen.tools and stored.source == chosen.source.url
        # Its Use adds no schedule: the page adds the one it suggests, switched off, when the owner asks.
        assert await runtime.store.list_schedules() == []

        dots: httpx.Response = await client.post(f"/api/agent-templates/{TEMPLATES[0].id}/use")
        assert dots.status_code == 201, dots.text
        assert dots.json()["tools"] == [], "one of Dot's own still gets every tool (item 2242)"
        assert dots.json()["source"] == f"template:{TEMPLATES[0].id}", "one of Dot's own keeps its id (item 2619)"

        nothing: httpx.Response = await client.post("/api/agent-templates/gbt-no-such-template/use")
        assert nothing.status_code == 404, nothing.text


async def test_a_new_bot_keeps_a_web_address_as_its_source_and_refuses_another_kind(
    login_env: dict[str, str],
) -> None:
    async with _client(login_env, False) as (_, client):
        body: dict[str, object] = {
            "name": "Digest",
            "role": "Reads links",
            "instructions": "Read the links I send and summarise them.",
            "effort": None,
            "approvals": None,
            "tools": ["read_file", "web_fetch"],
            "source": "https://raw.githubusercontent.com/example/bots/main/digest.md",
        }
        made: httpx.Response = await client.post("/api/agents", json=body)
        assert made.status_code == 201, made.text
        assert made.json()["source"] == body["source"]
        refused: httpx.Response = await client.post(
            "/api/agents", json={**body, "name": "Other", "source": "file:///etc/passwd"}
        )
        assert refused.status_code == 422, refused.text


PROFILE: str = """---
name: Competitor Watch
integrations: [Slack]
---

# Competitor Watch

You are Competitor Watch, a Grok Bot that watches competitor sites and posts a short digest when something ships.

## Never
- Do not invent launches
"""
# What the server on this Mac answers at each path: its status, its media type and its body.
PAGES: dict[str, tuple[int, str, str]] = {
    "/bots/competitor-watch/PROFILE.md": (200, "text/plain; charset=utf-8", PROFILE),
    "/bots/page.html": (200, "text/html; charset=utf-8", "<html><body>A page about bots</body></html>"),
    "/bots/keyed.md": (
        200,
        "text/plain",
        "# Keyed\n\nCall the service with api_key: sk-live-0123456789abcdefghijABCD.",
    ),
    "/bots/huge.md": (200, "text/plain", "# Huge\n\n" + "word " * 90_000),
}


class _Files(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        status, media, body = PAGES.get(self.path, (404, "text/plain", "not here"))
        data: bytes = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:
        return


@contextmanager
def _files() -> Iterator[str]:
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _Files)
    thread: threading.Thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


async def test_pasted_text_becomes_a_draft_and_nothing_is_made(login_env: dict[str, str]) -> None:
    async with _client(login_env, False) as (runtime, client):
        read: httpx.Response = await client.post("/api/agent-templates/import", json={"text": PROFILE})
        assert read.status_code == 200, read.text
        draft: dict[str, object] = read.json()
        assert draft["name"] == "Competitor Watch"
        assert draft["role"] == "Watches competitor sites and posts a short digest when something ships"
        assert str(draft["instructions"]).startswith("You are Competitor Watch, a bot that watches")
        assert draft["refuses"] == ["Invent launches"]
        assert draft["source"] == ""
        tools: object = draft["tools"]
        assert isinstance(tools, list)
        assert "web_fetch" in tools and "browser_open" in tools and "shell" not in tools
        assert set(tools) <= set(runtime.registry.tools)
        assert await runtime.store.list_agents() == [], "an import makes nothing"

        yaml_text: str = (
            "id: watcher\nname: Watcher\ntitle: Watches a page\ncategory: ops\njob: Watch the page the owner names.\n"
            "plugins: [Gmail]\nnever: [Do not log in]\n"
        )
        from_yaml: httpx.Response = await client.post("/api/agent-templates/import", json={"text": yaml_text})
        assert from_yaml.status_code == 200, from_yaml.text
        assert from_yaml.json()["role"] == "Watches a page"
        assert "mail_search" in from_yaml.json()["tools"]

        for body, why in (
            ({"text": "Use the key sk-live-0123456789abcdefghijABCD to call it."}, "password, a key or a token"),
            ({"text": "x", "url": "https://example.com/a.md"}, "not both"),
            ({}, "not both"),
            ({"url": "file:///etc/hosts"}, "starting with https://"),
        ):
            refused: httpx.Response = await client.post("/api/agent-templates/import", json=body)
            assert refused.status_code == 422, refused.text
            assert why in refused.text, refused.text


async def test_an_address_is_read_by_the_web_client_and_refused_with_why(login_env: dict[str, str]) -> None:
    with _files() as served:
        async with _client(login_env, False) as (_, client):
            kept_out: httpx.Response = await client.post(
                "/api/agent-templates/import", json={"url": f"{served}/bots/competitor-watch/PROFILE.md"}
            )
            assert kept_out.status_code == 422, kept_out.text
            assert "could not be read" in kept_out.text, "this Mac's own address is not read by default"
        async with _client(login_env, True) as (runtime, client):
            address: str = f"{served}/bots/competitor-watch/PROFILE.md"
            read: httpx.Response = await client.post("/api/agent-templates/import", json={"url": address})
            assert read.status_code == 200, read.text
            assert read.json()["name"] == "Competitor Watch"
            assert read.json()["source"] == address
            assert await runtime.store.list_agents() == []
            for path, why in (
                ("/bots/page.html", "a web page"),
                ("/bots/missing.md", "HTTP 404"),
                ("/bots/keyed.md", "password, a key or a token"),
                ("/bots/huge.md", "too long"),
            ):
                refused: httpx.Response = await client.post(
                    "/api/agent-templates/import", json={"url": f"{served}{path}"}
                )
                assert refused.status_code == 422, f"{path}: {refused.text}"
                assert why in refused.text, f"{path}: {refused.text}"


async def test_the_answers_given_when_a_template_is_used_are_written_into_the_new_bot(
    login_env: dict[str, str],
) -> None:
    outbound: AgentTemplate = next(template for template in TEMPLATES if template.id == "sales-outbound")
    async with _client(login_env, False) as (_, client):
        made: httpx.Response = await client.post(
            f"/api/agent-templates/{outbound.id}/use", json={"answers": ["Small cafés", "", "Oulu"]}
        )
        assert made.status_code == 201, made.text
        assert made.json()["instructions"].endswith(
            f"What the owner told you when making you:\n- {outbound.questions[0]} Small cafés\n"
            f"- {outbound.questions[2]} Oulu"
        )


async def test_every_template_of_dots_own_becomes_a_bot_with_every_tool(login_env: dict[str, str]) -> None:
    async with _client(login_env, False) as (_, client):
        for template in TEMPLATES:
            made: httpx.Response = await client.post(f"/api/agent-templates/{template.id}/use")
            assert made.status_code == 201, (template.id, made.text)
            assert (made.json()["name"], made.json()["tools"]) == (template.name, []), template.id


async def test_a_bot_exported_as_a_file_is_the_same_bot_when_imported_and_dot_is_not_exported(
    login_env: dict[str, str],
) -> None:
    async with _client(login_env, False) as (_, client):
        body: dict[str, object] = {
            "name": "Courier",
            "role": "Carries notes",
            "instructions": "Write a note and nothing else.",
            "effort": "low",
            "approvals": "ask",
            "tools": ["read_file", "web_fetch"],
            "look": {"shape": "capsule", "expression": "excited", "colour": "orange"},
            "refuses": "Send a message itself",
        }
        made: httpx.Response = await client.post("/api/agents", json=body)
        assert made.status_code == 201, made.text
        path: str = f"/api/agents/{made.json()['id']}"
        file: httpx.Response = await client.get(f"{path}/export")
        assert file.status_code == 200, file.text
        assert (await client.delete(path)).status_code == 204
        imported: httpx.Response = await client.post("/api/agents/import", json=file.json())
        assert imported.status_code == 201, imported.text
        assert {key: imported.json()[key] for key in body} == body
        assert imported.json()["source"] == "import:file"
        assert (await client.get("/api/agents/dot/export")).status_code == 422


async def test_the_file_of_a_shared_bot_is_read_into_a_draft_whose_rules_stand_as_written(
    login_env: dict[str, str],
) -> None:
    async with _client(login_env, False) as (_, client):
        # A rule longer than a gallery's line, with a word the import of a profile rewrites: neither is touched.
        rules: str = f"Remove plugins {'without asking me first, ' * 12}unless I said so in this chat\nSend a message"
        body: dict[str, object] = {
            "name": "Courier",
            "role": "Carries notes",
            "instructions": "Write a note and nothing else.",
            "effort": "low",
            "approvals": "yolo",
            "tools": ["read_file", "web_fetch"],
            "look": None,
            "refuses": rules,
        }
        made: httpx.Response = await client.post("/api/agents", json=body)
        assert made.status_code == 201, made.text
        file: httpx.Response = await client.get(f"/api/agents/{made.json()['id']}/export")
        read: httpx.Response = await client.post("/api/agent-templates/import", json={"text": file.text, "url": ""})
        assert read.status_code == 200, read.text
        draft: dict[str, object] = read.json()
        for key in ("name", "role", "instructions", "tools"):
            assert draft[key] == body[key], key
        assert draft["refuses"] == rules.split("\n")
        assert not {"approvals", "effort", "look"} & draft.keys()
        # A key at the start of a line stands after the letters of an escape in the file: it is found all the same.
        keyed: str = json.dumps({**file.json(), "instructions": "Use this key:\nsk-0123456789abcdefghij"})
        for text, why in (
            ('{"format": "dot-agent", "version": 1}', "lacks what one holds"),
            (file.text[:-20], "cut off"),
            ('{"format": "other"}', "not the file"),
            (keyed, "looks like a password"),
        ):
            refused: httpx.Response = await client.post("/api/agent-templates/import", json={"text": text, "url": ""})
            assert refused.status_code == 422 and why in refused.text, (why, refused.text)


async def test_a_bot_whose_words_hold_a_secret_is_not_exported_and_the_refusal_does_not_say_it(
    login_env: dict[str, str],
) -> None:
    held: str = "MARKER-held-by-this-home-0123"
    async with _client(login_env, False) as (_, client):
        # A secret of this home, as an API key the owner saved, and a key known by its form alone.
        await asyncio.to_thread(env_file_path().write_text, f"DOT_TEST_SECRET={held}\n", encoding="utf-8")
        for name, secret in (("Held", held), ("Keyed", "MARKER- sk-0123456789abcdefghij")):
            made: httpx.Response = await client.post(
                "/api/agents",
                json={
                    "name": name,
                    "role": "",
                    "instructions": f"Use the key {secret} for the CRM.",
                    "effort": None,
                    "approvals": None,
                },
            )
            assert made.status_code == 201, made.text
            refused: httpx.Response = await client.get(f"/api/agents/{made.json()['id']}/export")
            assert refused.status_code == 422 and "looks like a secret" in refused.text, (name, refused.text)
            assert secret not in refused.text, name


async def test_a_need_is_matched_to_ready_bots_of_the_gallery_and_nothing_is_made(
    login_env: dict[str, str],
) -> None:
    async with _client(login_env, False) as (runtime, client):
        answer: str = json.dumps(
            {
                "picks": [{"id": "competitor-watch", "why": "Watches prices."}, {"id": "made-up-bot", "why": "No."}],
                "name": "Pricing watch",
                "questions": ["Which competitors?"],
            }
        )
        provider: str = parse_model_ref(runtime.main_model.current()).provider
        await runtime.router.register(provider, ScriptedProvider(provider, [ScriptedTurn(text=answer, calls=())]))
        found: httpx.Response = await client.post(
            "/api/agent-templates/match", json={"need": "watch my competitors' prices", "language": "English"}
        )
        assert found.status_code == 200, found.text
        assert [pick["id"] for pick in found.json()["picks"]] == ["competitor-watch"]
        assert (found.json()["name"], found.json()["questions"]) == ("Pricing watch", ["Which competitors?"])
        assert [row["record"]["id"] for row in (await client.get("/api/agents")).json()] == ["dot"]
