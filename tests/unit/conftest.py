"""The unit tests that drive macOS itself (AppKit, Quartz, the accessibility API, ScreenCaptureKit, VideoToolbox) are
left out where those frameworks are not, as on the Linux a cloud agent works on (item 1270); every other unit test runs
there. A module is listed here only when what it tests is the desktop's own: one that reaches the frameworks through
code that only names a type or a constant is fixed in that code instead. The gate's Linux job runs every other unit
test, and its macOS job runs these alone (``--macos-only``, item 1872), so each runs once; a listed file that is gone
stops the collection, so the list cannot leave a test out by a name it no longer has.
"""

import importlib.util
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

MACOS_ONLY: tuple[str, ...] = (
    # Nearly all of their tests read paths the way macOS's kernel names them (``O_EVTONLY``, ``F_GETPATH``: the shell
    # guard, the files of the pages and of the channels) or draw with Quartz.
    "test_channel_pictures.py",
    "test_compression.py",
    "test_dot_files.py",
    "test_edit_file_ambiguous.py",
    "test_environment_reads.py",
    "test_freedom_contract.py",
    "test_goal_mode_default.py",
    "test_kernel_paths.py",
    # It resolves paths as the kernel does on macOS (os.O_EVTONLY), as test_kernel_paths.py does (item 2646).
    "test_launch_jobs.py",
    "test_model_refusal.py",
    "test_notes_file.py",
    "test_open_plan_finish.py",
    "test_openable_files.py",
    "test_page_by_path.py",
    "test_plan_proof.py",
    "test_read_pdf.py",
    "test_service_install.py",
    "test_shell_assess_characterization.py",
    "test_shell_guard_awk.py",
    "test_shell_guard_git.py",
    "test_shell_guard_handed.py",
    "test_shell_guard_linear.py",
    "test_shell_guard_ordinary.py",
    "test_shell_guard_programs.py",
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
    "test_desktop_menu_titles.py",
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

_GONE: list[str] = [name for name in MACOS_ONLY if not (Path(__file__).parent / name).is_file()]
if _GONE:
    raise FileNotFoundError(f"tests/unit/conftest.py lists macOS-only tests that are not there: {_GONE}")


def _frameworks_here() -> bool:
    """Whether PyObjC's AppKit can be imported here. An import hook that refuses the name (a run that stands in for
    Linux on a Mac) raises rather than answering None."""
    try:
        return importlib.util.find_spec("AppKit") is not None
    except ModuleNotFoundError:
        return False


# A measurement on a branch that never merges: which of them run on Linux with the paths read as Linux names them.
_TRY: bool = os.environ.get("DOT_TRY_LINUX") == "1"
collect_ignore: list[str] = [] if _frameworks_here() or _TRY else list(MACOS_ONLY)


@pytest.fixture(scope="session", autouse=True)
def _linux_paths() -> Iterator[None]:
    if not _TRY:
        yield
        return
    from linux_smoke import _linux_folder_path, _linux_opened_path

    from dotagent.channels import pictures
    from dotagent.policy import paths

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(paths, "_folder_path", _linux_folder_path)
        patch.setattr(pictures, "_opened_path", _linux_opened_path)
        yield


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--macos-only",
        action="store_true",
        default=False,
        help="run only the unit tests Linux leaves out: the files listed here and the tests marked macos (the gate's "
        "macOS job, as its Linux job runs every other one)",
    )


def _needs_macos(item: pytest.Item) -> bool:
    """Whether Linux leaves the test out: its file is listed above, or it is marked ``macos``."""
    return item.path.name in MACOS_ONLY or item.get_closest_marker("macos") is not None


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """A test marked ``macos`` (one of a module whose other tests run anywhere) is skipped where the frameworks are
    not. With ``--macos-only`` (the gate's macOS job), only the tests Linux leaves out are kept: the gate's Linux job
    runs every other one, so the two together run each unit test once."""
    if config.getoption("--macos-only"):
        if not _frameworks_here():
            raise pytest.UsageError("--macos-only runs the tests that need macOS, and this is not macOS")
        dropped: list[pytest.Item] = [item for item in items if not _needs_macos(item)]
        config.hook.pytest_deselected(items=dropped)
        items[:] = [item for item in items if _needs_macos(item)]
        return
    if _frameworks_here() or _TRY:
        return
    skip: pytest.MarkDecorator = pytest.mark.skip(reason="needs macOS (its kernel's paths, AppKit or Quartz)")
    for item in items:
        if item.get_closest_marker("macos") is not None:
            item.add_marker(skip)
