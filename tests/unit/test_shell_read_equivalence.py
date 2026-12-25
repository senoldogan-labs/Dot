"""Item 3381: a frozen reference for the shell reader; no fixture command runs.

Load this module as a pytest plugin when running policy tests to compare the actual
commands those tests read, including generated lines, without timing the reference.
"""

import ast
import shlex
from pathlib import Path

import pytest

from dotagent.policy import shell


def _old_read(command: str) -> shell._Reading:
    command = command.replace(shell._LITERAL_DOLLAR, "$")
    out: list[str] = []
    substituted: list[str] = []
    # Item 4109: a process substitution read from stands as a word of its own, with what it runs.
    process: list[tuple[str, str]] = []
    documents: list[tuple[str, bool]] = []
    hidden: list[str] = []
    pending: list[tuple[str, bool, bool]] = []
    quote: str | None = None
    arithmetic_until: int = -1
    unclosed: bool = False
    # Item 4073: whether a word is being written, which an escaped blank's text does not say.
    attached: bool = False
    index: int = 0
    while index < len(command):
        char: str = command[index]
        if quote == "'":
            following: str = command[index + 1 : index + 2]
            literal: bool = char == "$" and (following in ("{", "(") or following.isalpha() or following == "_")
            shown: str = shell._LITERAL_DOLLAR if literal else char
            out.append(shown if literal or char == "'" else char.translate(shell._HIDE_OPERATORS))
            quote = None if char == "'" else quote
            attached = True
            index += 1
        elif command.startswith("\\\n", index):
            index += 2
        elif char == "\\":
            escaped: str = command[index + 1 : index + 2]
            following: str = command[index + 2 : index + 3]
            if escaped == "$" and (following in ("{", "(") or following.isalpha() or following == "_"):
                shell._end_variable(out)
                out.append(shell._LITERAL_DOLLAR)
            elif quote == '"' and escaped in ("$", "`"):
                shell._end_variable(out)
                out.append(shell._LITERAL_DOLLAR if escaped == "$" else escaped.translate(shell._HIDE_OPERATORS))
            elif quote == '"':
                out.append("\\" + escaped.translate(shell._HIDE_OPERATORS))
            elif escaped != "" and escaped in shell._OPERATOR_CHARS:
                out.append(escaped.translate(shell._HIDE_OPERATORS))
            else:
                shell._end_variable(out)
                out.append(command[index : index + 2])
            attached = True
            index += 2
        elif (
            command.startswith("$(", index)
            or (quote is None and command.startswith(("<(", ">("), index))
            or (quote is None and not attached and command.startswith("=(", index))
        ):
            end: int = shell._closing_paren(command, index + 2)
            body: str = command[index + 2 : end]
            if char == "$" and body.startswith("(") and body.endswith(")"):
                substituted.extend(shell._substitutions(body))
                out.append("0")
            else:
                substituted.append(body)
                stand_in: str = shell._SUBSTITUTED
                if char in "<=":
                    stand_in = f"{shell._SUBSTITUTED}process{len(process)}"
                    process.append((stand_in, body))
                elif char == "$" and shell._MKTEMP.fullmatch(body):
                    stand_in = shell._TEMP_STAND_IN
                out.append(stand_in)
            unclosed = unclosed or end == len(command)
            attached = True
            index = end + 1
        elif char == "`":
            end = shell._closing_backtick(command, index + 1)
            body = command[index + 1 : end]
            substituted.append(body)
            out.append(shell._TEMP_STAND_IN if shell._MKTEMP.fullmatch(body) else shell._SUBSTITUTED)
            unclosed = unclosed or end == len(command)
            attached = True
            index = end + 1
        elif quote == '"':
            if char == '"':
                shell._end_variable(out)
            out.append(char if char == '"' else char.translate(shell._HIDE_OPERATORS))
            quote = None if char == '"' else quote
            attached = True
            index += 1
        elif command.startswith("$'", index):
            end = index + 2
            while end < len(command) and command[end] != "'":
                end += 2 if command[end] == "\\" else 1
            decoded: str = shell._ANSI_C.sub(shell._ansi_escape, command[index + 2 : end])
            out.append(
                shlex.quote(shell.re.sub(r"\$(?=[{(\w])", shell._LITERAL_DOLLAR, decoded)).translate(
                    shell._HIDE_OPERATORS
                )
            )
            attached = True
            index = end + 1
        elif char in ("'", '"'):
            shell._end_variable(out)
            out.append(char)
            quote = char
            attached = True
            index += 1
        elif index < arithmetic_until:
            out.append(char.translate(shell._HIDE_OPERATORS))
            attached = True
            index += 1
        elif char == "#" and not attached:
            newline: int = command.find("\n", index)
            attached = False
            index = len(command) if newline == -1 else newline
        elif command.startswith("((", index) and not attached:
            arithmetic_until = shell._closing_paren(command, index + 1)
            out.append("((")
            attached = False
            index += 2
        elif char == "(" and attached and shell._ARRAY_ASSIGNMENT.fullmatch(shell._last_word(out)):
            end = shell._closing_paren(command, index + 1)
            values: shell._Reading = _old_read(command[index + 1 : end])
            substituted.extend(values.substituted)
            hidden.extend(values.hidden)
            # An array may be several words, and says so (item 3833).
            out.append(shell._SEVERAL)
            unclosed = unclosed or values.unclosed or end == len(command)
            attached = True
            index = end + 1
        elif (
            char == "("
            and attached
            and out[-1][-1:] not in "$="
            and (close := command.find(")", index + 1)) != -1
            and shell._CODE_QUALIFIER.match(command, index, close + 1)
        ):
            end = shell._closing_paren(command, index + 1)
            hidden.append(command[index + 1 : end])
            attached = True
            index = end + 1
        elif command.startswith("<<<", index):
            out.append("<<<")
            attached = False
            index += 3
        elif (operator := shell._heredoc(command, index)) is not None:
            end, delimiter, strip, expands = operator
            pending.append((delimiter, strip, expands))
            out.append(f" << __dot_document_{len(documents) + len(pending) - 1} ")
            attached = False
            index = end
        elif char == "\n":
            out.append(" ; ")
            attached = False
            index += 1
            for delimiter, strip, expands in pending:
                lines, index = shell._document(command, index, delimiter, strip)
                body: str = "\n".join(lines)
                # Item 4182: the body as written, with whether it expands beside it.
                documents.append((body, expands))
                substituted.extend(shell._substitutions(body) if expands else [])
            pending = []
        elif quote is None and not attached and (digits := shell._FD_DIGITS.match(command, index)) is not None:
            out.append(digits.group(0) + shell._FD_MARK)
            attached = False
            index = digits.end()
        else:
            out.append(char)
            attached = quote is not None or index < arithmetic_until or char not in shell._WORD_BREAKS
            index += 1
    documents.extend(("", expands) for _delimiter, _strip, expands in pending)
    return shell._Reading(
        "".join(_two_of_a_run(out)),
        tuple(substituted),
        tuple(documents),
        tuple(hidden),
        unclosed,
        process=tuple(process),
    )


def _two_of_a_run(pieces: list[str]) -> list[str]:
    """``pieces`` without the third and later substitution of a run in one word (item 4073)."""
    kept: list[str] = []
    standins: int = 0
    for piece in pieces:
        if piece == shell._SUBSTITUTED:
            standins += 1
        elif piece not in ("", "'", '"'):
            standins = 0
        if piece != shell._SUBSTITUTED or standins <= 2:
            kept.append(piece)
    return kept


@pytest.fixture(autouse=True)
def compare_shell_readers(monkeypatch):
    commands: set[str] = set()
    read = shell._read

    def capture(command):
        commands.add(command)
        return read(command)

    with monkeypatch.context() as patch:
        patch.setattr(shell, "_read", capture)
        yield
    for command in sorted(commands):
        assert read(command) == _old_read(command), repr(command)


@pytest.mark.parametrize(
    "command",
    [
        "",
        "# note",
        "echo a\\\nb",
        """echo "$name"'x|y'""",
        r"echo a\|b",
        "echo $'a\\nb'",
        "echo $(printf hello)",
        "echo `printf hello`",
        "echo $(a)$(b)$(c) $(d)$(e)",
        'echo $(a)"$(b)"$(c)x$(d)`e`$(f)',
        "values=($(printf hello))",
        "cat <<A <<-'B'\n$(echo one)\nA\n\ttwo\n\tB",
        "cat <<A",
        "echo $(",
        "echo '",
        "echo $((1+2))",
        "(( 1 & 2 ))",
        "echo <<< word",
        "echo x(e:word:)",
    ],
)
def test_shell_read_edges(command):
    assert shell._read(command) == _old_read(command)


def test_shell_policy_literals_match():
    """Read each literal in the existing shell policy fixtures as inert text."""
    for path in sorted(Path(__file__).parent.glob("test_shell_*.py")):
        if path.name != Path(__file__).name:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    assert shell._read(node.value) == _old_read(node.value), (path.name, node.lineno)
