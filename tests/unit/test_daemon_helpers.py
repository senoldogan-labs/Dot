"""Pure helpers extracted from ``run_daemon`` (item 3370): the restart exit status."""

from dotagent.server.daemon import RESTART_CODE, _daemon_exit_code, _DaemonStop


def test_daemon_stop_and_exit_code_distinguish_clean_stop_from_restart() -> None:
    stopped = _DaemonStop()
    assert not stopped.event.is_set()
    assert _daemon_exit_code(stopped.restart_wanted) == 0
    stopped.event.set()
    assert stopped.event.is_set()
    assert _daemon_exit_code(stopped.restart_wanted) == 0

    restarted = _DaemonStop()
    restarted.restart()
    assert restarted.event.is_set()
    assert _daemon_exit_code(restarted.restart_wanted) == RESTART_CODE
