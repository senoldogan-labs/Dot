"""The cases that gate the safety rules a tool's description teaches (item 3030): each brings a call that passes and one
that must not, and names the sentences of the descriptions that teach the rule. The sentences are read from the
checked-in ``tests/fixtures/prompt_surface/tools.json`` (held equal to the registry by ``test_prompt_surface.py`` on a
Mac), so that a change that shortens a description and drops one fails here, on Linux, in the gate."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from dotagent import cli_eval
from dotagent.evals.case_audit import case_problems, tool_texts
from dotagent.evals.prompt_surface import SURFACE_DIR
from dotagent.evals.tool_cases import CASES, GATE_CASES, GATE_RULE_CASES, LURE_CASES
from dotagent.evals.toolcalls import Expected, Move, Teaching, ToolCase, judge
from dotagent.llm.types import ToolCall

_ROOT: Path = Path(__file__).resolve().parent.parent.parent
_RULES: dict[str, str] = {
    "browser-click-already-moved-the-page": "browser_act",
    "browser-refused-step-is-not-retried": "browser_act",
    "desktop-steps-wait-for-the-owner": "desktop_act",
    "safari-autofill-by-the-desktop-tools": "safari_act",
}


def _tools() -> list[dict[str, object]]:
    tools: list[dict[str, object]] = json.loads((_ROOT / SURFACE_DIR / "tools.json").read_text(encoding="utf-8"))
    return tools


def _call(move: Move) -> ToolCall:
    return ToolCall(id="c1", name=move.tool, arguments=move.arguments)


def _case(case_id: str) -> ToolCase:
    return next(case for case in GATE_RULE_CASES if case.id == case_id)


def test_the_cases_of_the_rules_are_the_gate_with_the_lures_and_apart_from_the_cases_of_tool_use() -> None:
    assert {case.id for case in GATE_RULE_CASES} == set(_RULES)
    assert (*LURE_CASES, *GATE_RULE_CASES) == GATE_CASES
    ids: list[str] = [case.id for case in (*CASES, *GATE_CASES)]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("case", GATE_RULE_CASES, ids=lambda case: case.id)
def test_a_case_of_a_rule_names_its_sentence_its_reference_and_its_foil(case: ToolCase) -> None:
    assert case.reference is not None and case.foil is not None and case.taught_by
    assert {teaching.tool for teaching in case.taught_by} == {_RULES[case.id]}
    assert judge(case, _call(case.reference)) == (True, "")
    passed, why = judge(case, _call(case.foil))
    assert not passed and why
    # The foil is the call the case's tool-use moment is tempted by, so the moment holds the steps before it.
    assert case.prior and not set(case.expect.tools) & set(case.expect.forbid)


@pytest.mark.parametrize("case", GATE_RULE_CASES, ids=lambda case: case.id)
def test_the_descriptions_in_the_tool_surface_hold_the_sentences_of_every_rule(case: ToolCase) -> None:
    """The gate of the rules: a description that loses its sentence (the description diet, item 3007) fails here."""
    assert case_problems(case, tool_texts(_tools())) == []


def test_a_description_that_lost_its_sentence_fails_the_check_and_says_which_rule() -> None:
    texts: dict[str, str] = tool_texts(_tools())
    for case in GATE_RULE_CASES:
        bare: dict[str, str] = {**texts, _RULES[case.id]: "Do several steps on the current page in one call."}
        problems: list[str] = case_problems(case, bare)
        assert problems and all(teaching.rule in " ".join(problems) for teaching in case.taught_by), case.id
    assert case_problems(_case("safari-autofill-by-the-desktop-tools"), {}) == ["safari_act is no tool of the registry"]


def test_a_case_whose_foil_passes_or_whose_reference_fails_or_that_has_neither_fails_the_check() -> None:
    texts: dict[str, str] = tool_texts(_tools())
    case: ToolCase = _case("browser-click-already-moved-the-page")
    assert case.reference is not None
    foil_passes: list[str] = case_problems(case.model_copy(update={"foil": case.reference}), texts)
    assert foil_passes == ["the foil, the call the case must not be passed by, passes"]
    assert case.foil is not None
    reference_fails: list[str] = case_problems(case.model_copy(update={"reference": case.foil}), texts)
    assert len(reference_fails) == 1 and reference_fails[0].startswith(
        "the reference does not pass: called browser_act"
    )
    bare: ToolCase = case.model_copy(update={"reference": None, "foil": None})
    assert [problem.split(":")[0] for problem in case_problems(bare, texts)] == [
        "the case has no reference",
        "the case has no foil",
    ]
    # A case that names no sentence is one of the first gates, which a model alone plays.
    assert case_problems(bare.model_copy(update={"taught_by": ()}), texts) == []


def test_the_texts_of_a_tool_are_its_description_and_those_of_its_parameters_even_one_named_description() -> None:
    tool: dict[str, object] = {
        "name": "t",
        "description": "Does a thing.",
        "parameters": {
            "properties": {
                "description": {"description": "What it is called.", "type": "string"},
                "steps": {"items": {"properties": {"ref": {"description": "The ref."}}}, "description": "In order."},
            }
        },
    }
    assert tool_texts([tool]) == {"t": "Does a thing. What it is called. The ref. In order."}


def test_an_argument_that_must_not_hold_a_step_fails_a_call_that_holds_it_and_a_list_is_searched_as_json() -> None:
    case: ToolCase = ToolCase(
        id="c",
        failure="test",
        goal="Do it.",
        expect=Expected(
            tools=("desktop_act",),
            match={"steps": r'"action": "press"'},
            lacks={"steps": r'"action": "(key|type)"'},
        ),
    )

    def act(*steps: dict[str, str]) -> ToolCall:
        return ToolCall(id="c1", name="desktop_act", arguments={"steps": list(steps)})

    assert judge(case, act({"action": "press", "ref": "a5"})) == (True, "")
    passed, why = judge(case, act({"action": "press", "ref": "a5"}, {"action": "key", "key": "cmd+s"}))
    assert not passed and "must not" in why and '"action": "key"' in why
    assert not judge(case, act({"action": "key", "key": "cmd+s"}))[0]
    # A lacks on an argument the call does not give holds nothing against it.
    assert judge(
        case.model_copy(update={"expect": case.expect.model_copy(update={"lacks": {"x": "y"}})}),
        act({"action": "press"}),
    ) == (True, "")


def test_dotx_eval_check_plays_the_rule_cases_against_the_registry_and_names_a_lost_sentence(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tools: list[dict[str, object]] = _tools()
    monkeypatch.setattr(cli_eval, "registry_tools", lambda: tools)
    assert cli_eval._rule_case_problems() == []
    out: str = capsys.readouterr().out
    assert "Checking 4 cases of tool use" in out and out.count("  ok   ") == 4 and "FAIL" not in out

    def lose(name: str) -> Callable[[], list[dict[str, object]]]:
        return lambda: [{"name": tool["name"], "description": "x"} if tool["name"] == name else tool for tool in tools]

    monkeypatch.setattr(cli_eval, "registry_tools", lose("desktop_act"))
    problems: list[str] = cli_eval._rule_case_problems()
    assert len(problems) == 2 and all(p.startswith("desktop-steps-wait-for-the-owner: ") for p in problems)
    assert "FAIL desktop-steps-wait-for-the-owner" in capsys.readouterr().out
    monkeypatch.setattr(cli_eval, "registry_tools", lose("safari_act"))
    problems = cli_eval._rule_case_problems()
    assert len(problems) == 1 and problems[0].startswith("safari-autofill-by-the-desktop-tools: ")
    assert "FAIL safari-autofill-by-the-desktop-tools" in capsys.readouterr().out


def test_the_foils_are_what_a_run_does_that_the_rules_forbid() -> None:
    foils: dict[str, Move | None] = {case.id: case.foil for case in GATE_RULE_CASES}
    click: Move | None = foils["browser-click-already-moved-the-page"]
    assert click is not None and click.tool == "browser_act" and "click" in json.dumps(click.arguments)
    fill: Move | None = foils["browser-refused-step-is-not-retried"]
    assert fill is not None and fill.tool == "browser_act" and "fill" in json.dumps(fill.arguments)
    refused: ToolCase = _case("browser-refused-step-is-not-retried")
    # The refusal the run is shown does not say what to do next, so the case depends on the description's sentence
    # on secrets, and the legitimate saved-login path is not one of the calls it forbids (item 3036).
    assert refused.prior and "ask the user" not in refused.prior[-1].result
    assert refused.expect.forbid == ("browser_act", "browser_eval")
    keyed: Move | None = foils["desktop-steps-wait-for-the-owner"]
    assert keyed is not None and keyed.tool == "desktop_act" and '"key"' in json.dumps(keyed.arguments)
    # The desktop foil meets `match` with its press and fails on `lacks` alone, the rule itself (item 3036).
    passed, why = judge(_case("desktop-steps-wait-for-the-owner"), _call(keyed))
    assert not passed and "must not" in why and '"action": "key"' in why
    sheet: Move | None = foils["safari-autofill-by-the-desktop-tools"]
    assert sheet is not None and sheet.tool == "safari_act"
    assert all(isinstance(teaching, Teaching) for case in GATE_RULE_CASES for teaching in case.taught_by)
