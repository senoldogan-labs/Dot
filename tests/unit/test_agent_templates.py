"""Ready-made agents (item 315): the gallery shows a template per card, and a card becomes an agent in one click, so
what every card needs is checked here where a click cannot reach it: an id handed out once, words that say what the
agent is for and what it needs of the Mac, and, for the Reviewer, the conventions this repository reviews by, because
an agent started from it should not have to be told them again."""

import re
from zoneinfo import ZoneInfo

import pytest

from dotagent.agent.templates import TEAMS, TEMPLATES, find_team, find_template
from dotagent.config import load_default_config
from dotagent.core.errors import NotFoundError
from dotagent.scheduler.timing import plan_cron
from dotagent.server.views import ScheduleCreateRequest


def test_every_template_is_found_under_an_id_of_its_own() -> None:
    ids: list[str] = [template.id for template in TEMPLATES]
    assert len(ids) == len(set(ids))
    for template in TEMPLATES:
        assert find_template(template.id) is template
        assert template.name
        assert template.role
        assert template.instructions
        assert template.needs


def test_a_template_that_is_not_there_is_a_not_found() -> None:
    with pytest.raises(NotFoundError):
        find_template("no-such-template")


def test_every_template_names_the_tools_its_agent_may_use() -> None:
    """Item 425: no template starts an agent with every tool, and every one drafts what it writes to a person."""
    assert all(template.tools for template in TEMPLATES), "a template left to every tool"
    assert all("draft_message" in template.tools for template in TEMPLATES), "every template drafts what it writes"


# The days a template's schedule names in words, as a cron expression's day of the week.
_DAYS: dict[str, str] = {"Weekdays": "1-5", "Every day": "*", "Mondays": "1", "Fridays": "5"}


def test_a_template_that_suggests_a_schedule_carries_the_one_its_card_says() -> None:
    """Item 464: the schedule a template suggests is a cron expression that fires when its card says, which the
    scheduler takes (no gap under its least), and the goal of each run, which a schedule's request holds; both are
    empty exactly when the card suggests none."""
    least_gap: int = load_default_config().scheduler.min_interval_s
    suggesting: list[str] = []
    for template in TEMPLATES:
        assert (template.cron == "") == (template.schedule == "") == (template.task == ""), template.id
        if template.schedule == "":
            continue
        suggesting.append(template.id)
        said: re.Match[str] | None = re.match(
            r"(Weekdays|Every day|Mondays|Fridays) at (\d{1,2}):(\d{2}): ", template.schedule
        )
        assert said is not None, template.schedule
        assert template.cron == f"{int(said.group(3))} {int(said.group(2))} * * {_DAYS[said.group(1)]}", template.id
        plan_cron(template.cron, ZoneInfo("Europe/Istanbul"), least_gap, 1_800_000_000.0)
        ScheduleCreateRequest(
            name=template.name, goal=template.task, cron=template.cron, agent_id="agt_x", enabled=False
        )
        assert template.task.endswith("."), template.id
    assert len(suggesting) == 11, suggesting


def test_every_team_is_made_of_templates_there_are_each_named_once() -> None:
    """Item 504: a team has an id of its own, is found under it, and names two templates of the gallery at least, each
    once, so its card shows each agent and its Use makes each one."""
    ids: list[str] = [team.id for team in TEAMS]
    assert len(set(ids)) == len(ids)
    known: set[str] = {template.id for template in TEMPLATES}
    for team in TEAMS:
        assert len(team.members) >= 2, team.id
        assert len(set(team.members)) == len(team.members), team.id
        assert set(team.members) <= known, team.id
        assert team.purpose != "", team.id
        assert find_team(team.id) == team


def test_a_team_that_is_not_there_is_a_not_found() -> None:
    with pytest.raises(NotFoundError):
        find_team("no-such-team")
