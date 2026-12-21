"""One thing on this Mac that can help a run, as find_help ranks and shows it."""

from typing import Literal

from dotagent.core.types import FrozenModel

type HelpKind = Literal["skill", "mcp_tool", "app", "found_skill", "found_server"]


class HelpItem(FrozenModel):
    """A skill, an MCP tool, a scriptable application, or a skill or an MCP server that another agent of the Mac set up
    and the owner can add (item 165). ``summary`` is what the run is told of it, ``use`` how the run uses it, and
    ``text`` the words it is ranked by, its name counted twice: a name says most of what a thing is for. ``index`` holds
    the Turkish words a skill of a spreadsheet, a document or Mac settings is also ranked by, a field of their own
    (item 3650); it is empty for everything else."""

    kind: HelpKind
    name: str
    summary: str
    use: str
    text: str
    index: str = ""
