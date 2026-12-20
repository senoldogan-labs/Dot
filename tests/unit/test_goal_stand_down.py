"""When the goal check stands down (item 3579): a goal that holds no task ends as it stands; a goal with work in
it is checked as before, also when its finish stops to ask whether to go on."""

import pytest

from dotagent.agent.goal_stand_down import goal_check_stands_down, holds_no_task


@pytest.mark.parametrize(
    "goal",
    [
        "Merhaba",
        "merhaba!",
        "Selamün aleyküm",
        "Günaydın, nasılsın?",
        "İyi akşamlar",
        "Teşekkürler",
        "Hello",
        "Hi Dot, how are you?",
        "Good morning",
        "Thanks!",
        "Tamam",
        "Görüşürüz",
    ],
)
def test_a_message_of_no_task_holds_no_task(goal: str) -> None:
    assert holds_no_task(goal)


@pytest.mark.parametrize(
    "goal",
    [
        "Merhaba, nettiauto gibi sistemlerde biraz çalışalım",
        "Hello, gather ten facts about the moon",
        "Thanks, now fix the login page",
        "Gather ten facts about the moon.",
        "",
        "İyi akşamlar, yarınki toplantıyı hazırla ve özetini gönder lütfen",
    ],
)
def test_a_message_with_work_in_it_holds_a_task(goal: str) -> None:
    assert not holds_no_task(goal)


def test_the_check_stands_down_only_for_a_goal_of_no_task() -> None:
    assert goal_check_stands_down("Merhaba", "Merhaba! Hangi göreve çalışayım?")
    assert goal_check_stands_down("Merhaba", "Merhaba, hoş geldin.")
    assert not goal_check_stands_down("Merhaba", "")


def test_the_check_still_holds_real_work_that_stops_to_ask() -> None:
    assert not goal_check_stands_down("Gather ten facts.", "Four facts are gathered.")
    assert not goal_check_stands_down("Gather ten facts.", "Four are gathered. Shall I go on?")
    assert not goal_check_stands_down("Merhaba, nettiauto gibi sistemlerde biraz çalışalım", "Hangi sistem?")
