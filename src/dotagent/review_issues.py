"""A code review's findings as a GitHub issue (item 2761): a run of ``dotx run --review`` (the pre-push hook's) never
reaches the owner, and one that ends with findings is kept on the repository it reviewed instead.

The review's answer ends with the line ``VERDICT: BLOCK`` or ``VERDICT: PASS`` and counts its findings ("2 Important,
1 Nit"), as ``.claude/hooks/pre-push-review.sh`` asks of it; :func:`review_verdict` reads both by the hook's own rule
(``blocked_with_findings``). A BLOCK that counts an Important finding opens one issue titled ``Review: <subject>``,
labelled :data:`FINDINGS_LABEL`, or comments on the open one of that title; a PASS, and a BLOCK that found nothing (the
review could not read the change), open none. Its text is the verdict, the run and the answer, with every secret Dot
holds masked. The functions here are pure but :func:`file_findings`, the adapter to ``gh``."""

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter, ValidationError

from dotagent.core.command import command_within
from dotagent.core.errors import InvalidValueError, RepairError
from dotagent.core.logs import get_logger
from dotagent.core.retry import RetryPolicy, retry_async
from dotagent.core.text import redact_known
from dotagent.core.types import FrozenModel

log = get_logger(__name__)

# The label of the issues the reviews open, made when the repository has none.
FINDINGS_LABEL: str = "review-findings"
_LABEL_COLOR: str = "B60205"
_LABEL_ABOUT: str = "Findings of Dot's pre-push code reviews"
# The verdict line, and a count of Important findings, as the hook reads them.
_VERDICT_LINE: re.Pattern[str] = re.compile(r"^VERDICT: (PASS|BLOCK)$", re.MULTILINE)
_IMPORTANT: re.Pattern[str] = re.compile(r"(^|[^0-9])[1-9][0-9]* Important", re.MULTILINE)
# GitHub keeps at most 65,536 characters of an issue's or a comment's text.
_MOST_BODY_CHARS: int = 60_000
# How many open issues of the label are read to find one of the same title.
_OPEN_READ: int = 200
# How long one command of ``gh`` may take, and how it is tried again.
_GH_TIMEOUT_S: float = 60.0
_GH_RETRY: RetryPolicy = RetryPolicy(attempts=3, base_delay_s=2.0, max_delay_s=10.0)


class ReviewVerdict(FrozenModel):
    """What a review's answer says: its verdict, and whether it counts an Important finding."""

    verdict: Literal["PASS", "BLOCK"]
    important: bool


class OpenIssue(FrozenModel):
    number: int
    title: str


class FiledIssue(FrozenModel):
    """The issue a review's findings went to, and whether it was opened now or commented on."""

    number: int
    commented: bool


_OPEN_ISSUES: TypeAdapter[list[OpenIssue]] = TypeAdapter(list[OpenIssue])


def review_verdict(answer: str) -> ReviewVerdict | None:
    """The verdict of a review's ``answer``: its last ``VERDICT:`` line, and whether it counts an Important finding;
    ``None`` when it gave none."""
    verdicts: list[str] = _VERDICT_LINE.findall(answer)
    if not verdicts:
        return None
    return ReviewVerdict(
        verdict="BLOCK" if verdicts[-1] == "BLOCK" else "PASS", important=bool(_IMPORTANT.search(answer))
    )


def has_findings(verdict: ReviewVerdict | None) -> bool:
    """Whether a review ended with findings to keep: a BLOCK that counts an Important finding."""
    return verdict is not None and verdict.verdict == "BLOCK" and verdict.important


def issue_title(subject: str) -> str:
    return f"Review: {' '.join(subject.split())}"


def issue_body(answer: str, verdict: ReviewVerdict, run_id: str, known: Sequence[str]) -> str:
    """The text of the issue or comment: the verdict, the run and the answer, every secret of ``known`` and every
    secret by its form masked (:func:`dotagent.core.text.redact_known`), within GitHub's limit."""
    text: str = f"Verdict: {verdict.verdict}\nRun: {run_id}\n\n{answer.strip()}\n"
    masked: str = redact_known(text, known)
    if len(masked) <= _MOST_BODY_CHARS:
        return masked
    return f"{masked[:_MOST_BODY_CHARS]}\n\n[cut: the whole review is in run {run_id}]\n"


def same_title(issues: Sequence[OpenIssue], title: str) -> OpenIssue | None:
    """The first of ``issues`` titled ``title`` exactly."""
    return next((issue for issue in issues if issue.title == title), None)


def _retryable(error: Exception) -> bool:
    return isinstance(error, RepairError)


def _no_hint(error: Exception) -> float | None:
    return None


async def _gh(argv: Sequence[str], repo: Path, env: Mapping[str, str]) -> str:
    """``gh`` with ``argv`` in ``repo``, once; a failure raises :class:`RepairError`."""
    return await command_within(("gh", *argv), repo, env, _GH_TIMEOUT_S)


async def _filed(title: str, body: str, repo: Path, env: Mapping[str, str]) -> FiledIssue:
    """:func:`_filed_once`, tried again whole with a pause on each failure of ``gh``: each try lists the open issues
    again, so an issue a try opened before it failed (a create that timed out after GitHub made it) is commented on,
    not opened twice."""

    async def once() -> FiledIssue:
        return await _filed_once(title, body, repo, env)

    return await retry_async(once, _retryable, _no_hint, _GH_RETRY, "gh review issue")


async def _filed_once(title: str, body: str, repo: Path, env: Mapping[str, str]) -> FiledIssue:
    await _gh(
        ("label", "create", FINDINGS_LABEL, "--color", _LABEL_COLOR, "--description", _LABEL_ABOUT, "--force"),
        repo,
        env,
    )
    raw: str = await _gh(
        (
            "issue", "list", "--state", "open", "--label", FINDINGS_LABEL, "--limit", str(_OPEN_READ),
            "--json", "number,title",
        ),
        repo,
        env,
    )  # fmt: skip
    try:
        issues: list[OpenIssue] = _OPEN_ISSUES.validate_json(raw)
    except ValidationError as error:
        raise InvalidValueError("gh listed the open issues in a shape not expected", {"output": raw[:500]}) from error
    found: OpenIssue | None = same_title(issues, title)
    if found is not None:
        await _gh(("issue", "comment", str(found.number), "--body", body), repo, env)
        return FiledIssue(number=found.number, commented=True)
    created: str = await _gh(
        ("issue", "create", "--title", title, "--body", body, "--label", FINDINGS_LABEL), repo, env
    )
    return FiledIssue(number=_issue_number(created), commented=False)


def _issue_number(created: str) -> int:
    """The number of the issue ``gh issue create`` made, from the address it printed."""
    address: str = created.strip().splitlines()[-1] if created.strip() else ""
    tail: str = address.rsplit("/", 1)[-1]
    if not tail.isdigit():
        raise InvalidValueError("gh issue create printed no issue address", {"output": created[:500]})
    return int(tail)


async def file_findings(title: str, body: str, run_id: str, repo: Path, env: Mapping[str, str]) -> FiledIssue | None:
    """Open the issue ``title`` with ``body`` on the repository of the checkout ``repo``, or comment on the open one of
    that title, through ``gh`` with ``env``. ``gh`` missing or failing is logged with each try and then as an error, and
    ``None`` says nothing was filed: a review's findings never go to the owner instead."""
    try:
        filed: FiledIssue = await _filed(title, body, repo, env)
    except (RepairError, InvalidValueError) as error:
        log.error(
            "review_findings_not_filed",
            run_id=run_id,
            title=title,
            repo=str(repo),
            error=error.message,
            context=error.context,
        )
        return None
    log.info("review_findings_filed", run_id=run_id, number=filed.number, commented=filed.commented)
    return filed
