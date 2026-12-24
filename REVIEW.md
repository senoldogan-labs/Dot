# Review guide

Read by the pre-push hook's review (`.claude/hooks/pre-push-review.sh`) and Dot's pull request reviewer (`dot/review`,
[docs/pr-review.md](docs/pr-review.md)). Dot runs with the owner's rights on their Mac: a change is judged by what it
lets a run do as much as by how it reads. What it should serve is in [product](docs/product.md) and
[design](docs/design.md); what Dot defends against, and what it leaves to the owner, is in the
[threat model](docs/threat-model.md).

## What failure looks like here

- A run does something the policy should have stopped: it pays, enters a credential, posts, sends a message, changes a
  system setting or escapes its sandbox without the approval its mode requires.
- A secret reaches a model, the logs, the events, the API or the phone app unmasked.
- The daemon's API answers a request it should refuse: a missing or wrong token, a request from somewhere it shouldn't
  come from.
- A run says "done" when the workspace shows it isn't, or an action is not recorded and can't be undone.
- A page under `docs/` says Dot does something it no longer does.

## Always flag (Important)

- Behavior that contradicts the PR's stated intent; a bug fix that patches a symptom instead of the root cause
- An error swallowed, caught by a catch-all, or hidden behind a fallback
- Data from outside (a file, a service's answer, a web page, a tool's output) used before it is validated into a model
- A test that calls a model or reaches outside this Mac without a `live`, `internet` or `hosted` mark, or that touches
  the real `DOT_HOME`
- A change in what Dot does without the matching change under `docs/`, or with a `Docs: none (<why>)` reason the
  code does not bear out
- A change that makes a line in `CLAUDE.md` or `docs/` stale
- A change that makes a yolo or free run ask the owner something it did not ask before, or that denies in those modes what
  it allowed: the owner's freedom is a contract ([docs/freedom.md](docs/freedom.md)), and such a change is Important

## Checks made from reviews

A finding that comes back gets a check, not another comment: a test or a gate step that fails the next time. Put the
check in the same pull request as the finding, and name it in [tests/review_checks.md](tests/review_checks.md), which
lists the checks made so far; open it when a change touches what one of them guards. A line that leaves the list,
names another test or says its finding in other words needs a `Review-check-change: <path>::<test>: <why>` line in a
commit message
(`scripts/review_checks.py`, in the gate and the pre-push hook); whether the why holds is the review's.

## Test changes

When the change edits tests, the hook gives the review a section listing them (`scripts/weakened_tests.py brief`, item
2100), with what it saw weakened and the commits' `Test-change:` lines. For each file listed, the review says why the
test changed and what its old assertion caught, and whether the new one still catches it, from the code, not the
commit message alone:

- A test weakened (an assertion removed or loosened, a test removed, a skip, xfail, fixme or rerun added, a timeout
  raised) with no reason, or with one the code does not bear out, is **Important**.
- A test changed to agree with the code, when the code is what is wrong ("the test was wrong" with nothing but the
  author's word for it), is **Important**: the fix goes in the code.
- A test's words or numbers changed to match a change another pull request makes to the code, not this one, is
  **Important**: it breaks main when the two merge in either order.

## Evidence and format

- Cite file and line for every finding; read the code instead of guessing from names
- Tag each finding **Important** (introduced by this change, must fix), **Nit** (optional) or **Pre-existing** (was
  already there; don't block on it, but for a security finding, which holds `dot/review` whatever its tag)
- At most 3 nits; skip what `ruff format`, `ruff check` and `mypy` already enforce
- When a bug has siblings, name the bug class and list every instance
- A pull request that carries several items (a commit `Item N: ...` each): name the item of every finding, and check
  each item's entry in `roadmap/` (and `changes/`, when what Dot does changes) against its own commit

## Re-reviews

- Don't repeat findings that were fixed or answered with a reason, nor a Pre-existing finding already reported
- After 3 rounds, stop and ask the author to reconsider the approach (the hook counts the rounds and says so; a push
  that only brings main in is not a round)
- The pull request reviewer (`dot/review`) counts a round for each new head it reviews. Rounds 1 to 3 read the whole
  change. Round 4 reads only what changed since round 3's head. At round 5 it reviews nothing: it sets `dot/review` to
  failure with "needs human", and so on every later head. A push that only brings the base in is not a round
  ([docs/pr-review.md](docs/pr-review.md#the-round-cap))

## Risk tiers

The **change** sets a pull request's tier, not its author: an agent's change and the owner's go through the same tier.
The highest tier among the paths a change touches is the tier of the whole pull request.

- **Low**: docs but for the three pages named below, test-only changes, copy and the item records (`docs/`,
  `roadmap/`, `changes/`, the root's `*.md` but REVIEW.md and the agents' instruction files, a test file alone, the
  words of the UI). It merges once the checks and `dot/review` pass, with no human approval needed. The reviewer takes
  its rules from REVIEW.md as the base branch holds it, and reads every file of the head as data under review.
- **Medium**: all other code. It merges once `dot/review` is clean (no open Important or security finding) and CI is
  green. A security finding holds `dot/review` at failure whatever its tag, a Pre-existing one too: a hole the change
  did not open still waits for an answer.
- **High**: the paths in `.github/CODEOWNERS` (the policy, the vault, the gate and the approvals, the workflows, the
  release and the installer, REVIEW.md, the pull request reviewer, and what steers the agents that work here), and
  everything under "Always needs a human"
  below. It always needs a human: the owner's
  approval as code owner.

A bot's approval, `dot/review`'s success among them, never stands in for a human approval a tier requires. Branch
protection on GitHub is the owner's setting: the `ci` and `dot/review` required checks, a code owner's review
required, stale approvals dismissed on new commits, and every conversation resolved before a merge
([To turn it on](docs/pr-review.md#to-turn-it-on)).

## Security review brief

A change under "Always needs a human" is also read by an independent agent that knows only the branch. Start it at the
first push, beside the review and the gate, and take its findings in the same push as the review's. The brief: the
worktree it may read; what it must not do (edit, commit, push, write outside a `mktemp -d` folder, feed a shell a
destructive line: probes go in files); the change in a paragraph; and what a finding is, an input that gets through with
the verdict it gets and its twin's, while a limit the docs already state is not one. It reports findings or says plainly
that it found none, and what it tried.

## Skip

- `uv.lock`
- `docs/images/`
- `roadmap/`, `CHANGELOG.md`, `changes/` (check only that the entry matches the change)

## Always needs a human

- `src/dotagent/policy/` (the policy, the shell guard, the sandbox, pre-approved spending)
- `src/dotagent/agent/approvals.py`, `src/dotagent/agent/review.py`, `src/dotagent/agent/gate.py`
- `src/dotagent/vault/`
- `src/dotagent/secrets.py`, `src/dotagent/server/guard.py`, `src/dotagent/server/pairing.py`,
  `src/dotagent/server/routes_keys.py`
- `src/dotagent/undo/`
- `scripts/fold_changes.py` (the changelog a release folds)
- `.github/`, but for its issue and pull request templates (what the checks run, the actions they share, with what
  rights, the scanners' and the dependency bot's settings, who must approve what, and the cloud agents' instructions)
- `scripts/merge_pr.py`, `scripts/main_macos_green.py`, `scripts/fast_lane.py`, `scripts/quarantine.py`, `tests/quarantine.toml`,
  `tests/quarantine_plugin.py` (what lets a pull request merge and what a red test may hide behind: an entry of the
  quarantine is checked for its proof only when `scripts/quarantine.py add` writes it, so the list is read by a person)
- `pyproject.toml` dependencies
- `REVIEW.md`, `tests/review_checks.md`, `src/dotagent/pr_review/` (the rules every review applies, the checks made
  from its findings, and the pull request reviewer that writes the dot/review status: a change to any of them could
  otherwise set the standard of its own review)
- `docs/product.md`, `docs/design.md`, `docs/threat-model.md` (what a change is judged by: a line added to them could
  loosen what every later review accepts)
- `CLAUDE.md`, `CONTRIBUTING.md`, `**/CLAUDE.md`, `**/AGENTS.md`, `**/CONTRIBUTING.md`, `.claude/` (what the agents
  that work on this repository, with the owner's rights, take as their instructions, their settings and their hooks, the pre-push review
  among them: a change to them steers every later change; an instruction file counts at any depth, and one that is
  not there yet, such as `CONTRIBUTING.md`, counts when a change adds it)
