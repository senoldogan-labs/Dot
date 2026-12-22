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
    out: list[str] = []
    substituted: list[str] = []
    documents: list[str] = []
    hidden: list[str] = []
    pending: list[tuple[str, bool, bool]] = []
    quote: str | None = None
    arithmetic_until: int = -1
    unclosed: bool = False
    index: int = 0
    while index < len(command):
        char: str = command[index]
        attached: bool = bool(out) and out[-1][-1:] not in shell._WORD_BREAKS
        if quote == "'":
            out.append(char if char == "'" else char.translate(shell._HIDE_OPERATORS))
            quote = None if char == "'" else quote
            index += 1
        elif command.startswith("\\\n", index):
            index += 2
        elif char == "\\":
            escaped: str = command[index + 1 : index + 2]
            if quote == '"':
                out.append("\\" + escaped.translate(shell._HIDE_OPERATORS))
            elif escaped != "" and escaped in shell._OPERATOR_CHARS:
                out.append(escaped.translate(shell._HIDE_OPERATORS))
            else:
                shell._end_variable(out)
                out.append(command[index : index + 2])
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
                out.append(
                    shell._TEMP_STAND_IN if char == "$" and shell._MKTEMP.fullmatch(body) else shell._SUBSTITUTED
                )
            unclosed = unclosed or end == len(command)
            index = end + 1
        elif char == "`":
            end = shell._closing_backtick(command, index + 1)
            body = command[index + 1 : end]
            substituted.append(body)
            out.append(shell._TEMP_STAND_IN if shell._MKTEMP.fullmatch(body) else shell._SUBSTITUTED)
            unclosed = unclosed or end == len(command)
            index = end + 1
        elif quote == '"':
            if char == '"':
                shell._end_variable(out)
            out.append(char if char == '"' else char.translate(shell._HIDE_OPERATORS))
            quote = None if char == '"' else quote
            index += 1
        elif command.startswith("$'", index):
            end = index + 2
            while end < len(command) and command[end] != "'":
                end += 2 if command[end] == "\\" else 1
            out.append(
                shlex.quote(shell._ANSI_C.sub(shell._ansi_escape, command[index + 2 : end])).translate(
                    shell._HIDE_OPERATORS
                )
            )
            index = end + 1
        elif char in ("'", '"'):
            shell._end_variable(out)
            out.append(char)
            quote = char
            index += 1
        elif index < arithmetic_until:
            out.append(char.translate(shell._HIDE_OPERATORS))
            index += 1
        elif char == "#" and not attached:
            newline: int = command.find("\n", index)
            index = len(command) if newline == -1 else newline
        elif command.startswith("((", index) and not attached:
            arithmetic_until = shell._closing_paren(command, index + 1)
            out.append("((")
            index += 2
        elif char == "(" and attached and shell._ARRAY_ASSIGNMENT.fullmatch(shell._last_word(out)):
            end = shell._closing_paren(command, index + 1)
            values: shell._Reading = _old_read(command[index + 1 : end])
            substituted.extend(values.substituted)
            hidden.extend(values.hidden)
            # An array may be several words, and says so (item 3833).
            out.append(shell._SEVERAL)
            unclosed = unclosed or values.unclosed or end == len(command)
            index = end + 1
        elif char == "(" and attached and out[-1][-1:] not in "$=" and shell._CODE_QUALIFIER.match(command, index):
            end = shell._closing_paren(command, index + 1)
            hidden.append(command[index + 1 : end])
            index = end + 1
        elif command.startswith("<<<", index):
            out.append("<<<")
            index += 3
        elif (operator := shell._heredoc(command, index)) is not None:
            end, delimiter, strip, expands = operator
            pending.append((delimiter, strip, expands))
            out.append(f" << __dot_document_{len(documents) + len(pending) - 1} ")
            index = end
        elif char == "\n":
            out.append(" ; ")
            index += 1
            for delimiter, strip, expands in pending:
                lines, index = shell._document(command, index, delimiter, strip)
                documents.append("\n".join(lines))
                substituted.extend(shell._substitutions(documents[-1]) if expands else [])
            pending = []
        else:
            out.append(char)
            index += 1
    documents.extend("" for _ in pending)
    return shell._Reading("".join(out), tuple(substituted), tuple(documents), tuple(hidden), unclosed)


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
