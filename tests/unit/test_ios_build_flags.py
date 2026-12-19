"""The iPhone app's test build compiles only what the tests run on, and says where its time went (item 3482).

Measured on one Mac with a cold build of DotNext and its tests: 73 and 79 s before, 42 s with these settings; the
compile tasks fell from 142 (488 s of compiler time) to 71 (233 s), because a generic simulator destination has no
active architecture and built x86_64 beside arm64.
"""

from pathlib import Path

import yaml

_ROOT: Path = Path(__file__).resolve().parents[2]


def _build_script() -> str:
    workflow = yaml.safe_load((_ROOT / ".github/workflows/ios.yml").read_text(encoding="utf-8"))
    steps: list[dict[str, str]] = workflow["jobs"]["build"]["steps"]
    found = [step["run"] for step in steps if step.get("name") == "Build DotNext and its tests"]
    assert len(found) == 1
    return found[0]


def test_the_test_build_compiles_arm64_only_without_index_or_dsym() -> None:
    script = _build_script()
    # Every runner of these tests is Apple silicon: GitHub's macos-26 and Dot's own Macs.
    assert "ARCHS=arm64" in script
    assert "COMPILER_INDEX_STORE_ENABLE=NO" in script
    assert "DEBUG_INFORMATION_FORMAT=dwarf" in script


def test_the_test_build_prints_its_timing_summary() -> None:
    script = _build_script()
    assert "-showBuildTimingSummary" in script
    assert "Build Timing Summary" in script
