"""Which of the long UI suites a pull request runs on GitHub, and which of them a merge waits for (item 3039).

The browser tests (browser.yml), the iPhone app's UI tests (ios.yml) and the offline smoke tests on macOS
(smoke-macos.yml) run every night. The owner's decision of 2026-12-09 replaces the night-only rule of item 2723: a break
must show before a merge, not the next morning, because merges broke `main` for days. The browser tests run only at
night since item 3190 (the owner's decision of 2026-12-17: the phone is Dot's only surface); the Mac ran them before
each merge from item 3040 until then. Item 3485 keeps the iPhone build and macOS smoke tests before merge. UI parts
are impact information only. Each of
those two workflows starts for every pull request, asks this script in a Linux `select` job, and runs its macOS jobs for
what the script names alone: a change that touches no iPhone or macOS-facing file selects nothing, and the run is the
one Linux job. `scripts/merge_pr.py` waits for the selected runs (:func:`touches`).

What a change selects, and what it costs, is measured from the night's runs of 2026-12-08 and -09 and written down in
roadmap/3039.md. The aim is the least that would have caught the break, not the whole suite: the night runs the rest.

- iPhone (:func:`ios_parts`): the parts of ios.yml's tests. A UI test class's file runs the parts that hold the class,
  a settings page's file the parts whose classes open that page (:data:`SETTINGS_PAGES`: `settings` and `rows`, with
  `controls` where it walks the page and `settings-detail` where its classes open it; every other file of Settings
  runs all five, including the chat settings class in `chat1`),
  the chat screens the chat parts, and what the whole app shares (the model, the design, the engine, the project file)
  runs :data:`IOS_CANARY`. The compile (the job `build`) runs for any native change, as since item 3013
  (:func:`ios_build`).
- Smoke tests on macOS: of the files the gate's selection chose for the pull request (scripts/test_impact.py `plan`,
  from the map main's full run left in the Actions cache; every smoke file when the selection is everything), those
  that hold a test only macOS runs, and only those tests (`--macos-smoke-only`), when the change can affect them at
  all (scripts/python_ci.py; :func:`smoke_from_plan`). The gate runs the rest on Linux in the same pull request, as
  main's push splits them (item 3199).

Main's copy of this script decides for a pull request (the merge's first parent), as the gate's does, so that a branch
cannot narrow its own selection; the pull request that adds it uses its own. :func:`touches` is the coarse question
`merge_pr.py` asks when a workflow has no run for a head: could this change select anything there. It is never narrower
than the selection, and tests/unit/test_ui_ci.py holds the two to each other.

Commands (stdout is ``$GITHUB_OUTPUT`` lines, the reasons go to stderr). Stdlib only: the select job installs nothing.

- ``ios``: reads the changed paths on stdin; prints ``matrix`` (``{"include": [{"part": ...}]}``), ``parts`` and
  ``build``.
- ``smoke-plan``: reads scripts/test_impact.py's plan (JSON) on stdin; prints ``run`` and ``files``.
- ``smoke-affected``: reads the changed paths on stdin; prints ``true`` or ``false``.
- ``report``: reads the changed paths on stdin; prints what the pull request would cost, in runner-minutes.
"""

import ast
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

# The iPhone parts, in the order ios.yml queues them (the slower first; tests/unit/test_ui_ci.py holds this list to the
# workflow's night matrix).
IOS_PARTS: tuple[str, ...] = (
    "chat3",
    "controls",
    "settings",
    "chat2",
    "settings-detail",
    "chat1",
    "chat-detail",
    "rows",
)
_IOS_CHAT: tuple[str, ...] = ("chat1", "chat2", "chat3")
_IOS_SETTINGS: tuple[str, ...] = ("settings", "settings-detail", "controls", "rows", "chat1")
# What a change to a file of ios/Next/Settings/ runs. The five relevant parts: `chat1` includes the chat settings
# class (including Voice), `settings` the unit
# tests and the classes of most pages, `rows` taps every row of Settings and opens its page, `controls` walks every
# control of twelve pages (SettingsControlsUITests: Devices, Notifications, General, Appearance, Chat, AI services,
# Scheduled tasks, How Dot asks, Memory, Agents, Health and version, Usage), and `settings-detail` holds the classes
# that open the pages of the scenes they name (tests/unit/test_ui_ci.py reads those from the sources). A file that
# builds one page and no other is run by the parts that reach its page; the files below are that. Any other file (the
# list's root and kit, the fixture, the pickers and sections that pages share, a file added since) runs all five.
_SETTINGS_PAGE: tuple[str, ...] = ("settings", "rows")
_SETTINGS_PAGE_WALKED: tuple[str, ...] = ("settings", "controls", "rows")
_SETTINGS_PAGE_DETAIL: tuple[str, ...] = ("settings", "settings-detail", "rows")
SETTINGS_PAGES: dict[str, tuple[str, ...]] = {
    # No class of `controls` or `settings-detail` opens these pages.
    "BrowserSettingsPage.swift": _SETTINGS_PAGE,
    "InstalledPluginsPage.swift": _SETTINGS_PAGE,
    "UnscheduledPage.swift": _SETTINGS_PAGE,
    "VaultPages.swift": _SETTINGS_PAGE,
    "VoicePage.swift": (*_SETTINGS_PAGE, "chat1"),
    # A page `controls` walks, and no class of `settings-detail` opens.
    "AccessPage.swift": _SETTINGS_PAGE_WALKED,
    "KeysPages.swift": _SETTINGS_PAGE_WALKED,
    "SystemPages.swift": _SETTINGS_PAGE_WALKED,
    # A page a class of `settings-detail` opens (its scenes: channels, web search, maintenance, skills elsewhere,
    # saved pages, the speed and licences), and `controls` does not walk.
    "AboutPages.swift": _SETTINGS_PAGE_DETAIL,
    "ChannelsPage.swift": _SETTINGS_PAGE_DETAIL,
    "MaintenancePage.swift": _SETTINGS_PAGE_DETAIL,
    "SavedPages.swift": _SETTINGS_PAGE_DETAIL,
    "SkillsElsewherePage.swift": _SETTINGS_PAGE_DETAIL,
    "WebSearchPage.swift": _SETTINGS_PAGE_DETAIL,
}
# `DotNextTests` (the unit tests) run in the part `settings`; the others hold the UI test classes the workflow's `case`
# names (tests/unit/test_ui_ci.py reads them from there).
IOS_CLASS_PARTS: dict[str, tuple[str, ...]] = {
    "ChatUITests": _IOS_CHAT,
    "ChatSettingsUITests": ("chat1",),
    "SettingsUITests": ("settings",),
    "VaultUITests": ("settings",),
    "AccessibilityAuditUITests": ("chat-detail",),
    "ChoiceCardUITests": ("chat-detail",),
    "InspectorSheetUITests": ("chat-detail",),
    "KeyboardShortcutsUITests": ("chat-detail",),
    "GlobalSettingsUITests": ("settings-detail",),
    "ReachSettingsUITests": ("settings-detail",),
    "SettingsDesignUITests": ("settings-detail",),
    "ThemeUITests": ("settings-detail",),
    "ToolsSettingsUITests": ("settings-detail",),
    "SettingsControlsUITests": ("settings", "controls", "rows"),
    "HomeUITests": ("rows",),
}
# The files that declare an extension of ChatUITests.
_CHAT_EXTENSIONS: frozenset[str] = frozenset(
    {"ChatUITests+Open", "ChatOwnerReportUITests", "ChatPictureUITests", "FilePreviewUITests"}
)
# What the whole app shares: two parts that hold its unit tests and one chat screen's UI tests.
IOS_CANARY: tuple[str, ...] = ("settings", "chat1")
_IOS_NOT_NATIVE: frozenset[str] = frozenset({"ios/README.md", "ios/Next/README.md"})
_IOS_NATIVE_FILES: frozenset[str] = frozenset(
    {".github/workflows/ios.yml", "scripts/ios_chat_shards.py", "scripts/settled_times.py", "scripts/ui_ci.py"}
)
_IOS_CHAT_FOLDERS: tuple[str, ...] = ("ios/Next/App/", "ios/Next/Components/")

# Minutes a part's job took in the full run 47970905998 (2026-12-08), with its set-up (the simulator's boot, the
# first launch); the compile is from the same run. These are historical estimates, not measured durations for the
# rebalanced settings and chat1 parts of item 4206; replace them with a comparable whole run when available.
IOS_PART_MINUTES: dict[str, float] = {
    "chat3": 32.0,
    "controls": 28.0,
    "settings": 27.0,
    "chat2": 21.0,
    "settings-detail": 22.0,
    "chat1": 22.0,
    "chat-detail": 18.0,
    "rows": 13.0,
}
IOS_BUILD_MINUTES: float = 5.5
# The whole offline smoke run on macOS (run 48206963012: 11 minutes), and what a selected subset costs at least.
SMOKE_FULL_MINUTES: float = 12.0
SMOKE_SETUP_MINUTES: float = 2.0


def _sibling(name: str) -> ModuleType:
    """The script ``name`` beside this one, loaded by its path, as this one is run by its path and tests load it so."""
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
    if spec is None or spec.loader is None:
        raise ImportError(f"scripts/{name}.py cannot be loaded")
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


python_ci: ModuleType = _sibling("python_ci")


# The iPhone app's UI tests.


def _ios_ui_class(path: str) -> str | None:
    """The UI test class a file of ``ios/Next/UITests`` declares, or ``None`` for a helper."""
    stem: str = path.rsplit("/", 1)[-1].removesuffix(".swift")
    if stem in _CHAT_EXTENSIONS:
        return "ChatUITests"
    return stem if stem.endswith("UITests") else None


def ios_native(path: str) -> bool:
    """Whether a change to ``path`` is one ios.yml compiles on a pull request: the app's files (the READMEs aside), the
    workflow, the chat shards' checker and this script."""
    return (path.startswith("ios/") and path not in _IOS_NOT_NATIVE) or path in _IOS_NATIVE_FILES


def ios_parts_of(path: str) -> tuple[str, ...]:
    """The parts a change to the native file ``path`` runs; none for a file no part reads."""
    if path in _IOS_NOT_NATIVE or not ios_native(path):
        return ()
    if path in _IOS_NATIVE_FILES:
        return IOS_CANARY
    if path.startswith("ios/Next/UITests/"):
        found: str | None = _ios_ui_class(path)
        if found is None:
            return IOS_CANARY
        return IOS_CLASS_PARTS.get(found, ())
    if path.startswith("ios/Next/Tests/"):
        return ("settings",)
    if path.startswith("ios/Next/Resources/"):
        return ("settings", "chat1")
    if path.startswith("ios/Next/Settings/"):
        return SETTINGS_PAGES.get(path.removeprefix("ios/Next/Settings/"), _IOS_SETTINGS)
    if path.startswith(_IOS_CHAT_FOLDERS):
        return (*_IOS_CHAT, "chat-detail")
    if path.startswith("ios/Next/scripts/"):
        return ()
    return IOS_CANARY


def ios_parts(paths: list[str]) -> list[str]:
    """The parts a change to ``paths`` runs, in the night's queue order (:data:`IOS_PARTS`)."""
    held: set[str] = {part for path in paths for part in ios_parts_of(path)}
    return [part for part in IOS_PARTS if part in held]


def ios_build(paths: list[str]) -> bool:
    """Whether the compile runs: a native change, as ios.yml has run it on a pull request since item 3013."""
    return any(ios_native(path) for path in paths)


# The offline smoke tests on macOS.


def smoke_affected(paths: list[str]) -> bool:
    """Whether a change to ``paths`` can change what the smoke tests do on macOS (scripts/python_ci.py: what the gate's
    macOS jobs read), a change that lists no file included."""
    return bool(python_ci.runs_python_gate(paths))


def macos_smoke_files(smoke: Path) -> frozenset[str]:
    """The smoke test files that hold a test only macOS runs (``--macos-smoke-only``, tests/smoke/linux_smoke.py
    ``needs_macos``): a file tests/smoke/linux_macos_only.tsv names a test of, and a file Linux cannot import
    (``MACOS_IMPORTS``, read from the source, as this script installs nothing), as paths from the checkout's root."""
    names: set[str] = set()
    for line in (smoke / "linux_macos_only.tsv").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            names.add(line.split("::", 1)[0])
    module: ast.Module = ast.parse((smoke / "linux_smoke.py").read_text(encoding="utf-8"))
    imports: list[ast.expr] = [
        node.value
        for node in module.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == "MACOS_IMPORTS"
        and node.value is not None
    ]
    if len(imports) != 1:
        raise ValueError(f"{smoke / 'linux_smoke.py'} holds {len(imports)} MACOS_IMPORTS assignments, not one")
    held: object = ast.literal_eval(imports[0])
    if not isinstance(held, dict):
        raise ValueError(f"MACOS_IMPORTS in {smoke / 'linux_smoke.py'} is not a dict literal")
    names.update(str(name) for name in held)
    return frozenset(f"tests/smoke/{name}" for name in names)


def smoke_from_plan(plan: dict[str, object], macos: frozenset[str]) -> tuple[bool, list[str]]:
    """Whether the smoke tests run on macOS for a pull request, and the files, from scripts/test_impact.py's ``plan``:
    of the smoke files the gate's selection chose (every one when the selection is everything), those that hold a test
    only macOS runs (``macos``, :func:`macos_smoke_files`). The gate's Linux `tests` run the rest of the selection on
    the same pull request, and the night runs every smoke test on macOS (item 3199): a pull request whose selection
    holds no macOS-only test spends no macOS runner."""
    if plan.get("full") is True:
        return bool(macos), sorted(macos)
    matrix: object = plan.get("matrix")
    include: object = matrix.get("include") if isinstance(matrix, dict) else None
    if not isinstance(include, list):
        raise ValueError(f"the plan has no matrix: {str(plan)[:300]}")
    files: set[str] = set()
    for shard in include:
        if isinstance(shard, dict) and shard.get("suite") == "smoke":
            files.update(str(shard.get("files", "")).split())
    chosen: list[str] = sorted(files & macos)
    return bool(chosen), chosen


# What a merge waits for.

# browser.yml is not here: a pull request's browser tests run on the owner's Mac (item 3040), not on GitHub.
UI_WORKFLOWS: tuple[str, ...] = ("ios.yml", "smoke-macos.yml")


def touches(workflow: str, paths: list[str]) -> bool:
    """Whether a change to ``paths`` can select something in ``workflow``: the question a merge asks when the workflow
    has no run for the head. Coarser than the selection, never narrower."""
    if workflow == "ios.yml":
        return ios_build(paths)
    if workflow == "smoke-macos.yml":
        return smoke_affected(paths)
    raise ValueError(f"{workflow} is not one of {UI_WORKFLOWS}")


# What a change costs.


def ios_minutes(parts: list[str], build: bool) -> float:
    """The macOS runner-minutes of the compile and ``parts``."""
    return (IOS_BUILD_MINUTES if build else 0.0) + sum(IOS_PART_MINUTES[part] for part in parts)


def _paths() -> list[str]:
    return [line.strip() for line in sys.stdin.read().splitlines() if line.strip()]


def _report(paths: list[str]) -> str:
    parts: list[str] = ios_parts(paths)
    build: bool = ios_build(paths)
    smoke: bool = smoke_affected(paths)
    ios: float = ios_minutes([], build)
    lines: list[str] = [
        f"{len(paths)} files",
        f"iPhone: compile {'yes' if build else 'no'}: {ios:.0f} macOS minutes (UI parts outside the PR: {parts})",
        f"smoke on macOS: {'its selected files, at most ' + str(SMOKE_FULL_MINUTES) + ' minutes' if smoke else 'no'}",
    ]
    return "\n".join(lines)


def main(arguments: list[str]) -> None:
    usage: str = "usage: ui_ci.py ios|smoke-plan|smoke-affected|report < input"
    if len(arguments) != 1:
        raise SystemExit(usage)
    command: str = arguments[0]
    if command == "ios":
        paths: list[str] = _paths()
        parts: list[str] = ios_parts(paths)
        print(f"{len(paths)} files change; compile {ios_build(paths)}, parts {parts}", file=sys.stderr)
        sys.stdout.write(
            f"matrix={json.dumps({'include': [{'part': part} for part in parts]}, separators=(',', ':'))}\n"
            f"parts={len(parts)}\n"
            f"build={'true' if ios_build(paths) else 'false'}\n"
        )
    elif command == "smoke-plan":
        run, files = smoke_from_plan(json.loads(sys.stdin.read()), macos_smoke_files(Path("tests/smoke")))
        print(f"smoke on macOS: {len(files)} files with a macOS-only test", file=sys.stderr)
        sys.stdout.write(f"run={'true' if run else 'false'}\nfiles={' '.join(files)}\n")
    elif command == "smoke-affected":
        sys.stdout.write("true\n" if smoke_affected(_paths()) else "false\n")
    elif command == "report":
        print(_report(_paths()))
    else:
        raise SystemExit(usage)


if __name__ == "__main__":
    main(sys.argv[1:])
