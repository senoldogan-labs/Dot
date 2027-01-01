"""The two halves of the offline smoke tests are complements (item 2714): what a pull request's Linux shards leave
out is exactly what its Mac runs (smoke-macos.yml), so no test falls between them."""

from __future__ import annotations

from .linux_smoke import MACOS_IMPORTS, MACOS_TESTS, macos_test_reason, needs_macos


def test_a_file_linux_cannot_import_is_all_macos() -> None:
    for name in MACOS_IMPORTS:
        assert needs_macos(f"tests/smoke/{name}::test_anything[param]")
        assert macos_test_reason(f"tests/smoke/{name}::test_anything") is None, "the tsv need not name such a file"


def test_a_test_the_tsv_names_is_macos_and_any_other_is_not() -> None:
    named: str = next(iter(MACOS_TESTS))
    assert needs_macos(f"tests/smoke/{named}")
    assert not needs_macos("tests/smoke/test_a_portable_file.py::test_a_portable_test")
