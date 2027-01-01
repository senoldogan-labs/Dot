# Development

```bash
uv sync
uv run playwright install chromium chromium-headless-shell webkit   # the browser tests' Chromium, `dotx doctor`, Safari's engine
scripts/check.sh                   # the gate's checks that run here, and the tests the branch changes; `whole` runs every offline one
```

How a change gets good, before it lands: [Writing a change](writing-a-change.md).

A guard that fails says what to do; its message is the rule. What no check holds:
- A batch of items is one pull request, opened from the items' records: `gh pr create --title "$(uv run python
  scripts/pr_body.py N M --title)" --body "$(uv run python scripts/pr_body.py N M)"`.
- Merge only with `uv run python scripts/merge_pr.py <n> squash` (`rebase` for several items): it alone refuses a red
  gate, a red or going Mac run of the pull request, and a branch `main` moved under.
- After a merge, look at main's run of the gate before the next one, and never cancel it. A red one holds every merge; a
  pull request that mends it says so with a `Fixes-main-red: <run id>` line, and a small one with a `Local-checks:` line
  too skips the full checks (`scripts/fast_lane.py` says when).

### What runs when

| | a pull request | a push to `main` | the night, or by hand |
| --- | --- | --- | --- |
| `gate.yml` (Linux) | format, lint, types, item records; the unit and offline smoke tests the change can reach; zizmor when `.github/` changes; `swift test` of a Swift package it changes, on a Mac | the same checks; the tests reached by what changed since `main` was last green | every test that runs on Linux, and the map the others select by |
| `smoke-macos.yml` | of the same selection, the tests only macOS runs | nothing | every offline smoke test, the unit tests that need macOS, `dotx eval check` |
| `ios.yml` | the app compiles | the app and the engine, unless the pull request passed them over the same files (item 4173) or only comments changed since `main` last passed here | every screen test in eight parts, and Settings end to end |
| `browser.yml` | nothing (item 3190) | nothing | every browser test |

- **The selection** (`scripts/test_impact.py`, item 2740): a test file runs when its tests ran code of, or read, a changed
  file in the night's whole run; one with a test only macOS runs is picked by what it imports (item 3076). A file of
  which only comments or the layout changed runs only the tests that read its text (item 4489). Everything runs when
  there is no map, when it is older than three days, or when the change touches what every test sees (a conftest, the
  lock, `pyproject.toml`, the gate). Main's copy of the scripts decides for a pull request. A draft and a fork's pull
  request start no Mac.
- **A night runs only when something it may read changed** since it last passed (`.github/actions/moved`, item 4489); when
  the workflow's last run on `main` is red, and on Sundays, whatever changed. By hand it always runs: `gh workflow run
  <workflow> --ref <branch>`, for `ios.yml` also one part with `-f part=<part>`.
- **A red night** opens the fix item "<workflow> is red on main"; the gate's opens "main is red on macOS" and holds the
  merges. [Red nights](red-nights.md) says who mends it. A job that got no machine says nothing, and nothing starts it
  again (`gh run rerun <run> --failed`). A test that fails and then passes at the same commit is mended that day, or
  deleted; `tests/quarantine.toml` (`scripts/quarantine.py add`) holds one that guards money, a secret, an approval or a
  lost message while its mending is under way, and it leaves after 20 passes in a row.
- **The merge script** waits for the gate (`ci`) and for the pull request's own runs of `ios.yml` and `smoke-macos.yml`, each
  with the jobs its files select (items 3039 and 3089).
- **Ten merges** send `ios.yml` a repository dispatch (`ios-ten-merges`, by a queue service outside this repository): `chat1`
  and `settings` run on `main` as it is then. It stands for no night.
- **Macs.** A pull request's jobs ask for an Intel Mac of GitHub's, as its Apple silicon ones run out (items 3936 and
  3939); what runs the app, and every night, needs Apple silicon. `intel-cache.yml` keeps the locked environment of the
  Intel ones. While the repository variable `DOT_MACS` is `true`, the jobs that say so ask for Dot's own Macs (item 3865;
  one job per boot, as a user that holds no credentials, never for a fork); turn it off before they go away
  (`gh variable set DOT_MACS --body false`), as a queued job keeps the label it asked for. `IOS_SPLIT_WALKS=true` gives
  the two longest parts of the phone's night slots of their own.

### The deploy, the ratchets and the tests

- The owner's Dot is updated only from a green gate and a green night: `uv run python scripts/main_macos_green.py
  check` exits 0 when the gate's run of main's newest commit passed and the newest completed scheduled or manual run on
  main of each of `gate.yml`, `browser.yml`, `ios.yml` and `smoke-macos.yml` ended in success (a cancelled run is
  skipped, one still going is not waited for, and a workflow with no such run yet is not green). A red night is named
  with its run's page and exits 1, whatever its commit: fix it and run it again by hand. Before
  `ios/Next/scripts/install_phone.sh` or `ios/Next/scripts/testflight.sh` the same check says whether the iPhone app's night passed.
  A single commit is tried on what the owner does on the phone every day with `gh workflow run ios.yml --ref <branch> -f
  part=owner` (item 4383): thirteen screen tests, some minutes, before a build goes on their phone.
- The pull request guard uses Ruff C901 to keep functions under `src/` at a complexity of 10 or less. Functions
  already over 10 can only get simpler; renaming or moving one does not carry its allowance. Run
  `uv run python .github/check_complexity.py --base origin/main` locally. When simplifying or deleting a listed
  function, lower its score or remove its entry from `scripts/complexity_baseline.tsv`. To see the current scores,
  add `--snapshot`; the guard refuses new entries and higher scores even if the snapshot contains them.
- `scripts/check_function_size.py` (run by `scripts/check.sh` and the gate) holds every Python function under `src/` at
  150 lines and 100 statements; a function already over
  is on `scripts/function_size_baseline.json` and can only shrink. When one is under every limit, delete its entry, or
  write the baseline again with `--write-baseline` (item 3081).
- Both ratchets also run on main's push: `checks` runs the function size check and, on a push, the complexity check
  against the tree's own baseline. So `scripts/merge_pr.py` does not send a pull request back to main when main has
  since edited only `scripts/complexity_baseline.tsv` or `scripts/function_size_baseline.json` (item 3254): two edits
  at the same place conflict and the merge refuses, and a bad combination of two clean ones shows on main at once.
- `scripts/merge_pr.py` sends a pull request back to run its checks on a newer main only when main has since edited one of
  its files within ten lines of its own edits (item 3812); edits farther apart merge at once, as edits in two files do,
  and main's own runs are the net. The prompt surface's fixtures, `tests/fixtures/tool_budget.json` and `docs/limits.md`
  hold totals, so any edit of them by both counts.
- New Turkish strings for the phone go in a per-feature JSON fragment under
  `ios/Next/scripts/translations_tr/` (its README has the shape), not into `ios/Next/scripts/translations_tr.py`: that file
  merges the fragments into its table in sorted order on import, a conflicting duplicate fails naming both
  files, and the strings already in the table stay there (item 3462). `ios/Next/scripts/apply_translations.py` and
  `ios/Next/scripts/check_strings.sh` read the merged table as before.
- Tests prefer real calls to mocks; unit tests cover pure functions. A scripted or fixture pass proves the harness, not
  a model: only `live` runs and the model evaluations of [Measuring the agent](operations.md#measuring-the-agent) do.
- A browser test makes what it needs, as the browser suite runs on several workers and a file runs alone on one; one that saves a note sets
  `[memory] embed_enabled = false`, as no Ollama server runs there. One that waits on an async function of the page
  polls it with `page.evaluate`: `wait_for_function` takes the promise it returns for true at once (item 359).

## Browser tests

None runs before a merge (item 3190, the owner's decision of 2026-12-17). GitHub runs the whole suite at night, and for
a branch with `gh workflow run browser.yml --ref <branch>`. Here run the files a change touches, with the three folders
of a test run at throwaway ones: `uv run pytest tests/smoke/<file> -n 2 --dist loadfile`. When they error at setup,
Playwright's browsers are missing or older than `uv.lock` names: `uv run playwright install chromium
chromium-headless-shell webkit`.

`tests/smoke/test_evals_runner.py` plays `dotx eval check` as one test for each task of the catalog, one for the
catalog's and the rule cases', and one for the command's own assembly; those keep the `browser` mark, so `-m "not
browser"` starts no Chrome.

## Repeatable browser timing without a model

Run the ten-step browser timing fixture against its own scratch browser and loopback pages:

```bash
export DOT_HOME="$(mktemp -d)" DOT_LOG_DIR="$(mktemp -d)" DOT_CHROME_DIR="$(mktemp -d)"
DOT_SPEED_TASK_RUNS=30 uv run pytest -qs tests/smoke/test_chrome_speed.py::test_a_task_of_ten_steps_through_the_loop
```

The `SPEED task_latency` row reports the sample count, median, and nearest-rank 95th percentile for the daemon's
receipt of the first queued event and first successful browser result, and task completion. These start at submission to the run manager,
not at a UI paint. The first sample includes attaching to the already-running scratch browser; compare runs on the same
host and browser version. No model service, personal profile, or desktop interaction is used. A failed browser step or a result from the wrong page fails the fixture rather than contributing a fast-looking failed
run to the report.

## Timing real browser and Mac work

Item 3031's harness measures which step slows real browser and local Mac work. It is a fixed set of 30 tasks, each judged
by the end state it leaves and never by the run saying it is done: 20 browser tasks on local pages (what the page's
server received) and 10 local Mac tasks (a preferences file read back through `defaults export`, and a fixture window's
log). Each task is new work, the same work again, or the same goal on a page or window whose labels and layout changed.
A sample gets throwaway `DOT_HOME`, `DOT_LOG_DIR` and `DOT_CHROME_DIR` folders and a Chrome profile of its own, runs under
the owner's settings (yolo approvals), and leaves two times (to the first useful result, to the verified finish), the
wall time split into model wait, tool time and approval wait, and counts of turns, tokens, wrong targets, duplicate
actions and interventions. A run that fails stays in the results.

Every run below starts from the same three throwaway folders and writes to a results file, which the last command turns
into the table. A model-backed run is `live`, so it finds a model the way a `live` test does; the documented model is
your own Claude plan, `claude_code:<model>` (`claude_code:sonnet` here, any model `dotx models` lists for the plan
works), which needs no API key: it runs the `claude` program you installed and signed in to, and counts against your
plan's window. A provider with a key (`anthropic:<model>`, `openai:<model>`, ...) works too, with its key in the
environment, the home's `.env` or your Keychain. Without a `live` test in the run (the offline command) your keys and
Keychain are out of reach, as in every offline test.

```bash
export DOT_HOME="$(mktemp -d)" DOT_LOG_DIR="$(mktemp -d)" DOT_CHROME_DIR="$(mktemp -d)"

# Offline, any machine: each browser task's reference plan, read page by page by a stand-in for the model. It proves the
# harness and every task's read-back, and measures what Dot spends around the model; it says nothing of a model.
DOT_PERF_OUT=/tmp/perf.jsonl DOT_PERF_RUNS=5 uv run pytest -qs --linux-smoke tests/smoke/test_perf_harness.py

# Mac defaults tasks, m01 to m05 (a preferences file in the run's workspace; nothing of your Mac's is touched). macOS.
DOT_DESKTOP_TESTS=1 DOT_PERF_MODEL=claude_code:sonnet DOT_PERF_RUNS=5 DOT_PERF_OUT=/tmp/perf-mac-defaults.jsonl \
  uv run pytest -qs tests/smoke/test_perf_harness.py::test_the_mac_defaults_tasks

# Mac window tasks, m06 to m10 (the fixture window: the model moves the real pointer and keyboard). macOS, and read
# "A window run on your Mac" below first.
DOT_DESKTOP_TESTS=1 DOT_PERF_MODEL=claude_code:sonnet DOT_PERF_RUNS=5 DOT_PERF_OUT=/tmp/perf-mac-window.jsonl \
  uv run pytest -qs tests/smoke/test_perf_harness.py::test_the_mac_window_tasks

# A model-backed browser run, b01 to b20 (a scratch Chrome of its own on local pages).
DOT_PERF_MODEL=claude_code:sonnet DOT_PERF_RUNS=5 DOT_PERF_OUT=/tmp/perf-live.jsonl \
  uv run pytest -qs tests/smoke/test_perf_harness.py::test_the_browser_tasks_by_a_model

uv run python -m dotagent.evals.perf /tmp/perf-live.jsonl      # the table of one results file
```

The Mac defaults command without `DOT_PERF_MODEL` plays the stand-in instead (no model, no `live`), and the window
command needs one. `--linux-smoke` is for Linux only (it stands in for what macOS gives). `DOT_PERF_TASKS` picks tasks by
id, `DOT_PERF_PRICE` (`input,output,cached` dollars per million tokens) turns tokens into cost, `DOT_PERF_LIMIT_S` cuts a
run, and `DOT_PERF_CLAUDE` names a `claude` program other than the one on your path. A 95th percentile is shown only for
20 or more runs. The harness's unit checks (`tests/unit/test_perf_harness.py`, `tests/unit/test_perf_contain.py`) run in
the gate: the task sets, each browser task's read-back against a real local server (right, wrong, missing and doubled
end states), the counts and the table from events, the check below and the settings a sample runs under (no Mac kept
awake). The browser and Mac runs are `browser` and `desktop` tests (the model-backed ones also `live`), so they run when
asked and at night, not in the gate. The fixture window (`tests/fixtures/dot_perf_app.py`) is built from the one the
desktop tests drive and has been run only where AppKit is: a first window run on a Mac is its first run.

### A window run on your Mac

The window tasks (m06 to m10) run under your settings: yolo approvals, free mode, and the shell and desktop tools, in your
own home, with the real pointer and keyboard. "Work only in that application" is the goal's text, and a model may not
follow it, so before you run them:

- Close the windows that show anything sensitive (mail, messages, a password manager, a bank, documents) and quit the
  applications that hold it. A model that opens the list of applications or looks at the whole screen is shown what is
  open, and the harness does not stop that.
- Keep your hands off the Mac while a window run goes. Pointer, key and activation steps take the real input, and
  without CuaDriver they are not sent until nobody but Dot has touched the keyboard, mouse or trackpad for
  `[desktop] away_after_s` (10 seconds), and a batch waits for that at most `away_wait_s` (2 minutes): start the run and
  let go of the Mac, or the steps wait and the sample fails or is slow. That wait is in the sample's wall time
  (its run's `desktop_waiting_away` and `desktop_away` events hold its seconds), so a table of such runs is a table of
  your waiting. [CuaDriver](browser-and-computer-use.md) is recommended (`dotx doctor` says whether it is there and the
  one command that installs it): with it a step goes to the fixture window itself, whether or not it is in front, with
  no wait for you; a step the driver cannot send still waits.
- Every run is read afterwards (`dotagent.evals.perf.contain`) and a sample fails, with the reason in its `failure`, if
  its events show a desktop tool named or resolved to an application other than the fixture window, the clipboard, a
  file read or written outside the run's workspace and the temporary folders, a shell command other than a plain `ps`,
  `pgrep`, `sleep` or `date`, or any web, browser, message, schedule, helper or MCP call. The check reads what the run's
  events hold: it does not see a file written by something a command started or by macOS itself, and it does not tell
  apart the tools that name no application (the list of open applications, a screenshot of the whole screen).

Releasing, and the commands that measure the agent: [Releasing and measuring the agent](operations.md).
