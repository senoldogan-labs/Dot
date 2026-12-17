"""Pure helpers extracted from ``dotagent.vault.items.VaultItems.import_logins`` (item 3349)."""

from pydantic import SecretStr

from dotagent.store.models import VaultRecord
from dotagent.vault import items as vault_items
from dotagent.vault.csvimport import ALREADY_SAVED, CHANGED_MEANWHILE, NO_ROOM, ParsedExport, ParsedLogin


def test_saved_logins_and_partition_keep_first_saved_login_per_site_and_username() -> None:
    first = VaultRecord(id="v1", kind="login", label="x.io", website="X.io", username="Ada", created_at=1, updated_at=2)
    second = VaultRecord(
        id="v2", kind="login", label="x.io", website="x.io", username="ada", created_at=3, updated_at=4
    )
    contact = VaultRecord(id="v3", kind="contact", label="Home", created_at=1, updated_at=1)
    saved = vault_items._saved_logins([contact, first, second])
    assert saved == {("x.io", "ada"): first}
    logins = (
        ParsedLogin(website="https://x.io", username="ada", password=SecretStr("p1"), notes=None),
        ParsedLogin(website="https://y.io", username="", password=SecretStr("p2"), notes=SecretStr("n")),
    )
    wanted, matched = vault_items._partition_import_logins(logins, saved)
    assert wanted == (logins[1],) and len(matched) == 1
    assert (matched[0].item_id, matched[0].seen_at) == ("v1", 2.0)


def test_prepare_import_batch_skips_used_ids_without_mutating_caller_set() -> None:
    used = frozenset({"vlt_taken"})
    ids = iter(["vlt_taken", "vlt_fresh", "vlt_fresh", "vlt_second"])
    batch = (
        ParsedLogin(website="https://a.example", username="alice", password=SecretStr("pw-a"), notes=None),
        ParsedLogin(website="https://b.example", username="", password=SecretStr("pw-b"), notes=SecretStr("memo")),
    )
    records, entries, next_used = vault_items._prepare_import_batch(batch, used, 100.0, lambda _: next(ids))
    assert used == frozenset({"vlt_taken"})
    assert next_used == frozenset({"vlt_taken", "vlt_fresh", "vlt_second"})
    assert [(record.id, record.username) for record in records] == [("vlt_fresh", "alice"), ("vlt_second", None)]
    assert set(entries["vlt_fresh"]) == {"password"}
    assert entries["vlt_second"]["password"].get_secret_value() == "pw-b"
    assert entries["vlt_second"]["notes"].get_secret_value() == "memo"


def test_renew_skip_reason_and_report_cap_named_updates() -> None:
    assert vault_items._renew_skip_reason("same") == ALREADY_SAVED
    assert vault_items._renew_skip_reason("no_room") == NO_ROOM
    assert vault_items._renew_skip_reason("gone") == CHANGED_MEANWHILE
    parsed = ParsedExport(format="safari", logins=(), rows=60, skipped={NO_ROOM: 2}, notes_left_out=1)
    added = vault_items._BatchImportResult(imported=3, stopped=None, refused=False)
    names = tuple(f"site{n}.example · u{n}" for n in range(55))
    compared = vault_items._RenewResult(updated=55, renewed=names, skipped={NO_ROOM: 2})
    report = vault_items._build_import_report(parsed, added, compared)
    assert (report.format, report.imported, report.updated, len(report.updated_logins)) == ("Safari", 3, 55, 50)
    assert report.updated_logins[-1] == "site49.example · u49"
