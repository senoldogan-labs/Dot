"""``dotx scope`` and the store it writes (item 1888): a bug bounty program's hosts in one file, filled in one command,
so no run and no owner hand-edits a toml block, and the gate of `recon` and `security_scan` reads it on every call."""

from pathlib import Path

import pytest

from dotagent import scopes
from dotagent.cli_commands import (
    ScopeAddCommand,
    ScopeCheckCommand,
    ScopeListCommand,
    ScopeRemoveCommand,
)
from dotagent.cli_scope import dispatch
from dotagent.config import ReconAuthority, ReconConfig, ReconScope, load_default_config


def test_a_scope_written_by_one_command_is_read_back_with_its_rules(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(scopes, "scopes_path", lambda: tmp_path / "scopes.toml")
    entry, replaced = scopes.add_scope(
        "Bugcrowd · Klaviyo",
        ("a.klaviyo.com", "klaviyo.com"),
        url="https://bugcrowd.com/engagements/klaviyo-og",
        note="no scanners; 5 req/s",
    )
    assert not replaced
    held = scopes.load_scopes()
    assert len(held) == 1
    assert held[0] == entry
    assert held[0].note == "no scanners; 5 req/s"
    assert held[0].url == "https://bugcrowd.com/engagements/klaviyo-og"


def test_rules_of_several_lines_and_control_characters_are_read_back_as_written(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(scopes, "scopes_path", lambda: tmp_path / "scopes.toml")
    note: str = 'No scanners.\nAt most 5 req/s.\r\n\tNo "DoS" \\ no social engineering\x07.'
    entry, _ = scopes.add_scope("HackerOne · Acme", ("acme.com",), url="", note=note)
    [held] = scopes.load_scopes()
    assert held == entry and held.note == note


def test_a_scope_that_would_not_read_back_leaves_the_file_as_it_was(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(scopes, "scopes_path", lambda: tmp_path / "scopes.toml")
    scopes.add_scope("HackerOne · Acme", ("acme.com",), url="", note="kept")
    kept: str = (tmp_path / "scopes.toml").read_text(encoding="utf-8")
    monkeypatch.setattr(scopes, "_quoted", lambda text: f'"{text}" x')
    with pytest.raises(scopes.ScopesFileError):
        scopes.add_scope("Bugcrowd · Other", ("other.org",), url="", note="")
    assert (tmp_path / "scopes.toml").read_text(encoding="utf-8") == kept


def test_an_unreadable_store_covers_no_host_where_a_scope_only_adds_context(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(scopes, "scopes_path", lambda: tmp_path / "scopes.toml")
    (tmp_path / "scopes.toml").write_text("[[scopes]\n", encoding="utf-8")
    recon: ReconConfig = ReconConfig(owned_hosts=("mine.dev",), scopes=())
    assert scopes.authorising_if_readable("acme.com", recon) is None
    assert scopes.authorising_if_readable("mine.dev", recon) == ReconAuthority(program=None, note="")
    with pytest.raises(scopes.ScopesFileError):
        scopes.authorising("acme.com", recon)


def test_a_second_add_of_the_same_program_replaces_it_and_keeps_the_others(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(scopes, "scopes_path", lambda: tmp_path / "scopes.toml")
    scopes.add_scope("Bugcrowd · Klaviyo", ("klaviyo.com",))
    scopes.add_scope("YesWeHack · ATG", ("atg.se",))
    _entry, replaced = scopes.add_scope("bugcrowd · klaviyo", ("a.klaviyo.com",))
    assert replaced
    held = {scope.program: scope for scope in scopes.load_scopes()}
    assert set(held) == {"bugcrowd · klaviyo", "YesWeHack · ATG"}
    assert held["bugcrowd · klaviyo"].hosts == ("a.klaviyo.com",)


def test_remove_takes_one_program_and_says_whether_it_was_there(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(scopes, "scopes_path", lambda: tmp_path / "scopes.toml")
    scopes.add_scope("Bugcrowd · Klaviyo", ("klaviyo.com",))
    assert scopes.remove_scope("Bugcrowd · Klaviyo")
    assert not scopes.remove_scope("Bugcrowd · Klaviyo")
    assert scopes.load_scopes() == ()


def test_the_gate_reads_the_store_a_name_covers_its_subdomains_and_the_own_list_comes_first(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(scopes, "scopes_path", lambda: tmp_path / "scopes.toml")
    scopes.add_scope("Bugcrowd · Klaviyo", ("klaviyo.com",), note="5 req/s")
    recon = ReconConfig(owned_hosts=("example.com",))
    assert scopes.authorising("api.klaviyo.com", recon) == ReconAuthority(program="Bugcrowd · Klaviyo", note="5 req/s")
    assert scopes.authorising("klaviyo.com", recon) == ReconAuthority(program="Bugcrowd · Klaviyo", note="5 req/s")
    assert scopes.authorising("evilklaviyo.com", recon) is None
    assert scopes.authorising("example.com", recon) == ReconAuthority(program=None, note="")
    assert scopes.authorising("elsewhere.test", recon) is None


def test_a_scope_added_while_a_run_is_working_holds_on_the_next_call(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(scopes, "scopes_path", lambda: tmp_path / "scopes.toml")
    recon = ReconConfig()
    assert scopes.authorising("atg.se", recon) is None
    scopes.add_scope("YesWeHack · ATG", ("atg.se",))
    assert scopes.authorising("www.atg.se", recon) == ReconAuthority(program="YesWeHack · ATG", note="")


async def test_the_command_writes_and_lists_what_was_typed(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(scopes, "scopes_path", lambda: tmp_path / "scopes.toml")
    added = await dispatch(
        ScopeAddCommand(
            name="scope-add",
            program="Bugcrowd · Klaviyo",
            hosts=["a.klaviyo.com, mcp.klaviyo.com"],
            url="https://bugcrowd.com/engagements/klaviyo-og",
            note="no scanners",
        )
    )
    assert added == 0
    assert "mcp.klaviyo.com" in capsys.readouterr().out
    assert await dispatch(ScopeListCommand(name="scope-list")) == 0
    listed = capsys.readouterr().out
    assert "Bugcrowd · Klaviyo" in listed and "a.klaviyo.com" in listed


async def test_check_answers_who_covers_a_url_and_who_does_not(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(scopes, "scopes_path", lambda: tmp_path / "scopes.toml")
    scopes.add_scope("Bugcrowd · Klaviyo", ("klaviyo.com",), note="5 req/s")
    monkeypatch.setattr("dotagent.cli_scope.load_user_config", load_default_config)
    assert await dispatch(ScopeCheckCommand(name="scope-check", target="https://api.klaviyo.com/v1/x")) == 0
    assert "Bugcrowd · Klaviyo" in capsys.readouterr().out
    assert await dispatch(ScopeCheckCommand(name="scope-check", target="https://example.com")) == 1
    assert "no scope covers it" in capsys.readouterr().out


async def test_removing_something_that_is_not_kept_says_so(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(scopes, "scopes_path", lambda: tmp_path / "scopes.toml")
    assert await dispatch(ScopeRemoveCommand(name="scope-remove", program="Nobody")) == 1
    assert "No scope of 'Nobody'" in capsys.readouterr().out


@pytest.mark.parametrize(
    "arguments",
    [
        ["scope", "list"],
        ["scope", "add", "--program", "A · B", "--hosts", "a.com,b.com", "--url", "https://x.test", "--note", "slow"],
        ["scope", "check", "https://a.com/x"],
    ],
)
def test_the_cli_reads_every_scope_command(arguments: list[str]) -> None:
    from dotagent.cli import build_parser, parse_command

    command = parse_command(build_parser(), arguments)
    assert command.name.startswith("scope-")


def test_a_broken_scopes_file_is_named_not_skipped(tmp_path: Path, monkeypatch) -> None:
    """A file that is not TOML, or a scope in it that is not valid, raises with the file named: no scope is dropped
    without a word."""
    path: Path = tmp_path / "scopes.toml"
    monkeypatch.setattr(scopes, "scopes_path", lambda: path)
    path.write_text("[[scopes]\nprogram = ", encoding="utf-8")
    with pytest.raises(scopes.ScopesFileError, match="not valid TOML"):
        scopes.load_scopes()
    path.write_text('[[scopes]]\nprogram = "Acme"\nhosts = ["*.acme.com"]\n', encoding="utf-8")
    with pytest.raises(scopes.ScopesFileError, match="scope 1 is not a valid scope"):
        scopes.load_scopes()
    path.write_text('[[scopes]]\nhosts = ["acme.com"]\n', encoding="utf-8")
    with pytest.raises(scopes.ScopesFileError, match="scope 1 is not a valid scope"):
        scopes.load_scopes()
    path.write_bytes(b'[[scopes]]\nprogram = "\xff\xfe"\n')
    with pytest.raises(scopes.ScopesFileError, match="cannot be read as UTF-8"):
        scopes.load_scopes()
    path.unlink()
    path.mkdir()
    with pytest.raises(scopes.ScopesFileError, match="cannot be read"):
        scopes.load_scopes()


async def test_an_add_with_a_bad_host_says_so_in_one_line(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(scopes, "scopes_path", lambda: tmp_path / "scopes.toml")
    code: int = await dispatch(
        ScopeAddCommand(name="scope-add", program="Acme", hosts=("https://acme.com/x",), url="", note="")
    )
    out: str = capsys.readouterr().out
    assert code == 1
    assert out.startswith("The scope of 'Acme' was not written:")
    assert "Traceback" not in out
    assert not (tmp_path / "scopes.toml").exists()


def test_merging_joins_new_hosts_and_keeps_the_held_ones() -> None:
    held = (ReconScope(program="HackerOne · Acme", hosts=("owner.acme.com",), note="the owner's"),)
    kept, change = scopes.merged(
        held, ReconScope(program="hackerone · acme", hosts=("acme.com", "owner.acme.com"), url="https://h1/acme")
    )
    assert kept == (
        ReconScope(
            program="HackerOne · Acme",
            hosts=("owner.acme.com", "acme.com"),
            url="https://h1/acme",
            note="the owner's",
        ),
    )
    assert change.added == ("acme.com",) and not change.created
    # A later run's rules and page never replace the held ones.
    same, nothing = scopes.merged(
        kept, ReconScope(program="HackerOne · Acme", hosts=("acme.com",), url="https://else", note="anything goes")
    )
    assert same == kept and nothing.added == ()
    fresh, made = scopes.merged(kept, ReconScope(program="Bugcrowd · Other", hosts=("other.org",), source_run="run_1"))
    assert made.created and made.added == ("other.org",) and fresh[-1].source_run == "run_1"


def test_removing_hosts_keeps_the_rest_and_drops_a_scope_left_empty() -> None:
    held = (
        ReconScope(program="HackerOne · Acme", hosts=("owner.acme.com", "acme.com")),
        ReconScope(program="Bugcrowd · Other", hosts=("other.org",)),
    )
    kept, change = scopes.without_hosts(held, "hackerone · acme", ("acme.com", "never.held"))
    assert change.removed == ("acme.com",) and change.scope_left
    assert kept[0].hosts == ("owner.acme.com",)
    emptied, gone = scopes.without_hosts(kept, "Bugcrowd · Other", ("other.org",))
    assert gone == scopes.Removed(removed=("other.org",), scope_left=False)
    assert [scope.program for scope in emptied] == ["HackerOne · Acme"]
