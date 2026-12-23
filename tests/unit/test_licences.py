"""What Settings › System › Open source licences reads (item 371): the licence a package's metadata names (its SPDX
expression, else the first line of its License field, else its classifiers), the page it is known by, and what a notice
of Dot's own files covers, from where it is."""

from pathlib import Path

from dotagent.server.licences import bundled_notices, licence_of, notice_name, url_of
from dotagent.server.shared_assets import ASSET_DIR


def test_a_packages_licence_is_its_expression_else_its_field_else_its_classifiers() -> None:
    assert licence_of("MIT OR Apache-2.0", "MIT", []) == "MIT OR Apache-2.0"
    assert licence_of(None, "BSD-3-Clause", []) == "BSD-3-Clause"
    whole: str = "Copyright (c) 2024 Someone\n\nPermission is hereby granted, free of charge, to any person"
    assert licence_of(None, whole, []) == "Copyright (c) 2024 Someone"
    classifiers: list[str] = [
        "Programming Language :: Python :: 3",
        "License :: OSI Approved :: MIT License",
        "License :: OSI Approved :: MIT License",
    ]
    assert licence_of(None, "UNKNOWN", classifiers) == "MIT License"
    assert licence_of(None, None, ["Topic :: Internet"]) == ""


def test_a_packages_page_is_its_home_else_the_url_its_labels_name_else_the_first() -> None:
    assert url_of("https://home.example", ["Source, https://src.example"]) == "https://home.example"
    assert url_of(None, ["Docs, https://docs.example", "Source, https://src.example"]) == "https://src.example"
    assert url_of("UNKNOWN", ["Docs, https://docs.example"]) == "https://docs.example"
    assert url_of(None, []) == ""
    # Only a web page's address is a link: a package's metadata may name anything.
    assert url_of("javascript:alert(1)", ["Source, javascript:alert(2)", "Docs, https://docs.example"]) == (
        "https://docs.example"
    )


def test_a_notice_is_named_for_what_follows_licence_or_for_its_folder(tmp_path: Path) -> None:
    assert notice_name(Path("fonts/LICENSE-Inter.txt")) == "Inter"
    assert notice_name(Path("icons/plugins/LICENSE")) == "icons/plugins"
    (tmp_path / "fonts").mkdir()
    (tmp_path / "fonts" / "LICENSE-Inter.txt").write_text("SIL Open Font License\n", encoding="utf-8")
    (tmp_path / "fonts" / "Inter.woff2").write_bytes(b"\0")
    notices = bundled_notices(tmp_path)
    assert [(notice.name, notice.path, notice.text) for notice in notices] == [
        ("Inter", "fonts/LICENSE-Inter.txt", "SIL Open Font License\n")
    ]


def test_everything_dot_took_from_others_keeps_its_notice() -> None:
    """Items 3922 and 3853: what the phone draws from others' work (the bot faces, the AI services' marks, the theme
    colours) kept its notices when the web interface that held them went."""
    assert {notice.name for notice in bundled_notices(ASSET_DIR)} == {
        "Inter",
        "GeistMono",
        "icons/plugins",
        "bot-faces",
        "ai-service-marks",
        "theme-colours",
    }
