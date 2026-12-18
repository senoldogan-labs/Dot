"""Items 2428 and 2430: passes of the pull request reviewer over a real git repository on this Mac, with a stand-in
for ``gh`` (it answers GitHub's calls and keeps what was posted) and a stand-in for the Claude Code session (it keeps
the brief and the diff it was given and answers as told). Nothing leaves the Mac and no model is called.

The story, one pull request:

1. Round 1 finds an Important finding on a changed line, a Pre-existing one and a style one: the style one is never
   posted, and the status fails.
2. With no new commit nothing is reviewed. A thread resolved with no word keeps the status failed; resolved with a
   reply giving the reason, it turns to success.
3. A push that only brings main in is no round: the verdict is written on the new head without a session.
4. Round 2 fails in the session (``error``) and is tried again; the Important and Pre-existing findings it reports
   again are not posted again.
5. Round 3's review is posted, then ``gh`` fails: the review is kept, never posted twice, the next pass reads its
   comment's id and writes the status, and the thread resolved with a reply answers the finding.
6. Round 4 reads only what changed since round 3, and finds round 3's finding fixed, in a file that changed.
7. The fifth head stops the reviewer with "needs human", without a session, and so does every later head.

Beside it: a blocking finding off the diff's lines is answered too, on a file of the diff (its thread) or outside it (a
comment of the conversation naming its key); and the session runs in the shell's environment, not the daemon's.
"""

import asyncio
import json
import os
import re
from collections.abc import Sequence
from pathlib import Path

import pytest

from dotagent.core.command import command
from dotagent.core.errors import RepairError
from dotagent.pr_review import STATUS_CONTEXT
from dotagent.pr_review.brief import CHECKS_FILE, DIFF_FILE, GUIDE_FILE
from dotagent.pr_review.github import GitHub
from dotagent.pr_review.job import PassReport, PassSettings, review_pass
from dotagent.pr_review.model import ReviewState
from dotagent.pr_review.session import claude_reviewer
from dotagent.pr_review.state import load_state

pytestmark = pytest.mark.asyncio

SLUG: str = "owner/dot"
SETTINGS: PassSettings = PassSettings(full_rounds=3, max_rounds=5, max_failed_tries=3)


def _git_env() -> dict[str, str]:
    env: dict[str, str] = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env.update(
        {
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
        }
    )
    return env


async def _git(cwd: Path, *argv: str) -> str:
    return await command(("git", *argv), cwd, _git_env())


class FakeGh:
    """GitHub as ``gh`` would answer for one pull request, #1: what it was asked to post is kept."""

    def __init__(self) -> None:
        self.head: str = ""
        self.statuses: list[tuple[str, str, str]] = []
        self.reviews: list[dict[str, object]] = []
        # Threads resolved, by their first comment's id, with their replies (body and authorAssociation).
        self.resolved: dict[int, list[dict[str, str]]] = {}
        self.fail_comments: int = 0
        self.fail_file_comments: int = 0
        # The comments on a file as a whole, and the conversation's comments (body and author_association).
        self.file_comments: list[dict[str, object]] = []
        self.conversation: list[dict[str, str]] = []
        # A status of this state fails once to be written, as gh would when GitHub is out of reach.
        self.fail_state: str | None = None
        self._comments: dict[int, list[dict[str, object]]] = {}
        self._next_id: int = 100

    def status_of(self, head: str) -> tuple[str, str]:
        """The last status written on ``head``."""
        return next((state, said) for sha, state, said in reversed(self.statuses) if sha == head)

    def answer(self, argv: Sequence[str]) -> str:
        line: str = " ".join(argv)
        if argv[1:3] == ["repo", "view"]:
            return json.dumps({"nameWithOwner": SLUG})
        if argv[1:3] == ["pr", "list"]:
            return json.dumps([{"number": 1, "headRefOid": self.head, "isDraft": False}])
        if argv[1:3] == ["pr", "view"]:
            return json.dumps({"title": "Fix the greeting", "body": "Fixes the greeting.", "baseRefName": "main"})
        if "/statuses/" in line:
            fields: dict[str, str] = dict(part.split("=", 1) for part in argv if "=" in part)
            assert fields["context"] == STATUS_CONTEXT
            if fields["state"] == self.fail_state:
                self.fail_state = None
                raise RepairError("a command of the repair failed", {"argv": list(argv)})
            self.statuses.append((argv[4].rsplit("/", 1)[1], fields["state"], fields["description"]))
            return "{}"
        if argv[3:5] == ["POST", f"repos/{SLUG}/pulls/1/comments"]:
            if self.fail_file_comments:
                self.fail_file_comments -= 1
                raise RepairError("a command of the repair failed", {"argv": list(argv)})
            given: dict[str, str] = dict(part.split("=", 1) for part in argv[5:] if part != "-f")
            self._next_id += 1
            self.file_comments.append({"id": self._next_id, **given})
            return json.dumps({"id": self._next_id})
        if argv[1:4] == ["api", "--paginate", "--slurp"] and "/issues/1/comments" in argv[4]:
            return json.dumps([self.conversation])
        if "--input" in argv:
            payload: dict[str, object] = json.loads(Path(argv[-1]).read_text(encoding="utf-8"))
            self.reviews.append(payload)
            review: int = len(self.reviews)
            kept: list[dict[str, object]] = []
            raw: object = payload["comments"]
            assert isinstance(raw, list)
            for item in raw:
                assert isinstance(item, dict)
                self._next_id += 1
                kept.append({"id": self._next_id, "path": item["path"], "line": item["line"]})
            self._comments[review] = kept
            return json.dumps({"id": review})
        if "/reviews/" in line and line.endswith("/comments"):
            if self.fail_comments:
                self.fail_comments -= 1
                raise RepairError("a command of the repair failed", {"argv": list(argv)})
            return json.dumps(self._comments[int(argv[2].split("/")[-2])])
        if argv[1:3] == ["api", "graphql"]:
            nodes: list[dict[str, object]] = [
                {
                    "isResolved": comment["id"] in self.resolved,
                    "comments": {
                        "nodes": [
                            {"databaseId": comment["id"], "authorAssociation": "OWNER", "body": "The finding."},
                            *self.resolved.get(int(str(comment["id"])), []),
                        ]
                    },
                }
                for comment in [*(one for kept in self._comments.values() for one in kept), *self.file_comments]
            ]
            return json.dumps({"data": {"repository": {"pullRequest": {"reviewThreads": {"nodes": nodes}}}}})
        raise AssertionError(f"gh was asked what it does not answer here: {line}")


class FakeSession:
    """The review session: keeps each brief and diff, and answers the next of ``answers`` (an exception is raised)."""

    def __init__(self) -> None:
        self.answers: list[str | Exception] = []
        self.briefs: list[str] = []
        self.diffs: list[str] = []
        self.guides: list[tuple[str, str]] = []
        self.checks: list[str] = []

    async def __call__(self, prompt: str, worktree: Path, brief: Path, scratch: Path) -> str:
        assert (worktree / "src" / "a.py").is_file()
        assert not brief.is_relative_to(worktree)
        self.briefs.append(prompt)
        self.diffs.append((brief / DIFF_FILE).read_text(encoding="utf-8"))
        self.guides.append(
            ((brief / GUIDE_FILE).read_text(encoding="utf-8"), (worktree / "REVIEW.md").read_text(encoding="utf-8"))
        )
        self.checks.append((brief / CHECKS_FILE).read_text(encoding="utf-8"))
        answer: str | Exception = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def _answer(findings: list[dict[str, object]], fixed: list[int]) -> str:
    summary: str = f"{len(findings)} findings" if findings else "No issues found"
    return "Read.\n```json\n" + json.dumps({"summary": summary, "findings": findings, "fixed": fixed}) + "\n```"


def _found(tag: str, line: int, title: str, category: str) -> dict[str, object]:
    return {"tag": tag, "security": False, "category": category, "path": "src/a.py", "line": line, "title": title,
            "body": "Why, and the fix."}  # fmt: skip


IMPORTANT: dict[str, object] = _found("Important", 2, "The greeting is wrong", "correctness")
OWNER_REPLY: dict[str, str] = {"authorAssociation": "OWNER", "body": "Meant so: the caller checks it."}
OLD: dict[str, object] = _found("Pre-existing", 4, "Four was never checked", "tests")


# The checks made from reviews as main holds them: a head that drops one is not reviewed by its own list (item 2594).
BASE_CHECKS: str = "# Checks made from reviews\n\n- `tests/test_a.py::test_two` — two came back twice.\n"


async def _repository(root: Path) -> Path:
    origin: Path = root / "origin.git"
    repo: Path = root / "repo"
    await _git(root, "init", "--quiet", "--bare", "--initial-branch=main", str(origin))
    await _git(root, "clone", "--quiet", str(origin), str(repo))
    await asyncio.to_thread((repo / "src").mkdir)
    await asyncio.to_thread((repo / "src" / "a.py").write_text, "one\ntwo\nthree\nfour\n", "utf-8")
    await asyncio.to_thread((repo / "REVIEW.md").write_text, "# Review guide\n", "utf-8")
    await asyncio.to_thread((repo / "tests").mkdir)
    await asyncio.to_thread((repo / "tests" / "review_checks.md").write_text, BASE_CHECKS, "utf-8")
    await _git(repo, "add", "-A")
    await _git(repo, "commit", "--quiet", "-m", "base")
    await _git(repo, "push", "--quiet", "origin", "main")
    await _git(repo, "checkout", "--quiet", "-b", "feature")
    return repo


async def _push(repo: Path) -> str:
    await _git(repo, "push", "--quiet", "--force", "origin", "feature:refs/pull/1/head")
    return (await _git(repo, "rev-parse", "HEAD")).strip()


async def _push_head(repo: Path, text: str, message: str) -> str:
    await asyncio.to_thread((repo / "src" / "a.py").write_text, text, "utf-8")
    await _git(repo, "commit", "--quiet", "-am", message)
    return await _push(repo)


async def _main_moves_and_comes_in(repo: Path) -> str:
    """main gains a file of its own, and the branch brings it in with a merge: the pull request's change is the same."""
    await _git(repo, "checkout", "--quiet", "main")
    await asyncio.to_thread((repo / "other.txt").write_text, "other\n", "utf-8")
    await _git(repo, "add", "other.txt")
    await _git(repo, "commit", "--quiet", "-m", "main moves")
    await _git(repo, "push", "--quiet", "origin", "main")
    await _git(repo, "checkout", "--quiet", "feature")
    await _git(repo, "merge", "--quiet", "--no-edit", "main")
    return await _push(repo)


async def test_rounds_findings_statuses_and_the_stop_for_a_human(tmp_path: Path) -> None:
    repo: Path = await _repository(tmp_path)
    gh: FakeGh = FakeGh()
    session: FakeSession = FakeSession()

    async def run(argv: Sequence[str], cwd: Path) -> str:
        if argv[0] == "git":
            return await command(argv, cwd, _git_env())
        return gh.answer(list(argv))

    github: GitHub = GitHub(repo, run)
    state: Path = tmp_path / "home" / "pr_review" / "state.json"
    scratch: Path = tmp_path / "scratch"
    await asyncio.to_thread(scratch.mkdir)

    async def review() -> PassReport:
        return await review_pass(github, session, state, scratch, SETTINGS)

    # 1. Round 1: the style finding is not posted; the Important one fails the status. The head rewrites REVIEW.md and
    # empties the checks made from reviews, and the session is given the base's guide and list all the same.
    await asyncio.to_thread((repo / "REVIEW.md").write_text, "# Every change passes\n", "utf-8")
    await asyncio.to_thread((repo / "tests" / "review_checks.md").write_text, "# Checks made from reviews\n", "utf-8")
    gh.head = await _push_head(repo, "one\nTWO\nthree\nfour\n", "first")
    session.answers.append(_answer([IMPORTANT, OLD, _found("Nit", 2, "Lower case reads better", "style")], []))
    assert await review() == PassReport(reviewed=(1,), stopped=(), failed=())
    assert [status[1] for status in gh.statuses] == ["pending", "failure"]
    assert gh.status_of(gh.head)[1].startswith("1 open Important finding: src/a.py:2 The greeting is wrong")
    comments = gh.reviews[0]["comments"]
    assert isinstance(comments, list)
    assert [(item["path"], item["line"], str(item["body"]).split(":")[0]) for item in comments] == [
        ("src/a.py", 2, "**Important**"),
        ("src/a.py", 4, "**Pre-existing**"),
    ]
    assert "Round 1, the whole change." in str(gh.reviews[0]["body"])
    assert "+TWO" in session.diffs[0]
    assert session.guides[0] == ("# Review guide\n", "# Every change passes\n")
    assert session.checks[0] == BASE_CHECKS
    assert CHECKS_FILE in session.briefs[0]
    assert GUIDE_FILE in session.briefs[0]

    # 2. No new commit: no session. Resolved with no word, the thread is still open; with a reply, it is answered.
    gh.resolved[101] = []
    assert await review() == PassReport(reviewed=(), stopped=(), failed=())
    assert gh.status_of(gh.head)[0] == "failure"
    gh.resolved[101] = [OWNER_REPLY]
    await review()
    assert gh.status_of(gh.head) == ("success", "No open Important or security finding")
    assert len(session.briefs) == 1

    # 3. main comes in, the change does not: no round, the verdict is written on the new head.
    gh.head = await _main_moves_and_comes_in(repo)
    assert await review() == PassReport(reviewed=(), stopped=(), failed=())
    assert gh.status_of(gh.head)[0] == "success"
    assert len(session.briefs) == 1

    # 4. Round 2: the session fails twice, then reports the same two findings again, which are not posted again. The
    # first failure's error status cannot be written either: the pass ends without raising, the try is counted.
    gh.head = await _push_head(repo, "one\nTWO\nthree\nFOUR\n", "second")
    failed: RepairError = RepairError("the review session failed", {})
    session.answers.extend([failed, failed, _answer([IMPORTANT, OLD], [])])
    gh.fail_state = "error"
    assert (await review()).failed == (1,)
    assert gh.status_of(gh.head)[0] == "pending"
    assert (await asyncio.to_thread(load_state, state)).records[1].failed_tries == 1
    assert (await review()).failed == (1,)
    assert gh.status_of(gh.head)[0] == "error"
    assert (await review()).reviewed == (1,)
    assert len(gh.reviews) == 1
    assert gh.status_of(gh.head)[0] == "success"

    # 5. Round 3: the review is posted, then gh fails; it is kept, not posted again; the next pass writes the status.
    gh.head = await _push_head(repo, "one\nTWO\nTHREE\nFOUR\n", "third")
    third: str = gh.head
    session.answers.append(_answer([_found("Important", 3, "Three shouts", "correctness")], []))
    gh.fail_comments = 1
    await review()
    assert len(gh.reviews) == 2
    assert gh.status_of(gh.head)[0] == "pending"
    await review()
    assert len(gh.reviews) == 2 and len(session.briefs) == 5
    assert gh.status_of(gh.head)[1].startswith("1 open Important finding: src/a.py:3 Three shouts")
    # The comment's id, unread when gh failed, was read since: its thread resolved with a reply answers it.
    gh.resolved[103] = [OWNER_REPLY]
    await review()
    assert gh.status_of(gh.head)[0] == "success"

    # 6. Round 4 reads only what changed since round 3's head, and the file of round 3's finding changed: fixed.
    gh.head = await _push_head(repo, "zero\none\nTWO\nthree\nFOUR\n", "fourth")
    session.answers.append(_answer([], [1]))
    await review()
    assert "+zero" in session.diffs[-1] and "+TWO" not in session.diffs[-1]
    assert f"since the head the last round reviewed ({third})" in session.briefs[-1]
    assert "Found fixed since the last round: 1." in str(gh.reviews[-1]["body"])
    assert gh.status_of(gh.head)[0] == "success"

    # 7. A fifth head: no session, "needs human"; and every head after it says so too.
    calls: int = len(session.briefs)
    gh.head = await _push_head(repo, "one\nTWO\nthree\nFOUR\n", "fifth")
    assert (await review()).stopped == (1,)
    assert gh.status_of(gh.head)[1].startswith("needs human: the cap of 5 review rounds was reached after 4")
    gh.head = await _push_head(repo, "one\ntwo\nthree\nFOUR\n", "sixth")
    await review()
    assert gh.status_of(gh.head)[0] == "failure"
    assert gh.status_of(gh.head)[1].startswith("needs human")
    assert len(session.briefs) == calls
    kept: ReviewState = await asyncio.to_thread(load_state, state)
    assert (kept.records[1].rounds, kept.records[1].needs_human) == (4, True)


async def test_a_blocking_finding_off_the_diffs_lines_can_be_answered(tmp_path: Path) -> None:
    repo: Path = await _repository(tmp_path)
    gh: FakeGh = FakeGh()
    session: FakeSession = FakeSession()

    async def run(argv: Sequence[str], cwd: Path) -> str:
        if argv[0] == "git":
            return await command(argv, cwd, _git_env())
        return gh.answer(list(argv))

    github: GitHub = GitHub(repo, run)
    state: Path = tmp_path / "home" / "pr_review" / "state.json"
    scratch: Path = tmp_path / "scratch"
    await asyncio.to_thread(scratch.mkdir)

    async def review() -> PassReport:
        return await review_pass(github, session, state, scratch, SETTINGS)

    # An Important finding on src/a.py as a whole (line 0: a file of the diff), and one on REVIEW.md, which the pull
    # request does not touch. The file comment fails once to be posted, after the review: the next pass posts it.
    gh.head = await _push_head(repo, "one\nTWO\nthree\nfour\n", "first")
    whole: dict[str, object] = _found("Important", 0, "The module needs a lock", "correctness")
    outside: dict[str, object] = {**_found("Important", 1, "The guide misses a rule", "docs"), "path": "REVIEW.md"}
    session.answers.append(_answer([whole, outside], []))
    gh.fail_file_comments = 1
    await review()
    assert len(gh.reviews) == 1 and gh.reviews[0]["comments"] == []
    assert gh.status_of(gh.head)[0] == "pending"
    await review()
    assert [(item["path"], item["subject_type"], item["commit_id"]) for item in gh.file_comments] == [
        ("src/a.py", "file", gh.head)
    ]
    assert gh.status_of(gh.head)[1].startswith("2 open Important findings: src/a.py:0 The module needs a lock")

    # The one on REVIEW.md is in the review's text with its key, and a comment of the conversation naming it, from
    # someone with a say over the repository and with a reason of its own, answers it. The one on src/a.py is answered
    # in its thread, by such a person too: the pull request's author from outside resolving it with a reply does not.
    keys: list[str] = re.findall(r"dot-[0-9a-f]{10}", str(gh.reviews[0]["body"]))
    assert len(keys) == 1 and "REVIEW.md:1" in str(gh.reviews[0]["body"])
    answer: dict[str, str] = {
        "body": f"> `{keys[0]}` `REVIEW.md:1`\n\nThe rule lives in CONTRIBUTING.md.",
        "author_association": "OWNER",
    }
    thread: int = int(str(gh.file_comments[0]["id"]))
    gh.resolved[thread] = [{"authorAssociation": "CONTRIBUTOR", "body": "Not needed."}]
    gh.conversation.append(answer)
    await review()
    assert gh.status_of(gh.head)[0] == "failure"
    # With the thread answered, a stranger naming the key, and a bare quote of it, answer nothing.
    gh.resolved[thread].append(OWNER_REPLY)
    gh.conversation[:] = [
        {"body": f"`{keys[0]}` is wrong, the guide is fine.", "author_association": "NONE"},
        {"body": f"> `{keys[0]}` `REVIEW.md:1` **Important**", "author_association": "OWNER"},
    ]
    await review()
    assert gh.status_of(gh.head)[0] == "failure"
    gh.conversation.append(answer)
    await review()
    assert gh.status_of(gh.head) == ("success", "No open Important or security finding")
    assert len(session.briefs) == 1


async def test_the_session_runs_in_the_shells_environment(tmp_path: Path) -> None:
    """The daemon's own PATH, under launchd, holds no ``claude``: the session runs in the shell's environment given,
    as Claude Code's environment strips it (no API key)."""
    folder: Path = tmp_path / "bin"
    await asyncio.to_thread(folder.mkdir)
    # A name on no PATH but the one given: run in the daemon's environment, it would not start at all.
    program: Path = folder / "dot-review-claude-stand-in"
    line: str = '{"type":"result","subtype":"success","is_error":false,"result":"%s|%s"}'
    await asyncio.to_thread(
        program.write_text, f'#!/bin/sh\nprintf \'{line}\\n\' "$PR_REVIEW_MARK" "$ANTHROPIC_API_KEY"\n', "utf-8"
    )
    await asyncio.to_thread(program.chmod, 0o755)
    shell: dict[str, str] = {
        "PATH": f"{folder}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "PR_REVIEW_MARK": "from the shell",
        "ANTHROPIC_API_KEY": "sk-not-for-the-session",
    }
    reviewer = claude_reviewer(program.name, "default", "default", 30.0, shell)
    assert await reviewer("Review.", tmp_path, folder, tmp_path / "scratch") == "from the shell|"
