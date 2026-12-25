"""Item 4227: a line whose part is not read keeps the payment its plain words show. Every mode asks about a payment by
its flag alone, yolo and free mode too. The lines are judged here, never run."""

import time
from pathlib import Path

import pytest

from dotagent.policy import shell
from dotagent.policy.shell import ShellAssessment, assess_applescript, assess_shell, assess_typed


def _press(label: str) -> str:
    return f'tell application "System Events" to click button "{label}" of window 1 of process "Safari"'


def _word(text: str) -> str:
    """``text`` as one word of a shell, in single quotes."""
    return "'" + text.replace("'", "'\\''") + "'"


_PRESS: str = _press("Pay now")
_PAY: str = f"osascript -e {_word(_PRESS)}"
_ESCAPED: str = _PRESS.replace('"', '\\"')
# Each level reads the one before twice: past what is read of a line, in 400 characters.
_DOUBLING: str = "a0=true; " + "; ".join(f"a{at}='eval $a{at - 1}; eval $a{at - 1}'" for at in range(1, 13))
_FILLED: str = f"{_DOUBLING}; eval $a12; "


# A command whose name only the running line knows: the cheapest part that is not read.
_UNKNOWN: str = "$(which true); "


def _in_csh(label: str) -> str:
    """A script that presses the control ``label``, in a line of the C shell, which the guard does not read."""
    return f"csh -c {_word(f'osascript -e {_word(_press(label))}')}"


def _judged(line: str, home: Path) -> ShellAssessment:
    workspace: Path = home / "workspace"
    return assess_shell(line, workspace, workspace, (home / ".ssh",), ())


@pytest.mark.parametrize(
    "line",
    [
        pytest.param(f"{_FILLED}bash <<'X'\n{_PAY}\nX", id="handed in a heredoc"),
        pytest.param(f'{_FILLED}sh -c "osascript -e \\"{_ESCAPED}\\""', id="handed as a string"),
        pytest.param("$(echo " * 14 + _PAY + ")" * 14, id="nested too deep"),
        pytest.param(f"bash <<'X'\n{_PAY}\nX\necho 'never closed", id="a line that cannot be parsed"),
        pytest.param(f"o=$(which osascript); $o -e {_word(_PRESS)}", id="a name known as the line runs"),
        pytest.param(_in_csh("Pay now"), id="a C shell's line"),
        pytest.param(
            f"python3 -c {_word(f'import subprocess; subprocess.run([{"osascript"!r}, {"-e"!r}, {_PRESS!r}])')}",
            id="another language's code",
        ),
        pytest.param(f"hash rm=/usr/bin/osascript; rm -e {_word(_PRESS)} /x", id="a name the line gave a program"),
        pytest.param(f"git -c alias.p={_word('!' + _PAY)} p", id="a git alias"),
        pytest.param(f"echo {_word(_PRESS)} | xargs -0 osascript -e", id="given by a pipe"),
        pytest.param(f"echo {_word(_PRESS)} > p.scpt; osascript p.scpt", id="written to a script and run"),
        pytest.param(
            _in_csh("Pay $129.99 to The Very Long Merchant Name Incorporated of Helsinki, Finland, and renew yearly"),
            id="a long label",
        ),
        pytest.param(_in_csh("Rent Schindler's List $3.99"), id="a label with an apostrophe"),
        pytest.param(_in_csh("Pay\\u00a0now"), id="a label with an escape"),
    ],
)
def test_a_payment_stands_though_a_part_of_the_line_is_not_read(line: str, tmp_path: Path) -> None:
    assert "financial" in _judged(line, tmp_path).flags


def test_so_does_one_typed_at_a_terminal_and_one_a_script_hands_to_a_shell(tmp_path: Path) -> None:
    workspace: Path = tmp_path / "workspace"
    for typed in ([_in_csh("Pay now")], [f"echo {_word(_PAY)} > p.sh", None]):
        assert "financial" in assess_typed(typed, workspace, workspace, (), ()).flags
    written: str = f"bash <<'X'\n{_PAY}\nX".replace('"', '\\"')
    script: str = f'do shell script "{written}"'
    assert "financial" in assess_applescript(script, "AppleScript", workspace, workspace, (), ()).flags


@pytest.mark.parametrize(
    "rest",
    [
        pytest.param(f"osascript -e {_word(_press('Close'))}", id="a press that pays nothing"),
        pytest.param("echo 'Pay now'", id="words alone"),
        pytest.param(
            "cat > shop.tsx <<'X'\n<button onClick={go}>\"Pay now\"</button> // a click\nX", id="a page's code"
        ),
    ],
)
def test_an_unread_line_that_presses_nothing_that_pays_is_no_payment(rest: str, tmp_path: Path) -> None:
    judged: ShellAssessment = _judged(f"{_UNKNOWN}{rest}", tmp_path)
    assert judged.risk == "high" and "financial" not in judged.flags


def test_a_very_long_unread_line_is_looked_through_at_once() -> None:
    """A yolo run's line has no longest length (item 2648)."""
    line: str = f"osascript -e 'click' {'x' * 40} ' " * 30_000
    started: float = time.process_time()
    assert shell._unread_payment(line, [shell._unknown("not read")]) == []
    assert time.process_time() - started < 2.0
