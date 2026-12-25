# Maturity

Which of Dot's features were last proven to work on the owner's real Mac, when, and how (item 1857). Code that exists
and tests that pass are not proof here: a row is proven only by a real run of the owner's own Dot that used the feature
and succeeded, or by the owner trying it, or by a live check on the owner's Mac with a Dot of its own (a throwaway home)
fed something real, such as a file that changed, which its How says. A row with no such proof says **unproven**, with
what is known.

**Experimental (Deneysel).** Every feature whose row says unproven is experimental and labelled so on its row, on its page
under `docs/` and in Dot Next, with `ExperimentalBadge`, where the owner switches it on, connects it or sees its card,
which no test checks yet (`tests/unit/test_maturity_experimental.py` checks the row and the page together). None is removed or hidden.

## What is proven

Proven by a real run on the owner's Mac, each with its date and evidence in the table below: chats and tasks, schedules,
watcher checks, the watchers of mail and calendar, Dot's own initiative, helpers
and teams of agents, the pre-push review, runs on the Claude plan, OpenCode Go, the Anthropic API and Antigravity, shell
and files, terminal sessions, Dot's Chrome and its vault logins, web search, mail and calendar, memory, the Mac's
desktop, `code_run`, `watch_video`, dollar estimates, and the iPhone's calendar read through Dot
Next.

**Experimental (Deneysel):** every feature whose row in the table below says unproven. The table is the only list:
this page names no experimental feature in prose, so removing one edits only its own table row and removal changes
stop conflicting with each other here (item 3470).
Proven but with gaps a row names: the watchers' GitHub kind and
run action, the iPhone's location.

**The limit is 30 days** (`.github/workflows/maturity.yml`, daily, never in the gate). A row that lapses is proven again
(a real run, its date and how) or turned to **unproven** with the date it was last proven: never moved forward without
a new proof. `scripts/maturity_proof.py` prints, for each row lapsing within a week, the aggregate counts and newest
dates since the day after it was last proven, read from the owner's store read-only and with no content read
(item 3976); the rows are then written from those counts, or turned unproven where a count is none.

How the rows below were seeded (2026-11-25): from the owner's Dot store, read only, since its fresh start on
2026-10-30: the runs by source and by model and how they ended, the tools' successful calls on real runs, the
schedules' last firings; and from the records under `roadmap/`. No
content of a run is copied here, only counts and dates.

<!-- maturity:start -->
| Feature | Last proven | How | Known gaps |
| --- | --- | --- | --- |
| Chats and tasks | 2026-12-23 | 335 of 418 runs ended done since 2026-11-26 | |
| Schedules | 2026-12-23 | 250 of 284 firings' runs ended done since 2026-11-26; 15 schedules fired | Several of the owner's schedules end failed on their own tasks |
| Helpers (delegate) | 2026-12-22 | 45 of 53 delegated runs ended done since 2026-11-26 |  |
| Teams of agents | 2026-12-23 | 315 of 350 team runs ended done since 2026-11-25 |  |
| The pre-push code review through Dot | 2026-12-23 | 2,547 of 2,602 review runs ended done since 2026-11-26 |  |
| Runs on the Claude plan (`claude_code`) | 2026-12-23 | 3,154 of 3,273 runs ended done since 2026-11-26 |  |
| Runs on OpenCode Go | 2026-12-23 | 120 of 168 runs ended done since 2026-11-26 |  |
| Runs on the Anthropic API | 2026-12-13 | 234 of 267 runs ended done since 2026-11-25 |  |
| Runs on Antigravity | 2026-12-19 | 8 of 11 runs ended done since 2026-11-23 |  |
| Shell and files | 2026-12-23 | 6,217 successful `shell`, 20,997 `read_file`, 1,972 `edit_file` and 781 `write_file` calls since 2026-11-26 |  |
| Terminal sessions | 2026-12-22 | 81 successful `terminal_open` calls since 2026-11-25 |  |
| Dot's Chrome (browser tools) | 2026-12-23 | 1,963 successful `browser_act`, 2,231 `browser_open`, 1,069 `browser_eval` and 134 `browser_upload` calls since 2026-11-26 |  |
| Logins from Dot's vault into the browser | 2026-12-23 | 62 successful `browser_fill_login` calls since 2026-11-26 |  |
| Web search, fetch and crawl | 2026-12-23 | 694 successful `web_search` and 2,719 `web_fetch` calls since 2026-11-26 | The crawl mode of `web_fetch` was not used since 2026-11-25, when 30 calls had worked |
| Mail and calendar | 2026-12-23 | 486 successful `mail_search` and 9 `calendar_events` calls since 2026-11-26 |  |
| Memory | 2026-12-23 | 58 successful saves and 68 searches since 2026-11-25 (the actions of `memory`) |  |
| The Mac's desktop and AppleScript | 2026-12-22 | 43 successful `desktop_screenshot` and 43 `apple_script` calls since 2026-11-24 |  |
| Python with Dot's tools (`code_run`) | 2026-12-23 | 702 successful calls since 2026-11-26 |  |
| Videos (`watch_video`) | 2026-12-18 | 23 successful calls since 2026-11-24 |  |
| Notices to the owner over iMessage | unproven | Last proven 2026-11-25, when 20 notices had been sent; none since (item 3976) | **Experimental.** The phone's notifications took their place. Messages the owner sends to Dot over iMessage are not in this record |
| Morning brief | unproven | Last proven 2026-11-09, when its schedule's last firing ended done; not proven again since (item 3133) | **Experimental.** Switched off by the owner since |
| Evening check-in | unproven | Last proven 2026-11-08, when its schedule's last firing ended done; not proven again since (item 3133) | **Experimental.** Switched off by the owner since |
| Watchers | 2026-12-03 | 4 tells by the owner's 2 mail and 2 calendar watchers, 2026-12-01 to 03 (notice runs `run_mx4r1c2c_bfd2af`, `run_mx61ja2k_195431`, `run_mx62jx6v_62c38e`, `run_mx76qvqe_4a77b4`); the calendar's came 15 minutes before its event | The GitHub kind and the run action are not on record |
| Dot's own initiative | 2026-12-03 | 11 initiative runs, 2026-12-01 to 03: 9 finished their work (`run_mx43rgxd_8f740b` the first, `run_mx774b5k_132e02` the newest search for work) and 2 ended waiting for the owner's word (`run_mx50rrqm_e52e2f`, `run_mx78as9z_495cec`); none failed | |
| The iPhone app (DotNext) | unproven | Being rewritten; not yet passed its parity list on the real phone, though paired and used daily | **Experimental** |
| Pages and chart cards shown in a DotNext chat | unproven | Fixture coverage for the inline card, the full-screen viewer and the chart cards; a simulator measure of the scroll | **Experimental**, as Dot Next is. The owner has yet to see them on the real iPhone |
| Products row, product sheet and Dot's bubble in a DotNext chat (items 2122 to 2124) | unproven | New: a fixture UI test of the row, the sheet and a question sent from it | **Experimental**, as Dot Next is. The owner has yet to see them on the real iPhone |
| The iPhone's calendars and location (`phone_calendar_events`, `phone_location`, item 2051) | 2026-12-03 | 1 successful `phone_calendar_events` call on the owner's iPhone (`run_mx7b078t_6c81e3`, done) | One call is thin proof; the location is not on record |
| The iPhone's contacts (`phone_contacts_search`, item 2621) | unproven | A throwaway daemon's search answered by the simulator's contacts | **Experimental**, as Dot Next is. Not yet used on the owner's iPhone |
| DotNext APNs and lock-screen Live Activity | unproven | The owner's phone is registered, and Apple accepted 17 Live Activity starts on 2026-12-03 (`apns_live_started` in the owner's log) | **Experimental.** That the lock screen shows them, their progress and end, and the Turkish alerts are not on record |
| A watcher's check (item 1855) | 2026-12-03 | On the owner's Mac with a throwaway Dot: a check watcher told of a real file change twice, the second by its own look | Not yet used in the owner's own Dot |
| Schedule pre-check scripts (item 1855) | unproven | No real run has used it (inventory of 2026-12-04) | **Experimental.** On 2026-12-03 a throwaway Dot kept one firing quiet and started the next after the file changed |
| Dollar estimates (item 1856) | 2026-12-03 | The owner's Dot priced 7 days of its runs from the price list it fetched on 2026-12-02 (`GET /api/usage`: about $40 on 2026-11-30), the plan's models named as on a plan | Not compared with a provider's bill |
| Proof checks (`--proof`, item 1853) | unproven | No real run has used it (inventory of 2026-12-04) | **Experimental** |
| Custom providers (`[providers.*]`, item 1949) | unproven | No real run has used it (inventory of 2026-12-04) | **Experimental** |
| Safari read and act (item 1959) | unproven | Removed unused (items 3241, 3255), back at the owner's word (item 4093); no real run has used it since | **Experimental** |
| Cua background driver (items 2007 and 2489) | unproven | No real run has used it (inventory of 2026-12-04) | **Experimental** |
| Command schedules (item 2323) | unproven | No real run has used it (inventory of 2026-12-04) | **Experimental** |
| Charts and product cards (`show_cards`, items 1967 and 2123) | unproven | No real run has used it (inventory of 2026-12-04) | **Experimental** |
| Talk to Dot (item 2652) | unproven | No real run has used it (inventory of 2026-12-04) | **Experimental** |
| Making pictures (`generate_image`, item 1969) | unproven | No real run has used it (inventory of 2026-12-04); off by default since item 3259 (`[image_generation] enabled`) | **Experimental** |
| One-time codes from Mail and Messages (`code_fetch`) | unproven | No proof on record (audit #1959, checked 2026-12-17) | **Experimental** |
| Recon (`recon`) | unproven | No proof on record (audit #1959, checked 2026-12-17) | **Experimental** |
| Security scan (`security_scan`) | unproven | No proof on record (audit #1959, checked 2026-12-17) | **Experimental** |
| Solving human checks (`browser_captcha`) | unproven | No proof on record (audit #1959, checked 2026-12-17) | **Experimental** |
| Skills (`skill`, `skill_save`) | unproven | No proof on record (audit #1959, checked 2026-12-17) | **Experimental** |
| Plugins | unproven | No proof on record (audit #1959, checked 2026-12-17) | **Experimental** |
| Pages shown in chat (`show_page`) | unproven | No proof on record (audit #1959, checked 2026-12-17) | **Experimental** |
<!-- maturity:end -->

## What Dot could not do

The rows above say what was proven to work; [IMPOSSIBLE.md](https://github.com/senoldogann/Dot/blob/main/IMPOSSIBLE.md) at the root of the repository lists the
tasks Dot was asked to do and could not (item 2484), each with the commit, roadmap item or line of these docs that
records the failure, why it failed and what would make it possible. Only a failure on record goes in it.

`dotx impossible check` runs each entry's check again, or one entry's with `--id <id>`, and prints a line per entry:
**still impossible**, **may be possible now**, **skipped** with its reason, or **failed** when its server could not be
reached (each request is tried three times; the command then exits 1). An MCP server's entry is checked without a
model and without writing anything to the service: Dot's own sign-in client opens the server with an `initialize` and
no token, follows the sign-in's metadata by GET through the MCP library's own discovery and checks, and stops before
the registration. "May be possible now" is a lead, not a proof: only a Sign in in Settings › Connect apps proves it, and
the change that adds the service takes its entry out. An entry that needs the owner, a model or a sign-in in a browser
(a Meet call) is skipped and says what it needs. `tests/smoke/test_impossible_reachable.py` (marked
`internet`) runs the check of every server against the real services.
