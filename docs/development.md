# Development

```bash
uv sync
npm ci
uv run playwright install chromium chromium-headless-shell webkit   # the browser tests' Chromium, `dotx doctor`, Safari's engine
scripts/check.sh                   # the gate's checks that run on this machine
```

The web app runs directly from its source modules in a clean checkout. For the packaged interface, run
`npm run build:web` and restart the daemon. The entry and its versioned pieces are kept at startup along with the
other pages. To read and debug the original modules when the bundle is present, start with `DOT_WEB_SOURCE=1`.
Use that setting for existing browser tests that import an original module by name after a local build.
The browser smoke compares cold source and bundled openings on localhost; run it with
`uv run pytest -s tests/smoke/test_web_bundle.py` after installing the browser tools above.

A guard that fails says what to do; its message is the rule. What no check holds:
- A batch of items is one pull request, opened from the items' records: `gh pr create --title "$(uv run python
  scripts/pr_body.py N M --title)" --body "$(uv run python scripts/pr_body.py N M)"`.
- Merge only with `uv run python scripts/merge_pr.py <n> rebase` (`squash` for one item): it alone refuses a red gate.
  It waits for the gate (`ci`) and for the iPhone and macOS smoke runs on GitHub that the pull request's files select
  (the owner's decision of 2026-12-09, item 3039, which replaced the night-only rule of 2026-12-06, item 2723). No
  browser test runs before a merge (item 3190, the owner's decision of 2026-12-17: the phone is Dot's only surface, and
  the Mac's run took 27 minutes for a one-file change); the whole browser suite runs every night on GitHub
  (`browser.yml`) and on the Mac by hand ("Browser tests on the Mac" below), and a red night opens its fix item.
  `ios.yml` and `smoke-macos.yml` start for every pull request, a Linux `select` job asks
  `scripts/ui_ci.py` (main's copy) which of their parts the changed files can affect, and only those run on macOS: for the
  iPhone, the `DotNextCI` compile check (`build`, skipping `DotEngineTests` and `DotLookTests`, which the gate's
  `engine` job tests) for any native change (item 3485, the owner's decision of 2026-12-19 for a ten-minute merge
  target; `build` skips uploading `products.tgz` on pull requests). The external queue service counts merged PRs
  and sends a repository dispatch with `event_type=ios-ten-merges` and a unique `client_payload.batch` for
  each ten. This repository provides the receiver. A checkout without that service has no automatic batches. It tests the current main with `chat1`, `settings`
  and two Settings navigation checks. This run cannot replace a full scheduled or manual run for deployment.
  Those full runs keep every part and the end-to-end walk. Set `IOS_SPLIT_WALKS=true` to run `controls` and
  `rows` on main in two slots of their own, on Dot's Macs while `DOT_MACS` is `true` (below). Enable this only after
  checking that the Macs can run the hosted build. Otherwise all eight parts share two hosted slots, leaving three
  available for the gate. For the smoke tests, of the files the gate's own selection chose,
  the tests that need macOS (`--macos-smoke-only`), which the gate's Linux run leaves out (item 3199). `uv run python scripts/ui_ci.py report < <(git diff --name-only origin/main)` prints a change's selection and
  its macOS minutes. A pull request that touches no iPhone or macOS-facing file runs neither (one Linux job each), and
  neither does a draft or a fork's (a Mac runner is not spent on a draft; marking it ready starts the runs). A newer
  push stops the older run of the same pull request. `scripts/merge_pr.py` refuses while a latest run of the two is
  going, red or cancelled, or has not started for a head whose files reach it. A green run must also list every
  selected native job as passed; a skipped or missing job is named and holds the merge (item 3089). A smoke selection
  of zero files needs no Mac job. A run of main's gate whose jobs only waited in vain for a machine is not red (item
  3866). Main is then pending, and the owner's update waits, until the next push, `gh run rerun <run> --failed` or
  `gh workflow run gate.yml --ref main` tests it. So is a push's run of `ios.yml` that waited so (item 3886): it neither
  opens nor closes "ios.yml is red on main", and nothing starts it again by itself (`gh run rerun <run> --failed` does;
  the night runs the whole anyway). A night's run with no machine is red. A `Fixes-main-red:` line lets a pull request
  past main's red gate, not past its own red UI run: fix the test, or quarantine a flaky one. A red run of
  `ios.yml`, `browser.yml` or `smoke-macos.yml` on main (the night's whole run, or a push's) opens the fix item
  "<workflow> is red on main"; the nights stay as they were, and the owner's deploy waits for them. A flaky UI test that
  failed and then passed at the same commit goes on `tests/quarantine.toml` (`scripts/quarantine.py add` takes the two
  runs as proof): it still runs and is reported, its failure does not turn
  the job red, and it leaves after 20 passes in a row; fixing it at its root stays a top item. A small
  `Fixes-main-red:` pull request with a `Local-checks:` line merges without its own full CI (`scripts/fast_lane.py`
  says when). After a merge, look at main's run of the gate before the next one, and never cancel it: a pull request
  runs Linux jobs (the checks, the portable offline smoke tests of item 2703, and zizmor when its
  files change) and one macOS job, the iPhone engine's `swift test` when it changes what the engine reads (the
  gate's `engine` job, item 2971; on an Intel Mac of GitHub's, as is the iPhone build, since its Apple silicon ones run
  out, item 3936), and no browser or iPhone UI test (the browser tests run on the owner's Mac, the iPhone and macOS smoke
  runs are the two UI workflows' own, above, outside the gate). It runs only the unit and smoke test files its
  change can reach (item 2740, `scripts/test_impact.py`): those whose tests ran code of, or read, a changed file in
  main's last full run, which the gate records and keeps as a map in the Actions cache only when that run succeeded
  whole (item 3076); a test file no test of which ran there, or one the macOS-only lists name, is picked by what it
  imports, as its record traces no body Linux left out. Everything runs when there is no map or the change touches
  what every test sees (a conftest, the lock, `pyproject.toml`, the gate). Main's push
  runs every test, so a test the selection missed is caught there. `uv run python scripts/test_impact.py plan --map
  <map> --base origin/main` prints what a branch would run. Main's run waits six minutes on Linux before it
  asks for a macOS runner, so a newer push replaces it (item 2714), and it runs the Linux smoke shards on the merged
  tip, the unit tests and the smoke tests that need macOS. Separate from the gate, `ios.yml` compiles the iPhone app
  and its test bundles on a review-ready pull request from this repository that changes native files, the workflow
  itself or the chat shard checker (item 3013), checks the String Catalog and the chat shard list.
  Drafts and forks do not
  get a Mac runner here; a newer push or a change back to draft cancels an older run. Main's `ios.yml` push runs the
  engine's tests and the app build as before. The night runs the whole on macOS: `ios.yml` the iPhone app's unit
  and UI tests and its end to end, `smoke-macos.yml` every offline smoke test, and the owner's Mac and `browser.yml`
  every browser test. The `chat-detail` and `settings-detail` iOS shards run the fixture-based UI tests
  for those screens. The end-to-end settings job also runs the daemon walk against its throwaway local daemon and
  scripted model. `smoke-macos.yml` runs all the offline smoke tests (where a break only macOS shows in a
  portable one is seen; its red run opens the fix item "smoke-macos is red on main", its green run closes it). The
  macOS smoke job prepares bundled browsers only for full runs. Pull requests run the native offline selection
  without downloading browsers, on an Intel Mac of GitHub's (item 3939), whose locked environment `intel-cache.yml`
  keeps in the Actions cache (item 3945); the night runs on Apple silicon. Tests that launch a browser carry the
  `browser` mark and run in `browser.yml`.
  The repository variable `DOT_MACS` says whether jobs ask for Dot's own Macs (item 3865). While it is `true`, the
  smoke job, the gate's `engine` job and the iPhone build of a pull request of this repository and the split Settings
  walks ask for one (runner labels `self-hosted, macOS, ARM64, dot-mac`), and so does the gate's first macOS part on
  main (label `dot-mac-main`): one job per boot on a fresh single-use runner, as a standard user that holds no
  credentials and is wiped after the job; no runner is registered while a fork's job asks for it. With any other value,
  or none, every one of them runs on GitHub's runners, more slowly and within the account's limit of macOS jobs at
  once. When the Macs are to go away, turn it off first: `gh variable set DOT_MACS --body false`. A job already queued
  keeps the label it asked for, so cancel a run that still waits for a Mac and start a new one (push to the pull
  request, or `gh workflow run`). The split walks then take two GitHub slots besides the night's two;
  `gh variable set IOS_SPLIT_WALKS --body false` folds them back into the night's two. A
  branch's whole night before it merges: `gh workflow run ios.yml --ref <branch>` (one part of it alone with
  `-f part=<part>`) and `gh workflow run smoke-macos.yml
  --ref <branch>` (`gh workflow run browser.yml --ref <branch>` runs every browser test of the branch on GitHub's runners;
  on main it also runs each night); its gate's macOS jobs: `gh workflow run gate.yml
  --ref <branch>`. In a burst of merges less than six minutes apart no run reaches macOS until the burst ends: a deploy
  waits for it.
- The owner's Dot is updated only from a green gate and a green night: `uv run python scripts/main_macos_green.py
  check` exits 0 when the gate's run of main's newest commit passed and the newest completed scheduled or manual run on
  main of each of `browser.yml`, `ios.yml` and `smoke-macos.yml` ended in success (a cancelled run is skipped, one
  still going is not waited for, and a workflow with no such run yet is not green). A red night is named with its run's
  page and exits 1, whatever its commit: fix it, or quarantine its flaky test, and run it again by hand. Before
  `ios/Next/scripts/install_phone.sh` or `ios/Next/scripts/testflight.sh` the same check says whether the iPhone app's night passed.
- The pull request guard uses Ruff C901 to keep functions under `src/` at a complexity of 10 or less. Functions
  already over 10 can only get simpler; renaming or moving one does not carry its allowance. Run
  `uv run python .github/check_complexity.py --base origin/main` locally. When simplifying or deleting a listed
  function, lower its score or remove its entry from `scripts/complexity_baseline.tsv`. To see the current scores,
  add `--snapshot`; the guard refuses new entries and higher scores even if the snapshot contains them.
- `scripts/check_function_size.py` (run by `scripts/check.sh` and the gate) holds every Python function under `src/` at
  150 lines and 100 statements, and every JavaScript one at Biome's cognitive complexity of 50; a function already over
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

## Browser tests on the Mac

The owner's decision of 2026-12-09 (item 3040) ran the browser suite on the owner's Mac before each merge; since item 3190
(2026-12-17) no browser test runs before a merge, and the Mac runs the whole suite by hand (`full`, below).
Night-only runs on GitHub let merges break `main` for days, and the Mac is faster: measured on it that day (10 cores,
16 GB), the whole suite (1,176 tests, `browser and not live and not internet and not hosted and not desktop`) took 23
minutes with `-n 6`, load average peaking near 18, memory fine, against about 39 minutes of wall clock over four macOS
runners. The iPhone UI tests are not part of this: they run in the full iPhone workflow on GitHub.

Every command runs in the repository's root. The first one makes what a fresh clone lacks and every other command does
the same first (`--no-prepare` skips it):

```bash
uv sync && uv run python scripts/browser_local.py prepare
```

`prepare` runs `npm ci --ignore-scripts` when `node_modules` has no esbuild, and `playwright install chromium
chromium-headless-shell webkit` (what `.github/actions/prepare` installs; a no-op when they are there). Without the
first, `tests/smoke/test_web_bundle.py` errors at setup with `Cannot find package 'acorn'`: it builds the web bundle
with esbuild (reproduced). A bump of Playwright in `uv.lock` moves the browser revisions it looks for, and the tests
that launch the headless shell, as `tests/smoke/test_plain_words.py` does, error at setup until the second is run. The
six setup errors of `tests/smoke/test_plain_words.py` on the Mac on 2026-12-09 were not reproduced (it needs macOS and the
sandbox this was written in has none), so that the cause is the browsers is likely, not measured: a run prints the first line
of the message of each test that failed or errored, so the next one says exactly what is missing. A bundle built by
`npm run build:web` into the checkout is not needed, and one that is there changes what the other tests load: they run
on the source modules, or with `DOT_WEB_SOURCE=1`.

**Before a merge.** Nothing (item 3190). `uv run python scripts/browser_local.py plan --base origin/main` still prints
the browser test files a branch can reach, to run them by hand when a change needs it.

**What a change runs.** The selection reuses the gate's (`scripts/test_impact.py`): the test files whose tests ran code
of, or read, a changed file, which for a web file under `src/dotagent/server/static/` is the files that loaded it and
for a server route the files that ran its code. The map is recorded by the full run below (with the gate's own
recorder, `tests/impact_plugin.py`) and kept in the clone's git directory (a file named `browser-impact-map`). With no map,
or one older than three days, a guess that errs toward more: a web file runs every browser test that opens the app, a
Python module the tests that reach it through any chain of imports and the ones that start `dotx`. What nothing
places, a change to what every test sees (a conftest, `pyproject.toml`, `uv.lock`) and a module nothing imports run
the whole suite.

**At night.** The nightly QA job runs

```bash
uv run python scripts/browser_local.py full            # -n 6 on ten cores; --no-record keeps no map
```

which runs every browser test, the longest files first (from the seconds of its last run, else
`.github/browser_times.json`), so that the end of the run is made of short ones. It prints the wall time, the peak load
average and each test that failed, exits 1 on a failure, and records the map above and the seconds of each file. Choose
the worker count of a Mac with `uv run python scripts/browser_local.py bench --workers 6 8`: the whole suite once for
each, with no map recorded, and a table of wall time and peak load. A part of the suite: `uv run python
scripts/browser_local.py files tests/smoke/test_tour.py -n 2`.

Tests that dominated a worker on 2026-12-09 and what became of them (a test file is one worker's unit, `--dist=loadfile`):
`test_evals_runner::test_every_task_of_the_catalog_is_sound` (150 s) is `dotx eval check` in one test, which plays
every task of the catalog (the form task and a few more drive a headless Chrome; the rest need none) and is now a test
for each task, one for the catalog's and the rule cases', and one for the command's own assembly; they keep the
`browser` mark, so `-m "not browser"` starts no Chrome. `test_tour::test_every_page_in_both_schemes_at_both_widths`
(134 s) is a case for each scheme and width over one shared scene. `test_phone_all_pages::test_the_pages_fit_a_phone...`
(101 s) is a case for each width over one shared daemon.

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
  `[desktop] away_after_s` (10 minutes), and a batch waits for that at most `away_wait_s` (2 minutes): start the run, and
  walk away for those 10 minutes, or the steps wait and the sample fails or is slow. That wait is in the sample's wall time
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
