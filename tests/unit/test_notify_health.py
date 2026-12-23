"""HTTP answering is not the same as a phone being able to hear Dot."""

from dotagent.notify.health import NotifyHealth


def test_a_dead_push_watch_is_down_while_a_process_with_no_watch_is_off() -> None:
    watch: NotifyHealth = NotifyHealth()
    assert watch.summary() == "off"
    watch.mark_live()
    assert watch.summary() == "ok"
    watch.mark_down()
    assert watch.summary() == "down"
