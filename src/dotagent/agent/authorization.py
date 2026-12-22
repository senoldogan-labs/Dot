"""What the policy said of a step that reached the gate (item 468), kept with the step's result: the verdict, where it
came from (a rule, the preset, the guard, the taint...), the rule when one decided, who answered the question when
there was one (nobody, as the policy let the step through; the owner; the main model; or yolo, which asks nothing),
the preset of the run, and whether the run was tainted when the gate decided (item 474). A step the gate refused or
handed off raised and has its ``policy`` event instead."""

from typing import Literal

from dotagent.core.text import truncate_middle
from dotagent.core.types import FrozenModel
from dotagent.policy.payment_allow import PaymentAllowance
from dotagent.policy.types import Decision, DecisionSource, Preset, Verdict
from dotagent.store.models import CountedStep

# Who answered for a step that went ahead.
type Answerer = Literal["policy", "user", "reviewer", "yolo"]
# The policy's reason, as a step's record keeps it.
_REASON_CHARS: int = 300


class StepDecision(FrozenModel):
    verdict: Verdict
    source: DecisionSource
    reason: str
    rule_id: str | None
    answered_by: Answerer
    preset: Preset
    # Whether the run was tainted when the gate decided the step (item 474); ``None`` in a record written before, which
    # did not keep it.
    tainted: bool | None = None


class StepSuperseded(Exception):
    """A newer instruction superseded the step before it started (item 3632): it is not run, and nothing a yes to
    it would have recorded (its pace, spend, payment allowance or correspondent) is recorded for it."""


class Authorization(FrozenModel):
    """A step let through: the note the owner wrote when approving it (empty when none), and what decided it."""

    note: str
    decision: StepDecision
    # The owner's yes to this one payment click, for the tool to check right before it clicks (item 2965).
    allowance: PaymentAllowance | None = None
    # What the gate counted for the step before it runs: its spend against the site's day and its pace (item 3684).
    # Whoever knows that the step did not happen takes it back (``Store.uncount_step``); else it stays counted.
    counted: CountedStep | None = None


def step_decision(decision: Decision, answered_by: Answerer, preset: Preset, tainted: bool) -> StepDecision:
    return StepDecision(
        verdict=decision.verdict,
        source=decision.source,
        reason=truncate_middle(decision.reason, _REASON_CHARS),
        rule_id=decision.rule_id,
        answered_by=answered_by,
        preset=preset,
        tainted=tainted,
    )
