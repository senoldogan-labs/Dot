#!/bin/sh
# The gate's checks that run on this machine, in the gate's order and with its marks (.github/workflows/gate.yml): the
# `checks` job's steps, then the test files this branch changes. The gate picks the others the change can reach and runs
# them on GitHub (scripts/test_impact.py). `whole` runs every offline test here instead: the unit tests, then on a Mac
# `dotx eval check` and the smoke tests. It stops at the first that fails. Every Dot folder it uses is a throwaway one it
# makes and removes.
#
# Usage: scripts/check.sh [whole]        DOT_CHECK_WORKERS sets pytest's -n (auto by default; 2-4 on a small Mac).
set -eu
cd "$(dirname "$0")/.."

scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
DOT_HOME="$scratch/home"
DOT_LOG_DIR="$scratch/logs"
DOT_CHROME_DIR="$scratch/chrome"
export DOT_HOME DOT_LOG_DIR DOT_CHROME_DIR
mkdir -p "$DOT_HOME" "$DOT_LOG_DIR" "$DOT_CHROME_DIR"
workers="${DOT_CHECK_WORKERS:-auto}"

step() {
    echo "== $*"
    "$@"
}

step uv run python scripts/check_versions.py
step uv run python scripts/check_maturity.py
step uv run python scripts/check_function_size.py
step uv run ruff format --check src tests
step uv run ruff check src tests
step uv run mypy

marks="not live and not browser and not internet and not desktop and not hosted"
if [ "${1:-}" != whole ]; then
    for suite in unit smoke; do
        if [ "$suite" = smoke ] && [ "$(uname)" != "Darwin" ]; then
            continue
        fi
        {
            git diff --name-only --diff-filter=d origin/main -- "tests/$suite/test_*.py"
            git ls-files --others --exclude-standard -- "tests/$suite/test_*.py"
        } | sort -u > "$scratch/$suite.txt"
        if [ -s "$scratch/$suite.txt" ]; then
            step uv run pytest "tests/$suite" --files-from "$scratch/$suite.txt" -q -n "$workers" -m "$marks"
        fi
    done
    echo "the gate runs the other tests the change can reach"
    exit 0
fi

step uv run pytest tests/unit -q -n "$workers" -m "not live and not internet and not hosted"

if [ "$(uname)" != "Darwin" ]; then
    echo "skipped on $(uname): dotx eval check and the offline smoke tests, which need macOS"
    exit 0
fi
step uv run dotx eval check
step uv run pytest tests/smoke -q -n "$workers" -m "$marks"
