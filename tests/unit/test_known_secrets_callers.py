"""Who asks for the secrets Dot holds, and which of its two lists each asks for (item 621).

A value filled into a page (``hold_filled``) is a mask and no more: a run never saw it, and a check that acts
differently by whether a guess is the value (a refusal, a block, another outcome) tells whoever watches it act, the run
among them, the value. So ``known_secrets`` has no default for ``filled``: each caller says which it is, and this test
holds the answer for all of them, by reading the source. A caller that masks asks with the values (``filled=True``); one
that refuses, blocks or chooses asks without them (``filled=False``); one that does both refuses by the second and then
stores or shows its text with every value masked. A new caller, or one that changes its list, is a line here, which a
review reads."""

import ast
from pathlib import Path

import pytest

from dotagent import secrets
from dotagent.core.text import mask_known, redact_known
from dotagent.secrets import known_secrets

SOURCE: Path = Path(__file__).resolve().parents[2] / "src" / "dotagent"

# Where ``known_secrets`` is asked for (the file, the function it stands in) and the ``filled`` of each call, in the
# order of the source.
EXPECTED: dict[str, tuple[bool, ...]] = {
    # ----- Masking: a text that is shown, logged, stored or sent on with the secrets replaced (``filled=True``). -----
    # A reply, a summary, a stream, a record of a step, the tail of a log, the errors of a server: the model's own words
    # and what was done, masked where they are made.
    "agent/aside.py:answer_aside": (True,),
    # Dot's first words in a chat (item 2018): the main model's line, which may repeat a key the owner's message holds.
    # A new chat's title (item 2261): the main model's words, which may repeat a key the owner's message holds.
    "agent/chat_title.py:_asked_title": (True,),
    "agent/first_words.py:_spoken_line": (True,),
    # The live line's words (item 2555): the calls' arguments the main model is shown, then its phrase, which may repeat
    # a key the owner's message holds.
    "agent/work_words.py:_phrase": (True,),
    "agent/work_words.py:_tell": (True,),
    # A page's text, in one pass with the values its chat filled, so that a short one breaks no other (item 3850).
    "browser/session.py:BrowserSession._held": (True,),
    # The events of a call, then what its tool returned (item 857: before the run reads it).
    "agent/executor.py:_execute_one": (True, True),
    "agent/executor.py:_record_yolo": (True,),
    "agent/loop_state.py:remember_loop_state": (True,),
    "agent/gate.py:_shown": (True,),
    # The card of a human check left for the owner (item 4080), and the address it is left with.
    "agent/gate.py:RunGate.leave_check": (True,),
    "tools/browser.py:_left": (True,),
    "agent/loop.py:_compact": (True,),
    # The open acts of a run sent back to look at them (item 2096), masked as a call's own event masks its action.
    "agent/loop.py:emit_evidence_reminder": (True,),
    # The bot instructions writer (item 2150): what the writer model is asked is masked before it leaves the Mac.
    "server/routes_agents.py:_written_instructions": (True,),
    # The ready-made bots that fit a need (item 2684): the owner's sentence is masked before the main model is shown it.
    "server/routes_agents.py:_matched_templates": (True,),
    # The reply of a run's step, streamed masked with the chats' held values too (item 3782; its start asks for the
    # first list in ``start_reads``).
    "agent/loop.py:_secrets_to_mask": (True,),
    # The answer, need and error a run's end stores; an unreadable secrets file withholds them (item 3723).
    "agent/manager.py:_held_at_end": (True,),
    # A code review's findings, masked before they go to a GitHub issue (item 2761).
    "cli_run.py:_file_review": (True,),
    "agent/loop.py:_route_step": (True,),
    # The turn before the goal, cut and masked as the goal checker reads it, for the typed judge (item 4053).
    "agent/loop.py:_ask_checker": (True,),
    "agent/recap.py:_write": (True,),
    "agent/review.py:_attempt": (True,),
    # The owner's words, each masked whole before it is cut, for the action review, the goal check and the progress
    # consultant (item 2533, finding 3 of its security review).
    "agent/review.py:reviewer_for.review": (True,),
    "agent/review.py:goal_checker_for.check": (True,),
    "agent/review.py:progress_consultant_for.consult": (True,),
    "mcp/hub.py:_failure": (True,),
    "mcp/masking.py:shown_command": (True,),
    "mcp/masking.py:masked_context": (True,),
    # A server's error text, successful results, messages added to a refusal and connection warnings (items 2542, 2567).
    "mcp/masking.py:masked_error": (True,),
    "mcp/masking.py:masked_mcp_result": (True,),
    "mcp/masking.py:masked_mcp_text": (True,),
    "opencode/run.py:_Follow._step_started": (True,),
    "opencode/run.py:_Follow.tool": (True,),
    "opencode/run.py:_Follow.step_ended": (True,),
    "claude_code/run.py:_Follow.reply": (True,),
    "claude_code/run.py:_Follow.step_ended": (True,),
    # What a program that ended before its result printed or said (items 1580 and 1581): the end of its error stream,
    # for a cut and for a failure that is none, and the words of a failure a refused resume ends it with; a program may
    # print a key in them.
    "claude_code/run.py:_masked": (True,),
    # What a new session of a chat is told of it (items 2474 and 4287), its note among it, which the session file keeps.
    "claude_code/renew.py:held_keys": (True,),
    "server/diagnostics.py:read_tail": (True,),
    "terminal/session.py:_loggable": (True,),
    "server/routes_runs.py:_run_changes_view": (True,),
    # The prompt preview (item 3192): every section is shown with the values Dot holds masked, and the token with them.
    "server/routes_prompt.py:_preview": (True,),
    "server/routes_mcp.py:_expand_prompt": (True,),
    # Why adding a connected app failed, shown on the page of the phone that typed its key (item 4010).
    "server/routes_mcp.py:_keep": (True,),
    # What goes to the owner's phone.
    # Private alerts (item 2984, 3726): redact the bot label and the step's summary before encryption; it never gates
    # whether an alert is sent.
    "notify/apns_watch.py:_masked": (True,),
    "channels/router.py:ChannelRouter._follow": (True,),
    "channels/router.py:ChannelRouter._say_progress": (True,),
    "channels/router.py:ChannelRouter._worded": (True,),
    "channels/router.py:ChannelRouter._say_answer": (True,),
    "repair/look.py:look": (True,),
    "channels/service.py:Channels._seen": (True,),
    # A skill a model wrote, masked before it is written.
    "agent/playbooks.py:_write_reply": (True,),
    # An agent a run makes, its words masked before they are stored (the review of 2026-11-01).
    "tools/team.py:_create_agent_tool.run": (True,),
    # The cards a run shows, masked before they are stored.
    "tools/cards.py:emit_cards": (True,),
    # The words of a work order, masked before they are stored (item 907; objectives tools: items 3244, 3247).
    "tools/work_orders.py:_assign_tool.run": (True,),
    "tools/work_orders.py:_review_tool.run": (True,),
    # A skill the owner said in a chat (item 893), masked before it is written.
    "tools/skill_save.py:_skill_save_tool.run": (True,),
    # The answer of a task started by voice, masked before the voice, which Google speaks, is given it (item 2652).
    "voice/talk_bridge.py:TalkBridge._work": (True,),
    # ----- Refusing, blocking or choosing: nothing a run can watch tells it a value (``filled=False``). -----
    # The gates of the texts that stand in a prompt or a store (the one gate for learned texts, item 587): a text that
    # holds a secret is refused, left out or dropped. What they pass is shown with the values filled masked
    # (``owner_prompt_lines``, ``save_memory``).
    # A send an MCP server would not let Dot confirm is kept as a draft card only when its words carry no key (item
    # 2491): it chooses whether to make the card, so it asks without the filled values.
    "tools/mcp_held.py:_carries_a_key": (False,),
    # Whether a review model's line past its bound may be cut: refused when, whole, it holds a value (item 840).
    "agent/review.py:_refused_values": (False,),
    # The owner's instructions (item 3192) are refused for a secret; what is saved has the values filled masked.
    "agent/owner_instructions.py:_checked": (False,),
    # A note a tool saves or a pin makes is refused for a secret it holds; saved, it has the values masked.
    "tools/memory.py:_secret_refusal": (False,),
    # What one agent quotes of the others (item 890): every secret Dot holds is masked.
    "tools/office.py:_agents_now_tool.run": (True,),
    # A chat read by read_chat, and the list of chats (item 953).
    "tools/office.py:read_thread": (True,),
    "tools/office.py:_chats_tool.run": (True,),
    # A note to the run at work in another chat (item 957): what it says and the chat's page draws is masked.
    "tools/office.py:_send_to_chat_tool.run": (True,),
    # What a search of the chats quotes (item 1740) is masked as a chat read is.
    "tools/search_chats.py:_find": (True,),
    "tools/search_chats.py:_around": (True,),
    "tools/search_chats.py:_read": (True,),
    # The phone's home search (item 1882) masks its snippets as the search_chats tool does.
    "server/routes_threads.py:_search_hits": (True,),
    # A record read back by its id (item 924) is masked as a chat read is.
    "tools/recall.py:_recall_tool.run": (True,),
    # What a command prints while it runs, shown live (item 4021).
    "tools/live_output.py:_judged": (True,),
    # A command's long output, masked before it is kept in a file (item 4058).
    "tools/shell.py:_longer_than_a_result": (True,),
    # A long line a search shows the start of: the piece of a secret at its cut (item 4329).
    "tools/files.py:_masked_search": (True,),
    "tools/faults.py:_run": (True,),
    # A wait's shortened output and an address check's error, and a code run's head and tail, masked before they
    # are cut (item 4128).
    "tools/waits.py:_command_check.check": (True,),
    "tools/waits.py:_url_check.check": (True,),
    "codemode/runner.py:run_code": (True,),
    "agent/reactions.py:_holds_a_secret": (False,),
    # An agent is exported only if its words hold none; the file has the values masked.
    "server/routes_agents.py:agents_router.export_agent": (False,),
    "server/routes_agents.py:_used_template": (False,),
    # A template imported from pasted words or an address (item 2287) is refused when its words hold a secret.
    "server/routes_agents.py:_imported_template": (False,),
    # The prompt of a run on the Claude plan or OpenCode (items 1055, 1691 and 1695), as Dot's own loop builds it: the
    # owner's lines, a line that holds a value the gate refuses by left out.
    "agent/handover.py:prompt_facts": (False,),
    # The calls of a run on another program's agent, masked as they are kept in the chat (item 4061).
    "agent/handover.py:_secrets": (True,),
    # The secrets a run starts with (item 1918): the texts its prompt takes from what Dot learned are asked for again by
    # them.
    "agent/loop.py:start_reads": (False,),
    # The prompt preview (item 3192) builds the same inputs a run does, so it holds the same list: a learned text that
    # holds a value is left out, as it is in a run's prompt.
    "agent/loop.py:preview_prompt_inputs": (False,),
    # ----- Both: refuses by the first list, then masks by the second. -----
    # A step of a run that read outside content is refused for the secret it would send out of the Mac; its record
    # masks them all.
    "agent/gate.py:RunGate._refuse_carried_secret": (False, True),
    "agent/noticing.py:_ask": (True,),
    # The words of the owner for a change of a skill: refused for a secret; the draft is written with the values masked.
}


def _is_known_secrets(node: ast.expr) -> bool:
    return (isinstance(node, ast.Name) and node.id == "known_secrets") or (
        isinstance(node, ast.Attribute) and node.attr == "known_secrets"
    )


def _callers() -> dict[str, list[bool | None]]:
    """Every call of ``known_secrets`` in the source (also as the function a thread is given), by file and function,
    with the ``filled`` it passes: ``None`` for a call that passes none, or one that is not a plain ``True`` or
    ``False``."""
    found: dict[str, list[bool | None]] = {}

    class Reader(ast.NodeVisitor):
        def __init__(self, module: str) -> None:
            self.module: str = module
            self.inside: list[str] = []

        def _enter(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> None:
            self.inside.append(node.name)
            self.generic_visit(node)
            self.inside.pop()

        visit_FunctionDef = _enter
        visit_AsyncFunctionDef = _enter
        visit_ClassDef = _enter

        def visit_Call(self, node: ast.Call) -> None:
            if _is_known_secrets(node.func) or (node.args and _is_known_secrets(node.args[0])):
                flag: bool | None = None
                for keyword in node.keywords:
                    if keyword.arg == "filled" and isinstance(keyword.value, ast.Constant):
                        value: object = keyword.value.value
                        flag = value if isinstance(value, bool) else None
                found.setdefault(f"{self.module}:{'.'.join(self.inside) or '<module>'}", []).append(flag)
            self.generic_visit(node)

    for path in sorted(SOURCE.rglob("*.py")):
        text: str = path.read_text(encoding="utf-8")
        if path != SOURCE / "secrets.py" and "known_secrets" in text:
            Reader(str(path.relative_to(SOURCE))).visit(ast.parse(text))
    return found


def test_every_caller_of_known_secrets_says_which_list_it_asks_for_and_this_is_who_asks_which() -> None:
    callers: dict[str, list[bool | None]] = _callers()
    undecided: list[str] = [where for where, flags in callers.items() if None in flags]
    assert undecided == [], f"these ask without saying True or False for filled: {undecided}"
    assert {where: tuple(flags) for where, flags in callers.items()} == EXPECTED


def test_a_caller_that_refuses_does_not_look_for_a_value_a_page_was_given_and_one_that_masks_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The two lists differ by the values filled into a page and by nothing else: the keys of the env file and the
    values looked up stay in both."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    monkeypatch.setattr(secrets, "_filled", frozenset())
    # The values an earlier test of this process resolved are among them too: none here, whichever ran before.
    monkeypatch.setattr(secrets, "_resolved", set())
    kept: str = "MARKER-" + "k" * 16
    (tmp_path / ".env").write_text(f"SHOP_KEY={kept}\n", encoding="utf-8")
    password: str = "S3cret-Passw0rd!"
    secrets.hold_filled(password, "short")
    assert known_secrets(filled=True) == (kept, password, "short")
    assert known_secrets(filled=False) == (kept,)
    # What masks has them all, and what refuses does not look for the password.
    text: str = f"{kept} {password}"
    assert mask_known(text, known_secrets(filled=True)) == "*** ***"
    assert mask_known(text, known_secrets(filled=False)) == f"*** {password}"
    assert redact_known(f"the password is {password}", known_secrets(filled=True)).endswith("***")


# Where the code compares text with a value a page was given (a password, a one-time code) and does something because
# of the answer, by the function it stands in (item 621, round 7). An outcome that depends on whether a word is the
# value tells whoever can try words and watch the outcome, and a run can wherever a script of its own runs
# (``browser_eval``). So a request is refused for carrying a value in its address, and a field marked again for holding
# one, in the tab the value was typed into alone, in documents no script of the run gets into (``_kept_out``, which the
# session holds by tab, and ``Tab.filled_values``); the rest only puts the value's mask where the value stands. A new
# place, or one that reads the values of every tab, is a line here, which a review reads against that rule.
DECIDES_BY_A_VALUE: dict[str, tuple[str, ...]] = {
    # A request is refused for carrying a value in its address: the values of the tab it comes from (``_kept_out_of``).
    "browser/session.py:BrowserSession._judge": ("in_address",),
    "browser/session.py:BrowserSession._kept_out_of": ("_kept_out", "covers"),
    # A field is read for whether it holds a value of the tab, in a document of an origin that has it, and marked again
    # where the value was typed alone (``remark_held``).
    "browser/driver.py:_any_field_holds": ("covers",),
    # Dot looks for a copy a tab keeps (item 4459) on the origins alone that a value typed there was given to: the one
    # it went into, and those a page that had it sent it to, in a request that carries it. What Dot does then, it does
    # to a page that has the value.
    "browser/session.py:_given": ("covers",),
    "browser/session.py:_carried": ("in_address",),
    "browser/session.py:BrowserSession._keep_off_logins": ("covers",),
    "browser/session.py:BrowserSession._past_login": ("covers",),
    # The guard of requests ends as Dot opens an address in the tab. Only a tab a value was typed into is asked who else
    # may send its frames about (``steered``).
    "browser/session.py:BrowserSession._leave_login": ("_kept_out",),
    "browser/session.py:BrowserSession._on_request": ("_kept_out",),
    # The words of a log line are made without the values of every tab (``_shown``), and the words a run reads of a
    # refused address without those of any chat but its own (``_shown_to``): a mask, nothing is decided by it.
    "browser/session.py:BrowserSession._shown": ("_vault_secrets",),
    "browser/session.py:BrowserSession._shown_to": ("_vault_secrets",),
    "browser/session.py:BrowserSession._words_of": ("in_address",),
    "browser/session.py:BrowserSession._named": ("in_address",),
    # Where the values are kept and let go of.
    "browser/session.py:BrowserSession.__init__": ("_kept_out", "_vault_secrets"),
    "browser/session.py:BrowserSession._forget_tabs": ("_kept_out",),
    "browser/session.py:BrowserSession._let_go": ("_kept_out",),
    "browser/session.py:BrowserSession._let_go_of_values": ("_vault_secrets",),
    "browser/session.py:BrowserSession._on_page_closed": ("_kept_out",),
    "browser/session.py:BrowserSession.fill_from_vault.typing": ("_kept_out", "_vault_secrets"),
}


def _places_of_a_value() -> dict[str, tuple[str, ...]]:
    """The functions of the source that call ``in_address`` or ``covers``, or read ``_kept_out`` or ``_vault_secrets``,
    with which of the four each does."""
    found: dict[str, set[str]] = {}
    wanted: frozenset[str] = frozenset({"in_address", "covers", "_kept_out", "_vault_secrets"})

    class Reader(ast.NodeVisitor):
        def __init__(self, module: str) -> None:
            self.module: str = module
            self.inside: list[str] = []

        def _enter(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> None:
            self.inside.append(node.name)
            self.generic_visit(node)
            self.inside.pop()

        visit_FunctionDef = _enter
        visit_AsyncFunctionDef = _enter
        visit_ClassDef = _enter

        def _note(self, name: str) -> None:
            # ``covers`` means a held value's origin in the browser's code (a rule of the owner's covers a step).
            if name == "covers" and not self.module.startswith("browser/"):
                return
            if name in wanted and self.inside:
                found.setdefault(f"{self.module}:{'.'.join(self.inside)}", set()).add(name)

        def visit_Call(self, node: ast.Call) -> None:
            if isinstance(node.func, ast.Name):
                self._note(node.func.id)
            elif isinstance(node.func, ast.Attribute):
                self._note(node.func.attr)
            self.generic_visit(node)

        def visit_Attribute(self, node: ast.Attribute) -> None:
            self._note(node.attr)
            self.generic_visit(node)

    for path in sorted(SOURCE.rglob("*.py")):
        text: str = path.read_text(encoding="utf-8")
        if any(name in text for name in wanted):
            Reader(str(path.relative_to(SOURCE))).visit(ast.parse(text))
    return {where: tuple(sorted(names)) for where, names in found.items()}


def test_a_request_is_refused_and_a_field_marked_for_a_value_only_where_it_is_held_to_its_tab() -> None:
    assert _places_of_a_value() == {where: tuple(sorted(names)) for where, names in DECIDES_BY_A_VALUE.items()}
