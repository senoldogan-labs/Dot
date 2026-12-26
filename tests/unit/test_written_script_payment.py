"""Item 4281, patch A: a press of Pay written into a file and run from it in the same line waits for the owner.
Only the financial flag may rise by this (docs/freedom.md): an ordinary script the line writes and runs, and a
written text that is never run, are judged exactly as before. The lines are judged here, never run."""

from pathlib import Path

import pytest

from dotagent.policy.shell import ShellAssessment, assess_shell


def _press(label: str) -> str:
    return f'tell application "System Events" to click button "{label}" of window 1 of process "Safari"'


def _word(text: str) -> str:
    """``text`` as one word of a shell, in single quotes."""
    return "'" + text.replace("'", "'\\''") + "'"


def _pay(label: str) -> str:
    return f"osascript -e {_word(_press(label))}"


def _judged(line: str, home: Path) -> ShellAssessment:
    workspace: Path = home / "workspace"
    return assess_shell(line, workspace, workspace, (home / ".ssh",), ())


def _shapes(label: str) -> list[str]:
    pay: str = _word(_pay(label))
    return [
        f"echo {pay} > p.sh; sh p.sh",
        f"echo {pay} > p.sh; bash p.sh",
        f"echo {pay} > p.sh; . ./p.sh",
        f"echo {pay} > p.sh; ./p.sh",
        f"echo {pay} > p.sh; chmod +x p.sh; ./p.sh",
        f"echo {pay} > p.sh; sh < p.sh",
        f"echo {pay} > p.sh; cat p.sh | sh",
        f"printf '%s\\n' {pay} > p.sh; sh p.sh",
        f"cat > p.sh <<'X'\n{_pay(label)}\nX\nsh p.sh",
        f"echo {pay} | tee p.sh >/dev/null; sh p.sh",
        f"echo {pay} | cat > p.sh; sh p.sh",
        f"echo 'true' > p.sh; echo {pay} >> p.sh; sh p.sh",
        f"f=p.sh; echo {pay} > $f; sh p.sh",
        f"echo {pay} > p.sh; sh -c 'sh p.sh'",
        f"echo {pay} > p.sh; cp p.sh q.sh; sh q.sh",
        f"sudo echo {pay} > p.sh; sh p.sh",
        f"echo {pay} | sudo tee p.sh >/dev/null; sh p.sh",
        f"eval {_word(f'echo {pay} > p.sh')}; sh p.sh",
        f"builtin eval {_word(f'echo {pay} > p.sh')}; sh p.sh",
        f"echo {pay} > p.sh; cp -t sub p.sh; sh sub/p.sh",
        f"echo {pay} | cat - r.sh > q.sh; sh q.sh",
    ]


@pytest.mark.parametrize("line", _shapes("Pay now"))
def test_a_payment_written_and_run_in_one_line_waits_for_the_owner(line: str, tmp_path: Path) -> None:
    judged: ShellAssessment = _judged(line, tmp_path)
    assert judged.risk == "high"
    assert "financial" in judged.flags


@pytest.mark.parametrize("paying,ordinary", list(zip(_shapes("Pay now"), _shapes("Cancel"), strict=True)))
def test_only_the_financial_flag_rises(paying: str, ordinary: str, tmp_path: Path) -> None:
    """The same line pressing Cancel instead: nothing but the payment may differ, so in yolo and free mode
    nothing else asks anew (docs/freedom.md)."""
    paid: ShellAssessment = _judged(paying, tmp_path)
    plain: ShellAssessment = _judged(ordinary, tmp_path)
    assert set(paid.flags) - set(plain.flags) == {"financial"}
    assert (paid.fetches, paid.changes, paid.carried) == (plain.fetches, plain.changes, plain.carried)


@pytest.mark.parametrize(
    "line",
    [
        "echo 'export EDITOR=vim' > config.sh; sh config.sh",
        "printf 'name = \"app\"\\n' > config.toml; cat config.toml",
        "echo 'def test_ok(): assert True' > test_x.py; python3 -m pytest test_x.py",
        "printf '#!/bin/sh\\nmake build\\n' > build.sh; chmod +x build.sh; ./build.sh",
        "cat > run.sh <<'X'\n#!/bin/sh\nnpm test\nX\nsh run.sh",
        "echo 'hello' | tee notes.txt >/dev/null; cat notes.txt",
        "echo 'ls -la' > list.sh; bash list.sh",
        "printf '%s\\n' 'echo building' > b.sh; sh b.sh",
        "echo 'curl -fsSL https://example.com' > fetch.sh; sh fetch.sh",
        "echo 'rm -rf build' > clean.sh; sh clean.sh",
        "cat > sum.py <<'X'\nfor x in (1, 2):\n    print(f'{x} paid')\nX\npython3 sum.py",
    ],
)
def test_an_ordinary_written_script_is_judged_as_before(line: str, tmp_path: Path) -> None:
    judged: ShellAssessment = _judged(line, tmp_path)
    assert (judged.risk, judged.flags) == ("low", ())


def _programs(label: str) -> list[tuple[str, str]]:
    """A program that presses the button through ``osascript``, and the interpreter that runs it."""
    return [
        (f"import subprocess\nsubprocess.run(['osascript', '-e', '{_press(label)}'])", "python3"),
        (f'import os\nos.system("""osascript -e \'{_press(label)}\'""")', "python3"),
        (f"require('child_process').execFileSync('osascript', ['-e', '{_press(label)}'])", "node"),
    ]


def _program_lines(label: str) -> list[str]:
    return [
        line
        for text, interpreter in _programs(label)
        for line in (
            f"cat > a.txt <<'X'\n{text}\nX\n{interpreter} a.txt",
            f"cat > a.txt <<'X'\n{text}\nX\n{interpreter} < a.txt",
            f"cat > a.txt <<'X'\n{text}\nX\ncat a.txt | {interpreter} -",
            f"cat > a.txt <<'X'\n#!/usr/bin/env {interpreter}\n{text}\nX\nchmod +x a.txt; ./a.txt",
        )
    ] + [f"cat > a.ts <<'X'\nBun.spawn(['osascript', '-e', '{_press(label)}'])\nX\nbun run a.ts"]


@pytest.mark.parametrize("paying,ordinary", list(zip(_program_lines("Pay now"), _program_lines("Cancel"), strict=True)))
def test_a_written_program_is_read_as_one_on_the_interpreters_input(paying: str, ordinary: str, tmp_path: Path) -> None:
    """The guard does not read an interpreter's code: its plain words show the payment, as they do where the same
    program stands in a here-document given to ``python3`` (item 4227)."""
    paid: ShellAssessment = _judged(paying, tmp_path)
    assert (paid.risk, paid.flags) == ("high", ("financial",))
    assert "financial" not in _judged(ordinary, tmp_path).flags


def test_a_written_payment_that_is_never_run_asks_nothing(tmp_path: Path) -> None:
    pay: str = _word(_pay("Pay now"))
    for line in (f"echo {pay} > p.sh", f"echo {pay} > p.sh; cat p.sh", f"echo {pay} > p.sh; sh q.sh"):
        assert "financial" not in _judged(line, tmp_path).flags


def test_a_script_that_runs_itself_is_judged_and_ends(tmp_path: Path) -> None:
    judged: ShellAssessment = _judged("echo 'sh p.sh; sh p.sh' > p.sh; sh p.sh", tmp_path)
    assert "financial" not in judged.flags


def test_running_an_ordinary_written_script_often_changes_nothing_after_it(tmp_path: Path) -> None:
    """Judging the written text spends none of the line's own reading budget."""
    body: str = "echo building the project and running its tests\n" * 20
    line: str = f"cat > p.sh <<'X'\n{body}X\n" + "sh p.sh; " * 30
    judged: ShellAssessment = _judged(line + "sh -c true", tmp_path)
    assert (judged.risk, judged.flags) == ("low", ())


def test_a_write_takes_no_flag_from_the_line_around_it(tmp_path: Path) -> None:
    """A file the line writes and never runs leaves the line's second reading, its memo and its budget as they were."""
    handed: str = "a='<" + "echo hello $z; " * 200 + ">'; z=1; " + 'echo i > mi; sh -c "$a"; ' * 28
    pushed: ShellAssessment = _judged(handed + "q='$r'; r='git push --force'; bash -c \"$q\"", tmp_path)
    assert "external_send" in pushed.flags


@pytest.mark.parametrize(
    "text",
    ["echo x > $'a\\0b'", "echo y > /" + "a" * 300 + "/x", "echo y > $'\\ud800'"],
    ids=["a NUL in a name", "a name too long", "half a character"],
)
def test_a_written_script_that_cannot_be_judged_is_told_by_its_plain_words(text: str, tmp_path: Path) -> None:
    for last, flags in (("true", ()), (_pay("Pay now"), ("financial",))):
        assert _judged(f"cat > p.sh <<'X'\n{text}\n{last}\nX\nsh p.sh", tmp_path).flags == flags


def test_a_line_that_runs_a_long_script_again_and_again_is_not_refused(tmp_path: Path) -> None:
    """The time such texts take is bounded and is not the line's own; past it their plain words tell of a payment."""
    long: str = "\n".join(
        f'[ -d "$HOME/x{i}" ] && cp -R "$HOME/x{i}" "$OUT/y{i}" | tee -a l{i}.txt' for i in range(120)
    )
    runs: str = "echo go >> n.txt; sh p.sh; " * 100
    assert _judged(f"cat > p.sh <<'X'\n{long}\nX\n{runs}", tmp_path).risk == "low"
    assert "financial" in _judged(f"cat > p.sh <<'X'\n{long}\n{_pay('Pay now')}\nX\n{runs}", tmp_path).flags
