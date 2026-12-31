# Configuration

`config.toml` in the home directory is merged over the packaged `src/dotagent/defaults.toml`, which lists every key with
a comment and is the reference. A key that does not exist is an error, and so is a number that would stop Dot from
working: a count of runs, tools, tabs, tries (a page's `navigation_attempts` too) or calls at once below 1, the steps of
a browser or desktop batch below 1, a limit of the progress watchdog that would fire at every step (`stall_limit` or
`revisit_window` below 2, `failure_streak` below 1), a count of nudges or send-backs below 0, a timeout or the
scheduler's tick of 0 or less, a port outside 1 to 65535, a browser page smaller than 320 by 240 or larger than 3840 by
2160, a screenshot quality outside 1 to 100 (the desktop's too), a download cap or folder quota below 0 (`[browser] download_max_mb`, `download_quota_mb`, in megabytes, 500 and 5120; 0 takes the limit off, item 1298), a tool output under
2,000 characters, a default shell timeout above `max_timeout_s`. So is a value no run could use: an address of a
provider or of the judge that is not `http://` or `https://` with a host, a model that is not `<provider>:<model>` with
a provider Dot knows (`[models] search` an Anthropic one), a site under `[policy.spend]` that is not a bare host in
lower case without `www.`, such as `example.com`. The error names each setting; for a key this version of Dot does not have it says
that a newer Dot may add it, and for a removed table (`[trading]`, item 1286) it says to delete it (a daemon that runs an
older checkout than the one that wrote the file refuses it). Keys and whole tables left by features Dot removed are not an
error: they are dropped before validation, and one log line names them (items 2661, 2726, 2732, 2733, 3260, 3331, 3851, 3853, 3924 and 4402). This covers
the campaign keys (`[agent] campaign_*`, `[judge] draft_check_threshold`), the old repair keys in `[repair]`,
`[assistant] introduced`, the old context, model and memory keys in `[agent]`, `[models]`, `[memory]` and
`[initiative]`, the old lesson keys in `[agent]`, `[server] hook_hosts`, `[channels] links` (the link of a message to a page of the web interface), and the whole `[budget]`,
`[posts]`, `[harness]`, `[meetings]`, `[phone]`, `[desktop_app]`, `[snapshots]`, `[notify]` and `[pr_review]` tables. Five environment variables of the process move the folders: `DOT_HOME` (the home directory), `DOT_LOG_DIR` (the
logs), `DOT_CHROME_DIR` (where your own Chrome keeps its profiles, which Dot reads only when you ask),
`DOT_STAGING_DIR` (where Dot copies a picture it sends over iMessage, `~/Pictures/Dot` by default) and
`DOT_BROWSER_APP_DIR` (the copy of Chrome that Dot's browser runs from: `browser-app/` below, or
`~/Library/Caches/Dot/browser-app` with a `DOT_HOME`, item 4447).

| Path (under `~/Library/Application Support/Dot`) | Content                                                              |
| ------------------------------------------------ | -------------------------------------------------------------------- |
| `config.toml`                                    | your settings                                                        |
| `.env`                                           | API keys (mode 0600)                                                 |
| `dot.sqlite3`                                    | runs, events, conversations, notes, schedules, rules, approvals      |
| `api-token`                                      | the bearer token of the API (mode 0600)                              |
| `hooks.json`                                     | left by the removed webhook routines (item 3260): nothing reads it now; delete it by hand when you no longer want the secrets it holds |
| `phones.json`                                    | the phones paired with a code: names, dates and the SHA-256 of each one's key, never the key (mode 0600, item 670) |
| `vapid-key.pem`                                  | left by the removed web push (item 3853): nothing reads it; delete it by hand |
| `workspace/`                                     | the working directory of the shell and the file tools                |
| `skills/`, `plugins/`                            | skills and plugins Dot always reads (more via `[skills]`/`[plugins]` dirs) |
| `plugins-data/`                                  | each plugin's own files, its `${CLAUDE_PLUGIN_DATA}` (`plugins-data/<name>`) |
| `web-research/`                                  | the crawl jobs of the web-research server that comes with Dot (a run's commands cannot change them) |
| `updates/`                                       | what the day's check of the programs Dot keeps up to date found (`state.json`) and the program a `cargo install` replaced (`kept/`), put back when the new one fails its check (item 2488; a run's commands cannot change it) |
| `playbooks/`                                     | the skills you saved from a run (`learned-<kind>`) or taught Dot (`taught-<kind>`), the retired ones under `.retired` |
| `evals/`                                         | the reports of eval runs, one file each                              |
| `added-servers.json`                             | the MCP servers you added from other agents, by name and fingerprint |
| `connected-servers.json`                         | the MCP servers you added in Settings › Connect apps, by address or command |
| `mcp-sign-ins/`                                  | what signing in to those servers gave: tokens and client (mode 0600) |
| `opencode/`                                      | the OpenCode server Dot starts, the chats' sessions, the free models |
| `looks/`, `themes/`                               | appearance files left by the removed web interface (item 3853); fresh-start keeps them, but the iPhone does not use them |
| `browser-profile/`                               | the Default profile of Dot's Chrome, the browser tools' own          |
| `browser-incognito/`                             | the Incognito profile of Dot's Chrome, emptied as Chrome starts and closes |
| `browser-profiles/`                              | the profiles of Dot's Chrome added in Settings › Access › Browser, one folder each |
| `browser-app/`                                   | the copy of Chrome that Dot's browser runs from, a folder for its version (item 4091) |
| `browser-before/`                                | a profile of Dot's Chrome as it was before an older Chrome took it over, sign-ins included, for two weeks |
| `meetings-profile/`                              | left by an older Dot that joined calls: Dot no longer opens it and runs cannot read it; delete it: Dot's own Google account may still be signed in there (item 2712) |
| `screenshots/`, `downloads/`                     | what the tools capture and download                                  |
| `undo/`                                          | journals of the file changes of runs, for `dotx undo`                |
| `daemon.pid`                                     | held while a daemon runs; a second daemon is refused                 |
| `daemon.running`                                 | left while a daemon runs and removed when it ends without an error   |
| `STOP`                                           | exists while the emergency stop is engaged                           |
| `run-owners/`                                    | one lock per process that drives runs (the daemon, `dotx run`)       |
| `run-ends/`                                      | privately kept run ends awaiting the database (item 4086)          |
| `process-groups/`                                | one file per process group Dot has at work, a run's or OpenCode's (item 1670) |
| `backups/`                                       | the copies of the database, unless `[store] backup_dir` names a folder |
| `backups-partial/`                               | the uncompressed file of a copy under way                            |
| `backups-before-upgrade/`                        | the copy of the database made before a new version changed its tables |

`config.toml` and `.env` may be links to files you keep elsewhere (a dotfiles repository): what Dot changes in them
(Settings, `dotx auth`, the keys of Settings › Connect apps) is written where the link leads, and the link stays (item
728). Dot's other files are written in place of whatever stands at their name.

**The MCP server that comes with Dot** (item 583). `[builtin_mcp] web_research` (`true`) says whether the server
`web-research` is started with Dot's other MCP servers. It starts when its package, `dotagent-web-research`, can be
imported (every install has it) and no `[[mcp]]` table, plugin or added server has the name `web-research`, which
replaces it. The setting has a table of its own because `[mcp]` cannot hold a key beside the `[[mcp]]` tables, which
TOML reads as one array of tables. Settings › Connect apps has the same switch and writes it here, `dotx mcp list`
marks the server `built-in`, and an eval run leaves it out. See [MCP servers](extending.md#mcp-servers).

**A cut Claude Code program** (items 1580 to 1582). `[providers.claude_code] continue_cut` (`2`, 0 or more) is how many
times Dot starts the program of a run on your Claude plan again, in the same session and the same run (after 2 s the
first time, 10 s after), when it ends before its result with nobody ending it (killed from outside, crashed); `0` turns
it off and the run then fails as it did, saying how the program ended. Never after your Stop, the plan's limit, a call
that may have sent a message, mail, payment or post for you, or the model's own `finish`. See
[Models and providers](models.md#models-and-providers).

**A long Claude Code session** (item 2474). `[providers.claude_code] renew_tokens` (`150000`, 0 or more) is the size,
in tokens of the last step's input, at or past which a chat's kept Claude Code session is not resumed: the next run
starts a new one, told a note of the chat's older part, your own messages from it as you wrote them within
`seed_owner_tokens` (`6000`) and the newest messages whole within `seed_tail_tokens` (`25000`, 1 or more); the note is
written again only once the messages after it pass `summary_rewrite_tokens` (`40000`, 1 or more). `0` turns renewal
off. `run_ceiling_tokens` (`250000`, 0 or more) is the size within a run (a step that begins reading that many tokens)
at which the run goes on in a new session, told the same note, your words and the newest messages with the run's plan,
its acts not yet checked and its first message (item 2634); all that came after a note that still stands is told whole
there, up to `summary_rewrite_tokens` (item 4290). `0` turns that off. See
[Models and providers](models.md#models-and-providers).

**Code mode** (items 1500 to 1507, [Code mode](code-mode.md)). `[code]` holds `enabled` (`true`: `code_run` is offered; read
when the daemon starts), `max_seconds` (120, 1 to 900: the code's own time, a `time.sleep` included, not the time a tool call
takes or the time you take to answer), `max_mb` (512, 64 to 8192: resident memory, which the daemon watches and the kernel does
not limit), `output_chars` (8,000: what of its output reaches the model), `max_calls` (200: the tool calls of one
`code_run`) and `result_chars` (5,000,000: the longest result handed to the code). A value outside its bounds is an error, as
any other.

**Making pictures** (items 1969 and 3259, [Making pictures](image-generation.md)). `[image_generation] enabled`
(`false`) says whether runs are offered the `generate_image` tool; off, no prompt names it either. Pictures already
made still show either way.

Deleting a chat deletes the screenshot files that only it named and the outputs saved from it (item 2858, [Runs](runs.md)), and the daemon thins its copies of the database
(below). What Dot kept of its Claude Code and OpenCode sessions, with the note of a long one, goes too, its tasks' as well; one left behind goes at the daemon's next start (item 4287). Its runs go with their words, but each leaves one row of numbers in the run ledger (item 1323): where it came
from, its model and effort, how it ended, its steps, tokens and times, its schedule and agent, its tool calls and how many failed or did not parse, its stalls and compactions, and when it was
deleted; never its goal or answer. `dotx stats`
counts those runs beside the others, so that tidying chats does not reset what is measured. The store's hourly
maintenance deletes forgotten notes from the trash after `[memory] trash_days` (30), and for good the chats of code
reviews (`dotx run --review`) that nothing touched for 7 days, unless you pinned one (item 4401): their numbers stay.

At startup and hourly, the daemon removes superseded internal loop snapshots in small batches. Each run keeps the
newest snapshot that a resumed run reads. Other old run events stay until their chats are deleted or
`dotx prune --apply` finds them old. Journals of file changes stay until that command finds them old.
`dotx prune` lists the events of the runs that ended
more than `[store] retention_days` (90) days ago (the steps, tool calls and results of their timelines; the runs keep
their answers, numbers and conversations), the screenshot files that no chat names any more (what chats deleted earlier
left behind), the free space inside the database file and the journals of file changes (`dotx undo`) whose last change
is older than `[agent] undo_keep_days`; `dotx prune --apply` deletes those events, and with them the screenshots only
they named, those files and journals, and gives the space back to the disk, after which a delete returns its space by
itself. What those events said that nothing else records is kept (item 556): that a run read outside content at all,
which your later words to it do not clear and which marks what later runs read of it or save from its chat (item
2520); apart from it, that the run ended after reading such content, which decides how a run that resumes
it, or a schedule's firing that builds on it, starts. The earlier versions of a chat's history that
compacting keeps aside, so that the chat can be rewound, stay until the chat is deleted or rewound; `dotx prune` lists
how many messages they are and their size, and the screenshots they name stay with them. The database is locked for a
moment while it compacts, so run it when no run is active.

Deleting a chat removes its screenshot files after the delete has committed, asking
the database about each file's name instead of reading every message and event (and, under the write lock, reads only
the chat's texts that hold a screenshot's file extension, item 1248), and hands the freed pages back in parts,
so the other writers go on between them (item 686). A file that cannot be removed is logged and left for `dotx prune`.
A screenshot file that something outside Dot removed is left out of its message as the chat's history is read back, the
message saying "(a screenshot that is no longer on disk)", and logged as `screenshot_missing`: the chat goes on (item
824).

**Free space inside the database** (item 2300). When the freelist exceeds 25% of the database or 50 MiB, the daemon
reclaims the pages in batches of up to 1,000 while no run is working. It checks for newly started runs between batches
and lets the next hourly pass pick up the remaining pages. A database that still needs incremental vacuuming enabled
is compacted at daemon startup, after snapshot retention and before the scheduler, API and hourly backup start, if
the freelist exceeds the threshold and no command run is still working. A legacy database that becomes eligible
during the day is converted on the next eligible start. An online backup holds a SQLite snapshot and can delay a
checkpoint until its read ends.

**The planner's statistics** (item 647). As it opens the database, the daemon has SQLite make the statistics its
query planner reads (`PRAGMA optimize`), for the tables that have none or have grown much, and again as it closes it; it
takes a few milliseconds. Without them SQLite read the events of one kind of a run (its bill, its steps) through those
of every run, which grew slower with the history: 32 ms for a run of 600 events, 3 ms with them.

**Copies of the database** (item 526). While the daemon runs, it copies the database every `[store] backup_every_hours`
hours (1), and as it starts when no copy is younger, whenever the database changed since the last copy; a database found
unchanged is looked at again every ten minutes, so a write after a quiet spell is copied soon. SQLite's online backup
makes the copy in one read of the database, which in its write-ahead mode holds back none of the daemon's writes, so
runs go on while it is made; the copy is checked (`quick_check`), compressed and kept as `dot-<UTC time>.sqlite3.zst`
(mode 0600) in `[store] backup_dir`, written under a hidden name and linked to its own name once whole (renamed on a
disk without links, such as iCloud Drive or exFAT). The newest `backup_keep_hourly` (24) copies named before now are
kept, the newest copy of each of the last `backup_keep_days` (14) days, and a copy named after now (a clock that was
ahead, another Mac's) until its name is past, taking no place of these; only files named as copies are ever removed from
the folder. An empty `backup_dir` is `<home>/backups` (a folder of your own is absolute or starts with `~`), which goes
with the home folder if that is lost: point it at an external disk, or at iCloud Drive (`~/Library/Mobile
Documents/com~apple~CloudDocs/Dot Backups`), to keep the copies off this Mac, and give each Mac a folder of its own
there, as Dot takes every copy in the folder for its own. A run reads and changes neither the copies nor that folder, as
it does not the database. While a copy is made, its uncompressed file is in `<home>/backups-partial` (0600), removed
once compressed; what a copy cut off left is cleared by the next. `backup_every_hours = 0` makes none. `dotx backup now`
makes one at once and `dotx backup list` lists them; `dotx doctor` says how old the newest is, calls it late only when
the database changed since, and says so when the folder cannot be read. A second copy made under the same name keeps the
first, and a copy named after now (a clock that was ahead, another Mac's) is left out of when the next is due. A copy
that fails is logged (`backup_failed`) and tried again ten minutes later. To go back to a copy, stop the daemon (`dotx
service uninstall`), move `dot.sqlite3` and its `dot.sqlite3-wal` and `dot.sqlite3-shm` aside (an old write-ahead log
left beside the copy would be applied to it, so the command refuses to write beside one, item 4289), then run `dotx backup unpack "<copy>" "<home>/dot.sqlite3"`.
It reads new Zstandard copies and earlier gzip copies, checks the end of the compressed data and writes a new file;
choose a destination on the Mac that supports hard links. It never replaces an existing file.
Once it succeeds, the daemon can be started again (`dotx service install`).

**Each day's numbers** (item 2304). Once a day, at the scheduler's first look after midnight (it looks every hour), the
daemon reads each whole day it has not kept yet from the runs and their events (from the oldest run, at most 60 days
back, the first time) and keeps its numbers in the database's `daily_metrics` table and, first, as lines of
`metrics.jsonl` (mode 0600) in `[store] backup_dir`, beside the copies; a prune leaves both. A database whose table is
empty (a fresh start) takes that file's days back before it reads anything, so the days before it go on. A file that
iCloud Drive left in the cloud (`ls -lO` shows `dataless`, when `backup_dir` is in iCloud with Optimize Mac Storage on)
is downloaded when the daemon reads or adds to it (item 2414). The numbers
hold no text of your chats, and nothing leaves this Mac. What they are is under Settings › Maintenance › Speed
([The daemon](daemon.md)) and in `src/dotagent/store/daily.py`. The daily thumbs-down count uses reactions still on answers when
the day is read. Tokens per completed goal include the day's runs under your goals, including their delegated helpers.

**Free space** (item 1938). The daemon looks at the free space of the disk of Dot's home every five minutes: below
`[store] min_free_gb` GiB (5) it tells you once (*Your Mac's disk is nearly full*, logged as `disk_space_low`), and
again only after the disk rose above it (`disk_space_recovered`). While it is low, a copy of the database that would
leave less than that free is not begun (`backup_skipped_low_space`, tried again ten minutes later; `dotx backup now`
ends with that error), and an uploaded file (`POST /api/attachments`, and `PUT /api/attachments/stream` for the length
it declares, else for the most its kind may be) is refused (507, "the disk is nearly full"), rather than either failing
half way on a full disk. Runs and the database's own small writes go on. `min_free_gb = 0` sets no floor.

**The database's version** (item 1268). The database keeps the version of its tables (SQLite's `user_version`). Every
start makes the tables it lacks and adds the columns added since, each only where it is missing, as before versions; a
change that cannot be made twice (a table dropped or renamed, data rewritten) comes with a new version. A Dot that finds
a database of an older version first copies it as above, into `<home>/backups-before-upgrade/v<version>` (the newest two
copies of each version it is upgraded from are kept, so a start that fails again and again does not fill the disk;
runs neither read nor change them, as the other copies), then brings it to its own
version in one transaction with the new version, so that a start cut off part way leaves the database as it was and the
next start does it all; the daemon and a `dotx` command starting at once take turns. The first start after such an
upgrade takes longer by the copy (a 335 MB database: about 3 s, a 62 MB copy), and needs room for it: a copy that
cannot be made stops the start and says so, with the free space. A database of a later version, written by a newer
Dot, is refused with "the database was written by a newer version of Dot: update Dot to open it" before anything is
written to it, by a Dot from item 1268 on (an older one does not read the version). To go back from an upgrade,
restore that copy as above with the newer Dot, then install the older one before the daemon starts again: a Dot from
before item 4262 opens no Zstandard copy. What was written since the upgrade is not in it.

The version 11 upgrade (item 2988) adds indexes so Dot spends less time looking up chats, schedules, and open asks.
It keeps every row; the first start makes the usual copy before building the indexes.

Logs are structured and go to `~/Library/Logs/Dot/dotx.log` (another folder with `DOT_LOG_DIR`: `dotx service status`
names the one in use); at 10 MB it is moved to
`dotx.log.1` (the one before is dropped) and a new one is started (two processes that find it full together take
turns). A thread of the process writes the lines, in the order they were logged, so a disk slow to take one holds no
run and no screen; the lines still waiting are written before the process exits (a process killed outright loses them).
A value filled into a page or given on a card is masked in every field of a line as the line is written (item 3776;
see [Secrets](safety.md)); the event's name, its level, its time and the name of a `dotx` command are Dot's own words and are written as they are.
A line the disk will not take is dropped, never raised into the code that logs, and so is one that finds 100,000 lines
still waiting; the next line that is written says how many were lost (`log_lines_dropped`). The output of the launchd job goes to
`daemon.out.log` and `daemon.err.log` in the same directory, and the stderr of each MCP server to `mcp-<name>.log`.
A `dotx` command that ends with an error, the daemon's start included (a configuration it refuses, a daemon already
running, an address taken), writes a `command_failed` event to `dotx.log` too, with the command and the error;
`dotx service status` and `dotx service install` read it back (see [Daemon](daemon.md)).
Every `dotx` command but `daemon` also writes one `cli_command_ran` line when it ends (item 2620), at level `info`:
the command's name, its exit code, its seconds and, when an exception makes it fail, the error's class. A successful
exit, including `SystemExit(0)`, has no error class. Never its arguments (a goal or a path) nor the error's message.
`dotx stats` counts them (see [Releasing and measuring the agent](operations.md#measuring-the-agent)).
