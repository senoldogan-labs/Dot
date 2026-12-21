"""A rule from the owner's words (item 110): the pattern written from the drafted parts fits the actions the rule means
and not the ones around them, a draft that breaks a check is refused, and the drafter asks the review model once more
for such a draft but answers words that make no rule with the model's reason."""

from pathlib import Path

import pytest

from dotagent.agent.review import _RULE_SYSTEM, RULE_TOOL, RuleDrafter, RuleWordsRequest, ToolBrief, rule_drafter_for
from dotagent.config import load_default_config
from dotagent.core.errors import InvalidValueError
from dotagent.core.types import JsonObject
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.calls import ModelCall
from dotagent.llm.router import ModelRouter
from dotagent.policy.drafting import DraftedRule, RuleDraft, rule_from_draft
from dotagent.policy.engine import decide_past_review, match_rule
from dotagent.policy.types import ActionInfo, Preset, Verdict
from dotagent.store.models import Behavior, RuleRecord
from dotagent.tools.shell import ShellArgs, classify_shell

TOOLS: frozenset[str] = frozenset({"shell", "browser_open", "browser_act", "write_file"})
WORDS: RuleWordsRequest = RuleWordsRequest(
    sentence="Let Dot run git status without asking me",
    tools=tuple(ToolBrief(name=name, description=f"The {name} tool. More about it.") for name in sorted(TOOLS)),
)


def _draft(tool: str, answer: Behavior, commands: list[str], mentions: list[str]) -> RuleDraft:
    return RuleDraft(tool=tool, answer=answer, commands=commands, mentions=mentions, problem="")


def _record(rule: DraftedRule) -> RuleRecord:
    return RuleRecord(
        id="rule-1",
        position=0,
        enabled=True,
        behavior=rule.behavior,
        tool_glob=rule.tool_glob,
        match_regex=rule.match_regex,
        description=rule.description,
        created_at=0.0,
    )


def _fits(rule: DraftedRule, action: ActionInfo) -> bool:
    return match_rule(action, [_record(rule)]) is not None


def _shell(command: str, workspace: Path) -> ActionInfo:
    """A shell command as the shell tool shows it to the policy: its summary, a line break, the command."""
    return classify_shell(ShellArgs(command=command), workspace, (), ())


def _page(url: str) -> ActionInfo:
    return ActionInfo(
        tool="browser_open", kind="browser_navigate", risk="low", summary=f"Open {url}", target=url, flags=()
    )


@pytest.mark.parametrize(
    ("command", "fits"),
    [
        ("git status", True),
        ("git status --short", True),
        ("  git diff HEAD~1 -- src/app.py", True),
        ("cd /Users/me/project && git status", True),
        ("git status; rm -rf build", False),
        ("git status && rm -rf build", False),
        ("git diff | sh", False),
        ("git diff > /tmp/out.txt", False),
        ("git status $(rm -rf build)", False),
        ("git status\nrm -rf build", False),
        ("echo git status", False),
        ("git statusx", False),
        ("git push origin main", False),
    ],
)
@pytest.mark.macos
def test_a_rule_that_lets_dot_run_a_command_fits_it_alone(command: str, fits: bool, tmp_path: Path) -> None:
    rule: DraftedRule = rule_from_draft(_draft("shell", "allow", ["git status", "git diff"], []), TOOLS)
    assert _fits(rule, _shell(command, tmp_path)) is fits


@pytest.mark.parametrize(
    ("named", "command", "fits"),
    [
        ("find", "find . -name '*.py'", True),
        ("find", "find . -name '*.py' -exec grep -l dot {} +", True),
        ("find", "find ~/Documents -exec rm -rf {} +", False),
        ("find", 'find ~/Documents -ex"ec" rm -rf {} +', False),
        ("find", "find ~/Documents -execdir rm -rf {} +", False),
        ("find", "find . -delete", False),
        ("find", "cd -delete && find . -delete", False),
        ("find", "find . -fprint /Users/me/.zshrc", False),
        ("find . -delete", "find . -delete", True),
        ("find . -delete", "find . -delete -exec rm -rf {} +", False),
        ("fd", "fd -e py", True),
        ("fd", "fd -e py -x rm -rf", False),
        ("rg", "rg --pre rm dot", False),
        ("sort", "sort --compress-program=rm names.txt", False),
        ("tar", "tar -xf a.tar", True),
        ("tar", "tar -xf a.tar --to-command='rm -rf /Users/me/Documents'", False),
        ("env", "env", True),
        ("env", "env A=1 rm -rf /Users/me/Documents", False),
        ("timeout 60 rm", "timeout 60 rm -rf /Users/me/Documents", True),
        ("uv run", "uv run pytest -q", True),
        ("uv run", "uv run rm -rf /Users/me/Documents", False),
        ("git", "git push origin main", True),
        ("git", "git rebase main --exec 'rm -rf /Users/me/Documents'", False),
        ("rm", "rm -rf /Users/me/Documents", True),
        ("npm install", "npm install left-pad", True),
    ],
)
@pytest.mark.macos
def test_a_rule_that_names_a_command_does_not_let_what_the_command_is_handed_through(
    named: str, command: str, fits: bool, tmp_path: Path
) -> None:
    """Item 3775: "let Dot run find" is no yes to what ``-exec`` runs or ``-delete`` removes; the owner's own words for
    it are."""
    for answer in ("allow", "preapproved"):
        rule: DraftedRule = rule_from_draft(_draft("shell", answer, [named], []), TOOLS)
        assert _fits(rule, _shell(command, tmp_path)) is fits


@pytest.mark.macos
def test_what_no_rule_names_is_asked_by_the_preset(tmp_path: Path) -> None:
    rule: DraftedRule = rule_from_draft(_draft("shell", "allow", ["find"], []), TOOLS)
    steps: tuple[tuple[str, Preset, Verdict], ...] = (
        ("find /Users/me/Documents -exec rm -rf {} +", "balanced", "ask"),
        ("find . -delete", "cautious", "ask"),
        ("find . -name '*.py'", "cautious", "allow"),
    )
    for command, preset, verdict in steps:
        action: ActionInfo = _shell(command, tmp_path)
        assert decide_past_review(action, "task", False, preset, [_record(rule)], None).verdict == verdict, command
    both: DraftedRule = rule_from_draft(_draft("shell", "allow", ["find", "find . -delete"], []), TOOLS)
    assert _fits(both, _shell("find . -delete", tmp_path)), "the longer of two commands names it"
    stopping: DraftedRule = rule_from_draft(_draft("shell", "handoff", ["find"], []), TOOLS)
    assert _fits(stopping, _shell("find . -delete", tmp_path)), "a rule that stops Dot stops this too"


@pytest.mark.parametrize(
    ("command", "fits"),
    [
        ("rm -rf build", True),
        ("cd /tmp && rm -rf build", True),
        ("sudo rm notes.txt", True),
        ("npm run format", False),
        ("git status", False),
    ],
)
@pytest.mark.macos
def test_a_rule_that_stops_dot_catches_a_command_anywhere(command: str, fits: bool, tmp_path: Path) -> None:
    rule: DraftedRule = rule_from_draft(_draft("shell", "ask", ["rm"], []), TOOLS)
    assert _fits(rule, _shell(command, tmp_path)) is fits


@pytest.mark.parametrize(
    ("url", "fits"),
    [
        ("https://x.com/home", True),
        ("https://mobile.x.com/compose/post", True),
        ("https://netflix.com/browse", False),
        ("https://x.company.example/", False),
    ],
)
def test_a_mention_fits_as_a_whole_word(url: str, fits: bool) -> None:
    rule: DraftedRule = rule_from_draft(_draft("browser_*", "handoff", [], ["x.com"]), TOOLS)
    assert _fits(rule, _page(url)) is fits


def _note(summary: str) -> ActionInfo:
    return ActionInfo(tool="write_file", kind="write", risk="low", summary=summary, target="notes.md", flags=())


@pytest.mark.parametrize("mention", ["\u200d", "\ufe0f", "\u0301", "\u203f"])
def test_a_mention_of_nothing_a_person_reads_as_a_word_is_refused(mention: str) -> None:
    """Item 629: a joiner, a variation selector, a combining mark or a connector alone is a word character to the
    engine, and still no word to match on."""
    with pytest.raises(InvalidValueError, match="needs a word to match on"):
        rule_from_draft(_draft("write_file", "ask", [], [mention]), TOOLS)


def test_a_mention_of_a_number_that_is_no_digit_to_the_engine_makes_a_rule() -> None:
    rule: DraftedRule = rule_from_draft(_draft("write_file", "ask", [], ["½"]), TOOLS)
    assert _fits(rule, _note("Write ½ now")) is True


@pytest.mark.parametrize(
    ("mention", "summary", "fits"),
    [
        # ``²`` and ``½`` are no word characters to the engine (``re`` took them for some): a boundary after them never
        # fit, and a rule that stops Dot at x² stopped it at nothing.
        ("x²", "Write the sum of x² and y", True),
        ("½ cup", "Write a recipe with ½ cup of milk", True),
        # A circled letter and a vowel sign are word characters to the engine (``re`` took them for none): the mention
        # is a whole word, not letters that fit inside another one.
        ("ⓐbc", "Write ⓐbc down", True),
        ("ⓐbc", "Write xⓐbc down", False),
        ("का", "Write का now", True),
        ("का", "Write काम now", False),
    ],
)
def test_a_mention_is_bounded_where_the_engine_that_matches_rules_sees_a_word(
    mention: str, summary: str, fits: bool
) -> None:
    """Item 629: the drafter puts a word boundary where the engine of ``policy.engine`` (``regex``) sees a word."""
    rule: DraftedRule = rule_from_draft(_draft("write_file", "ask", [], [mention]), TOOLS)
    assert _fits(rule, _note(summary)) is fits


@pytest.mark.parametrize(
    ("draft", "problem"),
    [
        (_draft("calendar_*", "allow", [], []), "the tool fits none of Dot's tools"),
        (_draft("browser_open", "allow", ["open"], []), "only a rule for the shell tool names commands"),
        (_draft("shell", "allow", ["git status"], ["status"]), "a rule names commands or mentions, not both"),
        (_draft("shell", "allow", ["git status && git push"], []), "a command that a rule lets Dot run is one plain"),
        (_draft("browser_*", "ask", [], ["..."]), "a command or a mention needs a word to match on"),
        # A word fits anywhere in a command line: a rule that lets Dot act on one would let the command with anything
        # chained to it through, which the plain-command guarantee is there to keep from it (item 561).
        (
            _draft("shell", "allow", [], ["git push"]),
            "a rule that lets Dot act and covers the shell tool names commands",
        ),
        (_draft("shell", "preapproved", [], ["git push"]), "a rule that lets Dot act and covers the shell tool"),
        (_draft("*", "allow", [], ["git push"]), "a rule that lets Dot act and covers the shell tool"),
        (_draft("s*", "preapproved", [], ["git push"]), "a rule that lets Dot act and covers the shell tool"),
    ],
)
def test_a_draft_that_breaks_a_check_is_refused(draft: RuleDraft, problem: str) -> None:
    with pytest.raises(InvalidValueError) as caught:
        rule_from_draft(draft, TOOLS)
    assert caught.value.message.startswith(problem)


@pytest.mark.parametrize(
    ("tool", "answer", "mentions"),
    [
        # A rule that stops Dot fits a word wherever the command mentions it, which is what it is for.
        ("shell", "ask", ["git push"]),
        ("shell", "handoff", ["git push"]),
        ("*", "handoff", ["mybank.com"]),
        # A rule that lets Dot act on a word of a page, a file or an address of another tool stays what it was.
        ("browser_*", "allow", ["mybank.com"]),
        ("write_file", "allow", ["notes.md"]),
        # Every use of every tool names no word: the broad rule the owner may ask for stays.
        ("*", "allow", []),
    ],
)
def test_words_still_make_the_rules_that_are_safe_for_them(tool: str, answer: Behavior, mentions: list[str]) -> None:
    rule: DraftedRule = rule_from_draft(_draft(tool, answer, [], mentions), TOOLS)
    assert (rule.tool_glob, rule.behavior) == (tool, answer)


# The AppleScript tool runs shell lines through ``do shell script``: a rule that lets Dot act on a word of a script fits
# a script that runs a command outside the workspace as well (the review of item 561), and it has no form for commands.
SCRIPTING: frozenset[str] = frozenset({*TOOLS, "apple_script"})


@pytest.mark.parametrize(
    ("tool", "answer"),
    [("apple_script", "allow"), ("apple_script", "preapproved"), ("apple_*", "allow"), ("*script", "preapproved")],
)
def test_a_rule_that_lets_dot_act_on_words_of_an_applescript_is_refused_as_it_is_for_the_shell(
    tool: str, answer: Behavior
) -> None:
    with pytest.raises(InvalidValueError) as caught:
        rule_from_draft(_draft(tool, answer, [], ["Notes"]), SCRIPTING)
    assert caught.value.message.startswith("a rule that lets Dot act and covers the apple_script tool names no words")


def test_a_rule_that_covers_the_shell_and_the_applescript_tool_says_what_it_says_of_the_shell() -> None:
    with pytest.raises(InvalidValueError) as caught:
        rule_from_draft(_draft("*", "allow", [], ["Notes"]), SCRIPTING)
    assert caught.value.message.startswith("a rule that lets Dot act and covers the shell tool names commands")


@pytest.mark.parametrize(
    ("answer", "mentions"),
    [("ask", ["Notes"]), ("handoff", ["Mail"]), ("allow", []), ("preapproved", [])],
)
def test_a_rule_for_the_applescript_tool_that_stops_dot_or_names_no_word_stays(
    answer: Behavior, mentions: list[str]
) -> None:
    rule: DraftedRule = rule_from_draft(_draft("apple_script", answer, [], mentions), SCRIPTING)
    assert (rule.tool_glob, rule.behavior) == ("apple_script", answer)


def test_the_drafters_prompt_and_the_field_say_what_the_refusal_says_of_the_applescript_tool() -> None:
    assert "covers the AppleScript tool (apple_script" in _RULE_SYSTEM
    assert "covers the AppleScript tool (apple_script" in str(RuleDraft.model_fields["mentions"].description)


@pytest.mark.macos
def test_a_rule_drafted_from_a_command_fits_it_alone_where_the_same_words_would_fit_a_chain(tmp_path: Path) -> None:
    """The owner's "let Dot run git push" is drafted as ``commands``: the pattern fits the command alone, where the
    same words as ``mentions`` (refused above) would have fitted ``git push; <anything>`` too."""
    rule: DraftedRule = rule_from_draft(_draft("shell", "allow", ["git push"], []), TOOLS)
    assert _fits(rule, _shell("git push", tmp_path))
    assert not _fits(rule, _shell("git push; echo chained", tmp_path))
    assert not _fits(rule, _shell("git push && echo chained", tmp_path))


def test_the_rule_reads_back_as_a_sentence_in_its_description() -> None:
    assert rule_from_draft(_draft("shell", "allow", ["git status", "git diff"], []), TOOLS).description == (
        "For “git status” or “git diff” run alone in the shell, with plain arguments (after a cd at most): "
        "Dot does it without asking."
    )
    assert rule_from_draft(_draft("browser_*", "handoff", [], ["mybank.com"]), TOOLS).description == (
        "For any use of browser_* (2 tools) that mentions “mybank.com”: Dot hands it to you."
    )
    assert rule_from_draft(_draft("write_file", "ask", [], []), TOOLS).description == (
        "For every use of write_file: Dot asks you first."
    )


def _turn(tool: str, commands: list[str], problem: str) -> ScriptedTurn:
    arguments: JsonObject = {
        "tool": tool,
        "answer": "allow",
        "commands": list(commands),
        "mentions": [],
        "problem": problem,
    }
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=RULE_TOOL, arguments=arguments),))


async def _drafter(turns: list[ScriptedTurn], calls: list[ModelCall]) -> RuleDrafter:
    async def record(call: ModelCall) -> None:
        calls.append(call)

    router: ModelRouter = ModelRouter(load_default_config(), record, {})
    await router.register("ollama", ScriptedProvider("ollama", turns))
    return rule_drafter_for(router, "ollama:scripted", 30.0, "rules:test")


async def test_a_draft_that_breaks_a_check_is_asked_for_once_more() -> None:
    calls: list[ModelCall] = []
    drafter: RuleDrafter = await _drafter(
        [_turn("browser_open", ["git status"], ""), _turn("shell", ["git status"], "")], calls
    )
    rule: DraftedRule = await drafter(WORDS)
    assert (rule.tool_glob, rule.behavior, rule.description) == (
        "shell",
        "allow",
        "For “git status” run alone in the shell, with plain arguments (after a cd at most): Dot does it without "
        "asking.",
    )
    assert [call.purpose for call in calls] == ["rule_draft", "rule_draft"]


async def test_words_that_make_no_rule_are_answered_with_the_models_reason() -> None:
    calls: list[ModelCall] = []
    drafter: RuleDrafter = await _drafter(
        [_turn("", [], "This is about the weather, not about what Dot may do.")], calls
    )
    with pytest.raises(InvalidValueError, match="about the weather"):
        await drafter(WORDS)
    assert len(calls) == 1


def test_a_long_description_is_trimmed_to_the_limit() -> None:
    mentions: list[str] = [f"{'word' * 10}-{index}" for index in range(6)]
    rule: DraftedRule = rule_from_draft(_draft("write_file", "preapproved", [], mentions), TOOLS)
    assert len(rule.description) == 300
    assert rule.description.endswith("…")
