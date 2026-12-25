"""Plugin archives are bounded while streaming, and failed unpacks leave no folder (item 3678)."""

import io
import tarfile
from datetime import date
from pathlib import Path

import pytest

from dotagent.core.errors import ArchiveRefused
from dotagent.plugins import archive as archives
from dotagent.plugins.gallery import GalleryEntry, unpack
from dotagent.plugins.scout import loadable_skills, skill_folders

_TOP: str = "acme-skills-" + "a" * 40
_SKILL: bytes = b"---\nname: alpha\ndescription: Does alpha.\n---\n\nGo.\n"


def _entry() -> GalleryEntry:
    return GalleryEntry(
        id="acme", name="Acme", publisher="Acme", official=True, category="development",
        does="Acme.", repository="acme/skills", commit="a" * 40, skills=("skills/alpha",),
        files="0" * 64, licence="MIT", stars=1, added=date(2026, 10, 22),
    )  # fmt: skip


def _archive(path: Path, extra: list[tuple[str, bytes]] | None = None, many: int = 0) -> Path:
    with tarfile.open(path, "w:gz") as tar:
        root = tarfile.TarInfo(_TOP)
        root.type = tarfile.DIRTYPE
        tar.addfile(root)
        for name, data in [("skills/alpha/SKILL.md", _SKILL), *(extra or [])]:
            info = tarfile.TarInfo(f"{_TOP}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for index in range(many):
            tar.addfile(tarfile.TarInfo(f"{_TOP}/skip/{index}"))
    return path


def test_a_tiny_archive_over_its_expanded_limit_is_refused_and_leaves_no_plugin(tmp_path: Path) -> None:
    archive: Path = _archive(tmp_path / "bomb.tar.gz", [("skills/alpha/payload.txt", b"\0" * (2 * 2**20))])
    assert archive.stat().st_size < 4_096
    plugin: Path = tmp_path / "plugin"
    with pytest.raises(ArchiveRefused):
        unpack(_entry(), archive, plugin)
    assert not plugin.exists()


def test_a_skill_md_over_one_mebibyte_is_refused_and_leaves_no_plugin(tmp_path: Path) -> None:
    archive: Path = _archive(tmp_path / "skill.tar.gz", [("skills/alpha/SKILL.md", _SKILL + b"x" * 2**20)])
    plugin: Path = tmp_path / "plugin"
    with pytest.raises(ArchiveRefused, match=r"SKILL\.md"):
        unpack(_entry(), archive, plugin)
    assert not plugin.exists()


def test_an_archive_with_too_many_members_is_refused_everywhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(archives, "MAX_MEMBERS", 50)
    archive: Path = _archive(tmp_path / "many.tar.gz", many=51)
    plugin: Path = tmp_path / "plugin"
    with pytest.raises(ArchiveRefused):
        unpack(_entry(), archive, plugin)
    assert not plugin.exists()
    with pytest.raises(ArchiveRefused):
        skill_folders(archive, "")
    with pytest.raises(ArchiveRefused):
        loadable_skills(archive, ("skills/alpha",))


def test_scout_refuses_links_devices_and_escaping_paths_in_its_folder(tmp_path: Path) -> None:
    for kind in ("link", "fifo"):
        path: Path = tmp_path / f"{kind}.tar.gz"
        with tarfile.open(path, "w:gz") as tar:
            root = tarfile.TarInfo(_TOP)
            root.type = tarfile.DIRTYPE
            tar.addfile(root)
            member = tarfile.TarInfo(f"{_TOP}/skills/alpha/{kind}")
            if kind == "link":
                member.type, member.linkname = tarfile.SYMTYPE, "../../etc/passwd"
            else:
                member.type = tarfile.FIFOTYPE
            tar.addfile(member)
        with pytest.raises(ArchiveRefused, match=r"link|neither"):
            loadable_skills(path, ("skills/alpha",))
    escaped: Path = tmp_path / "escaped.tar.gz"
    with tarfile.open(escaped, "w:gz") as tar:
        root = tarfile.TarInfo(_TOP)
        root.type = tarfile.DIRTYPE
        tar.addfile(root)
        tar.addfile(tarfile.TarInfo(f"{_TOP}/skills/alpha/../../../outside"))
    with pytest.raises(ArchiveRefused, match="leads out"):
        skill_folders(escaped, "skills/alpha")


def test_a_link_outside_the_skills_does_not_make_the_scout_refuse_the_repository(tmp_path: Path) -> None:
    archive: Path = tmp_path / "with-link.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        root = tarfile.TarInfo(_TOP)
        root.type = tarfile.DIRTYPE
        tar.addfile(root)
        skill = tarfile.TarInfo(f"{_TOP}/skills/alpha/SKILL.md")
        skill.size = len(_SKILL)
        tar.addfile(skill, io.BytesIO(_SKILL))
        link = tarfile.TarInfo(f"{_TOP}/CLAUDE.md")
        link.type, link.linkname = tarfile.SYMTYPE, "AGENTS.md"
        tar.addfile(link)
    assert skill_folders(archive, "") == ("skills/alpha",)
    assert loadable_skills(archive, ("skills/alpha",)) == (("skills/alpha",), {})


def test_an_extended_header_past_the_expanded_cap_is_refused_before_it_is_read_whole(tmp_path: Path) -> None:
    archive: Path = tmp_path / "pax.tar.gz"
    with tarfile.open(archive, "w:gz", format=tarfile.PAX_FORMAT) as tar:
        info = tarfile.TarInfo(f"{_TOP}/skills/alpha/SKILL.md")
        info.size = len(_SKILL)
        info.pax_headers = {"comment": "x" * (64 * 2**20)}
        tar.addfile(info, io.BytesIO(_SKILL))
    assert archive.stat().st_size < 2**20
    with pytest.raises(ArchiveRefused, match="more than its caps allow"):
        skill_folders(archive, "")
    small: Path = tmp_path / "small-pax.tar.gz"
    with tarfile.open(small, "w:gz", format=tarfile.PAX_FORMAT) as tar:
        info = tarfile.TarInfo(f"{_TOP}/skills/alpha/SKILL.md")
        info.size = len(_SKILL)
        info.pax_headers = {"comment": "x" * (2 * 2**20)}
        tar.addfile(info, io.BytesIO(_SKILL))
    plugin: Path = tmp_path / "plugin"
    with pytest.raises(ArchiveRefused, match="headers larger"):
        unpack(_entry(), small, plugin)
    assert not plugin.exists()
