"""The files a release is built from state one version.

``scripts/check_versions.py`` reads a checkout and fails when ``pyproject.toml`` and
``src/dotagent/__init__.py`` disagree. The root ``package.json`` is the private package of the interface
checks, not a release. The gate's checks job runs the script.
"""

import json
import subprocess
import sys
from pathlib import Path

import yaml

_ROOT: Path = Path(__file__).resolve().parents[2]
_SCRIPT: Path = _ROOT / "scripts" / "check_versions.py"


def _write(root: Path, pyproject: str, init: str, interface: str | None) -> None:
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "dotagent-macos"\nversion = "{pyproject}"\n', encoding="utf-8"
    )
    package_dir = root / "src" / "dotagent"
    package_dir.mkdir(parents=True, exist_ok=True)
    (package_dir / "__init__.py").write_text(f'__version__ = "{init}"\n', encoding="utf-8")
    if interface is not None:
        (root / "package.json").write_text(
            json.dumps({"name": "dot-interface-checks", "private": True, "version": interface}), encoding="utf-8"
        )


def _run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(_SCRIPT), str(root)],
        check=False,
        capture_output=True,
        text=True,
    )


def test_a_fixture_whose_versions_disagree_fails(tmp_path: Path) -> None:
    _write(tmp_path, "0.2.0", "0.1.0", None)
    result = _run(tmp_path)
    assert result.returncode != 0
    assert "pyproject.toml" in result.stderr and "0.2.0" in result.stderr
    assert "__init__.py" in result.stderr and "0.1.0" in result.stderr


def test_versions_that_agree_pass_and_the_interface_package_is_not_a_release(tmp_path: Path) -> None:
    _write(tmp_path, "0.1.0", "0.1.0", "9.9.9")
    result = _run(tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0.1.0"
    assert "9.9.9" not in result.stdout and "9.9.9" not in result.stderr


def test_a_missing_release_version_fails(tmp_path: Path) -> None:
    _write(tmp_path, "0.1.0", "0.1.0", None)
    (tmp_path / "src" / "dotagent" / "__init__.py").unlink()
    result = _run(tmp_path)
    assert result.returncode != 0
    assert "__init__.py: missing" in result.stderr


def test_the_repository_has_one_version() -> None:
    result = _run(_ROOT)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0.1.0"


def test_the_checks_job_runs_the_version_script() -> None:
    loaded: object = yaml.safe_load((_ROOT / ".github" / "workflows" / "gate.yml").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    steps = loaded["jobs"]["checks"]["steps"]
    assert any("scripts/check_versions.py" in str(step.get("run", "")) for step in steps)
