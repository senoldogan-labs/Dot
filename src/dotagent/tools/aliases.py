"""The names other programs give the tools Dot has (item 4098). A model trained on them calls ``bash`` or ``read``, or
keeps its wire's prefix (``functions.shell``): the answer then names Dot's tool. A call is never run under another
name."""

import re
from collections.abc import Collection

# What a wire's format puts before or after a name.
_WRAPPING: re.Pattern[str] = re.compile(r"^(?:functions?|default_api|tools?)[.:]|<\|.*$")
# By name in lower case with no ``_`` or ``-``.
_OTHER_NAMES: dict[str, str] = {
    "bash": "shell",
    "sh": "shell",
    "terminal": "shell",
    "execcommand": "shell",
    "runcommand": "shell",
    "runshellcommand": "shell",
    "runterminalcommand": "shell",
    "read": "read_file",
    "cat": "read_file",
    "viewfile": "read_file",
    "write": "write_file",
    "createfile": "write_file",
    "edit": "edit_file",
    "strreplace": "edit_file",
    "strreplaceeditor": "edit_file",
    "grep": "search_files",
    "grepsearch": "search_files",
    "ls": "list_dir",
    "listdirectory": "list_dir",
    "searchweb": "web_search",
    "googlesearch": "web_search",
    "fetch": "web_fetch",
    "fetchurl": "web_fetch",
    "todowrite": "update_plan",
}


def _plain(name: str) -> str:
    return name.lower().replace("_", "").replace("-", "")


def meant_tool(name: str, offered: Collection[str]) -> str | None:
    """The tool of ``offered`` that ``name`` means: the same name without its wrapping, case and separators, or the
    name another program gives it; ``None`` when it means none of them."""
    plain: str = _plain(_WRAPPING.sub("", name.strip()))
    other: str | None = _OTHER_NAMES.get(plain)
    if other in offered:
        return other
    return next((held for held in offered if _plain(held) == plain), None)
