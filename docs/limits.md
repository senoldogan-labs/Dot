# Status and known limits

- `code_fetch` reads Messages through its database, so it needs Full Disk Access for the program that runs Dot; the
  database is read as Messages keeps it, with its write-ahead log, so a message that has just arrived is there (item
  555). Mail is read through AppleScript and the first use may show an Automation prompt. A code Dot does not recognise
  (no cue word, more than one six-digit number) is reported as such, not guessed.
- **Verified live, through the whole stack:** Ollama with cloud models through the local server; OpenAI on both wires
  (Responses and Chat Completions), with screenshots and with the embeddings; OpenCode Go on its three routes (chat,
  responses, messages), with screenshots that a tool returns; the hosted Ollama web search. The smoke tests of the wire
  formats use Ollama's compatible endpoints as a stand-in; `pytest -m hosted` repeats the calls against the real
  services with your own keys (tiny requests, skipped when a key is missing).
- **Verified with real models:** the approval modes and goal mode. `tests/smoke/test_run_modes_live.py` puts real
questions to the main model and the goal check, and exercises whole runs in `yolo`, `auto` and goal mode against a
temporary home. The suite uses the packaged [default models](models.md#models-and-providers). What the gate does with
each answer of the main model, and what each mode waives, is tested exactly in `tests/smoke/test_approval_modes.py`
with the real store and broker. Judging is model work, so another model may judge differently.
- **Not verified live:** MCP against third-party servers (the HTTP and SSE transports ran against a local fixture
server); macOS older than 15.2 (the error messages for it were run with a faked answer, the Mac they ran on has macOS
26); the notification banner of the web UI, which needs your permission in the browser; `dotx browser import-chrome`
against a real Chrome profile and the real Keychain, which only you can run (its logic ran on a synthetic profile with
the real file layout, and the shared key between the sign-in window and the automated sessions ran with an ordinary
Chrome on the mock keychain); `attach` mode against your own Chrome. Its logic and its tab handling ran against a hidden
scratch Chrome with a debugging port, which plays your Chrome but has no Allow dialog, so what only your Chrome shows is
open: the dialog itself, opening a tab in the window you work in, how long a connection takes with very many tabs open,
and what Chrome does to a tab in the background. The web UI (chats, their selection and deletion, the settings tabs
including the Browser one) runs in a headless Chromium against the daemon's own server and API in the browser smoke
tests, started in the test's process with a throwaway home, not against the daemon you run. No model worked from a real
skill or plugin folder (discovery, `dotx skills list` and the `skill` tool ran on real folders).
- The shell guardrail is best-effort, and the sandbox of a run's processes keeps them out of Dot's own files only (see
  [Safety](safety.md#safety)). Among what it does not tell apart: a program that calls `kill(2)` itself is not seen;
  and `open` of an address in an application's own scheme (`slack://`, `zoommtg://`) starts that application as a file opened in
  it does, without the question `open -a` asks.
- The sandbox is `sandbox-exec`, which macOS deprecates, and Dot has no replacement for it yet (item 3472). What
  relies on it: the processes of a run (a shell command, a terminal session, an AppleScript and what it runs, the
  search tools' ripgrep) start under a profile from `policy/sandbox.py`, and code mode's Python under its own
  profile from `codemode/sandbox.py`, both through `/usr/bin/sandbox-exec`. When it is missing or refuses a
  profile there is no silent fail-open: while `[shell] sandbox` or `[shell] sandbox_unattended` is on (both are by
  default) the daemon stops at its start rather than run a process unconfined, switching the sandbox on is refused
  the same way, and `code_run` runs nothing. With both switches off Dot runs without it, and a run's processes
  have the owner's rights. `dotx doctor` has a `sandbox-exec` row that starts it under a trivial profile, so a
  macOS beta that breaks it is named there first. The candidate paths, none of them built: App Sandbox
  entitlements, which confine a bundled app and not the arbitrary commands a run starts; a privileged helper app
  that confines what it starts; the Seatbelt library interface under `sandbox-exec`, which is the same deprecated
  surface; and a virtual machine or container for a run's processes, which is heavy and changes what a command
  can reach. Until one of those is chosen and measured, a macOS that drops `sandbox-exec` leaves the two switches
  off as the only way to run.
- The token goes only to a server that proves it holds it, but a page that another program served at the daemon's
  address reads what the browser keeps for that address, the token among it (see
  [The daemon, the web UI and the service](daemon.md#the-daemon-the-web-ui-and-the-service)).
- DuckDuckGo answers a burst of searches with its bot check (HTTP 202) and Brave Search with a rate limit (HTTP 429)
  after a handful in quick succession. Dot spaces its searches (`search_spacing_s`), benches an engine that limits it
  and moves to the next rung, so a search fails outright only when every engine does (`dotx stats` counts these under
  the web failures; the browser rung needs Dot's own Chrome with a visible window). A SearXNG instance of the owner's
  (`[web] searxng_url`) sits first on the auto ladder when it is set and is benched for two minutes when it answers 429;
  its own engines rate-limit too, so an instance whose engines all refused falls through to the next rung. One that
  answers 403 has its JSON format off: the search says to list `json` in `search.formats` of its `settings.yml`. The
  hosted Ollama search has no such limit, and with `search_backend = "auto"` it is the next rung as soon as
  `OLLAMA_API_KEY` is set.
- The thresholds of the memory search were measured on a small hand-written set of English and Turkish notes
  (indicative, not a benchmark); another language, another embedding model or a much larger memory may need other
  `min_similarity` values.
- Schedules fire only while the daemon runs and the Mac is awake. `dotx service install` writes, lints and loads the
  launchd job that keeps the daemon running in your login session.
- MCP: tools and prompts, over stdio or the streamable HTTP and SSE transports (no sampling); the resources a server
  lists are shown but no tool reads them, a prompt is expanded into composer text without starting a run, and a server at
  a URL may sign in with OAuth (see [MCP servers](extending.md#mcp-servers)).
- All conversation threads share one Chrome window.
- Dot has over a hundred built-in tools (104 with the desktop on). With `tool_surface = "full"` every model call
  carries the schemas of all of them, several thousand tokens; the default `grouped` surface starts with the core tools
  and adds a group when a run turns it on ([Runs](runs.md)). A model with a small context window or a metered key feels
  it; `allow` lists keep the MCP part short.
- A run costs what its model costs: the loop makes many calls, and screenshots are expensive. A run has no step limit,
  so what bounds the cost is the stop button, the progress watchdog, `goal_patience` for the send-backs of goal mode (a run held to a goal's words until its limit has its limit instead, item 2200),
  the concurrency limits (`max_concurrent_runs`; 0, the default, sets no limit) and the default ceilings of 120 minutes
  and 10,000,000 tokens (set `run_max_minutes` or `run_max_tokens` to 0 for no bound; a lower limit to spend less). A
  run that varies its steps without getting anywhere still ends at a ceiling unless you turn both off. With no bound
  there is no "left", so Dot shows what is spent: a run at work says what it has used so far on its Cost card, and
  Settings › Agents › Usage sums the last days (`GET /api/usage`, item 1403). Dot records time, tokens and the windows of
  your Claude plan; beside the tokens stands an estimate in dollars from the public price list of models.dev (item
  1856, [Models](models.md#what-a-run-costs-in-dollars)): "cost unknown" for a model the list has no price for, never a
  guess, and no dollars for a subscription such as the Claude plan, whose window is what it has instead of a price.
- Agents that hand work to each other are watched for a loop (item 1741): every hand-off from one agent to another (a run
  another run delegated or messaged, a work order's attempt, the lead's run woken by its agent's answer, a thing on Dot's
  list a run put there) is one hop further than the run it came from, which a run cannot lower; a message of yours, a
  schedule's firing or a watcher's alert starts a chain at 0. Past `[agent] max_hops` (8; `0` for no limit): in yolo and
  free mode ([Freedom](freedom.md)) nothing is refused, the hand-off is made and you are told once, with a link to the run;
  in the other modes the next hand-off is not made, the run it came from is told and goes on, and you get one card,
  **Allow once** (the run's count goes back to 0) or **Stop**, and a thing on Dot's list that the limit stops is let go
  and you are told. Real chains here went one deep.
- Resuming: in goal mode, the goal check of a resumed run judges from what the resumed run did, not from the steps of
  the run it resumes. After a crash the conversation shows every call of the step that was cut off as interrupted, also
  the ones that finished (a stop, the corner of the screen and an error outside a tool, a store that cannot write, keep
  the results of the ones that had ended, item 552, and so do the skill reads and proof checks Dot makes itself,
  item 3787); the first message of the resumed run says which finished. A run that `dotx run` works in its own
  process (no daemon of its home ran when it started; with one, the daemon drives it, item 1203): a daemon that
  starts while it works leaves it, and the approvals it waits on, to that process, and marks it as cut off only once
  the process has ended (the daemon never resumes such a run on its own).
- Undo: only `write_file`, `edit_file` and `write_notes` are in the journal, not shell commands, the browser or the
  desktop. A run's line of what it changed, at the head of the Changes section, says how many of its steps (and its helpers')
  ran with a command, the browser, the screen, a message or a connected app, and that Undo cannot take them back
  (`outside` of `GET /api/runs/{id}/actions`, item 1404): the steps that ran, never what they did (a command may only
  have read), and not the pages it opened, which read. A run that changed no file shows the sentence alone. A run keeps
  a copy of a file at its first change to it only, within `undo_max_file_bytes` and
  `undo_max_run_bytes`. Runs that change the same file are taken back in the order their changes were noted. A file
  found as the run left it is looked at again as it is put back, and one changed meanwhile is refused, not written over
  (item 2389); the moment between that look and the write is not held. `dotx undo`
  and `POST /api/runs/{id}/undo` need the run in the database (the journals of a deleted
  chat stay until `dotx prune --apply`).
- Code mode (items 1500 to 1507): its sandbox was measured on macOS 26.6.2 (arm64, Python 3.13.16 from uv) only; another
  release may need other lines in the profile, which the probe (`dotx doctor`) says by refusing to run code on a Mac where
  Python does not start in it or the sandbox does not hold. Memory is watched from outside, not limited by the kernel (macOS
  refuses `RLIMIT_AS`): a single allocation larger than what is read between two looks (25 ms) goes over before it is seen
  (measured: 463 MB held against a limit of 300 MB, for an allocation of 3 GB). `import ctypes` and `import platform` fail in
  the sandbox, which refuses the name of the Mac. Whether a hole exists in `sandbox-exec` itself is not shown.
