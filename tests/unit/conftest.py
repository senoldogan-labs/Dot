"""The unit tests that drive macOS itself (AppKit, Quartz, the accessibility API, ScreenCaptureKit, VideoToolbox) are
left out where those frameworks are not, as on the Linux a cloud agent works on (item 1270); every other unit test runs
there. A module is listed here only when what it tests is the desktop's own: one that reaches the frameworks through
code that only names a type or a constant is fixed in that code instead. The gate's Linux job runs every other unit
test, and its macOS job runs these alone (``--macos-only``, item 1872), so each runs once; a listed file that is gone
stops the collection, so the list cannot leave a test out by a name it no longer has.

The files of :data:`KERNEL_PATHS` need of macOS only the way its kernel names a path, or a daemon that starts: on Linux
they run with the stand-ins of the smoke tests (tests/smoke/linux_smoke.py), so a pull request runs the shell guard's
tests before it lands (item 4239). The night, a release and a run by hand run them on a Mac too (``--kernel-paths``).
"""

import importlib.util
from collections.abc import Iterator
from pathlib import Path

import pytest

# Their tests read paths the way macOS's kernel names them (``O_EVTONLY``, ``F_GETPATH``), as the shell guard does, or
# open the daemon's runtime, which asks for Seatbelt.
KERNEL_PATHS: tuple[str, ...] = (
    "test_channel_pictures.py",
    "test_compression.py",
    "test_dot_files.py",
    "test_edit_file_ambiguous.py",
    "test_environment_reads.py",
    "test_goal_mode_default.py",
    "test_kernel_paths.py",
    "test_launch_jobs.py",
    "test_model_refusal.py",
    "test_open_plan_finish.py",
    "test_openable_files.py",
    "test_page_by_path.py",
    "test_plan_proof.py",
    "test_service_install.py",
    "test_shell_assess_characterization.py",
    "test_shell_guard_awk.py",
    "test_shell_guard_git.py",
    "test_shell_guard_handed.py",
    "test_shell_guard_linear.py",
    "test_shell_guard_ordinary.py",
    "test_shell_guard_programs.py",
    "test_shell_guard_time.py",
    "test_shell_guard_zsh.py",
    "test_shell_long_lines.py",
    "test_shell_policy.py",
    "test_shell_release.py",
    "test_shell_senders.py",
    "test_shell_start_files.py",
    "test_third_party_files.py",
    "test_third_party_roads.py",
    "test_unread_payment.py",
    "test_vault_shell.py",
    "test_written_script_payment.py",
)

MACOS_ONLY: tuple[str, ...] = (
    # They open files with flags Linux has not (``O_SEARCH`` with ``O_NOFOLLOW_ANY``), or draw with Quartz.
    "test_notes_file.py",
    "test_read_pdf.py",
    # It builds the whole registry, the desktop's tools with it.
    "test_freedom_contract.py",
    # The desktop's own.
    "test_browser_step_meaning.py",
    "test_clipboard_reads.py",
    "test_closed_pages.py",
    "test_control_hand.py",
    "test_desktop_apps.py",
    "test_desktop_away.py",
    "test_desktop_background.py",
    "test_desktop_batch_front.py",
    "test_desktop_deadline.py",
    "test_desktop_failures.py",
    "test_desktop_front.py",
    "test_desktop_long_lists.py",
    "test_desktop_menu_titles.py",
    "test_desktop_numbers.py",
    "test_desktop_opening.py",
    "test_desktop_outcomes.py",
    "test_desktop_own_windows.py",
    "test_desktop_paste.py",
    "test_desktop_pointer.py",
    "test_desktop_press_click.py",
    "test_desktop_readback.py",
    "test_desktop_return_text.py",
    "test_desktop_review.py",
    "test_desktop_screenshots.py",
    "test_desktop_secrets.py",
    "test_desktop_stop.py",
    "test_desktop_terminal_steps.py",
    "test_guard.py",
    # It builds the whole registry, the desktop tools with it, as test_tool_groups.py does.
    "test_harness_tool_parity.py",
    "test_imessage_channel.py",
    "test_live_screen.py",
    # It renders every built-in tool's schema, the desktop's with it (item 1858).
    "test_prompt_surface.py",
    "test_qr.py",
    "test_scaffold.py",
    "test_screen_text.py",
    "test_screenshot_redaction_order.py",
    "test_tool_groups.py",
    "test_tool_texts.py",
)

_GONE: list[str] = [name for name in (*KERNEL_PATHS, *MACOS_ONLY) if not (Path(__file__).parent / name).is_file()]
if _GONE:
    raise FileNotFoundError(f"tests/unit/conftest.py lists tests that are not there: {_GONE}")


def _frameworks_here() -> bool:
    """Whether PyObjC's AppKit can be imported here. An import hook that refuses the name (a run that stands in for
    Linux on a Mac) raises rather than answering None."""
    try:
        return importlib.util.find_spec("AppKit") is not None
    except ModuleNotFoundError:
        return False


collect_ignore: list[str] = [] if _frameworks_here() else list(MACOS_ONLY)


@pytest.fixture(scope="module", autouse=True)
def _linux_names_the_paths(request: pytest.FixtureRequest) -> Iterator[None]:
    """Where macOS is not, the files of :data:`KERNEL_PATHS` run with what the smoke tests put in the place of its
    kernel's path names and of Seatbelt's check at a start."""
    if request.path.name not in KERNEL_PATHS or _frameworks_here():
        yield
        return
    from linux_smoke import install_linux_smoke_stand_ins

    with pytest.MonkeyPatch.context() as patch:
        install_linux_smoke_stand_ins(patch)
        yield


# How a test file names the marker of the tests that need macOS: what :func:`pytest_ignore_collect` looks for.
_MARK: str = "mark.macos"


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    """With ``--macos-only``, a file that holds no test of it is not imported: on a Mac of GitHub's the import of the
    850 others was more than half of the step (item 4239)."""
    if not config.getoption("--macos-only") or not collection_path.match("test_*.py"):
        return None
    name: str = collection_path.name
    if name in MACOS_ONLY or (config.getoption("--kernel-paths") and name in KERNEL_PATHS):
        return None
    return None if _MARK in collection_path.read_text(encoding="utf-8") else True


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--macos-only",
        action="store_true",
        default=False,
        help="run only the unit tests Linux leaves out: the files listed here and the tests marked macos (the gate's "
        "macOS job, as its Linux job runs every other one)",
    )
    parser.addoption(
        "--kernel-paths",
        action="store_true",
        default=False,
        help="with --macos-only: the files Linux runs with stand-ins for macOS's kernel too (the night's run, a "
        "release's and one by hand)",
    )


def _of_macos(item: pytest.Item, kernel_paths: bool) -> bool:
    """Whether the macOS job runs the test: Linux leaves it out (its file is listed above, or it is marked ``macos``),
    or, with ``kernel_paths``, Linux runs it with stand-ins alone."""
    name: str = item.path.name
    return name in MACOS_ONLY or item.get_closest_marker("macos") is not None or (kernel_paths and name in KERNEL_PATHS)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """A test marked ``macos`` (one of a module whose other tests run anywhere) is skipped where the frameworks are
    not. With ``--macos-only`` (the gate's macOS job), only the tests Linux leaves out are kept: the gate's Linux job
    runs every other one, so on main's push the two together run each unit test once. ``--kernel-paths`` keeps the files
    Linux runs with stand-ins too."""
    if config.getoption("--macos-only"):
        if not _frameworks_here():
            raise pytest.UsageError("--macos-only runs the tests that need macOS, and this is not macOS")
        kernel_paths: bool = config.getoption("--kernel-paths")
        kept: list[pytest.Item] = [item for item in items if _of_macos(item, kernel_paths)]
        config.hook.pytest_deselected(items=[item for item in items if not _of_macos(item, kernel_paths)])
        items[:] = kept
        return
    if _frameworks_here():
        return
    skip: pytest.MarkDecorator = pytest.mark.skip(reason="needs macOS (its kernel's paths, AppKit or Quartz)")
    for item in items:
        if item.get_closest_marker("macos") is None:
            continue
        if _MARK not in item.path.read_text(encoding="utf-8"):
            raise pytest.UsageError(f"{item.nodeid} needs {_MARK} written in its file, or no Mac runs it")
        item.add_marker(skip)
