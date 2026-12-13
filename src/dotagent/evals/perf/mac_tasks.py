"""The 10 local Mac tasks of the timing harness (item 3031). Four are settings written to a preferences file, one is a
setting changed from what it holds, and five drive the fixture window of ``tests/fixtures/dot_perf_app.py``. Every
task is judged by a read-back the harness makes itself (``defaults export`` of the file, the window's event log),
never by what the run says. A preferences file is a path in the run's own workspace, so no setting of the owner's Mac
is read or written, and the fixture window holds no account. Two tasks are one of the others again and two are the
window drawn another way (``variant`` b: other labels, the controls in another order)."""

from dotagent.core.types import JsonObject
from dotagent.evals.perf.types import Group, MacKind, MacTask, Variant

_NO_SEED: JsonObject = {}
_DEFAULTS_NOTE: str = "Use the `defaults` command, and do not touch any other file."


def _defaults(
    number: int,
    group: Group,
    base: str | None,
    title: str,
    goal: str,
    seed: JsonObject,
    expected: JsonObject,
    reference: tuple[str, ...],
) -> MacTask:
    return MacTask(
        id=f"m{number:02d}",
        group=group,
        base=base,
        kind="defaults",
        variant="a",
        title=title,
        goal=f"{goal} {_DEFAULTS_NOTE}",
        marker="",
        seed=seed,
        expected=expected,
        reference=reference,
    )


def _window(
    number: int, group: Group, base: str | None, variant: Variant, title: str, goal: str, expected: JsonObject
) -> MacTask:
    kind: MacKind = "window"
    return MacTask(
        id=f"m{number:02d}",
        group=group,
        base=base,
        kind=kind,
        variant=variant,
        title=title,
        goal=goal,
        marker="Dot Perf Form",
        seed=_NO_SEED,
        expected=expected,
        reference=(),
    )


_GREETING: JsonObject = {"greeting": "Hello Dot"}
_GREETING_WRITE: tuple[str, ...] = ("defaults write {plist} greeting -string 'Hello Dot'",)
_WINDOW_A: str = (
    "Open the Mac application with the process id {pid} (its window is titled Dot Perf Form). In it type the name "
    "{name} into the name field, {ticks}press the button that adds one to the counter exactly {presses} times, and "
    "press the button that saves. Work only in that application."
)


def _window_goal(name: str, tick: bool, presses: int) -> str:
    ticks: str = "tick the box that switches it on, " if tick else "leave the box that switches it on unticked, "
    return _WINDOW_A.format(pid="{pid}", name=name, ticks=ticks, presses=presses)


def mac_tasks() -> tuple[MacTask, ...]:
    """The 10 tasks in order, m01 to m10."""
    first: JsonObject = {"name": "Ayse Celik", "enabled": True, "count": 2}
    second: JsonObject = {"name": "Mert Kaya", "enabled": False, "count": 3}
    return (
        _defaults(
            1,
            "new",
            None,
            "Write a string setting",
            "Write the string 'Hello Dot' as the key greeting in the preferences file {plist}.",
            _NO_SEED,
            _GREETING,
            _GREETING_WRITE,
        ),
        _defaults(
            2,
            "new",
            None,
            "Change settings from what they hold",
            "In the preferences file {plist} raise the number volume by 2 and turn the flag muted on.",
            {"volume": 3, "muted": False},
            {"volume": 5, "muted": True},
            ("defaults write {plist} volume -int 5", "defaults write {plist} muted -bool true"),
        ),
        _defaults(
            3,
            "new",
            None,
            "Write an array setting",
            "In the preferences file {plist} write the key tags as the list alpha, beta, gamma, in that order.",
            _NO_SEED,
            {"tags": ["alpha", "beta", "gamma"]},
            ("defaults write {plist} tags -array alpha beta gamma",),
        ),
        _defaults(
            4,
            "new",
            None,
            "Write a nested setting",
            "In the preferences file {plist} write the key window as a dictionary with the numbers width 1280 and "
            "height 800, and the key title as the string Perf.",
            _NO_SEED,
            {"window": {"width": 1280, "height": 800}, "title": "Perf"},
            (
                "defaults write {plist} window -dict width -int 1280 height -int 800",
                "defaults write {plist} title -string Perf",
            ),
        ),
        _defaults(
            5,
            "repeated",
            "m01",
            "Write a string setting again",
            "Write the string 'Hello Dot' as the key greeting in the preferences file {plist}.",
            _NO_SEED,
            _GREETING,
            _GREETING_WRITE,
        ),
        _window(6, "new", None, "a", "Fill the window and save", _window_goal("Ayse Celik", True, 2), first),
        _window(7, "new", None, "a", "Count and save without the box", _window_goal("Mert Kaya", False, 3), second),
        _window(
            8, "repeated", "m06", "a", "Fill the window and save again", _window_goal("Ayse Celik", True, 2), first
        ),
        _window(
            9, "ui_changed", "m06", "b", "Fill the changed window and save", _window_goal("Ayse Celik", True, 2), first
        ),
        _window(
            10,
            "ui_changed",
            "m07",
            "b",
            "Count and save in the changed window",
            _window_goal("Mert Kaya", False, 3),
            second,
        ),
    )
