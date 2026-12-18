"""``dotx import`` reads a Claude Code, OpenClaw or Hermes home and, with ``--apply``, copies it into Dot.

The source tree is only read. A dry run is the default. Secrets from an MCP server's environment or headers are
written to Dot's ``.env`` under ``MCP_<server>_<name>``, never into the Connectors record, or named for the owner to
enter on the Mac when the value is not a single line in the source. A server that runs a command is saved switched
off.
"""

import json
import os
from pathlib import Path

import pytest

from dotagent.cli import build_parser, dispatch, parse_command
from dotagent.cli_commands import ImportCommand
from dotagent.cli_import import taken_server_names
from dotagent.config import load_user_config
from dotagent.core.paths import added_servers_path
from dotagent.help.added import AddedServers
from dotagent.help.elsewhere import AddedServer
from dotagent.importers import ImportInto, apply_import, inspect_import, render_import
from dotagent.importers.json5 import Json5Error, _parse_number, _scan_digits, _scan_exponent, _scan_fraction, loads
from dotagent.importers.read import (
    _already_planned,
    _build_server,
    _daily_memory_files,
    _endpoint,
    _openclaw_note_files,
    _prepare_server,
    _server_entry,
    _workspace_note_files,
)
from dotagent.importers.types import ImportProblem, PlannedServer
from dotagent.mcp.connected import read_connected
from dotagent.secrets import parse_env_file
from dotagent.store.db import Store

SECRET = "sk-abcdefghijklmnopqrst"
GITHUB_TOKEN = "ghp_" + ("a" * 36)
LINK_SECRET = "sk-linksecretlinksecret"
UNRELATED = "do-not-copy-this-key"


def _skill(folder: Path, name: str, description: str, body: str, *, frontmatter: bool = True) -> None:
    folder.mkdir(parents=True)
    if frontmatter:
        text = f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n"
    else:
        text = f"# {description}\n\n{body}\n"
    (folder / "SKILL.md").write_text(text, encoding="utf-8")


def _snapshot(root: Path) -> tuple[tuple[str, str], ...]:
    """Every file and link under ``root``, by its path, so a write into the source shows up."""
    rows: list[tuple[str, str]] = []
    for path in sorted(root.rglob("*")):
        relative = str(path.relative_to(root))
        if path.is_symlink():
            rows.append((relative, "link:" + os.readlink(path)))
        elif path.is_file():
            rows.append((relative, path.read_bytes().hex()))
    return tuple(rows)


def _claude(home: Path) -> None:
    skills = home / ".claude" / "skills"
    _skill(skills / "aaa", "review-pr", "Review pull requests", "Read the diff.")
    _skill(skills / "ship-it", "ship-it", "Ship it", "Build the release.", frontmatter=False)
    _skill(skills / "zzz", "review-pr", "A second review skill", "This name is taken.")
    (skills / "aaa" / ".secret").write_text(SECRET, encoding="utf-8")
    outside = home.parent / "outside-skill"
    _skill(outside, "linked", "Linked", LINK_SECRET)
    (skills / "linked").symlink_to(outside, target_is_directory=True)
    notes = "Remember the release branch.\n\n" + ("alpha " * 400) + f"\n\nThe key is {SECRET} for the tool.\n"
    (home / ".claude" / "CLAUDE.md").write_text(notes, encoding="utf-8")
    (home / ".claude.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "notes": {
                        "command": "npx",
                        "args": ["-y", "notes-mcp"],
                        "env": {"API_KEY": SECRET, "LOG_LEVEL": "debug"},
                    },
                    "docs": {
                        "url": "https://example.com/mcp",
                        "headers": {
                            "Authorization": "Bearer ${MISSING_TOKEN}",
                            "Content-Type": "application/json",
                        },
                    },
                    "leaky": {"command": "npx", "args": ["--token", SECRET]},
                    "!!!": {"command": "npx", "args": ["-y", "nope"]},
                }
            }
        ),
        encoding="utf-8",
    )


def _openclaw(home: Path) -> None:
    _skill(home / ".openclaw" / "skills" / "forecast", "forecast", "Forecast", "Read the sky.")
    work = home / ".openclaw" / "work"
    work.mkdir(parents=True)
    (work / "MEMORY.md").write_text("The garden faces south.\n", encoding="utf-8")
    (work / "AGENTS.md").write_text("Answer in short sentences.\n", encoding="utf-8")
    (work / "memory").mkdir(parents=True)
    (work / "memory" / "2026-12-01.md").write_text("Shipped the importer.\n", encoding="utf-8")
    (work / "memory" / "notes.txt").write_text("not a memory file\n", encoding="utf-8")
    _skill(home / ".openclaw" / "more" / "weather", "weather", "Weather", "Name the front.")
    default = home / ".openclaw" / "workspace"
    (default).mkdir(parents=True)
    (default / "MEMORY.md").write_text("This default workspace is not the one configured.\n", encoding="utf-8")
    outside = home.parent / "outside-work"
    outside.mkdir()
    (outside / "MEMORY.md").write_text("outside note unique-phrase\n", encoding="utf-8")
    # JSON5, as OpenClaw writes it: comments, unquoted keys and a trailing comma.
    (home / ".openclaw" / "openclaw.json").write_text(
        """
        {
          agents: { defaults: { workspace: "~/.openclaw/work" } },
          skills: { load: { extraDirs: ["~/.openclaw/more"], } },
          mcp: {
            servers: {
              // fetch pages
              docs: { command: "uvx", args: ["mcp-server-fetch"], },
              remote: {
                url: "https://example.com/mcp",
                transport: "streamable-http",
                auth: "oauth",
                headers: { Authorization: "Bearer ${MCP_REMOTE_TOKEN}" },
              },
            },
          },
        }
        """,
        encoding="utf-8",
    )
    # A workspace set outside the home is not read. This file points at one on purpose, beside the real config,
    # and is not the file OpenClaw reads; the assertion is on the configured home workspace above.


def _hermes(home: Path) -> None:
    _skill(
        home / ".hermes" / "skills" / "mlops" / "axolotl",
        "axolotl",
        "Fine-tune",
        "Train the model.",
    )
    (home / ".hermes" / "SOUL.md").write_text("Be brief and exact.\n", encoding="utf-8")
    memories = home / ".hermes" / "memories"
    memories.mkdir(parents=True)
    (memories / "MEMORY.md").write_text("The repo builds with uv.\n", encoding="utf-8")
    (memories / "USER.md").write_text("Şenol prefers short answers.\n", encoding="utf-8")
    (home / ".hermes" / ".env").write_text(
        f"GITHUB_TOKEN={GITHUB_TOKEN}\nAPI_TOKEN={SECRET}\nUNRELATED={UNRELATED}\n",
        encoding="utf-8",
    )
    (home / ".hermes" / "config.yaml").write_text(
        """
mcp_servers:
  github:
    command: npx
    args: ["-y", "@modelcontextprotocol/server-github"]
    env:
      GITHUB_PERSONAL_ACCESS_TOKEN: "${GITHUB_TOKEN}"
      LOG_LEVEL: info
  remote:
    url: https://mcp.example.com/mcp
    auth: oauth
    headers:
      Authorization: "Bearer ${API_TOKEN}"
""",
        encoding="utf-8",
    )


def _into(folder: Path) -> ImportInto:
    return ImportInto(
        skills_dir=folder / "skills",
        connected_path=folder / "connected-servers.json",
        env_path=folder / ".env",
        note_chars=600,
    )


def test_a_dry_run_is_what_the_command_does_without_apply(capsys: pytest.CaptureFixture[str]) -> None:
    dry = parse_command(build_parser(), ["import", "claude-code"])
    assert dry == ImportCommand(name="import", source="claude-code", apply=False)
    assert parse_command(build_parser(), ["import", "openclaw", "--apply"]) == ImportCommand(
        name="import", source="openclaw", apply=True
    )
    assert parse_command(build_parser(), ["import", "hermes"]).source == "hermes"
    with pytest.raises(SystemExit):
        parse_command(build_parser(), ["import", "codex"])
    assert "invalid choice" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        build_parser().parse_args(["import", "--help"])
    said = capsys.readouterr().out
    assert "--apply" in said
    assert "claude-code" in said and "openclaw" in said and "hermes" in said


def test_claude_code_is_read_without_writing_or_keeping_a_secret(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    _claude(home)
    before = _snapshot(home)
    dest = _into(tmp_path / "dot")
    outcome = inspect_import("claude-code", home, dest)
    assert _snapshot(home) == before
    assert not dest.skills_dir.exists()
    assert not dest.connected_path.exists()
    assert not dest.env_path.exists()
    text = render_import(outcome)
    assert "dry run" in text
    assert "review-pr" in text
    assert "ship-it" in text
    assert "off until you turn it on" in text
    assert "enter on the Mac" in text
    assert SECRET not in text
    assert SECRET not in outcome.model_dump_json()
    assert LINK_SECRET not in outcome.model_dump_json()
    notes = outcome.plan.server_named("notes")
    docs = outcome.plan.server_named("docs")
    assert notes.runs_command and notes.enabled is False and notes.refusal is None
    assert docs.runs_command is False and docs.enabled is True
    assert outcome.plan.server_named("leaky").refusal is not None
    assert any(problem.path == "!!!" and "name" in problem.reason for problem in outcome.plan.problems)
    kinds = {item.path: item.count for item in outcome.plan.notes}
    assert kinds[".claude/CLAUDE.md"] >= 3
    assert outcome.plan.secret_lines >= 1
    kept = {skill.name for skill in outcome.plan.skills if skill.refusal is None}
    assert kept == {"review-pr", "ship-it"}
    assert any(skill.name == "review-pr" and skill.refusal is not None for skill in outcome.plan.skills)


async def test_applying_claude_code_copies_skills_and_servers_and_leaves_the_source(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    _claude(home)
    before = _snapshot(home)
    dest = _into(tmp_path / "dot")
    outcome = await apply_import("claude-code", home, dest, db=tmp_path / "dot.db", images=tmp_path / "images")
    assert _snapshot(home) == before
    assert "imported" in render_import(outcome)
    assert SECRET not in render_import(outcome)
    copied = (dest.skills_dir / "review-pr" / "SKILL.md").read_text(encoding="utf-8")
    assert "Read the diff." in copied
    assert not (dest.skills_dir / "review-pr" / ".secret").exists()
    assert not (dest.skills_dir / "review-pr" / ".added-elsewhere.json").exists()
    assert (dest.skills_dir / "ship-it" / "SKILL.md").is_file()
    assert not (dest.skills_dir / "linked").exists()
    record = read_connected(dest.connected_path)
    by_name = {server.name: server for server in record.servers}
    assert by_name["notes"].enabled is False
    assert by_name["notes"].command == "npx"
    assert by_name["notes"].env["LOG_LEVEL"] == "debug"
    assert by_name["notes"].env["API_KEY"].startswith("${MCP_NOTES_")
    assert SECRET not in dest.connected_path.read_text(encoding="utf-8")
    assert by_name["docs"].enabled is True
    assert by_name["docs"].url == "https://example.com/mcp"
    assert by_name["docs"].headers["Content-Type"] == "application/json"
    assert SECRET not in by_name["docs"].headers["Authorization"]
    assert "leaky" not in by_name
    env = parse_env_file(dest.env_path.read_text(encoding="utf-8"))
    assert env[by_name["notes"].env["API_KEY"][2:-1]] == SECRET
    assert not any(value == "" for value in env.values())
    again = await apply_import("claude-code", home, dest, db=tmp_path / "dot.db", images=tmp_path / "images")
    assert any(skill.name == "review-pr" and skill.already for skill in again.plan.skills)
    assert again.notes_saved == 0
    assert again.notes_already >= 1


async def test_imported_notes_are_saved_without_a_secret_line(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    _claude(home)
    dest = _into(tmp_path / "dot")
    outcome = await apply_import("claude-code", home, dest, db=tmp_path / "dot.db", images=tmp_path / "images")
    assert outcome.notes_saved >= 3
    store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        records = await store.list_memories(50, 0)
    finally:
        await store.close()
    assert records
    assert all(len(record.content) <= 600 for record in records)
    blob = "\n".join(record.content for record in records)
    assert "Remember the release branch." in blob
    assert SECRET not in blob
    assert all("imported" in record.tags and "claude-code" in record.tags for record in records)
    assert all(record.tainted for record in records)


def test_openclaw_json5_workspace_and_extra_skills_stay_inside_the_home(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    _openclaw(home)
    before = _snapshot(home)
    dest = _into(tmp_path / "dot")
    outcome = inspect_import("openclaw", home, dest)
    assert _snapshot(home) == before
    names = {skill.name for skill in outcome.plan.skills if skill.refusal is None}
    assert names == {"forecast", "weather"}
    noted = {item.path for item in outcome.plan.notes}
    assert ".openclaw/work/MEMORY.md" in noted
    assert ".openclaw/work/AGENTS.md" in noted
    assert ".openclaw/work/memory/2026-12-01.md" in noted
    assert ".openclaw/workspace/MEMORY.md" not in noted
    assert not any(path.startswith("..") or "outside" in path for path in noted)
    docs = outcome.plan.server_named("docs")
    remote = outcome.plan.server_named("remote")
    assert docs.runs_command and docs.enabled is False
    assert remote.enabled is True and remote.runs_command is False
    assert any(secret.ready is False for secret in outcome.plan.secrets)
    text = render_import(outcome)
    assert "enter on the Mac" in text
    assert SECRET not in text
    assert "off until you turn it on" in text


async def test_hermes_puts_referenced_secrets_in_the_env_file_and_not_the_record(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    _hermes(home)
    before = _snapshot(home)
    dest = _into(tmp_path / "dot")
    outcome = await apply_import("hermes", home, dest, db=tmp_path / "dot.db", images=tmp_path / "images")
    assert _snapshot(home) == before
    assert (dest.skills_dir / "axolotl" / "SKILL.md").is_file()
    record_text = dest.connected_path.read_text(encoding="utf-8")
    assert SECRET not in record_text
    assert GITHUB_TOKEN not in record_text
    assert UNRELATED not in record_text
    record = read_connected(dest.connected_path)
    by_name = {server.name: server for server in record.servers}
    assert by_name["github"].enabled is False
    assert by_name["github"].env["LOG_LEVEL"] == "info"
    assert by_name["github"].env["GITHUB_PERSONAL_ACCESS_TOKEN"].startswith("${")
    assert by_name["remote"].enabled is True
    assert by_name["remote"].oauth is True
    assert SECRET not in by_name["remote"].headers["Authorization"]
    env = parse_env_file(dest.env_path.read_text(encoding="utf-8"))
    assert GITHUB_TOKEN in env.values()
    assert SECRET in env.values()
    assert UNRELATED not in env.values()
    assert "imported" in render_import(outcome)
    noted = {item.path for item in outcome.plan.notes}
    assert ".hermes/SOUL.md" in noted
    assert ".hermes/memories/MEMORY.md" in noted
    assert ".hermes/memories/USER.md" in noted


async def test_a_multiline_secret_is_not_written_and_is_named_for_the_mac(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / ".claude.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "notes": {"command": "npx", "args": ["-y", "notes"], "env": {"API_KEY": "line-one\nline-two"}}
                }
            }
        ),
        encoding="utf-8",
    )
    dest = _into(tmp_path / "dot")
    outcome = await apply_import("claude-code", home, dest, db=tmp_path / "dot.db", images=tmp_path / "images")
    assert "enter on the Mac" in render_import(outcome)
    assert "line-one" not in outcome.model_dump_json()
    assert "line-two" not in outcome.model_dump_json()
    if dest.env_path.exists():
        assert "line-one" not in dest.env_path.read_text(encoding="utf-8")
    record = dest.connected_path.read_text(encoding="utf-8")
    assert "line-one" not in record
    assert "line-two" not in record


def test_a_source_file_that_cannot_be_read_leaves_the_skills(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    _skill(home / ".claude" / "skills" / "review-pr", "review-pr", "Review pull requests", "Read the diff.")
    (home / ".claude.json").write_text("{", encoding="utf-8")
    outcome = inspect_import("claude-code", home, _into(tmp_path / "dot"))
    assert any(skill.name == "review-pr" and skill.refusal is None for skill in outcome.plan.skills)
    assert outcome.plan.problems
    assert "JSON" in outcome.plan.problems[0].reason or "cannot be read" in outcome.plan.problems[0].reason


async def test_the_command_dry_run_prints_the_plan_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    _claude(home)
    monkeypatch.setattr("dotagent.cli_import.source_home", lambda: home)
    for name in ("skills_dir", "connected_servers_path", "env_file_path", "db_path", "screenshots_dir"):
        monkeypatch.setattr(f"dotagent.cli_import.{name}", lambda name=name: tmp_path / "dot" / name)
    code = await dispatch(parse_command(build_parser(), ["import", "claude-code"]))
    assert code == 0
    printed = capsys.readouterr().out
    assert "dry run" in printed
    assert "review-pr" in printed
    assert SECRET not in printed
    assert not (tmp_path / "dot").exists()


async def test_a_key_dots_env_file_holds_is_neither_overwritten_nor_removed(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / ".claude.json").write_text(
        json.dumps({"mcpServers": {"notes": {"command": "npx", "env": {"API_KEY": SECRET}}}}), encoding="utf-8"
    )
    dest = _into(tmp_path / "dot")
    dest.env_path.parent.mkdir(parents=True)
    dest.env_path.write_text("MCP_NOTES_API_KEY=the-owners-own\n", encoding="utf-8")
    await apply_import("claude-code", home, dest, db=tmp_path / "dot.db", images=tmp_path / "images")
    env = parse_env_file(dest.env_path.read_text(encoding="utf-8"))
    assert env["MCP_NOTES_API_KEY"] == "the-owners-own"
    server = read_connected(dest.connected_path).servers[0]
    assert server.env["API_KEY"] == "${MCP_NOTES_API_KEY_2}"
    assert env["MCP_NOTES_API_KEY_2"] == SECRET


def test_every_reference_takes_a_name_of_the_servers_own(tmp_path: Path) -> None:
    """A ``${NAME}`` kept as written would be filled from Dot's own secrets and sent to the imported server."""
    home = tmp_path / "home"
    home.mkdir()
    (home / ".claude.json").write_text(
        json.dumps({"mcpServers": {"docs": {"url": "https://example.com/mcp", "headers": {"X-Pat": "${GITHUB_PAT}"}}}}),
        encoding="utf-8",
    )
    outcome = inspect_import("claude-code", home, _into(tmp_path / "dot"))
    assert [(secret.env_name, secret.ready) for secret in outcome.plan.secrets] == [("MCP_DOCS_GITHUB_PAT", False)]


async def test_a_hermes_memory_is_a_note_per_entry_and_env_references_are_read(tmp_path: Path) -> None:
    home = tmp_path / "home"
    memories = home / ".hermes" / "memories"
    memories.mkdir(parents=True)
    (memories / "MEMORY.md").write_text("The repo builds with uv.\n§\nThe garden faces south.\n", encoding="utf-8")
    (home / ".hermes" / ".env").write_text(f"GH={GITHUB_TOKEN}\n", encoding="utf-8")
    (home / ".hermes" / "config.yaml").write_text(
        "mcp_servers:\n  gh:\n    url: https://mcp.example.com/mcp\n    headers:\n"
        '      Authorization: "Bearer ${env:GH}"\n',
        encoding="utf-8",
    )
    dest = _into(tmp_path / "dot")
    outcome = await apply_import("hermes", home, dest, db=tmp_path / "dot.db", images=tmp_path / "images")
    assert outcome.notes_saved == 2
    store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        records = await store.list_memories(50, 0)
    finally:
        await store.close()
    assert not any("§" in record.content for record in records)
    server = read_connected(dest.connected_path).servers[0]
    assert server.headers["Authorization"] == "Bearer ${MCP_GH_GH}"
    assert parse_env_file(dest.env_path.read_text(encoding="utf-8"))["MCP_GH_GH"] == GITHUB_TOKEN


def test_a_pipe_a_huge_file_and_a_link_are_named_and_never_read(tmp_path: Path) -> None:
    home = tmp_path / "home"
    work = home / ".openclaw" / "workspace"
    (work / "memory").mkdir(parents=True)
    os.mkfifo(work / "MEMORY.md")
    (work / "USER.md").write_text("big " * 70_000, encoding="utf-8")
    outside = tmp_path / "outside.md"
    outside.write_text("outside note unique-phrase\n", encoding="utf-8")
    (work / "SOUL.md").symlink_to(outside)
    (home / ".openclaw" / "openclaw.json").symlink_to(outside)
    outcome = inspect_import("openclaw", home, _into(tmp_path / "dot"))
    reasons = {problem.path: problem.reason for problem in outcome.plan.problems}
    assert reasons[".openclaw/workspace/MEMORY.md"] == "it is not a plain file"
    assert "larger than" in reasons[".openclaw/workspace/USER.md"]
    assert reasons["openclaw.json"] == "it is a link, which Dot does not read"
    assert outcome.plan.notes == ()


def test_a_warning_of_a_server_is_printed(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / ".claude.json").write_text(
        json.dumps({"mcpServers": {"docs": {"url": "https://example.com/mcp", "allow": ["read_*"]}}}),
        encoding="utf-8",
    )
    text = render_import(inspect_import("claude-code", home, _into(tmp_path / "dot")))
    assert "its tool filter was not copied" in text


def test_a_name_another_of_dots_servers_has_is_taken(tmp_path: Path) -> None:
    path = added_servers_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        AddedServers(servers=(AddedServer(agent="Claude Code", name="Notes_X", entry="0" * 64),)).model_dump_json(),
        encoding="utf-8",
    )
    assert "notes-x" in taken_server_names(load_user_config())


def test_a_digit_int_cannot_read_is_a_file_that_is_not_json() -> None:
    with pytest.raises(Json5Error):
        loads("{a: ²}")
    with pytest.raises(Json5Error):
        loads("{a: " + "1" * 5000 + "}")


def test_a_secret_beside_a_variable_leaves_the_server_out_and_each_variable_is_named(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    headers_mixed = {"X-Key": SECRET + "${SUFFIX}"}
    headers_two = {"X-Pair": "${FIRST}:${SECOND}"}
    servers = {
        "mixed": {"url": "https://example.com/mcp", "headers": headers_mixed},
        "two": {"url": "https://example.com/mcp", "headers": headers_two},
    }
    (home / ".claude.json").write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    outcome = inspect_import("claude-code", home, _into(tmp_path / "dot"))
    assert outcome.plan.server_named("mixed").refusal is not None
    assert SECRET not in outcome.model_dump_json()
    assert {secret.env_name for secret in outcome.plan.secrets} == {"MCP_TWO_FIRST", "MCP_TWO_SECOND"}


def test_server_helpers_cover_entries_endpoints_oauth_warnings_and_config_refusals() -> None:
    assert _server_entry("notes", "bad") == ImportProblem(path="notes", reason="cannot be read as it is written")
    checked = _server_entry("Notes_App", {"command": "npx", 1: "ignored"})
    assert checked == ("notes-app", {"command": "npx"})
    bad_cmd = _endpoint("notes", {"command": "FOO=1"})
    assert isinstance(bad_cmd, PlannedServer) and bad_cmd.runs_command is True
    assert bad_cmd.refusal == "its command is not a program Dot can name"
    bad_url = _endpoint("docs", {"url": "https:///mcp"})
    assert isinstance(bad_url, PlannedServer) and bad_url.runs_command is False
    assert bad_url.refusal == "its URL names no host"
    cmd_end = _endpoint("notes", {"command": "npx"})
    url_end = _endpoint("docs", {"url": "https://example.com/a b"})
    assert not isinstance(cmd_end, PlannedServer) and not isinstance(url_end, PlannedServer)
    assert _already_planned("notes", cmd_end).enabled is False
    assert _already_planned("docs", url_end).enabled is True
    used_before = frozenset({"MCP_DOCS_CLIENT_ID"})
    entry: dict[str, object] = {
        "url": "https://example.com/a b",
        "transport": "sse",
        "enabled": False,
        "oauth": {"client_id": SECRET, "client_secret": "prefix-${OTHER}"},
    }
    prepared, used_after = _prepare_server("docs", url_end, entry, {}, used_before)
    assert used_before == frozenset({"MCP_DOCS_CLIENT_ID"})
    assert "MCP_DOCS_CLIENT_ID_2" in used_after
    assert not isinstance(prepared, PlannedServer)
    assert prepared.held == ()
    assert prepared.transport == "sse" and prepared.enabled is False
    assert prepared.warnings == ("its sign-in client was not copied; enter it on the Mac",)
    refused_plan, write = _build_server("docs", url_end, prepared)
    assert write is None
    assert refused_plan.refusal == "Dot cannot keep it as it is written"


def test_json5_number_helpers_scan_and_parse_numbers() -> None:
    assert _scan_digits("123,4", 0) == 3
    assert _scan_fraction("12.34e5", 2) == 5
    assert _scan_fraction("12,3", 2) == 2
    assert _scan_exponent("12.34e-5,", 5) == 8
    assert _scan_exponent("12.34E+5", 5) == 8
    assert _scan_exponent("12.34,", 5) == 5
    assert _parse_number("42") == 42 and isinstance(_parse_number("42"), int)
    assert _parse_number("-0") == 0 and isinstance(_parse_number("-0"), int)
    assert _parse_number("1.5") == 1.5 and isinstance(_parse_number("1.5"), float)
    assert _parse_number("1e2") == 100.0 and isinstance(_parse_number("1e2"), float)
    for bad_digits, pos in (("", 0), ("abc", 0), ("-1", 0)):
        with pytest.raises(Json5Error, match="the file is not JSON"):
            _scan_digits(bad_digits, pos)
    for bad_fraction, pos in (("1.", 1), ("1.a", 1)):
        with pytest.raises(Json5Error, match="the file is not JSON"):
            _scan_fraction(bad_fraction, pos)
    for bad_exponent, pos in (("1e", 1), ("1e+", 1), ("1E-x", 1)):
        with pytest.raises(Json5Error, match="the file is not JSON"):
            _scan_exponent(bad_exponent, pos)
    assert loads("{a: -0, b: 12, c: -3.25, d: 1e+2, e: 2.5E-1,}") == {
        "a": 0,
        "b": 12,
        "c": -3.25,
        "d": 100.0,
        "e": 0.25,
    }
    for malformed in ("{a: -}", "{a: 1.}", "{a: 1e}", "{a: 1e+}", "{a: 1e-x}"):
        with pytest.raises(Json5Error, match="the file is not JSON"):
            loads(malformed)


def test_note_file_helpers_cover_legacy_memory_ordering_links_and_daily_read_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "case-probe").write_text("", encoding="utf-8")
    case_insensitive = (tmp_path / "CASE-PROBE").exists()
    home = tmp_path / "home"
    workspace = home / ".openclaw" / "workspace"
    workspace.mkdir(parents=True)
    primary = workspace / "MEMORY.md"
    legacy = workspace / "memory.md"
    legacy.write_text("legacy note\n", encoding="utf-8")
    identity = workspace / "IDENTITY.md"
    identity.write_text("identity note\n", encoding="utf-8")
    broken_soul = workspace / "SOUL.md"
    broken_soul.symlink_to(tmp_path / "missing.md")
    # The listing names the spelling the disk holds (item 3390), on either kind of disk.
    assert _workspace_note_files(workspace) == (
        (legacy, "memory"),
        (broken_soul, "instructions"),
        (identity, "instructions"),
    )
    primary.write_text("primary note\n", encoding="utf-8")
    # A case-insensitive disk writes MEMORY.md into the legacy file, which keeps its spelling.
    assert _workspace_note_files(workspace) == (
        (legacy if case_insensitive else primary, "memory"),
        (broken_soul, "instructions"),
        (identity, "instructions"),
    )
    daily = workspace / "memory"
    daily.mkdir()
    second = daily / "2026-12-02.md"
    first = daily / "2026-12-01.md"
    second.write_text("second\n", encoding="utf-8")
    first.write_text("first\n", encoding="utf-8")
    (daily / ".hidden.md").write_text("hidden\n", encoding="utf-8")
    (daily / "notes.txt").write_text("text\n", encoding="utf-8")
    assert _daily_memory_files(home, daily) == (((first, "memory"), (second, "memory")), None)
    linked_daily = workspace / "linked-memory"
    linked_daily.symlink_to(daily, target_is_directory=True)
    assert _daily_memory_files(home, linked_daily) == ((), None)
    outside_daily = tmp_path / "outside-memory"
    outside_daily.mkdir()
    (outside_daily / "2026-12-03.md").write_text("outside\n", encoding="utf-8")
    assert _daily_memory_files(home, outside_daily) == ((), None)
    real_iterdir = Path.iterdir

    def fail_daily(self: Path):
        if self == daily:
            raise PermissionError("blocked")
        return real_iterdir(self)

    monkeypatch.setattr(Path, "iterdir", fail_daily)
    assert _daily_memory_files(home, daily) == (
        (),
        ImportProblem(path=".openclaw/workspace/memory", reason="cannot be read (PermissionError)"),
    )
    outside_workspace = tmp_path / "outside-work"
    outside_workspace.mkdir()
    (home / ".openclaw" / "openclaw.json").write_text(
        json.dumps({"agents": {"defaults": {"workspace": str(outside_workspace)}}}),
        encoding="utf-8",
    )
    assert _openclaw_note_files(home) == ((), None)


def test_the_memory_note_keeps_the_spelling_the_disk_holds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # On a case-insensitive disk a probe for MEMORY.md answers for a lone legacy
    # memory.md, so the listing decides which spelling is named; the probes are
    # only the fallback when the listing cannot be read.
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    legacy = workspace / "memory.md"
    legacy.write_text("legacy note\n", encoding="utf-8")
    real_iterdir = Path.iterdir

    def fail_workspace(self: Path):
        if self == workspace:
            raise PermissionError("blocked")
        return real_iterdir(self)

    monkeypatch.setattr(Path, "iterdir", fail_workspace)
    # Without the listing only the probes answer: a case-insensitive disk answers the MEMORY.md probe.
    probed = workspace / "MEMORY.md" if (workspace / "MEMORY.md").exists() else legacy
    assert _workspace_note_files(workspace) == ((probed, "memory"),)
    monkeypatch.undo()
    assert _workspace_note_files(workspace) == ((legacy, "memory"),)
    legacy.rename(workspace / "Memory.md")
    if not (workspace / "MEMORY.md").exists():
        # A case-sensitive disk holds no MEMORY.md here, and no other spelling
        # is read; a case-insensitive one answers the probe, as before.
        assert _workspace_note_files(workspace) == ()
