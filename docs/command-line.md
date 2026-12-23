# The command line

`dotx setup` checks this Mac, asks for the model Dot runs on and stores its key, and installs the service (see
[Install](overview.md#install)); `dotx --help` lists every command, and `dotx COMMAND --help` its flags. The model it
asks for is the one model of every task (item 2725: the model Dot's own work, such as summaries, checks and descriptions of
screenshots, uses too), and `dotx setup` refuses a model that answers only as its own agent (one of Zen's free models
through OpenCode), which cannot do that work. With the models of a provider other than
Ollama it asks the Ollama of this Mac for `bge-m3`, and where there is none it writes `[memory] embed_enabled = false`
(the notes are found by their words alone, as `dotx doctor` then expects) and says how to switch it back on.

`dotx doctor` checks the home directory, ripgrep, Chrome (with a throwaway start of it), whether the sandbox of code mode
starts Python and holds (item 1503: its row `code mode`, which `code_run` goes by: where it fails, no code runs), the macOS version and the
permissions the desktop tools need, the Office applications and the OneDrive folders of the skills that come with Dot
(none is opened), the commands and secrets of the configured MCP servers (none is started), Ollama, the keys of OpenAI,
OpenCode Go, Anthropic, OpenRouter and Google (OpenRouter's row says what its key has spent), the login of a Google
Antigravity account, the embedding model and the configured models, each of which its provider must serve to the key
(Ollama and Anthropic answer for the model itself, OpenAI, OpenCode Go, OpenRouter and Google through the list of the
models they serve), and says how to fix what is missing. `dotx health` prints the health report of the last 24 hours
that Dot keeps for you each night (item 2486, [The daemon](daemon.md), "Health in use"); it reads the database and the
log only.
It warns, without failing, when an MCP server's command or secret is missing (Dot starts without that server's tools), when a single tool of a
connected server was left out because its schema cannot be used (item 1001: `dotx doctor` starts no server, so it asks
the running daemon, once it has proven that it holds the token, and prints a row per tool with why; with no daemon
running it tells none, and a daemon that cannot be asked is a warn row of its own with why and its fix; the health
checks of the phone's Settings name them too), and when a provider's list
of models could not be read or the Ollama server could not be reached, as the provider's own row says why (the models of
an Ollama server out of reach are not asked, so the doctor does not wait out the retries of each). It shows too where
each program Dot keeps up to date stands (Claude Code, OpenCode, Firecrawl Local) and which pinned packages have a newer
release, from the daemon's last check, warning when a check or an update failed; `dotx updates` makes that check now,
asking the registries, and installs nothing ([Programs kept up to date](daemon.md#programs-kept-up-to-date), item
2488). The examples below write `dotx`: run it as `uv run dotx`, or put `.venv/bin` on your `PATH`.

```bash
dotx run "Find the opening hours of the Helsinki Central Library and save them to hours.md"
dotx run --mode research "Compare the free tiers of three hosted Postgres services"
dotx chat
```

`run` carries out one goal and prints the result; `chat` keeps a conversation going (`/new` starts a fresh one, `/exit`
leaves).

While the daemon of this Dot home runs, `run` hands its run to it (item 1203): the daemon starts the run, with the
source that a run of the command has (`cli`, `review` with `--review`), in its own Chrome, a tab beside its chats'
(Dot's Chrome profile is one process's at a time, so a run of the command's own process waited on the daemon's browser
work, and theirs on it), and its screen shows on the phone as any run's does. The command follows it over
the daemon's API (the address of `[server]` and the token in the Dot home, once the daemon has proven that it holds it)
and prints what it prints for a run of its own: the steps, the answer, what the run needs from you, the questions it
left. With no daemon of the home (it never started there, or nothing listens at its address), the run
works in the command's own process, as on a Mac without one; a program or a daemon of another Dot home at the address is
said, and sent nothing. `dotx resume` and `dotx chat` work in their own process whether or not a daemon runs.

Approval summaries and run events show terminal controls as literal escapes such as `\x1b` and direction controls as
code points such as `<U+202E>`. Dot preserves tabs and line breaks, including CRLF across streamed chunks, and applies
its own colours after escaping the text.

Ctrl-C stops the run that is going on; a second Ctrl-C quits (for a run of the command's own process, as soon as that
stop is recorded and the run has tidied up after its end, its tabs and the chat's records, five seconds at most for
each). For a run of the command's own process, closing the terminal, or SIGTERM, cuts
the run off instead: its end is recorded, and it can be resumed like a run that a stop of the daemon cut off (`dotx
resume RUN_ID`, or **Continue** on the phone). A run handed to the daemon is stopped by them, as nothing follows it any
more. A `dotx` command that dies (killed, or crashed) records nothing: the daemon closes its run within half a minute,
as cut off by the command's death, and it can be resumed too; a run handed to the daemon goes on there, in its chat.

- `--mode research` makes the run read-only
- `--model provider:model` picks the model for this run, for example `ollama:gpt-oss:20b-cloud`
- `--effort LEVEL` picks the reasoning level for this run (see [Models and providers](models.md#models-and-providers))
- `--approvals supervised|ask|auto|yolo` picks who answers the questions of the policy in this run: you, and before
  every change too (`supervised`), you (`ask`, the default), the main model (`auto`) or nobody (`yolo`);
  `--auto-approve` and `--yolo` are short for the last two. `chat` takes the same flags (see
  [Autonomy](autonomy.md#autonomy-approvals-goal-mode-and-the-end-of-a-run))
- `--goal-mode` / `--no-goal-mode` turns the check of the answer against the goal on or off for this run (`run` only)
- `--proof COMMAND` (repeat it, at most 5) holds the run's finish to a
  command that must exit 0, such as a test run; `--proof-timeout SECONDS` is each one's limit (300, at most `[shell] max_timeout_s`, 1800 by default). Dot
  runs them at the finish and sends the run back with their output while one fails (see
  [Autonomy](autonomy.md#autonomy-approvals-goal-mode-and-the-end-of-a-run)) (`run` only)
- `--thread ID` continues an earlier conversation; the line printed at the end of a run names its thread
- `--no-input` never prompts: every approval that would wait for you is denied and questions go unanswered. The same
  holds when standard input is not a terminal, and for a run handed to the daemon: the command answers its cards as
  the terminal (`cli`), so the caller is never kept waiting. A run of the daemon may also leave a question for you
  and go on without it, as a chat's run does: it stays on the run's chat
- `--review` marks a code review (the pre-push hook's, item 1256): no list of chats shows its chat (item 2464), and it
  is never Dot's home chat; a link to it and the chat search still
  reach it. Nothing of it reaches you (item 2761): what it asks is denied at once and it is told to end with its
  findings, and no list, count or notification names it ([The daemon](daemon.md)). It needs `--subject`, what it
  reviews (the hook passes the branch): when its answer ends `VERDICT: BLOCK` and counts an Important finding, the
  command opens the issue "Review: <subject>" with the label `review-findings` (made when the repository has none) on
  the GitHub repository of the current folder through `gh`, or comments on the open issue of that title. The text is
  the verdict, the run's id and the answer, with the secrets Dot holds masked. A PASS, and a BLOCK that found nothing,
  file nothing. A `gh` that is missing or fails: the filing is tried three times with a pause, each try reading the
  open issues again, and then logged as an error; the review's exit code is its run's, and nothing goes to you
  instead. A
  review whose `--thread` chat was deleted starts in a new chat; any other run whose chat is gone is refused (item 1986).
  A review handed to the daemon whose chat still has a run under way (an earlier push's review of the branch) starts
  in a new chat too; any other run is refused in a busy chat (item 2065)
- `--thinking` shows the model's reasoning stream, `--verbose` the tool output and the token use
- a goal of `-` is read from standard input

## Code review before a push

`dotx review plan --lines N --changed FILE --guide REVIEW.md` prints, for a change of N changed lines whose paths `FILE`
lists, the models the pre-push review tries in order and why the first is first (item 1663, item 2617).
`[code_review]` in `config.toml` chooses them (in the file only; no screen sets them): `model`,
`fallback` and `high_risk`, the models that alone review a change to a path REVIEW.md lists under "Always needs a
human". The hook that runs the review, `.claude/hooks/pre-push-review.sh`, says in its header how it runs.

## Import from Claude Code, OpenClaw or Hermes

`dotx import claude-code`, `dotx import openclaw` or `dotx import hermes` reads that app's files on this Mac and prints
what it would bring into Dot (item 2501). Nothing is written until `--apply`. The other app's files are only read.

It copies skill folders into Dot's skills folder, adds MCP servers to the Connectors record, and saves instruction and
memory notes as memory notes (split to the memory's length, marked as saved from outside content until you vouch for
one on the Memory page, found by their words until `dotx memory reindex`). A secret in a server's environment or
headers, and every `${NAME}` there, is written to Dot's `.env` as `MCP_<server>_<name>` (never a name `.env` holds
already), and the record keeps `${that name}`. A link, a pipe or a file past its size is named, never read. A value
that is not one line, or a `${NAME}` the source does not hold as one line, is not copied: the print says to enter it
on the Mac. A value that holds a secret beside a `${NAME}` leaves its server out. A server that runs a command is saved
with `enabled` false, so Dot does not start it. It is listed as off. Turn it on by setting `"enabled": true` for that
server in `connected-servers.json` (Dot's home) and restarting Dot. What each app's files are is under **Import from Claude Code, OpenClaw or Hermes** in
[Apps, MCP servers, skills and plugins](extending.md).
