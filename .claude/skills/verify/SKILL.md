---
name: verify
description: >-
  Prove that a change to Dot works end to end before handing it over, by what changed (daemon or agent code, a phone
  screen, the contract between them, docs, CI or scripts). Use before opening or updating a pull request, or when asked
  whether a change works.
---

# Verify a change to Dot

Proof is the changed thing run for real and its answer read. List what changed
(`git diff --name-only --merge-base origin/main`, `git status` for new files) and follow each section that applies, from
the repository's root. Never use the owner's Dot: start each shell with
`t=$(mktemp -d); export DOT_HOME="$t/home" DOT_LOG_DIR="$t/logs" DOT_CHROME_DIR="$t/chrome"`.

## a. Daemon or agent code (`src/`)
The touched tests first (find them with `rg -l <module> tests/unit tests/smoke`), then lint and types:
```sh
uv run pytest <test files> -q -n 2 -m "not live and not internet and not hosted and not desktop"
uv run ruff format --check src tests && uv run ruff check src tests && uv run mypy
uv run python scripts/check_function_size.py && uv run python .github/check_complexity.py --base origin/main
```
Then the real thing: a throwaway daemon with a scripted model. Run this as one script, with the calls changed to your
route. A throwaway home still finds keys and sign-ins outside itself; the wrapper and the variables turn off the
login Keychain and installed model clients' sign-ins. A provider key exported in your shell is still used.
```sh
set -eu; uv sync -q; t=$(mktemp -d)
port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
DOT_HOME="$t/home" DOT_LOG_DIR="$t/logs" DOT_CHROME_DIR="$t/chrome" DOT_KEYCHAIN="$t/none.keychain" \
  DOT_CLAUDE="$t/none" DOT_OPENCODE="$t/none" \
  .venv/bin/python -c 'import runpy, sys; from dotagent import secrets; from dotagent.llm import antigravity
secrets._from_keychain = lambda name: None; antigravity.glob = lambda pattern: []
sys.argv[0] = "ios/Next/scripts/e2e_daemon.py"; runpy.run_path(sys.argv[0], run_name="__main__")' \
  "$port" >"$t/daemon.log" 2>&1 &
pid=$!; trap 'kill $pid 2>/dev/null || true' EXIT
for _ in $(seq 300); do grep -q READY "$t/daemon.log" && break; kill -0 $pid || break; sleep 1; done
grep -q READY "$t/daemon.log" || { tail -20 "$t/daemon.log"; exit 1; }
base="http://127.0.0.1:$port"; auth="Authorization: Bearer dotnext-e2e-token"
id=$(curl -fsS -H "$auth" -H 'Content-Type: application/json' -d '{"goal":"say hello","mode":"chat"}' \
  "$base/api/runs" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
for _ in $(seq 60); do curl -fsS -H "$auth" "$base/api/runs/$id" >"$t/run.json"
  grep -qE '"status": ?"(done|failed)"' "$t/run.json" && break; sleep 1; done
python3 -m json.tool "$t/run.json"
```
For a phone's route, pair and call with the phone's key, as `ios/Next/scripts/e2e_settings.sh` does. The scripted model
picks tools only by the prefixes in the docstring of `ios/Next/scripts/e2e_daemon.py`. For another tool, write a smoke
test in `tests/smoke/` where a scripted model calls it through the real loop, and read what it returned.

- Proof: the response, run record or file shows the new behaviour. For a fix, the same call showed the fault before.
- Not proof: a green unit test of a mock, an unread 200, a skipped test, a scripted run as word on a real model.

## b. A phone screen (`ios/`)
Follow [run-dot-next](../run-dot-next/SKILL.md). Look in Turkish, in light and in dark. Turkish is these launch
arguments: `"--launch-args=-AppleLanguages" "--launch-args=(tr)" "--launch-args=-AppleLocale" "--launch-args=tr"`.
With no device tools, `DOTNEXT_SCENES=<scene> ios/Next/scripts/shots.sh <DotNext.app> <out> tr <udid>` takes both
looks. For new or changed words, also run `ios/Next/scripts/check_strings.sh "$DD"` after the build.

- Proof: a screenshot you looked at, of the changed state, in both looks.
- Not proof: a build that compiles (yours or CI's), a screenshot nobody opened, the English screen alone.

## c. The contract between daemon and phone
For a route, field or event the phone reads: do (a), the engine's tests and the script of the screen that reads it
(Settings below). The schema test holds the sync shapes alone; after a meant change to them,
`uv run python scripts/thread_sync_schema.py` writes the schema.
```sh
uv run pytest tests/unit/test_thread_sync_schema.py -q
(cd ios/DotEngine && swift test)
lockf /tmp/dotnext-xcode.lock taskpolicy -b ios/Next/scripts/e2e_settings.sh <udid> "$DD"
```
Each `ios/Next/scripts/e2e_*.sh` header says what it walks and takes (the chats one calls a real model).

- Proof: the script exits 0, its test ran, and what it reads on the daemon's side matches.
- Not proof: each side's own tests passing. If no script walks your change, that is "not checked".

## d. Docs or prose only
Read the diff once, rendered if it is a page. Tests read some pages, and the gate runs none for most prose, so
`git add` and run `uv run pytest tests/unit/test_own_words.py tests/unit/test_docs_build.py -q`, and the tests that name
your file (`rg -l <file name> tests`). A prompt or a tool description is code: see (a), and run
`uv run pytest tests/unit/test_tool_budget.py tests/unit/test_prompt_surface.py`.

## e. CI or scripts
Run the script itself on a real input, and on one it must refuse when it is a guard. For example:
```sh
git diff --name-only --merge-base origin/main | uv run python scripts/ui_ci.py report
printf 'src/dotagent/runtime.py\n' | uv run python scripts/prose_ci.py  # false
uv run python scripts/check_item_records.py --base origin/main --head HEAD
uv run python scripts/weakened_tests.py check --base origin/main --head HEAD
uvx zizmor@1.31.1 --min-severity low .                                  # when .github/ changed
```
The records and test-change checks read commits, so commit first. A workflow cannot run here: after the push, read its
run (`gh run view <id> --log`) and find the changed step. The gate's `guards` job runs main's copy of its scripts, so
its green says nothing about your version of one.

## On Linux in the cloud (no Mac, Xcode or simulator)
You can prove ruff, mypy, unit tests, the scripts of (e), and the real server, store and run loop through the Linux
smoke tests. Pass folders with a file list, so that macOS-only tests stay out (unit tests too, without
`--linux-smoke`):
```sh
t=$(mktemp -d); printf 'tests/smoke/<file>.py\n' >"$t/files.txt"
uv run pytest tests/smoke --linux-smoke -q --files-from "$t/files.txt" \
  -m "not live and not browser and not internet and not desktop and not hosted"
```
The daemon of (a) does not start there (it needs macOS). Put these in the pull request as **not checked**: screens,
`swift test`, the e2e scripts, the String Catalog check, desktop tools, the sandbox and macOS-only tests. CI runs no
iPhone UI test before a merge.

## What to report
**Run** (each command and call, with its result), **seen** (what the answer, file or screen showed; for a screen its
scene, language and look) and **not checked** (what this file asks for that you did not run, and why).
