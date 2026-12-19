"""ios.yml's "First launch" step (item 3457): the app's install on a just-booted simulator is tried up to three times,
ten seconds apart, and fails with the last error after that; nothing else in the part is retried. Found on 2026-12-18
and -19: `xcrun simctl install` failed with IXErrorDomain code=2 ("Simulator device failed to install the application",
"Failed to set metadata") in #2675's controls part and #2512's rows part on Dot's Mac and in #2682 on GitHub's runner,
while the same part passed on the other Mac."""

import os
import subprocess
import tarfile
from pathlib import Path

import yaml

_ROOT: Path = Path(__file__).resolve().parents[2]

# A stand-in for xcrun: `simctl install` fails as many times as the file `fails` says, then succeeds; every call is
# appended to `calls`.
_FAKE_XCRUN: str = """#!/bin/sh
echo "$*" >> "$FAKE_DIR/calls"
if [ "$1 $2" = "simctl install" ]; then
  left=$(cat "$FAKE_DIR/fails")
  if [ "$left" -gt 0 ]; then
    echo $((left - 1)) > "$FAKE_DIR/fails"
    echo "An error was encountered processing the command (domain=IXErrorDomain, code=2):" >&2
    echo "Simulator device failed to install the application. try $left" >&2
    exit 2
  fi
fi
exit 0
"""


def _step() -> dict[str, object]:
    workflow = yaml.safe_load((_ROOT / ".github" / "workflows" / "ios.yml").read_text(encoding="utf-8"))
    return next(step for step in workflow["jobs"]["tests"]["steps"] if step.get("name") == "First launch")


def _run(tmp_path: Path, fails: int) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    step = _step()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    xcrun = bin_dir / "xcrun"
    xcrun.write_text(_FAKE_XCRUN, encoding="utf-8")
    xcrun.chmod(0o755)
    (bin_dir / "sleep").write_text('#!/bin/sh\necho "sleep $1" >> "$FAKE_DIR/calls"\n', encoding="utf-8")
    (bin_dir / "sleep").chmod(0o755)
    (tmp_path / "fails").write_text(str(fails), encoding="utf-8")
    app = tmp_path / "src" / "Products" / "Debug-iphonesimulator" / "DotNext.app"
    app.mkdir(parents=True)
    with tarfile.open(tmp_path / "products.tgz", "w:gz") as archive:
        archive.add(tmp_path / "src" / "Products", arcname="Products")
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "FAKE_DIR": str(tmp_path),
        "RUNNER_TEMP": str(tmp_path),
        "UDID": "SIM-1",
        **{key: str(value) for key, value in dict(step.get("env") or {}).items() if not str(value).startswith("${{")},
    }
    done = subprocess.run(["bash", "-e", "-c", str(step["run"])], env=env, capture_output=True, text=True, check=False)
    calls = (tmp_path / "calls").read_text(encoding="utf-8").splitlines()
    return done, calls


def test_an_install_that_fails_twice_is_tried_a_third_time_and_the_part_goes_on(tmp_path: Path) -> None:
    done, calls = _run(tmp_path, 2)

    assert done.returncode == 0, done.stderr
    assert [call for call in calls if call.startswith("simctl install")] == [
        "simctl install SIM-1 " + str(tmp_path / "dd" / "Build" / "Products" / "Debug-iphonesimulator" / "DotNext.app")
    ] * 3
    assert calls.count("sleep 10") == 3  # two waits between the installs, and the launch's own ten seconds
    assert done.stdout.count("install attempt") == 3
    assert "simctl launch SIM-1 dev.dotagent.phone.next" in calls


def test_three_failed_installs_fail_the_step_with_the_last_error_and_never_launch(tmp_path: Path) -> None:
    done, calls = _run(tmp_path, 5)

    assert done.returncode != 0
    assert len([call for call in calls if call.startswith("simctl install")]) == 3
    assert "IXErrorDomain" in done.stderr and "try 3" in done.stderr
    assert not any(call.startswith("simctl launch") for call in calls)


def test_only_the_install_is_retried_never_the_tests() -> None:
    workflow = yaml.safe_load((_ROOT / ".github" / "workflows" / "ios.yml").read_text(encoding="utf-8"))
    steps = workflow["jobs"]["tests"]["steps"]
    retried = [step["name"] for step in steps if "attempt" in str(step.get("run", ""))]

    assert retried == ["First launch"]
