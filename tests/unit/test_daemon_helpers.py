"""Pure helpers extracted from ``run_daemon`` (item 3370): snapshot page addresses and restart exit status."""

from dotagent.server.daemon import RESTART_CODE, _daemon_exit_code, _DaemonStop, _snapshot_addresses


def test_snapshot_addresses_include_local_loopback_localhost_and_reach_hosts() -> None:
    assert _snapshot_addresses("127.0.0.1", 8765, []) == [
        "http://127.0.0.1:8765",
        "http://localhost:8765",
    ]
    assert _snapshot_addresses("::1", 9000, ["dot.tailnet.ts.net", "mac.local"]) == [
        "http://[::1]:9000",
        "http://localhost:9000",
        "https://dot.tailnet.ts.net",
        "https://mac.local",
    ]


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
