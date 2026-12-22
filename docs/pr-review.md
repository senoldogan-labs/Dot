# The local pull request reviewer

Dot reviews the open pull requests of a GitHub repository on its own, with Claude Code on your Claude plan and no API
key (items 2428 and 2430). It is off by default. The review follows the repository's own
[REVIEW.md](https://github.com/senoldogann/Dot/blob/main/REVIEW.md), including its risk tiers and its cap on review
rounds.

## To turn it on

It is off until you turn it on, on this Mac and then on GitHub, in this order.

1. In `config.toml`, then restart Dot when it is idle (`dotx service restart --when-idle`):

   ```toml
   [pr_review]
   enabled = true
   repo = "~/Desktop/Dot"   # the git checkout of the repository; `gh` signed in, with its `origin` on GitHub
   interval_minutes = 10    # how often a pass looks at the open pull requests
   ```

   The session needs a Claude Code with `--restricted` (2.1.332, on the owner's Mac on 2026-12-02, has it): an older one
   refuses the flag, and every round ends in `error` with the reason. The other keys: `claude` is the Claude Code
   command; `model` and `effort` are Claude Code's names (`default` is Claude Code's own choice); `session_minutes` (20)
   bounds one session; `full_rounds` (3) and `max_rounds` (5) set the round cap; and `max_failed_tries` (3) says how
   often a head whose round failed is tried again. `enabled = false` turns it off at the next pass. The daemon runs it,
   so it runs while the daemon and the Mac are awake. It does not run while the emergency stop is engaged, and engaging
   the stop cancels a pass that is under way.

2. Wait until a pass has written `dot/review` on the open pull requests (the daemon's log shows `pr_review_round`). A
   required check that nothing writes holds every merge.
3. On GitHub, in the branch protection of `main` (Settings › Branches; the repository's ruleset `main` holds the rest,
   so change one place, not both):
   - **Required status checks:** keep `ci` (the gate's summary job) and add `dot/review`, with its source left at
     "any source": Dot writes it as a commit status with your `gh` sign-in, not as a GitHub App.
   - **Require review from Code Owners** (`.github/CODEOWNERS`), for the high tier.
   - **Dismiss stale pull request approvals when new commits are pushed**.
   - **Require conversation resolution before merging**, so that a blocking finding's thread is answered first.
4. The `gh` sign-in on this Mac must be able to write statuses and reviews: a classic token with `repo` (what
   `gh auth login` gives), or a fine-grained token on this repository with Commit statuses, Pull requests (read and
   write), Contents and Metadata (read).

A code owner's review must come from someone other than the pull request's author, and GitHub never lets an author
approve their own pull request. While every pull request is opened from the owner's own account, a high-tier one can
then merge only by the owner's bypass: turn **Do not allow bypassing the above settings** off, and
merge it yourself from the pull request's page. `scripts/merge_pr.py` never bypasses. To approve instead of bypass, have
the agents open their pull requests from a second account.

To turn it off: `enabled = false` (the next pass does nothing) and remove `dot/review` from the required checks, or
every merge waits for it.

## What a pass does

Every `interval_minutes` the daemon's scheduler starts one pass, and never starts a second one while a pass is under
way. A pass reads `gh pr list --state open --json number,headRefOid,isDraft`. It reads the first 100 open pull requests,
the first 100 review threads of each, and every comment of a conversation it needs; a full page is logged (`pr_review_list_full`, `pr_review_threads_full`), as
what lies past it is not read. For each pull request it does one of the following:

- **Skips it** when it is a draft, or when its head is the one already reviewed. If the head was already reviewed,
  the pass writes its status when a pass that was cut short left it unwritten. If the status is `failure`, the pass
  also reads the answers. Only the owner or a member or collaborator of the repository (GitHub's
  `author_association`) answers a blocking finding: a pull request's author from outside the repository can resolve
  its threads, and that answers nothing.
  - A blocking finding with a thread (on a line, or on a file as a whole) counts as answered only when its thread is
    resolved **and** holds such a person's reply under the finding, which is where the reason goes. A thread resolved
    with no such reply stays open.
  - A blocking finding in the review's text has no thread. It counts as answered when such a person's comment in the
    pull request's conversation names its key (`dot-` and ten letters and digits, beside it in the review; a quote
    reply of its line carries it) and says why in words of its own.

  Once every blocking finding is answered or fixed, the status turns to `success` without a new round.
- **Carries the last verdict over** when the new head's whole diff against its base is the one the last round read.
  This is a push that only brings the base in. It is no round: the last verdict is written on the new head.
- **Reviews its new head.** The pass does the following:
  1. Writes the `dot/review` commit status `pending`.
  2. Fetches `pull/<n>/head` into a clean, detached worktree of its own in the system's temporary folder
     (`dot-pr-review/`). Symbolic links are checked out as plain files. The worktree is removed when the round ends.
  3. Puts the pull request's description and diff in a brief folder beside the worktree, not inside it, with the
     review guide: `REVIEW.md` as the tip of the base branch holds it, and the checks made from reviews,
     `tests/review_checks.md` as the base holds it too (a line saying the list is still REVIEW.md's own section when
     the base has no such file). The head's own copies set no rule, so a pull request cannot rewrite the standard of
     its own review.
  4. Hands the round to a new Claude Code session, which knows nothing of the author's sessions.

  The session reads that guide first. It reviews the diff against the whole repository: does the change do what it says,
  does it fit the system, does it break something elsewhere, and does a bug fix reach the root cause. It also looks for
  security problems. It tags each finding Important, Nit or Pre-existing, and ends with a JSON answer.

  Dot, not the session, then does the rest:
  1. Posts the findings as one review (an `event` of COMMENT), each finding as an inline comment on its line. GitHub
     takes an inline comment only on a line of the diff's hunks, so a finding elsewhere goes another way:
     - on a file of the diff (line 0, the file as a whole, or a line outside the hunks): a comment on the file as a
       whole (`subject_type: file`), posted right after the review, as a review takes no such comment. It opens a
       thread like an inline comment.
     - on a file the pull request does not touch, such as a caller elsewhere: GitHub takes no comment there, so it goes
       in the review's text, with its file, its line and the key that answers it (see above).

     The review is kept in the state at once, before anything else can fail, so a retry never posts it twice. If a
     pass is cut off before it reads the comments' ids or posts the comments on files, the next pass does it.
  2. Marks fixed the earlier findings the session found fixed, but only those whose file changed since the head they
     were found on.
  3. Writes the status:
     - `failure` while an Important finding or a security finding is open, that is, while no later round found it fixed
       and it is not answered (a security finding blocks whatever its tag, a Pre-existing one too);
     - `success` otherwise.

  A round that finds nothing new and fixes nothing posts no review. The status says it all.

The reviewer never posts:

- a finding of the `style` category that does not block, because the linters do that (an Important or security finding
  is posted whatever its category says);
- a finding still open from an earlier round;
- a Pre-existing finding it already posted on that pull request.

A status belongs to a commit, and GitHub shows it on every pull request with that head. So `success` is never written
on a head that another open pull request holds at `failure` through its own findings. A pull request held so is
weighed again at each pass, and turns to `success` once the other one does. A closed pull request holds nothing.

A round fails when the session fails, when the plan's window refuses it, when `gh` or `git` fails, or when the answer
does not read. A failed round writes the status `error` with the reason. The same head is tried again at the next
pass, up to `max_failed_tries` times. After that it waits for a new commit. A daemon restart in the middle of a pass cuts its round off. The head stays unreviewed and is reviewed at the next
pass.

## The round cap

A round is one new head reviewed. A pass that finds the head already reviewed is not a round, and neither is a failed
try. The rounds go:

- Rounds 1 to `full_rounds` (3) read the whole diff against the base.
- Each later round reads only what changed since the head the last round reviewed. If that head was force-pushed away,
  the round reads the whole diff again. That diff is plain, from the one head to the other: when the author merged the
  base in between, it also holds what the base brought, which the session reads as part of the change, and a file the
  merge brought in counts as changed when a finding on it is claimed fixed.
- Round `max_rounds` (5) reviews nothing. The status turns to `failure`, "needs human: ...". Each later head gets the
  same "needs human" failure, without a review.
- A push that only brings the base in is not a round (see above).

To review it again, delete its entry from the state file. This is REVIEW.md's "Re-reviews" rule.

## What it can and cannot do

The session runs with only `Read`, `Grep` and `Glob`. It has no shell, no network and no MCP server. Three things
confine its reads to the worktree and the brief folder:

- Claude Code's `--restricted` mode keeps the file tools to the working directories;
- the allow rules name those two folders alone, and `dontAsk` refuses everything else;
- the home folder is denied outright.

Both folders are outside the home folder and `DOT_HOME`. This matters because what the session reads can end up in a
finding Dot posts in public. A real session was tried on 2026-12-02 with exactly this command: it read the worktree
and the brief, and was refused a file outside them, a symbolic link pointing outside, `~/.zshrc`, and a `Glob`
outside. The session also reads none of the worktree's own Claude Code settings, hooks or MCP files
(`--setting-sources ""`, `--strict-mcp-config`), because the worktree holds what the pull request's author wrote. It runs in the environment of Dot's Claude Code runs
(`claude_code.env.claude_env`), made from your login shell's without its secrets, so `claude` is found as your shell
finds it (under launchd the daemon's own `PATH` is minimal). It holds no API key, so your plan is billed, and nothing
`[shell] pass_env` names, which only `gh` and `git` get; the address of a proxy stays, with its password (item 3840).
Every write
to GitHub is Dot's own call of `gh`, made with your sign-in from the daemon's environment: the review, its comments and
the status. So an instruction planted in a pull request cannot make a write of its own. It can still try to bend what the
session says: to leave a finding out, or to claim one fixed. The code bounds that: a claim that a finding is fixed
counts only when its file changed, and a blocking finding labelled `style` is still posted. A pull request's words still reach
Anthropic as the session's input ([Safety](safety.md)).

## What it keeps, and where to look

- **State:** `DOT_HOME/pr_review/state.json` (by default `~/Library/Application Support/Dot/pr_review/state.json`). For
  each pull request it keeps the last head reviewed, the rounds and their heads, the findings posted (with their
  comment ids and whether they were fixed), the failed tries and whether the reviewer stopped for a human. A state file
  that does not read stops the pass. It is never taken for an empty one, which would review every pull request again.
- **Logs:** the daemon's log (`~/Library/Logs/Dot/`). Its events:
  - `pr_review_pass_done`, with the pull requests reviewed, stopped and failed;
  - `pr_review_round`, with the number, round, scope, findings found, findings posted, findings fixed and the status;
  - `pr_review_status`, each time the status of a head reviewed earlier is written;
  - `pr_review_same_change`, for a push that only brought the base in;
  - `pr_review_needs_human`;
  - `pr_review_round_failed` and `pr_review_pass_failed`, each with the reason;
  - `pr_review_status_failed`, when a status could not be written; the pass goes on to the next pull request;
  - `pr_review_list_full` and `pr_review_threads_full`, when a page of 100 was full;
  - `pr_review_stopped_by_emergency_stop`;
  - `repair_claude_session`, for each session's tokens and cost.
- **GitHub:** the `dot/review` status of each head, and the reviews and inline comments signed `dot/review`.
