"""Risk assessment for shell commands: a conservative guardrail against accidents, not a sandbox.

A line is read the way the shell reads it before anything runs (:func:`_read`): comments, quotes, here-documents and
the commands substituted into it, each of which is judged as a command of its own. Its simple commands are then judged
in order, each with what the line set up before it (:class:`ShellScope`): the directories a ``cd`` may have moved it
to, the values it gave its variables and the symbolic links it made. What only the running line knows is judged at its
worst: such a path counts as one outside the workspace, and such code (a command named by a substitution, ``eval`` of
one, a line that cannot be parsed) as a destructive step outside it, which every preset asks about. Neither what a
command does with the files it walks (a recursive copy of the home folder) nor the code of a script it runs is
followed."""

import fnmatch
import os
import posixpath
import re
import shlex
import tempfile
import unicodedata
from collections.abc import Callable, Iterator, Mapping, Sequence, Set
from dataclasses import dataclass, field, replace
from functools import partial
from itertools import takewhile
from pathlib import Path
from time import thread_time
from typing import Literal
from urllib.parse import unquote, urlsplit

from dotagent.core.errors import NulCharacterError, PolicyDenied
from dotagent.core.types import FrozenModel
from dotagent.policy.elements import label_asks_to_pay
from dotagent.policy.paths import (
    CHANGES_DOT,
    CHANGES_LAUNCH_JOB,
    CHANGES_SHELL_START,
    PathClass,
    classify_path,
    expand_path,
    glob_reaches_protected,
    holds_shell_start_files,
    in_launch_agents,
    is_shell_start_file,
    kernel_path,
    mentions_protected,
    within,
)
from dotagent.policy.script_press import (
    PressLanguage,
    filled_scripts,
    gives_a_javascript_address,
    presses_to_pay,
    puts_javascript_into_a_page,
)
from dotagent.policy.types import Flag, Risk

_RISK_ORDER: dict[Risk, int] = {"safe": 0, "low": 1, "medium": 2, "high": 3}

# Keys whose effect on a terminal's line the text tells, the same for readline, zle and the terminal's own line
# discipline: Enter, Ctrl-C, Ctrl-U and Delete; Tab completes a word, which the text cannot tell, but runs nothing.
_SUBMITS: str = "\n\r"
_DROPS_LINE: str = "\x03"
_KILLS_LINE: str = "\x15"
_ERASES_CHAR: str = "\x7f"
_COMPLETES: str = "\t"

_OPERATORS: frozenset[str] = frozenset(
    {";", "&&", "||", "|", "&", "|&", "&|", "(", ")", ";;", ";&", ";;&", ";|", "{", "}"}
)
_SHELL_OPERATOR: re.Pattern[str] = re.compile(
    r";;&|;;|;&|;\||&&|\|\||\|&|&>>\||&>>|&>\||&>|&\||>>&\||>>&|>>\||>>|>&\||>&|>\||<&|<<<|<<|<>|[;&|()<>]"
)
# zsh spells the redirects that write past noclobber with "!" as well as "|" (">!", ">>!", "&>!", ">&!", "&>>!",
# ">>&!"): a "!" right after an unquoted ">" or ">&" (not "<>") is that letter, which the reader turns into "|".
_CLOBBER_BANG: re.Pattern[str] = re.compile(r"(?:(?<=>)(?<!<>)|(?<=>&))!")
_OPERATOR_CHARS: str = ";&|()<>"
# A quoted or escaped operator character is a letter of its word: the reader writes it as one of these stand-ins, which
# the tokenizer takes for a letter, and the words get the character back (:func:`_commands`).
_LITERAL_OPERATORS: str = ""
_HIDE_OPERATORS: dict[int, int] = str.maketrans(_OPERATOR_CHARS, _LITERAL_OPERATORS)
_SHOW_OPERATORS: dict[int, int] = str.maketrans(_LITERAL_OPERATORS, _OPERATOR_CHARS)
_WORD_BREAKS: str = " \t\n;&|()<>"
# What stands before a reserved word where a command begins, and after ``case`` (its word follows) and ``esac``.
_COMMAND_START: tuple[str, ...] = ("", " ", "\t", "\n", ";", "&", "|", "(")
_CASE_ENDS: tuple[str, ...] = (" ", "\t", "\n")
_ESAC_ENDS: tuple[str, ...] = ("", " ", "\t", "\n", ";", "&", "|", ")")
# What a command begins after, blanks between: an operator or a newline, and the reserved words a command follows.
_OPENS_COMMAND: str = "\n;&|("
_BEFORE_COMMAND: frozenset[str] = frozenset({"if", "then", "else", "elif", "do", "while", "until", "!", "{", "time"})
# What ends an arm of a ``case``, so that a pattern follows (``;|`` is zsh's).
_ARM_ENDS: frozenset[str] = frozenset({";;", ";&", ";;&", ";|"})
# A word only the running line knows (what a substitution prints, what an unknown pipe passes on), and the temp path a
# plain ``mktemp`` prints, which a later ``rm -rf "$dir"`` may remove.
_SUBSTITUTED: str = "$__dot_substituted__"
# The same for an array's values, which may be several words: one name still, that starts as the other.
_SEVERAL: str = f"{_SUBSTITUTED}several"
_TEMP_STAND_IN: str = str(Path(tempfile.gettempdir()) / "dot-mktemp")
_MKTEMP: re.Pattern[str] = re.compile(r"\s*mktemp(?:\s+-[dqtu]+)*(?:\s+[\w.-]+)?\s*")
_DOCUMENT: re.Pattern[str] = re.compile(r"__dot_document_(\d+)")
_ANSI_C: re.Pattern[str] = re.compile(
    r"\\(x[0-9A-Fa-f]{1,2}|u[0-9A-Fa-f]{1,4}|U[0-9A-Fa-f]{1,8}|[0-7]{1,3}|c.|.)", re.DOTALL
)
_ANSI_ESCAPES: dict[str, str] = {
    "a": "\a",
    "b": "\b",
    "e": "\x1b",
    "E": "\x1b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "v": "\v",
    "\\": "\\",
    "'": "'",
    '"': '"',
    "?": "?",
}
# A zsh glob qualifier that runs code (``*(e:'cmd':)``, ``*(+fn)``), and expansions that run a variable's text as code
# (zsh's ``${(e)var}``, bash's ``${var@P}``).
_CODE_QUALIFIER: re.Pattern[str] = re.compile(r"\([^)]*?(?:e[^\w\s)]|\+)")
_EXPANDS_AS_CODE: re.Pattern[str] = re.compile(r"\$\{\([^)]*e[^)]*\)|@P\}")
_VARIABLE: re.Pattern[str] = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*)|([$!?#]))")
# Variables the shell sets as the line runs: numbers, or values the line does not show.
_NUMERIC_VARIABLES: frozenset[str] = frozenset({"RANDOM", "SECONDS", "LINENO", "EPOCHSECONDS", "PPID", "UID", "EUID"})
# Any expansion of a word, for one :func:`_expansions` cannot spell out (``${HOME%/}``, a substitution's stand-in).
_UNKNOWN_EXPANSION: re.Pattern[str] = re.compile(r"\$(?:\{[^}]*\}|[A-Za-z_][A-Za-z0-9_]*|[0-9$!?#@*-])")
_RUNTIME_VARIABLES: frozenset[str] = frozenset({"_", "OLDPWD", "REPLY"})
_BRACES: re.Pattern[str] = re.compile(
    r"\{([^{},]*(?:,[^{},]*)+|-?\d+\.\.-?\d+(?:\.\.-?0*[1-9]\d*)?|[^{},]\.\.[^{},])\}"
)
# A descriptor number right before a redirect (``3<<<``), which the reader marks so it is not taken for a word.
_FD_DIGITS: re.Pattern[str] = re.compile(r"[0-9]+(?=[<>])")
_FD_MARK: str = "\x01"
# A descriptor named by a variable (``<&$fd``, ``/dev/fd/${fd}``): the name ``exec {fd}<<<...`` opened it under, or
# the number a variable of that name was given.
_DESCRIPTOR_VARIABLE: re.Pattern[str] = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")
# What stands for a ``$`` zsh does not expand: escaped in double quotes, and any other quoted or escaped one before
# a name, ``{`` or ``(``, so a literal ``'${commands[cat]::==rm}'`` is not read as the assignment it names (item
# 4073) and a quoted ``'$e'`` is told from the ``$e`` the shell expands where it stands (item 4152). It is given
# back where a word is code, as the shell the word is handed to expands it.
_LITERAL_DOLLAR: str = "\ue007"
_NAME: re.Pattern[str] = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# An assignment: a variable's name, an element's subscript (``arr[0]=x``) or ``+=``, then the value; and the start of
# one that gives an array its values (``files=(*.txt)``).
_ENV_ASSIGNMENT: re.Pattern[str] = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(?:\[[^\]]*\])?\+?=(.*)", re.DOTALL)
_ARRAY_ASSIGNMENT: re.Pattern[str] = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=")
_GLOB_CHARS: str = "*?["
_MOST_VALUES: int = 64
# What stands for a part of a word that only the running line knows while its spellings are counted.
_OPAQUE: str = "\x00"
# How many parts of a word that only the running line knows :func:`_leads_toward_protected` reads (a leading one stands
# for the home folder, then the first that follows decides).
_MOST_UNKNOWN: int = 8
_MOST_PLACES: int = 16
_DEEPEST: int = 12
# How long one line may be read, in seconds of the reading thread's own processor time: waiting does not count, but a
# slower processor takes longer, so a line near the limit may be refused once and judged once (item 4251). A short
# line can nest its reading past any count of characters (an ``eval`` of a variable that evals twice, level on level),
# and past this the line is refused in every mode (:data:`TANGLED_LINE_REASON`), never judged high and unread, which
# yolo and free mode would run with a payment behind it. No ordinary line comes near it: the guard's ordinary commands
# took 3.4 ms at most and 1,500 lines made at random 15 ms at most, measured 2026-12-25; a line read within it is
# judged exactly as before.
_MOST_READ_S: float = 5.0
# Of which the texts it wrote into files it runs may take this much, beside the line's own (item 4281).
_MOST_WRITTEN_S: float = 1.0


def _number(text: str) -> int | None:
    """The number ``text`` spells, as a shell or a program reads one; None for anything else. ``isdigit`` alone
    takes what ``int`` refuses (``²``) and what no shell reads as a number (``٢``), and ``int`` refuses a number
    of more digits than a line can usefully hold, so a word of either kind is no number here (item 4212)."""
    if not (text.isascii() and text.isdigit()):
        return None
    spelled: str = text.lstrip("0")
    return 0 if not spelled else int(spelled) if len(spelled) <= 20 else None


# How many inputs one command is judged with where a line may give it one of several, and how much of a line is read in
# all, in times its length: every text handed to a shell counts, with a little for the judging of it (item 4073). Nested
# groups multiply both (``{ sh; sh; } <<<'{ sh; sh; } <<<...'``): past either, the line is asked about instead of read.
_MOST_INPUTS: int = 4
_READ_TIMES: int = 4
_READ_EACH: int = 20
_PAYS: str = "presses a control that pays"
# Where a label may begin and end in a part that was not read (:func:`_unread_payment`): at a double quotation mark, or
# at a single one, each by itself, as an apostrophe stands in a label too. A longer text is no control's label.
_LABEL_ENDS: tuple[re.Pattern[str], ...] = (re.compile(r'["“”\n]'), re.compile(r"['\n]"))
_LABEL_CHARS: int = 200
_QUIET_TARGETS: frozenset[str] = frozenset({"/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty"})
# The reason of a part that only carries the files it changes (:func:`_changing`).
_CHANGES: str = "changes files"
# Writers that change no file's content: a folder made, a file touched, a mode or an owner changed.
_MODE_WRITERS: frozenset[str] = frozenset({"touch", "mkdir", "chmod", "chown", "chgrp"})

# Reserved words in front of a command, and the heads of compound commands that run nothing themselves.
_KEYWORDS: frozenset[str] = frozenset(
    {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "esac", "!", "time", "coproc", "always"}
)
_HEADERS: frozenset[str] = frozenset({"for", "select", "case", "foreach"})
_MORE_HEADS: frozenset[str] = frozenset({"function", "repeat"})
_DECLARERS: frozenset[str] = frozenset({"export", "local", "declare", "typeset", "readonly", "integer", "float"})
# The builtins that evaluate a word of the form ``a[...]`` they are given, measured over zsh's builtins (item
# 4073): a substitution inside the brackets of a quoted word runs when one of these takes the word, as in an
# assignment's value, in the places :func:`_evaluating_words` names; ``echo`` and other programs take it as text.
_EVALUATING_BUILTINS: frozenset[str] = frozenset(
    (
        "break", "continue", "declare", "export", "getln", "let", "local", "printf", "private", "read", "return",
        "set", "shift", "strftime", "syserror", "sysread", "sysseek", "syswrite", "test", "[", "[[", "typeset",
        "unset", "vared", "zformat", "zparseopts", "zregexparse", "zstyle", "integer", "float", "readonly",
    )
)  # fmt: skip
# zsh's own builtins and precommand modifiers: a bare one runs as itself whatever the line put in the
# name-to-program table or on ``PATH``, so neither changes its verdict (item 4073). A module builtin that is not
# loaded by default (``stat``, ``strftime``) is not one: its name is an outside program's until the line loads it.
_BUILTINS: frozenset[str] = frozenset(
    (
        ":", ".", "[", "[[", "alias", "autoload", "bg", "bindkey", "break", "builtin", "bye", "cd", "chdir", "command",
        "continue", "declare", "dirs", "disable", "disown", "echo", "echotc", "echoti", "emulate", "enable", "eval",
        "exec", "exit", "export", "false", "fc", "fg", "float", "functions", "getln", "getopts", "hash", "history",
        "integer", "jobs", "kill", "let", "limit", "local", "log", "logout", "noglob", "nocorrect", "popd", "print",
        "printf", "private", "pushd", "pwd", "r", "read", "readonly", "rehash", "repeat", "return", "sched", "set",
        "setopt", "shift", "source", "suspend", "test", "times", "trap", "true", "ttyctl", "type", "typeset",
        "ulimit", "umask", "unalias", "unfunction", "unhash", "unlimit", "unset", "unsetopt", "vared", "wait",
        "whence", "where", "which", "zcompile", "zformat", "zle", "zmodload", "zparseopts", "zregexparse", "zstyle",
    )
)  # fmt: skip
# The commands whose name holds a glob character and is not a pattern.
_TEST_COMMANDS: frozenset[str] = frozenset({"[", "[["})
# Variables whose value a program runs as a command line (git's ssh, pager and editor, ``less``'s preprocessor), and
# ones that make a program load code from where they point or take settings that run commands.
_COMMAND_VARIABLES: frozenset[str] = frozenset(
    {
        "GIT_SSH_COMMAND",
        "GIT_SSH",
        "GIT_PAGER",
        "PAGER",
        "MANPAGER",
        "GIT_EDITOR",
        "GIT_SEQUENCE_EDITOR",
        "EDITOR",
        "VISUAL",
        "FCEDIT",
        "GIT_EXTERNAL_DIFF",
        "GIT_ASKPASS",
        "SSH_ASKPASS",
        "SUDO_ASKPASS",
        "LESSOPEN",
        "LESSCLOSE",
        "LESSEDIT",
        "PROMPT_COMMAND",
        "BROWSER",
        "RSYNC_RSH",
        "RSYNC_CONNECT_PROG",
        "GIT_PROXY_COMMAND",
    }
)
# Variables that make a program load code from where they point, or take settings that run commands (git's
# config from the environment, ``GIT_CONFIG_KEY_<n>``/``GIT_CONFIG_VALUE_<n>`` included): not read (item 4109).
_LOADING_VARIABLES: frozenset[str] = frozenset(
    {
        "BASH_ENV",
        "ENV",
        "ZDOTDIR",
        "PYTHONSTARTUP",
        "DYLD_INSERT_LIBRARIES",
        "LD_PRELOAD",
        "GIT_CONFIG",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_SYSTEM",
        "GIT_EXEC_PATH",
    }
)
_LOADING_PREFIXES: tuple[str, ...] = ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")
# Variables whose value is options for an interpreter (item 4109). An interpreter takes one option in many spellings
# (Node's quotes inside a word, Ruby's switches in one word), so the everyday options that load nothing are listed, and
# a word that is neither one of them nor one plain load is asked about. Node reads ``_`` as ``-`` in an option's name,
# Perl and Ruby their switches with or without the dash.
_LOADS_NOTHING: dict[str, re.Pattern[str]] = {
    "NODE_OPTIONS": re.compile(
        r"--(?:max-old-space-size(?:-percentage)?|max-semi-space-size|max-http-header-size|stack-trace-limit)=\d+"
        r"|--(?:no-)?(?:warnings|deprecation|addons|experimental-(?:fetch|strip-types|require-module|websocket))"
        r"|--(?:trace|throw|pending)-deprecation|--trace-(?:warnings|uncaught|exit)|--(?:cpu|heap)-prof"
        r"|--experimental-(?:vm-modules|modules|json-modules|wasm-modules|import-meta-resolve|transform-types|sqlite)"
        r"|--(?:unhandled-rejections|dns-result-order|disable-warning|conditions|experimental-specifier-resolution"
        r"|experimental-default-type)=[\w-]+"
        r"|--(?:enable-source-maps|openssl-legacy-provider|use-(?:system|bundled|openssl)-ca|preserve-symlinks"
        r"|preserve-symlinks-main|(?:no-)?network-family-autoselection|expose-gc)"
        r"|--inspect(?:-brk)?(?:=(?:(?:localhost|127\.0\.0\.1):)?\d+)?"
    ),
    "PERL5OPT": re.compile(r"-?(?:[TtUWw]|C\w*)"),
    "RUBYOPT": re.compile(
        r"-?(?:[UWdvw]|W(?:\d|:[\w-]+)|K[A-Za-z]|E[\w:-]+)|--(?:[yz]?jit|(?:internal-|external-)?encoding=[\w:-]+)"
        r"|--(?:enable|disable)[=-][\w,-]+"
    ),
}
# One plain load: a bare module, or the file or folder it names, glued to the option or (Node and Ruby) the next word.
_PLAIN_LOAD: dict[str, re.Pattern[str]] = {
    "NODE_OPTIONS": re.compile(r"(?:-r$|--(?:require|import|loader|experimental-loader)(?:=|$))(?P<file>.*)"),
    "PERL5OPT": re.compile(r"-?(?:[Mm]lib=|I)(?P<folder>.+)|-?(?:[Mm]-?|dt?:-?)(?P<file>\w+(?:::\w+)*)"),
    "RUBYOPT": re.compile(r"-?(?:I(?P<folder>.*)|r(?P<file>.*))"),
}
_PLAIN_PLACE: re.Pattern[str] = re.compile(r"[\w@.+/-]+")
_FILE_ADDRESS: re.Pattern[str] = re.compile(r"^file:///")
# The programs a command variable or a run-another-program option may name that run nothing of their own (a
# pager, an editor, the transport used anyway): named plainly they keep their verdict (item 4109).
_HARMLESS_HANDED: frozenset[str] = (
    frozenset({"cat", "less", "more", "most", "bat", "delta", "difft", "true", "false", ":", "echo", "ssh", "lesspipe"})
    | frozenset({"lesspipe.sh", "vim", "nvim", "vi", "nano", "emacs", "emacsclient", "code", "subl", "mate", "open"})
    | frozenset({"firefox", "google-chrome", "safari", "w3m", "lynx"})
)

_WRAPPERS: frozenset[str] = frozenset(
    {
        "env",
        "command",
        "exec",
        "nohup",
        "nice",
        "ionice",
        "caffeinate",
        "timeout",
        "time",
        "stdbuf",
        "builtin",
        "arch",
        "noglob",
        "nocorrect",
        "watch",
        "xcrun",
        "script",
        "unbuffer",
        "taskpolicy",
        "gtimeout",
        "gnice",
        "gstdbuf",
    }
)
# What a wrapper is past its options: the command it runs, after its duration (``timeout 5 rm``) or the file it logs to
# (``script -q log rm``).
_WRAPPER_SKIPS: dict[str, int] = {"timeout": 1, "gtimeout": 1, "script": 1}
# The precommand modifiers that run a builtin of the shell itself, so ``builtin cd ~`` moves the line as ``cd ~`` does.
# zsh's ``-`` is one too: ``- rm x`` runs ``rm`` with a ``-`` in front of the name it is given (K1-04).
_BUILTIN_MODIFIERS: frozenset[str] = frozenset({"builtin", "command", "noglob", "nocorrect", "-"})
# Tools that run the command their operands name, after a word of their own (``uv run pytest``, ``bundle exec rake``)
# or at once (``npx``, ``bunx``). Their options that take a value are many and not all known here, so an operand right
# after an option may begin the command (:func:`_runner_starts`), and each such reading is judged.
_RUNNERS: dict[str, frozenset[str]] = {
    "uv": frozenset({"run"}),
    "poetry": frozenset({"run"}),
    "pipenv": frozenset({"run"}),
    "pdm": frozenset({"run"}),
    "hatch": frozenset({"run"}),
    "rye": frozenset({"run"}),
    "conda": frozenset({"run"}),
    "bundle": frozenset({"exec"}),
    "rbenv": frozenset({"exec"}),
    "pyenv": frozenset({"exec"}),
    "asdf": frozenset({"exec"}),
    "mise": frozenset({"exec", "x"}),
    "direnv": frozenset({"exec"}),
    "npm": frozenset({"exec"}),
    "pnpm": frozenset({"exec", "dlx"}),
    "yarn": frozenset({"exec", "dlx"}),
    "npx": frozenset(),
    "bunx": frozenset(),
    "uvx": frozenset(),
}
# Runners whose own operands come before the command: direnv's folder (``direnv exec DIR cmd``), and mise's tools
# (``mise x node@20 -- node``), as many as are given, which None stands for: each may be the command too.
_RUNNER_OPERANDS: dict[str, int | None] = {"direnv": 1, "mise": None}
# Options of these runners that take no value, so the word after one is the command.
_RUNNER_SWITCHES: frozenset[str] = frozenset(
    {"-y", "--yes", "--no", "-q", "--quiet", "--frozen", "--locked", "--no-sync", "--isolated", "--offline"}
)
_PRIVILEGE_WRAPPERS: frozenset[str] = frozenset({"sudo", "doas", "su", "pkexec"})
# The options of a wrapper that take a value, so that the value is not taken for the command it runs.
_WRAPPER_VALUES: dict[str, frozenset[str]] = {
    "env": frozenset({"-u", "-C", "-S", "-P", "-a", "--unset", "--chdir", "--split-string", "--argv0"}),
    "timeout": frozenset({"-s", "-k", "--signal", "--kill-after"}),
    "time": frozenset({"-o"}),
    "nice": frozenset({"-n", "--adjustment"}),
    "ionice": frozenset({"-c", "-n", "-p", "--class", "--classdata", "--pid"}),
    "stdbuf": frozenset({"-i", "-o", "-e", "--input", "--output", "--error"}),
    "caffeinate": frozenset({"-t", "-w"}),
    "exec": frozenset({"-a"}),
    "xcrun": frozenset({"-sdk", "--sdk", "-toolchain", "--toolchain"}),
    "script": frozenset({"-t", "-T"}),
    "taskpolicy": frozenset({"-c", "-d", "-g", "-t", "-l", "-p"}),
    "gtimeout": frozenset({"-s", "-k", "--signal", "--kill-after"}),
    "gnice": frozenset({"-n", "--adjustment"}),
    "gstdbuf": frozenset({"-i", "-o", "-e", "--input", "--output", "--error"}),
    "arch": frozenset({"-arch", "-e", "-d"}),
    "watch": frozenset({"-n", "--interval"}),
    "sudo": frozenset(
        {
            "-u",
            "-g",
            "-h",
            "-p",
            "-U",
            "-C",
            "-D",
            "-r",
            "-t",
            "-T",
            "-R",
            "--user",
            "--group",
            "--host",
            "--prompt",
            "--other-user",
            "--close-from",
            "--chdir",
            "--role",
            "--type",
            "--command-timeout",
            "--chroot",
        }
    ),
    "doas": frozenset({"-u", "-C"}),
    "su": frozenset({"-c", "-s", "-g", "-G", "--command", "--shell", "--group", "--supp-group"}),
    "pkexec": frozenset({"--user"}),
}
# The C shells, which ship with macOS: their lines are not the Bourne shells' lines the guard reads (K1-04).
_C_SHELLS: frozenset[str] = frozenset({"csh", "tcsh"})
_SHELLS: frozenset[str] = frozenset({"bash", "sh", "zsh", "dash", "ksh", "fish", *_C_SHELLS})
# A shell's own input, named as the file it reads commands from (``source /dev/stdin``, ``sh /dev/fd/3`` with the
# text on descriptor 3): any descriptor, as the line may give the text on another one (item 4073).
_STDIN_FILE: re.Pattern[str] = re.compile(r"/dev/(?:stdin|fd/\d+)")
_SHELL_VALUES: frozenset[str] = frozenset({"-o", "+o", "-O", "+O", "--rcfile", "--init-file"})
_INTERPRETERS: frozenset[str] = frozenset(
    {"python", "python3", "node", "ruby", "perl", "php", "swift", "deno", "bun", "lua", "rscript", "julia"}
)
# The programs a version in their name does not hide (:func:`_unversioned`).
_VERSIONED: frozenset[str] = _SHELLS | _INTERPRETERS
_INLINE_CODE: frozenset[str] = frozenset({"-c", "-e", "-E", "--eval", "-p"})
# node's long spellings of its inline code, as the word before the code or with "=code" attached.
_LONG_INLINE_CODE: tuple[str, ...] = ("--eval", "--print")
# Code that reaches the network: a URL, or the client libraries and calls of the interpreters above.
_NETWORK_CODE: re.Pattern[str] = re.compile(
    r"\w+://|urllib|\brequests\b|http\.client|httpx|aiohttp|\bsocket\b|\bfetch\s*\(|XMLHttpRequest|axios|"
    r"\bnet/http\b|Net::HTTP|LWP::|HTTP::Tiny|open-uri|URLSession|curl_exec|file_get_contents|fsockopen|"
    r"smtplib|ftplib|imaplib|paramiko|Net::SMTP|Net::FTP",
    re.IGNORECASE,
)
# Code that runs a command of the network (os.system("scp ..."), `ssh ...`, system("curl ...")).
_NETWORK_COMMAND_CODE: re.Pattern[str] = re.compile(
    r"\b(?:curl|wget|scp|sftp|rsync|ssh|ncat|socat|telnet)\b|\bnc\s+-?[\w.]", re.IGNORECASE
)
_NETWORK_FETCHERS: frozenset[str] = frozenset({"curl", "wget", "http", "https", "xh", "aria2c"})
_REMOTE_COPY: frozenset[str] = frozenset({"scp", "sftp", "rsync", "nc", "ncat", "socat", "telnet", "ftp", "ssh"})
# A path of another machine as scp and rsync take one: ``host:path``, ``user@host:path``, ``host::module``, ``rsync://``.
_REMOTE_PATH: re.Pattern[str] = re.compile(r"[^/]*:")
# The command lines that publish a package to a registry anyone reads, or push an image (item 725): a public post,
# asked in every preset. Each tool with the verbs that publish, found where the tool's verb stands (its first word, or
# its first after the values of the options before it, :func:`_verbs_at`), and the shortest of its own abbreviations
# of them it takes (``npm pub``, ``gem pu``): a word from there up to the whole verb is that verb.
_PUBLISHES: dict[str, tuple[tuple[tuple[str, int], ...], ...]] = {
    "npm": ((("publish", 3),),),
    "pnpm": ((("publish", 7),),),
    "yarn": ((("publish", 7),), (("npm", 3), ("publish", 7))),
    "bun": ((("publish", 7),),),
    "cargo": ((("publish", 7),),),
    "twine": ((("upload", 6),),),
    "uv": ((("publish", 7),),),
    "poetry": ((("publish", 7),),),
    "flit": ((("publish", 7),),),
    "hatch": ((("publish", 7),),),
    "gem": ((("push", 2),),),
    "docker": (
        (("push", 4),),
        (("image", 5), ("push", 4)),
        (("manifest", 8), ("push", 4)),
        (("compose", 7), ("push", 4)),
    ),
    "podman": ((("push", 4),), (("image", 5), ("push", 4)), (("manifest", 8), ("push", 4))),
    "buildah": ((("push", 4),),),
}
# The verbs of an image build, whose options may push the image it builds (``docker buildx build --push``).
_BUILDS: tuple[tuple[str, ...], ...] = (
    ("build",),
    ("buildx", "build"),
    ("image", "build"),
    ("compose", "build"),
    ("bud",),
)
# An output of a build that pushes (the value of ``-o`` or ``--output``).
_PUSHING_OUTPUT: re.Pattern[str] = re.compile(r"type=registry|push=true", re.IGNORECASE)
# The tools that send files out (item 725): an upload, asked once a run read outside content, as ``git push`` and
# ``scp`` are. Each is one whatever it is told but the verbs that only read or fetch (a verb of its not known is one
# that sends: a spelling the guard does not know asks), and a copy is one in either direction, as the guard does not
# tell which side is remote. A link to a file anyone can open (``rclone link``, ``gsutil signurl``) is no read: it
# sends. The cloud command lines send by their storage services (:data:`_STORAGE_SERVICES`).
_UPLOAD_READS: dict[str, frozenset[str]] = {
    "gsutil": frozenset({"ls", "du", "cat", "stat", "hash", "version", "help", "config", "ls-l"}),
    "rclone": frozenset(
        {
            "ls",
            "lsd",
            "lsl",
            "lsf",
            "lsjson",
            "cat",
            "size",
            "about",
            "config",
            "listremotes",
            "version",
            "help",
            "check",
            "cryptcheck",
            "md5sum",
            "sha1sum",
            "hashsum",
            "tree",
            "ncdu",
            "obscure",
            "authorize",
            "genautocomplete",
            "completion",
            "test",
            "selfupdate",
        }
    ),
    "hg": frozenset(
        {
            "status",
            "st",
            "log",
            "diff",
            "pull",
            "update",
            "up",
            "clone",
            "incoming",
            "in",
            "summary",
            "sum",
            "id",
            "identify",
            "heads",
            "branches",
            "branch",
            "tags",
            "paths",
            "help",
            "version",
            "annotate",
            "blame",
            "cat",
            "files",
            "show",
            "config",
            "root",
            "add",
            "commit",
            "ci",
            "init",
            "merge",
            "revert",
            "forget",
            "remove",
            "rm",
            "rename",
            "mv",
            "copy",
            "cp",
            "bookmarks",
            "bookmark",
            "graft",
            "rebase",
            "shelve",
            "unshelve",
            "resolve",
            "phase",
            "tag",
            "grep",
            "locate",
            "manifest",
            "archive",
            "export",
            "import",
            "verify",
            "recover",
        }
    ),
    "croc": frozenset({"--version", "help"}),
    "wormhole": frozenset({"receive", "rx", "recv", "recieve", "help"}),
}
_UPLOAD_ANY: frozenset[str] = frozenset({"lftp", "smbclient", "tftp"})
# The options of the upload tools that take a value, as their own lists say (the rest are read as either).
_UPLOAD_VALUES: dict[str, frozenset[str]] = {
    "aws": frozenset(
        {
            "--profile",
            "--region",
            "--endpoint-url",
            "--output",
            "--query",
            "--color",
            "--ca-bundle",
            "--cli-read-timeout",
            "--cli-connect-timeout",
            "--cli-binary-format",
        }
    ),
    "gcloud": frozenset(
        {"--project", "--account", "--configuration", "--format", "--verbosity", "--impersonate-service-account"}
    ),
    "gsutil": frozenset({"-o", "-h", "-u"}),
    "rclone": frozenset(
        {
            "--config",
            "--transfers",
            "--checkers",
            "--log-file",
            "--log-level",
            "--bwlimit",
            "--include",
            "--exclude",
            "--filter",
            "--max-age",
            "--min-age",
            "--max-size",
            "--min-size",
            "--retries",
            "--timeout",
        }
    ),
}
# The storage services of the cloud command lines: every command of theirs is an upload (item 725, the owner's choice
# after the review of the sixth push). Their verbs come under groups (``gcloud storage objects update``, ``az storage
# blob generate-sas``) and a list of those that only read let through each verb a group hid, round after round: a run
# that read outside content asks before any of them, ``aws s3 ls`` too.
_STORAGE_SERVICES: dict[str, frozenset[str]] = {
    "aws": frozenset({"s3", "s3api", "s3control"}),
    "gcloud": frozenset({"storage"}),
    "az": frozenset({"storage"}),
}
# Subversion: what commits by itself, and the verbs that change a repository's URL directly when given one.
_SVN_COMMITS: frozenset[str] = frozenset({"commit", "ci", "import"})
_SVN_URL_CHANGES: frozenset[str] = frozenset(
    {
        "copy",
        "cp",
        "move",
        "mv",
        "rename",
        "ren",
        "delete",
        "del",
        "remove",
        "rm",
        "mkdir",
        "propset",
        "pset",
        "ps",
        "propdel",
        "pdel",
        "pd",
        "propedit",
        "pedit",
        "pe",
        "lock",
        "unlock",
    }
)

_TUNNELS: frozenset[str] = frozenset({"ngrok", "cloudflared", "localtunnel", "lt", "bore", "serveo"})
# The mailers of the command line (item 429): sendmail and msmtp send what they are given; mail, mailx and mutt send
# when a word follows them (a recipient), and only open the mailbox otherwise.
_SENDERS: frozenset[str] = frozenset({"sendmail", "msmtp"})
_MAILERS: frozenset[str] = frozenset({"mail", "mailx", "mutt"})
# Command lines of code hosts: what they print (issues, reviews, comments) is written by other people.
_CODE_HOSTS: frozenset[str] = frozenset({"gh", "glab", "hub", "tea"})
# What a code host's command line does that only reads (``gh pr view``, ``gh run list``, ``gh repo clone``).
_CODE_HOST_READS: frozenset[str] = frozenset(
    {"view", "list", "ls", "status", "diff", "checks", "search", "browse", "clone", "download", "checkout", "watch"}
)
# Code-host subcommands that post publicly in the owner's name (items 2927, 2943 and 2961): carry ``public_post``
# alongside ``upload`` so voice runs and ask/auto modes guard them as public posts. ``pr merge`` is no post and is not
# here.
# Approval/review/merge messages passed with -m on glab and tea, their close commands (which take no message), and
# snippets stay out of scope: they keep the plain upload flag.
_CODE_HOST_POSTS: frozenset[tuple[str, str]] = frozenset(
    {
        ("pr", "comment"),
        ("pr", "create"),
        ("pr", "edit"),
        ("pr", "review"),
        ("issue", "comment"),
        ("issue", "create"),
        ("issue", "edit"),
        ("issue", "note"),
        ("mr", "create"),
        ("mr", "note"),
        ("pulls", "create"),
        ("pulls", "edit"),
        ("release", "create"),
        ("release", "edit"),
        ("gist", "create"),
        ("gist", "edit"),
        ("repo", "create"),
        ("discussion", "create"),
        ("discussion", "comment"),
        ("discussion", "edit"),
    }
)
_GLAB_POSTS: frozenset[tuple[str, str]] = frozenset(
    {("mr", "new"), ("mr", "comment"), ("issue", "new"), ("mr", "update"), ("issue", "update")}
)
_TEA_COMMANDS: dict[str, str] = {
    "c": "comments",
    "comment": "comments",
    "i": "issue",
    "issues": "issue",
    "pr": "pulls",
    "pull": "pulls",
    "r": "release",
    "releases": "release",
    "repos": "repo",
}
_TEA_VALUE_OPTIONS: frozenset[str] = frozenset({"-r", "--repo", "-l", "--login", "-R", "--remote", "-o", "--output"})
# Group options from tea's listing flags and the default comment action.
_TEA_GROUP_VALUE_OPTIONS: frozenset[str] = _TEA_VALUE_OPTIONS | frozenset(
    {
        "--limit",
        "--lm",
        "--page",
        "-p",
        "--fields",
        "-f",
        "--state",
        "--kind",
        "-K",
        "--keyword",
        "-k",
        "--labels",
        "-L",
        "--milestones",
        "-m",
        "--author",
        "-A",
        "--assignee",
        "-a",
        "--mentions",
        "-M",
        "--owner",
        "--org",
        "-O",
        "--from",
        "-F",
        "--until",
        "-u",
        "--type",
        "-T",
        "--description",
        "-d",
    }
)
# Code-host subcommands that publish text only when given a text-bearing option (``gh issue close --comment``,
# ``gh pr close -c``, ``gh repo edit --description``): without that option they stay ``upload`` alone.
_CODE_HOST_POST_OPTIONS: dict[tuple[str, str], tuple[str, str]] = {
    ("issue", "close"): ("-c", "--comment"),
    ("pr", "close"): ("-c", "--comment"),
    ("issue", "reopen"): ("-c", "--comment"),
    ("pr", "reopen"): ("-c", "--comment"),
    ("repo", "edit"): ("-d", "--description"),
}
# The HTTP methods with which ``gh api`` publishes text (DELETE removes text and publishes none); fields and ``--input``
# make ``gh api`` use POST unless a method is given.
_CODE_HOST_POST_METHODS: frozenset[str] = frozenset({"POST", "PUT", "PATCH"})
# The options of ``gh api`` that take a value: its endpoint is the first word after ``api`` that is neither an
# option nor one's value.
_API_VALUE_OPTIONS: frozenset[str] = frozenset(
    {
        "-X",
        "--method",
        "-f",
        "--raw-field",
        "-F",
        "--field",
        "-H",
        "--header",
        "--input",
        "-q",
        "--jq",
        "-t",
        "--template",
        "--cache",
        "-p",
        "--preview",
        "--hostname",
    }
)
# A pull request's merge through ``gh api``, which publishes no text, as ``gh pr merge`` does not.
_API_MERGE: re.Pattern[str] = re.compile(r"^/?repos/[^/]+/[^/]+/pulls/\d+/merge/?$")
# A GraphQL document that only reads: it starts as a query, a fragment or the query shorthand ``{`` and holds no
# mutation (GraphQL has no other way to write).
_GRAPHQL_READ_START: re.Pattern[str] = re.compile(r"\s*(?:query\b|fragment\b|\{)")
_GRAPHQL_MUTATION: re.Pattern[str] = re.compile(r"\bmutation\b")
_GIT_CLONE_VALUES: frozenset[str] = frozenset(
    {
        "-b",
        "--branch",
        "-o",
        "--origin",
        "-u",
        "--upload-pack",
        "-c",
        "--config",
        "-j",
        "--jobs",
        "--depth",
        "--reference",
        "--reference-if-able",
        "--separate-git-dir",
        "--template",
        "--shallow-since",
        "--shallow-exclude",
        "--filter",
        "--server-option",
        "--bundle-uri",
    }
)
_GIT_REMOTE_READS: frozenset[str] = frozenset({"clone", "fetch", "pull", "ls-remote", "submodule"})
_POWER: frozenset[str] = frozenset({"shutdown", "reboot", "halt", "poweroff", "logout"})
_PROCESS_KILLERS: frozenset[str] = frozenset({"kill", "killall", "pkill"})
# The killers that name their targets: what they end is every process of that name, not one the line chose.
_PROCESS_KILL_NAMES: frozenset[str] = frozenset({"killall", "pkill"})
_SYSTEM_TOOLS: frozenset[str] = frozenset(
    {
        "scutil",
        "networksetup",
        "pmset",
        "systemsetup",
        "spctl",
        "csrutil",
        "tccutil",
        "dscl",
        "sysadminctl",
        "nvram",
        "crontab",
        "at",
        "systemextensionsctl",
        "kextload",
        "kextunload",
        "mdutil",
        "profiles",
        "softwareupdate",
        "dseditgroup",
        "pwpolicy",
        "fdesetup",
    }
)
_DISK_DESTROYERS: frozenset[str] = frozenset({"mkfs", "newfs", "fdisk", "gpt", "format", "newfs_apfs", "newfs_hfs"})
_WRITERS: frozenset[str] = frozenset(
    {"mv", "cp", "ln", "install", "touch", "mkdir", "chmod", "chown", "chgrp", "tee", "truncate", "ditto", "rsync"}
)
# Writers that read every operand but the last one, which they write.
_COPIES: frozenset[str] = frozenset({"cp", "ln", "install", "ditto", "rsync", "scp"})
# Copies and moves that can be given the folder they write into by an option (GNU's -t and --target-directory).
_TARGET_FOLDER_COMMANDS: frozenset[str] = frozenset({"cp", "mv", "ln", "install"})
_TARGET_FOLDER_OPTION: str = "--target-directory"
# The redirects that empty the file they name before they write (``>|``, ``&>|`` and ``>&|`` write past zsh's noclobber,
# spelt with "!" too); ``>>`` and its kin append.
_REPLACING_REDIRECTS: frozenset[str] = frozenset({">", ">|", "&>", ">&", "&>|", ">&|"})
# Copies and moves that put a file in the place of one that is there, unless told to keep it.
_REPLACING_COPIES: frozenset[str] = frozenset({"cp", "mv", "install", "ditto"})
_REPLACED: str = "replaces a file that is there outside the workspace"
_TARS: frozenset[str] = frozenset({"tar", "bsdtar", "gtar"})
# unzip's switches that list, test or print an archive instead of unpacking it.
_UNZIP_READS: frozenset[str] = frozenset({"-l", "-t", "-v", "-p", "-z", "-Z"})
_SAFE_COMMANDS: frozenset[str] = frozenset(
    {
        "ls",
        "cat",
        "head",
        "tail",
        "wc",
        "sort",
        "uniq",
        "cut",
        "tr",
        "grep",
        "egrep",
        "fgrep",
        "rg",
        "fd",
        "pwd",
        "echo",
        "printf",
        "date",
        "which",
        "whereis",
        "type",
        "whoami",
        "id",
        "uname",
        "sw_vers",
        "hostname",
        "df",
        "du",
        "ps",
        "pgrep",
        "stat",
        "file",
        "diff",
        "cmp",
        "less",
        "more",
        "basename",
        "dirname",
        "realpath",
        "readlink",
        "printenv",
        "true",
        "false",
        "test",
        "[",
        "[[",
        "sleep",
        "seq",
        "awk",
        "jq",
        "yq",
        "column",
        "nl",
        "tac",
        "rev",
        "md5",
        "shasum",
        "sha256sum",
        "lsof",
        "uptime",
        "vm_stat",
        "sysctl",
        "ioreg",
        "system_profiler",
        "mdfind",
        "mdls",
        "xxd",
        "hexdump",
        "strings",
        "od",
        "base64",
        "tree",
        "cd",
        "pushd",
        "popd",
        "chdir",
        "dirs",
        "read",
        "export",
        "local",
        "declare",
        "typeset",
        "readonly",
        "set",
        "unset",
        "alias",
        "wait",
        "open",
        "say",
        "afplay",
    }
)
# What a pipe carries, as far as the line shows it: the paths a listing names, the text a printer prints, and the line
# filters that pass either on.
_LISTERS: frozenset[str] = frozenset({"find", "fd", "ls", "git"})
_PRINTERS: frozenset[str] = frozenset({"echo", "printf"})
# The commands after which a name still opens the file it did, with what the line wrote there (item 4281).
_LEAVE_NAMES: frozenset[str] = _PRINTERS | {"chmod", "cat", "tee", "true", ":", "ls"}
_SEARCHERS: frozenset[str] = frozenset({"grep", "egrep", "fgrep", "rg"})
_FILTERS: frozenset[str] = frozenset({"sort", "uniq", "head", "tail", "grep", "egrep", "fgrep", "rg"})
# The filters a literal text may reach a script through: what they were given is kept and judged beside what they
# wrote, which nobody can tell (item 3986).
_TEXT_FILTERS: frozenset[str] = frozenset({"cat", "tee", "tr", "sed"})
# The commands that print a count or a digest of what they read, so that a listing piped into one is no list of names.
_COUNTERS: frozenset[str] = frozenset({"wc", "md5", "md5sum", "shasum", "sha1sum", "sha256sum", "cksum"})
# The GNU tools Homebrew installs under a name of their own, read as the tools they are (items 531, 4109): a
# writer under its g-name writes what the tool writes (``gsed -i``, ``gtee``), a reader reads.
_GNU_NAMES: dict[str, str] = {
    f"g{name}": name
    for name in (
        "grep",
        "egrep",
        "fgrep",
        "find",
        "cp",
        "diff",
        "xargs",
        "sed",
        "tee",
        "mv",
        "ln",
        "install",
        "mkdir",
        "touch",
        "chmod",
        "chown",
        "chgrp",
        "truncate",
        "sort",
        "uniq",
        "cat",
        "head",
        "tail",
        "tr",
        "cut",
        "wc",
        "dd",
        "split",
        "rm",
        "rmdir",
        "ls",
        "date",
        "du",
        "df",
        "stat",
        "readlink",
        "realpath",
        "basename",
        "dirname",
        "true",
        "false",
        "sleep",
        "seq",
        "tac",
        "rev",
        "nl",
        "md5sum",
        "sha256sum",
        "cksum",
        "env",
        "patch",
    )
}
_LIST_SWITCH: re.Pattern[str] = re.compile(r"-[A-Za-z]*l[A-Za-z]*|--files|--files-with-matches|--files-without-match")

_XARGS_VALUES: frozenset[str] = frozenset(
    {
        "-E",
        "-I",
        "-J",
        "-L",
        "-n",
        "-P",
        "-R",
        "-S",
        "-s",
        "-a",
        "-d",
        "--arg-file",
        "--delimiter",
        "--eof",
        "--max-lines",
        "--max-args",
        "--max-procs",
        "--max-chars",
        "--process-slot-var",
    }
)
_FIND_EXEC: frozenset[str] = frozenset({"-exec", "-execdir", "-ok", "-okdir"})
_FIND_WRITES: frozenset[str] = frozenset({"-fprint", "-fprint0", "-fls", "-fprintf"})
_FD_EXEC: frozenset[str] = frozenset({"-x", "--exec", "-X", "--exec-batch"})
_FD_PLACEHOLDER: re.Pattern[str] = re.compile(r"\{/?/?\.?\}")
# The options of ``ps`` that take a value: the letters after one in its word are that value.
_PS_VALUE_STARTS: re.Pattern[str] = re.compile("[OoGgptUu]")
# A plain variable, one of the shell's own numbers or an argument, or one numbered element of an array (``$pids[1]``,
# ``${pids[1]}``).
_PLAIN_VARIABLE: re.Pattern[str] = re.compile(
    r"\$(?:(?P<bare>[A-Za-z_][A-Za-z0-9_]*|[0-9$!?#])(?P<nth>\[-?[0-9]+\])?"
    r"|\{(?P<braced>[A-Za-z0-9_]+)(?P<braced_nth>\[-?[0-9]+\])?\})"
)
# Text that is itself wherever it stands in a word: no brace, glob, quote or space (``$PID,$PPID``, ``/dev/$TTY``).
_PLAIN_TEXT: re.Pattern[str] = re.compile(r"[A-Za-z0-9_./,:+%@=-]*")
# The arrays zsh and its modules fill, or keep tied to another variable (``path`` to ``PATH``), as zsh 5.9 lists them.
_ZSH_ARRAYS: frozenset[str] = frozenset(
    {
        "aliases",
        "argv",
        "builtins",
        "cdpath",
        "commands",
        "dirstack",
        "dis_aliases",
        "dis_builtins",
        "dis_functions",
        "dis_functions_source",
        "dis_galiases",
        "dis_patchars",
        "dis_reswords",
        "dis_saliases",
        "epochtime",
        "errnos",
        "fignore",
        "fpath",
        "funcfiletrace",
        "funcsourcetrace",
        "funcstack",
        "functions",
        "functions_source",
        "functrace",
        "galiases",
        "history",
        "historywords",
        "jobdirs",
        "jobstates",
        "jobtexts",
        "keymaps",
        "langinfo",
        "mailpath",
        "manpath",
        "mapfile",
        "match",
        "mbegin",
        "mend",
        "module_path",
        "modules",
        "nameddirs",
        "options",
        "parameters",
        "patchars",
        "path",
        "pipestatus",
        "psvar",
        "reply",
        "reswords",
        "saliases",
        "signals",
        "sysparams",
        "termcap",
        "terminfo",
        "userdirs",
        "usergroups",
        "watch",
        "widgets",
        "zsh_eval_context",
        "zsh_scheduled_events",
    }
)
# The builtins of zsh, its modules and bash that put an array into a variable they are given by name: with ``-a``,
# ``-A`` or ``+A`` (zstyle's ``-g`` too), and the two of bash that fill nothing else.
_ARRAY_FILLERS: frozenset[str] = frozenset(
    {"getln", "pcre_match", "read", "set", "stat", "vared", "zparseopts", "zselect", "zstat", "zstyle"}
)
_ARRAY_READERS: frozenset[str] = frozenset({"mapfile", "readarray"})
_ARRAY_FLAG: re.Pattern[str] = re.compile("[aAg]")
_AWKS: frozenset[str] = frozenset({"awk", "gawk", "nawk", "mawk"})
_AWK_VALUES: frozenset[str] = frozenset(
    {"-F", "-v", "-f", "-e", "-i", "-l", "--file", "--source", "--assign", "--field-separator", "--include", "--load"}
)
_AWK_MARK: str = "(\\d+)"
_AWK_SYSTEM: re.Pattern[str] = re.compile(r"\bsystem\s*\((?:\s*" + _AWK_MARK + r"\s*\))?")
_AWK_PIPE_OUT: re.Pattern[str] = re.compile(
    r"(?<!\|)\|&?(?!\|)(?!\s*getline)(?:\s*" + _AWK_MARK + r"(?=\s*(?:[;})\n]|$)))?"
)
_AWK_PIPE_IN: re.Pattern[str] = re.compile(r"(?:(?:^|(?<=[;{}(\n]))\s*" + _AWK_MARK + r")?\s*\|&?\s*getline")
_AWK_PRINT: re.Pattern[str] = re.compile(r"(?<![\w$" + _LITERAL_DOLLAR + r"])printf?\b")
_AWK_TARGET: re.Pattern[str] = re.compile(r"(?:" + _AWK_MARK + r"|\(\s*" + _AWK_MARK + r"\s*\))")
_AWK_REGEX_AFTER: str = "(,{};!~&|\n?:"
# sed's ``w``/``W`` (write) and ``r``/``R`` (read) commands and flags, with the file they name: one that starts a
# line or follows a command's end (``;``, ``{``, ``}``, ``!``), an address (``$``, a digit, a regex's ``/``) or a flag
# of ``s``. The address ``$`` stands marked in the word when the line quoted it (``sed '$w file'``, item 4152), so
# the mark counts as the address it is; the file it names keeps its own marks. Each match is tried from the left
# end of its run of flags alone (item 1945; K1-07 of the code review of 2026-11-19): tried from every digit, a
# 16,000-digit script took seconds on the event loop. Its matches are those of
# ``(?:^|[;{}!$/0-9])[gpiIemM0-9]*\s*([wWrR])\s+([^\n]+)``, which ``tests/unit/test_shell_guard_linear.py`` compares.
_SED_FILES: re.Pattern[str] = re.compile(
    r"(?:^[^\S\n]*|^[gpiIemM0-9]++\s*|[;{}!$/"
    + _LITERAL_DOLLAR
    + r"][gpiIemM0-9]*+\s*|(?<![gpiIemM0-9])[gpiIemM]*+[0-9][gpiIemM0-9]*+\s*)"
    r"([wWrR])\s+([^\n]+)",
    re.MULTILINE,
)
_UNIQ_VALUES: frozenset[str] = frozenset({"-f", "-s", "-w", "--skip-fields", "--skip-chars", "--check-chars"})
_XXD_VALUES: frozenset[str] = frozenset(
    {"-c", "-g", "-l", "-o", "-s", "-n", "-cols", "-groupsize", "-len", "-seek", "-offset", "-name"}
)
_OPEN_RUNS: tuple[str, ...] = (
    ".command",
    ".tool",
    ".sh",
    ".zsh",
    ".bash",
    ".csh",
    ".terminal",
    ".workflow",
    ".scpt",
    ".applescript",
    ".jar",
)
_OPEN_INSTALLS: tuple[str, ...] = (".pkg", ".mpkg")
# The schemes of the addresses ``open`` hands to what reaches the network (item 2193): the browser, the Finder's mount
# of a share, Screen Sharing, the terminal's ssh. An address is read by its scheme, with or without ``//`` after it
# (``https:host/`` opens in the browser too, item 2387).
_OPEN_NETWORK: frozenset[str] = frozenset(
    {"http", "https", "ftp", "ftps", "sftp", "smb", "afp", "nfs", "vnc", "ssh", "telnet"}
)
# Files that hold an address, which ``open`` opens as the address it holds (item 2387).
_OPEN_ADDRESS_FILES: tuple[str, ...] = (".webloc", ".inetloc")
# A word ``open`` reads as an address: a scheme, then a colon (RFC 3986), never a path, which begins otherwise.
_OPEN_SCHEME: re.Pattern[str] = re.compile(r"([a-z][a-z0-9+.\-]*):")
# The terminal apps ``open -a`` or ``open -b`` can hand a file to, which run it as a script (item 385); a name is
# matched inside the app's name or bundle id (``com.apple.Terminal``).
_TERMINAL_APPS: tuple[str, ...] = (
    "terminal",
    "iterm",
    "warp",
    "alacritty",
    "kitty",
    "wezterm",
    "ghostty",
    "hyper",
    "xterm",
    "tabby",
    "termius",
)

# A fetcher piped into a shell, however many comment or blank lines the continuation crosses (item 4073).
_PIPE_TO_SHELL: re.Pattern[str] = re.compile(
    r"(curl|wget)\b[^|;&]*\|\s*+(?:#[^\n]*\n\s*+)*+(sudo\s+)?(bash|sh|zsh|python3?|ruby|perl|node)\b|"
    r"\b(bash|sh|zsh)\s+<\(\s*+(?:#[^\n]*\n\s*+)*+(curl|wget)\b|"
    r"\beval\s+\"?\$\(\s*+(?:#[^\n]*\n\s*+)*+(curl|wget)\b",
    re.IGNORECASE,
)
_FORK_BOMB: re.Pattern[str] = re.compile(r":\(\)\s*\{")
_DEVICE_WRITE: re.Pattern[str] = re.compile(r"(>\s*|of=)/dev/(r?disk|sd|nvme)", re.IGNORECASE)
# The long options of curl and wget that send a body, a form or a file, as the word or with "=value" attached
# (--data-raw, --form-string and --post-file among them).
_SEND_OPTIONS: tuple[str, ...] = (
    "--data",
    "--form",
    "--json",
    "--upload-file",
    "--post-data",
    "--post-file",
    "--body-data",
    "--body-file",
)
_SEND_METHODS: frozenset[str] = frozenset({"POST", "PUT", "DELETE", "PATCH"})
_METHODS: frozenset[str] = frozenset({*_SEND_METHODS, "GET", "HEAD", "OPTIONS"})
# curl's short switches that send (a body, a form, a file) and those that take a value: in a word of switches such as
# -sSd@notes.txt, what follows one that takes a value is that value.
_CURL_SENDS: str = "dFT"
_CURL_VALUES: str = "AbcCdDeEFHKmoPQrtTuUwxXyYz"
# A data item of httpie and xh after the URL: name=value, name:=json, field@file (name==value is a query parameter
# and Name:value a header).
_HTTPIE_DATA: re.Pattern[str] = re.compile(r"^[^=:@\s]+(?:=@|:=@|:=|=(?!=)|@)")
_AS_ADMIN: re.Pattern[str] = re.compile(r"administrator privileges", re.IGNORECASE)
# The verbs of a send: Mail's and Messages' ``send``, a draft made to be sent, and the properties of a Mail rule that
# send later, when a message arrives (``forward message``, ``redirect message``, ``reply text``; JXA spells them
# ``forwardMessage``, ``redirectMessage``, ``replyText``).
_AS_SEND: re.Pattern[str] = re.compile(
    r"\bsend\b|\bmake new outgoing message\b|\bforward\s*message\b|\bredirect\s*message\b|\breply\s*text\b",
    re.IGNORECASE,
)
_AS_POWER: re.Pattern[str] = re.compile(r"\b(shut down|restart|log out|sleep)\b", re.IGNORECASE)
_AS_DELETE: re.Pattern[str] = re.compile(r"\bdelete\b|\bmove to trash\b|\bempty trash\b", re.IGNORECASE)
# The calls of a script that run a shell line or type one into a terminal, in AppleScript and in JXA (item 116 added
# Terminal's ``doScript(``, iTerm's ``writeText(`` and ``write({text: ...})``).
_AS_SHELL: re.Pattern[str] = re.compile(
    r"\bdo\s+shell\s+script\b|\bdoShellScript\s*\(|\bdo\s+script\b|\bdoScript\s*\(|\bwrite\s+text\b|"
    r"\bwriteText\s*\(|\.write\s*\(\s*\{\s*text\s*:",
    re.IGNORECASE,
)
# What names the clipboard in an AppleScript or a JXA script: ``the clipboard`` (to read it, and to put text on it too:
# which of the two a script does takes a reading of the script that a pattern gets wrong, and three reviews each found
# a line that hid a read behind a write), ``clipboard info``, their raw events (``«event JonsgClp»``, or with ``<<``
# and ``>>``), JXA's ``theClipboard`` and ``clipboardInfo`` however they are called, any pasteboard (``NSPasteboard``,
# Carbon's ``PasteboardCreate``) and the command ``pbpaste``, however the script runs it. A JXA name written with
# ``\x74`` or ``\u0074`` escapes is read as the letters it stands for.
_AS_CLIPBOARD: re.Pattern[str] = re.compile(
    r"\bthe[\s¬]+clipboard\b|\bclipboard[\s¬]+info\b|theClipboard|clipboardInfo|pasteboard|\bpbpaste\b|"
    r"(?:«|<<)event\s+Jons\wClp(?:»|>>)",
    re.IGNORECASE,
)
_JS_ESCAPE: re.Pattern[str] = re.compile(r"\\x([0-9a-fA-F]{2})|\\u([0-9a-fA-F]{4})|\\u\{([0-9a-fA-F]{1,6})\}")
# The names that read the clipboard wherever a line says them, in any letter case (this Mac's file system does not tell
# ``PBPASTE`` from ``pbpaste``): the command, which a wrapper the guard does not look through may run (``time -l
# pbpaste``, ``arch -arm64e pbpaste``, ``ssh -o ProxyCommand=pbpaste``); and ``osascript`` with the clipboard named
# anywhere on the line, whatever way its script comes (a pipe, a here-document, a variable, a glued ``-e``).
_PBPASTE: re.Pattern[str] = re.compile(r"\bpbpaste\b", re.IGNORECASE)
# An AppleScript that may ask an application, or a framework of macOS, for what it holds: ``tell app "Mail"``, ``using
# terms from``, ``use framework``, a raw code (``«class capp»``); or that runs another script (``run script``, ``load
# script``), which is not read. One in JavaScript is not looked through (item 3896): it can do nothing on a Mac without
# an application or a framework, and it has too many ways to reach them by a name it builds.
_AS_ASKS_AN_APP: re.Pattern[str] = re.compile(
    r"\b(?:tell|app|application|framework|(?:run|load)[\s¬]+script)\b|«|<<(?:class|event)\b", re.IGNORECASE
)
# What an AppleScript holds beside its own words, read from the start so that none is taken for a part of another: a
# text, whose words ask nothing ("Your app is ready"), a name between bars, which may hold a quote, and a comment. One
# with no end goes on to the end of the script, which then does not compile.
_AS_ASIDE: re.Pattern[str] = re.compile(
    r'"(?:[^"\\]|\\.)*+(?:"|\Z)|\|[^|\n]*+\||\(\*.*?(?:\*\)|\Z)|--[^\n]*+|^[ \t]*+#[^\n]*+', re.DOTALL | re.MULTILINE
)
_OSASCRIPT: re.Pattern[str] = re.compile(r"osascript", re.IGNORECASE)
_CLIPBOARD_WORD: re.Pattern[str] = re.compile(r"clipboard", re.IGNORECASE)
# Any pasteboard of the system's, named on the line: inline code in another language (``python3 -c`` with
# ``NSPasteboard``, ``swift -e``) reads it by the class's name.
_PASTEBOARD: re.Pattern[str] = re.compile(r"pasteboard", re.IGNORECASE)
# The Keychain service Dot's own vault keeps its secrets in (item 621), in any letter case, wherever a line says it: a
# program that asks the Keychain for them, however its line is written, has to name it, as ``security`` is refused by
# its name alone. A line that builds the name from parts, or a script of a file, is not read: what the guard does not
# read is said in the safety page.
_VAULT_SERVICE: re.Pattern[str] = re.compile(r"dot-vault", re.IGNORECASE)
_AS_KEYSTROKES: re.Pattern[str] = re.compile(r"\bkeystroke\b|\bkey\s+code\b|\bkeyCode\b", re.IGNORECASE)
# A login item made through System Events (item 3972): AppleScript's ``make [new] login item``, and JavaScript's
# ``LoginItem(...)``, ``loginItems.push(...)`` and ``make({new: "loginItem"})``.
_MAKES_LOGIN_ITEM: re.Pattern[str] = re.compile(
    r"(?i:\bmake\b(?:\s|¬)+(?:new(?:\s|¬)+)?login(?:\s|¬)+item\b)|\bLoginItem\s*\("
    r"|\bloginItems(?:\(\)|\.end)?\s*\.\s*(?:push|unshift)\b|\bnew\s*:\s*[\"']login ?[Ii]tem[\"']"
)
# The Objective-C bridge: JavaScript's (the ``ObjC`` object: ``ObjC.import``, ``ObjC.classes``; ``$.NSString``) and
# AppleScriptObjC's (``use framework``, ``current application's``), through which a script may call any method of the
# system by a name it builds.
_AS_NATIVE: re.Pattern[str] = re.compile(
    r"\bObjC\b|\$\.NS[A-Z]|\bNSTask\b|\bNSAppleScript\b|"
    r"(?i:\buse\s+framework\b|\bcurrent\s+application['\u2019]s\b)"
)
# What runs text as a script, builds a class or a method by its name, sends a raw event or starts a process through the
# bridge: scripts that say nothing the guard can read of what they do, whatever application they drive (item 561).
# ``NSProcessInfo`` is read in AppleScriptObjC's spelling only: JavaScript reads the environment through it as often.
_AS_BRIDGE_RUNS_TEXT: re.Pattern[str] = re.compile(
    r"\bNSClassFromString\b|\bNSAppleScript\b|\bNSAppleEventDescriptor\b|\bperformSelector|\bNSTask\b|"
    r"\bcurrent\s+application['\u2019]s\s+NSProcessInfo\b",
    re.IGNORECASE,
)
# A control pressed through System Events' UI scripting, AppleScript's and JavaScript's: by the verb (``click``,
# ``perform``) or by the list of a control's actions (``actions``), however the script reaches them (item 561).
_AS_UI_PRESS: re.Pattern[str] = re.compile(
    r"\bclick\b|\bperform\b|\bactions\b|\bAXPress\b|\bAXConfirm\b", re.IGNORECASE
)
# What a script that sends a message says in words the guard cannot read (item 561). The guard reads a script's words:
# ``send`` is the verb of Mail and Messages, so it tells a send by it, and has no word to read when a script names the
# command another way, so it asks about a script that does, if the script can reach the two. Said another way each time
# it is the same few things, read by what they are called (an identifier) rather than by how they are written:
# - a raw Apple event (``«event ichtsend»``, a command named by its codes, whose clipboard forms the guard reads for
#   what they are: :data:`_AS_CLIPBOARD`), text run as a script (``run script``, ``load script``) and what builds or
#   runs one through the bridge (``NSAppleScript``, ``NSClassFromString``, ``performSelector``): these ask whatever
#   application the script drives;
# - text run as JavaScript (``eval``, ``Function``, ``constructor``, ``Reflect``, ``Proxy``, however called or
#   passed on), a method called through ``.call``, ``.apply`` or ``.bind``, and a name JavaScript builds as it runs
#   (a bracket that is neither an array literal nor a number: ``m["se" + "nd"]``, ``m?.[verb]``, ``{[verb]: go}``);
# - the bridge (:data:`_AS_NATIVE`), keystrokes, which press a Send button's key, and a press of a button through
#   System Events (:data:`_AS_UI_PRESS`), which names the button by its place, not by its word.
# A script reaches Mail or Messages when it names one (by name, bundle id ``com.apple.mail`` or ``com.apple.MobileSMS``,
# or path to the application), or calls ``Application(…)`` with a name that is not one string.
_AS_MESSAGING: re.Pattern[str] = re.compile(r"\b(?:messages|mail|mobilesms)\b", re.IGNORECASE)
_AS_RAW_EVENT: re.Pattern[str] = re.compile(r"(?:«|<<)\s*event\s+(?!Jons\wClp)", re.IGNORECASE)
_AS_RUNS_TEXT: re.Pattern[str] = re.compile(r"\b(?:run|load)\s+script\b", re.IGNORECASE)
_JS_RUNS_CODE: re.Pattern[str] = re.compile(r"\b(?:eval|Function|constructor|Reflect|Proxy)\b")
_JS_INDIRECT_CALL: re.Pattern[str] = re.compile(r"\.\s*(?:call|apply|bind)\b")
# A bracket that does not hold a number, and the characters after which one opens an array literal: ``=``, ``(``,
# ``,``, ``:``, ``[`` and ``>`` (an arrow function's); after any other it indexes what stands before it.
_JS_BRACKET: re.Pattern[str] = re.compile(r"\[(?!\s*-?\d+\s*\])")
_ARRAY_LITERAL_AFTER: str = "=(,:[>"
# What :func:`_without_comments_and_strings` tells apart, in the order JavaScript reads them: a line comment (ended by
# any of JavaScript's line terminators: a line feed, a carriage return, U+2028 and U+2029), a block comment, a string
# literal ending on its line (a line feed or a carriage return ends one, U+2028 and U+2029 do not; a backslash before a
# line break, ``\r\n`` too, goes on to the next line), a template literal; and what it cannot tell from them: a slash
# that starts none of these (a division, or a regular expression, which may hold a quote that starts no string) and an
# HTML-like comment (``<!--``, ``-->``).
_JS_LEXED: re.Pattern[str] = re.compile(
    r"""//[^\n\r\u2028\u2029]*|/\*.*?\*/|"(?:[^"\\\n\r]|\\(?:\r\n|.))*"|'(?:[^'\\\n\r]|\\(?:\r\n|.))*'"""
    r"""|`(?:[^`\\]|\\.)*`|/|<!--|-->""",
    re.DOTALL,
)
# What the shell fills in as a line runs, in a word or in the body of a here-document: a variable (``$S``, ``${S}``,
# ``$1``), the output of a command (``$(...)``, backticks; the line's own substitutions stand in a word as
# ``$__dot_substituted__``). JavaScript's own ``$.`` is none of them.
_SHELL_FILLS_IN: re.Pattern[str] = re.compile(r"\$[({A-Za-z_0-9$!?#@*-]|`")
_JS_APPLICATION: re.Pattern[str] = re.compile(r"\bApplication\s*\(")
# An application or a process an AppleScript names by anything but one string (the review of item 561's second push):
# a concatenation, a variable, a number, a filter. Read once its comments are gone and its strings emptied.
_AS_REFERENCE: re.Pattern[str] = re.compile(r"\b(application|process)\s+(?:id\s+)?", re.IGNORECASE)
# Words after ``application`` or ``process`` that are no name of one: a kind (``application process``) or a word of
# the sentence (``the application of``).
_AS_NOT_A_NAME: frozenset[str] = frozenset(
    {
        "process",
        "processes",
        "file",
        "files",
        "of",
        "is",
        "to",
        "then",
        "and",
        "or",
        "in",
        "that",
        "with",
        "by",
    }
)
_AS_COMMENT: re.Pattern[str] = re.compile(r"\(\*[\s\S]*?\*\)|--[^\n]*|^[ \t]*#[^\n]*", re.MULTILINE)
_AS_STRING: re.Pattern[str] = re.compile(r'"(?:[^"\\]|\\.)*"')
# JavaScript's process of System Events by anything but one string: ``byName("Mess" + "ages")``, ``processes[i]``,
# read in the script with its strings emptied.
_JS_PROCESS_BUILT: re.Pattern[str] = re.compile(
    r"""\.byName\s*\(\s*(?!(?:\"\"|'')\s*\))|\bprocesses\s*\[\s*(?!(?:\"\"|'')\s*\])|\.whose\s*\("""
)
_JS_APPLICATION_NAMED: re.Pattern[str] = re.compile(
    r"""\bApplication\s*\(\s*(?:"[^"\\\n]*"|'[^'\\\n]*'|`[^`\\$\n]*`)\s*\)"""
)
_AS_LITERAL: re.Pattern[str] = re.compile(r"\"((?:[^\"\\]|\\.)*)\"|'((?:[^'\\]|\\.)*)'")
_AS_GLUE: re.Pattern[str] = re.compile(r"with\s+administrator\s+privileges|[\s&()+,;¬{}:]|\btext\b", re.IGNORECASE)
_AS_ESCAPE: re.Pattern[str] = re.compile(r"\\(.)")
_AS_ESCAPES: dict[str, str] = {"n": "\n", "r": "\n", "t": "\t"}
_AS_CONTINUATIONS: tuple[str, ...] = ("¬", "&", "+", "(", ",")


class Finding(FrozenModel):
    """What one part of a line does. ``fetches``: it may bring in what other people wrote (it reads from the network,
    talks to a remote machine, or is code the guard cannot read), so its output is untrusted. ``changes``: the files it
    changes or removes, as far as the line shows them (item 305, :func:`_changing`). ``carried``: what the line's
    command was handed that makes it do this (:func:`_handed`), empty for what the command itself does. ``unread``: it
    is code the guard did not read, so what that code would have raised is missing (item 4227)."""

    risk: Risk
    flags: tuple[Flag, ...]
    reason: str
    fetches: bool
    changes: tuple[str, ...]
    carried: tuple[str, ...]
    unread: bool = False


class ShellAssessment(FrozenModel):
    """How a line is judged, and the files it changes or removes as far as it shows them (``changes``, absolute paths
    from each directory the line may be in), which the runs at work at the same time keep to (item 305). ``carried`` is
    what its commands were handed that deletes, writes or runs something (item 3775): ``-delete``, ``-exec``, the line
    of an option that runs one, the command a wrapper runs."""

    risk: Risk
    flags: tuple[Flag, ...]
    reasons: tuple[str, ...]
    fetches: bool
    changes: tuple[str, ...]
    carried: tuple[str, ...]


# What the outer shell did to a text a command is given (item 4182): nothing (""); it is a word of the line, whose
# names it filled in; or a here-document's body as it is written, whose names and backticks it fills in. In a word a
# backtick that still stands is one the line quoted: what the outer shell runs is a stand-in there already.
type _Filled = Literal["", "word", "body"]
type _Documents = tuple[tuple[str, bool], ...]
type _Texts = tuple[tuple[str, _Filled], ...]
type _Written = tuple[tuple[Path, _Texts], ...]
# A file by its plain word, with the folders the command that names it may run in (:func:`_place`).
type _Place = tuple[str, tuple[Path, ...]]


@dataclass(frozen=True)
class _Input:
    """What a command reads on its standard input, as far as the line shows it: the text (a here-document, a
    here-string, what an ``echo`` pipes in) and the paths it names (``find ... |``); an unknown path is
    ``_SUBSTITUTED``. ``walked`` are the folders a listing searched, as the line gives them (item 531): the files a
    command reads there are every file under them. ``rewritten``: what is read may be another text than ``text``
    (``sed`` and ``tr`` change it, a redirect may name a file), so what reads it is judged by the text and as one that
    reads what nobody can tell (item 3986). ``others`` are more texts it may read instead, where a line gives several
    and only some reach it (``3<<<``): each is judged on its own, so that none hides another. ``outer_filled``:
    the shell that wrote the text filled its names in before handing it over (an unquoted here-document's body, a
    here-string or an ``echo`` word, whose quoted dollars stand marked), so a shell reading it is handed the
    values, not the names (item 4182); each of ``others`` carries its own, beside its text. ``supplied``: the line
    gives it. Its provenance (4249): ``scripts`` named files carried, ``unread`` unshown, ``passed`` passed on."""

    text: str | None
    paths: tuple[str, ...]
    walked: tuple[str, ...] = ()
    rewritten: bool = False
    others: tuple[tuple[str, _Filled], ...] = ()
    outer_filled: _Filled = ""
    supplied: bool = False
    scripts: tuple[str, ...] = ()
    unread: bool = False
    passed: bool = False

    def texts(self) -> tuple[tuple[str, _Filled], ...]:
        """Every text the line shows for it, with whether the outer shell filled it in, each once."""
        own: tuple[tuple[str, _Filled], ...] = () if self.text is None else ((self.text, self.outer_filled),)
        return tuple(dict.fromkeys((*own, *self.others)))


_NO_INPUT: _Input = _Input(text=None, paths=(_SUBSTITUTED,))


@dataclass(frozen=True)
class _Source:
    """What feeds a command, a compound or a descriptor: the input it reads, whether an earlier stage decoded
    it, and the operands that name the files it may carry (items 4073, 4109)."""

    given: _Input
    decoded: bool = False
    operands: tuple[str, ...] = ()


# With no text of its own: a scope holds each one before it, and pytest, which writes the arguments of every frame of a
# failure, took gigabytes over a long line's and brought its machine down (item 4272).
@dataclass(frozen=True, repr=False)
class ShellScope:
    """What a command is judged in: where the line may be, and what it set up before the command (item 116).

    ``cwds`` are the directories the line may be in: the one it starts in and each one a ``cd`` may have moved it to (a
    ``cd`` can fail or run in a subshell, so the earlier ones stay). ``links`` are the symbolic links the line made,
    ``(link, target)``, so that a path through one is judged where it lands; ``variables`` hold every value the line
    gave each variable; ``depth`` counts the command strings the command is nested in (``bash -c``, ``$(...)``);
    ``downloaded`` are the files a fetcher saved and the folders ``git clone`` made earlier in the line (item 385);
    ``decoded`` are the files a decoder wrote earlier in the line, opaque code the guard never read, like a download
    (item 528). ``remapped`` and ``path_set``: the line set zsh's name-to-program table, or ``PATH``/``path``, so
    a later bare name may run another program, or be found in a folder the line chose (item 4073).
    ``builtins_off``: the name is looked up outside the shell (``command``, ``env``, ``=echo``, a ``disable``), so a
    builtin's name there is an outside program's. ``descriptors`` are the inputs ``exec`` opened on a descriptor
    (``exec 3<<<'...'``), by descriptor, that a later command may read (``sh <&3``, item 4073). ``written`` are the
    texts the line showed whole as it wrote them into a file, by path (item 4281). ``left`` is one list for every
    scope of the line: how many characters of it are still read (:func:`_past_reading`), none before the first.
    ``filled``: this is the second reading of the line (:func:`_read_twice`), where what it may also do is read too
    (item 4152); ``respelled``, one list for every scope too, is not empty once such a may-also-be was met in the
    first reading, which itself is read exactly as before. ``deadline``, one list for every scope of the line too, is
    when its reading has had :data:`_MOST_READ_S` of the reading thread's time (item 4251), the second reading
    included."""

    cwds: tuple[Path, ...]
    workspace: Path
    protected: tuple[Path, ...]
    dot_paths: tuple[Path, ...]
    links: tuple[tuple[Path, Path], ...]
    variables: Mapping[str, tuple[str, ...]]
    depth: int
    downloaded: tuple[Path, ...]
    decoded: tuple[Path, ...]
    remapped: bool
    path_set: bool
    builtins_off: bool
    descriptors: tuple[tuple[str, tuple[_Source, ...]], ...] = ()
    written: _Written = ()
    left: list[int] = field(default_factory=list, compare=False)
    filled: bool = False
    respelled: list[bool] = field(default_factory=list, compare=False)
    deadline: list[float] = field(default_factory=list, compare=False)
    # The second reading's memo, one dict for every scope of the line like ``left``: what a handed line was found
    # to do, and the scope an ``eval`` left, each under the scope it was judged in (:func:`_scope_key`). A line
    # that hands the same text to a shell again and again (``a='eval $b; eval $b'`` nested) is judged once, as a
    # substituted command twice is; the first reading is read exactly as before and keeps no memo.
    handed: dict[tuple[str, str, tuple[object, ...]], tuple[Finding, ...]] = field(default_factory=dict, compare=False)
    ran: dict[tuple[tuple[str, ...], tuple[object, ...]], "ShellScope"] = field(default_factory=dict, compare=False)
    classes: dict[Path, PathClass] = field(default_factory=dict, compare=False)
    kept: dict[Path, Flag | None] = field(default_factory=dict, compare=False)
    landed: dict[tuple[Path, Path, str], Path] = field(default_factory=dict, compare=False)
    # Whether a text the line wrote pays, by the text and what its judgement turns on, and how many seconds are left
    # to read such texts (item 4281): one of each for every scope of the line, those inside a written text included.
    pays: dict[tuple[object, ...], bool] = field(default_factory=dict, compare=False)
    pays_left: list[float] = field(default_factory=lambda: [_MOST_WRITTEN_S], compare=False)
    # How a script file the line names but did not write is read (item 4281, second patch): the caller that
    # classifies the line hands the guard this reader and stays the one that touches the disk, so the guard itself
    # stays pure; None reads no file. ``read_texts`` is its cache, one dict for every scope of the line, so each
    # file is read once at classify. ``in_written``: this scope judges a written text, whose deadline already
    # holds the texts inside it.
    read_script: Callable[[Path], str | None] | None = field(default=None, compare=False)
    read_texts: dict[Path, str | None] = field(default_factory=dict, compare=False)
    # The scripts given to ``osascript`` that the shell puts together as the line runs, each with its language: they are
    # read once more with the line's own values in them (item 4051).
    put_together: dict[tuple[str, PressLanguage], None] = field(default_factory=dict, compare=False)
    in_written: bool = False
    # Whether the command judged now runs whatever happens before it (no condition, no compound around it), and the
    # files such commands wrote over with a text the line shows: what stood there before runs no more.
    certain: bool = False
    replaced: tuple[_Place, ...] = ()


def _scope_key(scope: ShellScope) -> tuple[object, ...]:
    """What of ``scope`` a judgement in it may turn on, for the second reading's memo: every place, value, link and
    descriptor it holds and how deep it stands. The shared lists and caches are left out: noting a may-also-be is
    the first reading's work, and the reading budget counts text that is read, so a text met again costs none of it."""
    return (
        scope.cwds,
        scope.workspace,
        scope.protected,
        scope.dot_paths,
        scope.links,
        tuple(sorted(scope.variables.items())),
        scope.depth,
        scope.downloaded,
        scope.decoded,
        scope.remapped,
        scope.path_set,
        scope.builtins_off,
        scope.descriptors,
    )


def _respell(scope: ShellScope) -> None:
    """Note that the first reading met a may-also-be, so the line is read a second time (:func:`_read_twice`)."""
    if not scope.filled and not scope.respelled:
        scope.respelled.append(True)


def _check_reading_time(scope: ShellScope) -> None:
    """Refuse the line when its reading has had its time (item 4251), looked at where every long reading passes: a
    line handed to a shell, each command judged under a name or a wrapper, and as each whole reading returns, so a
    line whose last part alone ran past the limit is refused instead of judged. The refusal is the policy's, raised
    before anything runs and in every mode: no mode is consulted here, so yolo and free mode refuse it too."""
    if thread_time() > scope.deadline[0]:
        raise PolicyDenied(TANGLED_LINE_REASON, {"most_read_s": _MOST_READ_S})


@dataclass(frozen=True)
class _Reading:
    """A line as the tokenizer is to read it (``text``), the commands substituted into it, the bodies of its
    here-documents (``text`` names each by a ``_DOCUMENT`` word after its ``<<``; each body with whether it
    expands, an unquoted delimiter's, item 4182), the code it runs that cannot be read (zsh glob qualifiers that
    run code), whether a substitution in it never closes, so that where it ends cannot be told, and the process
    substitutions it reads from (``<(...)``), each by the stand-in word the text holds for it (item 4073)."""

    text: str
    substituted: tuple[str, ...]
    documents: tuple[tuple[str, bool], ...]
    hidden: tuple[str, ...]
    unclosed: bool
    process: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class _Switches:
    """How an interpreter reads a word of switches such as ``-pi``, ``-lne`` or ``-Bc``, letter by letter: the letters
    whose value is the code it runs, the letters whose value is something else (each takes the rest of the word when
    ``joined``, else or when the rest is empty the next word), the letters whose value can only be attached (the rest
    of the word), the letters followed by digits alone, the attached letter that edits the file operands in place, and
    the letters after whose value the rest of the line is the program's own arguments."""

    code: str
    values: str
    joined: bool
    attached: str
    digits: str
    in_place: str
    ends: str


# The interpreters whose words of switches are read letter by letter; the others by their inline code switches alone.
# node takes no value in the word of its switch: -pe is --print with the code in the next word.
_SWITCHES: Mapping[str, _Switches] = {
    "perl": _Switches(code="eE", values="I", joined=True, attached="CDFMdimx", digits="0l", in_place="i", ends=""),
    "ruby": _Switches(code="e", values="rICE", joined=True, attached="FKWix", digits="0T", in_place="i", ends=""),
    "python": _Switches(code="c", values="WXm", joined=True, attached="", digits="", in_place="", ends="cm"),
    "python3": _Switches(code="c", values="WXm", joined=True, attached="", digits="", in_place="", ends="cm"),
    "node": _Switches(code="ep", values="rC", joined=False, attached="", digits="", in_place="", ends=""),
    "php": _Switches(code="rBRE", values="cdfzt", joined=True, attached="", digits="", in_place="", ends=""),
}


@dataclass(frozen=True)
class _InterpreterLine:
    """An interpreter's words as it reads them: its inline code, its operands (the script first when there is no inline
    code) and whether it edits the files among them in place."""

    code: tuple[str, ...]
    operands: tuple[str, ...]
    in_place: bool


def _finding(risk: Risk, flags: tuple[Flag, ...], reason: str) -> Finding:
    return Finding(risk=risk, flags=flags, reason=reason, fetches=False, changes=(), carried=())


def _fetching(risk: Risk, flags: tuple[Flag, ...], reason: str) -> Finding:
    return Finding(risk=risk, flags=flags, reason=reason, fetches=True, changes=(), carried=())


def _changing(paths: list[str]) -> list[Finding]:
    """A part that changes or removes the files ``paths``: it only carries them (item 305) and takes no part in the
    judgement (:func:`_merge` leaves it out)."""
    if not paths:
        return []
    return [Finding(risk="safe", flags=(), reason=_CHANGES, fetches=False, changes=tuple(paths), carried=())]


def _as_code(given: str) -> str:
    """``given`` as the code it is handed over as: a dollar the line quoted (``_LITERAL_DOLLAR``) expands there, so
    a quoted ``'$(...)'`` handed to a program is read as the substitution it runs (item 4109)."""
    return given.replace(_LITERAL_DOLLAR, "$")


def _expansion_end(text: str, index: int) -> int:
    """Where the ``${...}`` at ``index`` ends, past nested braces and the quotes of a default value; the end of
    ``text`` when it never closes."""
    depth: int = 0
    quote: str | None = None
    while index < len(text):
        char: str = text[index]
        if quote == "'":
            quote = None if char == "'" else quote
        elif char == "\\":
            index += 1
        elif quote == '"':
            quote = None if char == '"' else quote
        elif char in ("'", '"'):
            quote = char
        elif text.startswith("${", index):
            depth += 1
            index += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return len(text)


def _expansion_span(text: str, index: int) -> int | None:
    """Where the name or substitution at ``index`` ends, None when neither stands there."""
    if text.startswith("${", index):
        return _expansion_end(text, index)
    if text.startswith("$(", index):
        return min(_closing_paren(text, index + 2) + 1, len(text))
    if text[index : index + 1] == "`":
        return min(_closing_backtick(text, index + 1) + 1, len(text))
    name: re.Match[str] | None = _NAME.match(text, index + 1) if text[index : index + 1] == "$" else None
    return name.end() if name is not None else None


def _single_quoted_step(given: str, index: int, body: bool) -> tuple[int, str, str | None]:
    """One step of :func:`_filled_in` inside the inner line's single quotes: ``(next index, text, quote)``. A backtick
    there is the outer shell's in a here-document's ``body`` alone."""
    char: str = given[index]
    if char == "'":
        return index + 1, char, None
    if char == "\\" and given[index + 1 : index + 2] in ("$", "`", "\\"):
        # In a here-document's body, which is handed over as it is written, an escaped dollar is the outer
        # shell's literal and a doubled backslash leaves the dollar to expand.
        return index + 2, given[index : index + 2], "'"
    end: int | None = _expansion_span(given, index) if body or char != "`" else None
    if end is not None:
        return end, "'\"" + given[index:end] + "\"'", "'"
    return index + 1, char, "'"


def _double_quoted_step(given: str, index: int) -> tuple[int, str, str | None]:
    """One step of :func:`_filled_in` inside the inner line's double quotes, where a name expands as it stands."""
    if given[index] == "\\":
        return index + 2, given[index : index + 2], '"'
    end: int | None = _expansion_span(given, index)
    if end is not None:
        return end, given[index:end], '"'
    return index + 1, given[index], None if given[index] == '"' else '"'


def _bare_step(given: str, index: int) -> tuple[int, str, str | None]:
    """One step of :func:`_filled_in` outside the inner line's quotes."""
    char: str = given[index]
    if char == "\\":
        return index + 2, given[index : index + 2], None
    if given.startswith("$'", index):
        end: int = index + 2
        while end < len(given) and given[end] != "'":
            end += 2 if given[end] == "\\" else 1
        return end + 1, given[index : end + 1], None
    if char == "#" and (index == 0 or given[index - 1] in _WORD_BREAKS):
        end = given.find("\n", index)
        end = len(given) if end == -1 else end
        return end, given[index:end], None
    span: int | None = _expansion_span(given, index)
    if span is not None:
        return span, given[index:span], None
    return index + 1, char, char if char in ("'", '"') else None


def _filling_step(given: str, index: int, quote: str | None, body: bool) -> tuple[int, str, str | None]:
    if quote == "'":
        return _single_quoted_step(given, index, body)
    return _double_quoted_step(given, index) if quote == '"' else _bare_step(given, index)


# The programs that read a here-document's body as their own code, never as shell lines: the body is handed
# over as it is written, and rewriting it would break the words they read (item 4182). A shell, a ``source``,
# ``sqlite3``'s dot commands, a ``cat`` or ``tee`` a shell may read one pipe later, and a reader the guard
# cannot name may run the body as shell lines.
_BODY_READERS: frozenset[str] = _INTERPRETERS | {"osascript", "patch", "plistbuddy"}


class _DocumentMark(str):
    """A here-document placeholder only :func:`_body_rewritten` makes, so a here-string word spelled like one
    is never taken for the body it names."""

    __slots__ = ()


def _body_rewritten(line: str, count: int) -> list[bool]:
    """Whether each of the ``count`` here-document bodies ``line`` opens is rewritten by :func:`_filled_in`: one a
    shell reads is, since the outer shell filled its names in whatever its delimiter's quotes say in the handed
    line; one a program in :data:`_BODY_READERS` reads stands as written. A reader that cannot be told is
    rewritten, so a delete in the body is not missed for the telling."""
    tokens: list[str] | None = _tokenize(_read(line).text)
    if tokens is None:
        return [True] * count
    placeholders: tuple[tuple[str, bool], ...] = tuple(
        (_DocumentMark(f"__dot_document_{at}"), True) for at in range(count)
    )
    rewritten: list[bool] = [True] * count
    for _operator, segment in _commands(_without_patterns(tokens)):
        words, _targets, _emptied, texts, others = _split_redirects(segment, placeholders)
        rest: list[str] = _plain(words)
        while rest and (
            _ENV_ASSIGNMENT.fullmatch(rest[0])
            or _program(rest[0]) in (_WRAPPERS | _PRIVILEGE_WRAPPERS | {"xargs"})
            or rest[0].startswith("-")
            or rest[0].isdigit()
        ):
            rest = _past_modifiers(rest[1:])
        if rest and _program(rest[0]) in _BODY_READERS:
            for text, _filled in (*texts, *others):
                if isinstance(text, _DocumentMark):
                    rewritten[int(text.rsplit("_", 1)[1])] = False
    return rewritten


def _filled_documents(
    given: str, index: int, pending: list[tuple[str, bool]], line: str, depth: int, body: bool
) -> tuple[str, int]:
    """The here-document bodies ``pending`` opens at ``index`` in ``given``, each rewritten where a shell reads
    it (:func:`_body_rewritten` on ``line``, the line that opened them), and where the text goes on."""
    out: list[str] = []
    rewritten: list[bool] = _body_rewritten(line, len(pending)) if pending else []
    for (delimiter, strip), rewrite in zip(pending, rewritten, strict=True):
        lines, after = _document(given, index, delimiter, strip)
        text: str = "\n".join(lines)
        out.append(_filled_in(text, depth + 1, body) if rewrite else text)
        if lines:
            out.append("\n")
        out.append(given[index + sum(len(part) + 1 for part in lines) : after])
        index = after
    return "".join(out), index


def _filled_in(given: str, depth: int, body: bool) -> str:
    """``given``, a line one shell hands to another, with a name or a substitution the outer shell fills in
    inside the inner line's single quotes written as the expansion it is: in ``sh -c "rm -rf '$HOME/x'"`` the
    single quotes are plain characters while the outer shell reads its double quotes, so the inner shell is handed
    the home folder's path, not the name (items 4152, 4182). In a here-document's ``body``, which stands as it is
    written, a backtick substitution counts the same; in a word it never does, as one the outer shell ran is a
    stand-in there already, and one that still stands is the inner shell's text. A dollar the outer shell left as
    text stands marked (``_LITERAL_DOLLAR``) and is not touched, so the inner shell's own quoting still decides it.
    A here-document in the handed line is read by its body: an apostrophe there is text, and turns no quotes
    around for what follows the delimiter, and the body itself is rewritten only where a shell reads it
    (:func:`_body_rewritten`), no deeper than ``_DEEPEST`` nestings. A here-string's word is taken whole, so its
    quotes are no here-document delimiter."""
    if depth > _DEEPEST or (re.search(r"\$[A-Za-z_({]", given) is None and not (body and "`" in given)):
        return given
    out: list[str] = []
    quote: str | None = None
    pending: list[tuple[str, bool]] = []
    line_start: int = 0
    here_string: bool = False
    index: int = 0
    while index < len(given):
        if quote is None and here_string and given[index] in _WORD_BREAKS:
            here_string = False
        if quote is None and not here_string and given.startswith("<<<", index):
            end = index + 3
            while end < len(given) and given[end] in " \t":
                end += 1
            out.append(given[index:end])
            here_string, index = True, end
            continue
        if quote is None and not here_string and given.startswith("((", index):
            end = min(_closing_paren(given, index + 1) + 1, len(given))
            if not any(char in given[index:end] for char in "'\";\n"):
                # Arithmetic, where ``<<`` shifts and opens no here-document; a subshell's body is read on.
                out.append(given[index:end])
                index = end
                continue
        if quote is None and not here_string and (operator := _heredoc(given, index)) is not None:
            end, delimiter, strip, _expands = operator
            pending.append((delimiter, strip))
            out.append(given[index:end])
            index = end
            continue
        if quote is None and given[index] == "\n":
            out.append("\n")
            text, index = _filled_documents(given, index + 1, pending, given[line_start:index], depth, body)
            out.append(text)
            pending, line_start = [], index
            continue
        index, text, quote = _filling_step(given, index, quote, body)
        out.append(text)
    return "".join(out)


def _assess_handed_line(given: str, scope: ShellScope, outer_filled: _Filled) -> list[Finding]:
    """Judge a line one shell hands to another (a ``-c`` string, a ``trap`` or ``eval`` line, the text a shell
    reads): as it is written first, exactly as it was judged before item 4182, and then, where the outer shell
    filled its names in (``outer_filled``) and the rewriting differs, as :func:`_filled_in` writes it, so the
    second reading only adds findings and nothing the first showed is lost to a rewritten text; and in item
    4152's second reading as each of its variables makes it, its braces words of the line, not more lines. A line
    a variable holds whole (``x="rm -rf '${HOME}/x'"; sh -c "$x"``) is judged as the value it holds too: the name
    was filled in when the variable was set, and the quotes around the path are the inner shell's."""
    key: tuple[str, str, tuple[object, ...]] | None = (given, outer_filled, _scope_key(scope)) if scope.filled else None
    if key is not None and key in scope.handed:
        return list(scope.handed[key])
    findings: list[Finding] = _assess_all(given, scope)
    line: str = _filled_in(given, 0, outer_filled == "body") if outer_filled else given
    if line != given:
        findings.extend(_assess_all(line, scope))
    if _VARIABLE.fullmatch(given.strip()):
        for value in _expansions(given.strip(), scope) or []:
            if value != given.strip():
                findings.extend(_assess_handed_line(value, scope, "word"))
    if scope.filled:
        spellings: list[str] = [
            spelled for spelled in _spellings(line, scope, unbrace=False)[0] or () if spelled != line
        ]
        findings.extend(found for spelled in spellings[:_MOST_PLACES] for found in _assess_all(spelled, scope))
        if len(spellings) > _MOST_PLACES:
            findings.append(_unknown("hands a shell more lines than can be judged"))
    if key is not None:
        scope.handed[key] = tuple(findings)
    return findings


def _marked(found: Finding, given: str) -> Finding:
    return found.model_copy(update={"carried": (*found.carried, _as_code(given))})


def _handed(given: str, findings: list[Finding]) -> list[Finding]:
    """``findings``, all but the safe ones marked as the work of ``given``: the option or the line that makes a command
    delete, write or run something its own name does not say (``find -delete``, ``tar --to-command``). A rule of the
    owner's that names the command alone says nothing of it (item 3775, :func:`dotagent.policy.engine.match_rule`)."""
    return [found if found.risk == "safe" else _marked(found, given) for found in findings]


# The options of ``ssh`` that take a value (``ssh -p 2222`` is no host), and the options that give a handed
# program code to run or a file to load it from, which end harmlessness.
_SSH_VALUES: frozenset[str] = frozenset({"-b", "-c", "-D", "-E", "-e", "-F", "-I", "-i", "-J", "-L"}) | frozenset(
    {"-l", "-m", "-O", "-o", "-p", "-Q", "-R", "-S", "-W", "-w"}
)
_HANDED_CODE: frozenset[str] = frozenset({"-c", "--cmd", "--eval", "-u", "-S", "-F"})
# The ``ssh`` settings whose value is a command line it runs, and those that make it load a file or run a program
# of the line's choosing, which end harmlessness as ``-I`` (a PKCS#11 provider) does (item 4109).
_SSH_COMMAND_SETTINGS: frozenset[str] = frozenset({"proxycommand", "localcommand", "knownhostscommand"})
_SSH_LOADING_SETTINGS: frozenset[str] = frozenset({"pkcs11provider", "securitykeyprovider", "xauthlocation"})


def _ssh_settings(args: list[str]) -> list[tuple[str, str]]:
    """The settings ``ssh``'s ``-o`` options give it, ``(name, value)`` with the name folded: ``-o Key=value``,
    ``-oKey value`` and a cluster ending in ``o`` are all read, as ``scp`` passes them on."""
    settings: list[tuple[str, str]] = []
    for index, arg in enumerate(args):
        following: str = args[index + 1] if index + 1 < len(args) else ""
        option: str = ""
        if arg == "-o" or re.fullmatch(r"-[A-Za-z]*o", arg):
            option = following
        elif re.fullmatch(r"-[A-Za-z]*o.+", arg):
            option = arg[arg.index("o") + 1 :]
        key, _, value = option.replace("=", " ", 1).partition(" ")
        if key:
            settings.append((key.casefold(), value.strip()))
    return settings


def _handed_code(arg: str) -> bool:
    """Whether ``arg`` hands a program code or a file to load it from, separate or glued (``-c!id``,
    ``--eval=...``), which ends harmlessness."""
    return arg.startswith("+") or any(
        arg == option or arg.startswith(f"{option}=" if option.startswith("--") else option) for option in _HANDED_CODE
    )


def _harmless_handed(given: str, scope: ShellScope) -> bool:
    """Whether ``given``, handed to another program, runs nothing of its own (item 4109): empty, or one program
    of :data:`_HARMLESS_HANDED` with plain options, found where it always is (not through a set ``PATH``)."""
    line: str = _as_code(given).strip().lstrip("|").strip()
    if not line:
        return True
    if scope.path_set or any(char in line for char in ";&|<>`") or "$(" in line:
        return False
    words: list[str] | None = _split_words(line)
    if not words:
        return False
    program: str = Path(words[0]).name.casefold()
    if program not in _HARMLESS_HANDED or ("/" in words[0] and not _in_system_folder(words[0], scope)):
        return False
    args: list[str] = words[1:]
    if any(_handed_code(arg) for arg in args):
        return False
    return program != "ssh" or _ssh_harmless(args)


def _ssh_harmless(args: list[str]) -> bool:
    """Whether a handed ``ssh`` only connects: no setting that runs or loads something, no ``-I`` provider, and
    only connection options -- an operand is a host, and what follows it a command run there."""
    if any(name in _SSH_COMMAND_SETTINGS | _SSH_LOADING_SETTINGS for name, _value in _ssh_settings(args)):
        return False
    if any(re.fullmatch(r"-[A-Za-z]*I.*", arg) for arg in args):
        return False
    index: int = 0
    while index < len(args):
        if not args[index].startswith("-"):
            return False
        index += 2 if args[index] in _SSH_VALUES else 1
    return True


def _handed_runs(given: str, findings: list[Finding], scope: ShellScope) -> list[Finding]:
    """``findings`` for a line ``given`` that another program runs (item 4109): as :func:`_handed`, and at least
    the running of a program, marked carried, when a shell given its own words only reads (``sh -c id`` is not
    harmless because ``id`` is). A harmless value, and a plain read-only command, keep their findings: harmless
    only means no extra finding is added, never that ``findings`` are dropped, and what it reaches (``open
    ~/.ssh/id_rsa``) stays marked."""
    given = _as_code(given)
    if _harmless_handed(given, scope):
        return _handed_risky(given, findings)
    marked: list[Finding] = _handed(given, findings)
    if any(found.risk != "safe" for found in marked):
        return marked
    run, _ = _run_by_wrappers(_plain(_split_words(given.strip().lstrip("|")) or []), scope)
    # ``_run_by_wrappers`` stops at an ``env`` given a string to split, which may start one too.
    shell: bool = bool(run) and _program(run[0]) in (_SHELLS | {"env"})
    if not shell and not any(char in given for char in ";&|<>`") and "$(" not in given:
        return findings
    return [_marked(_finding("low", (), f"runs {given.strip()}"), given)]


def _handed_risky(given: str, findings: list[Finding]) -> list[Finding]:
    """As :func:`_handed`, for a command that is there to run another (``env``, ``uv run``) and for an option that may
    hold no command line at all: only the findings with flags or of high risk are marked, so that a rule for ``uv run``
    lets ``uv run pytest`` through under every preset."""
    return [_marked(found, given) if found.flags or found.risk == "high" else found for found in findings]


def _unknown(reason: str) -> Finding:
    """Code the guard cannot read, judged as the worst it could be: a destructive step outside the workspace, which
    every preset asks about, that may fetch anything."""
    return _unread("destructive", "outside_workspace", reason=reason)


def _unread(*flags: Flag, reason: str) -> Finding:
    return _fetching("high", flags, reason).model_copy(update={"unread": True})


def _document_text(document: tuple[str, bool]) -> tuple[str, _Filled]:
    """A here-document's body as a text a command is given: filled in when its delimiter lets it expand."""
    return document[0], "body" if document[1] else ""


def _all_filled(texts: list[tuple[str, _Filled]]) -> _Filled:
    """What the outer shell did to ``texts`` read as one: filled in only when each is, and a body when any is one."""
    facts: list[_Filled] = [filled for _text, filled in texts]
    return "" if "" in facts else "body" if "body" in facts else "word"


def _given_text(text: str, outer_filled: _Filled) -> _Input:
    return _Input(text=text, paths=tuple(text.split()) or (_SUBSTITUTED,), outer_filled=outer_filled, supplied=True)


# ---------- reading the line ----------


def _escaped_blank(text: str, index: int) -> bool:
    """Whether the blank at ``index`` is escaped (an odd number of backslashes before it), so it is a letter of its
    word and what follows it is still in that word (item 4073: ``echo \\ #`` prints `` #``)."""
    slashes: int = 0
    while index - slashes - 1 >= 0 and text[index - slashes - 1] == "\\":
        slashes += 1
    return slashes % 2 == 1


def _reserved_word(text: str, index: int, word: str, ends: tuple[str, ...]) -> bool:
    """Whether the word ``word`` starts at ``index`` of ``text``, after a blank or an operator and followed by one of
    ``ends``; :func:`_command_starts` tells whether it is a reserved word there."""
    before: str = text[index - 1 : index]
    after: str = text[index + len(word) : index + len(word) + 1]
    attached: bool = before in (" ", "\t") and _escaped_blank(text, index - 1)
    return text.startswith(word, index) and before in _COMMAND_START and not attached and after in ends


def _command_starts(text: str, start: int, index: int, patterns: Set[int]) -> bool:
    """Whether a command begins at ``index`` of ``text``, a substitution's body from ``start``, so that a reserved word
    there is one (in ``$(echo case x)`` it is a word ``echo`` prints): at the body's start, after an operator, a
    newline, a ``(`` or the ``)`` that ends a case pattern (``patterns``), or after a reserved word a command follows,
    blanks between."""
    before: str = text[start:index].rstrip(" \t")
    if not before or before[-1] in _OPENS_COMMAND or start + len(before) - 1 in patterns:
        return True
    return before.split()[-1] in _BEFORE_COMMAND


def _closing_paren(text: str, start: int) -> int:
    """The index of the ``)`` that closes a ``(`` opened just before ``start``, past quotes, nested parentheses and the
    patterns of a ``case`` (in ``$(case x in x) rm ;; esac)`` the first ``)`` ends a pattern, and the substitution
    goes on to its ``esac``); the end of ``text`` when it never closes. The shell reads the body as commands, so a
    comment runs to its line's end, a here-document's body to its delimiter line and a ``$'...'`` string past its
    escaped quotes, and a ``)`` in any of them ends nothing (K1-02: ``$(true # )'`` went on, and the quote that the
    guard took to open after it hid the commands of the next lines)."""
    depth: int = 1
    # The depth each ``case`` not yet ended by its ``esac`` stands at: a ``)`` there ends one of its patterns.
    cases: list[int] = []
    patterns: set[int] = set()
    # The here-documents whose bodies start after the next newline: each delimiter and whether tabs are stripped.
    documents: list[tuple[str, bool]] = []
    quote: str | None = None
    index: int = start
    while index < len(text):
        char: str = text[index]
        if quote == "'":
            quote = None if char == "'" else quote
        elif char == "\\":
            index += 1
        elif quote == '"':
            quote = None if char == '"' else quote
        elif text.startswith("$'", index):
            index += 2
            while index < len(text) and text[index] != "'":
                index += 2 if text[index] == "\\" else 1
        elif char in ("'", '"'):
            quote = char
        elif char == "#" and (
            index == start
            or (text[index - 1] in _WORD_BREAKS and not (text[index - 1] in " \t" and _escaped_blank(text, index - 1)))
        ):
            newline: int = text.find("\n", index)
            index = len(text) if newline == -1 else newline
            continue
        elif (operator := _heredoc(text, index)) is not None:
            end, delimiter, strip, _ = operator
            documents.append((delimiter, strip))
            index = end
            continue
        elif char == "\n" and documents:
            index += 1
            for delimiter, strip in documents:
                index = _document(text, index, delimiter, strip)[1]
            documents = []
            continue
        elif char == "(":
            depth += 1
        elif char == ")" and cases and cases[-1] == depth:
            patterns.add(index)
        elif char == ")":
            depth -= 1
            if depth == 0:
                return index
        elif _reserved_word(text, index, "case", _CASE_ENDS) and _command_starts(text, start, index, patterns):
            cases.append(depth)
        elif (
            _reserved_word(text, index, "esac", _ESAC_ENDS) and cases and _command_starts(text, start, index, patterns)
        ):
            cases.pop()
        index += 1
    return len(text)


def _closing_backtick(text: str, start: int) -> int:
    """The index of the backtick that closes one opened just before ``start``; the end of ``text`` when none does."""
    index: int = start
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == "`":
            return index
        index += 1
    return len(text)


def ansi_c_text(body: str) -> str:
    """What the shell makes of the inside of a ``$'...'`` string."""
    return _ANSI_C.sub(_ansi_escape, body)


def _ansi_escape(match: re.Match[str]) -> str:
    """One backslash escape of a ``$'...'`` string, resolved as the shell resolves it."""
    code: str = match.group(1)
    if code[0] in "xuU" and len(code) > 1:
        return chr(min(int(code[1:], 16), 0x10FFFF))
    if code[0] in "01234567":
        return chr(int(code, 8))
    if code[0] == "c" and len(code) > 1:
        return chr(ord(code[1]) & 0x1F)
    return _ANSI_ESCAPES.get(code, f"\\{code}")


def _substitutions(text: str) -> list[str]:
    """The commands substituted into free text (a here-document's body, an arithmetic expression): every ``$(...)``
    and backtick, quotes or not, since the body's quotes are only characters."""
    found: list[str] = []
    index: int = 0
    while index < len(text):
        if text.startswith("$(", index):
            end: int = _closing_paren(text, index + 2)
            body: str = text[index + 2 : end]
            found.extend(_substitutions(body) if body.startswith("(") and body.endswith(")") else [body])
            index = end + 1
        elif text[index] == "`":
            end = _closing_backtick(text, index + 1)
            found.append(text[index + 1 : end])
            index = end + 1
        else:
            index += 1
    return found


def _subscript_bodies(word: str) -> list[str]:
    """The commands substituted inside ``[...]`` of ``word``, evaluated later by a builtin or assignment that
    takes the word as a name (item 4073); each body whole, judged as its own line."""
    bodies: list[str] = []
    depth: int = 0
    index: int = 0
    while index < len(word):
        if depth and (word[index : index + 2] in ("$(", _LITERAL_DOLLAR + "(") or word[index] == "`"):
            end: int = _closing_paren(word, index + 2) if word[index] != "`" else _closing_backtick(word, index + 1)
            bodies.append(word[index + (1 if word[index] == "`" else 2) : end])
            index = end + 1
        else:
            depth = max(0, depth + (word[index] == "[") - (word[index] == "]"))
            index += 1
    return bodies


def _heredoc(command: str, index: int) -> tuple[int, str, bool, bool] | None:
    """A here-document operator at ``index`` (``<<`` or ``<<-``, not the ``<<<`` of a here-string): where its
    delimiter word ends, the delimiter as the shell compares it (its quotes removed), whether tabs are stripped from
    the body, and whether the body expands (no part of the delimiter was quoted). None when there is no such
    operator."""
    if not command.startswith("<<", index) or command.startswith("<<<", index):
        return None
    at: int = index + 2
    strip: bool = command.startswith("-", at)
    at += 1 if strip else 0
    while at < len(command) and command[at] in " \t":
        at += 1
    word: list[str] = []
    quoted: bool = False
    while at < len(command) and command[at] not in _WORD_BREAKS:
        char: str = command[at]
        if char in ("'", '"'):
            end: int = command.find(char, at + 1)
            end = len(command) if end == -1 else end
            word.append(command[at + 1 : end])
            quoted = True
            at = end + 1
        elif char == "\\":
            word.append(command[at + 1 : at + 2])
            quoted = True
            at += 2
        else:
            word.append(char)
            at += 1
    if not word:
        return None
    return at, "".join(word), strip, not quoted


def _document(command: str, start: int, delimiter: str, strip: bool) -> tuple[list[str], int]:
    """The lines of a here-document's body from ``start`` up to its delimiter line, and where the text goes on after
    it: the end of ``command`` when the delimiter never comes, as in the shell."""
    lines: list[str] = []
    index: int = start
    while index < len(command):
        newline: int = command.find("\n", index)
        end: int = len(command) if newline == -1 else newline
        line: str = command[index:end]
        index = len(command) if newline == -1 else newline + 1
        if (line.lstrip("\t") if strip else line) == delimiter:
            return lines, index
        lines.append(line)
    return lines, index


def _last_word(out: list[str]) -> str:
    """The word :func:`_read` is writing: its text since the last blank or operator."""
    text: str = "".join(out)
    return text[max(text.rfind(char) for char in _WORD_BREAKS) + 1 :]


def _open_variable(out: list[str]) -> int | None:
    """Where the ``$`` of a variable named without braces stands when :func:`_read`'s text ends with it (``$K``), so
    that a quote or an escape after it can end the name: the shell reads ``$K'sh'`` as ``K``'s value and ``sh``, and
    once the quotes are gone the words would say ``$Ksh`` (item 1250). None when the text does not end so."""
    index: int = len(out) - 1
    while index >= 0 and len(out[index]) == 1 and (out[index].isalnum() or out[index] == "_"):
        index -= 1
    named: bool = index < len(out) - 1 and not out[index + 1].isdigit()
    return index if index >= 0 and out[index] == "$" and named else None


def _end_variable(out: list[str]) -> None:
    """Brace the variable :func:`_read`'s text ends with (``$K`` becomes ``${K}``), before a quote or an escape that
    the shell reads as the end of its name."""
    at: int | None = _open_variable(out)
    if at is not None:
        out[at] = "${"
        out.append("}")


@dataclass(frozen=True, slots=True)
class _ReadPiece:
    """One word fragment and what reading it contributes. None for text means emit no fragment."""

    end: int
    text: str | None
    quote: str | None = None
    ends_variable: bool = False
    substituted: tuple[str, ...] = ()
    hidden: tuple[str, ...] = ()
    unclosed: bool = False
    arithmetic_until: int = -1
    arithmetic_body: str | None = None
    array_values: str | None = None
    attached: bool | None = None  # a word is being written after this piece, where its text does not say (4073)
    process: bool = False  # a process substitution read from, ``<(...)`` or ``=(...)`` (4073)


def _escaped_piece(command: str, index: int, quote: str | None) -> _ReadPiece:
    escaped: str = command[index + 1 : index + 2]
    if escaped == "\n":
        return _ReadPiece(index + 2, None, quote)
    following: str = command[index + 2 : index + 3]
    if escaped == "$" and (following in ("{", "(") or following.isalpha() or following == "_"):
        return _ReadPiece(index + 2, _LITERAL_DOLLAR, quote, ends_variable=True, attached=True)
    if quote == '"' and escaped in ("$", "`"):
        # The shell takes the backslash away here: a shell the word is handed to as code expands what stands after it.
        shown: str = _LITERAL_DOLLAR if escaped == "$" else escaped.translate(_HIDE_OPERATORS)
        return _ReadPiece(index + 2, shown, quote, ends_variable=True, attached=True)
    if quote == '"':
        return _ReadPiece(index + 2, "\\" + escaped.translate(_HIDE_OPERATORS), quote, attached=True)
    if escaped != "" and escaped in _OPERATOR_CHARS:
        return _ReadPiece(index + 2, escaped.translate(_HIDE_OPERATORS), attached=True)
    return _ReadPiece(index + 2, command[index : index + 2], ends_variable=True, attached=True)


def _substitution_piece(command: str, index: int, quote: str | None) -> _ReadPiece:
    char: str = command[index]
    start: int = index + (1 if char == "`" else 2)
    end: int = _closing_backtick(command, start) if char == "`" else _closing_paren(command, start)
    body: str = command[start:end]
    if char == "$" and body.startswith("(") and body.endswith(")"):
        return _ReadPiece(end + 1, "0", quote, arithmetic_body=body, unclosed=end == len(command))
    text: str = _TEMP_STAND_IN if char in "$`" and _MKTEMP.fullmatch(body) else _SUBSTITUTED
    return _ReadPiece(end + 1, text, quote, substituted=(body,), unclosed=end == len(command), process=char in "<=")


def _ansi_piece(command: str, index: int) -> _ReadPiece:
    end: int = index + 2
    while end < len(command) and command[end] != "'":
        end += 2 if command[end] == "\\" else 1
    text: str = shlex.quote(re.sub(r"\$(?=[{(\w])", _LITERAL_DOLLAR, ansi_c_text(command[index + 2 : end])))
    return _ReadPiece(end + 1, text.translate(_HIDE_OPERATORS))


def _word_piece(command: str, index: int, quote: str | None, attached: bool) -> _ReadPiece | None:
    char: str = command[index]
    if quote == "'":
        following: str = command[index + 1 : index + 2]
        literal: bool = char == "$" and (following in ("{", "(") or following.isalpha() or following == "_")
        shown: str = _LITERAL_DOLLAR if literal else char.translate(_HIDE_OPERATORS)
        return _ReadPiece(index + 1, shown, None if char == quote else quote)
    if char == "\\":
        return _escaped_piece(command, index, quote)
    if (
        char == "`"
        or command.startswith("$(", index)
        or (quote is None and command.startswith(("<(", ">("), index))
        or (quote is None and not attached and command.startswith("=(", index))
    ):
        return _substitution_piece(command, index, quote)
    if quote == '"':
        closes: bool = char == quote
        return _ReadPiece(index + 1, char.translate(_HIDE_OPERATORS), None if closes else quote, ends_variable=closes)
    if command.startswith("$'", index):
        return _ansi_piece(command, index)
    if char in ("'", '"'):
        return _ReadPiece(index + 1, char, char, ends_variable=True)
    return None


def _bare_piece(command: str, index: int, out: list[str], attached: bool, arithmetic_until: int) -> _ReadPiece | None:
    char: str = command[index]
    if index < arithmetic_until:
        return _ReadPiece(index + 1, char.translate(_HIDE_OPERATORS))
    if char.isdigit() and not attached and (digits := _FD_DIGITS.match(command, index)) is not None:
        # A descriptor number touching its redirect (``3<<<``) is part of it, not a word (item 4073).
        return _ReadPiece(digits.end(), digits.group(0) + _FD_MARK, attached=False)
    if char == "#" and not attached:
        newline: int = command.find("\n", index)
        return _ReadPiece(len(command) if newline == -1 else newline, None, attached=False)
    if command.startswith("((", index) and not attached:
        return _ReadPiece(index + 2, "((", arithmetic_until=_closing_paren(command, index + 1))
    if char == "(" and attached:
        if _ARRAY_ASSIGNMENT.fullmatch(_last_word(out)):
            # An array's values name no command; their substitutions and qualifiers still count.
            end: int = _closing_paren(command, index + 1)
            return _ReadPiece(end + 1, _SEVERAL, unclosed=end == len(command), array_values=command[index + 1 : end])
        close: int = command.find(")", index + 1)
        if out[-1][-1:] not in "$=" and close != -1 and _CODE_QUALIFIER.match(command, index, close + 1):
            end = _closing_paren(command, index + 1)
            return _ReadPiece(end + 1, None, hidden=(command[index + 1 : end],), attached=True)
    return None


def _attached_after(piece: _ReadPiece, attached: bool) -> bool:
    """Whether a word is being written after ``piece`` (item 4073)."""
    if piece.attached is not None:
        return piece.attached
    return piece.text[-1] not in _WORD_BREAKS if piece.text else attached


def _repeated_standin(piece: _ReadPiece, standins: int) -> tuple[bool, int]:
    """Whether ``piece`` is a substitution stand-in past the second of a run in one word, and the run's length
    after it: a run stands as two, however long it is (item 4073)."""
    if piece.text == _SUBSTITUTED and not piece.process:
        return standins >= 2, standins + 1
    return False, standins if not piece.text or piece.text in ("'", '"') else 0


def _piece_text(piece: _ReadPiece, process: list[tuple[str, str]]) -> str | None:
    """The text ``piece`` stands in the line as: a process substitution read from gets a stand-in of its own, so
    what reads it can be told from any other substitution (item 4073)."""
    if piece.process and piece.substituted:
        shown: str = f"{_SUBSTITUTED}process{len(process)}"
        process.append((shown, piece.substituted[0]))
        return shown
    return piece.text


def _read(command: str) -> _Reading:
    """``command`` read the way the shell reads it before it splits it into words (item 116).

    A ``#`` that starts a word comments out the rest of its line; a ``$'...'`` string is decoded and quoted again
    plainly; a backslash before a newline joins the lines; an unquoted newline separates commands; a quoted or escaped
    operator character is a letter of its word (``_LITERAL_OPERATORS``), as is one inside ``(( ))`` arithmetic. A
    here-document's body leaves the text for ``documents``; an unquoted delimiter's body still runs the substitutions it
    holds. Every ``$(...)``, backtick and process substitution outside single quotes is returned to be judged as a
    command of its own and stands in the text as a word only the running line knows (``_SUBSTITUTED``, or a temp path
    for a plain ``mktemp``); a ``$((...))`` stands as a number."""
    command = _as_code(command)  # here for every caller, as a text to read is code whoever hands it over
    out: list[str] = []
    substituted: list[str] = []
    process: list[tuple[str, str]] = []
    documents: list[tuple[str, bool]] = []
    hidden: list[str] = []
    pending: list[tuple[str, bool, bool]] = []
    quote: str | None = None
    arithmetic_until: int = -1
    unclosed: bool = False
    attached: bool = False
    standins: int = 0
    index: int = 0
    while index < len(command):
        char: str = command[index]
        piece: _ReadPiece | None = None
        if char in "'\"$`\\<>=#(\n0123456789":
            piece = _word_piece(command, index, quote, attached) or _bare_piece(
                command, index, out, attached, arithmetic_until
            )
        if piece is not None:
            if piece.ends_variable:
                _end_variable(out)
            # A run of substitutions in one word stands as two: one only the running line knows, and a second so
            # the word may still lead into a protected location as two do. Spelled out one by one, a backtick
            # 16,384 times made a word of 8,192 stand-ins to tokenize and judge (item 4073).
            repeated, standins = _repeated_standin(piece, standins if attached else 0)
            shown: str | None = _piece_text(piece, process)
            out.extend(() if shown is None or repeated else (shown,))
            substituted.extend(
                piece.substituted if piece.arithmetic_body is None else _substitutions(piece.arithmetic_body)
            )
            if piece.array_values is not None:
                values: _Reading = _read(piece.array_values)
                substituted.extend(values.substituted)
                hidden.extend(values.hidden)
                unclosed = unclosed or values.unclosed
            hidden.extend(piece.hidden)
            unclosed = unclosed or piece.unclosed
            arithmetic_until = max(arithmetic_until, piece.arithmetic_until)
            attached = _attached_after(piece, attached)
            quote, index = piece.quote, piece.end
        elif command.startswith("<<<", index):
            out.append("<<<")
            attached = False
            index += 3
        elif (operator := _heredoc(command, index)) is not None:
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
                lines, index = _document(command, index, delimiter, strip)
                body: str = "\n".join(lines)
                # The body stands as it is written, with whether it expands beside it: an unquoted delimiter's
                # names are filled in by this shell first, a quoted one's are the receiving program's (4182).
                documents.append((body, expands))
                substituted.extend(_substitutions(body) if expands else [])
            pending = []
        else:
            out.append(char.translate(_HIDE_OPERATORS) if quote is not None or index < arithmetic_until else char)
            attached = quote is not None or index < arithmetic_until or char not in _WORD_BREAKS
            standins = 0
            index += 1
    documents.extend(("", expands) for _delimiter, _strip, expands in pending)
    return _Reading(
        text="".join(out),
        substituted=tuple(substituted),
        documents=tuple(documents),
        hidden=tuple(hidden),
        unclosed=unclosed,
        process=tuple(process),
    )


def _tokenize(text: str) -> list[str] | None:
    """The words and operators of ``text`` (as :func:`_read` gives it), None when its quotes do not close. A run of
    operator characters is split into the shell's operators (``);`` is ``)`` and ``;``); zsh's ``>!`` is ``>|``."""
    lexer: shlex.shlex = shlex.shlex(_CLOBBER_BANG.sub("|", text), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens: list[str] = list(lexer)
    except ValueError:
        return None
    return [
        part
        for token in tokens
        for part in (
            _SHELL_OPERATOR.findall(token) if token and all(char in _OPERATOR_CHARS for char in token) else [token]
        )
    ]


def _without_patterns(tokens: list[str]) -> list[str]:
    """``tokens`` without the patterns of the arms of a ``case``, which name no command (``*)`` is no command named by
    a pattern): the words after its ``in`` and after each ``;;`` (``;&``, ``;;&``, ``;|``) up to the ``)`` that ends
    them, with the ``|`` between them. A ``case`` or ``esac`` is a reserved word only where a command begins."""
    kept: list[str] = []
    cases: int = 0
    header: bool = False
    pattern: bool = False
    starts: bool = True
    for token in tokens:
        if pattern and token == "esac":
            cases, pattern = cases - 1, False
        elif pattern:
            pattern = token != ")"
            starts = not pattern
            kept.extend([token] if not pattern else [])
            continue
        elif header and token == "in":
            header, pattern = False, True
        elif starts and token == "case":
            cases, header = cases + 1, True
        elif starts and token == "esac" and cases:
            cases -= 1
        elif cases and token in _ARM_ENDS:
            pattern = True
        kept.append(token)
        starts = token in _OPERATORS or (starts and token in _BEFORE_COMMAND)
    return kept


def _split_words(text: str) -> list[str] | None:
    try:
        return shlex.split(_as_code(text))
    except ValueError:
        return None


class _QuotedWord(str):
    """A word whose operator characters the line quotes (``grep -F ">" notes.txt``): never a redirect or an operator,
    though it reads as one once they are given back (item 3844)."""

    __slots__ = ()


def _shown(token: str) -> str:
    """``token`` with its quoted operator characters given back, told apart from an operator of the line."""
    shown: str = token.translate(_SHOW_OPERATORS)
    return token if shown == token else _QuotedWord(shown)


def _commands(tokens: list[str]) -> list[tuple[str, list[str]]]:
    """The simple commands of ``tokens``, each with the operator before it. An operator with no command before
    the next keeps its place: a newline or comment after ``|``/``&&``/``||`` continues it (item 4073), and a
    group opened after one keeps both (``|{``)."""
    commands: list[tuple[str, list[str]]] = []
    current: list[str] = []
    operator: str = ""
    for token in tokens:
        if token in _OPERATORS:
            if current:
                commands.append((operator, current))
                current, operator = [], token
            elif token in ("|", "|&", "&&", "||") or token in _ARM_ENDS:
                operator = token
            elif token in ("{", "("):
                operator = operator + token if operator in ("|", "|&", "&&", "||") else token
            elif token == ";" and operator in ("|", "|&", "&&", "||"):
                pass  # the newline after a pipe or a connector, or the end of a comment there
            else:
                operator = token
        else:
            current.append(_shown(token))
    if current:
        commands.append((operator, current))
    return commands


def _is_redirect(token: str) -> bool:
    if isinstance(token, _QuotedWord):
        return False
    return token != "" and all(char in "<>&|" for char in token) and token not in _OPERATORS


def _descriptor(token: str) -> str | None:
    """The descriptor ``token`` names before a redirect, by number (``3<<<``) or by the variable the shell
    opens it into (``{fd}<<<``, read back as ``<&$fd``); None for a word."""
    if token.endswith(_FD_MARK) and (number := _number(token[:-1])) is not None:
        return str(number)
    named: re.Match[str] | None = re.fullmatch(r"\{([A-Za-z_][A-Za-z0-9_]*)\}", token)
    return named.group(1) if named is not None else None


def _split_redirects(
    words: list[str], documents: tuple[tuple[str, bool], ...]
) -> tuple[list[str], list[str], list[str], list[tuple[str, _Filled]], list[tuple[str, _Filled]]]:
    """Separate ``(words, output targets, those emptied first, texts on the standard input, texts on another
    descriptor)``. A text on another descriptor is not the standard input and does not replace it (item 4073).
    Each text carries whether the outer shell filled it in: a here-document body as its delimiter says, a
    here-string's word always, its quoted dollars standing marked (item 4182)."""
    plain: list[str] = []
    targets: list[str] = []
    emptied: list[str] = []
    texts: list[tuple[str, _Filled]] = []
    others: list[tuple[str, _Filled]] = []
    descriptor: str | None = None
    index: int = 0
    while index < len(words):
        token: str = words[index]
        if _is_redirect(token):
            operand: str = words[index + 1] if index + 1 < len(words) else ""
            document: re.Match[str] | None = _DOCUMENT.fullmatch(operand)
            given: list[tuple[str, _Filled]] = texts if descriptor in (None, "0") else others
            if (
                token == "<<"
                and document is not None
                and len(document.group(1)) < 10
                and int(document.group(1)) < len(documents)
            ):
                given.append(_document_text(documents[int(document.group(1))]))
            elif token == "<<<":
                given.append((operand, "word"))
            elif ">" in token and _number(operand) is None and operand not in ("-", ""):
                targets.append(operand)
                if token in _REPLACING_REDIRECTS:
                    emptied.append(operand)
            descriptor = None
            index += 2
            continue
        if (named := _descriptor(token)) is not None and index + 1 < len(words) and _is_redirect(words[index + 1]):
            descriptor = named
            index += 1
            continue
        plain.append(token)
        index += 1
    return plain, targets, emptied, texts, others


def _stdin_files(words: list[str]) -> list[str]:
    """The files ``words`` give on the standard input (``<``, ``<>``); one on another descriptor is not among them."""
    files: list[str] = []
    descriptor: str | None = None
    for index, token in enumerate(words):
        if _is_redirect(token):
            if token in ("<", "<>") and descriptor in (None, "0") and index + 1 < len(words):
                files.append(words[index + 1])
            descriptor = None
        elif (named := _descriptor(token)) is not None and index + 1 < len(words) and _is_redirect(words[index + 1]):
            descriptor = named
    return files


def _plain(words: list[str]) -> list[str]:
    """``words`` without the reserved words in front of the command: ``if``, ``then``, ``do``, ``!``, ``time``, a
    ``function`` keyword and its name, zsh's ``repeat`` and its count."""
    index: int = 0
    while index < len(words):
        if words[index] in _KEYWORDS:
            index += 1
        elif words[index] in ("function", "repeat"):
            index += 2
        else:
            break
    return words[index:]


def _options(args: list[str], valued: frozenset[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """The leading options of ``args``, each with its value ("" for a switch), and the words after them. ``valued``
    names the options that take a value: the next word, or the rest of the word (``-n10``, ``--signal=KILL``). A
    cluster of short switches (``-rf``) is split; ``--`` ends the options."""
    options: list[tuple[str, str]] = []
    index: int = 0
    while index < len(args):
        word: str = args[index]
        if word == "--":
            return options, args[index + 1 :]
        if not word.startswith("-") or word == "-":
            break
        name, equals, value = word.partition("=")
        if word.startswith("--") or word in valued:
            taken: bool = name in valued and not equals
            options.append((name, args[index + 1] if taken and index + 1 < len(args) else value))
            index += 2 if taken else 1
            continue
        for at in range(1, len(word)):
            short: str = f"-{word[at]}"
            if short in valued:
                rest: str = word[at + 1 :]
                options.append((short, rest or (args[index + 1] if index + 1 < len(args) else "")))
                index += 0 if rest else 1
                break
            options.append((short, ""))
        index += 1
    return options, args[index:]


def _option_values(args: list[str], short: str, long: str) -> list[str]:
    """The values given to one option anywhere among ``args``: ``-o out``, ``-oout``, ``-ro out``, ``--output out``
    or ``--output=out`` (``short`` is ``-o``, ``long`` is ``--output``; either may be "")."""
    values: list[str] = []
    for index, word in enumerate(args):
        following: str = args[index + 1] if index + 1 < len(args) else ""
        if long and word == long:
            values.append(following)
        elif long and word.startswith(f"{long}="):
            values.append(word[len(long) + 1 :])
        elif short and word.startswith("-") and not word.startswith("--") and short[1] in word[1:]:
            values.append(word[word.index(short[1], 1) + 1 :] or following)
    return values


def _program(word: str) -> str:
    """The name of the program ``word`` runs, as this Mac reads it: the last part of the word, in lower case. The
    default volume does not tell letter cases apart, so ``RM``, ``Rm`` and ``/bin/RM`` run ``rm`` and ``SUDO`` runs
    ``sudo``; a name is judged by its letters alone (item 538)."""
    return _unversioned(Path(word).name.casefold())


def _unversioned(name: str) -> str:
    """``name`` without the version a shell or an interpreter may carry in it (K1-04: ``perl5.34`` ships with macOS and
    runs ``perl``, ``python3.13`` runs ``python3``); any other name as it is (``md5`` is no ``md``)."""
    base: str = name
    while base and base not in _VERSIONED and base[-1] in "0123456789.":
        base = base[:-1]
    return base if base in _VERSIONED else name


# Item 788: a system tool's line is a read only when what it asks for is one of the reads below; any other verb or
# option, one Apple adds tomorrow included, is a change and asks. The lists name reads, never changes, so a change
# spelled in a way not listed asks rather than passing as a query.
_DISKUTIL_READS: frozenset[str] = frozenset(
    {
        "", "list", "info", "information", "activity", "listfilesystems", "verifyvolume", "verifydisk",
        "apfs list", "apfs listcryptousers", "apfs listsnapshots", "apfs listvolumegroups", "apfs listusers",
        "cs list", "cs info", "corestorage list", "corestorage info", "ar list", "appleraid list", "image info",
    }
)  # fmt: skip
# The verbs of diskutil that name a family whose own verb follows (``diskutil apfs list``).
_DISKUTIL_FAMILIES: frozenset[str] = frozenset({"apfs", "cs", "corestorage", "ar", "appleraid", "image"})
_DEFAULTS_READS: frozenset[str] = frozenset({"", "read", "read-type", "domains", "find", "help"})
# The options each system tool reads with; a line of one of these tools is a read when it gives at least one option and
# every option it gives is one of these (``networksetup -getinfo Wi-Fi``), and a change when any other is there
# (``networksetup -setwebproxy Wi-Fi status.example.com 80``, ``systemsetup -setremotelogin on -getremotelogin``).
_SYSTEM_READ_OPTIONS: dict[str, tuple[str, ...]] = {
    "networksetup": ("-get", "-list", "-print", "-version", "-help"),
    "systemsetup": ("-get", "-list", "-print", "-version", "-help"),
    "pmset": ("-g",),
    "scutil": ("--get", "--dns", "--proxy", "--nwi", "-r"),
    "spctl": (
        "--status",
        "--assess",
        "-a",
        "--type",
        "-t",
        "--verbose",
        "-v",
        "-vv",
        "-vvv",
        "-av",
        "-avv",
        "-avvv",
        "--raw",
        "--context",
        "--ignore-cache",
    ),
}
_TMUTIL_READS: frozenset[str] = frozenset(
    {
        "", "listbackups", "latestbackup", "destinationinfo", "status", "machinedirectory", "isexcluded", "compare",
        "calculatedrift", "uniquesize", "version", "help", "listlocalsnapshots", "listlocalsnapshotdates",
        "verifychecksums",
    }
)  # fmt: skip


# What a shell makes more words of before the tool sees them (``{-set…,x}``, a glob a file of the run's makes an
# option): a line that holds one is read as nothing it can be told to be (the security review of item 788).
_EXPANDS: re.Pattern[str] = re.compile(r"[{}*?\[\]]")


def _words(args: list[str]) -> list[str]:
    """The words of a line that are not options, in lower case (macOS's tools take their verbs in any case)."""
    return [arg.lower() for arg in args if not arg.startswith("-")]


def _assess_diskutil(args: list[str]) -> Finding:
    """diskutil reads with the verbs of :data:`_DISKUTIL_READS` (a family's verb read with its own, ``apfs list``); any
    other verb erases, partitions, deletes, overwrites, mounts or changes a disk, and asks (item 788: ``apfs
    deleteContainer`` and ``randomDisk`` passed as queries)."""
    words: list[str] = _words(args)
    verb: str = words[0] if words else ""
    if any(_EXPANDS.search(arg) for arg in args):
        verb = "a word the shell expands"
    if verb in _DISKUTIL_FAMILIES:
        verb = f"{verb} {words[1]}" if len(words) > 1 else verb
    if verb in _DISKUTIL_READS or verb in _DISKUTIL_FAMILIES:
        return _finding("safe", (), "diskutil query")
    return _finding("high", ("destructive", "system_settings"), f"diskutil {verb} changes disks")


def _assess_defaults(args: list[str]) -> Finding:
    """defaults reads with the verbs of :data:`_DEFAULTS_READS`; its verb comes after ``-currentHost`` or ``-host
    <name>``, which name whose preferences (item 788: ``defaults -currentHost write …`` passed as a read)."""
    rest: list[str] = list(args)
    while rest and rest[0] in ("-currentHost", "-host"):
        rest = rest[2:] if rest[0] == "-host" else rest[1:]
    verb: str = rest[0].lower() if rest else ""
    if any(_EXPANDS.search(arg) for arg in args):
        verb = "a word the shell expands"  # ``-host {localhost,write,…} read`` is a write (the review of item 788)
    if verb in _DEFAULTS_READS:
        return _finding("safe", (), "defaults read")
    return _finding("medium", ("system_settings",), f"defaults {verb} changes preferences")


# The read options that name a family, which a read option of it begins (``-getinfo``, ``-listallnetworkservices``,
# ``-printcommands``); every other read option is matched whole (the review of item 788: ``-av`` as a beginning took
# ``-avX`` too).
_READ_FAMILIES: tuple[str, ...] = ("-get", "-list", "-print")


def _reads_with(option: str, reads: tuple[str, ...]) -> bool:
    """Whether ``option`` is one of ``reads``: the same word, or a word that begins one of the families of
    :data:`_READ_FAMILIES` that ``reads`` names."""
    return option in reads or any(family in reads and option.startswith(family) for family in _READ_FAMILIES)


def _system_read(command: str, args: list[str]) -> bool:
    """Whether a line of a system tool only reads, by the exact shapes of its reads (the security review of item 788):
    ``csrutil status`` or ``csrutil authenticated-root status``; ``pmset -g`` and at most one word for what it shows;
    for the tools of :data:`_SYSTEM_READ_OPTIONS`, a first word that is one of its read options and no other option
    that is not, so that a verb a tool takes as a plain word (``pmset sleepnow``, ``spctl developer-mode``) is never
    beside a read; and no word a shell would make more of. The other tools never only read."""
    if any(_EXPANDS.search(arg) for arg in args):
        return False
    if command == "csrutil":
        return [arg.lower() for arg in args] in (["status"], ["authenticated-root", "status"])
    if command == "pmset":
        return 1 <= len(args) <= 2 and args[0] == "-g" and not any(arg.startswith("-") for arg in args[1:])
    reads: tuple[str, ...] | None = _SYSTEM_READ_OPTIONS.get(command)
    if reads is None or not args or not _reads_with(args[0], reads):
        return False
    if command == "spctl":
        # spctl takes its verbs as plain words too (``developer-mode``, ``kext-consent``): a plain word is a read only
        # as what ``--assess`` looks at, after it.
        assessing: bool = False
        for arg in args:
            if arg in ("--assess", "-a", "-av", "-avv", "-avvv"):
                assessing = True
            elif not arg.startswith("-") and not assessing:
                return False
    return all(_reads_with(arg, reads) for arg in args if arg.startswith("-"))


def _assess_tmutil(args: list[str]) -> Finding:
    """tmutil reads with the verbs of :data:`_TMUTIL_READS`; any other starts, stops, changes or deletes the owner's
    backups, and asks (item 788: ``tmutil disable`` and ``tmutil delete`` passed as a plain command)."""
    words: list[str] = _words(args)
    verb: str = words[0] if words else ""
    if any(_EXPANDS.search(arg) for arg in args):
        verb = "a word the shell expands"
    if verb in _TMUTIL_READS:
        return _finding("safe", (), "tmutil query")
    flags: tuple[Flag, ...] = (
        ("destructive", "system_settings")
        if verb.startswith(("delete", "thin", "disable", "remove"))
        else ("system_settings",)
    )
    return _finding("high", flags, f"tmutil {verb} changes backups")


def _positional(args: list[str]) -> list[str]:
    """Arguments that are not options; everything after ``--`` counts as positional."""
    positional: list[str] = []
    after_separator: bool = False
    for arg in args:
        if after_separator or not arg.startswith("-") or arg == "-":
            positional.append(arg)
        elif arg == "--":
            after_separator = True
    return positional


# ---------- where a word points ----------


def _held(name: str, scope: ShellScope) -> tuple[str, ...] | None:
    """The values a variable may hold: those the line gave it, the directories the line may be in for ``PWD``, a
    number for the shell's counters, else the daemon's environment; None when only the running line knows."""
    if name in scope.variables:
        return scope.variables[name]
    if name == "PWD":
        return tuple(str(cwd) for cwd in scope.cwds)
    if name in _NUMERIC_VARIABLES or name in "$!?#":
        return ("0",)
    if name in _RUNTIME_VARIABLES:
        return None
    value: str | None = os.environ.get(name)
    return None if value is None else (value,)


# More digits than a 64-bit number has, the longest a shell counts with; ``int`` refuses the longest a line can hold.
_MOST_DIGITS: int = 20


def _brace_choices(content: str) -> list[str] | None:
    """The words one brace group makes: a comma list, or a sequence ``{1..9}``, ``{a..z}`` (item 4073); None
    past :data:`_MOST_VALUES`, counted before any is spelled out, so ``{1..999999999}`` costs nothing. A number
    sequence past that is its first word and a digit pattern for the rest: every word it makes is digits (and a
    minus), so the pattern reaches a protected location exactly where one of them may, and ``{1..100}`` in a loop
    is read as the numbers it is instead of a word too many to judge."""
    if "," in content:
        return content.split(",")
    numbers: re.Match[str] | None = re.fullmatch(r"(-?\d+)\.\.(-?\d+)(?:\.\.(-?\d+))?", content)
    if numbers is not None:
        if any(len(part) > _MOST_DIGITS for part in numbers.groups() if part is not None):
            return [numbers.group(1), "[-0-9]*"]
        first, last = int(numbers.group(1)), int(numbers.group(2))
        step: int = abs(int(numbers.group(3))) if numbers.group(3) is not None else 1
        width: int = max(len(numbers.group(1)), len(numbers.group(2)))
        padded: bool = any(
            part.lstrip("-").startswith("0") and len(part.lstrip("-")) > 1 for part in numbers.groups()[:2]
        )

        def spelled(value: int) -> str:
            return f"{value:0{width}d}" if padded else str(value)

        if abs(last - first) // step + 1 > _MOST_VALUES:
            pattern: str = "[0-9]*" if min(first, last) >= 0 else "-[0-9]*" if max(first, last) < 0 else "[-0-9]*"
            return [spelled(first), pattern]
        sign: int = 1 if last >= first else -1
        return [spelled(value) for value in range(first, last + sign, sign * step)]
    first, last = ord(content[0]), ord(content[-1])
    if abs(last - first) + 1 > _MOST_VALUES:
        return None
    sign = 1 if last >= first else -1
    return [chr(value) for value in range(first, last + sign, sign)]


def _unbraced(values: list[str]) -> list[str] | None:
    """``values`` with their brace expansions spelled out; None when there are too many to judge."""
    done: list[str] = []
    pending: list[str] = list(values)
    while pending:
        value: str = pending.pop()
        match: re.Match[str] | None = _BRACES.search(value)
        choices: list[str] | None = _brace_choices(match.group(1)) if match is not None else []
        if match is None:
            done.append(value)
        elif choices is None:
            return None
        else:
            pending.extend(f"{value[: match.start()]}{choice}{value[match.end() :]}" for choice in choices)
        if len(done) + len(pending) > _MOST_VALUES:
            return None
    return done


def _brace_words(word: str) -> list[str]:
    """The words the shell makes of ``word``'s braces, in its order; past :data:`_MOST_VALUES`, one only the
    running line knows. Each word is expanded in place, so many groups are read once per group."""
    words: list[str] = [word]
    index: int = 0
    while index < len(words):
        match: re.Match[str] | None = _BRACES.search(words[index])
        if match is None:
            index += 1
            continue
        choices: list[str] | None = _brace_choices(match.group(1))
        if choices is None or len(words) + len(choices) - 1 > _MOST_VALUES:
            return [_SUBSTITUTED]
        words[index : index + 1] = [
            f"{words[index][: match.start()]}{choice}{words[index][match.end() :]}" for choice in choices
        ]
    return words


def _spelled_once(raw: str, scope: ShellScope, *, unbrace: bool = True) -> tuple[list[str] | None, bool]:
    """``raw`` with its variables put in once; a value still naming one is given back in the second reading. A line
    handed to a shell is spelled with its braces left in (``unbrace`` false): they are its words, not more lines
    (item 4152)."""
    pieces: list[tuple[str, ...]] = []
    last: int = 0
    unknown: bool = False
    for match in _VARIABLE.finditer(raw):
        held: tuple[str, ...] | None = _held(match.group(1) or match.group(2) or match.group(3), scope)
        unknown = unknown or held is None
        pieces.extend([(raw[last : match.start()],), (_OPAQUE,) if held is None else held])
        last = match.end()
    pieces.append((raw[last:],))
    values: list[str] = [""]
    for choices in pieces:
        values = [value + choice for value in values for choice in choices]
        if len(values) > _MOST_VALUES:
            return None, True
    spelled: list[str] | None = _unbraced(values) if unbrace else values
    if spelled is None:
        return None, True
    if unknown:
        return None, False
    expanded: list[str] = [tilded for value in spelled for tilded in _tilde(value, scope)]
    return (None if any("$" in value for value in expanded) and not scope.filled else expanded), False


def _spellings(raw: str, scope: ShellScope, *, unbrace: bool = True) -> tuple[list[str] | None, bool]:
    """:func:`_expansions` and whether it gave up for want of room: more spellings (variables, braces) than
    :data:`_MOST_VALUES`, as against a part only the running line knows, which is one opaque spelling and the rest
    is still counted. In the second reading a name in a value's own text is put in as it stands now, a few rounds; a
    value that cannot be settled so (one naming itself, ``d='$d/out'``) is dropped alone, and the variable's other
    values stand (item 4152)."""
    values, gave_up = _spelled_once(raw, scope, unbrace=unbrace)
    if values is None or not scope.filled:
        return values, gave_up
    for _ in range(8):
        if not any(_VARIABLE.search(value) and _SUBSTITUTED not in value for value in values):
            break
        refilled: list[str] = []
        for value in values:
            spelled = (
                [value]
                if _SUBSTITUTED in value or not _VARIABLE.search(value)
                else _spelled_once(value, scope, unbrace=unbrace)[0]
            )
            if spelled is not None:
                refilled.extend(spelled)
        if not refilled:
            return None, False
        if len(refilled) > _MOST_VALUES or sum(len(each) for each in refilled) > 16 * 1024:
            return None, True
        values = refilled
    tilded: list[str] = [each for value in values for each in _tilde(value, scope)]
    kept: list[str] = [value for value in tilded if "$" not in value or _SUBSTITUTED in value]
    return (kept or None), False


def _tilde(value: str, scope: ShellScope) -> list[str]:
    """``value`` with a leading ``~`` (alone or before ``/``) put as the shell puts it: the ``HOME`` the line set, each
    value it may hold, else the daemon's (item 1250: ``HOME+=/.ssh; cat ~/id_rsa`` reads ``~/.ssh/id_rsa``); a value
    only the running line knows keeps its ``$`` stand-in, so the word is one the guard cannot spell. ``~user`` is that
    account's home."""
    held: tuple[str, ...] | None = scope.variables.get("HOME")
    if held is None or not (value == "~" or value.startswith("~/")):
        return [os.path.expanduser(value)]
    return [home + value[1:] for home in held]


def _expansions(raw: str, scope: ShellScope) -> list[str] | None:
    """The values the word ``raw`` can take when it runs: its variables put in (every value each may hold, see
    :func:`_held`), its braces spelled out and a leading ``~`` expanded; None when part of it is only known then (a
    substitution, a variable nothing set, ``$1``, ``${x:-y}``) or there are too many to judge."""
    return _spellings(raw, scope)[0]


def _landed(scope: ShellScope, link: Path, target: Path, current: Path) -> Path:
    key: tuple[Path, Path, str] = (link, target, str(current)[len(str(link)) :])
    if key not in scope.landed:
        scope.landed[key] = kernel_path(Path(os.path.realpath(f"{target}{key[2]}")))
    return scope.landed[key]


def _through_links(path: Path, scope: ShellScope) -> Path:
    """``path`` with a link the line made in front of it replaced by where the link points, link after link."""
    current: Path = path
    for _ in range(8):
        found: tuple[Path, Path] | None = next(
            ((link, target) for link, target in scope.links if within(current, link)), None
        )
        if found is None:
            return current
        current = _landed(scope, *found, current)
    return current


def _located(value: str, cwd: Path, scope: ShellScope) -> Path:
    return _through_links(expand_path(value, cwd), scope)


def _located_many(value: str, cwd: Path, scope: ShellScope) -> list[Path]:
    """Where ``value`` may land: the one place :func:`_located` gives, and in the second reading the path itself
    and every target of every link in front of it (item 4152), past :data:`_MOST_PLACES` a protected location."""
    if not scope.filled:
        return [_located(value, cwd, scope)]
    seen: dict[Path, None] = {expand_path(value, cwd): None}
    queue: list[Path] = list(seen)
    for current in queue:  # places found are appended, and read in their turn
        for link, target in scope.links:
            if not within(current, link):
                continue
            landed: Path = _landed(scope, link, target, current)
            if landed in seen:
                continue
            if len(seen) >= _MOST_PLACES:
                return [*seen, scope.protected[0] if scope.protected else Path.home()]
            seen[landed] = None
            queue.append(landed)
    return list(seen)


def _class_of(path: Path, scope: ShellScope) -> PathClass:
    if path not in scope.classes:
        scope.classes[path] = _class_once(path, scope)
    return scope.classes[path]


def _class_once(path: Path, scope: ShellScope) -> PathClass:
    """The class of a resolved path. A glob is protected when it can reach a protected location, Dot's own when it can
    reach one of Dot's own folders, and is otherwise judged by the directory it starts from."""
    if not any(char in part for part in path.parts for char in _GLOB_CHARS):
        return classify_path(path, scope.workspace, scope.protected, scope.dot_paths)
    if glob_reaches_protected(path, scope.protected):
        return "protected"
    if glob_reaches_protected(path, scope.dot_paths):
        return "dot"
    static: list[str] = []
    for part in path.parts:
        if any(char in part for char in _GLOB_CHARS):
            break
        static.append(part)
    return classify_path(Path(*static), scope.workspace, scope.protected, scope.dot_paths)


def _path_classes(raw: str, scope: ShellScope) -> list[PathClass] | None:
    values: list[str] | None = _expansions(raw, scope)
    if values is None:
        return None
    return [_class_of(p, scope) for v in values for cwd in scope.cwds for p in _located_many(v, cwd, scope)]


def _path_class(raw: str, scope: ShellScope) -> PathClass:
    """The worst class ``raw`` can have from any directory the line may be in; a path only the running line knows
    counts as one in the home folder."""
    classes: list[PathClass] | None = _path_classes(raw, scope)
    return "home" if classes is None else _worst_class(classes)


def _reaches_protected(raw: str, scope: ShellScope) -> bool:
    """Whether ``raw`` can name a protected location. A part only the running line knows stands for the home folder,
    where the protected locations are (``${HOME%/}/.ssh``, ``$(echo ~)/.ssh``)."""
    classes: list[PathClass] | None = _path_classes(raw, scope)
    if classes is None:
        home: str = str(Path.home())
        classes = _path_classes(_UNKNOWN_EXPANSION.sub(lambda _: home, raw), scope)
    return classes is not None and "protected" in classes


def _known_paths(raws: list[str], scope: ShellScope) -> list[str]:
    """The paths ``raws`` name from each directory the line may be in, as far as the line shows them: a word only the
    running line knows names none, and neither does a terminal or ``/dev/null``."""
    return [
        str(place)
        for raw in raws
        if raw not in _QUIET_TARGETS
        for value in _expansions(raw, scope) or []
        for cwd in scope.cwds
        for place in _located_many(value, cwd, scope)
    ]


def _written_paths(command: str, args: list[str], scope: ShellScope) -> list[str]:
    """The files a command of ``_WRITERS`` changes or removes: what a copy or a move puts in place (in a folder it
    lands in, the file of each source's name), what a move takes away, every file ``tee`` and ``truncate`` name. A
    folder made, a file touched and a mode changed change no file's content."""
    if command in _MODE_WRITERS:
        return []
    words, folders = _target_folders(args) if command in _TARGET_FOLDER_COMMANDS else (args, [])
    operands: list[str] = _positional(words)
    if command not in _COPIES and command != "mv":
        return _known_paths(operands, scope)
    sources, destinations = (operands, folders) if folders else (operands[:-1], operands[-1:])
    landing: list[str] = [
        str(Path(place) / Path(source).name) if Path(place).is_dir() else place
        for place in _known_paths(destinations, scope)
        for source in sources
    ]
    return [*(_known_paths(sources, scope) if command == "mv" else []), *landing]


def _places(raw: str, scope: ShellScope) -> list[Path]:
    """The directories ``raw`` names from each directory the line may be in; the home folder stands for one only the
    running line knows."""
    values: list[str] | None = _expansions(raw, scope)
    if values is None:
        return [Path.home()]
    return [place for value in values for cwd in scope.cwds for place in _located_many(value, cwd, scope)]


# The builtins that move the line to the folder they are given: zsh's ``chdir`` is its ``cd``.
_CHANGES_FOLDER: frozenset[str] = frozenset({"cd", "chdir", "pushd"})
# ``CDPATH`` and the array zsh ties to it: ``cdpath=(~)`` sets both.
_CDPATH_NAMES: tuple[str, ...] = ("CDPATH", "cdpath")


def _cd_places(operands: list[str], scope: ShellScope) -> list[Path]:
    """The directories a ``cd`` or ``pushd`` given ``operands`` may move the line to (K1-03). No operand, or ``-``,
    goes home or back, which the home folder stands for. zsh's ``cd OLD NEW`` puts ``NEW`` in place of the first
    ``OLD`` in the current folder's path. A name that does not start with ``/``, ``./`` or ``../`` is also looked up
    under each folder ``CDPATH`` (or zsh's ``cdpath`` array) names, the daemon's or the line's; a folder only the
    running line knows (``cdpath=(~)``, whose values the guard does not keep) is the home folder, with the name under
    it. More operands, or a part only the running line knows, may go anywhere the home folder stands for. The home
    folder is the line's ``HOME`` when it sets one (item 1250)."""
    homes: list[Path] = _home_places(scope)
    if len(operands) == 2:
        olds: list[str] | None = _expansions(operands[0], scope)
        news: list[str] | None = _expansions(operands[1], scope)
        if olds is None or news is None:
            return homes
        return [
            Path(str(cwd).replace(old, new, 1))
            for cwd in scope.cwds
            for old in olds
            for new in news
            if old and old in str(cwd)
        ]
    if len(operands) != 1 or operands[0] == "-":
        return homes
    places: list[Path] = _places(operands[0], scope)
    if operands[0].startswith(("/", "./", "../", "~")) or operands[0] in (".", ".."):
        return places
    searched: list[str] = [value for name in _CDPATH_NAMES for value in _held(name, scope) or ()]
    if not searched:
        return places
    names: list[str] | None = _expansions(operands[0], scope)
    if names is None:
        return [*places, *homes]
    folders: list[Path] = [
        expand_path(folder, home) if "$" not in folder else home
        for value in searched
        for folder in value.split(":")
        if folder
        for home in homes
    ]
    return [*places, *(expand_path(name, folder) for folder in folders for name in names)]


def _home_places(scope: ShellScope) -> list[Path]:
    """The home folders ``~`` and a bare ``cd`` may stand for: the values the line gave ``HOME``, else the daemon's;
    one only the running line knows is the daemon's home."""
    held: tuple[str, ...] = scope.variables.get("HOME", ())
    known: list[Path] = [Path(value) for value in held if "$" not in value and value.startswith("/")]
    return known if known and len(known) == len(held) else [*known, Path.home()]


def _with_places(scope: ShellScope, places: list[Path]) -> ShellScope:
    """``scope`` in ``places``; past ``_MOST_PLACES`` the home folder stands for the rest, so a read there is no
    secret and a delete or a write still asks (plain ``cd``s in a row double the places; item 4152). In the second
    reading a protected or Dot place among them is kept, wherever it stood, so the rest never pushes one out; the
    first reading keeps the places it always kept, so nothing it showed is lost to the keeping."""
    cwds: tuple[Path, ...] = tuple(dict.fromkeys(places))
    if len(cwds) > _MOST_PLACES:
        kept: list[Path] = []
        if scope.filled:
            for locations in (scope.protected, scope.dot_paths):
                found: Path | None = next(
                    (place for place in cwds if any(within(place, location) for location in locations)), None
                )
                if found is not None and found not in kept:
                    kept.append(found)
        kept.extend(place for place in cwds if place not in kept)
        cwds = (*kept[: _MOST_PLACES - 1], Path.home())
    return replace(scope, cwds=cwds)


def _worst_class(classes: list[PathClass]) -> PathClass:
    order: tuple[PathClass, ...] = ("workspace", "temp", "home", "system", "dot", "protected")
    return max(classes, key=order.index) if classes else "workspace"


def _cwd_class(scope: ShellScope) -> PathClass:
    return _worst_class([classify_path(cwd, scope.workspace, scope.protected, scope.dot_paths) for cwd in scope.cwds])


# ---------- what the line sets up ----------


def _kept_values(held: tuple[str, ...]) -> tuple[str, ...]:
    """The values a variable may hold; past the most Dot judges, a stand-in, of several words if one of them is."""
    if len(held) <= _MOST_VALUES:
        return held
    return (_SEVERAL if any(_SEVERAL in value for value in held) else _SUBSTITUTED,)


def _code_text(raw: str) -> bool:
    """Whether ``raw`` may be text a later ``eval`` runs, its names put in only then (``x='cd$e'``; item 4152)."""
    return bool(_VARIABLE.search(raw))


def _assigned(scope: ShellScope, name: str, raws: list[str]) -> ShellScope:
    """``scope`` with ``name`` also holding the values of ``raws`` (as :func:`_expansions` gives them, a stand-in for
    one only the running line knows); a variable keeps every value the line gave it. What it holds may be run as code
    later (``eval $x``), so the raw text of a value whose dollar the line quoted is kept too; one the shell expands
    is settled where it is set (``d=$d/out``; item 4152). In the second reading the raw text stands alone, without
    the expansion of it beside it as another value it may hold: a name in it is put in where the text is used
    (:func:`_spellings`), with every value it may hold by then, and the two together made each use of the variable
    choose between the text and its expansion afresh (``a='eval $b; eval $b'`` nested, item 4152)."""
    values: list[str] = []
    for given in raws:
        raw: str = _as_code(given)
        if _LITERAL_DOLLAR in given:
            _respell(scope)
            if scope.filled:
                values.append(raw)
                continue
        values.extend(_expansions(raw, scope) or [_SEVERAL if _SEVERAL in raw else _SUBSTITUTED])
    held: tuple[str, ...] = tuple(dict.fromkeys([*scope.variables.get(name, ()), *values]))
    return replace(scope, variables={**scope.variables, name: _kept_values(held)})


def _appended(scope: ShellScope, name: str, raw: str) -> ShellScope:
    """``scope`` after ``name+=raw``, which zsh and bash read as the old value with ``raw`` added at its end (K1-01:
    ``K=~/.s; K+=sh`` holds ``~/.ssh``, not ``~/.s`` or ``sh``): every value ``name`` may hold joined with every value
    of ``raw``, the old values kept too. A variable nothing set holds what the daemon's environment gives it, else a
    part only the running line knows."""
    given: str = raw
    raw = _as_code(raw)
    before: tuple[str, ...] = _held(name, scope) or (_SUBSTITUTED,)
    added: list[str] = _expansions(raw, scope) or [_SEVERAL if _SEVERAL in raw else _SUBSTITUTED]
    joined: list[str] = [old + new for old in before for new in added]
    # As in ``_assigned``: only a quoted dollar waits for an ``eval``. Where the old value is the code text and the
    # appended part was settled where it stands, the joined code text holds that settled part, not its raw names.
    code_old: list[str] = [old for old in before if _code_text(old) and _SUBSTITUTED not in old]
    if _LITERAL_DOLLAR in given or code_old:
        _respell(scope)
        if scope.filled:
            # As in ``_assigned``, the joined code text stands alone for the values it is joined from: their
            # expansions are read where the text is used, not kept beside it as values it may also hold.
            joined = (
                [old + raw for old in before]
                if _LITERAL_DOLLAR in given
                else [old + new for old in before if old not in code_old for new in added]
                + [old + new for old in code_old for new in added]
            )
    held: tuple[str, ...] = tuple(dict.fromkeys([*scope.variables.get(name, ()), *joined]))
    return replace(scope, variables={**scope.variables, name: _kept_values(held)})


def _assign_words(scope: ShellScope, words: list[str]) -> ShellScope:
    """``scope`` after the assignments ``words``: a plain one adds a value, an append (``+=``) joins one to the values
    held, and one to an element of an array (``arr[1]=x``) leaves the whole variable to the running line."""
    current: ShellScope = scope
    for word in words:
        assignment: re.Match[str] | None = _ENV_ASSIGNMENT.fullmatch(word)
        if assignment is None:
            continue
        name: str = assignment.group(1)
        operator: str = word[len(name) : assignment.start(2)]
        if operator.startswith("["):
            current = _assigned(current, name, [_SEVERAL])
        elif operator == "+=":
            current = _appended(current, name, assignment.group(2))
        else:
            current = _assigned(current, name, [assignment.group(2)])
    return current


def _linked(scope: ShellScope, args: list[str]) -> ShellScope:
    """``scope`` with the symbolic links an ``ln -s`` makes (``ln -s target``, ``ln -s target link``, ``ln -s target...
    dir``); a link into an existing directory is made inside it."""
    options, operands = _options(args, frozenset({"-t", "-S", "--target-directory", "--suffix"}))
    if not any(name in ("-s", "--symbolic") for name, _ in options) or not operands:
        return scope
    folder: str | None = next((value for name, value in options if name in ("-t", "--target-directory")), None)
    if folder is not None:
        pairs: list[tuple[str, str]] = [(target, f"{folder}/{Path(target).name}") for target in operands]
    elif len(operands) == 1:
        pairs = [(operands[0], Path(operands[0]).name)]
    elif len(operands) == 2:
        pairs = [(operands[0], operands[1])]
    else:
        pairs = [(target, f"{operands[-1]}/{Path(target).name}") for target in operands[:-1]]
    made: list[tuple[Path, Path]] = []
    for target, link in pairs:
        values: list[str] | None = _expansions(target, scope)
        if values is None or len(set(values)) > 1:
            _respell(scope)  # the link may point at each value (item 4152)
        named: list[str] | None = _expansions(link, scope)
        itself: list[Path] = [expand_path(value, cwd) for value in named or [] for cwd in scope.cwds]
        taken: bool = any(place == link for place in itself for link, _ in scope.links)
        if taken and not any(name in ("-f", "--force") for name, _ in options):
            _respell(scope)  # a name already taken: this ``ln`` may have failed (item 4152)
        places: list[Path] = (
            [Path.home()]
            if named is None
            else [place for v in named for cwd in scope.cwds for place in _located_many(v, cwd, scope)]
        )
        for place in places:
            where: Path = place / Path(target).name if place.is_dir() and not place.is_symlink() else place
            made.extend((where, expand_path(value, where.parent)) for value in (values or [str(Path.home())]))
    fresh: list[tuple[Path, Path]] = [pair for pair in dict.fromkeys(made) if pair not in scope.links]
    return replace(scope, links=(*scope.links, *fresh)) if fresh else scope


def _past_modifiers(words: list[str]) -> list[str]:
    """``words`` past the precommand modifiers in front of a builtin (``builtin cd``, ``command -p cd``)."""
    rest: list[str] = words
    while rest and rest[0] in _BUILTIN_MODIFIERS:
        rest = rest[1:]
        while rest and rest[0].startswith("-") and rest[0] != "-":
            rest = rest[1:]
    return rest


def _eval_line(args: list[str]) -> str:
    """The line an ``eval`` of ``args`` runs, without the ``--`` bash passes over."""
    return " ".join(args[1:] if args[:1] == ["--"] else args)


def _line_scope(line: str, scope: ShellScope) -> ShellScope:
    """The scope ``line`` leaves when the shell runs it in place (``eval``): its simple commands in turn, as
    written and with what the outer shell filled in counting in its single quotes (item 4182), the two readings
    merged so neither loses a place or a value the other shows and neither is applied twice. A line that cannot
    be parsed may have moved anywhere, which the home folder stands for."""
    states: list[ShellScope] = []
    for reading in dict.fromkeys((line, _filled_in(line, 0, False))):
        tokens: list[str] | None = _tokenize(_read(reading).text)
        if tokens is None:
            return _with_places(scope, [*scope.cwds, Path.home()])
        state: ShellScope = scope
        for _, segment in _commands(tokens):
            words, _, _, _, _ = _split_redirects(segment, ())
            state = _next_scope(words, state)
            state = replace(state, written=_after_writing(segment, words, _NO_INPUT, [], state))
        states.append(state)
    return states[0] if len(states) == 1 else _merged_scope(states[0], [states[1]])


def _run_by_wrappers(words: list[str], scope: ShellScope) -> tuple[list[str], ShellScope]:
    """The command one simple command's ``words`` come to through the assignments, precommand modifiers and wrappers
    in front of it (``X=1 timeout 5 curl -o y.sh U``, ``env -C /tmp nice sh``), with its arguments, and the scope it
    runs in (``env -C`` moves it); a wrapper given a whole line (``watch``, ``env -S``) stands as the command, as only
    the line's own reading judges it. What a line fetches and what it feeds a shell are read through them (item 385)."""
    rest: list[str] = words
    here: ShellScope = scope
    while rest:
        while rest and _ENV_ASSIGNMENT.fullmatch(rest[0]):
            rest = rest[1:]
        rest = _past_modifiers(rest)
        if not rest:
            break
        command: str = _program(rest[0])
        if command not in _WRAPPERS:
            break
        options, after = _options(rest[1:], _WRAPPER_VALUES.get(command, frozenset()))
        if command == "watch" or (command == "env" and any(name in ("-S", "--split-string") for name, _ in options)):
            break
        if command == "env":
            places: list[str] = [value for name, value in options if name in ("-C", "--chdir")]
            if places:
                here = _with_places(here, _places(places[-1], here))
            if after[:1] == ["-"]:
                after = after[1:]
        rest = after[_WRAPPER_SKIPS.get(command, 0) :]
    return rest, here


def _filled_arrays(command: str, args: list[str]) -> list[str]:
    """The variables ``command`` may fill as arrays without a ``name=(...)``: ``read -A`` (``-a`` in bash) and its like,
    ``mapfile`` (``MAPFILE`` where it names none), and the two names ``typeset -T`` ties. A word that only may be such a
    name is taken for one, also behind the flag in one word (``-LAa``)."""
    names: list[str] = [part for arg in args if arg[:1] not in ("-", "+") for part in re.split(r"[=?]", arg)]
    flags: list[str] = [arg[1:] for arg in args if arg[:1] in ("-", "+")]
    if command in _DECLARERS:
        return names if any("T" in flag for flag in flags) else []
    if command in _ARRAY_READERS:
        return [*names, "MAPFILE"]
    glued: list[str] = [_ARRAY_FLAG.split(flag, maxsplit=1)[1] for flag in flags if _ARRAY_FLAG.search(flag)]
    return [*names, *glued] if command in _ARRAY_FILLERS and glued else []


def _with_filled_arrays(words: list[str], scope: ShellScope) -> ShellScope:
    """``scope`` after ``words``, a command that may stand behind assignments and modifiers (``IFS= command read``)."""
    rest: list[str] = words
    while rest and _ENV_ASSIGNMENT.fullmatch(rest[0]):
        rest = rest[1:]
    rest = _past_modifiers(rest)
    filled: ShellScope = scope
    for name in _filled_arrays(rest[0], rest[1:]) if rest else ():
        if _NAME.fullmatch(name):
            filled = _assigned(filled, name, [_SEVERAL])
    return filled


_PATH_NAMES: frozenset[str] = frozenset({"PATH", "path"})
_PARAMETER_SET: re.Pattern[str] = re.compile(r"\$\{(commands|PATH|path|dis_builtins)(?:\[[^\]]*\])?[^}]*=[^}]*\}")


def _marked_scope(words: list[str], scope: ShellScope) -> ShellScope:
    """``scope`` after ``words`` set zsh's name-to-program table or ``PATH``/``path`` in any form (item 4073).
    What the table then holds is not read: every later bare name is one the guard cannot know."""
    plain: list[str] = _plain(words)
    rest: list[str] = plain
    while rest and _ENV_ASSIGNMENT.fullmatch(rest[0]):
        rest = rest[1:]
    rest = _past_modifiers(rest)
    command: str = _program(rest[0]) if rest else ""
    assigned: list[str] = plain[: len(plain) - len(rest)]
    if command in _DECLARERS:
        assigned = [*assigned, *(word for word in rest[1:] if _ENV_ASSIGNMENT.fullmatch(word))]
    names: set[str] = {match.group(1) for word in assigned if (match := _ENV_ASSIGNMENT.fullmatch(word))}
    names.update(_filled_arrays(command, rest[1:]) if rest else [])
    if command == "hash" and "-d" not in rest[1:] and any("=" in word for word in rest[1:]):
        names.add("commands")
    names.update(match.group(1) for word in plain for match in _PARAMETER_SET.finditer(word))
    off: bool = "dis_builtins" in names or (command == "disable" and len(rest) > 1)
    off = off or (command == "enable" and "-n" in rest[1:])
    return replace(
        scope,
        remapped=scope.remapped or "commands" in names,
        path_set=scope.path_set or bool(names & _PATH_NAMES),
        builtins_off=scope.builtins_off or off,
    )


def _scope_run_in_place(words: list[str], scope: ShellScope) -> ShellScope:
    """The scope an ``eval``, a ``source`` or a ``.`` leaves. The text a ``source`` is given on its input may move
    anywhere, as a line that cannot be parsed may; a script file is not read."""
    if words[0] in ("source", "."):
        given: bool = any(_descriptor_file(word) or word == "/dev/stdin" for word in words[1:])
        return _with_places(scope, [*scope.cwds, Path.home()]) if given else scope
    line: str = _eval_line(words[1:])
    key: tuple[tuple[str, ...], tuple[object, ...]] | None = (tuple(words), _scope_key(scope)) if scope.filled else None
    if key is not None and key in scope.ran:
        return scope.ran[key]
    left: ShellScope = _line_scope(line, scope)
    spellings: list[str] = [spelled for spelled in _spellings(line, scope, unbrace=False)[0] or () if spelled != line]
    if spellings:
        _respell(scope)
    for spelled in spellings if scope.filled else ():
        left = _line_scope(spelled, left)
    if key is not None:
        scope.ran[key] = left
    return left


_STATE_COMMANDS: frozenset[str] = _CHANGES_FOLDER | _DECLARERS | frozenset(
    ("ln", "eval", "source", ".", "alias", "hash", "disable", "enable", "set", "unset", "read", "printf", "print",
     "let", "shift", "exec", "trap", "for", "select", "foreach", "popd")
)  # fmt: skip


def _merged_scope(base: ShellScope, others: list[ShellScope]) -> ShellScope:
    """``base`` with everything each of ``others`` may have set up beside it: every place, value, link and
    descriptor of each, for the readings of one line (items 4152, 4182)."""
    variables: dict[str, tuple[str, ...]] = dict(base.variables)
    descriptors: dict[str, tuple[_Source, ...]] = dict(base.descriptors)
    written: dict[Path, _Texts] = dict(base.written)
    for other in others:
        for name, held in other.variables.items():
            variables[name] = _kept_values(tuple(dict.fromkeys([*variables.get(name, ()), *held])))
        for name, sources in other.descriptors:
            descriptors[name] = tuple(dict.fromkeys([*descriptors.get(name, ()), *sources]))
        for path, texts in other.written:
            written[path] = tuple(dict.fromkeys([*written.get(path, ()), *texts]))[-_MOST_INPUTS:]
    merged: ShellScope = replace(
        base,
        variables=variables,
        descriptors=tuple(descriptors.items()),
        written=tuple(written.items()),
        replaced=tuple(gone for gone in base.replaced if all(gone in other.replaced for other in others)),
        links=tuple(dict.fromkeys([*base.links, *(link for other in others for link in other.links)])),
        downloaded=tuple(dict.fromkeys([*base.downloaded, *(path for other in others for path in other.downloaded)])),
        decoded=tuple(dict.fromkeys([*base.decoded, *(path for other in others for path in other.decoded)])),
        remapped=base.remapped or any(other.remapped for other in others),
        path_set=base.path_set or any(other.path_set for other in others),
        builtins_off=base.builtins_off or any(other.builtins_off for other in others),
    )
    return _with_places(merged, [*base.cwds, *(cwd for other in others for cwd in other.cwds)])


def _named_state(rest: list[str], assigned: ShellScope) -> ShellScope | None:
    """The scope ``rest`` leaves where a name may give a command that moves, links or sets (``c=cd; $c ~``)."""
    head: str = rest[0]
    braced: list[str] = _brace_words(head)
    names: list[str] | None = _expansions(head, assigned)
    # ``=ln`` runs the external ``ln`` and still makes the link; ``=cd`` cannot move this shell. A name holding
    # several words is one missing command in zsh, not the words, and an expanded word is no assignment.
    spellings: list[list[str]] = ([braced] if len(braced) > 1 else []) + ([[head[1:]]] if head == "=ln" else [])
    spellings += [[name] for name in names or [] if names != [head] and len(name.split()) == 1]
    state: list[list[str]] = [w for w in spellings if _program(w[0]) in _STATE_COMMANDS or w[0] == "."]
    if not state:
        return None
    _respell(assigned)
    if not assigned.filled:
        return None
    others: list[ShellScope] = [_next_scope([*words, *rest[1:]], assigned) for words in state[:_MOST_PLACES]]
    if len(state) > _MOST_PLACES:
        rest_place: Path = assigned.protected[0] if assigned.protected else Path.home()
        others.append(_with_places(assigned, [*assigned.cwds, rest_place]))
    return _merged_scope(assigned, others)


def _next_scope(words: list[str], scope: ShellScope) -> ShellScope:
    """The scope after one simple command: the directories a ``cd`` or ``pushd`` may have moved the line to, the
    values an assignment, ``export`` or ``for`` gave a variable, the links an ``ln -s`` made."""
    plain: list[str] = _plain(words)
    if not plain:
        return scope
    scope = _marked_scope(plain, _with_filled_arrays(plain, scope))
    if plain[0] in ("for", "select", "foreach"):
        if len(plain) < 2 or not _NAME.fullmatch(plain[1]):
            return scope
        return _assigned(scope, plain[1], plain[3:] if plain[2:3] == ["in"] else [_SUBSTITUTED])
    if plain[0] in _DECLARERS:
        return _assign_words(scope, plain[1:])
    count: int = len(list(takewhile(_ENV_ASSIGNMENT.fullmatch, plain)))
    assigned: ShellScope = _assign_words(scope, plain[:count])
    rest: list[str] = _past_modifiers(plain[count:])
    command: str = _program(rest[0]) if rest else ""
    if rest and (named := _named_state(rest, assigned)) is not None:
        return named
    if command == "eval" or rest[:1] in (["source"], ["."]):
        return _scope_run_in_place(rest, assigned)
    if command in _CHANGES_FOLDER:
        return _with_places(assigned, [*assigned.cwds, *_cd_places(_positional(rest[1:]), assigned)])
    if command == "ln":
        return _linked(assigned, rest[1:])
    run, where = _run_by_wrappers(rest, assigned)
    ran: str = _program(run[0]) if run else ""
    places: list[Path] = _fetched_places(ran, run[1:], where) or _located_all(
        _carried_download(ran, run[1:], where), where
    )
    if places:
        return replace(assigned, downloaded=(*assigned.downloaded, *places))
    return assigned


def _filter_reads_input(command: str, args: list[str], operands: list[str]) -> bool:
    """Whether a text filter reads its standard input: ``cat`` given no file but ``-``, ``sed`` given no file beside
    its script and not editing in place; ``tee`` and ``tr`` always do."""
    if command == "cat":
        return all(operand == "-" for operand in operands)
    if command == "sed":
        scripted: bool = any(arg.startswith(("-e", "-f")) or arg in {"--expression", "--file"} for arg in args)
        in_place: bool = any(arg.startswith(("-i", "--in-place")) for arg in args)
        return not in_place and len(operands) <= (0 if scripted else 1)
    return True


def _may_read_a_file(stage: list[str]) -> bool:
    """Whether ``stage`` may have a file as its standard input; naming that input itself (``< /dev/stdin``,
    ``<&0``) reads the pipe, so it is no file beside it (item 4249)."""
    return any(_STDIN_FILE.fullmatch(name) is None for name in _stdin_files(stage)) or any(
        token == "<&" and stage[index + 1 : index + 2] not in (["0"], ["-"]) for index, token in enumerate(stage)
    )


# Item 4249: what a stage writes into the pipe, by provenance: a shown text, a named script whole or with lines
# taken from it, or a part supplied unshown, which is unread. Only the plain forms below are read.


def _printed_text(command: str, args: list[str]) -> str | None:
    """What ``echo``/``printf`` prints (4249): echo as zsh reads it, ``\\n``/``\\t`` always and ``-E`` as written
    (another shell's echo is read the way that shows more); printf's plain text, ``\\n``, ``\\t``, ``%%``, ``%s``
    reused, ``-v`` none. Other escapes are unread."""
    if command == "echo":
        escapes, newline, index = True, True, 0
        while index < len(args) and re.fullmatch(r"-[neE]+", args[index]):
            for letter in args[index][1:]:
                escapes = letter == "e" or (escapes and letter != "E")
                newline = newline and letter != "n"
            index += 1
        text: str = " ".join(args[index + 1 :] if args[index : index + 1] == ["--"] else args[index:])
        if escapes:
            # A dollar or backtick beside an escape that is read may land where the outer shell's marking of it
            # no longer tells what the reading shell does with it; with no escape read, the text stands as written.
            if re.search(r"\\(?![nt])", text) or (("$" in text or "`" in text) and re.search(r"\\[nt]", text)):
                return None
            text = text.replace("\\n", "\n").replace("\\t", "\t")
        return text + ("\n" if newline else "")
    options, rest = _options(args, frozenset({"-v"}))
    if any(name == "-v" for name, _value in options):
        return ""
    if options or not rest:
        return None if options else ""
    form: str = rest[0]
    if "$" in form or "`" in form or re.search(r"%(?![s%])|\\(?![nt])", form):
        return None
    pieces, operands = re.split(r"(%s|%%|\\n|\\t)", form), rest[1:]
    count: int = pieces.count("%s")
    cycles: int = max(1, -(-len(operands) // count)) if count else 1
    if cycles * sum(len(piece) for piece in pieces if piece != "%s") + sum(map(len, operands)) > 64 * 1024:
        return None
    given, marks = iter([*operands, *([""] * count)]), {"%%": "%", "\\n": "\n", "\\t": "\t"}
    return "".join(next(given) if piece == "%s" else marks.get(piece, piece) for piece in pieces * cycles)


# A process substitution's stand-in and its body, by stand-in.
type _Process = tuple[tuple[str, str], ...]


def _combined(inputs: list[_Input], paths: tuple[str, ...], walked: tuple[str, ...]) -> _Input:
    """``inputs`` read as one: their shown texts in order, scripts, and unread/passed/supplied facts (4249). Each
    shown text is also an ``other``, judged on its own beside the joined one, which may not parse (4249)."""
    texts: list[tuple[str, _Filled]] = [(given.text, given.outer_filled) for given in inputs if given.text is not None]
    others: tuple[tuple[str, _Filled], ...] = tuple(
        dict.fromkeys([*(other for given in inputs for other in given.others), *(texts if len(texts) > 1 else ())])
    )
    return _Input(
        "\n".join(text for text, _filled in texts) if texts else None,
        paths,
        walked,
        any(given.rewritten for given in inputs),
        others,
        _all_filled(texts) if texts else "",
        any(given.supplied for given in inputs),
        tuple(dict.fromkeys(script for given in inputs for script in given.scripts)),
        any(given.unread for given in inputs),
        any(given.passed for given in inputs),
    )


def _stage_source(
    given: _Input,
    stage: list[str],
    documents: _Documents,
    scope: ShellScope,
    process: _Process,
    cache: dict[str, _Source],
) -> _Input:
    """What ``stage`` reads: the pipe and its redirects as one; the terminal's when given nothing (4249)."""
    inputs = [given] if any((given.supplied, given.text is not None, given.scripts, given.unread, given.passed)) else []
    for name, source in _redirect_sources(stage, documents, process, scope, cache):
        if name == "0" and source.operands[:1] not in (("/dev/stdin",), ("/dev/fd/0",)):
            inputs.append(source.given)
    targets: list[str] = [
        stage[index + 1]
        for index, token in enumerate(stage)
        if token == "<&" and index + 1 < len(stage) and not (index and _descriptor(stage[index - 1]) not in (None, "0"))
    ]
    if "-" in targets:
        inputs.append(_Input(text="", paths=(_SUBSTITUTED,), supplied=True))
    if any(target not in ("0", "-") for target in targets):
        # A descriptor the line did not open here may be the terminal's (item 4249).
        inputs.append(_Input(text=None, paths=(_SUBSTITUTED,), supplied=True, passed=True))
    return _combined(inputs, given.paths, given.walked) if inputs else _Input(text=None, paths=(_SUBSTITUTED,))


# The switches of the commands whose output keeps the provenance of what they read (4249); ``head``/``tail`` also
# take a count, ``grep`` one pattern. Any other option, ``rg``, a walked folder, named files in front: unread.
_KEPT_SWITCHES: dict[str, str] = {"cat": "", "tee": "a", "head": "", "tail": "", "sort": "urn", "uniq": "",
                                  "grep": "viEFh", "egrep": "viEFh", "fgrep": "viEFh", "tr": "d"}  # fmt: skip


def _named_inputs(
    names: list[str], source: _Input, scope: ShellScope, process: _Process, cache: dict[str, _Source]
) -> list[_Input]:
    """What reading each of ``names`` gives: a file as a script, the input, a process or a descriptor (4249)."""
    inputs: list[_Input] = []
    for name in names:
        body: str | None = dict(process).get(name)
        fd: str | None = _descriptor_file(name)
        if name in ("-", "/dev/stdin", "/dev/fd/0"):
            inputs.append(source)
        elif body is not None:
            inputs.append(replace(_process_source(body, scope, cache).given, supplied=True))
        elif fd is not None:
            held: list[_Source] = _held_by(fd, dict(scope.descriptors), scope)
            combined: _Input = _combined([held_source.given for held_source in held], (_SUBSTITUTED,), source.walked)
            inputs.append(combined if held else _Input(text=None, paths=(_SUBSTITUTED,), supplied=True, passed=True))
        else:
            inputs.append(_Input(text=None, paths=(name,), supplied=True, scripts=(name,)))
    return inputs


def _kept_provenance(
    command: str, args: list[str], source: _Input, scope: ShellScope, process: _Process, cache: dict[str, _Source]
) -> _Input | None:
    """What a pass-through, a selection or a ``tr`` prints, by the provenance of what it read (4249)."""
    if command not in _KEPT_SWITCHES:
        return None
    options, operands = _options(args, frozenset({"-n", "--lines"}) if command in ("head", "tail") else frozenset())
    names: set[str] = {name for name, _value in options}
    counted: bool = command in ("head", "tail")
    known: set[str] = {f"-{letter}" for letter in _KEPT_SWITCHES[command]} | ({"-n", "--lines"} if counted else set())
    unknown: bool = any(name not in known and not (counted and name[1:].isdigit()) for name in names)
    empty: bool = counted and any(
        (name == "-0" and len(options) == 1) or (name in ("-n", "--lines") and value.isdigit() and not int(value))
        for name, value in options
    )
    terminal: bool = not source.supplied and source.text is None and not source.scripts and not source.unread
    if command == "tr":
        if unknown or operands not in ([r"\r"], [r"\n"], ["\r"], ["\n"]):
            return replace(source, supplied=True, unread=True, passed=source.passed or terminal)
        gone: str = "\n" if operands[0] in (r"\n", "\n") else "\r"
        text: str | None = None if source.text is None else source.text.replace(gone, "")
        others = tuple((other.replace(gone, ""), filled) for other, filled in source.others)
        given: _Input = replace(source, text=text, others=others, rewritten=True)
        return replace(given, supplied=True, passed=source.passed or terminal)
    if empty and not unknown:
        return _Input(text="", paths=(_SUBSTITUTED,), walked=source.walked, supplied=True)
    files: list[str] | None = operands
    if command in ("grep", "egrep", "fgrep"):
        files = operands[1:]
        named: list[str] = [name for name in files if name not in ("-", "/dev/stdin", "/dev/fd/0")]
        folder: bool = any(
            name == ".." or name.endswith("/") or ("." not in Path(name).name and not name.startswith("$"))
            for name in named
        )
        if not operands or folder:
            files, unknown = None, True
        elif len(files) > 1 and "-h" not in names:
            unknown = True
    unknown = unknown or (counted and len(operands) > 1)  # each file's name is printed in front of its lines
    files = operands[:1] if command == "uniq" else files
    inputs = [source] if command == "tee" or not files else _named_inputs(files, source, scope, process, cache)
    kept: _Input = _combined(inputs, (_SUBSTITUTED,), source.walked)
    terminal = not kept.supplied and kept.text is None and not kept.scripts and not kept.unread
    kept = replace(kept, supplied=True, unread=kept.unread or unknown)
    if command in ("cat", "tee"):
        return replace(kept, passed=True)
    # Lines taken from two texts at once are no text the line shows to a reader that is no shell.
    return replace(kept, passed=kept.passed or terminal, rewritten=kept.rewritten or len(kept.others) > 1)


def _provenance_run(words: list[str], scope: ShellScope) -> list[str] | None:
    """The command ``words`` come to through the wrappers already read through (:func:`_run_by_wrappers`), a
    bare privilege wrapper aside; None where a wrapper's output is not its command's (item 4249)."""
    run, _where = _run_by_wrappers(words, scope)
    if len(run) > 1 and _program(run[0]) in ("sudo", "doas", "pkexec") and not run[1].startswith("-"):
        run, _where = _run_by_wrappers(run[1:], scope)
    prefix: list[str] = words[: len(words) - len(run)]
    unseen: bool = any(_program(word) == "script" for word in prefix)
    unseen = unseen or (
        "command" in prefix and any(word.startswith("-") and ("v" in word or "V" in word) for word in prefix)
    )
    unseen = unseen or ("xcrun" in prefix and any(word in ("-f", "--find") for word in prefix))
    unseen = unseen or (
        not run
        and any(
            not _ENV_ASSIGNMENT.fullmatch(word) and word not in _BUILTIN_MODIFIERS and not word.startswith("-")
            for word in words
        )
    )
    return None if unseen else run


def _piped_names(given: _Input, stage: list[str], documents: tuple[tuple[str, bool], ...]) -> _Input:
    """What ``stage``, a command of a pipeline that is handed ``given`` (what the stages before it write into the pipe,
    :data:`_NO_INPUT` for the first), writes into the pipe, as far as the line shows it: the text an ``echo`` or
    ``printf`` prints, the paths a listing names (``find``, ``ls``, ``grep -l``), and what a line filter (``sort``,
    ``grep``, ``head``) passes on of either. Anything else is unknown. A pipeline is read stage by stage, each once:
    read again from its first stage for every stage, a long one took seconds (item 1945)."""
    plain, targets, _emptied, texts, _aside = _split_redirects(stage, documents)
    words: list[str] = _plain(plain)
    program: str = _program(words[0]) if words else ""
    command: str = _GNU_NAMES.get(program, program)
    operands: list[str] = _positional(words[1:])
    if command in _PRINTERS:
        return _given_text(" ".join(operands), "word")  # a printer's words: quoted dollars stand marked (4182)
    if command in _LISTERS or (command in _SEARCHERS and any(_LIST_SWITCH.fullmatch(w) for w in words[1:])):
        return _Input(text=None, paths=tuple(operands) or (".",), walked=tuple(_listed_folders(command, words[1:])))
    # ``grep . notes.txt`` and ``sort notes.txt`` may read a file too; an option's value (``-m 1``) can look the same.
    names: list[str] = [operand for operand in operands if any(char.isalpha() or char == "/" for char in operand)]
    unsure: bool = _may_read_a_file(stage) or (len(operands) > 1 if command in _SEARCHERS else bool(names))
    # zsh hands on what the pipe and the here-documents give, one after the other.
    told: list[tuple[str, _Filled]] = [*(() if given.text is None else ((given.text, given.outer_filled),)), *texts]
    if command in _FILTERS and not texts:
        return replace(given, rewritten=given.rewritten or unsure)
    keeps: bool = command in _FILTERS or (
        command in _TEXT_FILTERS and not targets and _filter_reads_input(command, words[1:], operands)
    )
    if keeps and told:
        # The text is kept for what it may add (a script that pays) and never stands for what the filter wrote, which
        # nobody can tell (item 3986). The names in it are not told either; those a listing gave a line filter go on.
        # The single texts, not what earlier stages joined of them: kept too, those would grow with every stage.
        others: tuple[tuple[str, _Filled], ...] = (*(given.others or told[:1]), *texts)
        # A listing's names stand alone: a word after them would be read as the place ``cp`` writes to.
        listed: tuple[str, ...] = given.paths if command in _FILTERS else ()
        paths: tuple[str, ...] = listed or (_SUBSTITUTED,)
        joined: str = "\n".join(text for text, _filled in told)
        return _Input(joined, paths, walked=given.walked, rewritten=True, others=others, outer_filled=_all_filled(told))
    # A stage it does not know (``cat``, ``awk``, ``tr``) passes on names it cannot read, still those of the listing it
    # follows; a count or a digest passes none (item 531).
    return _NO_INPUT if command in _COUNTERS else _Input(text=None, paths=(_SUBSTITUTED,), walked=given.walked)


def _piped(
    given: _Input,
    stage: list[str],
    documents: _Documents,
    scope: ShellScope,
    process: _Process,
    cache: dict[str, _Source],
) -> _Input:
    """What ``stage`` writes into the pipe (item 4249): its provenance for a shell that reads it -- a shown
    text, a named script whole or with lines taken from it, or unread where the line does not show it -- with
    the paths and walked folders a stage that reads names rather than code (``xargs``) has always been given
    (:func:`_piped_names`)."""
    plain, targets, _emptied, texts, _aside = _split_redirects(stage, documents)
    words: list[str] = _plain(plain)
    # What an unread printer was given to print is read on as its words, as a filter's text is (item 3986).
    seen: _Input = given
    if given.text is None and given.others:
        seen = replace(given, text=given.others[0][0], outer_filled=given.others[0][1])
    source: _Input = _stage_source(given, stage, documents, scope, process, cache)
    run: list[str] | None = _provenance_run(words, scope) if words else []
    command: str = _GNU_NAMES.get(_program(run[0]), _program(run[0])) if run else ""
    if not words:
        written = replace(source, supplied=True, passed=True)
    elif run is not None and not run:
        written = _Input(text="", paths=(_SUBSTITUTED,), walked=given.walked, supplied=True)
    elif run and (command in _PRINTERS or command in ("true", "false", ":")):
        printed: str | None = _printed_text(command, run[1:]) if command in _PRINTERS else None
        if command not in _PRINTERS and not any(arg in ("--help", "--version") for arg in run[1:]):
            printed = ""
        if printed is None:
            # Unread, with the printer's words kept beside it as a filter keeps its text, so another reader
            # (an interpreter) keeps the verdict the shown words had (item 4249).
            literal: str = " ".join(_positional(run[1:]))
            written = _Input(
                text=None,
                paths=(_SUBSTITUTED,),
                walked=given.walked,
                supplied=True,
                unread=True,
                others=((literal, "word"),) if literal else (),
            )
        else:
            written = replace(_given_text(printed, "word"), walked=given.walked)
    elif (kept := _kept_provenance(command, run[1:], source, scope, process, cache) if run else None) is not None:
        written = kept if not targets or command in _FILTERS else replace(kept, unread=True)
    else:
        # A stage it does not know (``awk``, ``sed``, another program) prints what the line does not show; a searcher
        # or a text filter keeps the text it was given beside that, as it always has (items 3986, 4249).
        told: list[tuple[str, _Filled]] = [*(() if seen.text is None else ((seen.text, seen.outer_filled),)), *texts]
        head: str = _GNU_NAMES.get(_program(words[0]), _program(words[0]))
        operands: list[str] = _positional(words[1:])
        if (
            head in _SEARCHERS
            or (head in _TEXT_FILTERS and not targets and _filter_reads_input(head, words[1:], operands))
        ) and told:
            written = _Input(
                "\n".join(text for text, _filled in told),
                (_SUBSTITUTED,),
                walked=given.walked,
                rewritten=True,
                others=(*(given.others or told[:1]), *texts),
                outer_filled=_all_filled(told),
                supplied=True,
                unread=True,
            )
        else:
            written = _Input(text=None, paths=(_SUBSTITUTED,), walked=given.walked, supplied=True, unread=True)
    names: _Input = _piped_names(seen, stage, documents)
    paths: tuple[str, ...] = written.paths if command in _PRINTERS and written.text is not None else names.paths
    if command not in _KEPT_SWITCHES and command not in _PRINTERS:
        written = replace(written, rewritten=names.rewritten, others=names.others)
    return replace(written, paths=paths, walked=names.walked, supplied=True)


# ---------- judging commands ----------


def _assess_delete(args: list[str], scope: ShellScope) -> Finding:
    targets: list[str] = _positional(args)
    worst: PathClass = _worst_class([_path_class(target, scope) for target in targets])
    if worst in ("workspace", "temp"):
        return _finding("low", (), "removes files inside the workspace or temp")
    if worst == "protected":
        return _finding("high", ("destructive", "secret_access"), "removes a protected location")
    if worst == "dot":
        return _finding("high", ("destructive", "secret_access"), CHANGES_DOT)
    return _finding("high", ("destructive", "outside_workspace"), "removes files outside the workspace")


def _read_as(path_class: PathClass) -> PathClass:
    """The class of a path a command only reads: Dot's own folders are read as the home folder is."""
    return "home" if path_class == "dot" else path_class


def _target_folders(args: list[str]) -> tuple[list[str], list[str]]:
    """The words of a copy or a move without the option that names the folder it writes into (``-t dir``, ``-tdir``,
    ``-rt dir``, ``--target-directory dir``, ``--target-directory=dir``), and the folders that option names."""
    words: list[str] = []
    folders: list[str] = []
    index: int = 0
    while index < len(args):
        word: str = args[index]
        following: list[str] = args[index + 1 : index + 2]
        index += 1
        if word == "--":
            words.extend(args[index - 1 :])
            break
        if word == _TARGET_FOLDER_OPTION:
            folders.extend(following)
            index += len(following)
        elif word.startswith(f"{_TARGET_FOLDER_OPTION}="):
            folders.append(word.removeprefix(f"{_TARGET_FOLDER_OPTION}="))
        elif word.startswith("-") and not word.startswith("--") and "t" in word[1:]:
            attached: str = word[word.index("t", 1) + 1 :]
            if attached:
                folders.append(attached)
            else:
                folders.extend(following)
                index += len(following)
        else:
            words.append(word)
    return words, folders


# Why each of the two flags of item 3972 is on a step.
_KEPT_REASONS: dict[Flag, str] = {"shell_start": CHANGES_SHELL_START, "launch_job": CHANGES_LAUNCH_JOB}
# The classes of a place whose own verdicts are stronger than what stays on the Mac (item 3972).
_STRONGER_PLACES: frozenset[PathClass] = frozenset({"protected", "dot", "system"})


def _kept_places(paths: list[Path], scope: ShellScope) -> list[tuple[Path, Flag]]:
    missing: list[Path] = [place for place in paths if place not in scope.kept]
    found: dict[Path, Flag] = dict(_kept_once(missing, scope))
    scope.kept.update({place: found.get(place) for place in missing})
    return [(place, flag) for place in paths if (flag := scope.kept[place]) is not None]


def _kept_once(paths: list[Path], scope: ShellScope) -> list[tuple[Path, Flag]]:
    """The places among ``paths`` whose change stays on the Mac beyond the run (item 3972), each with its flag: a shell
    start file or a job of launchd. A protected, Dot's own or system place is left to the stronger verdicts."""
    kept: list[tuple[Path, Flag]] = []
    for place in paths:
        if _class_of(place, scope) in _STRONGER_PLACES:
            continue
        if is_shell_start_file(place):
            kept.append((place, "shell_start"))
        elif in_launch_agents(place):
            kept.append((place, "launch_job"))
    return kept


def _kept_finding(flags: list[Flag], beside: tuple[Flag, ...]) -> Finding:
    """The finding of the flags of item 3972 in ``flags``, with the flags ``beside`` them."""
    kinds: tuple[Flag, ...] = tuple(dict.fromkeys(flags))
    risk: Risk = "high" if "launch_job" in kinds or "destructive" in beside else "medium"
    return _finding(risk, (*kinds, *beside), "; ".join(_KEPT_REASONS[kind] for kind in kinds))


def _lasting(paths: list[Path], scope: ShellScope, extra: tuple[Flag, ...] = ()) -> Finding | None:
    """A write of what stays on the Mac beyond the run (item 3972), weighed as the file tools weigh it: outside the
    workspace it says so, and carries ``extra``."""
    kept: list[tuple[Path, Flag]] = _kept_places(paths, scope)
    if not kept:
        return None
    outside: bool = any(_class_of(place, scope) not in ("workspace", "temp") for place, _ in kept)
    return _kept_finding([flag for _, flag in kept], ("outside_workspace", *extra) if outside else ())


def _lasting_write(
    command: str, args: list[str], targets: list[str], classes: list[PathClass], scope: ShellScope
) -> Finding | None:
    """What ``command`` writes that stays on the Mac (item 3972), as the guard resolves it: a copy's landing, not
    its sources; a move's sources too. A mode writer changes no file's content, as ``_written_paths`` weighs it."""
    if command in _MODE_WRITERS:
        return None
    if command in _WRITERS:
        destinations: list[Path] = [Path(place) for place in _written_paths(command, args, scope)]
    elif command in _COPIES:
        destinations = [Path(place) for place in _known_paths(targets[-1:], scope)]
    else:
        destinations = [Path(place) for place in _known_paths(targets, scope)]
    takes_away: bool = command == "truncate" or (
        command == "mv" and len(classes) > 1 and _worst_class(classes[:-1]) in ("home", "system")
    )
    return _lasting(destinations, scope, ("destructive",) if takes_away else ())


def _beside(lasting: Finding, weighed: Finding) -> Finding:
    """What stays on the Mac weighed with the rest of a write, never instead of it: a stronger verdict (a system place,
    a removal) of another target, or of another value or folder of the same word, stands beside it (item 3972)."""
    risk: Risk = max((lasting.risk, weighed.risk), key=lambda value: _RISK_ORDER[value])
    flags: tuple[Flag, ...] = tuple(dict.fromkeys((*lasting.flags, *weighed.flags)))
    reason: str = lasting.reason if weighed.risk == "low" else f"{lasting.reason}; {weighed.reason}"
    return _finding(risk, flags, reason)


def _assess_writes(command: str, args: list[str], scope: ShellScope) -> Finding:
    words, folders = _target_folders(args) if command in _TARGET_FOLDER_COMMANDS else (args, [])
    # The folder an option names is where the command writes: it comes last, as the operand a copy writes. The mode or
    # the owner of chmod, chown and chgrp counts as a path too: none can be told apart for sure (a number is left out,
    # and a mode can start with "-", like an option), and as a word of the line's own folder it judges no path milder.
    targets: list[str] = [*(target for target in _positional(words) if not target.isdigit()), *folders]
    classes: list[PathClass] = [_path_class(target, scope) for target in targets]
    if command in _COPIES:
        classes = [*(_read_as(path_class) for path_class in classes[:-1]), *classes[-1:]]
    worst: PathClass = _worst_class(classes)
    if worst == "protected":
        return _finding("high", ("secret_access",), f"{command} touches a protected location")
    if worst == "dot":
        return _finding("high", ("secret_access",), f"{command} {CHANGES_DOT}")
    lasting: Finding | None = _lasting_write(command, args, targets, classes, scope)
    settings: tuple[Flag, ...] = ("system_settings",) if worst == "system" else ()
    if worst in ("workspace", "temp"):
        weighed = _finding("low", (), f"{command} inside the workspace or temp")
    elif command == "mv" and len(classes) > 1 and _worst_class(classes[:-1]) in ("home", "system"):
        # A move takes its sources away from where they were, as a removal does (item 385); the folder it moves into
        # comes last, whether an option or the last operand names it.
        weighed = _finding(
            "high", ("destructive", *settings, "outside_workspace"), "mv takes files from outside the workspace"
        )
    elif command == "truncate":
        weighed = _finding(
            "high", ("destructive", *settings, "outside_workspace"), "truncate cuts files outside the workspace"
        )
    elif worst == "system":
        weighed = _finding("high", (*settings, "outside_workspace"), f"{command} modifies a system location")
    else:
        weighed = _finding("medium", ("outside_workspace",), f"{command} modifies files outside the workspace")
    return weighed if lasting is None else _beside(lasting, weighed)


def _replaces_a_file(raw: str, names: list[str], scope: ShellScope) -> bool:
    """Whether writing ``raw`` whole replaces a file that is there outside the workspace and the temporary folders:
    ``raw`` itself, or the file of each of ``names`` in it when it is a folder. What the file held is lost then, as when
    it is removed (the file tools keep a copy for ``dotx undo``, the shell does not); a file made anew loses nothing."""
    for place in _places(raw, scope):
        if _class_of(place, scope) not in ("home", "system"):
            continue
        landing: list[Path] = [place / name for name in names] if place.is_dir() else [place]
        if any(path.is_file() for path in landing):
            return True
    return False


def _replacing(targets: list[str], names: list[str], scope: ShellScope) -> list[Finding]:
    if any(_replaces_a_file(target, names, scope) for target in targets):
        return [_finding("high", ("destructive", "outside_workspace"), _REPLACED)]
    return []


def _has_switch(args: list[str], letter: str, long: str) -> bool:
    """Whether ``args`` turn on ``-<letter>`` (alone or in a word of switches) or ``long`` before ``--``."""
    for arg in args:
        if arg == "--":
            return False
        if arg == long or (arg.startswith("-") and not arg.startswith("--") and letter in arg[1:]):
            return True
    return False


def _replaced_by(command: str, args: list[str], scope: ShellScope) -> list[Finding]:
    """A writer that puts a file in the place of one that is there outside the workspace: a copy or a move onto it, or
    into a folder that holds one of its name (``cp`` and ``mv`` told to keep it with ``-n`` aside), ``ln -f`` onto
    it, ``tee`` without ``-a``."""
    if command == "tee":
        return [] if _has_switch(args, "a", "--append") else _replacing(_positional(args), [], scope)
    if command == "ln" and not _has_switch(args, "f", "--force"):
        return []
    if command not in _REPLACING_COPIES and command != "ln":
        return []
    if command in ("cp", "mv") and _has_switch(args, "n", "--no-clobber"):
        return []
    words, folders = _target_folders(args) if command in _TARGET_FOLDER_COMMANDS else (args, [])
    operands: list[str] = _positional(words)
    sources, destinations = (operands, folders) if folders else (operands[:-1], operands[-1:])
    return _replacing(destinations, [Path(source).name for source in sources], scope)


def _writes_to(command: str, targets: list[str], scope: ShellScope) -> list[Finding]:
    return [_assess_writes(command, ["--", *targets], scope)] if targets else []


def _assess_redirect(target: str, scope: ShellScope) -> Finding:
    path_class: PathClass = _path_class(target, scope)
    if path_class == "protected":
        return _finding("high", ("secret_access",), "redirects output into a protected location")
    if path_class == "dot":
        return _finding("high", ("secret_access",), f"redirects output: {CHANGES_DOT}")
    if path_class == "system":
        weighed = _finding("high", ("system_settings", "outside_workspace"), "redirects output into system")
    elif path_class == "home":
        weighed = _finding("medium", ("outside_workspace",), "redirects output outside the workspace")
    else:
        # A write like ``touch`` or the file tools': Supervised and the cautious preset ask before it.
        weighed = _finding("low", (), "redirects output inside the workspace or temp")
    # A shell start file or a job of launchd (item 3972), weighed as the file tools weigh it.
    lasting: Finding | None = _lasting([Path(place) for place in _known_paths([target], scope)], scope)
    return weighed if lasting is None else _beside(lasting, weighed)


def _assess_redirects(targets: list[str], scope: ShellScope) -> list[Finding]:
    return [_assess_redirect(target, scope) for target in targets if target not in _QUIET_TARGETS]


# The commands that move the line to another folder: a climb (``..``) beside a part only the running line knows is no
# step toward a protected location in ``cd "$(dirname "$f")/.."``, which reads nothing. Where the line lands is still
# read: the beginning and the end of the path a move names are judged as any other word's.
_MOVES: frozenset[str] = frozenset({"cd", "chdir", "pushd", "popd"})


def _protected_words(words: list[str], scope: ShellScope, *, climbs: bool = True) -> list[Finding]:
    """A finding when a word names a protected location: as a path (a glob that can reach one, a path through a link
    the line made or a variable it set), or as the value of an assignment or an option (``K=~/.ssh``,
    ``--key=~/.ssh/id``), or as the file a command reads after an at sign (curl's ``--data-binary @~/.ssh/id``, item
    385; ``@-`` is the standard input). A word that may lead into one without saying so
    (:func:`_leads_toward_protected`) is a finding too; ``climbs`` is false for a move, which is no step by a ``..``."""
    parts: list[str] = [part for word in words for part in (word, word.partition("=")[2]) if part]
    candidates: list[str] = [*parts, *(part[1:] for part in parts if part.startswith("@") and part != "@-")]
    # Both, where both hold: a word may name a protected location as it stands and another part of it may only be
    # known when the line runs (``sh -c 'cat $d/.ssh/id_rsa'``), and neither finding stands for the other.
    found: list[Finding] = []
    if any(_reaches_protected(candidate, scope) for candidate in candidates):
        found.append(_finding("high", ("secret_access",), "names a protected location"))
    if any(_leads_toward_protected(candidate, scope, climbs=climbs) for candidate in candidates):
        found.append(
            _maybe_protected(
                "names a path that may lie in a protected location: part of it is only known when the line runs"
            )
        )
    if found:
        return found
    if any(_has_too_many_spellings(candidate, scope) for candidate in candidates):
        return [
            _maybe_protected(
                f"names a word with more than {_MOST_VALUES} spellings (variables, braces), which are not read one"
                " by one: a protected location may be one of them"
            )
        ]
    return []


def _has_too_many_spellings(raw: str, scope: ShellScope) -> bool:
    """Whether ``raw`` has more spellings (variables, braces) than :data:`_MOST_VALUES`: the guard reads none of them,
    and a protected location may be one. Any word asks, a program in quotes (``python3 -c "d={'a':1,...}"``) too: the
    quotes are gone by the time a word gets here, and no mark in it can tell code from a path the line made of braces
    (``{~/.ssh/id_rsa,:}{,}{,}...`` puts a mark in a choice of its own), so a literal that big costs a question."""
    return bool(raw) and _spellings(raw, scope)[1]


def _reads_the_clipboard() -> Finding:
    """A read of the clipboard, which can hold a password the user has just copied from their password manager: asked
    about in every preset (item 534), as a read that may reach a protected location is."""
    return _finding("medium", ("protected_read",), "reads the clipboard, which can hold a password the user copied")


def _ps_word_shows(word: str, *, leads: bool) -> bool:
    """Whether the ``ps`` option ``word`` prints environments: an ``E`` among its letters (``-E``, ``-axwwE``), or an
    ``e`` or ``E`` in the first word when it has no dash (``auxe``, ``eww``, ``e123``, whose number is a process).
    ``-e`` is every process (measured on macOS 26, item 3833). A glob may name a file called ``-E``."""
    if any(char in word for char in _GLOB_CHARS):
        return True
    if word.startswith("-"):
        return "E" in _PS_VALUE_STARTS.split(word, maxsplit=1)[0]
    return leads and "e" in word.lower()


def _ps_word_wants_value(word: str) -> bool:
    """Whether the ``ps`` option ``word`` takes the next word as its value (``-p``, ``-wwo``)."""
    return word.startswith("-") and _PS_VALUE_STARTS.split(word, maxsplit=1)[1:] == [""]


def _is_one_word(raw: str, scope: ShellScope) -> bool:
    """Whether ``raw``, which only the running line can spell, is one word all the same: plain variables, which zsh
    does not split, and substitutions, which it does split and the guard takes for one word all the same (``ps -p
    $(pgrep x)`` would ask each time otherwise), with plain text around them (``$PID,$PPID``). ``$@``, ``${a[@]}``,
    ``${=F}``, ``{$PID,-E}``, ``$PID*``, an array of zsh's and one the line filled may be several."""
    if _SEVERAL in raw or not _PLAIN_TEXT.fullmatch(_PLAIN_VARIABLE.sub("", raw)):
        return False
    return all(
        (variable["nth"] or variable["braced_nth"]) is not None
        or _holds_one_word(variable["bare"] or variable["braced"], scope)
        for variable in _PLAIN_VARIABLE.finditer(raw)
    )


def _holds_one_word(name: str, scope: ShellScope) -> bool:
    held: tuple[str, ...] = scope.variables.get(name, ())
    return name not in _ZSH_ARRAYS and not any(_SEVERAL in value or len(value.split()) > 1 for value in held)


def _shows_environments(args: list[str], scope: ShellScope) -> bool:
    """Whether ``ps args`` prints the environment of the processes it lists, with the variables the line set put in and
    split as a shell splits them (``FLAG=-E; ps $FLAG``). A word only the running line knows may be ``-E``, so it
    counts, but for one word as the value of an option (``-p $PID``, ``-p $(pgrep Dot)``), which is a process."""
    leads: bool = True
    valued: bool = False
    for arg in args:
        spelled: list[str] | None = _expansions(arg, scope)
        if spelled is None:
            if not valued or not _is_one_word(arg, scope):
                return True
            leads = valued = False
            continue
        words: list[list[str]] = [value.split() for value in spelled]
        if any(_ps_word_shows(word, leads=leads and at == 0) for split in words for at, word in enumerate(split)):
            return True
        leads = leads and any(not split for split in words)
        valued = all(_ps_word_wants_value(split[-1]) if split else valued for split in words)
    return False


def _reads_environments() -> Finding:
    """A ``ps`` that prints environments: a program Dot or the user started can hold a key in its own (an MCP server's,
    1Password's token), so it is asked about as a read of the clipboard is (item 3833)."""
    return _finding("medium", ("protected_read",), "shows the environment of other programs, which can hold their keys")


def _reads_what_is_held(command: str, args: list[str], scope: ShellScope) -> Finding | None:
    """``pbpaste``, and a ``ps`` that prints environments: a key can be in either; None for another command."""
    if command == "pbpaste":
        return _reads_the_clipboard()
    if command == "ps" and _shows_environments(args, scope):
        return _reads_environments()
    return None


def _names_the_clipboard() -> Finding:
    """A script that names the clipboard, to read it or to put text on it: asked about as a read is (item 534)."""
    return _finding(
        "medium",
        ("protected_read",),
        "names the clipboard, which can hold a password the user copied (a script that puts text there is not told "
        "from one that reads it)",
    )


def _names_the_vault() -> Finding:
    """A line or a script that names the Keychain service of Dot's own vault (item 621), which holds the owner's
    passwords and cards: asked about in every preset (item 534's ask for a read that may reach a protected location).
    The vault is kept from the model by Dot's tools, not by the Keychain: a program of the run's that asks it can read
    it."""
    return _finding(
        "high",
        ("protected_read",),
        "names the Keychain service of Dot's vault, which holds the owner's passwords and cards",
    )


def _vault_findings(text: str) -> list[Finding]:
    """What a line says of the vault's Keychain service anywhere in it, in any letter case, as the line was written and
    as its words are once the shell has taken the quotes out (``dot-v''ault``)."""
    return [_names_the_vault()] if _VAULT_SERVICE.search(text) else []


def _maybe_protected(reason: str) -> Finding:
    """A step that may reach a protected location, which the line does not show: asked about in every preset (item
    531), as a step the guard cannot read is (:func:`_unknown`), but one that fetches nothing and destroys nothing."""
    return _finding("high", ("protected_read", "outside_workspace"), reason)


def _unknown_parts(text: str, scope: ShellScope) -> list[re.Match[str]]:
    """The expansions of ``text`` that only the running line knows: a substitution, a variable nothing set, ``${x:-y}``,
    ``$1``, a variable the line filled with what a command prints; one a variable of the line or the environment can
    fill is known."""
    parts: list[re.Match[str]] = []
    for match in _UNKNOWN_EXPANSION.finditer(text):
        variable: re.Match[str] | None = _VARIABLE.fullmatch(match.group(0))
        held: tuple[str, ...] | None = (
            None if variable is None else _held(variable.group(1) or variable.group(2) or variable.group(3), scope)
        )
        if held is None or any("$" in value for value in held):
            parts.append(match)
    return parts


def _leads_toward_protected(raw: str, scope: ShellScope, *, climbs: bool = True) -> bool:
    """Whether ``raw``, a word with a part only the running line knows, can name a protected location or a file inside
    one (item 531). What it says before that part is the start of a protected location's path, letter case aside
    (``~/.s`` of ``~/.s$(echo sh)/id_rsa``, ``~/Library/`` of ``~/Library/${X:-Safari}/History.db``), or lies inside
    one, whatever the part turns out to be; a part that begins the word stands for the home folder, where the protected
    locations are, as in :func:`_reaches_protected`. What it says after the last such part begins with the end of a
    protected location's path, since the part may lead out of the folder before it
    (``~/Documents/$(echo ..)/.ssh/id_rsa``, ``$(pwd)/../.ssh/id_rsa``). And, unless it is a move that is judged
    (``climbs`` false), a word that climbs (``..``) in the part it knows is not told from one that reaches a protected
    location, whatever the unknown part is. What the part itself
    says is not read: one that holds the protected folder's own name (``~/Documents/$(echo ../.ssh)/id_rsa``) is not
    told. A word that is known whole is judged by :func:`_reaches_protected`."""
    parts: list[re.Match[str]] = _unknown_parts(raw, scope)
    if not parts:
        return False
    known: list[str] = [
        raw[begin:stop]
        for begin, stop in zip(
            [0, *(part.end() for part in parts)], [*(part.start() for part in parts), len(raw)], strict=True
        )
    ]
    if (climbs and _climbs(known, scope)) or _ends_a_path_into_protected(known[-1], scope):
        return True
    text: str = raw
    for _ in range(_MOST_UNKNOWN):
        found: list[re.Match[str]] = _unknown_parts(text, scope)
        if not found:
            return False
        if found[0].start() == 0:
            text = str(Path.home()) + text[found[0].end() :]
            continue
        starts: list[str] | None = _expansions(text[: found[0].start()], scope)
        return starts is not None and any(
            _starts_a_path_into_protected(expand_path(start, cwd), scope) for start in starts for cwd in scope.cwds
        )
    return False


def _climbs(pieces: list[str], scope: ShellScope) -> bool:
    """Whether one of ``pieces``, the parts of a word that the line shows, spells a climb (``..``) once its variables
    are put in and its braces spelled out (``$D`` for ``D=..``, ``.{.,}``)."""
    return any(".." in value.split("/") for piece in pieces for value in _expansions(piece, scope) or [piece])


def _ends_a_path_into_protected(tail: str, scope: ShellScope) -> bool:
    """Whether ``tail``, the known end of a path whose beginning is not known, begins with the last names of a protected
    location's path (``.ssh`` of ``/.ssh/id_rsa``, ``Library/Safari`` of ``Library/Safari/History.db``), letter case
    aside: what comes before it may lead out of any folder to the protected one."""
    values: list[str] | None = _expansions(tail, scope)
    if values is None:
        return False
    for value in values:
        names: list[str] = []
        for name in value.split("/"):
            if name == "..":
                if names:
                    names.pop()
            elif name not in ("", "."):
                names.append(name.casefold())
        for location in scope.protected:
            held: list[str] = [name.casefold() for name in str(location).split("/") if name]
            if any(names[:size] == held[-size:] for size in range(1, min(len(names), len(held)) + 1)):
                return True
    return False


def _starts_a_path_into_protected(start: Path, scope: ShellScope) -> bool:
    """Whether a path that begins as ``start`` (it may end in the middle of a name) can be a protected location or
    lie in one."""
    folded: str = str(start).casefold()
    for location in scope.protected:
        place: str = str(location).casefold().rstrip("/")
        if place.startswith(folded) or folded == place or folded.startswith(f"{place}/"):
            return True
    return False


_GIT_GLOBAL_WITH_VALUE: frozenset[str] = frozenset(
    {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"}
)
# The settings a git line may give (``git -c``, ``git config``) without asking: none of them runs a command, loads a
# file or sends to another address, as ``core.fsmonitor``, ``core.sshCommand``, ``core.pager``, ``alias.*``,
# ``include.path`` and ``url.*.insteadOf`` do. Matched without letter case, as git reads a key.
_GIT_SAFE_KEYS: frozenset[str] = frozenset(
    {
        "user.name",
        "user.email",
        "core.quotepath",
        "core.autocrlf",
        "core.safecrlf",
        "core.eol",
        "core.filemode",
        "core.ignorecase",
        "core.precomposeunicode",
        "core.abbrev",
        "core.whitespace",
        "init.defaultbranch",
        "pull.rebase",
        "pull.ff",
        "push.default",
        "push.autosetupremote",
        "fetch.prune",
        "rebase.autosquash",
        "rebase.autostash",
        "merge.conflictstyle",
        "diff.noprefix",
        "diff.renames",
        "diff.algorithm",
        "diff.colormoved",
        "commit.verbose",
        "gc.auto",
        "maintenance.auto",
        "safe.directory",
        "protocol.version",
    }
)
_GIT_SAFE_KEY_PREFIXES: tuple[str, ...] = ("color.", "advice.", "log.", "status.", "column.", "i18n.", "blame.")
# What ``git config`` is given besides a key and a value: the options that only read, and the ones that take a value.
_GIT_CONFIG_READS: frozenset[str] = frozenset(
    {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--get-color", "--get-colorbool", "-l", "--list"}
)
_GIT_CONFIG_REMOVES: frozenset[str] = frozenset({"--unset", "--unset-all", "--remove-section"})
_GIT_CONFIG_VALUES: frozenset[str] = frozenset({"-f", "--file", "--blob", "--type", "--default", "--comment"})
_GIT_CONFIG_VERBS: frozenset[str] = frozenset({"get", "list", "set", "unset", "rename-section", "remove-section"})
_GIT_READ_ONLY: frozenset[str] = frozenset(
    {
        "status",
        "log",
        "diff",
        "show",
        "rev-parse",
        "ls-files",
        "blame",
        "describe",
        "fetch",
        "remote",
        "config",
        "grep",
        "shortlog",
        "ls-remote",
        "rev-list",
        "cat-file",
        "tag",
        "branch",
        "stash",
    }
)
# What git may do in one of Dot's own folders: read. The others above can also write (a config, a stash, a ref).
_GIT_READS_IN_DOT: frozenset[str] = _GIT_READ_ONLY - {"fetch", "remote", "config", "tag", "branch", "stash"}


def _git_subcommand(args: list[str]) -> tuple[str, list[str]]:
    index: int = 0
    while index < len(args) and args[index].startswith("-"):
        index += 2 if args[index] in _GIT_GLOBAL_WITH_VALUE else 1
    if index >= len(args):
        return "", []
    return args[index], args[index + 1 :]


def _git_scope(args: list[str], rest: list[str], scope: ShellScope) -> ShellScope:
    """``scope`` in the directories git's ``-C`` options move it to (``rest`` follows the subcommand)."""
    where: ShellScope = scope
    for index, arg in enumerate(args[: len(args) - len(rest)]):
        if arg == "-C" and index + 1 < len(args):
            where = _with_places(where, _places(args[index + 1], where))
    return where


def _git_safe_key(key: str) -> bool:
    folded: str = key.casefold()
    return folded in _GIT_SAFE_KEYS or folded.startswith(_GIT_SAFE_KEY_PREFIXES)


def _git_settings(globals_: list[str]) -> list[str]:
    """The keys the global options of a git line (``globals_``, before its subcommand) set for it: ``-c key=value``,
    ``--config-env key=VAR``; an ``--exec-path`` that moves where git finds its commands counts as an unknown key."""
    keys: list[str] = []
    for index, arg in enumerate(globals_):
        if arg in ("-c", "--config-env") and index + 1 < len(globals_):
            keys.append(globals_[index + 1].partition("=")[0])
        elif arg.startswith("-c") and not arg.startswith("--") and len(arg) > 2:
            keys.append(arg[2:].partition("=")[0])
        elif arg.startswith("--config-env="):
            keys.append(arg.removeprefix("--config-env=").partition("=")[0])
        elif arg.startswith("--exec-path="):
            keys.append("--exec-path")
    return keys


def _git_config_key(rest: list[str]) -> str | None:
    """The key a ``git config`` line (``rest`` follows ``config``) sets; None when it only reads or removes."""
    if any(arg in _GIT_CONFIG_READS or arg in _GIT_CONFIG_REMOVES for arg in rest):
        return None
    operands: list[str] = []
    index: int = 0
    while index < len(rest):
        if rest[index] in _GIT_CONFIG_VALUES:
            index += 2
            continue
        if not rest[index].startswith("-"):
            operands.append(rest[index])
        index += 1
    if "--rename-section" in rest or operands[:1] == ["rename-section"]:
        # The section's new name is what the settings under it become.
        return operands[-1] if operands else None
    if operands[:1] and operands[0] in _GIT_CONFIG_VERBS:
        return operands[1] if operands[0] == "set" and len(operands) > 1 else None
    return operands[0] if operands else None


def _clone_cluster(arg: str, rest: list[str], index: int, operands: bool) -> tuple[tuple[str, bool] | None, int]:
    """The setting a cluster of clone switches (``-qc``) gives, and where the next word stands: the first
    switch that takes a value takes the rest of the word, or the next word."""
    for at, letter in enumerate(arg[1:], start=1):
        if f"-{letter}" in _GIT_CLONE_VALUES:
            value: str = arg[at + 1 :] or (rest[index] if index < len(rest) else "")
            return (value, operands) if letter == "c" else None, index + (0 if arg[at + 1 :] else 1)
    return None, index


def _clone_settings(rest: list[str]) -> list[str]:
    """The keys a clone's ``-c``/``--config`` options set, wherever they stand: clone reads its options after
    its address too (``git clone host:repo -c core.sshCommand=...``), and they take effect before it fetches.
    After the address only a ``key=value`` counts: a bare word there is the transport's own (``git clone
    ext::sh -c id`` runs ``sh -c id``), and a setting that runs a command is given its value. A value another
    option takes is passed over, and ``--`` ends the options (item 4109)."""
    settings: list[tuple[str, bool]] = []
    operands: bool = False
    index: int = 0
    while index < len(rest):
        arg: str = rest[index]
        index += 1
        if arg == "--":
            break
        if arg in _GIT_CLONE_VALUES:
            if arg in ("-c", "--config") and index < len(rest):
                settings.append((rest[index], operands))
            index += 1
        elif arg.startswith("--config="):
            settings.append((arg.removeprefix("--config="), False))
        elif arg.startswith("-") and not arg.startswith("--"):
            setting, index = _clone_cluster(arg, rest, index, operands)
            if setting is not None:
                settings.append(setting)
        elif not arg.startswith("-") or arg == "-":
            operands = True
    return [value.partition("=")[0] for value, after in settings if not after or "=" in value]


def _own_settings(sub: str, rest: list[str]) -> list[str]:
    """The keys a git subcommand's own line sets: the key a ``config`` line sets, and a clone's ``-c``/``--config``
    settings, which take effect before it fetches (item 4109)."""
    if sub == "config":
        return [key for key in [_git_config_key(rest)] if key is not None]
    return _clone_settings(rest) if sub == "clone" else []


def _assess_git(args: list[str], scope: ShellScope) -> Finding:
    sub, rest = _git_subcommand(args)
    settings: list[str] = [*_git_settings(args[: len(args) - len(rest)]), *_own_settings(sub, rest)]
    unsafe: list[str] = [key for key in settings if not _git_safe_key(key)]
    if unsafe:
        # Marked carried: a rule naming only git does not decide a line whose setting makes git run a command
        # the guard cannot read (item 4109).
        return _unknown(
            f"git is given {', '.join(unsafe)}, a setting that can make it run a command or load a file"
        ).model_copy(update={"carried": tuple(unsafe)})
    where: ShellScope = _git_scope(args, rest, scope)
    outside: tuple[Flag, ...] = () if _cwd_class(where) in ("workspace", "temp") else ("outside_workspace",)
    destructive_args: set[str] = {"--hard", "--force", "-f", "-fd", "-fdx", "-df", "-D", "--delete", "drop", "clear"}
    if sub == "push":
        if any(arg in ("--force", "-f", "--force-with-lease", "--delete", "--mirror") for arg in rest):
            return _finding("high", ("destructive", "external_send", *outside), "force-pushes or deletes remote refs")
        return _finding("medium", ("upload",), "pushes commits to a remote")
    if sub and sub not in _GIT_READS_IN_DOT and _cwd_class(where) == "dot":
        return _finding("high", ("secret_access",), f"git {sub} {CHANGES_DOT}")
    if sub in ("reset", "clean", "checkout", "restore", "rebase", "filter-branch", "gc", "reflog", "switch"):
        if sub in ("reset", "clean", "filter-branch") and destructive_args.intersection(rest):
            return _finding("medium", ("destructive", *outside), f"git {sub} discards work")
        if sub in ("checkout", "restore") and ("--" in rest or "." in rest):
            return _finding("medium", ("destructive", *outside), f"git {sub} discards working tree changes")
        return _finding("low", (), f"git {sub}")
    if sub in ("branch", "stash", "tag") and destructive_args.intersection(rest):
        return _finding("medium", ("destructive", *outside), f"git {sub} deletes refs or stashes")
    if sub in _GIT_REMOTE_READS:
        return _fetching("safe" if sub in _GIT_READ_ONLY else "low", (), f"git {sub} reads from a remote")
    if sub in _GIT_READ_ONLY:
        return _finding("safe", (), f"git {sub}")
    return _finding("low", (), f"git {sub or 'command'}")


# What a git subcommand writes beyond its repository, as an option names the file or folder: ``(short, long)`` of the
# options of each subcommand (``--output`` is the diff options' own, which ``diff``, ``log`` and ``show`` take).
_GIT_OUTPUT_OPTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "archive": (("-o", "--output"),),
    "format-patch": (("-o", "--output-directory"),),
    "checkout-index": (("", "--prefix"),),
}
_GIT_DIFF_OUTPUT: tuple[str, str] = ("", "--output")
# The options with which git is given a command line it runs through a shell: ``(short, long)`` of each subcommand's.
_GIT_LINE_OPTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "rebase": (("-x", "--exec"),),
    "difftool": (("-x", "--extcmd"),),
}
# The options of every subcommand that name a program git starts in place of its own (``fetch --upload-pack=CMD``).
_GIT_PROGRAM_OPTIONS: tuple[str, ...] = ("--upload-pack", "--receive-pack", "--exec")
_GIT_FOREACH_SWITCHES: frozenset[str] = frozenset({"--recursive", "-q", "--quiet"})
_GIT_FILTER_SUFFIX: str = "-filter"
_GIT_FILTER_PATHS: frozenset[str] = frozenset({"--subdirectory-filter"})
# ``git grep``'s option that names the program the files it finds are opened in: ``-O<command>`` and
# ``--open-files-in-pager=<command>``, the value glued to the option.
_GIT_PAGER_OPTIONS: tuple[str, str] = ("-O", "--open-files-in-pager=")


def _git_option_values(rest: list[str], options: tuple[tuple[str, str], ...]) -> list[str]:
    return [value for short, long in options for value in _option_values(rest, short, long) if value]


def _git_filters(rest: list[str]) -> list[str]:
    """The commands ``git filter-branch`` is given: the value of each ``--<name>-filter`` option but the one that
    names a folder (``--subdirectory-filter``)."""
    values: list[str] = []
    for index, word in enumerate(rest):
        name, equals, value = word.partition("=")
        if name.startswith("--") and name.endswith(_GIT_FILTER_SUFFIX) and name not in _GIT_FILTER_PATHS:
            values.extend([value] if equals else rest[index + 1 : index + 2])
    return values


def _git_pagers(rest: list[str]) -> list[str]:
    """The commands ``git grep`` is given to open the files it finds in: ``-O<command>`` and
    ``--open-files-in-pager=<command>`` (the value is glued to the option, so ``-O`` alone names none)."""
    short, long = _GIT_PAGER_OPTIONS
    values: list[str] = [
        word.removeprefix(option) for word in rest for option in (short, long) if word.startswith(option)
    ]
    return [value for value in values if value]


def _git_runs_and_writes(args: list[str], scope: ShellScope) -> list[Finding]:
    """What git does beyond the repository (``_assess_git`` reads the line's own words): the file or folder an option
    writes (``diff --output=PATH``, ``archive -o``, ``format-patch -o``, ``bundle create PATH``, ``checkout-index
    --prefix``), judged as a redirect to it is, and the command line an option hands it (``rebase --exec``,
    ``bisect run``, ``submodule foreach``, ``filter-branch --tree-filter``, ``grep -O``, ``difftool -x``,
    ``--upload-pack``), judged as the line it is."""
    sub, rest = _git_subcommand(args)
    where: ShellScope = _git_scope(args, rest, scope)
    written: list[str] = _git_option_values(rest, (_GIT_DIFF_OUTPUT, *_GIT_OUTPUT_OPTIONS.get(sub, ())))
    operands: list[str] = _positional(rest)
    if sub == "bundle" and operands[:1] == ["create"]:
        written.extend(operands[1:2])
    lines: list[str] = _git_option_values(rest, _GIT_LINE_OPTIONS.get(sub, ()))
    lines.extend(value for option in _GIT_PROGRAM_OPTIONS for value in _option_values(rest, "", option) if value)
    if sub == "filter-branch":
        lines.extend(_git_filters(rest))
    if sub == "grep":
        lines.extend(_git_pagers(rest))
    if sub == "submodule" and "foreach" in rest:
        after: list[str] = rest[rest.index("foreach") + 1 :]
        lines.append(" ".join(word for word in after if word not in _GIT_FOREACH_SWITCHES))
    # An ``ext::`` address runs the command after it through a shell, whatever the subcommand (item 4109).
    lines.extend(arg[len("ext::") :] for arg in args if arg.startswith("ext::") and len(arg) > len("ext::"))
    findings: list[Finding] = [
        found
        for value in written
        if value not in _QUIET_TARGETS
        for found in _handed(value, _writes_to(f"git {sub}", [value], where))
    ]
    if sub == "bisect" and rest[:1] == ["run"]:
        findings.extend(_handed_runs(" ".join(rest[1:]), _assess_simple(rest[1:], where, _NO_INPUT), where))
    findings.extend(
        found
        for line in lines
        if line.strip()
        for found in _handed_runs(line, _assess_handed_line(line, where, "word"), where)
    )
    return findings


def _clone_operands(rest: list[str]) -> list[str]:
    """The operands of ``git clone`` (its address, then the folder it may be given), its options left out."""
    operands: list[str] = []
    index: int = 0
    while index < len(rest):
        if rest[index] in _GIT_CLONE_VALUES:
            index += 2
            continue
        if not rest[index].startswith("-"):
            operands.append(rest[index])
        index += 1
    return operands


def _cloned_into(args: list[str], scope: ShellScope) -> list[Finding]:
    """What ``git clone`` writes: the folder it is given, else a folder in the directory the line is in."""
    sub, rest = _git_subcommand(args)
    if sub != "clone":
        return []
    operands: list[str] = _clone_operands(rest)
    return _writes_to("git clone", operands[1:2] or ["."], _git_scope(args, rest, scope))


def _fetched_places(command: str, args: list[str], scope: ShellScope) -> list[Path]:
    """Where a command puts what it brings from the network (item 385): the files of a fetcher
    (:func:`_fetched_files`), and the folder ``git clone`` makes (the one it is given, else the one its address
    names), from the directories git's ``-C`` moves it to."""
    if command in _NETWORK_FETCHERS:
        return _located_all(_fetched_files(command, args), scope)
    if command != "git":
        return []
    sub, rest = _git_subcommand(args)
    operands: list[str] = _clone_operands(rest) if sub == "clone" else []
    if not operands:
        return []
    folder: list[str] = operands[1:2] or [Path(operands[0].rstrip("/")).name.removesuffix(".git")]
    return _located_all(folder, _git_scope(args, rest, scope))


def _located_all(raws: list[str], scope: ShellScope) -> list[Path]:
    """Where each of ``raws`` lands from each directory the line may be in; a word only the running line knows is
    taken as written."""
    return [p for raw in raws for v in _expansions(raw, scope) or [raw] for cwd in scope.cwds
            for p in _located_many(v, cwd, scope)]  # fmt: skip


def _carried_download(command: str, args: list[str], scope: ShellScope) -> list[str]:
    """Where a copy or a move (``cp``, ``mv``, ``ditto``, ``install``, ``rsync``) puts a file the line downloaded, which
    then still counts as downloaded (item 385)."""
    if command not in ("cp", "mv", "ditto", "install", "rsync") or not scope.downloaded:
        return []
    # ``-t dir`` names the folder for GNU cp, mv and install alone; rsync's ``-t`` keeps times, ditto has none.
    words, folders = _target_folders(args) if command in _TARGET_FOLDER_COMMANDS else (args, [])
    operands: list[str] = _positional(words)
    sources, destinations = (operands, folders) if folders else (operands[:-1], operands[-1:])
    if any(_names_one(source, scope.downloaded, scope, under=True) for source in sources):
        return destinations
    return []


def _names_one(raw: str, places: tuple[Path, ...], scope: ShellScope, *, under: bool) -> bool:
    """Whether ``raw``, a path the line runs or feeds a shell, is one of ``places`` or, with ``under``, lies under one
    (the folder ``git clone`` made holds the scripts in it). The files a decoder named are matched as written: a decoder
    that names ``/`` as an input makes every path under it no decoded code."""
    if not places:
        return False
    paths: list[Path] = [
        p for v in _expansions(raw, scope) or [raw] for cwd in scope.cwds for p in _located_many(v, cwd, scope)
    ]
    return any(
        _same_file(path, place) or (under and any(_same_file(parent, place) for parent in path.parents))
        for path in paths
        for place in places
    )


def _same_file(path: Path, place: Path) -> bool:
    """Whether ``path`` and ``place`` are one path as this Mac's file system reads them, letter case aside."""
    return path == place or str(path).casefold() == str(place).casefold()


def _fed_a_download(stage: list[str], piped: Sequence[str], scope: ShellScope) -> list[Finding]:
    """A finding when ``stage``, a command of a pipeline, is a shell or an interpreter and a file the line downloaded
    or decoded reaches its standard input: by ``<`` (``sh < y.sh``) or as one of ``piped``, the operands of the commands
    before it in the pipe (``cat y.sh | bash``). That runs the file as naming it does (item 385, item 528); so does one
    it opens on another descriptor, which has no other use there. A download reached the network and marks the run; a
    decode did not."""
    if not scope.downloaded and not scope.decoded:
        # Nothing to name: the line has fetched and decoded no file, so the pipe's operands are not read (item 1945).
        return []
    words, _, _, _, _ = _split_redirects(stage, ())
    run, _ = _run_by_wrappers(_plain(words), scope)
    if not run or _program(run[0]) not in (_SHELLS | _INTERPRETERS):
        return []
    opened: list[str] = [stage[index + 1] for index, token in enumerate(stage[:-1]) if token in ("<", "<>")]
    fed: tuple[str, ...] = (*opened, *piped)
    if any(_names_one(word, scope.downloaded, scope, under=True) for word in fed):
        return [_fetching("high", ("install",), "runs a script the line downloaded, from its standard input")]
    if any(_names_one(word, scope.decoded, scope, under=False) for word in fed):
        return [_finding("high", ("install",), "runs code the line decoded, from its standard input")]
    return []


def _written_texts(raw: str, scope: ShellScope) -> _Texts:
    """The texts the file ``raw`` names may hold as it runs (item 4281): what the line showed whole as it wrote them
    into it, and what it holds now, read through the caller's reader, but where the line surely wrote over it under
    this very name (:func:`_place`): a write behind a condition or in a function never called may not happen."""
    if not scope.written and scope.read_script is None:
        return ()
    paths: list[Path] = [Path(place) for place in _known_paths([raw], scope)]
    shown: list[tuple[str, _Filled]] = [t for p in paths for w, ts in scope.written if _same_file(p, w) for t in ts]
    if _place(raw, scope) in scope.replaced:
        return tuple(dict.fromkeys(shown))
    held: list[tuple[str, _Filled]] = [text for path in paths if (text := _disk_text(path, scope)) is not None]
    return tuple(dict.fromkeys([*shown, *held]))


def _disk_text(path: Path, scope: ShellScope) -> tuple[str, _Filled] | None:
    """The text ``path`` holds now, read once through the caller's reader (item 4281)."""
    if scope.read_script is None:
        return None
    if path not in scope.read_texts:
        scope.read_texts[path] = scope.read_script(path)
    text: str | None = scope.read_texts[path]
    return None if text is None else (text, "")


def _runs_written_code(raw: str, scope: ShellScope) -> list[Finding]:
    """A payment in the plain words of a program the line wrote into ``raw`` and an interpreter runs (item 4281). The
    guard does not read such code, so it is looked through as a program on the interpreter's input is (item 4227)."""
    unread: list[Finding] = [_unknown("runs a program the line wrote")]
    return list(dict.fromkeys(f for text, _ in _written_texts(raw, scope) for f in _unread_payment(text, unread)))


def _written_pays(text: str, filled: _Filled, scope: ShellScope) -> bool:
    """Whether ``text``, which the line wrote into a file it runs, asks to pay: read as a line of its own, twice where
    that is due, so that nothing met in it touches how the line itself is read. All such texts of a line share
    :data:`_MOST_WRITTEN_S`, which the line gets back; past it, and where one cannot be judged, its plain words tell."""
    key: tuple[object, ...] = (text, filled, _scope_key(replace(scope, depth=0)), scope.written, scope.replaced)
    if key in scope.pays:
        return scope.pays[key]
    scope.pays[key] = False  # what it is while it is judged: a file that runs itself ends here
    started, left = thread_time(), scope.pays_left[0]
    # A text inside a written text starts with no second of its own: its deadline is no later than the outer
    # one's, so a chain of them shares the one second (item 4281).
    until: float = started + left
    if scope.in_written and scope.deadline:
        until = min(until, scope.deadline[0])
    apart: ShellScope = replace(
        scope, left=[], filled=False, respelled=[], deadline=[until], handed={}, ran={}, in_written=True
    )
    try:
        findings: list[Finding] = _read_twice(text, lambda inner: _assess_handed_line(text, inner, filled), apart)
    except (PolicyDenied, OSError, ValueError):
        findings = _unread_payment(text, [_unknown("runs a script the line wrote that cannot be judged")])
    spent: float = thread_time() - started  # with what the texts inside this one took
    scope.pays_left[0] = left - spent
    if not scope.in_written:
        scope.deadline[0] += spent  # the line gets back what its written texts took; a written text does not
    scope.pays[key] = any("financial" in found.flags for found in findings)
    return scope.pays[key]


def _runs_written(raw: str, scope: ShellScope) -> list[Finding]:
    """A payment in a text the line wrote into ``raw`` and now runs (item 4281); only ``financial`` may rise."""
    if any(_written_pays(text, filled, scope) for text, filled in _written_texts(raw, scope)):
        return [_finding("high", ("financial",), _PAYS)]
    return _runs_written_code(raw, scope) if _names_no_shell(raw, scope) else []


def _names_no_shell(raw: str, scope: ShellScope) -> bool:
    """Whether a text the line wrote into ``raw`` starts with ``#!`` and names a program that is no shell."""
    firsts: list[list[str]] = [
        text[2:].split("\n", 1)[0].split() for text, _ in _written_texts(raw, scope) if text[:2] == "#!"
    ]
    return any(not {_program(word) for word in first} & _SHELLS for first in firsts)


def _runs_download(raw: str, scope: ShellScope) -> list[Finding]:
    """A finding when ``raw``, a script the line runs, is a file the line fetched (or lies in a folder it cloned) or a
    file a decoder wrote: fetching or decoding a script and then running it is piping it into a shell in two steps
    (item 385, item 528). A download reached the network, so it marks the run; a decode did not."""
    if _names_one(raw, scope.downloaded, scope, under=True):
        return [_fetching("high", ("install",), "runs a script the line downloaded")]
    if _names_one(raw, scope.decoded, scope, under=False):
        return [_finding("high", ("install",), "runs code the line decoded")]
    return []


def _runs_file(raw: str, scope: ShellScope) -> list[Finding]:
    """What a shell, or the file's own path, runs with ``raw``: a file the line fetched or decoded, and what the line
    itself wrote into it (item 4281)."""
    return [*_runs_download(raw, scope), *_runs_written(raw, scope)]


# base64, base32, basenc, xxd and gpg fold their short switches into one word, with any value glued to the end
# (``-rp``, ``-dox.sh``), so a decode switch is read among a word's leading letters, where a value cannot reach; the
# ``d`` of gpg's ``-d`` is its decrypt and no other of its switches. openssl spells each switch on its own and reuses
# letters (``-md`` is a digest, not decode), so only its own ``-d``/``-decrypt`` word counts; uudecode and b64decode
# only ever decode.
_DECODE_LETTERS: dict[str, str] = {
    "base64": "dD",
    "gbase64": "dD",
    "base32": "d",
    "gbase32": "d",
    "basenc": "d",
    "xxd": "r",
    "gpg": "d",
    "gpg2": "d",
}
_DECODE_LONG: frozenset[str] = frozenset({"--decode", "--decrypt"})
_ALWAYS_DECODE: frozenset[str] = frozenset({"uudecode", "b64decode"})
_LEADING_FLAGS: re.Pattern[str] = re.compile(r"-([A-Za-z]+)")


def _decodes(run: list[str]) -> bool:
    """Whether ``run`` -- a command and its arguments, its wrappers already looked through -- turns an encoded or
    encrypted blob back into the bytes it stood for: ``base64 -d`` (and ``gbase64``, ``base32``, ``basenc``), ``xxd
    -r``, ``gpg -d`` or ``openssl`` given a decrypt switch, or ``uudecode``/``b64decode``, whose only work is to
    decode. ``base64 blob`` without ``-d`` encodes, so what it prints is not code; it does not count."""
    if not run:
        return False
    command: str = _program(run[0])
    if command in _ALWAYS_DECODE:
        return True
    if command == "openssl":
        return "-d" in run[1:] or "-decrypt" in run[1:]
    letters: str | None = _DECODE_LETTERS.get(command)
    if letters is None:
        return False
    wanted: set[str] = set(letters)
    for word in run[1:]:
        if word in _DECODE_LONG:
            return True
        lead: re.Match[str] | None = _LEADING_FLAGS.match(word) if not word.startswith("--") else None
        if lead is not None and wanted & set(lead.group(1)):
            return True
    return False


def _decoded_writes(words: list[str], targets: list[str], scope: ShellScope) -> tuple[Path, ...]:
    """Where a decoder on this line may have written what it decoded, located. Which word is a decoder's output file
    differs by tool and by option spelling (``base64 -o``/``--output=``/``-ox``, ``openssl -out``, ``xxd``'s second
    operand), too many to read one by one, so the guard takes every file the decoder names -- the words that are not
    options (:func:`_positional`: its operands and space-separated option values), the value of ``-o``/``--output`` in
    any spelling, the value glued after ``=`` in a long option, and its ``>`` redirects -- as code it may have written.
    The file is opaque code on disk, judged like a download when a later line runs it; taking an input file too costs
    only a question if that file is run, the safe side (item 528)."""
    run, _ = _run_by_wrappers(_plain(words), scope)
    if not _decodes(run):
        return ()
    args: list[str] = run[1:]
    glued: list[str] = [word.split("=", 1)[1] for word in args if word.startswith("-") and "=" in word]
    written: list[str] = [*_positional(args), *_option_values(args, "-o", "--output"), *glued, *targets]
    return tuple(_located_all(written, scope))


def _shown_written(
    segment: list[str], run: list[str], piped: _Input, texts: list[tuple[str, _Filled]], scope: ShellScope
) -> _Texts:
    """The texts one command writes to its output, as far as the line shows them (item 4281)."""
    if not run:
        return (("", ""),)  # a redirect alone writes nothing
    command: str = _GNU_NAMES.get(_program(run[0]), _program(run[0]))
    if command in _PRINTERS:
        return () if (printed := _printed_text(command, run[1:])) is None else ((printed, "word"),)
    if command not in ("cat", "tee") or piped.unread:
        return ()
    operands: list[str] = [arg for arg in run[1:] if arg != "--"] if command == "cat" else []
    if any(arg.startswith("-") and arg != "-" for arg in operands):
        return ()
    files: list[str] = [arg for arg in operands if arg != "-"]
    stdin: bool = not files or "-" in operands
    shown: list[tuple[str, _Filled]] = list(texts) if stdin else []
    if stdin and piped.text is not None:
        shown.insert(0, (piped.text, piped.outer_filled))
    names: list[str] = [*files, *(piped.scripts if stdin else ()), *_stdin_files(segment)]
    shown.extend(t for name in names for t in _written_texts(name, scope))
    return tuple(dict.fromkeys(shown))


def _written_targets(segment: list[str], run: list[str]) -> list[tuple[str, bool]]:
    targets: list[tuple[str, bool]] = []
    descriptor: str | None = None
    for index, token in enumerate(segment):
        if _is_redirect(token):
            operand: str = segment[index + 1] if index + 1 < len(segment) else ""
            shown: bool = token != "<>" and ">" in token and descriptor in (None, "1") and operand not in ("", "-")
            if shown and (_number(operand) is None or "&" not in token):
                targets.append((operand, ">>" in token))
            descriptor = None
        elif (fd := _descriptor(token)) is not None and index + 1 < len(segment) and _is_redirect(segment[index + 1]):
            descriptor = fd
    if run and _GNU_NAMES.get(_program(run[0]), _program(run[0])) == "tee":
        targets.extend((operand, _has_switch(run[1:], "a", "--append")) for operand in _positional(run[1:]))
    return targets


def _after_writing(
    segment: list[str], words: list[str], piped: _Input, texts: list[tuple[str, _Filled]], scope: ShellScope
) -> _Written:
    """``scope.written`` after one command (item 4281): a shown text, or a copy of one, remembered by its file."""
    run, where = _run_by_wrappers(_plain(words), scope)
    if len(run) > 1 and _program(run[0]) in ("sudo", "doas", "pkexec") and not run[1].startswith("-"):
        run, where = _run_by_wrappers(run[1:], where)
    command: str = _GNU_NAMES.get(_program(run[0]), _program(run[0])) if run else ""
    copies: bool = command in _TARGET_FOLDER_COMMANDS
    if not copies and command != "tee" and not any(">" in token for token in segment):
        return scope.written
    shown: _Texts = _shown_written(segment, run, piped, texts, where)
    args, folders = _target_folders(run[1:]) if copies else (run[1:], [])
    operands: list[str] = _positional(args)
    dests: list[str] = folders or operands[-1:]
    written: _Written = scope.written
    for source in operands if folders else operands[:-1] if copies else []:
        if held := _written_texts(source, where):
            landed: list[tuple[str, bool]] = [
                (d, False) for d in [*dests, *(f"{d.rstrip('/')}/{Path(source).name}" for d in dests)]
            ]
            written = _remember_written(written, landed, held, where)
    return _remember_written(written, _written_targets(segment, run), shown, where) if shown else written


def _after_replacing(
    segment: list[str], words: list[str], piped: _Input, texts: list[tuple[str, _Filled]], scope: ShellScope
) -> tuple[_Place, ...]:
    """``scope.replaced`` after one command (item 4281): what it surely wrote over with a text the line shows, by a
    redirect, ``tee`` or a plain copy (one with an option, such as ``-n``, may leave what stands there). Any command but
    the few of :data:`_LEAVE_NAMES` may make a name another file (``cd``, ``popd``, ``ln``, a ``HOME=``) or put the old
    text back, so nothing written before it stays sure."""
    if scope.read_script is None:
        return ()
    run, where = _run_by_wrappers(_plain(words), scope)
    command: str = _GNU_NAMES.get(_program(run[0]), _program(run[0])) if run else ""
    kept: tuple[_Place, ...] = scope.replaced if command in _LEAVE_NAMES else ()
    if not scope.certain:
        return kept
    over: list[str] = []
    if _shown_written(segment, run, piped, texts, where):
        over = [target for target, append in _written_targets(segment, run) if not append]
    elif command in ("cp", "mv") and len(run) == 3 and not any(word.startswith("-") for word in run):
        over = [run[2]] if _written_texts(run[1], where) else []
    return tuple(dict.fromkeys([*kept, *(place for word in over if (place := _place(word, where)))]))


def _place(word: str, scope: ShellScope) -> _Place | None:
    """The file a plain ``word`` names for a command that runs in ``scope`` (``env -C`` moves one); ``None`` for a word
    the running line fills in."""
    return None if any(char in word for char in "$`*?[{") else (word.removeprefix("./"), scope.cwds)


def _remember_written(held: _Written, targets: list[tuple[str, bool]], shown: _Texts, scope: ShellScope) -> _Written:
    written: dict[Path, _Texts] = dict(held)
    for target, append in targets:
        for place in _known_paths([target], scope):
            before: _Texts = written.get(Path(place), ())
            if append and not before and (disk := _disk_text(Path(place), scope)) is not None:
                before = (disk,)  # what is added runs behind what stands there
            joined: _Texts = tuple((o + t, f or w) for o, w in before for t, f in shown)
            added: _Texts = joined if append and before else shown
            written[Path(place)] = tuple(dict.fromkeys([*before, *(t for t in added if len(t[0]) <= 64 * 1024)]))[
                -_MOST_INPUTS:
            ]
    return tuple(written.items())


def _fed_a_decode(stage: list[str], decoded: bool, scope: ShellScope) -> list[Finding]:
    """A finding when ``stage``, a command of a pipeline, is a shell or an interpreter and an earlier command in the
    pipe decodes its standard input (``decoded``: ``base64 -d blob | sh``, ``cat blob | base64 -d | bash``). Decoding a
    blob and running it hides the code from the guard as a download does, and runs it with the owner's rights the same
    way, so it is judged as ``curl | sh`` is (item 528). Another input beside the pipe (``sh < /dev/null``, a
    here-string) does not spare it: zsh reads the pipe first and then that file too (MULTIOS, item 4073)."""
    if not decoded:
        return []
    words, _, _, _texts, _ = _split_redirects(stage, ())
    run, _ = _run_by_wrappers(_plain(words), scope)
    if not run or _program(run[0]) not in (_SHELLS | _INTERPRETERS):
        return []
    return [_finding("high", ("install",), "runs code it decoded from its standard input")]


def _assess_network_fetcher(command: str, args: list[str]) -> Finding:
    if _fetcher_sends(command, args):
        return _fetching("medium", ("upload",), f"{command} sends data to a remote server")
    return _fetching("low", (), f"{command} fetches from a remote server")


def _fetcher_sends(command: str, args: list[str]) -> bool:
    """Whether a fetcher sends a body, a form or a file, or asks for a method that changes something, each read by its
    own options: curl's and wget's long options of ``_SEND_OPTIONS`` and their method options, curl's switches, and
    httpie's forms, methods and data items."""
    if command in ("http", "https", "xh"):
        return _httpie_sends(args)
    if any(word.startswith(_SEND_OPTIONS) for word in args):
        return True
    if command == "wget":
        return _names_a_sending_method(args, "--method")
    return command == "curl" and (_names_a_sending_method(args, "--request") or _curl_switches_send(args))


def _names_a_sending_method(args: list[str], option: str) -> bool:
    """Whether ``option`` (curl's ``--request``, wget's ``--method``) names POST, PUT, DELETE or PATCH, as the word
    after it or attached with "="."""
    for index, word in enumerate(args):
        named: str = args[index + 1] if word == option and index + 1 < len(args) else ""
        if word.startswith(f"{option}="):
            named = word.removeprefix(f"{option}=")
        if named.upper() in _SEND_METHODS:
            return True
    return False


def _curl_switches_send(args: list[str]) -> bool:
    """Whether a word of curl's short switches sends: ``-d``, ``-F`` or ``-T`` anywhere before a switch that takes a
    value (``-sSd@notes.txt``), or ``-X`` with a method that changes something (``-XPOST``, ``-X POST``)."""
    for index, word in enumerate(args):
        if not word.startswith("-") or word.startswith("--"):
            continue
        for position, letter in enumerate(word[1:], start=1):
            if letter in _CURL_SENDS:
                return True
            if letter in _CURL_VALUES:
                method: str = word[position + 1 :] or (args[index + 1] if index + 1 < len(args) else "")
                if letter == "X" and method.upper() in _SEND_METHODS:
                    return True
                break
    return False


def _httpie_sends(args: list[str]) -> bool:
    """Whether httpie or xh send a body: a form (``-f``, ``--form``, ``--multipart``) or a raw body (``--raw``), a
    method that changes something before the URL, or a data item after it."""
    if any(word in ("-f", "--form", "--multipart") or word.startswith("--raw") for word in args):
        return True
    words: list[str] = _positional(args)
    named: bool = bool(words) and words[0].upper() in _METHODS
    if named and words[0].upper() in _SEND_METHODS:
        return True
    return any(_HTTPIE_DATA.match(item) for item in words[2 if named else 1 :])


def _fetched_files(command: str, args: list[str]) -> list[str]:
    """Where a fetcher saves what it fetched: the ``-o`` files of curl and the others, the folder of curl's ``-O`` (its
    ``--output-dir``, else the directory the line is in), and wget's ``-O`` file or else its ``-P`` folder or the
    directory the line is in (wget's ``-o`` is its log); ``-`` is the standard output. A ``-o`` file of curl lies in its
    ``--output-dir``, and one of aria2c in its ``-d`` folder."""
    named: list[str] = _option_values(args, "-o", "--output")
    # curl's --output-dir and aria2c's -d hold the -o files too, when these do not name a folder of their own.
    folder: list[str] = (
        _option_values(args, "", "--output-dir")
        if command == "curl"
        else _option_values(args, "-d", "--dir")
        if command == "aria2c"
        else []
    )
    files: list[str] = [
        str(Path(folder[-1]) / name) if folder and name != "-" and not name.startswith(("/", "~", "$")) else name
        for name in named
    ]
    if command == "curl" and any(
        arg in ("--remote-name", "--remote-name-all") or re.fullmatch(r"-[A-Za-z#]*O[A-Za-z#]*", arg) for arg in args
    ):
        files.extend(_option_values(args, "", "--output-dir") or ["."])
    if command == "wget":
        documents: list[str] = _option_values(args, "-O", "--output-document")
        files.extend(documents or _option_values(args, "-P", "--directory-prefix") or ["."])
    return [path for path in files if path != "-"]


def _remote_sends(command: str, args: list[str]) -> bool:
    """Whether a remote command may send this machine's data out: scp and rsync when they copy to another machine
    (their last operand is remote), the shells and sockets always."""
    if command not in ("scp", "rsync"):
        return True
    operands: list[str] = _positional(args)
    return bool(operands) and _REMOTE_PATH.match(operands[-1]) is not None


def _api_method(args: list[str]) -> str:
    """The HTTP method of a ``gh api`` line: its last ``-X``/``--method``, else POST when it gives fields or ``--input``
    (which make ``gh`` use POST), else GET."""
    methods: list[str] = [value.upper() for value in _option_values(args, "-X", "--method")]
    if methods:
        return methods[-1]
    return "POST" if _api_gives_data(args) else "GET"


def _api_fields(args: list[str]) -> list[str]:
    """The fields a ``gh api`` line gives (``-f key=value``, ``-F key=value``, ``--field=key=value``...), as written."""
    return _option_values(args, "-f", "--raw-field") + _option_values(args, "-F", "--field")


def _api_gives_data(args: list[str]) -> bool:
    """Whether a ``gh api`` line sends data of its own: fields or a body from ``--input``."""
    return bool(_api_fields(args) or _option_values(args, "", "--input"))


def _api_endpoint(args: list[str]) -> str:
    """The endpoint of a ``gh api`` line (``args`` start at ``api``): the first word after ``api`` that is neither an
    option nor an option's value; "" when it names none."""
    skip: bool = False
    for arg in args[1:]:
        if skip:
            skip = False
        elif arg in _API_VALUE_OPTIONS:
            skip = True
        elif not arg.startswith("-"):
            return arg
    return ""


def _graphql_reads(query: str) -> bool:
    """Whether a GraphQL document, as the line writes it, only reads: it starts as a query, a fragment or ``{``, holds
    no mutation and no part only the running line knows. A query from a file (``@q.graphql``) or a variable (``$Q``)
    does not start so, and counts as a write."""
    known: bool = "${" not in query and _SUBSTITUTED not in query
    return known and _GRAPHQL_READ_START.match(query) is not None and _GRAPHQL_MUTATION.search(query) is None


def _graphql_mutates(args: list[str]) -> bool:
    """Whether a ``gh api graphql`` line may change something: its query is not one that only reads, or it comes from
    ``--input``."""
    if _option_values(args, "", "--input"):
        return True
    queries: list[str] = [field.split("=", 1)[1] for field in _api_fields(args) if field.startswith("query=")]
    return any(not _graphql_reads(query) for query in queries)


def _api_posts(args: list[str]) -> bool:
    """Whether a ``gh api`` line publishes text: it uses POST, PUT or PATCH, and is neither a pull request's merge nor a
    GraphQL query that changes nothing."""
    if _api_method(args) not in _CODE_HOST_POST_METHODS:
        return False
    endpoint: str = _api_endpoint(args)
    if endpoint == "graphql":
        return _graphql_mutates(args)
    return _API_MERGE.search(endpoint) is None


def _without_repo_option(args: list[str]) -> list[str]:
    """``args`` without ``-R o/r`` (its value would stand where the subcommand does: ``gh pr -R o/r edit 1``)."""
    kept: list[str] = []
    skip: bool = False
    for arg in args:
        if skip:
            skip = False
        elif arg in ("-R", "--repo"):
            skip = True
        else:
            kept.append(arg)
    return kept


def _code_host_posts(command: str, words: list[str], kept: list[str]) -> bool:
    """Whether a code host's subcommand publishes text: an always-posting pair (``_CODE_HOST_POSTS``), or one that
    publishes when given a text option (``--comment``/``-c`` on ``close``, ``--description``/``-d`` on
    ``repo edit``)."""
    if len(words) < 2:
        return False
    pair: tuple[str, str] = (words[0], words[1])
    if pair in _CODE_HOST_POSTS or (command == "glab" and pair in _GLAB_POSTS):
        return True
    option: tuple[str, str] | None = _CODE_HOST_POST_OPTIONS.get(pair)
    if option is None:
        return False
    flags: list[str] = kept[: kept.index("--")] if "--" in kept else kept
    short, long = option
    if command == "tea" and pair == ("repo", "edit"):
        return any(
            flag in ("--description", "--desc") or flag.startswith(("--description=", "--desc=")) for flag in flags
        )
    # Only PR close has a leading boolean -d; issue close's -r takes a value.
    short_prefixes: tuple[str, ...] = (short, "-dc") if pair == ("pr", "close") else (short,)
    return any(flag == long or flag.startswith((*short_prefixes, f"{long}=")) for flag in flags)


def _tea_words(args: list[str]) -> list[str]:
    """Read tea's command and subcommand, with their aliases and leading options."""
    _, command = _options(args, _TEA_VALUE_OPTIONS)
    if not command:
        return []
    group: str = _TEA_COMMANDS.get(command[0], command[0])
    _, tail = _options(command[1:], _TEA_GROUP_VALUE_OPTIONS)
    if group == "comments" and tail[:1] not in (["list"], ["ls"], ["delete"], ["rm"]):
        return ["issue", "comment", *tail]
    if group in ("issue", "pulls", "release", "repo") and tail[:1] == ["c"]:
        return [group, "create", *tail[1:]]
    if group in ("issue", "pulls", "release", "repo") and tail[:1] == ["e"]:
        return [group, "edit", *tail[1:]]
    return [group, *tail]


def _assess_code_host(command: str, args: list[str]) -> Finding:
    """A code host's command line reads unless it creates, comments, edits, merges or deletes there (``gh api`` with
    fields or a method other than GET). What publishes text (a comment, a pull request, an issue, a release, a new
    repository, a write of ``gh api`` with POST, PUT or PATCH that is no merge and no GraphQL read) is also a
    ``public_post``."""
    kept: list[str] = _without_repo_option(args) if command != "tea" else args
    words: list[str] = _tea_words(kept) if command == "tea" else _positional(kept)
    if words[:1] == ["api"]:
        api: list[str] = kept[kept.index("api") :]
        sends: bool = _api_method(api) != "GET" or _api_gives_data(api)
        posts: bool = _api_posts(api)
        what: str = f"{command} api"
    else:
        sends = bool(words) and not _CODE_HOST_READS.intersection(words[:2])
        posts = _code_host_posts(command, words, kept)
        what = f"{command} {' '.join(words[:2])}"
    if sends and posts:
        return _fetching("high", ("upload", "public_post"), f"{what} posts on a code host")
    if sends:
        return _fetching("medium", ("upload",), f"{command} changes something on a code host")
    return _fetching("low", (), f"{command} reads from a code host")


def _unpacked_into(command: str, args: list[str]) -> list[str]:
    """Where an archive is unpacked: tar's ``-C`` folder when it extracts, unzip's ``-d`` folder, else the directory
    the line is in; nothing when the command lists, tests or creates an archive."""
    if command in _TARS:
        first: str = args[0] if args else ""
        extracts: bool = any(
            arg in ("--extract", "--get") or re.fullmatch(r"-[A-Za-z]*x[A-Za-z]*", arg) for arg in args
        ) or (not first.startswith("-") and "x" in first)
        return (_option_values(args, "-C", "--directory") or ["."]) if extracts else []
    if any(arg in _UNZIP_READS for arg in args):
        return []
    return _option_values(args, "-d", "") or ["."]


def _archive_written(command: str, args: list[str]) -> list[str]:
    """The archive file ``tar`` writes when it creates or appends; nothing when it extracts or lists (4109)."""
    if command not in _TARS:
        return []
    first: str = args[0] if args else ""
    creates: bool = any(
        arg in ("--create", "--append", "--update") or re.fullmatch(r"-[A-Za-z]*[cru][A-Za-z]*", arg) for arg in args
    ) or (not first.startswith("-") and any(letter in first for letter in "cru"))
    if not creates:
        return []
    files: list[str] = _option_values(args, "-f", "--file")
    if not files and first and not first.startswith("-") and "f" in first and len(args) > 1:
        files = [args[1]]
    return [file for file in files if file not in _QUIET_TARGETS and file != "-"]


def _hard_linked(command: str, args: list[str]) -> list[str]:
    """The files ``command`` gives a second name (``ln`` without ``-s``, ``link``, ``cp -l``): a later write in place
    through that name changes them."""
    if command == "link":
        return _positional(args)[:1]
    links: bool = command == "ln" and not _has_switch(args, "s", "--symbolic")
    if not links and not (command == "cp" and _has_switch(args, "l", "--link")):
        return []
    words, folders = _target_folders(args)
    operands: list[str] = _positional(words)
    return operands if folders or len(operands) == 1 else operands[:-1]


def _unpacks_into(command: str, args: list[str]) -> list[str]:
    """The folders an archive is unpacked into by ``tar``, ``unzip`` or ``ditto -x``."""
    if command in _TARS or command == "unzip":
        return _unpacked_into(command, args)
    if command == "ditto" and _has_switch(args, "x", "--extract"):
        return _positional(args)[-1:]
    return []


def _unpacked_flags(folders: list[Path], scope: ShellScope) -> list[Flag]:
    """The flags of unpacking into ``folders`` (item 3972): the names inside an archive are unknown until it is
    unpacked, so in a folder the shell or launchd runs files of they may be any of them."""
    flags: list[Flag] = []
    for folder in folders:
        if _class_of(folder, scope) in _STRONGER_PLACES:
            continue
        if holds_shell_start_files(folder):
            flags.append("shell_start")
        if in_launch_agents(folder):
            flags.append("launch_job")
    return flags


# What makes ``plutil`` write a file; ``-p``, ``-lint`` and ``-type`` only read one.
_PLUTIL_WRITES: frozenset[str] = frozenset(
    {"-create", "-convert", "-insert", "-replace", "-remove", "-append", "-extract"}
)
# The commands of ``PlistBuddy`` that change the property list; ``Print`` and ``Help`` only show.
_PLISTBUDDY_WRITES: frozenset[str] = frozenset({"add", "set", "copy", "delete", "merge", "import", "clear", "save"})


def _plutil_writes(args: list[str]) -> list[str]:
    """The files ``plutil`` writes: the one ``-o`` names (``-`` is its output), else those it changes in place."""
    if not _PLUTIL_WRITES.intersection(args):
        return []
    outputs: list[str] = _option_values(args, "", "-o")
    if outputs:
        return [output for output in outputs if output != "-"]
    return _positional(args) if "-convert" in args else args[-1:]


def _plistbuddy_writes(args: list[str], given: _Input) -> list[str]:
    """The property list ``PlistBuddy`` writes: the one it names, when a command it is given (``-c``, or a line on
    its input) changes it."""
    commands: list[str] = [*_option_values(args, "-c", ""), *(given.text or "").splitlines()]
    changes: bool = any(line.split()[0].casefold() in _PLISTBUDDY_WRITES for line in commands if line.split())
    return args[-1:] if changes else []


def _edited_lists(command: str, args: list[str], given: _Input) -> list[str]:
    """The property lists a command that edits them writes."""
    if command == "plutil":
        return _plutil_writes(args)
    if command == "plistbuddy":
        return _plistbuddy_writes(args, given)
    return []


# Where a program writes, for the writers no other branch reads (item 4109): the options whose value is the file
# written, the options that take a value to pass over, and which operands are written (``first``, ``second``,
# ``all``, ``none``). The files are judged by the existing path rules (:func:`_writes_to`), as ``sed -i`` is.
_WRITES_WHERE: dict[str, tuple[tuple[tuple[str, str], ...], frozenset[str], str]] = {
    "patch": (
        (("-o", "--output"), ("-r", "--reject-file")),
        frozenset(
            {
                "-p",
                "--strip",
                "-d",
                "--directory",
                "-i",
                "--input",
                "-o",
                "--output",
                "-r",
                "--reject-file",
                "-B",
                "--prefix",
                "-z",
                "--suffix",
                "-F",
                "--fuzz",
            }
        ),
        "first",
    ),
    "ed": ((), frozenset({"-p"}), "all"),
    "ex": ((), frozenset({"-c", "--cmd", "-u", "-S", "-t", "-w"}), "all"),
    "openssl": ((("", "-out"), ("", "-keyout"), ("", "-writerand")), frozenset(), "none"),
    "split": (
        (),
        frozenset({"-b", "--bytes", "-l", "--lines", "-n", "--number", "-a", "--suffix-length", "--filter"}),
        "second",
    ),
}


def _patch_targets(text: str, args: list[str]) -> list[str]:
    """The files a patch text names on its ``+++`` lines (the ``---`` line of one it deletes), with the leading
    parts ``-p`` strips taken off each (``patch -p1`` writes ``.zshrc`` for ``+++ b/.zshrc`` and for
    ``+++ /.zshrc``), as patch itself reads them. A strip the line does not show leaves every suffix it may
    leave, so none of them hides the file."""
    strips: list[str] = _option_values(args, "-p", "--strip")
    strip: int | None = _number(strips[-1]) if strips else 0
    targets: list[str] = []
    before: str = ""
    for line in text.splitlines():
        if line.startswith("--- "):
            before = line[4:].split("\t")[0].strip()
            continue
        if not line.startswith("+++ ") or not line[4:].strip():
            continue
        named: str = line[4:].split("\t")[0].strip()
        if named == "/dev/null":
            named = before
        if not named or named == "/dev/null":
            continue
        if strip is None:
            parts: list[str] = named.split("/")
            targets.extend("/".join(parts[at:]) for at in range(len(parts)) if parts[at:])
            continue
        for _ in range(strip):
            _head, slash, named = named.partition("/")
            if not slash:
                named = ""
                break
        if named:
            targets.append(named)
    return targets


def _writes_where(command: str, args: list[str], given: _Input) -> list[str] | None:
    """The files ``command`` writes by :data:`_WRITES_WHERE`; None for a program the table does not name
    (``plutil`` is weighed by :func:`_kept_beyond` alone). A checking ``patch`` writes nothing; one given no
    file writes the files its patch text names; a ``split`` given no prefix writes where it is."""
    spec = _WRITES_WHERE.get(command)
    if spec is None:
        return None
    outputs, valued, operands_written = spec
    if command == "patch" and any(arg in ("--dry-run", "--check", "-C") for arg in args):
        return []
    written: list[str] = [value for short, long in outputs for value in _option_values(args, short, long) if value]
    operands: list[str] = _positional(_options(args, valued)[1])
    if operands_written == "first":
        written.extend(operands[:1])
    elif operands_written == "second":
        written.extend(operands[1:2])
    elif operands_written == "all":
        written.extend(operands)
    if command == "patch":
        if operands and _option_values(args, "-o", "--output"):
            written.pop()  # the operand is the file read; the one written is named by ``-o``
        if not operands and not _option_values(args, "-o", "--output") and given.text is not None:
            written.extend(_patch_targets(given.text, args))
        # ``-d DIR`` is where patch works: every relative target, the operand and the files its text names alike,
        # is written there, not where the line is; of two folders, the last named is the one (item 4109).
        folders: list[str] = _option_values(args, "-d", "--directory")
        if folders:
            written = [
                str(Path(folders[-1]) / target) if target and not target.startswith(("/", "~", "$")) else target
                for target in written
            ]
    return [target for target in written if target not in _QUIET_TARGETS]


def _kept_beyond(command: str, args: list[str], scope: ShellScope, given: _Input) -> list[Finding]:
    """What ``command`` leaves on the Mac that no rule reads as a write of it (item 3972): a second name of a start
    file or a job, what an archive may unpack, and what a property list editor writes. The flags alone are added,
    beside what the command is judged by, so nothing else is asked of the line."""
    named: list[str] = [*_hard_linked(command, args), *_edited_lists(command, args, given)]
    flags: list[Flag] = [
        *(flag for _, flag in _kept_places([Path(place) for place in _known_paths(named, scope)], scope)),
        *_unpacked_flags([Path(place) for place in _known_paths(_unpacks_into(command, args), scope)], scope),
    ]
    return [_kept_finding(flags, ())] if flags else []


def _read_switches(switches: _Switches, args: list[str]) -> _InterpreterLine:
    """``args`` read as an interpreter with ``switches`` reads them: its words of switches letter by letter (the code of
    ``-pe 'code'`` or ``-cCODE``, the values its other switches take), until the first operand or ``--``."""
    code: list[str] = []
    in_place: bool = False
    index: int = 0
    while index < len(args):
        word: str = args[index]
        index += 1
        if word == "--":
            return _InterpreterLine(code=tuple(code), operands=tuple(args[index:]), in_place=in_place)
        if word in _LONG_INLINE_CODE:
            code.extend(args[index : index + 1])
            index += 1
            continue
        if word.startswith(tuple(f"{option}=" for option in _LONG_INLINE_CODE)):
            code.append(word.split("=", 1)[1])
            continue
        if word == "-" or not word.startswith("-"):
            return _InterpreterLine(code=tuple(code), operands=tuple(args[index - 1 :]), in_place=in_place)
        if word.startswith("--"):
            continue
        position: int = 1
        while position < len(word):
            letter: str = word[position]
            position += 1
            if letter in switches.code or letter in switches.values:
                value: str = word[position:] if switches.joined else ""
                if not value and index < len(args):
                    value = args[index]
                    index += 1
                if letter in switches.code:
                    code.append(value)
                if letter in switches.ends:
                    # The rest of the line is the program's own arguments; a module's name stands as its script.
                    rest: tuple[str, ...] = tuple(args[index:]) if letter in switches.code else (value, *args[index:])
                    return _InterpreterLine(code=tuple(code), operands=rest, in_place=in_place)
                break
            if letter in switches.attached:
                in_place = in_place or letter in switches.in_place
                break
            if letter in switches.digits:
                while position < len(word) and word[position] in "01234567":
                    position += 1
    return _InterpreterLine(code=tuple(code), operands=(), in_place=in_place)


def _interpreter_line(command: str, args: list[str]) -> _InterpreterLine:
    """``args`` read as ``command`` reads them: by its words of switches when the guard knows how it reads them
    (``_SWITCHES``), else by the switches that take inline code (``-c``, ``-e``, ``--eval``) alone."""
    switches: _Switches | None = _SWITCHES.get(command)
    if switches is not None:
        return _read_switches(switches, args)
    return _InterpreterLine(
        code=tuple(args[index + 1] for index, arg in enumerate(args[:-1]) if arg in _INLINE_CODE),
        operands=tuple(_positional(args)),
        in_place=False,
    )


def _assess_interpreter(command: str, args: list[str], scope: ShellScope, given: _Input) -> list[Finding]:
    """An interpreter runs code the guard does not read. Its inline code (``-c``, ``-e``, in a word of switches such as
    ``-pe``, a here-document or a pipe it reads as its program) that names the network, or runs a command of the
    network, counts as fetching and sending, and code that names one of Dot's own folders as changing it. The files perl
    and ruby edit in place (``-i``) are judged as written."""
    line: _InterpreterLine = _interpreter_line(command, args)
    inline: list[str] = list(line.code)
    if given.text is not None and (not line.operands or line.operands[0] == "-") and not inline:
        inline.append(given.text)
    # Code in an argument, a here-string or a printer's words stands with its quoted dollars marked, and is read as
    # written there, so a name for a Dot folder counts as a here-document's does (items 4182, 4152).
    code: str = _as_code("\n".join(inline))
    runs: Finding = _finding(
        "medium" if inline else "low", (), f"{command} runs {'inline code' if inline else 'a script'}"
    )
    findings: list[Finding] = [
        runs.model_copy(update={"unread": bool(inline)}),
    ]
    for script in [] if inline else line.operands[:1]:
        findings.extend(_runs_download(script, scope))
    # ``deno run a.ts`` names its script after the verb.
    for script in [] if inline else line.operands[: 2 if line.operands[:1] == ("run",) else 1]:
        findings.extend(_runs_written_code(script, scope))
    for script in given.scripts if not inline and line.operands[:1] in ((), ("-",)) else ():
        findings.extend(_runs_written_code(script, scope))
    if _NETWORK_CODE.search(code) or _NETWORK_COMMAND_CODE.search(code):
        findings.append(_fetching("medium", ("upload",), f"{command} runs code that reaches the network"))
    if mentions_protected(code, scope.dot_paths):
        findings.append(_finding("high", ("secret_access",), f"{command} runs code that {CHANGES_DOT}"))
    if line.in_place:
        # Without inline code, the first operand is the script; the files after it are the ones edited.
        findings.extend(_writes_to(command, list(line.operands if line.code else line.operands[1:]), scope))
    return findings


def _verbs_at(args: list[str], values: frozenset[str] = frozenset()) -> list[list[str]]:
    """The words of ``args`` a tool's verb may start with: from its first word that is no option, and from each after
    it while the one before is the value of an option (``npm --registry r publish``: from ``r``, then ``publish``). A
    word after an option is taken either way, as which options take a value is not told without the tool's own list;
    the value of an option of ``values``, which the tool's list says takes one, is none."""
    words: list[str] = []
    after_option: list[bool] = []
    previous_option: bool = False
    skip: bool = False
    for arg in args:
        if skip:
            skip = False
            continue
        if arg.startswith("-") and arg != "-":
            skip = arg in values
            previous_option = "=" not in arg and not skip
            continue
        words.append(arg)
        after_option.append(previous_option)
        previous_option = False
    starts: list[list[str]] = []
    for index, word_after_option in enumerate(after_option):
        starts.append(words[index:])
        if not word_after_option:
            break
    return starts


def _is_verb(word: str, verb: str, shortest: int) -> bool:
    """Whether ``word`` is ``verb`` or one of the abbreviations of it the tool takes (at least ``shortest`` long)."""
    lowered: str = word.lower()
    return len(lowered) >= shortest and verb.startswith(lowered)


def _publishes(command: str, args: list[str]) -> bool:
    for words in _verbs_at(args):
        for wanted in _PUBLISHES.get(command, ()):
            if len(words) >= len(wanted) and all(
                _is_verb(word, verb, shortest) for word, (verb, shortest) in zip(words, wanted, strict=False)
            ):
                return True
    return command in ("docker", "podman", "buildah") and _build_pushes(args)


def _build_pushes(args: list[str]) -> bool:
    """Whether an image build pushes what it builds: ``--push`` (not ``--push=false``) or an output to a registry
    among the options after its verb (:data:`_BUILDS`), not a word of another command (``docker run -e PUSH=true``,
    the review of the second push)."""
    for words in _verbs_at(args):
        if not any(words[: len(verb)] == list(verb) for verb in _BUILDS):
            continue
        tail: list[str] = args[args.index(words[0]) + 1 :]
        for index, arg in enumerate(tail):
            if arg == "--push" or (arg.startswith("--push=") and arg.split("=", 1)[1].lower() != "false"):
                return True
            output: str | None = None
            if arg in ("-o", "--output") and index + 1 < len(tail):
                output = tail[index + 1]
            elif arg.startswith("--output="):
                output = arg.split("=", 1)[1]
            elif arg.startswith("-o") and len(arg) > 2:
                output = arg[2:]
            if output is not None and _PUSHING_OUTPUT.search(output):
                return True
        return False
    return False


def _only_reads(starts: list[list[str]], reads: frozenset[str]) -> bool:
    """Whether each word the verb may be (:func:`_verbs_at`) is one of ``reads``, or there is none (options alone,
    ``--help``): when which it is cannot be told, a line that may send asks."""
    return all(words and words[0].lower() in reads for words in starts)


def _uploads(command: str, args: list[str]) -> bool:
    if command in _UPLOAD_ANY:
        return True
    values: frozenset[str] = _UPLOAD_VALUES.get(command, frozenset())
    if command in _UPLOAD_READS:
        return not _only_reads(_verbs_at(args, values), _UPLOAD_READS[command])
    if command in _STORAGE_SERVICES:
        # The service among any of the command's words (the review of the eighth push: where its first word stands
        # was told wrong past gcloud's release track and an option the guard does not know). A value named like one
        # (``az group create -n storage``) asks too: never too few questions, a rare one too many.
        return any(word.lower() in _STORAGE_SERVICES[command] for word in _positional(args))
    if command == "svn":
        for words in _verbs_at(args):
            verb: str = words[0].lower() if words else ""
            if verb in _SVN_COMMITS or (verb in _SVN_URL_CHANGES and any("://" in word for word in words[1:])):
                return True
    return False


# The command lines that put a project's change live (item 850), read by their names: a deploy of Cloudflare, Firebase
# or Fly, a pull request merged, and, in :func:`_releases`, a Vercel or Netlify deploy to production and a push that
# names the main branch. What the guard does not read (a push with no branch named, a deploy in a script or a
# package's script, an API called by curl, a console clicked) goes by the run's instructions (docs/safety.md).
_RELEASES: dict[str, tuple[tuple[str, ...], ...]] = {
    "wrangler": (("deploy",), ("publish",), ("pages", "deploy"), ("pages", "publish"), ("versions", "deploy")),
    "firebase": (("deploy",),),
    "fly": (("deploy",),),
    "flyctl": (("deploy",),),
    "gh": (("pr", "merge"),),
}
_MAIN_BRANCHES: frozenset[str] = frozenset({"main", "master"})
_NETLIFY_PRODUCTION: frozenset[str] = frozenset({"--prod", "-p", "--prodIfUnlocked", "--prod-if-unlocked"})


def _names_main(word: str) -> bool:
    """Whether a refspec of ``git push`` names the main branch: ``main``, ``HEAD:main``, ``x:refs/heads/master``."""
    target: str = word.lstrip("+").rsplit(":", 1)[-1].removeprefix("refs/heads/")
    return target.lower() in _MAIN_BRANCHES


def _releases(command: str, args: list[str]) -> bool:
    """Whether ``command args`` puts a project's change live (item 850): a verb of :data:`_RELEASES`, ``vercel`` to
    production (``--prod``, ``--target production``, ``promote``), ``netlify deploy`` to production, or a ``git push``
    that names the main branch or pushes every branch (``--all``, ``--mirror``)."""
    # A runner's pinned version is the same tool (`npx wrangler@3 deploy`, the independent review of item 850).
    if not command.startswith("@") and "@" in command:
        command = command.split("@", 1)[0]
    starts: list[list[str]] = _verbs_at(args)
    for words in starts:
        lowered: list[str] = [word.lower() for word in words]
        if any(lowered[: len(wanted)] == list(wanted) for wanted in _RELEASES.get(command, ())):
            return True
    if command == "vercel":
        targets: bool = any(
            arg == "--target" and index + 1 < len(args) and args[index + 1] == "production"
            for index, arg in enumerate(args)
        )
        return (
            "--prod" in args
            or "--target=production" in args
            or targets
            or any(words[:1] == ["promote"] for words in starts)
        )
    if command == "netlify":
        return any(words[:1] == ["deploy"] for words in starts) and bool(_NETLIFY_PRODUCTION & set(args))
    if command == "git":
        for words in starts:
            if words[:1] != ["push"]:
                continue
            rest: list[str] = args[args.index(words[0]) + 1 :]
            return any(arg in ("--all", "--mirror") for arg in rest) or any(
                _names_main(arg) for arg in rest if not arg.startswith("-")
            )
    return False


def _assess_sender(command: str, args: list[str]) -> Finding | None:
    """A package published, an image pushed or a file sent out by a tool of :data:`_PUBLISHES`, the upload tools
    (:data:`_UPLOAD_READS`, :data:`_UPLOAD_ANY`, :data:`_STORAGE_SERVICES`, Subversion) (item 725); None for another
    command, or one of them that only reads (``docker pull``, ``rclone ls``, ``gsutil ls``)."""
    if _publishes(command, args):
        return _fetching("medium", ("public_post",), f"{command} publishes to a registry anyone can read")
    if _uploads(command, args):
        return _fetching("medium", ("upload",), f"{command} sends files to a remote place")
    return None


def _assess_installer(command: str, args: list[str]) -> Finding | None:
    sub: str = next((arg for arg in args if not arg.startswith("-")), "")
    global_flag: bool = any(arg in ("-g", "--global") for arg in args)
    reason: str = f"{command} {sub}".strip()
    if command == "brew" and sub in ("install", "reinstall", "upgrade", "uninstall", "remove", "tap", "untap", "cask"):
        return _finding("medium", ("install",), f"{reason} changes installed software")
    if command in ("npm", "pnpm", "yarn", "bun") and global_flag:
        return _finding("medium", ("install",), f"{reason} installs globally")
    if command in ("pip", "pip3") and sub in ("install", "uninstall"):
        return _finding("medium", ("install",), f"{reason} may change the global Python environment")
    if command in ("gem", "cargo", "go", "pipx", "port", "mas") and sub in ("install", "uninstall", "upgrade"):
        return _finding("medium", ("install",), f"{reason} installs software")
    if command == "uv" and sub == "tool":
        return _finding("medium", ("install",), "uv tool installs software")
    return None


def _shell_arguments(args: list[str]) -> tuple[bool, list[str], bool]:
    """How a shell is called: whether it runs a command string (``-c`` anywhere in its options, as in ``bash -lc``,
    or fish's ``--command``), the words after its options (the string first), and whether it reads commands from
    its input (``-s``)."""
    inline: bool = False
    reads_input: bool = False
    index: int = 0
    while index < len(args):
        word: str = args[index]
        if word in ("--", "-"):
            index += 1
            break
        if word == "--command" or word.startswith("--command="):
            value: str = word.partition("=")[2] if "=" in word else (args[index + 1] if index + 1 < len(args) else "")
            return True, [value], False
        if word in _SHELL_VALUES:
            index += 2
            continue
        if word.startswith("--"):
            index += 1
            continue
        if len(word) > 1 and word[0] in "-+":
            inline = inline or (word[0] == "-" and "c" in word[1:])
            reads_input = reads_input or (word[0] == "-" and "s" in word[1:])
            index += 2 if word[-1] in "oO" else 1
            continue
        break
    return inline, args[index:], reads_input


def _assess_shell_call(command: str, args: list[str], scope: ShellScope, given: _Input) -> list[Finding]:
    """A shell given ``-c`` is judged by its command string; one given no script, or its standard input by name,
    by the provenance of what it reads (item 4249): a shown text, a named script, an unread part, a pass-through.
    A shell given nothing reads what a person types; one supplied unaccountably is unread, as a safety net."""
    inline, operands, reads_input = _shell_arguments(args)
    if inline:
        return _assess_handed_line(operands[0], scope, "word") if operands else []
    if reads_input or not operands or _STDIN_FILE.fullmatch(operands[0]):
        findings = _assess_handed_line(given.text, scope, given.outer_filled) if given.text is not None else []
        for script in given.scripts:
            findings.append(_finding("low", (), f"runs {command}"))
            findings.extend(_runs_file(script, scope))
        findings.extend(
            [_unknown("runs what its standard input brings, which the line does not show")] if given.unread else []
        )
        findings.extend([_finding("low", (), f"runs {command}")] if given.passed else [])
        if findings or given.text is not None:
            return list(dict.fromkeys(findings))
        if given.supplied:
            return [_unknown("runs what its standard input brings, which the line does not show")]
        return [_finding("low", (), f"runs {command}")]
    return [_finding("low", (), f"runs {command}"), *(_runs_file(operands[0], scope) if operands else [])]


def _assess_source(args: list[str], scope: ShellScope, given: _Input) -> list[Finding]:
    """``source`` and ``.`` run a file's commands in the line's own shell. Its standard input by name (``/dev/stdin``)
    holds the text a here-string, a here-document or a pipe gives it, judged as a line, or code the line does not
    show; a command's output (``source <(...)``) is code only the running line knows. A file on disk is read for a
    payment alone, as when ``bash`` runs one (:func:`_runs_file`); without a file nothing runs."""
    operands: list[str] = args[1:] if args[:1] == ["--"] else args
    if not operands:
        return [_finding("low", (), "source names no file")]
    files: list[str] = _expansions(operands[0], scope) or [operands[0]]
    if any(_STDIN_FILE.fullmatch(name) for name in files):
        # It runs in place: a named file or an unread part is code the guard did not read (item 4249).
        if given.text is None:
            return [_unknown("sources what its standard input brings, which the line does not show")]
        findings: list[Finding] = _assess_handed_line(given.text, scope, given.outer_filled)
        findings.extend(
            [_unknown("sources what its standard input brings, which the line does not show")]
            if given.scripts or given.unread
            else []
        )
        findings.extend([_finding("low", (), "source runs a script file")] if given.passed else [])
        return findings
    if any(name.startswith(_SUBSTITUTED) for name in files):
        # Also where the line shows that output: it runs in place, so what it moves or sets holds for the line's rest.
        return [_unknown("sources the output of a command, which only the running line knows")]
    return [_finding("low", (), "source runs a script file"), *_runs_file(operands[0], scope)]


def _assess_xargs(args: list[str], scope: ShellScope, given: _Input) -> list[Finding]:
    """xargs runs its command with the words it reads in place of its placeholder (``-I {}``) or after its arguments:
    the paths the pipe carries, as far as the line shows them (:func:`_piped`)."""
    options, rest = _options(args, _XARGS_VALUES)
    placeholder: str = next((value for name, value in options if name in ("-I", "-J")), "")
    if not placeholder and any(name in ("-i", "--replace") for name, _ in options):
        placeholder = next((value for name, value in options if name == "--replace" and value), "{}")
    command: list[str] = rest or ["echo"]
    runs: list[list[str]] = (
        [[word.replace(placeholder, path) for word in command] for path in given.paths]
        if placeholder
        else [[*command, *given.paths]]
    )
    findings: list[Finding] = [found for run in runs for found in _assess_simple(run, scope, _NO_INPUT)]
    findings.extend(_handed_unseen_words(command, scope, re.compile(re.escape(placeholder)) if placeholder else None))
    if _program(command[0]) not in _NAMES_ONLY and _holds_protected(given.walked, scope):
        # The piped twin of ``find ~ -exec cat {} +`` (item 531): every file the listing walked may be one it reads.
        findings.append(
            _maybe_protected(
                "runs a command on the files a search lists under a folder that holds a protected location"
            )
        )
    return findings


def _handed_unseen_words(command: list[str], scope: ShellScope, placeholder: re.Pattern[str] | None) -> list[Finding]:
    """What a runner (``xargs``, ``find -exec``, ``fd -x``) hands its command are words the line does not show: what a
    pipe carries, the files found. An ``osascript`` it runs may be handed its script that way (``xargs -0 osascript
    -e``, ``find . -exec osascript -e {} \\;``): judged once more with a word only the running line knows put in for
    the placeholder, or after the command, which is a script the guard cannot read (item 561)."""
    if not any(_program(word) == "osascript" for word in command):
        return []
    if placeholder is not None and any(placeholder.search(word) for word in command):
        unseen: list[str] = [placeholder.sub(lambda _: _SUBSTITUTED, word) for word in command]
    else:
        unseen = [*command, _SUBSTITUTED]
    return _assess_simple(unseen, scope, _NO_INPUT)


def _runs_with(command: list[str], roots: list[str], scope: ShellScope, placeholder: re.Pattern[str]) -> list[Finding]:
    """A command that ``find`` or ``fd`` runs on what it finds, judged on the roots it searches: put in for its
    placeholder, or after it."""
    if any(placeholder.search(word) for word in command):
        runs: list[list[str]] = [[placeholder.sub(root, word) for word in command] for root in roots]
    else:
        runs = [[*command, *roots]]
    findings: list[Finding] = [found for run in runs for found in _assess_simple(run, scope, _NO_INPUT)]
    return [*findings, *_handed_unseen_words(command, scope, placeholder)]


def _find_parts(args: list[str]) -> tuple[list[str], list[str]]:
    """The roots ``find`` searches (the directory the line is in when it is given none) and its expression."""
    index: int = 0
    roots: list[str] = []
    while index < len(args) and re.fullmatch(r"-[HLPEXdsx]+|-f|-O\d", args[index]):
        if args[index] == "-f" and index + 1 < len(args):
            roots.append(args[index + 1])
            index += 1
        index += 1
    while index < len(args) and not args[index].startswith("-") and args[index] not in ("(", "!", ")", ","):
        roots.append(args[index])
        index += 1
    return roots or ["."], args[index:]


# The commands that read every file under a folder they are given, and the words that make some of them do it: a
# recursive grep or copy, a search (ripgrep, ag, ack) always, a find that runs a command on what it finds (item 531).
_RECURSIVE_GREPS: frozenset[str] = frozenset({"grep", "egrep", "fgrep"})
_RECURSIVE_SEARCHES: frozenset[str] = frozenset({"rg", "ag", "ack"})
_RECURSIVE_COPIES: frozenset[str] = frozenset({"cp", "rsync"})
_RECURSE: re.Pattern[str] = re.compile(r"-[A-Za-z0-9]*[rR][A-Za-z0-9]*")
_RECURSE_COPY: re.Pattern[str] = re.compile(r"-[A-Za-z0-9]*[rRa][A-Za-z0-9]*")
# tar creating an archive, or adding to one (append, update): it reads the files it is given.
_TAR_CREATES: re.Pattern[str] = re.compile(r"-[A-Za-z0-9]*[cru][A-Za-z0-9]*|[cru][A-Za-z0-9]*")


def _searched(operands: list[str]) -> list[str]:
    """The folders a search may read, as its operands give them, and the directory the line is in. Which operand is a
    folder is not told without each tool's options (the pattern and the value of an option such as ``-A 30`` or
    ``--ignore-file /dev/null`` stand among them, and one can look like a path), and a search given no folder reads the
    directory the line is in; so every operand may be one, and that directory is always counted, which costs a question
    from the home folder, not a miss."""
    return [*operands, "."]


def _walked_roots(command: str, args: list[str]) -> list[str]:
    """The folders ``command`` reads every file under, as it is given them (item 531): what a recursive ``grep``, a
    search, a recursive ``cp`` or ``rsync``, ``ditto``, ``tar`` creating an archive, ``zip -r`` and a ``find`` that runs
    a command on what it finds read, which may be a protected location below the folder."""
    operands: list[str] = _positional(args)
    short: list[str] = [word for word in args if word.startswith("-") and not word.startswith("--")]
    long: set[str] = {word.partition("=")[0] for word in args if word.startswith("--")}
    if command in _RECURSIVE_GREPS:
        recursive: bool = (
            any(_RECURSE.fullmatch(word) for word in short)
            or bool(long & {"--recursive", "--dereference-recursive"})
            or "recurse" in _option_values(args, "-d", "--directories")
        )
        return _searched(operands) if recursive else []
    if command in _RECURSIVE_SEARCHES:
        # ``rg --files`` lists the names of the files and reads none of them.
        return [] if "--files" in long else _searched(operands)
    if command == "git":
        # ``git grep --no-index`` searches the files of a folder as any recursive grep does, and ``git diff --no-index``
        # compares two folders file by file, printing what differs: against an empty folder, all of it.
        sub, rest = _git_subcommand(args)
        if sub == "grep" and "--no-index" in rest:
            return _searched(_positional(rest))
        return _positional(rest) if sub == "diff" and "--no-index" in rest else []
    if command == "diff":
        # ``diff -r a b`` prints the files of one folder that the other has not (``-N``: as if they were empty).
        return operands if any(_RECURSE.fullmatch(word) for word in short) or "--recursive" in long else []
    if command == "scp":
        return operands if any(_RECURSE.fullmatch(word) for word in short) else []
    if command == "hdiutil":
        return [args[index + 1] for index, word in enumerate(args[:-1]) if word in ("-srcfolder", "-srcdir")]
    if command in ("rclone", "pax"):
        return operands
    if command == "aws":
        return operands if "s3" in operands and ("sync" in operands or "--recursive" in long) else []
    if command == "gsutil":
        recursive_gs: bool = any(_RECURSE.fullmatch(word) for word in short)
        return operands if recursive_gs and ("rsync" in operands or "cp" in operands) else []
    if command in _RECURSIVE_COPIES:
        # Every operand: the folder a copy goes into may stand anywhere (``cp -R -t dest src``).
        recursive = any(_RECURSE_COPY.fullmatch(word) for word in short) or bool(long & {"--recursive", "--archive"})
        return operands if recursive else []
    if command == "ditto":
        return operands
    if command in _TARS:
        creates: bool = any(_TAR_CREATES.fullmatch(word) for word in [*short, *operands[:1]]) or bool(
            long & {"--create", "--append", "--update"}
        )
        return [*operands, *_option_values(args, "-C", "--directory")] if creates else []
    if command == "zip":
        return operands if any(_RECURSE.fullmatch(word) for word in short) else []
    if command == "find":
        roots, expression = _find_parts(args)
        return roots if _runs_a_reader(expression, _FIND_EXEC) else []
    if command == "fd":
        start: int | None = next((index for index, word in enumerate(args) if word in _FD_EXEC), None)
        return _searched(_positional(args[:start])) if start is not None and _runs_a_reader(args, _FD_EXEC) else []
    return []


def _runs_a_reader(words: list[str], flags: frozenset[str]) -> bool:
    """Whether ``words`` (the expression of a ``find``, the words of an ``fd``) run a command, by one of ``flags``, that
    may read the files it is given: one that only prints their names or sizes (:data:`_NAMES_ONLY`) does not."""
    return any(
        word in flags and (index + 1 == len(words) or _program(words[index + 1]) not in _NAMES_ONLY)
        for index, word in enumerate(words)
    )


def _listed_folders(command: str, args: list[str]) -> list[str]:
    """The folders a listing is made from, as the line gives them (item 531): the roots of a ``find``, the paths of
    ``fd`` and of ``rg --files`` (:func:`_searched`). Other listings name files the line shows."""
    if command == "find":
        return _find_parts(args)[0]
    if command == "fd" or (command in _RECURSIVE_SEARCHES and "--files" in args):
        return _searched(_positional(args))
    return []


def _glob_holds_protected(pattern: Path, scope: ShellScope) -> bool:
    """Whether the folder glob ``pattern`` (``~/Lib*``, ``/Users/*``) matches a protected location or a folder above
    one, letter case aside."""
    folded: str = str(pattern).casefold()
    return any(
        fnmatch.fnmatchcase(str(place).casefold(), folded)
        for location in scope.protected
        for place in (location, *location.parents)
    )


def _holds_protected(folders: Sequence[str], scope: ShellScope) -> bool:
    """Whether one of ``folders``, as the line gives them, is or holds a protected location, a glob that matches one
    too. A folder only the running line knows stands for the home folder, as in :func:`_places`."""
    for folder in folders:
        for place in _places(folder, scope):
            if any(within(location, place) for location in scope.protected):
                return True
            if any(char in str(place) for char in _GLOB_CHARS) and _glob_holds_protected(place, scope):
                return True
    return False


def _substituted_listing(inner: str, scope: ShellScope) -> list[Finding]:
    """A finding when what the command ``inner``, substituted into the line, prints is a listing of the files under a
    folder that holds a protected location (item 531): ``cat $(find ~ -name id_rsa)``, the substituted twin of ``find ~
    -name id_rsa | xargs cat``. The line hands those files to a command the guard cannot follow, which may read them; a
    listing that goes through ``wc`` or the like prints only a count."""
    reading: _Reading = _read(inner)
    tokens: list[str] | None = _tokenize(reading.text)
    if tokens is None:
        return []
    written: _Input = _NO_INPUT
    for operator, segment in _commands(_without_patterns(tokens)):
        fed: _Input = written if operator.startswith("|") and not operator.startswith("||") else _NO_INPUT
        written = _piped(fed, segment, reading.documents, scope, reading.process, {})
    if _holds_protected(written.walked, scope):
        return [_maybe_protected("hands the files a search lists under a folder that holds a protected location on")]
    return []


def _walks_over_protected(command: str, args: list[str], scope: ShellScope) -> list[Finding]:
    """A finding when ``command`` reads every file under a folder that holds a protected location (item 531):
    ``grep -r secret ~``, ``find ~/Library -exec cat {} \\;``, ``cp -R ~/Library copy``. The guard reads the line, not
    what the program finds in the folders it walks, so a folder above a protected location is asked about."""
    if not _holds_protected(_walked_roots(command, args), scope):
        return []
    walks: list[Finding] = [_maybe_protected("reads every file under a folder that holds a protected location")]
    runs: str | None = next((word for word in args if word in _FIND_EXEC), None) if command == "find" else None
    return walks if runs is None else _handed(runs, walks)


def _reads_a_name_list(command: str, args: list[str]) -> bool:
    """Whether ``command`` reads the names of the files it works on from its standard input: ``cpio`` and ``pax``,
    ``tar -T -``, ``zip -@``, ``rsync --files-from=-`` (``xargs`` is read apart, :func:`_assess_xargs`)."""
    if command in ("cpio", "pax"):
        return True
    if command in _TARS:
        return any(
            word.startswith("--files-from")
            or (word.startswith("-") and not word.startswith("--") and "T" in word)
            or (index == 0 and word.isalnum() and "T" in word)
            for index, word in enumerate(args)
        )
    if command == "zip":
        return any(
            word == "-@" or (word.startswith("-") and not word.startswith("--") and "@" in word) for word in args
        )
    return command == "rsync" and any(word.startswith("--files-from") for word in args)


# The commands that print or count what they are given without reading it, so that ``find ~ | xargs ls`` is no walk.
_NAMES_ONLY: frozenset[str] = frozenset(
    {"echo", "printf", "ls", "stat", "basename", "dirname", "realpath", "readlink", "du", "file", "true"}
)


def _assess_find(args: list[str], scope: ShellScope) -> list[Finding]:
    """find judged on every root it searches: ``-delete`` removes under them, ``-exec`` (and ``-execdir``, ``-ok``)
    runs its command on them, ``-fprint`` and ``-fls`` write a file."""
    searched, expression = _find_parts(args)
    findings: list[Finding] = []
    at: int = 0
    while at < len(expression):
        word: str = expression[at]
        if word == "-delete":
            findings.extend(_handed(word, [_assess_delete(["--", *searched], scope)]))
        elif word in _FIND_EXEC:
            end: int = next(
                (stop for stop in range(at + 1, len(expression)) if expression[stop] in (";", "+")), len(expression)
            )
            findings.extend(_handed(word, _runs_with(expression[at + 1 : end], searched, scope, re.compile(r"\{\}"))))
            at = end
        elif word in _FIND_WRITES and at + 1 < len(expression):
            findings.extend(_handed(word, _writes_to("find", [expression[at + 1]], scope)))
            at += 1
        at += 1
    return findings or [_finding("safe", (), "find")]


def _assess_fd(args: list[str], scope: ShellScope) -> list[Finding]:
    """fd judged on what it runs (``-x``, ``-X``) on the paths it searches: every word before the command that is not
    an option counts as one, the pattern included, or the directory the line is in when there is none."""
    start: int | None = next((index for index, word in enumerate(args) if word in _FD_EXEC), None)
    if start is None:
        return [_finding("safe", (), "fd")]
    roots: list[str] = [word for word in args[:start] if not word.startswith("-")] or ["."]
    end: int = next((stop for stop in range(start + 1, len(args)) if args[stop] == ";"), len(args))
    return _handed(args[start], _runs_with(args[start + 1 : end], roots, scope, _FD_PLACEHOLDER))


def _assess_rg(args: list[str], scope: ShellScope) -> list[Finding]:
    """rg judged on the program its ``--pre`` runs on each file it searches."""
    programs: list[str] = _option_values(args, "", "--pre")
    if not programs:
        return [_finding("safe", (), "rg")]
    files: list[str] = [word for word in args if not word.startswith("-") and word not in programs] or ["."]
    return [
        found
        for program in programs
        for file in files
        for found in _handed(program, _assess_simple([program, file], scope, _NO_INPUT))
    ]


def _awk_blanked(program: str) -> tuple[str, list[str]]:
    """``program`` (awk) with each string literal replaced by a numbered mark and each regular expression literal by
    a blank one, so that a ``|`` or ``>`` found in it is awk's own, and the strings' values."""
    out: list[str] = []
    strings: list[str] = []
    last: str = ""
    index: int = 0
    while index < len(program):
        char: str = program[index]
        if char == '"':
            end: int = index + 1
            while end < len(program) and program[end] != '"':
                end += 2 if program[end] == "\\" else 1
            strings.append(
                _AS_ESCAPE.sub(lambda found: _AS_ESCAPES.get(found.group(1), found.group(1)), program[index + 1 : end])
            )
            out.append(f"{len(strings) - 1}")
            last = '"'
            index = end + 1
        elif char == "/" and (last == "" or last in _AWK_REGEX_AFTER):
            end = index + 1
            while end < len(program) and program[end] not in "/\n":
                end += 2 if program[end] == "\\" else 1
            out.append("")
            last = "/"
            index = end + 1
        else:
            out.append(char)
            last = last if char in " \t" else char
            index += 1
    return "".join(out), strings


def _awk_redirect_targets(blanked: str) -> list[str]:
    """The target of the ``>`` or ``>>`` of each ``print`` and ``printf`` statement of ``blanked`` (an awk program,
    :func:`_awk_blanked`), as the text that follows the operator up to the end of the statement. A ``>`` that is not
    awk's redirect (a comparison in a pattern, in a condition or inside parentheses) is not one."""
    targets: list[str] = []
    for statement in _AWK_PRINT.finditer(blanked):
        depth: int = 0
        at: int = statement.end()
        target_start: int | None = None
        while at < len(blanked):
            char: str = blanked[at]
            if char in "([":
                depth += 1
            elif char in ")]":
                depth -= 1
            elif depth <= 0 and char in ";\n{}":
                break
            elif depth == 0 and char == ">" and target_start is None and blanked[at + 1 : at + 2] != "=":
                at += 1 if blanked[at + 1 : at + 2] == ">" else 0
                target_start = at + 1
            at += 1
        if target_start is not None:
            targets.append(blanked[target_start:at].strip())
    return targets


def _reads_code_from_input(line: str, scope: ShellScope) -> bool:
    """Whether the command line ``line`` is a shell or an interpreter that is given no script and no code of its own:
    it runs what its standard input brings. The wrappers in front of it (``env sh``, ``exec bash``, ``nohup sh``,
    ``env -S 'sh -s'``) are read through, as every other judgment of a command does."""
    words: list[str] | None = _split_words(line)
    return _words_read_code_from_input(words or [], scope)


def _words_read_code_from_input(words: list[str], scope: ShellScope) -> bool:
    run, _ = _run_by_wrappers(words, scope)
    program: str = _program(run[0]) if run else ""
    if program == "env":
        # ``_run_by_wrappers`` stops at an ``env`` given a string to split: the program is in that string.
        options, rest = _options(run[1:], _WRAPPER_VALUES["env"])
        split: list[str] = [value for name, value in options if name in ("-S", "--split-string")]
        parts: list[str] | None = _split_words(split[-1]) if split else []
        return parts is None or _words_read_code_from_input([*parts, *rest], scope)
    if program in _SHELLS:
        inline, operands, reads_input = _shell_arguments(run[1:])
        return not inline and (reads_input or not operands or bool(_STDIN_FILE.fullmatch(operands[0])))
    if program in _INTERPRETERS:
        return not any(word in _INLINE_CODE for word in run[1:]) and all(word == "-" for word in _positional(run[1:]))
    return False


def _assess_awk(command: str, args: list[str], scope: ShellScope) -> list[Finding]:
    """awk judged on its program: the command lines it runs (``system("...")``, ``print | "..."``,
    ``"..." | getline``), the files it prints into (``print > "..."``) and the protected locations its strings name; a
    command it puts together while it runs cannot be judged."""
    options, rest = _options(args, _AWK_VALUES)
    if any(name in ("-f", "--file", "-i", "--include", "-l", "--load") for name, _ in options):
        return [_finding("low", (), f"{command} runs a program from a file")]
    sources: list[str] = [value for name, value in options if name in ("-e", "--source")]
    program: str = "\n".join(sources) if sources else (rest[0] if rest else "")
    blanked, strings = _awk_blanked(program)
    findings: list[Finding] = [*_protected_words(strings, scope)]
    for pattern in (_AWK_SYSTEM, _AWK_PIPE_OUT, _AWK_PIPE_IN):
        for match in pattern.finditer(blanked):
            if match.group(1) is None:
                findings.extend(
                    _handed(program, [_unknown(f"{command} runs a command it puts together while it runs")])
                )
                continue
            line: str = strings[int(match.group(1))]
            findings.extend(_handed(line, _assess_handed_line(line, scope, "word")))
            if pattern is _AWK_PIPE_OUT and _reads_code_from_input(line, scope):
                findings.extend(
                    _handed(line, [_unknown(f"{command} pipes text it puts together into {line}, which runs it")])
                )
    literals: list[str] = []
    for target in _awk_redirect_targets(blanked):
        named: re.Match[str] | None = _AWK_TARGET.fullmatch(target)
        if named is None:
            findings.append(_unknown(f"{command} writes to a file named by an expression it works out while it runs"))
        else:
            literals.append(strings[int(named.group(1) or named.group(2))])
    findings.extend(_assess_redirects(literals, scope))
    return findings or [_finding("safe", (), command)]


def _assess_dd(args: list[str], scope: ShellScope) -> list[Finding]:
    """dd judged on the file it writes (``of=``), which it empties first unless told ``conv=notrunc``, and on a
    protected one it reads (``if=``)."""
    written: list[str] = [
        word.removeprefix("of=") for word in args if word.startswith("of=") and word[3:] not in _QUIET_TARGETS
    ]
    findings: list[Finding] = _writes_to("dd", written, scope)
    if not any(word.startswith("conv=") and "notrunc" in word.removeprefix("conv=").split(",") for word in args):
        findings.extend(_replacing(written, [], scope))
    if any(word.startswith("if=") and _reaches_protected(word.removeprefix("if="), scope) for word in args):
        findings.append(_finding("high", ("secret_access",), "dd reads a protected location"))
    return findings


def _assess_sed(args: list[str], scope: ShellScope) -> list[Finding]:
    """sed judged on the files it writes: in place (``-i``), or with its ``w`` command or flag; on the command
    GNU sed's ``e`` runs (item 4109); and on the protected files its ``r`` command reads."""
    findings: list[Finding] = []
    scripts: list[str] = _option_values(args, "-e", "--expression") or _positional(args)[:1]
    for script in scripts:
        executed: re.Match[str] | None = re.match(r"\s*e\s+(\S.*)", script)
        if executed is not None:
            # GNU sed runs the command through a shell.
            line: str = f"sh -c {executed.group(1)}"
            findings.extend(_handed_runs(line, _assess_handed_line(executed.group(1), scope, "word"), scope))
    if any(arg.startswith(("-i", "--in-place")) for arg in args):
        findings.append(_assess_writes("sed", [arg for arg in args if arg != ""], scope))
        # The files it edits in place: every operand after the script, or every one when -e or -f gives it.
        operands: list[str] = _positional([arg for arg in args if arg != ""])
        given: bool = any(arg.startswith(("-e", "-f", "--expression", "--file")) for arg in args)
        findings.extend(_changing(_known_paths(operands if given else operands[1:], scope)))
    for word in args:
        for match in _SED_FILES.finditer(word):
            target: str = match.group(2).strip()
            if match.group(1) in "wW":
                findings.extend(_assess_redirects([target], scope))
            elif _reaches_protected(target, scope):
                findings.append(_finding("high", ("secret_access",), "sed reads a protected location"))
    return findings or [_finding("safe", (), "sed")]


def _assess_reader(command: str, args: list[str], scope: ShellScope) -> list[Finding] | None:
    """Commands that read and print, judged safe unless an option makes them write a file (``sort -o``, ``uniq in
    out``, ``xxd in out``, ``base64 -o``, ``tree -o``, ``yq -i``), run a program (``sort --compress-program``) or
    change the system (``sysctl -w``), or unless what ``open`` opens runs, installs or starts an application, or
    reaches an address. None for any other command."""
    if command == "sort":
        programs: list[str] = _option_values(args, "", "--compress-program")
        runs: list[Finding] = [
            found
            for program in programs
            for found in _handed_runs(program, _assess_handed_line(program, scope, "word"), scope)
        ]
        return [*_writes_to("sort", _option_values(args, "-o", "--output"), scope), *runs] or [
            _finding("safe", (), "sort")
        ]
    if command in ("uniq", "xxd"):
        operands: list[str] = _positional(_options(args, _UNIQ_VALUES if command == "uniq" else _XXD_VALUES)[1])
        return _writes_to(command, operands[1:2], scope) or [_finding("safe", (), command)]
    if command in ("base64", "tree"):
        targets: list[str] = _option_values(args, "-o", "--output" if command == "base64" else "")
        return _writes_to(command, targets, scope) or [_finding("safe", (), command)]
    if command == "yq":
        in_place: bool = any(arg == "--inplace" or re.fullmatch(r"-[A-Za-z]*i[A-Za-z]*", arg) for arg in args)
        return [_assess_writes("yq", args, scope)] if in_place else [_finding("safe", (), "yq")]
    if command == "sysctl":
        if any(arg == "-w" or "=" in arg for arg in args):
            return [_finding("high", ("system_settings",), "sysctl changes kernel settings")]
        return [_finding("safe", (), "sysctl")]
    if command == "open":
        opened: list[str] = [_open_target(target) for target in _positional(args)]
        if any(target.endswith(_OPEN_INSTALLS) for target in opened):
            return [_finding("medium", ("install",), "opens an installer package")]
        if any(target.endswith(".mobileconfig") for target in opened):
            return [_finding("high", ("system_settings",), "opens a configuration profile to install")]
        apps, files = _open_operands(args)
        # An app named only when the line runs may be a terminal; ``-f`` hands it what the standard input brings.
        terminal: bool = any(name in app or "$" in app for app in apps for name in _TERMINAL_APPS)
        in_terminal: bool = terminal and (bool(files) or _has_switch(args, "f", "--stdin"))
        if in_terminal or any(target.endswith(_OPEN_RUNS) for target in files):
            # The program that runs it is not the line's own process, so Dot's sandbox does not hold it (item 385).
            return [_finding("medium", ("privilege",), "opens a script that runs as it opens, outside Dot's sandbox")]
        if apps or any(target.rstrip("/").endswith(".app") for target in files):
            # The application runs with the owner's rights, outside Dot's sandbox (item 385); the line names it, by
            # ``-a``/``-b`` or by its bundle's path, so what it starts is the owner's to allow (item 2193). It is read
            # before the address below, so that ``open -a Safari …`` asks of the application and not of the weaker
            # upload alone.
            return [_finding("medium", ("privilege",), "opens an application, which runs with your rights")]
        schemes: list[str] = [scheme for scheme in map(_open_scheme, files) if scheme is not None]
        if any(scheme not in _OPEN_NETWORK for scheme in schemes) or any(
            target.endswith(".fileloc") for target in files
        ):
            # An address of another scheme is handed to the application that claims it, which acts as it opens
            # (``shortcuts://run-shortcut?name=…`` runs a shortcut), outside Dot's sandbox; a ``.fileloc`` opens the
            # file it names, an application among them (item 2387).
            return [
                _finding("medium", ("privilege",), "opens an address an application acts on, outside Dot's sandbox")
            ]
        if (
            schemes
            or any(target.endswith(_OPEN_ADDRESS_FILES) for target in files)
            or any("$" in target or "`" in target for target in files)
        ):
            # The address leaves the Mac as a request of the browser's or the share's, which the line's words do not
            # show: a run that read outside content may be made to open one (item 2193). One the line makes only as it
            # runs (a variable, a command's output) may be any address.
            return [_finding("medium", ("upload",), "opens an address, which reaches the network")]
        return [_finding("safe", (), "open")]
    return None


def _kill_operands(args: list[str]) -> tuple[str, list[str]]:
    """The signal a ``kill`` line sends, as written after its dash (``-9``, ``-s 9``, ``-n 0``, ``-TERM``; ``""`` when
    none is named), and the pids after it, a ``--`` that ends the options left out."""
    signal: str = ""
    rest: list[str] = args
    if rest[:1] in (["-s"], ["-n"]) and len(rest) > 1:
        signal, rest = rest[1], rest[2:]
    elif rest[:1] and rest[0].startswith("-") and rest[0] != "--":
        signal, rest = rest[0][1:], rest[1:]
    if rest[:1] == ["--"]:
        rest = rest[1:]
    return signal, rest


def _open_scheme(target: str) -> str | None:
    """The scheme of ``target`` when ``open`` reads it as an address (item 2387): a word that begins with a scheme and a
    colon, ``https:host`` as ``https://host``; ``None`` for a path and for a ``file:`` address, which opens the file it
    names and is judged as that file."""
    found: re.Match[str] | None = _OPEN_SCHEME.match(target)
    if found is None or found.group(1) == "file":
        return None
    return found.group(1)


def _lists_signals(command: str, args: Sequence[str]) -> bool:
    """Whether ``command`` with ``args`` only lists the signals (item 2386): ``kill`` when ``-l`` or ``-L`` is its first
    word, as bash and zsh read every word after it as a signal to name; ``killall`` when ``-l`` stands among the options
    before its first other word, where its getopt stops. A ``-l`` later on is a pid or a process's name to the command,
    after it has signalled the ones before it. ``pkill -l`` ends processes and prints their names."""
    if command == "kill":
        return args[:1] in (["-l"], ["-L"])
    if command == "killall":
        options: list[str] = list(takewhile(lambda arg: arg.startswith("-") and arg != "--", args))
        return "-l" in options
    return False


def _kills_a_group(pids: list[str]) -> bool:
    """Whether a pid of a ``kill`` line names a process group or every process the owner may signal: 0, or a number
    below it (``-0``, ``-1``, ``-4321``)."""
    return any(pid == "0" or (pid.startswith("-") and pid[1:].isdigit()) for pid in pids)


def _open_operands(args: list[str]) -> tuple[list[str], list[str]]:
    """The apps ``open`` is told to use (``-a`` and ``-b``, apart or glued, as many as given) and the files it opens,
    each told apart by where it stands (item 385: a file named as an app is still a file), all without letter case."""
    apps: list[str] = []
    files: list[str] = []
    index: int = 0
    while index < len(args):
        word: str = args[index]
        index += 1
        if re.fullmatch(r"-[A-Za-z]*[ab]", word) and index < len(args):
            # ``-a`` or ``-b`` alone, or last in a word of switches (``-na``), takes the next word as the app.
            apps.append(args[index].casefold())
            index += 1
        elif re.fullmatch(r"-[A-Za-z]*[ab].+", word) and not word.startswith("--"):
            letter: int = min(at for at in (word.find("a", 1), word.find("b", 1)) if at > 0)
            apps.append(word[letter + 1 :].casefold())
        elif word == "--args":
            break
        elif not word.startswith("-"):
            files.append(_open_target(word))
    return apps, files


def _open_target(word: str) -> str:
    """What ``open`` opens for ``word``, without letter case and a trailing slash: a ``file:`` address as the path macOS
    opens, its ``%`` escapes read and its query and fragment dropped, so that ``file:///tmp/x.command?`` is judged as
    ``/tmp/x.command`` (item 2387, the independent review of the branch); a path without its ``.`` and ``..`` parts;
    any other address as written."""
    folded: str = word.casefold()
    if _OPEN_SCHEME.match(folded) is not None and not folded.startswith("file:"):
        return folded.rstrip("/")
    if _OPEN_SCHEME.match(folded) is None:
        return _plain_path(folded)
    try:
        path: str = urlsplit(folded).path
    except ValueError:
        return _plain_path(folded)
    return _plain_path(unquote(path))


def _plain_path(path: str) -> str:
    """``path`` with its ``.`` and ``x/..`` parts taken out and no trailing slash, as Launch Services resolves it:
    ``Terminal.app/.`` and ``Terminal.app/Contents/..`` open the application (item 2387, the second independent
    review of the branch). A word the line makes only as it runs (``$URL/..``, a command's output) is kept as written:
    its ``..`` is not known until then, and the mark that it may be any address must stay."""
    if not path or "$" in path or "`" in path:
        return path.rstrip("/")
    return posixpath.normpath(path).rstrip("/")


def _shell_statements(script: str) -> list[str]:
    """The text after each shell-running call of ``script``, up to the end of its statement."""
    statements: list[str] = []
    for match in _AS_SHELL.finditer(script):
        lines: list[str] = script[match.end() :].split("\n")
        taken: list[str] = [lines[0]]
        for line in lines[1:]:
            if not taken[-1].rstrip().endswith(_AS_CONTINUATIONS):
                break
            taken.append(line)
        statements.append(" ".join(taken))
    return statements


def _literal_text(statement: str) -> str:
    """The string literals of ``statement`` joined in order, escapes resolved: the command as far as it is known."""
    pieces: list[str] = [
        match.group(1) if match.group(1) is not None else match.group(2) for match in _AS_LITERAL.finditer(statement)
    ]
    return "".join(_AS_ESCAPE.sub(lambda found: _AS_ESCAPES.get(found.group(1), found.group(1)), p) for p in pieces)


def _literal_only(statement: str) -> bool:
    """Whether ``statement`` is nothing but string literals (and the glue between them)."""
    return _AS_GLUE.sub("", _AS_LITERAL.sub("", statement)) == ""


def _shell_statement_findings(statement: str, scope: ShellScope) -> list[Finding]:
    command: str = _literal_text(statement).strip()
    findings: list[Finding] = [_finding("medium", (), "runs a shell command from a script")]
    if command:
        findings.extend(_assess_all(command, scope))
    if not command or not _literal_only(statement):
        # A line the script puts together as it runs is code the guard cannot read: judged as the worst it could be
        # (:func:`_unknown`), which can also send a message through ``osascript`` (item 561).
        unread: Finding = _unknown("runs a shell command that is put together while the script runs")
        findings.append(unread.model_copy(update={"flags": (*unread.flags, "external_send", "message_send")}))
    return findings


def _without_js_escapes(script: str) -> str:
    """``script`` with its ``\\xHH``, ``\\uHHHH`` and ``\\u{H...}`` escapes written as the letters they stand for, as a
    JavaScript string spells a name (``a['\\x74heClipboard']()``)."""

    def letter(found: re.Match[str]) -> str:
        code: int = int(found.group(1) or found.group(2) or found.group(3), 16)
        return chr(code) if code <= 0x10FFFF else found.group(0)

    return _JS_ESCAPE.sub(letter, script)


def _without_comments_and_strings(script: str) -> str | None:
    """``script`` as JavaScript reads it between its comments and its strings (item 561): the comments gone, each string
    literal empty (its quotes kept) and the template literals as written, because code stands in them. None when it
    holds what this reading cannot tell from a comment or a string, so that a quote or a character it takes for code may
    be no quote or no code: a slash that starts neither a comment nor sits in a string (a division, or a regular
    expression, which may hold a quote) and an HTML-like comment (``<!--``, ``-->``)."""
    parts: list[str] = []
    end: int = 0
    for found in _JS_LEXED.finditer(script):
        token: str = found.group(0)
        if token in ("/", "<!--", "-->"):
            return None
        parts.append(script[end : found.start()])
        end = found.end()
        if token.startswith(("//", "/*")):
            parts.append(" ")
        elif token[0] in "\"'":
            parts.append(token[0] * 2)
        else:
            parts.append(token)
    parts.append(script[end:])
    return "".join(parts)


def _indexes_by_a_built_name(script: str) -> bool:
    """Whether ``script`` has a bracket that is neither an array literal nor holds a number (item 561): it indexes what
    stands before it by a name JavaScript may build as it runs (``m["se" + "nd"]``, ``m?.[verb]``, ``{[verb]: go}``,
    ``m /**/ [verb]``). An array literal is a bracket that starts the script or comes after ``=``, ``(``, ``,``, ``:``,
    ``[`` or ``>`` (blanks and comments between), so ``[M.name(), 1]`` and ``messages[0]`` ask nothing. Where the
    comments and strings cannot be told apart (:func:`_without_comments_and_strings`), every bracket that holds no
    number asks."""
    bare: str | None = _without_comments_and_strings(script)
    if bare is None:
        return _JS_BRACKET.search(script) is not None
    for found in _JS_BRACKET.finditer(bare):
        at: int = found.start()
        while at > 0 and bare[at - 1].isspace():
            at -= 1
        if at > 0 and bare[at - 1] not in _ARRAY_LITERAL_AFTER:
            return True
    return False


def _names_by_a_built_name(script: str) -> bool:
    """Whether ``script`` names the application or the process it drives by anything but one string (the review of item
    561's second push), so that it may drive Mail or Messages without a word of theirs: in AppleScript an application or
    a process named by a concatenation, a variable, a number or a filter (``application ("Mess" & "ages")``,
    ``application a``, ``application id (…)``, ``process 1``; ``current application`` is none), in JavaScript an
    ``Application(…)``, a ``byName(…)`` or a ``processes[…]`` that holds anything but one string."""
    if len(_JS_APPLICATION.findall(script)) > len(_JS_APPLICATION_NAMED.findall(script)):
        return True
    bare_js: str | None = _without_comments_and_strings(script)
    if _JS_PROCESS_BUILT.search(bare_js if bare_js is not None else script):
        return True
    bare: str = _AS_STRING.sub('""', _AS_COMMENT.sub(" ", script))
    for found in _AS_REFERENCE.finditer(bare):
        if bare[max(0, found.start() - 8) : found.start()].lower() == "current ":
            continue
        at: int = found.end()
        if at >= len(bare):
            continue
        first: str = bare[at]
        if first == '"':
            after: int = at + 2
            while after < len(bare) and bare[after] in " \t":
                after += 1
            if after < len(bare) and bare[after] == "&":
                return True
        elif first in "(&" or first.isdigit():
            return True
        elif first.isalpha() or first == "_":
            word: str = re.match(r"\w+", bare[at:]).group(0).lower()  # type: ignore[union-attr]
            if word not in _AS_NOT_A_NAME:
                return True
    return False


def _hides_a_send(script: str, text: str) -> str | None:
    """Why ``script`` (``text``: with the escapes of its JavaScript read) may send a message by words the guard cannot
    read (item 561): the reason for the question, or None when it hides none. A raw Apple event, text run as a script
    and what builds or runs one through the Objective-C bridge say nothing of what they do, whatever application they
    drive, and are rare enough to ask about whichever it is. So do keystrokes and a button pressed through System
    Events, whatever application they are pressed in (the structural option after the hook's third review): a key goes
    to the application in front, and a process can be found by a filter, a built name or a localized one, so which
    application's Send they press cannot be read from the script at all. The rest (a name JavaScript builds as it runs,
    code it builds, a call it makes indirectly, the bridge) is how scripts of every application are written, and needs
    the application's own command to send, so it asks only when the script can reach Mail or Messages
    (:data:`_AS_MESSAGING`, or a name built as it runs: :func:`_names_by_a_built_name`). The brackets are read in the
    script as written: a bracket cannot be written with an escape, and a quote can, which would put the reading of
    strings out of step with JavaScript's."""
    if _AS_RAW_EVENT.search(text):
        return "may send a message: it names a command by a raw Apple event, which the guard cannot read"
    if _AS_RUNS_TEXT.search(text):
        return "may send a message: it runs text as a script, which the guard cannot read"
    if _AS_BRIDGE_RUNS_TEXT.search(text):
        return (
            "may send a message: it builds a class, a method or an event as it runs, or runs text as a script, through "
            "the Objective-C bridge, which the guard cannot read"
        )
    if _AS_KEYSTROKES.search(text) or _AS_UI_PRESS.search(text):
        return (
            "may send a message: it types keystrokes or presses a button through System Events, in an application the "
            "guard cannot tell from the script, which may be Mail's or Messages' Send"
        )
    builds: bool = _names_by_a_built_name(text)
    if _AS_MESSAGING.search(text) is None and not builds:
        return None
    if _indexes_by_a_built_name(script) or any(
        pattern.search(text) is not None for pattern in (_JS_RUNS_CODE, _JS_INDIRECT_CALL, _AS_NATIVE)
    ):
        return (
            "may send a message: it can reach Mail or Messages and builds a name or code as it runs, calls a method "
            "through a name it holds or uses the Objective-C bridge, which the guard cannot read"
        )
    return None


def _payment_findings(script: str, language: PressLanguage) -> list[Finding]:
    return [_finding("high", ("financial",), _PAYS)] if presses_to_pay(script, language) else []


def _page_script_findings(text: str, language: PressLanguage) -> list[Finding]:
    """JavaScript put into a browser's page by Apple events (item 4051): refused in every mode, with the way on
    named, as a script there can press Pay past the owner's payment question. ``text`` is the script with the
    escapes of its JavaScript read. Only what really runs JavaScript in a page is refused: the verb itself
    (:func:`puts_javascript_into_a_page`) and a ``javascript:`` address given to a tab
    (:func:`gives_a_javascript_address`). A construction the guard cannot read, even in a script that can reach a
    browser, is not this refusal, and a line that merely mentions the words never is."""
    if not puts_javascript_into_a_page(text, language) and not gives_a_javascript_address(text, language):
        return []
    return [_into_a_page()]


def _page_scripts_put_together(line: str, scope: ShellScope) -> list[Finding]:
    """The page scripts among those the shell puts together for ``osascript``, read with the values and here-documents
    of the whole ``line`` in them (item 4051)."""
    if any(
        _page_script_findings(filled, language)
        for script, language in scope.put_together
        for filled in filled_scripts(line, script, _SUBSTITUTED.removeprefix("$"), ansi_c_text)
    ):
        return [_into_a_page()]
    return []


def _into_a_page() -> Finding:
    return _finding(
        "high",
        ("page_script",),
        "puts JavaScript into a browser's page by Apple events, which can press Pay past the owner's payment "
        "question; write the browser's command plainly (its URL, title, tabs), or use browser_eval in Dot's "
        "browser, safari_eval or safari_act for a page in Safari, or desktop_act for one in another browser",
    )


def _login_item_findings(script: str, unescaped: str) -> list[Finding]:
    if _MAKES_LOGIN_ITEM.search(script) is None and _MAKES_LOGIN_ITEM.search(unescaped) is None:
        return []
    return [_finding("high", ("launch_job",), "makes a login item, which starts at every login")]


def _applescript_findings(script: str, scope: ShellScope, language: PressLanguage) -> list[Finding]:
    flags: list[Flag] = []
    reasons: list[str] = []
    risk: Risk = "medium"
    if _AS_ADMIN.search(script):
        flags.append("privilege")
        risk = "high"
        reasons.append("requests administrator privileges")
    if _AS_POWER.search(script):
        flags.append("system_settings")
        risk = "high"
        reasons.append("changes power or session state")
    unescaped: str = _without_js_escapes(script)
    hides: str | None = _hides_a_send(script, unescaped)
    if _AS_SEND.search(script) or _AS_SEND.search(unescaped):
        flags.extend(("external_send", "message_send"))
        risk = "high" if risk != "high" else risk
        reasons.append("sends a message")
    elif hides is not None:
        flags.extend(("external_send", "message_send"))
        risk = "high"
        reasons.append(hides)
    if _AS_DELETE.search(script):
        flags.append("destructive")
        risk = "high" if risk != "high" else risk
        reasons.append("deletes data")
    reason: str = "; ".join(reasons) if reasons else "runs AppleScript"
    findings: list[Finding] = [
        _finding(risk, tuple(dict.fromkeys(flags)), reason),
        *_payment_findings(unescaped, language),
        *_page_script_findings(unescaped, language),
    ]
    for statement in _shell_statements(script):
        findings.extend(_shell_statement_findings(statement, scope))
    if _AS_CLIPBOARD.search(script) or _AS_CLIPBOARD.search(unescaped):
        findings.append(_names_the_clipboard())
    if _VAULT_SERVICE.search(script) or _VAULT_SERVICE.search(unescaped):
        findings.append(_names_the_vault())
    if _AS_KEYSTROKES.search(script):
        findings.append(_finding("high", (), "types into whatever application has the keyboard focus"))
    if _AS_NATIVE.search(script):
        findings.append(_finding("high", (), "calls native system APIs through the Objective-C bridge"))
    findings.extend(_login_item_findings(script, unescaped))
    return findings


# A word of osascript's options up to the first that takes a value, glued to it or the next word (``-e``, ``-il``).
_OSASCRIPT_VALUED: re.Pattern[str] = re.compile(r"-[^\Wels]*(?P<option>[els])(?P<glued>.*)", re.DOTALL)


def _osascript_source(args: list[str]) -> str | None:
    """The inline script of an osascript call: every -e argument, glued or apart, wherever it stands; None when there is
    none, as it runs a file or reads stdin."""
    parts: list[str] = []
    index: int = 0
    while index < len(args):
        valued: re.Match[str] | None = _OSASCRIPT_VALUED.match(args[index])
        index += 1
        if valued is None:
            continue
        value: str | None = valued["glued"] or (args[index] if index < len(args) else None)
        index += 0 if valued["glued"] else 1
        if valued["option"] == "e" and value is not None:
            parts.append(value)
    return "\n".join(parts) if parts else None


def _osascript_may_run_a_file(args: list[str]) -> bool:
    """Whether a word that is no option stands before an ``-e``: a script file, whose own arguments follow it, or an
    option only the running line knows (``osascript $FLAGS -e ...``)."""
    index: int = 0
    while index < len(args) and args[index].startswith("-") and args[index] not in ("-", "--"):
        valued: re.Match[str] | None = _OSASCRIPT_VALUED.match(args[index])
        index += 1 if valued is None or valued["glued"] else 2
    return _osascript_source(args[index:]) is not None


def _osascript_takes_next(option: str) -> bool:
    """Whether the word after ``option`` is its value (``-l``, ``-il``), not a script file's name."""
    valued: re.Match[str] | None = _OSASCRIPT_VALUED.match(option)
    return valued is not None and not valued["glued"]


def _osascript_reads_input(args: list[str]) -> bool:
    """Whether an osascript call with no ``-e`` reads its script from the standard input: it names no file, or ``-``."""
    names: list[str] = [
        arg
        for index, arg in enumerate(args)
        if (arg == "-" or not arg.startswith("-")) and (index == 0 or not _osascript_takes_next(args[index - 1]))
    ]
    return not names or names[0] == "-" or _STDIN_FILE.fullmatch(names[0]) is not None


def _osascript_language(args: list[str]) -> PressLanguage:
    """The language an osascript call names (``-l JavaScript``, ``-il JavaScript``), AppleScript when it names none."""
    options: str = " ".join(
        arg for index, arg in enumerate(args) if not arg.startswith("-e") and (index == 0 or args[index - 1] != "-e")
    )
    named: re.Match[str] | None = re.search(r"(?i)(?:^| )-[a-z]*l ?javascript\b", options)
    return "JavaScript" if named is not None else "AppleScript"


def _unreadable_script(why: str) -> list[Finding]:
    """A script the guard cannot read says nothing of what it sends, so it may send a message: judged as a script that
    does (item 561). What it brings in is unknown too (item 3896)."""
    return [_unread("external_send", "message_send", reason=f"{why}, so it may send a message")]


def _in_javascript(args: list[str]) -> bool:
    """Whether ``osascript`` is told another language than its own (``-l JavaScript``, ``-l "$L"``), or JavaScript is
    named at all (``-il JavaScript``)."""
    named: list[str] = [
        arg[2:] or following for arg, following in zip(args, [*args[1:], ""], strict=False) if arg.startswith("-l")
    ]
    return any(language.casefold() != "applescript" for language in named) or any(
        "javascript" in arg.casefold() for arg in args
    )


def _set_aside(part: re.Match[str]) -> str:
    """What stands for a part of :data:`_AS_ASIDE` when the script's own words are read."""
    return part[0] if part[0].startswith("|") else '""' if part[0].startswith('"') else " "


def _assess_osascript(args: list[str], scope: ShellScope, given: _Input) -> list[Finding]:
    """``osascript`` judged by the script it is given: its ``-e`` arguments, or the text on its standard input (a
    here-document, a here-string, an ``echo`` piped in) when it names no script. A script in a file, or that the shell
    puts together as the line runs (``-e "$S"``, ``-e "...$(printf se)nd..."``, a here-document that holds ``$V``,
    ``xargs osascript -e``), is a script the guard cannot read, however little of it the line shows (item 561)."""
    source: str | None = _osascript_source(args)
    if source is None and _osascript_reads_input(args) and given.text is not None:
        source = given.text
    if source is None:
        return _unreadable_script("runs a script file that cannot be inspected")
    findings: list[Finding] = _applescript_findings(source, scope, _osascript_language(args))
    if _in_javascript(args) or _AS_ASKS_AN_APP.search(_AS_ASIDE.sub(_set_aside, source)):
        # As the apple_script tool's answer is: a mail, an event or a page others wrote (item 3896).
        findings.append(_fetching("medium", (), "reads what an application holds"))
    if _SHELL_FILLS_IN.search(source):
        scope.put_together[source, _osascript_language(args)] = None
        return [*_unreadable_script("runs a script the shell puts together as the line runs"), *findings]
    if _osascript_may_run_a_file(args):
        # The -e may be the argument of a file, or of the script on the standard input (``osascript - -e x``): no
        # reading hides another (item 3986).
        if given.text is not None:
            findings.extend(_applescript_findings(given.text, scope, _osascript_language(args)))
        return [*_unreadable_script("may run a script file that cannot be inspected"), *findings]
    return findings


def _assess_command(command: str, args: list[str], scope: ShellScope, given: _Input) -> list[Finding]:
    """Judge one command, its reserved words, assignments and wrappers already looked through; one that puts a project's
    change live also carries ``release`` (item 850, :func:`_releases`)."""
    found: list[Finding] = [
        *_assess_command_body(command, args, scope, given),
        *_kept_beyond(command, args, scope, given),
    ]
    if _releases(command, args):
        return [*found, _fetching("medium", ("release",), f"{command} puts a project's change live")]
    return found


def _assess_command_body(command: str, args: list[str], scope: ShellScope, given: _Input) -> list[Finding]:
    """Judge one command, its reserved words, assignments and wrappers already looked through. The branches live in
    the helpers below, tried in the order they stand; each returns None for a command that is not its own."""
    found: list[Finding] | None = _assess_shell_itself(command, args, scope, given)
    if found is not None:
        return found
    found = _assess_runners_removal_and_search(command, args, scope, given)
    if found is not None:
        return found
    found = _assess_reading_and_fetching(command, args, scope)
    if found is not None:
        return found
    found = _assess_sending_and_secrets(command, args, scope, given)
    if found is not None:
        return found
    found = _assess_disks_and_services(command, args, scope)
    if found is not None:
        return found
    found = _assess_system_tool(command, args)
    if found is not None:
        return found
    if command in _PROCESS_KILLERS:
        return _assess_process_killer(command, args)
    return _assess_the_rest(command, args, scope, given)


def _assess_shell_itself(command: str, args: list[str], scope: ShellScope, given: _Input) -> list[Finding] | None:
    """A shell, or a line a shell runs: a C shell, ``alias``, a shell call, ``eval``, ``source`` and ``trap``; None
    for another command."""
    if command in _C_SHELLS:
        return [_unknown(f"runs {command}, a C shell whose lines the guard does not read")]
    if command == "alias":
        return _assess_alias(args, scope)
    if command in _SHELLS:
        return _assess_shell_call(command, args, scope, given)
    if command == "eval":
        return _assess_handed_line(_eval_line(args), scope, "word")
    if command in ("source", "."):
        return _assess_source(args, scope, given)
    if command == "trap":
        return _assess_trap(args, scope)
    return None


def _assess_runners_removal_and_search(
    command: str, args: list[str], scope: ShellScope, given: _Input
) -> list[Finding] | None:
    """A runner, the clipboard, a ``ps`` that shows environments, ``xargs``, a removal, and the searches ``find``,
    ``fd``, ``rg`` and awk; None for another command."""
    if command in _RUNNERS:
        ran: list[Finding] | None = _assess_runner(command, args, scope, given)
        if ran is not None:
            return ran
    held: Finding | None = _reads_what_is_held(command, args, scope)
    if held is not None:
        return [held]
    if command == "xargs":
        return _assess_xargs(args, scope, given)
    if command in ("rm", "rmdir", "unlink", "shred", "srm"):
        return [_assess_delete(args, scope), *_changing(_known_paths(_positional(args), scope))]
    if command == "find":
        return _assess_find(args, scope)
    if command == "fd":
        return _assess_fd(args, scope)
    if command == "rg":
        return _assess_rg(args, scope)
    if command in _AWKS:
        return _assess_awk(command, args, scope)
    return None


def _assess_reading_and_fetching(command: str, args: list[str], scope: ShellScope) -> list[Finding] | None:
    """``sed``, a reader, ``git``, a network fetcher and a remote copy; None for another command."""
    if command == "sed":
        return _assess_sed(args, scope)
    reader: list[Finding] | None = _assess_reader(command, args, scope)
    if reader is not None:
        return reader
    if command == "git":
        return [_assess_git(args, scope), *_cloned_into(args, scope), *_git_runs_and_writes(args, scope)]
    if command in _NETWORK_FETCHERS:
        return [_assess_network_fetcher(command, args), *_writes_to(command, _fetched_files(command, args), scope)]
    if command in _REMOTE_COPY:
        talks: Finding = _fetching(
            "medium", ("upload",) if _remote_sends(command, args) else (), f"{command} talks to a remote machine"
        )
        writes: list[Finding] = [_assess_writes(command, args, scope)] if command in _COPIES else []
        return [talks, *writes, *_remote_handed(command, args, scope)]
    return None


def _ssh_option_commands(args: list[str]) -> list[str]:
    """The lines ``ssh``'s ``-o`` options hand it (``ProxyCommand``, ``LocalCommand``, ``KnownHostsCommand``), as
    ``scp`` passes on."""
    return [value for name, value in _ssh_settings(args) if name in _SSH_COMMAND_SETTINGS and value]


def _remote_handed(command: str, args: list[str], scope: ShellScope) -> list[Finding]:
    """What a remote-copy program is handed to run or write beyond talking to the remote machine (item 4109):
    ``rsync``'s ``-e``/``--rsync-path``, ``scp``'s ``-S``, ``ssh``'s proxy/local commands and log file."""
    lines: list[str] = []
    logs: list[str] = []
    if command == "rsync":
        lines.extend(_option_values(args, "-e", "--rsh"))
        lines.extend(_option_values(args, "", "--rsync-path"))
        logs.extend(_option_values(args, "", "--log-file"))
    if command in ("scp", "sftp"):
        lines.extend(_option_values(args, "-S", ""))
    if command in ("ssh", "scp", "sftp"):
        lines.extend(_ssh_option_commands(args))
    if command == "ssh":
        logs.extend(_option_values(args, "-E", ""))
    findings: list[Finding] = [
        found
        for line in lines
        if line.strip()
        for found in _handed_runs(line, _assess_handed_line(line, scope, "word"), scope)
    ]
    findings.extend(_writes_to(command, [log for log in logs if log not in _QUIET_TARGETS], scope))
    return findings


def _assess_sending_and_secrets(
    command: str, args: list[str], scope: ShellScope, given: _Input
) -> list[Finding] | None:
    """A code host, a mailer, a tunnel, ``osascript``, the keychain and vault command lines, and a power command;
    None for another command."""
    if command in _CODE_HOSTS:
        return [_assess_code_host(command, args)]
    if command in _SENDERS or (command in _MAILERS and _positional(args)):
        return [_finding("high", ("external_send", "message_send"), f"{command} sends an email")]
    if command in _TUNNELS:
        return [_finding("high", ("external_send",), f"{command} exposes this machine to the internet")]
    if command == "osascript":
        return _assess_osascript(args, scope, given)
    if command == "security":
        return [_finding("high", ("secret_access",), "uses the macOS keychain command line")]
    if command == "op":
        # 1Password's command line reads the owner's vaults (item 493): a run fills a login through Dot, which shows
        # its model none of it, and never reads one itself.
        return [_finding("high", ("secret_access",), "uses 1Password's command line")]
    if command in _POWER:
        return [_finding("high", ("system_settings",), f"{command} changes the machine power state")]
    return None


def _assess_disks_and_services(command: str, args: list[str], scope: ShellScope) -> list[Finding] | None:
    """A filesystem maker, ``diskutil``, ``dd``, ``defaults`` and ``launchctl``; None for another command."""
    if command in _DISK_DESTROYERS or command.startswith("mkfs"):
        return [_finding("high", ("destructive", "system_settings"), f"{command} creates or erases filesystems")]
    if command == "diskutil":
        return [_assess_diskutil(args)]
    if command == "dd":
        return [_finding("medium", (), "dd copies raw data"), *_assess_dd(args, scope)]
    if command == "defaults":
        return [_assess_defaults(args)]
    if command == "launchctl":
        verb = args[0] if args else ""
        if verb in ("list", "print", "blame", "print-cache", "print-disabled", "version", "error"):
            return [_finding("safe", (), "launchctl query")]
        return [_finding("high", ("system_settings",), f"launchctl {verb} changes launch services")]
    return None


def _assess_system_tool(command: str, args: list[str]) -> list[Finding] | None:
    """A system tool and ``tmutil``; None for another command."""
    if command in _SYSTEM_TOOLS:
        if _system_read(command, args):
            return [_finding("safe", (), f"{command} query")]
        return [_finding("high", ("system_settings",), f"{command} changes system configuration")]
    if command == "tmutil":
        return [_assess_tmutil(args)]
    return None


def _assess_process_killer(command: str, args: list[str]) -> list[Finding]:
    """``kill``, ``killall`` and ``pkill``."""
    # A process is the owner's work, and one killed is not brought back by the undo journal: ending it is
    # destructive (item 2193), which the balanced preset asks about. A pid names one process, usually one the run
    # started, which the aggressive preset leaves to it; ``killall`` and ``pkill`` reach every process of a name,
    # no work of the run's among them (Dot's daemon, the window server, a security agent), so they are destructive
    # outside the workspace as a removal in the home folder is (``engine.preset_verdict``), and ask in every preset.
    # ``-l`` of ``kill`` and ``killall`` lists the signals and a signal 0 only checks that a process is there:
    # neither ends one (``pkill -l`` ends them and prints their names). Only a ``-l`` the command reads as its
    # option lists (``_lists_signals``): one after a pid or a name is not (``kill -9 -1 -l`` kills every process
    # first, the deep review of 2026-12-01).
    signal, pids = _kill_operands(args) if command == "kill" else ("", args)
    # Only pids may follow the 0: a shell reads every signal word in turn and sends the last (``kill -0 -KILL 1``).
    checks: bool = (
        signal == "0" and bool(pids) and all((number := _number(pid)) is not None and number > 0 for pid in pids)
    )
    if _lists_signals(command, args) or checks:
        return [_finding("safe", (), f"{command} lists signals or checks a process")]
    # A pid the line takes from a command's output (``kill $(pgrep Dot)``, ``pgrep Dot | xargs kill``) is chosen by
    # a name, as ``pkill`` chooses it; a pid of 0 or below one names a process group, or every process the owner
    # may signal (``kill -9 -0``, ``kill -- -1``), which no pid of the run's own is.
    if (
        command in _PROCESS_KILL_NAMES
        or any(_SUBSTITUTED in arg for arg in args)
        or (command == "kill" and _kills_a_group(pids))
    ):
        return [_finding("high", ("destructive", "outside_workspace"), f"{command} terminates every process of a name")]
    return [_finding("medium", ("destructive",), f"{command} terminates a process")]


def _assess_the_rest(command: str, args: list[str], scope: ShellScope, given: _Input) -> list[Finding]:
    """What is left: a sender, an installer, an interpreter, a writer, an archive, a safe command, a program handed
    a command line, and a program the guard does not know."""
    sender: Finding | None = _assess_sender(command, args)
    if sender is not None:
        return [sender]
    installer: Finding | None = _assess_installer(command, args)
    if installer is not None:
        return [installer]
    if command in _INTERPRETERS:
        return _assess_interpreter(command, args, scope, given)
    if command in _WRITERS:
        strip: list[str] = _option_values(args, "", "--strip-program") if command == "install" else []
        return [
            _assess_writes(command, args, scope),
            *_replaced_by(command, args, scope),
            *_changing(_written_paths(command, args, scope)),
            *(
                found
                for program in strip
                for found in _handed_runs(program, _assess_handed_line(program, scope, "word"), scope)
            ),
        ]
    if command in _TARS or command == "unzip":
        return [
            _finding("low", (), f"runs {command}"),
            *_writes_to(command, _unpacked_into(command, args), scope),
            *_writes_to(command, _archive_written(command, args), scope),
            *(_carried_lines(command, args, scope, given) or []),
        ]
    written: list[str] | None = _writes_where(command, args, given)
    if written is not None:
        filters: list[str] = _option_values(args, "", "--filter") if command == "split" else []
        return [
            _finding("low", (), f"runs {command}"),
            *_writes_to(command, written, scope),
            *(_carried_lines(command, args, scope, given) or []),
            *(
                found
                for program in filters
                for found in _handed_runs(program, _assess_handed_line(program, scope, "word"), scope)
            ),
        ]
    if command == "man":
        pagers: list[str] = _option_values(args, "-P", "--pager")
        return [
            _finding("low", (), "runs man"),
            *(
                found
                for pager in pagers
                for found in _handed_runs(pager, _assess_handed_line(pager, scope, "word"), scope)
            ),
        ]
    if command in _SAFE_COMMANDS:
        return [_finding("safe", (), command)]
    carried: list[Finding] | None = _carried_lines(command, args, scope, given)
    if carried is not None:
        return [_finding("low", (), f"runs {command}"), *carried]
    return [_finding("low", (), f"runs {command}"), *_given_lines(args, scope)]


# The options with which a program is given a command line or code to run (``tcsh -c``, ``npx -c``, ``npm exec
# --call``, ``docker exec c sh -c``), read as a line when the program is not one the guard knows (K1-04).
_LINE_OPTIONS: frozenset[str] = frozenset({"-c", "-e", "--command", "--call", "--eval", "--exec", "--execute"})
# What makes a value a command line rather than one word (``gcc -c main.c``, ``ffmpeg -c copy``): a blank, an operator
# or a substitution.
_LINE_CHARS: str = " \t\n;&|`<>"


# The programs that are given a command line to run by an option or a command of their own, not by the shell's ``-c``:
# the options of ``tar`` (GNU's and bsdtar's) whose value is a program or a line, ``(short, long)``; vim's Ex commands
# (``-c``, ``--cmd``, ``+``); sqlite3's dot commands; emacs's Lisp (``--eval``).
_TAR_LINE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("-I", "--use-compress-program"),
    ("", "--to-command"),
    ("", "--info-script"),
    ("", "--new-volume-script"),
    ("", "--rsh-command"),
)
_TAR_ACTION_LINE: str = "exec="
_VIMS: frozenset[str] = frozenset({"vim", "nvim", "vi", "view", "ex", "gvim", "mvim", "vimdiff", "rvim", "rview"})
_VIM_EX_OPTIONS: tuple[tuple[str, str], ...] = (("-c", ""), ("", "--cmd"))
# A shell escape in an Ex command: ``!cmd`` at its start, after a range (``%!cmd``, ``1,5!cmd``) or after a word and
# a blank (``r !cmd``, ``w !cmd``, ``silent !cmd``), but not a ``!`` that ends a command (``q!``, ``w!``).
_VIM_SHELL_ESCAPE: re.Pattern[str] = re.compile(r"(?:^|[\s%\d,;.$])!\s*(\S.*)\Z", re.DOTALL)
_SQLITE_SHELL: re.Pattern[str] = re.compile(r"\s*\.(?:shell|system)\s+(\S.*)", re.IGNORECASE)
_SQLITE_PIPING: re.Pattern[str] = re.compile(r"\s*\.(?:import|output|once|read)\b(.*)", re.IGNORECASE)
_EMACSES: frozenset[str] = frozenset({"emacs", "emacsclient"})
_EMACS_LISP_OPTIONS: frozenset[str] = frozenset(
    {"--eval", "-eval", "--execute", "-execute", "--funcall", "-funcall", "-f", "-e"}
)
# What starts a program from Lisp: the ``shell-command`` family takes a command line, the others (``call-process``,
# ``start-process``, ``make-process``, ``process-lines``) a program and its words.
_LISP_SPAWNS: re.Pattern[str] = re.compile(
    r"\(\s*(?:[\w:-]*(?:shell-command|call-process|start-process|make-process|process-file|process-lines|"
    r"start-file-process)[\w-]*)"
)
_LISP_SHELL_LINE: re.Pattern[str] = re.compile(r'\(\s*[\w:-]*shell-command[\w-]*\s+"((?:[^"\\]|\\.)*)"')
_LISP_ESCAPE: re.Pattern[str] = re.compile(r"\\(.)")


def _vim_lines(args: list[str]) -> list[str]:
    """The command lines vim is told to run: the shell escape of each Ex command it is given with ``-c``, ``--cmd``
    or ``+``, with the colon and the blanks before it dropped (``-c '!cmd'``, ``-c ':!cmd'``, ``+'!cmd'``)."""
    commands: list[str] = [value for short, long in _VIM_EX_OPTIONS for value in _option_values(args, short, long)]
    commands.extend(word[1:] for word in args if word.startswith("+") and len(word) > 1)
    escapes: list[re.Match[str] | None] = [_VIM_SHELL_ESCAPE.search(line.lstrip(": \t")) for line in commands]
    return [found.group(1) for found in escapes if found is not None]


def _sqlite_lines(texts: list[str]) -> list[str]:
    """The command lines sqlite3's shell is told to run, in the arguments (a ``-cmd`` value, a statement) or on its
    input: a ``.shell`` or ``.system`` line, and the ``|command`` that ``.import``, ``.output``, ``.once`` and
    ``.read`` take in place of a file."""
    lines: list[str] = []
    for text in texts:
        for line in text.splitlines():
            shell: re.Match[str] | None = _SQLITE_SHELL.fullmatch(line)
            if shell is not None:
                lines.append(shell.group(1))
                continue
            piping: re.Match[str] | None = _SQLITE_PIPING.fullmatch(line)
            words: list[str] = (_split_words(piping.group(1)) or []) if piping is not None else []
            lines.extend(word[1:] for word in words if word.startswith("|") and len(word) > 1)
    return lines


def _lisp_findings(program: str, scope: ShellScope) -> list[Finding]:
    """Lisp that emacs is told to evaluate: the command line of each ``shell-command`` form with a string in it is
    judged as that line; any other form that starts a program is code the guard cannot read."""
    spawns: int = len(_LISP_SPAWNS.findall(program))
    lines: list[str] = [_LISP_ESCAPE.sub(r"\1", found) for found in _LISP_SHELL_LINE.findall(program)]
    findings: list[Finding] = [found for line in lines for found in _assess_handed_line(line, scope, "word")]
    if spawns > len(lines):
        findings.append(_unknown("emacs evaluates Lisp that starts a program, which the guard does not read"))
    return _handed(program, findings)


def _carried_lines(command: str, args: list[str], scope: ShellScope, given: _Input) -> list[Finding] | None:
    """What a program the guard knows runs when it is handed a command line by an option or a command of its own
    (item 1302), judged as the same line under ``bash -c`` is: ``tar``'s compress program, ``--to-command`` and
    checkpoint ``exec=`` action, vim's shell escapes in ``-c``, ``--cmd`` and ``+``, sqlite3's ``.shell`` and
    ``.system``, emacs's ``shell-command``. None for a program that is not one of these (its ``-c`` is read by
    :func:`_given_lines`); an option or a command without a command line carries none."""
    # Each line with whether the outer shell filled it in: an argument's quoted dollars stand marked, while a
    # text sqlite3 is given carries its own fact beside it (item 4182).
    lines: list[tuple[str, _Filled]]
    if command in _TARS:
        values: list[str] = [
            value for short, long in _TAR_LINE_OPTIONS for value in _option_values(args, short, long) if value
        ]
        actions: list[str] = _option_values(args, "", "--checkpoint-action")
        values.extend(
            action.removeprefix(_TAR_ACTION_LINE) for action in actions if action.startswith(_TAR_ACTION_LINE)
        )
        lines = [(value, "word") for value in values]
    elif command in _VIMS:
        lines = [(value, "word") for value in _vim_lines(args)]
    elif command == "sqlite3":
        lines = [(value, "word") for value in _sqlite_lines(args)]
        if given.text is not None:
            lines.extend((value, given.outer_filled) for value in _sqlite_lines([given.text]))
    elif command in _EMACSES:
        programs: list[str] = [
            value
            for index, word in enumerate(args)
            for value in ([args[index + 1]] if word in _EMACS_LISP_OPTIONS and index + 1 < len(args) else [])
            + ([word.partition("=")[2]] if word.startswith(("--eval=", "--execute=")) else [])
        ]
        return [found for program in programs for found in _lisp_findings(program, scope)]
    else:
        return None
    findings: list[Finding] = [
        found
        for line, filled in lines
        if line.strip()
        for found in _handed_runs(line, _assess_handed_line(line, scope, filled), scope)
    ]
    if command in _VIMS:
        findings.extend(_writes_to(command, _vim_writes(args), scope))
    return findings


def _vim_writes(args: list[str]) -> list[str]:
    """The files an Ex command writes by name (``-c 'w ~/.zshrc'``), not the ``w !command`` escape (4109)."""
    commands: list[str] = [value for short, long in _VIM_EX_OPTIONS for value in _option_values(args, short, long)]
    commands.extend(word[1:] for word in args if word.startswith("+") and len(word) > 1)
    writes: list[str] = []
    for command in commands:
        for part in command.lstrip(": \t").split("|"):
            found: re.Match[str] | None = re.fullmatch(r"\s*wq?!?\s+(\S+)\s*", part)
            if found is not None and not found.group(1).startswith("!"):
                # Vim expands a name in the file it writes (``-c 'w $HOME/.zshrc'``), so the quoted dollar
                # the line marked stands plain for it (item 4152).
                writes.append(_as_code(found.group(1)))
    return writes


def _given_lines(args: list[str], scope: ShellScope) -> list[Finding]:
    """What a program the guard does not know runs when it is given a command line with one of :data:`_LINE_OPTIONS`
    (separate or as ``--command=...``): each such value that is a line is judged as one, as ``docs/safety.md`` says a
    wrapper's string is; a value of one word is no line and is passed over."""
    lines: list[str] = []
    for index, word in enumerate(args):
        name, glued, value = word.partition("=")
        cluster: re.Match[str] | None = (
            None if word.startswith("--") else re.fullmatch(r"-[A-Za-z]{0,2}?[ceE](.*)", word, re.DOTALL)
        )
        if word in _LINE_OPTIONS and index + 1 < len(args):
            lines.append(args[index + 1])
        elif glued and name.startswith("--") and name in _LINE_OPTIONS:
            lines.append(value)
        elif cluster is not None:
            # A code option in a cluster of switches (``-xc``): its value is glued after it (``-xc<line>``) or
            # the next word, as ``--eval=<line>`` is read. A one-word value is no line (``gcc -xc main.c``).
            lines.append(cluster.group(1) or (args[index + 1] if index + 1 < len(args) else ""))
    return [
        found
        for line in lines
        if any(char in line for char in _LINE_CHARS) or "$(" in _as_code(line)
        for found in _handed_risky(line, _assess_handed_line(line, scope, "word"))
    ]


def _assess_alias(args: list[str], scope: ShellScope) -> list[Finding]:
    """``alias`` (and ``alias -g``, whose name stands for its value anywhere in a later line) keeps each ``name=value``
    it is given as a line that runs when the name does, in a later line or through ``eval``; each is judged now, as
    ``trap``'s line is (K1-06). Without a value it only prints."""
    lines: list[str] = [word.partition("=")[2] for word in _positional(args) if "=" in word]
    return [
        _finding("safe", (), "alias"),
        *(found for line in lines for found in _assess_handed_line(line, scope, "word")),
    ]


def _assess_privileged(command: str, args: list[str], scope: ShellScope, given: _Input) -> list[Finding]:
    options, rest = _options(args, _WRAPPER_VALUES[command])
    elevated: Finding = _finding("high", ("privilege",), f"runs with elevated privileges via {command}")
    if command == "su":
        lines: list[str] = [value for name, value in options if name in ("-c", "--command")]
        return [elevated, *[found for line in lines for found in _assess_handed_line(line, scope, "word")]]
    return [elevated, *_run_for(rest, scope, given)]


# The options that move a command into another folder before it reads the names it is given: ``-C`` of git, make, tar
# and env, and the long ones of uv, yarn, npm and the like (item 531).
_CHDIR_OPTIONS: frozenset[str] = frozenset(
    {"-C", "--directory", "--cwd", "--chdir", "--dir", "--working-directory", "--working-dir", "--workdir", "--prefix"}
)
# The most different folders the options of one command may move it to that are read: each is judged against every
# word of the command, so a line of many (``env -C ~ -C ~ ...`` forty times took a minute) asks instead.
_MOST_MOVES: int = 4


def _moved_scopes(words: list[str], scope: ShellScope) -> list[ShellScope] | None:
    """``scope`` in each folder the options of ``words`` move their command to, one after the other, so that a relative
    name is read from there: ``git -C ~ diff --no-index .ssh/id_rsa`` reads the key of ``~/.ssh``. A word that is no
    folder (``grep -C 3``) moves the scope to a place that holds nothing. A move to where an earlier one went is the
    same scope; None when there are more than :data:`_MOST_MOVES` different ones."""
    moved: list[ShellScope] = []
    where: ShellScope = scope
    for index, word in enumerate(words):
        name, glued, value = word.partition("=")
        if word in _CHDIR_OPTIONS and index + 1 < len(words):
            folder: str = words[index + 1]
        elif glued and name in _CHDIR_OPTIONS and name.startswith("--"):
            folder = value
        elif word.startswith("-C") and not word.startswith("--") and len(word) > 2:
            folder = word[2:]
        else:
            continue
        where = _with_places(where, _places(folder, where))
        if all(where.cwds != earlier.cwds for earlier in moved):
            moved.append(where)
            if len(moved) > _MOST_MOVES:
                return None
    return moved


def _run_for(words: list[str], scope: ShellScope, given: _Input) -> list[Finding]:
    """The command ``words`` that a wrapper or a runner runs, marked as handed to it by its name (:func:`_handed`), the
    assignments before the name passed over."""
    name: str = next((word for word in words if not _ENV_ASSIGNMENT.fullmatch(word)), "")
    return _handed_risky(name, _assess_simple(words, scope, given))


def _assess_wrapped(command: str, args: list[str], scope: ShellScope, given: _Input) -> list[Finding]:
    """A wrapper judged by the command it runs, its options and their values passed over: ``env`` in the directory of
    its ``-C`` and with the words of its ``-S``, ``timeout`` past its duration, ``watch`` on the line it repeats."""
    options, rest = _options(args, _WRAPPER_VALUES.get(command, frozenset()))
    if command not in ("builtin", "noglob", "nocorrect", "watch"):
        scope = replace(scope, builtins_off=True)  # the name is looked up outside the shell (item 4073)
    if command == "env":
        places: list[str] = [value for name, value in options if name in ("-C", "--chdir")]
        here: ShellScope = _with_places(scope, _places(places[-1], scope)) if places else scope
        words: list[str] = rest[1:] if rest[:1] == ["-"] else rest
        split: list[str] = [value for name, value in options if name in ("-S", "--split-string")]
        if not split:
            return _run_for(words, here, given)
        parts: list[str] | None = _split_words(split[-1])
        if parts is None:
            return [_unknown("env -S is given a string that cannot be parsed")]
        return _run_for([*parts, *words], here, given)
    if command in _WRAPPER_SKIPS:
        return _run_for(rest[_WRAPPER_SKIPS[command] :], scope, given)
    if command == "watch":
        return _handed_risky(" ".join(rest[:1]), _assess_handed_line(" ".join(rest), scope, "word"))
    if command == "command" and any(name in ("-v", "-V") for name, _ in options):
        return [_finding("safe", (), "command -v")]
    if command == "xcrun" and any(name in ("-f", "--find") for name, _ in options):
        return [_finding("safe", (), "xcrun --find")]
    return _run_for(rest, scope, given)


# zsh's tables (of its zsh/parameter module) whose elements are aliases and function bodies: setting one defines it.
_CODE_ARRAYS: frozenset[str] = frozenset(
    {
        "aliases",
        "galiases",
        "saliases",
        "functions",
        "dis_aliases",
        "dis_galiases",
        "dis_saliases",
        "dis_functions",
    }
)


def _assignment_findings(word: str, scope: ShellScope) -> list[Finding]:
    """What the assignment ``word`` (``NAME=value``) sets up for the programs it reaches: a command line one of them
    runs, judged now, or code one of them loads, which cannot be read; an empty value loads nothing."""
    assignment: re.Match[str] | None = _ENV_ASSIGNMENT.fullmatch(word)
    if assignment is None:
        return []
    name, value = assignment.group(1), assignment.group(2)
    if name in _CODE_ARRAYS:
        # An element of zsh's alias and function tables is a line that runs when its name does (item 1250:
        # ``aliases[x]='rm -rf ~/x'; eval x``); a whole table given at once holds values the guard does not keep.
        if _SUBSTITUTED in value:
            return [_unknown(f"sets zsh's {name} table to values only the running line knows")]
        return _assess_handed_line(value, scope, "word")
    if name in _COMMAND_VARIABLES:
        # ``LESSOPEN``'s value may start with ``|``, the pipe less reads through the command after it.
        line: str = value.lstrip("|")
        return _handed_runs(line, _assess_handed_line(line, scope, "word"), scope)
    # ``ENV`` is also an everyday name for an environment (``ENV=prod make deploy``): only a value that names a
    # file, with a slash in it, is the start file a POSIX shell reads (item 4109).
    if (name in _LOADING_VARIABLES or name.startswith(_LOADING_PREFIXES)) and value and (name != "ENV" or "/" in value):
        return [_unknown(f"sets {name}, which makes programs load or run what it names")]
    if name in _PLAIN_LOAD:
        return _option_loading_findings(name, value, scope)
    return []


def _option_loads(name: str, value: str) -> tuple[list[str], list[str]] | None:
    """The modules and files that the interpreter options in ``value`` load, and the folders they look for modules in;
    None when a word is neither an option listed as loading nothing nor one plain load. ``name``'s own former value
    (``NODE_OPTIONS="$NODE_OPTIONS --no-warnings"``) adds nothing to what was loaded already. Pure."""
    kept: tuple[str, ...] = (f"${name}", f"${{{name}}}", f"${{{name}:-}}", f"${{{name}-}}")
    loaded: list[str] = []
    folders: list[str] = []
    words: Iterator[str] = iter(value.split())
    for word in words:
        plain: str = word.replace("_", "-") if name == "NODE_OPTIONS" else word
        if _as_code(word) in kept or _LOADS_NOTHING[name].fullmatch(plain):
            continue
        load: re.Match[str] | None = _PLAIN_LOAD[name].fullmatch(word)
        if load is None or load.lastgroup is None:
            return None
        given: str = load[load.lastgroup] or next(words, "")
        folder: bool = load.lastgroup == "folder"
        places: list[str] = given.split(":") if folder else [_FILE_ADDRESS.sub("/", given)]
        if any(_PLAIN_PLACE.fullmatch(place) is None for place in places):
            return None
        (folders if folder else loaded).extend(places)
    return loaded, folders


def _option_loading_findings(name: str, value: str, scope: ShellScope) -> list[Finding]:
    """What setting ``name`` loads (item 4109): a bare module or a file of the workspace loads as the script beside it
    does, marked carried. Anything else is code the guard cannot read: a file, or a folder modules are looked for in,
    outside the workspace, an address, and an option it does not know."""
    loads: tuple[list[str], list[str]] | None = _option_loads(name, value)
    loaded, folders = loads or ([], [])
    placed: list[str] = [target for target in loaded if target.startswith(("/", ".")) or ".." in target]
    if loads is None or any(_path_class(place, scope) != "workspace" for place in (*placed, *folders)):
        return [_unknown(f"sets {name}, which makes programs load or run what it names")]
    return [_marked(_finding("low", (), f"sets {name}, which loads {', '.join(loaded)}"), value)] if loaded else []


def _assess_trap(args: list[str], scope: ShellScope) -> list[Finding]:
    """``trap`` keeps its first operand as a command line that runs later (on a signal, or when the shell exits), which
    is judged now; ``-l`` and ``-p`` only print, and ``-`` resets."""
    operands: list[str] = args[1:] if args[:1] == ["--"] else args
    if not operands or operands[0] in ("-l", "-p", "-", ""):
        return [_finding("safe", (), "trap")]
    return _assess_handed_line(operands[0], scope, "word")


def _runner_starts(args: list[str], own: int | None) -> list[int]:
    """Where in ``args``, the words a runner is given, the command it runs may begin. An operand right after an option
    may be that option's value (one not in :data:`_RUNNER_SWITCHES`, without ``=``), so the command may begin there
    or at a later operand; one after another operand, or first, is where it begins, and the words after it are its
    own, as is the word after ``--``. ``own`` operands of the runner come first; None stands for any number, each of
    which may be the command too."""
    starts: list[int] = []
    left: int = own or 0
    for index, word in enumerate(args):
        if word == "--":
            return [*starts, index + 1] if index + 1 < len(args) else starts
        if word.startswith("-"):
            continue
        if left:
            left -= 1
            continue
        starts.append(index)
        before: str = args[index - 1] if index else ""
        valued: bool = before.startswith("-") and "=" not in before and before not in _RUNNER_SWITCHES
        if own is not None and not valued:
            return starts
    return starts


def _assess_runner(command: str, args: list[str], scope: ShellScope, given: _Input) -> list[Finding] | None:
    """A tool of :data:`_RUNNERS` judged by the command it runs (:func:`_runner_starts`), after its own word where a
    command would stand (``uv --directory x run``); None when it is not running one (``uv sync``, ``npm test``)."""
    words: frozenset[str] = _RUNNERS[command]
    rest: list[str] = args
    if words:
        at: int | None = next((index for index in _runner_starts(args, 0) if args[index] in words), None)
        if at is None:
            return None
        rest = args[at + 1 :]
    starts: list[int] = _runner_starts(rest, _RUNNER_OPERANDS.get(command, 0))
    outside: ShellScope = replace(scope, builtins_off=True)
    readings: list[Finding] = [found for index in starts for found in _run_for(rest[index:], outside, given)]
    # ``npx -c 'line'``, ``npm exec --call 'line'`` and ``pnpm exec -c`` run their line in a shell (K1-04).
    return [_finding("low", (), f"runs {command}"), *readings, *_given_lines(rest, scope)]


def _subscript_findings(words: list[str], scope: ShellScope) -> list[Finding]:
    """What the substitutions inside ``[...]`` of ``words`` run, judged as commands of their own (item 4073)."""
    return [found for word in words for body in _subscript_bodies(word) for found in _assess_all(body, scope)]


def _moved_findings(command: str, plain: list[str], scope: ShellScope) -> list[Finding]:
    """The words of ``plain`` read from each folder its options move the command to (item 531)."""
    moves: list[ShellScope] | None = _moved_scopes(plain[1:], scope)
    if moves is None:
        return [
            _maybe_protected("moves between more folders than the guard reads, one of which may be a protected one")
        ]
    return [
        found
        for moved in moves
        for found in (*_protected_words(plain[1:], moved), *_walks_over_protected(command, plain[1:], moved))
    ]


# The flags are possessive: a ``0`` flag and a width of digits overlap, so a format of zeroes alone backtracked through
# every split of them (item 4211). The slots are the same: only a ``*`` width or precision and the letter count.
_FORMAT_SLOT: re.Pattern[str] = re.compile(r"%(?:%|[-+ #0]*+(\*|\d+)?(?:\.(\*|\d+))?([diouxXeEfFgGaAcsbq]))")


def _format_words(form: str, args: list[str]) -> list[str]:
    """The ``args`` a ``printf``/``print -f`` format ``form`` reads as numbers, which zsh evaluates as arithmetic
    (``printf '%d' 'a[$(...)]'`` runs it; ``'%s'`` takes it as text). A format only the line knows reads any."""
    if "$" in form:
        return args
    slots: list[bool] = []
    for width, precision, letter in _FORMAT_SLOT.findall(form):
        slots.extend([True] * (width == "*") + [True] * (precision == "*") + [letter in "diouxXeEfFgGaA"])
    return [arg for index, arg in enumerate(args) if slots and slots[index % len(slots)]]


def _evaluating_words(command: str, args: list[str]) -> list[str]:
    """The words of ``command`` zsh evaluates a subscript in (item 4073): a name it is given, a number it reads, an
    assignment; the rest are text (``printf '%s'``, ``set --``, ``test x = y``, ``zstyle`` without ``-g``)."""
    if command in ("print", "printf"):
        valued: frozenset[str] = frozenset({"-v", "-f", "-u", "-o", "-O", "-m", "-x", "-C"})
        options, rest = _options(args, valued if command == "print" else frozenset({"-v"}))
        names: list[str] = [value for name, value in options if name == "-v"]
        forms: list[str] = [value for name, value in options if name == "-f"] if command == "print" else rest[:1]
        given: list[str] = rest if command == "print" else rest[1:]
        return names + (_format_words(forms[0], given) if forms else [])
    if command == "set":
        flags: list[str] = args[: next((i for i, a in enumerate(args) if not a.startswith(("-", "+"))), len(args))]
        return _positional(args)[:1] if any("A" in flag[1:] for flag in flags) else []
    if command in ("zstyle", "strftime"):
        options, _ = _options(args, frozenset({"-g" if command == "zstyle" else "-s"}))
        return [value for _, value in options]
    if command in ("test", "[", "[["):
        numeric: tuple[str, ...] = ("-eq", "-ne", "-lt", "-le", "-gt", "-ge")
        return [
            word
            for index, arg in enumerate(args)
            for word in (
                args[max(0, index - 1) : index + 2]
                if arg in numeric
                else args[index + 1 : index + 2]
                if arg == "-v"
                else []
            )
        ]
    if command == "read":
        options, rest = _options(args, frozenset(f"-{letter}" for letter in "AadikKnNoOtu"))
        names = [value for name, value in options if name in ("-A", "-a")] + rest
        return [name.split("?", 1)[0] for name in names]  # ``read 'name?prompt'``: the prompt is text
    if command in _DECLARERS or command == "private":
        printing: bool = any(arg.startswith("-") and "p" in arg[1:].split("=", 1)[0] for arg in args)
        return [arg for arg in args if _ENV_ASSIGNMENT.fullmatch(arg)] if printing else args
    return args if command in _EVALUATING_BUILTINS else []


def _evaluated_subscripts(command: str, plain: list[str], scope: ShellScope) -> list[Finding]:
    """What the ``a[$(...)]`` words of a command that evaluates them run (item 4073). A program named by its path,
    or looked up outside the shell, takes them as text: ``/usr/bin/printf`` is not the builtin."""
    if "/" in plain[0] or scope.builtins_off:
        return []
    return _subscript_findings(_evaluating_words(command, plain[1:]), scope)


def _in_system_folder(head: str, scope: ShellScope) -> bool:
    """Whether the program ``head``, named by its path, is one of a system folder."""
    return _path_class(head, scope) == "system" or re.fullmatch(r"/usr/local/bin/[^/]+", head) is not None


def _name_findings(head: str, named: list[Finding], scope: ShellScope) -> list[Finding]:
    """What the way ``head`` names its program adds (item 4073): a bare name the table can redirect cannot be
    judged after a remap, and one found through a set PATH runs at least low; a builtin runs as itself either way,
    as does a program named in a system folder (``/usr/bin``, ``/opt/homebrew/bin``, ``/usr/local/bin``)."""
    builtin: bool = "/" not in head and head in _BUILTINS and not scope.builtins_off
    if "/" not in head and scope.remapped and not builtin:
        why: str = f"runs {head}, whose program the line remapped"
        return [_unread(reason=why) if any(finding.risk == "high" for finding in named) else _unknown(why)]
    if any(finding.risk != "safe" for finding in named) or builtin:
        return []
    if "/" not in head:
        return [_finding("low", (), f"runs {head} found through a PATH the line set")] if scope.path_set else []
    return [] if _in_system_folder(head, scope) else [_finding("low", (), f"runs {head}")]


def _assess_simple(words: list[str], scope: ShellScope, given: _Input) -> list[Finding]:
    """Judge one simple command (words without operators or redirects). Its reserved words, assignments and wrappers
    are looked through to the command they run, and a command named by a variable is judged under each name the line
    gave the variable; one named by what only the running line knows cannot be judged."""
    _check_reading_time(scope)
    plain: list[str] = _plain(words)
    if not plain:
        return []
    if plain[0] in _HEADERS:
        # A ``for`` name takes each word as an assignment's value does (item 4073).
        return _subscript_findings(plain[1:], scope) if plain[0] in ("for", "select", "foreach") else []
    head: str = plain[0]
    if _ENV_ASSIGNMENT.fullmatch(head):
        return [
            *_assignment_findings(head, scope),
            *_subscript_findings([head], scope),
            *_assess_simple(plain[1:], _marked_scope([head], scope), given),
        ]
    if len(head) > 1 and head.startswith("="):
        # zsh puts the path of the command in place of ``=rm``: looked up outside the shell, builtin or not.
        return _assess_simple([head[1:], *plain[1:]], replace(scope, builtins_off=True), given)
    if head == "-":
        # zsh's precommand modifier: ``- rm x`` runs ``rm x`` (K1-04).
        return _assess_simple(plain[1:], scope, given)
    braced: list[str] = _brace_words(head)
    if len(braced) > 1:
        # The shell makes several words of braces in the command's place, the first the command and the rest its first
        # arguments (K1-05: ``{rm,-rf,~/x}`` runs ``rm -rf ~/x``), where a word elsewhere is read as its alternatives.
        return _assess_simple([*braced, *plain[1:]], scope, given)
    names: list[str] | None = _expansions(head, scope)
    if names is None:
        return [_unknown("runs a command whose name is only known when the line runs")]
    if names != [head]:
        return [found for name in names for found in _assess_simple([*name.split(), *plain[1:]], scope, given)]
    if head not in _TEST_COMMANDS and any(char in head for char in _GLOB_CHARS):
        return [_unknown("runs a command whose name is a pattern the shell matches against file names")]
    program: str = _program(head)
    command: str = head if head == "." else _GNU_NAMES.get(program, program)
    named: list[Finding] = [
        *_assess_named(command, plain, scope, given),
        *_walks_over_protected(command, plain[1:], scope),
    ]
    if given.walked and _reads_a_name_list(command, plain[1:]) and _holds_protected(given.walked, scope):
        named.append(
            _maybe_protected(
                "reads the names of the files a search lists under a folder that holds a protected location"
            )
        )
    named.extend(_moved_findings(command, plain, scope))
    named.extend(_evaluated_subscripts(command, plain, scope))
    named.extend(_name_findings(head, named, scope))
    if "/" in head and head != command:
        # A program named by its path runs as itself: one the line downloaded or decoded counts as that run (items 385,
        # 528). What the program is is still read: a wrapper or a privilege command at that path still runs its command.
        return [*_runs_file(head, scope), *named]
    return named


def _assess_named(command: str, plain: list[str], scope: ShellScope, given: _Input) -> list[Finding]:
    """The command ``plain`` runs, named ``command``: a declarer, a privilege command, a wrapper (all looked through to
    what they run) or any other."""
    if command in _DECLARERS:
        declared: list[Finding] = [found for word in plain[1:] for found in _assignment_findings(word, scope)]
        return [*declared, *_assess_command(command, plain[1:], scope, given)]
    if command in _PRIVILEGE_WRAPPERS:
        return _assess_privileged(command, plain[1:], scope, given)
    if command in _WRAPPERS:
        return _assess_wrapped(command, plain[1:], scope, given)
    return _assess_command(command, plain[1:], scope, given)


def _assess_given(words: list[str], scope: ShellScope, given: _Input) -> list[Finding]:
    """The command ``words`` with ``given`` on its standard input. A text that may not be what it reads is judged as it
    was written, and as one nobody can read as well, and each of several texts on its own, with its own words for what
    reads words (``xargs``): none hides another (item 3986). The provenance marks are read here, once, for every
    reader (item 4249): an input with an unread part, a named script, a pass-through or a rewritten text beside a
    shown text is one nobody can read for anything that is not a shell or a source, which read the marks themselves."""
    whole: _Input = replace(given, rewritten=False, others=())
    readings: list[_Input] = [replace(whole, text=text, outer_filled=filled) for text, filled in given.texts()]
    run: list[str] | None = _provenance_run(_plain(words), scope) if words else []
    shell: bool = run is not None and bool(run) and (_program(run[0]) in _SHELLS or run[0] in ("source", "."))
    if not readings or (not shell and (given.rewritten or given.unread or given.scripts or given.passed)):
        readings.append(replace(whole, text=None))
    readings.extend(
        replace(whole, text=text, outer_filled=filled, paths=_given_text(text, filled).paths)
        for text, filled in given.others
    )
    findings: list[Finding] = []
    for read in dict.fromkeys(readings):
        findings.extend(found for found in _assess_simple(words, scope, read) if found not in findings)
    return findings


def _null_command(
    words: list[str], scope: ShellScope, texts: list[tuple[str, _Filled]], files: list[str]
) -> list[Finding]:
    """What a commandless segment runs when the line set ``NULLCMD`` or ``READNULLCMD`` (item 4073), judged with
    what it is given; a value only the running line knows cannot be judged. With neither set, as before."""
    plain: list[str] = _plain(words)
    if any(not _ENV_ASSIGNMENT.fullmatch(word) for word in plain):
        return []
    own: ShellScope = _assign_words(scope, plain)
    findings: list[Finding] = []
    for name, given in (
        (
            "NULLCMD",
            _Input(
                text="\n".join(text for text, _filled in texts),
                paths=tuple(text for text, _filled in texts),
                outer_filled=_all_filled(texts),
                others=tuple(texts),
                supplied=True,
            )
            if texts
            else None,
        ),
        ("READNULLCMD", _Input(text=None, paths=tuple(files), supplied=True, scripts=tuple(files)) if files else None),
    ):
        if given is None:
            continue
        for value in own.variables.get(name, ()):
            program: list[str] = value.split()
            if not program or "$" in value:
                findings.append(_unknown(f"runs what {name} names, which only the running line knows"))
            else:
                findings.extend(_assess_given(program, scope, given))
    return findings


@dataclass
class _Frame:
    """A compound command (``{ ...; }``, ``if ...; fi``, a loop, a ``case``) in one line: the segments inside it,
    the stage of a pipe that feeds it, what its close redirects give it, and the snapshot of that pipe (item 4073)."""

    kind: str
    start: int
    end: int
    pipe_from: int | None
    sources: tuple[_Source, ...] = ()
    descriptors: tuple[tuple[str, tuple[_Source, ...]], ...] = ()
    snapshot: _Source | None = None


def _descriptor_sources(descriptors: tuple[tuple[str, tuple[_Source, ...]], ...], name: str) -> tuple[_Source, ...]:
    return next((sources for held, sources in descriptors if held == name), ())


def _held_by(reference: str, descriptors: Mapping[str, tuple[_Source, ...]], scope: ShellScope) -> list[_Source]:
    """What the descriptor ``reference`` (what follows ``<&`` or ``/dev/fd/``) holds: its number's, or a variable's --
    the name ``exec {fd}<<<...`` opened one under, and every number the line gave that variable. One that only the
    running line knows (``<&$3``, ``<&$(echo 3)``) may be any that is open."""
    variable: re.Match[str] | None = _DESCRIPTOR_VARIABLE.fullmatch(reference)
    name: str = (variable.group(1) or variable.group(2)) if variable is not None else reference
    given: tuple[str, ...] = tuple(scope.variables.get(name, ())) if variable is not None else (reference,)
    known: list[str] = [str(number) for text in given if (number := _number(text)) is not None]
    if variable is not None and name in descriptors:
        known.append(name)
    elif reference != "-" and (len(known) < len(given) or not given):
        known = list(descriptors)
    return [source for held in dict.fromkeys(known) for source in descriptors.get(held, ())][: _MOST_INPUTS + 1]


def _descriptor_file(path: str) -> str | None:
    """The descriptor ``path`` names as a file (``/dev/fd/3``, also climbed to by ``..``); None for any other file."""
    named: re.Match[str] | None = re.fullmatch(r"(?:.*/)?dev/fd/(.+)", posixpath.normpath(path), re.DOTALL)
    return named.group(1) if named is not None else None


def _process_source(body: str, scope: ShellScope, cache: dict[str, _Source]) -> _Source:
    """What a process substitution ``<(body)`` feeds what reads it: the text its pipeline prints, the operands it
    names and whether a stage of it decodes, read as a pipeline in the line is (item 4073)."""
    if body in cache:
        return cache[body]
    reading: _Reading = _read(body)
    tokens: list[str] | None = _tokenize(reading.text)
    written: _Input = _NO_INPUT
    operands: list[str] = []
    decoded: bool = False
    for operator, segment in _commands(_without_patterns(tokens)) if tokens is not None else []:
        if not (operator.startswith("|") and not operator.startswith("||")):
            written, operands, decoded = _NO_INPUT, [], False
        written = _piped(written, segment, reading.documents, scope, reading.process, cache)
        operands.extend(_positional(_plain(segment)[1:]))
        decoded = decoded or _decodes(_run_by_wrappers(_plain(segment), scope)[0])
    source: _Source = _Source(given=written, decoded=decoded, operands=tuple(operands))
    cache[body] = source
    return source


def _redirect_sources(
    words: list[str],
    documents: tuple[tuple[str, bool], ...],
    process: tuple[tuple[str, str], ...],
    scope: ShellScope,
    cache: dict[str, _Source],
) -> list[tuple[str, _Source]]:
    """The input each redirect in ``words`` opens, by descriptor: a here-string or here-document's text, a file, a
    process substitution, or another descriptor duplicated (``3<&0``), one opened before it in ``words`` too. Output
    redirects open no input."""
    sources: list[tuple[str, _Source]] = []
    held: dict[str, tuple[_Source, ...]] = dict(scope.descriptors)
    own: set[str] = set()
    descriptor: str | None = None
    index: int = 0
    while index < len(words):
        token: str = words[index]
        if _is_redirect(token):
            operand: str = words[index + 1] if index + 1 < len(words) else ""
            name: str = descriptor or "0"
            document: re.Match[str] | None = _DOCUMENT.fullmatch(operand)
            opened: list[_Source] = []
            if token == "<<<":
                opened = [_Source(given=_given_text(operand, "word"))]
            elif (
                token == "<<"
                and document is not None
                and len(document.group(1)) < 10
                and int(document.group(1)) < len(documents)
            ):
                opened = [_Source(given=_given_text(*_document_text(documents[int(document.group(1))])))]
            elif token in ("<", "<>") and operand:
                body: str | None = dict(process).get(operand)
                fd: str | None = _descriptor_file(operand)
                if body is not None:
                    opened = [_process_source(body, scope, cache)]
                elif fd is not None:
                    opened = _held_by(fd, held, scope)
                else:
                    script: _Input = _Input(text=None, paths=(operand,), supplied=True, scripts=(operand,))
                    opened = [_Source(given=script, operands=(operand,))]
            elif token == "<&" and operand:
                opened = _held_by(operand, held, scope)
            sources.extend((name, source) for source in opened)
            held[name] = (*(held[name] if name in own else ()), *opened)[: _MOST_INPUTS + 1]
            own.add(name)
            descriptor = None
            index += 2
            continue
        if (named := _descriptor(token)) is not None and index + 1 < len(words) and _is_redirect(words[index + 1]):
            descriptor = named
            index += 1
            continue
        index += 1
    return sources


# The compounds of a line and the word that closes each: a group, a subshell, a conditional, a loop and a ``case``.
_COMPOUND_OPENS: dict[str, str] = {
    "if": "if",
    "for": "loop",
    "select": "loop",
    "while": "loop",
    "until": "loop",
    "case": "case",
    "foreach": "foreach",
}
_COMPOUND_CLOSES: dict[str, str] = {
    "}": "brace",
    ")": "paren",
    "fi": "if",
    "done": "loop",
    "esac": "case",
    "end": "foreach",
}


def _token_places(tokens: list[str]) -> tuple[list[int], list[bool]]:
    """For each token, the segment it belongs to (an operator, the one after it) and whether a command begins
    there, so a reserved word is one only where it stands as one."""
    segment_of: list[int] = []
    starts_of: list[bool] = []
    completed: int = 0
    current: bool = False
    starts: bool = True
    for token in tokens:
        if token in _OPERATORS:
            if current:
                completed += 1
                current = False
            starts_of.append(starts)
            segment_of.append(completed)
            starts = True
        else:
            starts_of.append(starts)
            segment_of.append(completed)
            current = True
            starts = starts and token in _BEFORE_COMMAND
    return segment_of, starts_of


def _pipe_before(tokens: list[str], segment_of: list[int], index: int) -> int | None:
    """The pipe stage that feeds the compound opening at ``index``: the segment before its ``|``, past a ``!``
    or ``time`` in front of the compound (``echo ... | ! { sh; }`` is fed as ``| { sh; }`` is)."""
    at: int = index - 1
    while at >= 0 and tokens[at] in ("!", "time"):
        at -= 1
    return segment_of[at] - 1 if at >= 0 and tokens[at] in ("|", "|&") else None


def _close_redirects(tokens: list[str], index: int) -> list[str]:
    """The redirects after the compound close at ``index``: each a redirect and its operand, with the
    descriptor in front of it when one is named (``} 3<<<'...'`` is three tokens, ``} <<<'...'`` two)."""
    after: list[str] = []
    at: int = index + 1
    while at < len(tokens):
        if _descriptor(tokens[at]) is not None and at + 1 < len(tokens) and _is_redirect(tokens[at + 1]):
            after.extend(tokens[at : at + 3])
            at += 3
        elif _is_redirect(tokens[at]):
            after.extend(tokens[at : at + 2])
            at += 2
        else:
            break
    return after


def _compound_frames(
    tokens: list[str],
    segments: list[tuple[str, list[str]]],
    documents: tuple[tuple[str, bool], ...],
    process: tuple[tuple[str, str], ...],
    scope: ShellScope,
    cache: dict[str, _Source],
    descriptor_scopes: list[tuple[tuple[str, tuple[_Source, ...]], ...]],
) -> list[_Frame]:
    """The compounds of ``tokens`` matched over the token stream, before empty segments collapse (item 4073): a
    nested group's close, and the ``fi``/``done``/``esac`` that closes a conditional, a loop or a ``case``, each
    reach every command inside, with the input given at the close and the pipe that feeds the compound. A close
    redirect that duplicates a descriptor (``{ sh; } <&3``) reads the descriptors open where the compound
    starts (``descriptor_scopes``, by segment), so an ``exec`` before it is seen and one inside it is not."""
    segment_of, starts_of = _token_places(tokens)
    frames: list[_Frame] = []
    stack: list[_Frame] = []
    open_kinds: dict[str, int] = {}
    closes_at: list[int] = [at for at, token in enumerate(tokens) if token == ")"]
    close_pointer: int = 0
    index: int = 0
    while index < len(tokens):
        token: str = tokens[index]
        if token == "(" and tokens[index + 1 : index + 2] in (["("], [")"]):
            # Arithmetic ``((...))`` and a function's ``()`` open no compound the guard reads.
            while close_pointer < len(closes_at) and closes_at[close_pointer] <= index:
                close_pointer += 1
            index = closes_at[close_pointer] + 1 if close_pointer < len(closes_at) else len(tokens)
            continue
        kind: str | None = None
        if token in ("{", "("):
            kind = "brace" if token == "{" else "paren"
        elif starts_of[index]:
            kind = _COMPOUND_OPENS.get(token)
        if kind is not None:
            frame: _Frame = _Frame(
                kind=kind, start=segment_of[index], end=len(segments), pipe_from=_pipe_before(tokens, segment_of, index)
            )
            frames.append(frame)
            stack.append(frame)
            open_kinds[kind] = open_kinds.get(kind, 0) + 1
            index += 1
            continue
        closing: str | None = _COMPOUND_CLOSES.get(token) if token in ("}", ")") or starts_of[index] else None
        if closing is not None and open_kinds.get(closing, 0):
            while stack[-1].kind != closing:
                dropped: _Frame = stack.pop()
                dropped.end = segment_of[index]
                open_kinds[dropped.kind] -= 1
            frame = stack.pop()
            open_kinds[closing] -= 1
            frame.end = segment_of[index]
            at_start: ShellScope = replace(
                scope, descriptors=descriptor_scopes[min(frame.start, len(descriptor_scopes) - 1)]
            )
            # The close redirects come from the token stream, where a quoted operator still stands hidden; the
            # text a group hands its shell (``{ sh; } <<<'true; rm -rf ~'``) is judged with it given back.
            opened: list[tuple[str, _Source]] = _redirect_sources(
                [_shown(token) for token in _close_redirects(tokens, index)], documents, process, at_start, cache
            )
            frame.sources = tuple(source for name, source in opened if name == "0")
            frame.descriptors = tuple(
                (name, tuple(source for held, source in opened if held == name))
                for name in dict.fromkeys(name for name, _source in opened if name != "0")
            )
        index += 1
    # A compound that is given nothing and fed by no pipe changes no judgement; keeping thousands of them (an open
    # paren 8,192 times) would make the segment loop walk each one for every segment (item 4073).
    return [frame for frame in frames if frame.sources or frame.descriptors or frame.pipe_from is not None]


def _exec_descriptors(
    segment: list[str],
    words: list[str],
    documents: tuple[tuple[str, bool], ...],
    process: tuple[tuple[str, str], ...],
    scope: ShellScope,
    cache: dict[str, _Source],
) -> tuple[tuple[str, tuple[_Source, ...]], ...]:
    """The descriptors an ``exec`` with no command opens (``exec 3<<<'...'``), added to those the line already
    opened: every value a descriptor may hold is kept, as a variable's are, up to one more than is judged (item
    4073)."""
    plain: list[str] = _plain(words)
    if plain[:1] != ["exec"] or _options(plain[1:], frozenset({"-a"}))[1]:
        return scope.descriptors
    opened: list[tuple[str, _Source]] = _redirect_sources(segment, documents, process, scope, cache)
    merged: dict[str, tuple[_Source, ...]] = dict(scope.descriptors)
    for name, source in opened:
        merged[name] = tuple(dict.fromkeys((*merged.get(name, ()), source)))[: _MOST_INPUTS + 1]
    return tuple(merged.items())


def _descriptor_scopes(
    segments: list[tuple[str, list[str]]],
    documents: tuple[tuple[str, bool], ...],
    process: tuple[tuple[str, str], ...],
    scope: ShellScope,
    cache: dict[str, _Source],
) -> list[tuple[tuple[str, tuple[_Source, ...]], ...]]:
    """The descriptors open before each segment of a line, and after its last: what ``exec`` opened earlier in
    the line, for a compound close that duplicates one (``exec 3<<<'...'; { sh; } <&3``, item 4073)."""
    scopes: list[tuple[tuple[str, tuple[_Source, ...]], ...]] = []
    current: ShellScope = scope
    for _operator, segment in segments:
        scopes.append(current.descriptors)
        words: list[str] = _split_redirects(segment, documents)[0]
        descriptors = _exec_descriptors(segment, words, documents, process, current, cache)
        if descriptors != current.descriptors:
            current = replace(current, descriptors=descriptors)
    scopes.append(current.descriptors)
    return scopes


def _consumer_sources(
    segment: list[str],
    documents: tuple[tuple[str, bool], ...],
    process: tuple[tuple[str, str], ...],
    scope: ShellScope,
    cache: dict[str, _Source],
    frames: Sequence[_Frame],
) -> tuple[list[_Source], list[Finding]]:
    """The sources a segment reads by naming a descriptor or a process substitution (``sh <&3``, ``sh /dev/fd/3``,
    ``sh <(base64 -d blob)``), and what a shell, a ``source`` or an interpreter given one as its script runs of the
    text it holds, judged with the stand-in put as its standard input (item 4073)."""
    sources: list[_Source] = list(_descriptor_sources(scope.descriptors, "0"))
    descriptors: dict[str, tuple[_Source, ...]] = dict(scope.descriptors)
    for frame in frames:
        descriptors.update(frame.descriptors)
    around: ShellScope = replace(scope, descriptors=tuple(descriptors.items()))
    for name, source in _redirect_sources(segment, documents, process, around, cache):
        if name != "0":
            descriptors[name] = tuple(dict.fromkeys((*descriptors.get(name, ()), source)))[: _MOST_INPUTS + 1]
    for index, token in enumerate(segment):
        if token == "<&" and segment[index + 1 : index + 2]:
            sources.extend(_held_by(segment[index + 1], descriptors, scope))
    words, _targets, _emptied, _texts, _aside = _split_redirects(segment, documents)
    run, where = _run_by_wrappers(_plain(words), scope)
    # ``.`` is its own program name; ``_program`` would read it as a path and lose it, so ``. <(...)`` was
    # judged as a script file where ``source <(...)`` was read.
    program: str = run[0] if run and run[0] == "." else _program(run[0]) if run else ""
    if program not in (_SHELLS | _INTERPRETERS | {"source", "."}):
        return sources, []
    operands: list[str] = _consumer_operands(program, run[1:])
    references: list[str] = [*operands[:1], *_stdin_files(segment)]
    findings: list[Finding] = []
    for reference in references:
        held: list[_Source] = _reference_sources(reference, process, descriptors, scope, cache)
        sources.extend(held)
        if reference in operands[:1]:
            stand_in: str = "-" if program in _INTERPRETERS else "/dev/stdin"
            rewritten: list[str] = [stand_in if word == reference else word for word in words]
            findings.extend(
                found for source in held[:_MOST_INPUTS] for found in _assess_given(rewritten, where, source.given)
            )
    return sources, findings


def _consumer_operands(program: str, args: list[str]) -> list[str]:
    """The operands a shell, a ``source`` or an interpreter reads its script from; none when it is given inline
    code, whose operands are only its arguments."""
    if program in _SHELLS:
        inline, operands, _reads_input = _shell_arguments(args)
        return [] if inline else operands
    if program in ("source", "."):
        return args[1:] if args[:1] == ["--"] else args
    line: _InterpreterLine = _interpreter_line(program, args)
    return [] if line.code else list(line.operands)


def _reference_sources(
    reference: str,
    process: tuple[tuple[str, str], ...],
    descriptors: dict[str, tuple[_Source, ...]],
    scope: ShellScope,
    cache: dict[str, _Source],
) -> list[_Source]:
    body: str | None = dict(process).get(reference)
    if body is not None:
        return [_process_source(body, scope, cache)]
    fd: str | None = _descriptor_file(reference)
    return _held_by(fd, descriptors, scope) if fd is not None else []


def _assess_segment(
    segment: list[str],
    scope: ShellScope,
    piped: _Input,
    documents: tuple[tuple[str, bool], ...],
    inherited: tuple[_Source, ...],
    process: tuple[tuple[str, str], ...] = (),
    cache: dict[str, _Source] | None = None,
) -> tuple[list[Finding], ShellScope]:
    """Judge one simple command of the line as written (redirects included), and the scope it leaves. ``inherited``
    is what feeds it from around it -- a compound's close or pipe, a descriptor, a process substitution -- which
    its commands read (item 4073)."""
    words, targets, emptied, texts, aside = _split_redirects(segment, documents)
    # What the segment reads is read as one (item 4249): the pipe, a here-document beside it (zsh reads both,
    # item 3986), and a named file or descriptor its redirect gives it.
    source: _Input = _stage_source(piped, segment, documents, scope, process, cache if cache is not None else {})
    paths: tuple[str, ...] = (
        _given_text("\n".join(text for text, _filled in texts), _all_filled(texts)).paths if texts else piped.paths
    )
    given: _Input = replace(
        source,
        paths=paths,
        others=tuple(dict.fromkeys((*source.others, *piped.others, *texts, *aside))),
        rewritten=source.rewritten or piped.rewritten,
    )
    plain: list[str] = _plain(words)
    moves: bool = bool(plain) and plain[0] in _MOVES
    findings: list[Finding] = [
        *_protected_words(
            [word for word in segment if not _is_redirect(word) and _descriptor(word) is None],
            scope,
            climbs=not moves,
        ),
        *_assess_given(words, scope, given),
        *(found for extra in inherited for found in _assess_given(words, scope, extra.given)),
        *_null_command(words, scope, texts, _stdin_files(segment)),
        *_assess_redirects(targets, scope),
        *_replacing(emptied, [], scope),
        *_changing(_known_paths(targets, scope)),
    ]
    after: ShellScope = _next_scope(words, scope)
    decoded: tuple[Path, ...] = _decoded_writes(words, targets, scope)
    if decoded:
        after = replace(after, decoded=(*after.decoded, *decoded))
    descriptors = _exec_descriptors(segment, words, documents, process, after, cache if cache is not None else {})
    if descriptors != after.descriptors:
        after = replace(after, descriptors=descriptors)
    # From what the command itself left: an ``eval`` that wrote a file is remembered by its own line's reading.
    held: ShellScope = replace(scope, written=after.written)
    written: _Written = _after_writing(segment, words, piped, texts, held)
    return findings, replace(after, written=written, replaced=_after_replacing(segment, words, piped, texts, held))


def _universal_findings(command: str, scope: ShellScope) -> list[Finding]:
    findings: list[Finding] = []
    if mentions_protected(command, scope.protected):
        findings.append(_finding("high", ("secret_access",), "mentions a protected location"))
    if _PIPE_TO_SHELL.search(command):
        findings.append(_fetching("high", ("install",), "executes code downloaded from the network"))
    if _FORK_BOMB.search(command):
        findings.append(_finding("high", ("destructive",), "looks like a fork bomb"))
    if _DEVICE_WRITE.search(command):
        findings.append(_finding("high", ("destructive", "system_settings"), "writes to a raw disk device"))
    if _EXPANDS_AS_CODE.search(command):
        findings.append(_unknown("expands a variable as code"))
    findings.extend(_clipboard_findings(command))
    findings.extend(_vault_findings(command))
    return findings


def _clipboard_findings(text: str) -> list[Finding]:
    """What a line says of the clipboard anywhere in it, in any letter case (item 534): the command ``pbpaste`` (behind
    a wrapper the guard does not look through too), ``osascript`` with the clipboard named, and any pasteboard (inline
    code in another language). It is read as the line was written and as its words are once the shell has taken the
    quotes out (``pb''paste``, ``pb\\paste``, ``osa""script``, ``NSPaste''board``)."""
    findings: list[Finding] = []
    if _PBPASTE.search(text):
        findings.append(_reads_the_clipboard())
    if (_OSASCRIPT.search(text) and _CLIPBOARD_WORD.search(text)) or _PASTEBOARD.search(text):
        findings.append(_names_the_clipboard())
    return findings


def _frame_index(frames: list[_Frame]) -> tuple[dict[int, list[_Frame]], dict[int, list[_Frame]]]:
    """The compounds by the segment each starts at and by the pipe stage that feeds each, so the segment loop
    never walks every compound for every segment (item 4073)."""
    starting: dict[int, list[_Frame]] = {}
    fed_by: dict[int, list[_Frame]] = {}
    for frame in frames:
        starting.setdefault(frame.start, []).append(frame)
        if frame.pipe_from is not None:
            fed_by.setdefault(frame.pipe_from, []).append(frame)
    return starting, fed_by


@dataclass(frozen=True)
class _Within:
    """The compounds around a command of a line, and the inputs they give it, each once: the input given at the close of
    each and the pipe that feeds it. One more than :data:`_MOST_INPUTS` at most, which says that there are more."""

    frames: tuple[_Frame, ...] = ()
    inputs: tuple[_Source, ...] = ()


def _within_at(index: int, within: _Within, opening: Sequence[_Frame]) -> _Within:
    """``within`` at the command ``index``: without the compounds that ended, with those ``opening`` there. What they
    give is gathered again only when one of them changed, never for each command (item 4073)."""
    frames: list[_Frame] = [frame for frame in (*within.frames, *opening) if frame.end > index]
    if not opening and len(frames) == len(within.frames):
        return within
    inputs: dict[_Source, None] = {}
    for frame in frames:
        for source in (*frame.sources, *(() if frame.snapshot is None else (frame.snapshot,))):
            if len(inputs) <= _MOST_INPUTS:
                inputs[source] = None
    return _Within(tuple(frames), tuple(inputs))


def _inherited_sources(
    segment: list[str], reading: _Reading, state: ShellScope, cache: dict[str, _Source], within: _Within
) -> tuple[tuple[_Source, ...], list[Finding]]:
    """What feeds one segment from around it: the descriptors and process substitutions it names, and what the
    compounds around it give (item 4073). A command that may be given more inputs than are judged is asked about."""
    named, consumer = _consumer_sources(segment, reading.documents, reading.process, state, cache, within.frames)
    inputs: tuple[_Source, ...] = tuple(dict.fromkeys((*named, *within.inputs)))
    if len(inputs) > _MOST_INPUTS:
        consumer = [*consumer, _unknown("may give a command more inputs than can be judged")]
    return inputs[:_MOST_INPUTS], consumer


def _past_reading(command: str, scope: ShellScope) -> list[Finding]:
    """Why ``command`` is asked about instead of read: it is nested too deep, or the texts of its line that were judged
    already are past what is read of a line (item 4073): each time one was, but once in the second reading for a text
    handed on again in the same scope (item 4152)."""
    if scope.depth > _DEEPEST:
        return [_unknown("nests command strings too deeply to judge")]
    if not scope.left:
        # The second reading reads a text both as written and filled in, so it may read twice as much before it stops.
        times: int = _READ_TIMES * (2 if scope.filled else 1)
        scope.left.append(times * max(len(command), GUARDED_LINE_CHARS))
    scope.left[0] -= len(command) + _READ_EACH
    return [_unknown("hands its shells more text than can be judged")] if scope.left[0] < 0 else []


def _unread_payment(text: str, findings: Sequence[Finding]) -> list[Finding]:
    """The payment that ``text``, a whole line, shows in its plain words when a part of it was not read (item 4227,
    :class:`Finding`). Every mode asks about a payment by its flag alone, yolo and free mode too, and a part that is not
    read raises none. So the whole text is looked through once, nothing in it expanded: it names ``osascript``, a
    control is pressed, and a text beside a quotation mark asks to pay. A name put together as the line runs is not
    seen, as in a script that is read."""
    if not any(finding.unread for finding in findings):
        return []
    plain: str = _without_js_escapes(text).replace("\\", "")
    if _OSASCRIPT.search(plain) is None or _AS_UI_PRESS.search(plain) is None:
        return []
    labels: set[str] = {piece for ends in _LABEL_ENDS for piece in ends.split(plain) if len(piece) <= _LABEL_CHARS}
    return [_finding("high", ("financial",), _PAYS)] if any(label_asks_to_pay(label) for label in labels) else []


def _assess_all(command: str, scope: ShellScope) -> list[Finding]:
    """Judge a whole line: what it says anywhere (:func:`_universal_findings`), each simple command in order with the
    scope the commands before it leave and the input the pipe gives it, then the commands substituted into it, with
    the scope the line ends in (which holds every directory, value and link the line may have had)."""
    _check_reading_time(scope)
    if past := _past_reading(command, scope):
        return past
    command = _as_code(command)  # a word handed over as code: its literal dollars expand there
    reading: _Reading = _read(command)
    findings: list[Finding] = _universal_findings(command, scope)
    if reading.hidden:
        findings.append(_unknown("runs code from a zsh glob qualifier"))
    if reading.unclosed:
        findings.append(_unknown("a command substitution never closes, so where it ends cannot be told"))
    tokens: list[str] | None = _tokenize(reading.text)
    if tokens is None:
        return [*findings, _unknown("the line cannot be parsed, so what it runs cannot be judged")]
    findings.extend(_clipboard_findings(" ".join(tokens)))
    findings.extend(_vault_findings(" ".join(tokens)))
    state: ShellScope = replace(scope, depth=scope.depth + 1)
    # What the pipeline's stages before this one write into the pipe, their operands and whether one decodes: each
    # stage is read once, as it comes, not every stage again for each (item 1945).
    written: _Input = _NO_INPUT
    piped: list[str] = []
    decoded: bool = False
    plain_tokens: list[str] = _without_patterns(tokens)
    segments: list[tuple[str, list[str]]] = _commands(plain_tokens)
    cache: dict[str, _Source] = {}
    descriptor_scopes = _descriptor_scopes(segments, reading.documents, reading.process, state, cache)
    frames: list[_Frame] = _compound_frames(
        plain_tokens, segments, reading.documents, reading.process, state, cache, descriptor_scopes
    )
    within: _Within = _Within()
    certain, compound = True, False
    starting, fed_by = _frame_index(frames)
    for index, (operator, segment) in enumerate(segments):
        if not (operator.startswith("|") and not operator.startswith("||")):
            written, piped, decoded = _NO_INPUT, [], False
            certain = operator in ("", ";")
        # Where a compound or a function ends is not looked for: from its first word on nothing is certain.
        compound = compound or "{" in operator or "(" in operator or segment[0] in _KEYWORDS | _HEADERS | _MORE_HEADS
        within = _within_at(index, within, starting.get(index, ()))
        state = replace(state, certain=certain and not compound)
        inherited, consumer = _inherited_sources(segment, reading, state, cache, within)
        found, state = _assess_segment(segment, state, written, reading.documents, inherited, reading.process, cache)
        findings.extend(found)
        findings.extend(consumer)
        findings.extend(
            _fed_a_download(segment, [*piped, *(operand for source in inherited for operand in source.operands)], state)
        )
        findings.extend(_fed_a_decode(segment, decoded or any(source.decoded for source in inherited), state))
        # The stage reads with the descriptors the compounds around it opened at their close (item 4249).
        held: dict[str, tuple[_Source, ...]] = {**dict(state.descriptors), **{name: sources
            for frame in within.frames for name, sources in frame.descriptors}}  # fmt: skip
        around: ShellScope = replace(state, descriptors=tuple(held.items())) if within.frames else state
        written = _piped(written, segment, reading.documents, around, reading.process, cache)
        piped.extend(_positional(_plain(segment)[1:]))
        # The command the wrappers come to does not depend on where the line is, only the scope it runs in does.
        decoded = decoded or _decodes(_run_by_wrappers(_plain(segment), state)[0])
        for frame in fed_by.get(index, ()):
            frame.snapshot = _Source(given=written, decoded=decoded, operands=tuple(piped))
    # The same substituted command twice is judged once (a backtick 16,384 times, item 4073).
    for inner in dict.fromkeys(reading.substituted):
        findings.extend(_assess_all(inner, state))
        findings.extend(_substituted_listing(inner, state))
    return findings


def _read_twice(text: str, judge: Callable[[ShellScope], list[Finding]], scope: ShellScope) -> list[Finding]:
    """What ``judge`` finds in a whole line, ``text``: as written, and, where it may also do what the first reading
    does not show (items 4073, 4152), once more with that read too. The second reading only adds findings, so nothing
    the line as written shows is lost to a value put in, nor is a payment to a part that was not read
    (:func:`_unread_payment`)."""
    findings: list[Finding] = judge(scope)
    _check_reading_time(scope)
    if scope.respelled:
        findings = [*findings, *judge(replace(scope, filled=True, left=[]))]
        _check_reading_time(scope)
    return [*findings, *_unread_payment(text, findings), *_page_scripts_put_together(text, scope)]


def _merge(findings: list[Finding]) -> ShellAssessment:
    changes: tuple[str, ...] = tuple(dict.fromkeys(path for finding in findings for path in finding.changes))
    judged: list[Finding] = [finding for finding in findings if finding.reason != _CHANGES]
    if not judged:
        return ShellAssessment(
            risk="low", flags=(), reasons=("empty command",), fetches=False, changes=changes, carried=()
        )
    risk: Risk = max((finding.risk for finding in judged), key=lambda value: _RISK_ORDER[value])
    flags: list[Flag] = []
    for finding in judged:
        flags.extend(finding.flags)
    reasons: list[str] = [finding.reason for finding in judged if finding.risk != "safe"]
    return ShellAssessment(
        risk=risk,
        flags=tuple(dict.fromkeys(flags)),
        reasons=tuple(dict.fromkeys(reasons)) or ("read-only command",),
        fetches=any(finding.fetches for finding in judged),
        changes=changes,
        carried=tuple(dict.fromkeys(given for finding in judged for given in finding.carried)),
    )


def _scope(
    cwd: Path,
    workspace: Path,
    protected: tuple[Path, ...],
    dot_paths: tuple[Path, ...],
    read_script: Callable[[Path], str | None] | None = None,
) -> ShellScope:
    return ShellScope(
        cwds=(cwd,),
        workspace=workspace,
        protected=protected,
        dot_paths=dot_paths,
        links=(),
        variables={},
        depth=0,
        downloaded=(),
        decoded=(),
        remapped=False,
        path_set=False,
        builtins_off=False,
        deadline=[thread_time() + _MOST_READ_S],
        read_script=read_script,
    )


# The longest line the guard reads outside yolo and free mode (item 2648): its time grows faster than a line's length
# on some shapes (a 64 KB ``${(eee…`` took 1.1 s, a line of 13,000 words 0.9 s, on the event loop and holding the
# GIL), and no ordinary command comes near it (roadmap/2648.md has the measurement). A longer one is refused unread.
GUARDED_LINE_CHARS: int = 16 * 1024
LONG_LINE_REASON: str = (
    f"this command line is longer than the {GUARDED_LINE_CHARS:,} characters Dot's shell guard reads outside yolo and "
    "free mode; write what it holds to a file with write_file (a script, or the data it passes) and run that file "
    "with a short line instead"
)
# What a line past its reading limit is refused with (item 4251), in every mode: one plain sentence, naming the way
# forward. It is a refusal, not a question and not a verdict of high and unread, so nothing of the line runs.
TANGLED_LINE_REASON: str = (
    "this line is too tangled for Dot's shell guard to check; write it as several simple ones instead"
)


def assess_shell(
    command: str,
    cwd: Path,
    workspace: Path,
    protected: tuple[Path, ...],
    dot_paths: tuple[Path, ...],
    read_script: Callable[[Path], str | None] | None = None,
) -> ShellAssessment:
    """Classify ``command`` (a full shell line) as it would run in ``cwd``. A line with a NUL character is refused for
    what it gave (item 727): no shell runs it, and no word of it is judged. A line whose reading runs past its limit
    is refused too, in every mode (item 4251). ``read_script`` reads a script file the line names but did not
    write, once, at classify (item 4281); without it no file is read and the guard stays pure."""
    if "\0" in command:
        raise NulCharacterError("a command line cannot hold a NUL character", {})
    scope: ShellScope = _scope(cwd, workspace, protected, dot_paths, read_script)
    return _merge(_read_twice(command, partial(_assess_all, command), scope))


def typed_lines(pending: str | None, text: str) -> tuple[tuple[str | None, ...], str | None]:
    """The lines typing ``text`` at a terminal submits, the first one starting with ``pending`` (what sits on the line
    since it was last empty), and what is left on the line after it; ``None`` stands for a line that cannot be told.

    Enter submits the line, Delete takes back its last character, Ctrl-C drops it and Ctrl-U kills it back to the
    cursor, which is its end while the line is known; Tab completes a word, so the line can no longer be told. Any
    other control key (Escape and the arrows it starts, Ctrl-D, Ctrl-O, another Ctrl- shortcut) may move the cursor,
    recall history or submit the line, so it counts as submitting a line that cannot be told. An unknown line stays
    so until Enter or Ctrl-C."""
    lines: list[str | None] = []
    line: str | None = pending
    for char in text.replace("\r\n", "\n"):
        if char in _SUBMITS:
            lines.append(line)
            line = ""
        elif char == _DROPS_LINE:
            line = ""
        elif char in (_KILLS_LINE, _ERASES_CHAR):
            line = None if line is None else "" if char == _KILLS_LINE else line[:-1]
        elif char == _COMPLETES:
            line = None
        elif unicodedata.category(char) == "Cc":
            lines.append(None)
            line = None
        elif line is not None:
            line += char
    return tuple(lines), line


def assess_typed(
    lines: Sequence[str | None], cwd: Path, workspace: Path, protected: tuple[Path, ...], dot_paths: tuple[Path, ...]
) -> ShellAssessment:
    """``lines`` submitted at a terminal (as :func:`typed_lines` gives them), judged as one script run in ``cwd``; a
    line that cannot be told runs code that cannot be judged, and one whose reading runs past its limit is refused
    in every mode (item 4251)."""
    script: str = "\n".join(line for line in lines if line is not None)
    scope: ShellScope = _scope(cwd, workspace, protected, dot_paths)
    untold: list[Finding] = (
        [_unknown("the terminal line holds text Dot did not type or keys that edit it, so what it runs is unknown")]
        if None in lines
        else []
    )
    return _merge(_read_twice(script, lambda read: [*_assess_all(script, read), *untold], scope))


def assess_applescript(
    script: str,
    language: PressLanguage,
    cwd: Path,
    workspace: Path,
    protected: tuple[Path, ...],
    dot_paths: tuple[Path, ...],
) -> ShellAssessment:
    """Classify an AppleScript or JXA ``script``; the shell commands it spells out are judged like shell lines, and a
    script whose reading runs past its limit is refused in every mode (item 4251)."""
    judge: Callable[[ShellScope], list[Finding]] = partial(_applescript_findings, script, language=language)
    return _merge(_read_twice(script, judge, _scope(cwd, workspace, protected, dot_paths)))


def script_reaches_shell(script: str) -> bool:
    """Whether ``script`` can run shell commands, directly or by typing them into a terminal."""
    return _AS_SHELL.search(script) is not None
