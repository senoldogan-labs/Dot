# Dot

Read [CLAUDE.md](CLAUDE.md), [docs/writing-a-change.md](docs/writing-a-change.md) and
[docs/development.md](docs/development.md) first; they hold this repository's rules.
Where your own global instructions differ, this repository wins:

- A commit's subject starts `Item <n>: ` with the number from `uv run python scripts/next_item.py`, not a
  Conventional Commits prefix; each item has `roadmap/<n>.md` and `changes/<n>.md`, checked by
  `uv run python scripts/check_item_records.py --base origin/main --head HEAD`.
- A pull request merges only with `uv run python scripts/merge_pr.py <n> squash`, never `gh pr merge --auto` or a
  plain `gh pr merge`: it alone refuses a red gate and a branch that `main` moved under.
- Install the commit-msg hook in a fresh checkout: `cp .claude/hooks/commit-msg.sh "$(git rev-parse --git-path
  hooks)/commit-msg"`. Push with the pre-push review on; never `--no-verify`, never set `core.hooksPath`.
- Records, docs and code never name another product or AI app (`tests/unit/test_own_words.py`).
