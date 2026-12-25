"""The one list of the tools that write a file (item 4250): what the files search and the gallery read,
and what the store's file indexes hold, so no reader keeps a list of its own.

Dot's own loop and Claude Code on the owner's plan write through Dot's ``write_file`` and ``edit_file``
(the door). OpenCode's agent writes with its own ``write``, ``edit`` and ``patch`` -- the last of them
the tool its GPT models are given -- which stand in the timeline as ``opencode_write``,
``opencode_edit`` and ``opencode_patch`` and all ask permission as "edit" (``EDIT_TOOLS`` in
``opencode/run.py``). ``opencode_multiedit`` alone is legacy: it was the other engine's tool before
version 2, item 3824 took it out of the narration when Dot moved to that version, and nothing writes
the name today, but stored events still carry it and a file written under it is still a file a chat
wrote. ``generate_image`` is not here: it makes a picture, which the gallery lists beside these and
no search names. Changes does not read this list: it lists what can be undone, from the undo
journals alone.
"""

FILE_WRITE_TOOLS: tuple[str, ...] = (
    "write_file",
    "edit_file",
    "opencode_write",
    "opencode_edit",
    "opencode_patch",
    "opencode_multiedit",
)
LEGACY_FILE_WRITE_TOOLS: tuple[str, ...] = ("opencode_multiedit",)
# The list as SQL words for an ``IN (...)``: this module's own names, never a caller's.
FILE_WRITE_TOOLS_SQL: str = ", ".join(f"'{tool}'" for tool in FILE_WRITE_TOOLS)
FILE_RESULT_TARGET_SQL: str = (
    "CASE WHEN json_extract(data, '$.tool') = 'opencode_patch' AND json_type(data, '$.written_target') = 'text'"
    " THEN json_extract(data, '$.written_target') ELSE json_extract(data, '$.target') END"
)


def written_paths(target: str) -> tuple[str, ...]:
    """The paths a write's result ``target`` holds, one a line: a call that wrote several files (a
    ``patch`` of two, say) stores them joined by newlines, and the files search and the gallery both
    read them from here, so neither takes the joined words for one path nor reads a call's own
    ``patchText`` again."""
    return tuple(path for path in target.splitlines() if path)
