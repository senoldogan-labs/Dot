"""Which Mac jobs a pull request runs before its merge (item 3039), and which of them the merge waits for.

The long suites (the browser's, the iPhone's screens, every test on macOS) run at night. Two workflows also start for
every pull request, as one Linux job, `select`, that asks this script, and go on to a Mac only for what it names:

- ios.yml compiles the app for a native change (:func:`ios_build`).
- smoke-macos.yml runs the tests only macOS runs, of the test files the gate's selection chose
  (scripts/test_impact.py `plan`, its `macos`), when the change can affect them at all (:func:`smoke_affected`). The
  gate runs the rest of the selection on Linux.

Main's copy of this script decides for a pull request (the merge's first parent), so that a branch cannot narrow its own
selection. :func:`touches` is the coarse question scripts/merge_pr.py asks when a workflow has no run for a head: could
this change select anything there. It is never narrower than the selection.

Commands (stdout is ``$GITHUB_OUTPUT`` lines, the reasons go to stderr). Stdlib only: the select job installs nothing.

- ``ios``: reads the changed paths on stdin; prints ``build``.
- ``smoke-affected``: reads the changed paths on stdin; prints ``true`` or ``false``.
- ``smoke-plan``: reads scripts/test_impact.py's plan (JSON) on stdin; prints ``run``, ``files`` (the smoke test files)
  and ``units`` (the unit test files).
"""

import json
import sys

# The app's own pages, and what ios.yml runs besides the app.
_IOS_NOT_NATIVE: frozenset[str] = frozenset({"ios/README.md", "ios/Next/README.md"})
_IOS_NATIVE_FILES: frozenset[str] = frozenset(
    {".github/workflows/ios.yml", "scripts/ios_chat_shards.py", "scripts/settled_times.py", "scripts/ui_ci.py"}
)
# Folders and files no test that runs on a Mac reads: the iPhone app, the item records, prose, another check's workflow.
_NOT_READ_UNDER: tuple[str, ...] = ("ios/", "roadmap/", "changes/", "docs/", ".github/ISSUE_TEMPLATE/")
_NOT_READ: frozenset[str] = frozenset({".github/workflows/ios.yml", ".github/pull_request_template.md"})
# Read by tests/unit/test_freedom_contract.py, which runs on macOS alone.
_READ_ON_MACOS: frozenset[str] = frozenset({"docs/freedom.md"})

UI_WORKFLOWS: tuple[str, ...] = ("ios.yml", "smoke-macos.yml")


def ios_build(paths: list[str]) -> bool:
    """Whether ios.yml compiles the app for a change of ``paths``."""
    return any((path.startswith("ios/") and path not in _IOS_NOT_NATIVE) or path in _IOS_NATIVE_FILES for path in paths)


def _read_on_macos(path: str) -> bool:
    if path in _READ_ON_MACOS:
        return True
    if path in _NOT_READ or path.startswith(_NOT_READ_UNDER):
        return False
    # The Markdown at the root (README.md, REVIEW.md, ...); one in a folder may be a skill Dot reads.
    return not ("/" not in path and path.endswith(".md"))


def smoke_affected(paths: list[str]) -> bool:
    """Whether a change of ``paths`` can change what the tests do on macOS: any file not known to be read by none of
    them, a new folder's included."""
    return any(_read_on_macos(path) for path in paths)


def smoke_from_plan(plan: dict[str, object]) -> tuple[list[str], list[str]]:
    """The smoke and the unit test files a Mac runs for a pull request, from scripts/test_impact.py's ``plan``: those
    of its selection that hold a test only macOS runs."""
    chosen: object = plan.get("macos")
    if (
        not isinstance(chosen, dict)
        or not isinstance(chosen.get("smoke"), list)
        or not isinstance(chosen.get("unit"), list)
    ):
        raise ValueError(f"the plan names no files for macOS: {str(plan)[:300]}")
    return [str(path) for path in chosen["smoke"]], [str(path) for path in chosen["unit"]]


def touches(workflow: str, paths: list[str]) -> bool:
    """Whether a change to ``paths`` can select something in ``workflow``: the question a merge asks when the workflow
    has no run for the head. Coarser than the selection, never narrower."""
    if workflow == "ios.yml":
        return ios_build(paths)
    if workflow == "smoke-macos.yml":
        return smoke_affected(paths)
    raise ValueError(f"{workflow} is not one of {UI_WORKFLOWS}")


def main(arguments: list[str]) -> None:
    command: str = arguments[0] if len(arguments) == 1 else ""
    said: str = sys.stdin.read()
    paths: list[str] = [line.strip() for line in said.splitlines() if line.strip()]
    if command == "ios":
        # scripts/merge_pr.py reads this line in the job's log.
        print(f"{len(paths)} files change; compile {ios_build(paths)}", file=sys.stderr)
        sys.stdout.write(f"build={'true' if ios_build(paths) else 'false'}\n")
    elif command == "smoke-affected":
        sys.stdout.write("true\n" if smoke_affected(paths) else "false\n")
    elif command == "smoke-plan":
        smoke, units = smoke_from_plan(json.loads(said))
        # And this one.
        print(f"smoke on macOS: {len(smoke) + len(units)} files with a macOS-only test", file=sys.stderr)
        run: str = "true" if smoke or units else "false"
        sys.stdout.write(f"run={run}\nfiles={' '.join(smoke)}\nunits={' '.join(units)}\n")
    else:
        raise SystemExit("usage: ui_ci.py ios|smoke-affected|smoke-plan < input")


if __name__ == "__main__":
    main(sys.argv[1:])
