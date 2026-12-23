"""Unit tests for hot-path caches in secrets, held_secrets, and Store.list_rules (item 2926)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

import dotagent.agent.held_secrets as held_mod
import dotagent.secrets as secrets_mod
from dotagent.agent.held_secrets import HOLD_S, all_held_values, save_secret
from dotagent.secrets import known_secrets, remove_env_value, write_env_value
from dotagent.store.db import Store


def test_known_secrets_caches_env_file_and_invalidates_on_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home_a = tmp_path / "home_a"
    home_b = tmp_path / "home_b"
    monkeypatch.setenv("DOT_HOME", str(home_a))
    env_a = home_a / ".env"
    write_env_value(env_a, "ALPHA_KEY", "alpha-secret-value-12345")

    parse_calls = 0
    real_parse = secrets_mod.parse_env_file

    def counting_parse(text: str) -> dict[str, str]:
        nonlocal parse_calls
        parse_calls += 1
        return real_parse(text)

    monkeypatch.setattr(secrets_mod, "parse_env_file", counting_parse)

    first = known_secrets(filled=False)
    second = known_secrets(filled=False)
    assert "alpha-secret-value-12345" in first
    assert first == second
    assert parse_calls == 1

    # Write a new secret through write_env_value: cache must see it immediately.
    write_env_value(env_a, "BETA_KEY", "beta-secret-value-67890")
    third = known_secrets(filled=False)
    assert "beta-secret-value-67890" in third
    assert "alpha-secret-value-12345" in third

    # Remove a secret: cache must drop it immediately.
    assert remove_env_value(env_a, "ALPHA_KEY") is True
    fourth = known_secrets(filled=False)
    assert "alpha-secret-value-12345" not in fourth
    assert "beta-secret-value-67890" in fourth

    # Switch DOT_HOME to a different folder: must not leak home_a's cached values.
    monkeypatch.setenv("DOT_HOME", str(home_b))
    fifth = known_secrets(filled=False)
    assert "beta-secret-value-67890" not in fifth


def test_all_held_values_caches_files_and_respects_expiry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    save_secret("thr_cache_test", "TOKEN_A", "Token A", "super-secret-held-token-999", now=1_000.0)

    read_calls = 0
    real_read_with_stat = held_mod._read_with_stat

    def counting_read(
        path: Path,
    ) -> tuple[held_mod._HeldStatSig, dict[str, dict[str, object]]] | None:
        nonlocal read_calls
        read_calls += 1
        return real_read_with_stat(path)

    monkeypatch.setattr(held_mod, "_read_with_stat", counting_read)

    first = all_held_values(now=1_010.0)
    second = all_held_values(now=1_020.0)
    assert "super-secret-held-token-999" in first
    assert first == second
    assert read_calls == 1

    # Past expiry: still expires accurately without re-reading disk.
    expired = all_held_values(now=1_000.0 + HOLD_S + 10.0)
    assert "super-secret-held-token-999" not in expired
    assert read_calls == 1

    # Updating the secret writes a new file stat: cache must pick it up and cache the new version.
    save_secret("thr_cache_test", "TOKEN_B", "Token B", "brand-new-held-token-888", now=1_000.0 + HOLD_S + 20.0)
    calls_after_save = read_calls
    refreshed = all_held_values(now=1_000.0 + HOLD_S + 30.0)
    refreshed_again = all_held_values(now=1_000.0 + HOLD_S + 35.0)
    assert "brand-new-held-token-888" in refreshed
    assert refreshed == refreshed_again
    assert read_calls == calls_after_save + 1


async def test_store_list_rules_caches_and_invalidates_on_mutations(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "images")
    try:
        r1 = await store.add_rule("allow", "read_file", ".*", "allow reads")
        r2 = await store.add_rule("ask", "shell", "rm -rf", "ask before rm")

        with patch.object(store, "_all", wraps=store._all) as spy_all:
            first = await store.list_rules()
            second = await store.list_rules()
            assert [r.id for r in first] == [r1.id, r2.id]
            assert first == second
            assert spy_all.call_count == 1

        await store.set_rule_enabled(r1.id, False)
        toggled = await store.list_rules()
        assert next(r for r in toggled if r.id == r1.id).enabled is False

        await store.delete_rule(r2.id)
        remaining = await store.list_rules()
        assert [r.id for r in remaining] == [r1.id]

        # Concurrent mutation during an in-flight read must not cache stale rows.
        store._invalidate_rules_cache()
        real_all = store._all
        added_mid_flight = False

        async def racing_all(sql: str, params: tuple[object, ...]) -> list[object]:
            nonlocal added_mid_flight
            rows = await real_all(sql, params)
            if not added_mid_flight and "FROM rules" in sql:
                added_mid_flight = True
                store._invalidate_rules_cache()
            return list(rows)

        with patch.object(store, "_all", side_effect=racing_all):
            await store.list_rules()
        assert store._rules_cache is None
    finally:
        await store.close()


def test_known_secrets_propagates_env_permission_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    env = tmp_path / ".env"
    write_env_value(env, "API_KEY", "secret-must-not-fail-open")
    # Warm the cache first: chmod 0o000 must still raise PermissionError without manual invalidation.
    assert "secret-must-not-fail-open" in known_secrets(filled=False)
    env.chmod(0o000)
    try:
        with pytest.raises(PermissionError):
            known_secrets(filled=False)
    finally:
        env.chmod(0o600)
    # Deleting .env must clear cached secret values from RAM.
    env.unlink()
    assert "secret-must-not-fail-open" not in known_secrets(filled=False)
    assert secrets_mod._env_cache_key is None
    assert secrets_mod._env_cache_values == {}


def test_all_held_values_does_not_cache_transient_read_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    save_secret("thr_transient_err", "TOK", "Tok", "transient-secret-value-777", now=1_000.0)
    real_read_with_stat = held_mod._read_with_stat
    fail_once = True

    def flaky_read(
        path: Path,
    ) -> tuple[held_mod._HeldStatSig, dict[str, dict[str, object]]] | None:
        nonlocal fail_once
        if fail_once:
            fail_once = False
            return None
        return real_read_with_stat(path)

    monkeypatch.setattr(held_mod, "_read_with_stat", flaky_read)
    assert all_held_values(now=1_005.0) == ()
    # Next call sees identical file stat and must still read & mask the secret.
    assert "transient-secret-value-777" in all_held_values(now=1_006.0)


async def test_store_list_rules_sees_cross_process_commit_and_rollback(tmp_path: Path) -> None:
    db_path = tmp_path / "dot.sqlite3"
    img_dir = tmp_path / "images"
    store_a = await Store.open(db_path, img_dir)
    store_b = await Store.open(db_path, img_dir)
    try:
        r1 = await store_a.add_rule("allow", "shell", "echo .*", "allow echo")
        assert [r.id for r in await store_a.list_rules()] == [r1.id]
        # Another process/connection adds an ask rule and deletes r1.
        r2 = await store_b.add_rule("ask", "shell", "rm .*", "ask before rm")
        await store_b.delete_rule(r1.id)
        # store_a must immediately observe the cross-connection commit via PRAGMA data_version.
        assert [r.id for r in await store_a.list_rules()] == [r2.id]

        # A failed/rolled-back commit must leave the cache invalidated so r2 stays visible.
        with (
            patch.object(store_a._db, "commit", side_effect=RuntimeError("simulated commit failure")),
            pytest.raises(RuntimeError, match="simulated commit failure"),
        ):
            await store_a.delete_rule(r2.id)
        assert store_a._rules_cache is None
        assert [r.id for r in await store_a.list_rules()] == [r2.id]
    finally:
        await store_b.close()
        await store_a.close()


def test_all_held_values_prunes_cache_when_last_file_is_deleted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    save_secret("thr_prune_test", "TOK", "Tok", "ephemeral-secret-value-1234", now=1_000.0)
    assert "ephemeral-secret-value-1234" in all_held_values(now=1_005.0)
    folder = held_mod.held_dir()
    for p in folder.glob("*.json"):
        p.unlink()
    assert all_held_values(now=1_010.0) == ()
    assert not any(k.startswith(str(folder)) for k in held_mod._held_file_cache)
