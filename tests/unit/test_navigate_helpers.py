"""Pure navigation retry and failure classification helpers split out of ``navigate`` (item 3312)."""

from dotagent.browser import driver
from dotagent.browser.driver import Navigation


def test_transient_navigation_markers_are_detected_and_non_transient_errors_are_not() -> None:
    assert driver._is_transient_navigation("Page.goto: Navigation interrupted by another navigation")
    assert driver._is_transient_navigation("Page.goto: net::ERR_HTTP2_PROTOCOL_ERROR at https://a.example/")
    assert driver._is_transient_navigation("Page.goto: net::ERR_SOCKET_NOT_CONNECTED at https://a.example/")
    assert not driver._is_transient_navigation("Page.goto: net::ERR_ABORTED at https://a.example/")
    assert not driver._is_transient_navigation("Page.goto: Timeout 1000ms exceeded.")


def test_aborted_navigation_decision_tracks_prior_failures_across_cut_retries() -> None:
    prior = driver._NavigationState(cut=False, failures=2)
    assert driver._decide_aborted_navigation("https://a.example/next", prior) == Navigation(
        None, "https://a.example/next"
    )
    assert driver._decide_aborted_navigation(None, prior) == driver._NavigationState(cut=True, failures=2)
    assert driver._decide_aborted_navigation(None, driver._NavigationState(cut=True, failures=2)) == (
        driver._NavigationFailure("navigation failed", 4)
    )


def test_failed_navigation_decision_exhausts_transient_attempts_and_uses_last_status() -> None:
    reset = "Page.goto: net::ERR_CONNECTION_RESET at https://a.example/"
    assert driver._decide_failed_navigation(reset, driver._NavigationState(cut=True, failures=0), 2, ()) == (
        True,
        driver._NavigationState(cut=True, failures=1),
    )
    assert driver._decide_failed_navigation(reset, driver._NavigationState(cut=True, failures=1), 2, ()) == (
        True,
        driver._NavigationFailure("navigation failed", 2),
    )
    empty = "Page.goto: net::ERR_HTTP_RESPONSE_CODE_FAILURE at https://a.example/"
    assert driver._decide_failed_navigation(empty, driver._NavigationState(), 3, (302, 403)) == (
        False,
        driver._NavigationFailure("the page got HTTP 403 and an empty body", 1),
    )
