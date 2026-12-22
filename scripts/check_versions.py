"""Fail when the files a release is built from do not state one version.

The release version is ``pyproject.toml``'s ``[project].version`` and ``src/dotagent/__init__.py``'s
``__version__``. The root ``package.json`` is the private package of the interface checks and is not read.

Prints the version when they agree. Otherwise prints one line per file to stderr and exits 1.

Usage: python scripts/check_versions.py [ROOT]
"""

import re
import sys
import tomllib
from pathlib import Path

_INIT: re.Pattern[str] = re.compile(r"""^__version__\s*=\s*["']([^"']+)["']\s*$""", re.MULTILINE)


def _read_toml(path: Path) -> dict[str, object]:
    try:
        with path.open("rb") as stream:
            loaded: object = tomllib.load(stream)
    except FileNotFoundError:
        return {}
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{path}: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ValueError(f"{path}: expected a table")
    return loaded


def _stated(value: object) -> str | None:
    """A non-empty string version, or ``None`` when the file carries something else."""
    if isinstance(value, str) and value != "":
        return value
    return None


def _project_version(root: Path) -> str | None:
    project: object = _read_toml(root / "pyproject.toml").get("project")
    if not isinstance(project, dict):
        return None
    return _stated(project.get("version"))


def _init_version(root: Path) -> str | None:
    path: Path = root / "src" / "dotagent" / "__init__.py"
    try:
        text: str = path.read_text(encoding="utf-8")
    except OSError:
        return None
    found: re.Match[str] | None = _INIT.search(text)
    if found is None:
        return None
    return found.group(1)


def versions(root: Path) -> list[tuple[str, str | None]]:
    """Each release file that must agree, with ``None`` where it does not state a version."""
    return [
        ("pyproject.toml", _project_version(root)),
        ("src/dotagent/__init__.py", _init_version(root)),
    ]


def main(argv: list[str]) -> int:
    """Exit 0 and print the version when ``argv``'s checkout agrees; 1 otherwise."""
    if len(argv) > 2:
        print("usage: check_versions.py [ROOT]", file=sys.stderr)
        return 2
    root: Path = Path(argv[1]) if len(argv) == 2 else Path(__file__).resolve().parents[1]
    try:
        rows: list[tuple[str, str | None]] = versions(root)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    stated: set[str] = {version for _, version in rows if version is not None}
    if any(version is None for _, version in rows) or len(stated) != 1:
        print("versions disagree:", file=sys.stderr)
        for label, version in rows:
            print(f"  {label}: {version if version is not None else 'missing'}", file=sys.stderr)
        return 1
    print(stated.pop())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
