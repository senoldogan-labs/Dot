# Problems Dot notices

Dot keeps a book of what its own record shows going wrong again and again, and tells you when a problem has been seen
often enough to be worth your reading (items 919-921). It fixes nothing: the book says what broke, and what to do about
it is yours. Until item 2727 a nightly session of Claude Code also fixed the first problem of the book and opened a pull
request; that agent is gone (it cost about 25 USD for 35 sessions, of which 11 were merged and 20 declined), and the
book and its report stay.

Settings › Problems shows the book: when the daily look is (or *Off*), when it last looked, the open problems, the most
seen first (a few shown and the rest a click away, each with its newest lines of evidence), and the ones an earlier
night fixed or let go folded under *Earlier*. **Look now** looks at the record at once. `GET /api/repair` gives the book
and `POST /api/repair/look` makes a look and gives it again (409 with no scheduler; a look that fails is logged and
answered as a failure). A problem's placeholders read as words (item 932).

## The look

Each night at `[repair] time` (in `[scheduler] timezone`; `"off"` leaves **Look now** alone) Dot reads its record since
the last look (the week before, the first time) into the book (kv `repair.book`). A night whose time passed while
Dot was off is caught up once when Dot starts again (item 3286), and older nights that collapse into that look are
logged as missed. For each problem that is now
open and has been seen `least_seen` times (2) or more but was not before, tells you by the push, the page and iMessage:
*Dot noticed a problem of its own*, with the first few problems' words and how many more. A problem seen again after it
was told says nothing new.

## The book of problems

These count as a problem:

- **A tool error seen in several runs.** A tool that failed with the same error, counted once a run. An error of a
  step that read outside content (a page, a mail, an MCP answer) keeps Dot's own first sentence alone, with quoted
  words, paths and addresses taken out, as its title and evidence: what follows may quote the page (item 983).
- **A progress watchdog alert.** Grouped by its pattern and detail.
- **An error in the daemon's log.** A line of level `error` or `critical` in `dotx.log` or the log before it
  (`dotx.log.1`), grouped by its event. The look's own events (`repair_…`) are never read as problems.

- **A fault a run told of itself** (item 4379). A run that meets a fault of Dot's own notes it with the tool
  `report_fault` and goes on: a tool that failed or gave a wrong result, one it needed and does not have, or you
  correcting how Dot asked, waited or worked. The problem's words are the tool's name and which of these it was; what
  the run said of it stands in the evidence alone, marked when the run had read outside content.
- **What you had to put up with** (item 4379), which is an error of nothing and so was in no record before: three cards
  of one kind or more in one run (a payment, a question and a password are asked each time and do not count), a wait of
  ten minutes or more that you had to end, and an answer that asks for a password, a key or a code in words though no
  card was opened for it. The book keeps the fact, never the answer's words.

Some failures do not count, because they are the run's own doing, the world's, or your decision:

- An approval refused or expired, and a step kept for your yes or for you to do (its result opens with "Nothing was
  done:", item 972).
- A tool in use by another run.
- A page that is not there, or a host name that does not resolve (most often an address the model guessed; the first
  night's session found it, item 932). This takes every such failure of the DNS, a resolver down for a while among
  them: one would show in the runs it stopped, not as a defect of Dot's code.
- A command, a script or an AppleScript the model wrote that failed.
- A text that did not appear on a page.
- An edit whose text was not in the file.
- A run that ended *failed*. Its result is the model's own prose. On the owner's Mac (2026-11-02), every such run of the
  week had ended on a step the owner had not approved.
- A run your Claude plan's usage limit ended: the daemon logs its `run failed` line as a warning, not an error, since
  the plan's window is no defect of Dot's (item 1762).
- A run whose message the model's provider declined (Anthropic's safeguards flagged it): its `run failed` line is a
  warning too, since the provider's word on the task is no defect of Dot's; the run's page says to change the model or
  the task (item 2226).

Two sightings of one defect are one problem. Dot compares the words with ids, numbers, quoted words, paths and addresses
taken out. A problem keeps its newest five lines of evidence; its words and evidence are masked of the secrets Dot
holds before its title is made, as a title's numbers are written `<n>` (item 943). A problem a night of items 919-2726
fixed that is seen again by the code that holds its fix (a daemon that began after it was fixed, seen after that) opens
again: the fix did not hold. One let go stays let go. The book keeps 200 problems at most.

The book also keeps what those nights recorded of a problem (its status, tries, pull request and note), so that a book
they wrote still loads; nothing writes them now, and a problem they left *being fixed* or *waiting for you* counts as
open. Their other keys (`repair.sessions`, `repair.worker`, `repair.live`, `repair.fast_mode`, `repair.limit`,
`repair.opening_pr`, `repair.night_at`) stay in the store unread.

## Settings

```toml
[repair]
time = "05:30"        # each night, in [scheduler] timezone; "off" leaves Look now alone
least_seen = 2        # times a problem was seen before you are told
```

The keys of the agent (`repo`, `claude`, `sessions_per_day`, `rounds`, `leave_room`, `session_minutes`,
`checks_minutes`, `merge`) are ignored if a `config.toml` still has them; the daemon's log says so once.
