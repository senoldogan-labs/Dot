#!/bin/sh
# The gate's checks that run on this machine, in the gate's order and with its marks (.github/workflows/gate.yml):
# the `checks` job's steps, then the macOS jobs' `dotx eval check` and offline smoke tests. It stops at the first that
# fails. Every Dot folder it uses is a throwaway one it makes and removes. On Linux the two macOS steps are skipped.
#
# Usage: scripts/check.sh        DOT_CHECK_WORKERS sets pytest's -n (auto by default; 2-4 on a small Mac).
set -eu
cd "$(dirname "$0")/.."

if [ ! -d node_modules ]; then
    echo "node_modules is missing: run \`npm ci\` first (npm run check needs Biome and tsc)" >&2
    exit 1
fi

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
step uv run mypy src
step npm run check
step uv run pytest tests/unit -q -n "$workers" -m "not live and not internet and not hosted"

if [ "$(uname)" != "Darwin" ]; then
    echo "skipped on $(uname): dotx eval check and the offline smoke tests, which need macOS"
    exit 0
fi
step uv run dotx eval check
step uv run pytest tests/smoke -q -n "$workers" \
    -m "not live and not browser and not internet and not desktop and not hosted"
