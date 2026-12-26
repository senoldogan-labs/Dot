"""Item 4281: a press of Pay in a script file a line runs waits for the owner, whether the same line wrote the
file (patch A) or an earlier call did and classify reads it from disk (patch B). Only the financial flag may rise
by this (docs/freedom.md): an ordinary script, and a written text that is never run, are judged exactly as
before. The lines are judged here, never run."""

from pathlib import Path

import pytest

from dotagent.policy.shell import ShellAssessment, assess_shell
from dotagent.policy.types import ActionInfo
from dotagent.tools.shell import ShellArgs, classify_shell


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
    # Why it is flagged, not only that it is: the written text itself presses a control that pays.
    assert "presses a control that pays" in judged.reasons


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


def _classified(line: str, home: Path, dot_paths: tuple[Path, ...] = ()) -> ActionInfo:
    workspace: Path = home / "workspace"
    workspace.mkdir(exist_ok=True)
    return classify_shell(ShellArgs(command=line), workspace, (home / ".ssh",), dot_paths)


def _on_disk(home: Path, name: str, text: str) -> Path:
    workspace: Path = home / "workspace"
    workspace.mkdir(exist_ok=True)
    path: Path = workspace / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def _disk_shapes(label: str) -> list[tuple[str, str, str]]:
    """A script file on disk, its name, and the line that runs it (patch B)."""
    return [
        ("p.sh", _pay(label) + "\n", "sh p.sh"),
        ("p.sh", _pay(label) + "\n", "bash p.sh"),
        ("p.sh", _pay(label) + "\n", ". ./p.sh"),
        ("p.sh", _pay(label) + "\n", "./p.sh"),
        ("p.sh", _pay(label) + "\n", "sh < p.sh"),
        ("p.sh", _pay(label) + "\n", "cat p.sh | sh"),
        ("sub/p.sh", _pay(label) + "\n", "sh sub/p.sh"),
        ("p.sh", _pay(label) + "\n", "cp p.sh q.sh; sh q.sh"),
        ("a.py", _programs(label)[1][0] + "\n", "python3 a.py"),
        ("a.txt", f"#!/usr/bin/env python3\n{_programs(label)[1][0]}\n", "./a.txt"),
    ]


@pytest.mark.parametrize("name,text,line", _disk_shapes("Pay now"))
def test_a_payment_in_a_script_on_disk_waits_for_the_owner(name: str, text: str, line: str, tmp_path: Path) -> None:
    _on_disk(tmp_path, name, text)
    judged: ActionInfo = _classified(line, tmp_path)
    assert judged.risk == "high"
    assert "financial" in judged.flags
    assert "presses a control that pays" in judged.summary


@pytest.mark.parametrize("paying,ordinary", list(zip(_disk_shapes("Pay now"), _disk_shapes("Cancel"), strict=True)))
def test_only_the_financial_flag_rises_from_disk(
    paying: tuple[str, str, str], ordinary: tuple[str, str, str], tmp_path: Path
) -> None:
    name, text, line = paying
    _on_disk(tmp_path, name, text)
    paid: ActionInfo = _classified(line, tmp_path)
    _on_disk(tmp_path, ordinary[0], ordinary[1])
    plain: ActionInfo = _classified(ordinary[2], tmp_path)
    assert set(paid.flags) - set(plain.flags) == {"financial"}
    assert (paid.changes, paid.carried) == (plain.changes, plain.carried)


@pytest.mark.parametrize(
    "name,text,line",
    [
        ("build.sh", "#!/bin/sh\nmake build\n", "./build.sh"),
        ("run.sh", "npm test\n", "sh run.sh"),
        ("sum.py", "for x in (1, 2):\n    print(f'{x} paid')\n", "python3 sum.py"),
        ("p.sh", "sh p.sh\n", "sh p.sh"),
    ],
)
def test_an_ordinary_script_on_disk_is_judged_as_before(name: str, text: str, line: str, tmp_path: Path) -> None:
    _on_disk(tmp_path, name, text)
    judged: ActionInfo = _classified(line, tmp_path)
    assert (judged.risk, judged.flags) == ("low", ())


def test_a_script_that_runs_another_on_disk_is_read_through(tmp_path: Path) -> None:
    _on_disk(tmp_path, "p.sh", "sh q.sh\n")
    _on_disk(tmp_path, "q.sh", _pay("Pay now") + "\n")
    judged: ActionInfo = _classified("sh p.sh", tmp_path)
    assert "financial" in judged.flags
    assert "presses a control that pays" in judged.summary


@pytest.mark.parametrize(
    "write",
    [
        "false && echo true > p.sh",
        "true || cp ok.sh p.sh",
        "f() { echo true > p.sh; }",
        "if false; then echo true > p.sh; fi",
        "cat other.txt > p.sh",
        "cp -n ok.sh p.sh",
        "echo true > q.sh",
        "cd sub; echo true > p.sh; cd ..",
        "F=p.sh; F=q.sh; echo true > $F",
        "false && ln -s p.sh q.sh; echo true > q.sh",
        "false && ln -s . sub; echo true > sub/p.sh",
        "false && ln -s . sub; cd sub; echo true > p.sh; cd ..",
        "false && ln -s . sub; echo true > SUB/p.sh",
        "echo true > p.sh; cd sub; cd ..",
        "pushd sub; echo true > p.sh; popd",
        "cd sub; cd ..; cd sub; echo true > p.sh; cd ..",
        "echo true > p.sh; git checkout p.sh",
    ],
)
def test_a_write_that_may_not_happen_hides_nothing_of_what_the_file_holds(write: str, tmp_path: Path) -> None:
    _on_disk(tmp_path, "p.sh", _pay("Pay now") + "\n")
    _on_disk(tmp_path, "ok.sh", "true\n")
    assert "financial" in _classified(f"{write}; sh p.sh", tmp_path).flags


@pytest.mark.parametrize(
    "write",
    [
        "printf 'echo ok\\n' > p.sh",
        "cat > p.sh <<'X'\necho ok\nX\ntrue",
        "echo true | tee p.sh >/dev/null",
        "cp ok.sh p.sh",
        "cd . && true; echo true > p.sh",
        "ln -s a b; echo true > p.sh",
        "mv ok.sh p.sh",
        "cd sub; echo true > ./p.sh",
    ],
)
def test_a_file_the_line_surely_writes_over_is_judged_by_what_it_puts_there(write: str, tmp_path: Path) -> None:
    """Nothing asks anew in yolo and free mode for a payment that runs no more (docs/freedom.md)."""
    _on_disk(tmp_path, "p.sh", _pay("Pay now") + "\n")
    _on_disk(tmp_path, "ok.sh", "true\n")
    assert _classified(f"{write}; sh p.sh", tmp_path).flags == ()
    assert _classified(f"{write}; chmod +x p.sh && ./p.sh", tmp_path).flags == ()


def test_a_home_the_line_moves_is_another_place(tmp_path: Path) -> None:
    path: Path = _on_disk(tmp_path, "p.sh", _pay("Pay now") + "\n")
    line: str = f"HOME={tmp_path}; echo true > ~/p.sh; HOME={path.parent}; sh ~/p.sh"
    assert "financial" in _classified(line, tmp_path).flags


def test_a_whole_path_is_one_file_wherever_the_line_stands(tmp_path: Path) -> None:
    path: Path = _on_disk(tmp_path, "p.sh", _pay("Pay now") + "\n")
    assert _classified(f"cd sub; echo true > {path}; sh {path}", tmp_path).flags == ()


@pytest.mark.parametrize("kind", ["protected", "dot", "long", "nul", "link"])
def test_a_script_that_is_not_read_at_classify(kind: str, tmp_path: Path) -> None:
    """Only a plain regular file of at most 64 KB with no NUL, neither protected nor one of Dot's own, is read."""
    pay: str = _pay("Pay now") + "\n"
    dot_paths: tuple[Path, ...] = ()
    if kind == "protected":
        (tmp_path / ".ssh").mkdir()
        (tmp_path / ".ssh" / "p.sh").write_text(pay)
        line = "sh ../.ssh/p.sh"
    elif kind == "dot":
        _on_disk(tmp_path, "dot/p.sh", pay)
        dot_paths = (tmp_path / "workspace" / "dot",)
        line = "sh dot/p.sh"
    elif kind == "long":
        _on_disk(tmp_path, "p.sh", pay + "# " + "x" * (64 * 1024) + "\n")
        line = "sh p.sh"
    elif kind == "nul":
        _on_disk(tmp_path, "p.sh", pay + "\0")
        line = "sh p.sh"
    else:  # a link is read where it lands, so a link into a protected folder is not read
        (tmp_path / ".ssh").mkdir()
        (tmp_path / ".ssh" / "real.sh").write_text(pay)
        (tmp_path / "workspace").mkdir(exist_ok=True)
        (tmp_path / "workspace" / "p.sh").symlink_to(tmp_path / ".ssh" / "real.sh")
        line = "sh p.sh"
    assert "financial" not in _classified(line, tmp_path, dot_paths).flags


def test_an_append_is_judged_behind_what_the_file_holds(tmp_path: Path) -> None:
    first, second = _pay("Pay now").split("Pay now")
    _on_disk(tmp_path, "p.sh", first)
    added: str = _word("Pay now" + second)
    assert "financial" in _classified(f"printf '%s' {added} >> p.sh; sh p.sh", tmp_path).flags
    assert "financial" not in _classified(f"printf '%s' {added} >> q.sh; sh q.sh", tmp_path).flags
