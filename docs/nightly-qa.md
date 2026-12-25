# Nightly QA

What the day's merges may have broken in Dot's browser tools, the phone and the whole product is looked for at night, by
two things together:

- the night's suites: `browser.yml` (every browser test) and `ios.yml` (the iPhone's engine, build and UI tests). A red
  run keeps its fix item ("<workflow> is red on main").
- one agent, working a checklist of everything that must be tried, ticking each entry it has tried, and filing what it
  finds.

## How a night runs

1. The agent makes a throw-away checkout of `origin/main` (`git worktree add`), and a throw-away home: `DOT_HOME`,
   `DOT_LOG_DIR` and `DOT_CHROME_DIR` point at fresh `mktemp -d` folders, and the daemon listens on a free port. It never
   touches the Dot that runs on the Mac, its home or its vault, and never runs `security`.
2. It copies the checklist below into the night's report, `nightly-qa/<date>.md` in the owner's Dot workspace, and
   works down it. An entry is ticked `[x]` only after it was tried on the real thing and passed; a failed entry gets
   `[!]` and a line saying what happened; one that could not be tried (no model, no device) stays `[ ]` with the
   reason, so the next night's list is corrected, not guessed.
3. It reads the night's suites on main with `gh run list --branch main` and sorts each failed test: **flaky** (the same
   test passed at the same commit, or it is in `tests/quarantine.toml`), **broken by a merge** (it passes at an older
   commit of main: say which, by bisecting the day's merges), or **old** (it fails the same way a week ago).
4. Every confirmed finding becomes a GitHub issue labelled `nightly-qa`, titled `Nightly <date>: <what broke>`, with the
   steps, what was expected, what happened, the commit it first showed at and the severity (**blocks use**, **wrong
   result**, **rough edge**). A finding that already has an open issue gets a comment, not a second issue.
5. The morning summary is the report's top: how many entries ticked, failed and not tried, the red suites, the new
   issues, in that order. The lead takes the issues into the plan, highest severity first; the agent fixes nothing and
   merges nothing.

## The checklist

Each entry is one thing to try and what makes it pass.

**Chat and runs**

- [ ] 1. A message makes a run; the answer streams and ends; the chat shows it once after the app is opened again.
- [ ] 2. A second message sent while a run works is queued, shown as queued, and is answered after the first ends.
- [ ] 3. Stop ends the run, the chat says it was stopped, and **Continue** resumes it.
- [ ] 4. A daemon restart during a run leaves the run resumable or ended with a reason, never "running".
- [ ] 5. A question card is answered while the run works; the run reads the answer.
- [ ] 6. A question card left open when the run ends: the run ends as waiting, and the answer, given later, starts a run that continues from it.
- [ ] 7. A long answer, a code block, a table and a chart render in Dot Next.
- [ ] 8. Two chats work at once and neither shows the other's steps.

**Tools and safety**

- [ ] 9. Every tool group lists its tools; a hidden tool called blind goes through the same approval.
- [ ] 10. A tool call with invalid arguments says "Nothing was run" and the model repairs it in one step.
- [ ] 11. An approval ask shows its action, is answered, and an answer after the run ended changes nothing.
- [ ] 12. A file the policy protects is refused with the reason, in every mode.
- [ ] 13. The terminal tool runs a command, shows its output and is stopped by Stop.
- [ ] 14. A payment is never made without the owner's proof.

**Bots, groups and helpers**

- [ ] 15. A new bot answers in its role; renaming it keeps its chats and work.
- [ ] 16. A group chat: the lead asks two bots; each answers once; the lead summarizes.
- [ ] 17. A work order is assigned, reported, returned once and approved.
- [ ] 18. A delegated helper's report reaches the chat once, with the helper's name.
- [ ] 19. The hop limit stops a bot-to-bot loop and says so.
- [ ] 20. Deleting a bot with a run at work is refused; deleting an idle one clears its orders.
- [ ] 21. The bots and group chats stand in one list: pinned, then working or unread, then by activity.

**Memory, schedules and proactive work**

- [ ] 22. A note is saved, found by search and listed in Memory.
- [ ] 23. A schedule runs at its time (set it a minute ahead), shows its run and its result.
- [ ] 24. A watcher fires on its event once.
- [ ] 25. The morning brief builds without an error.

**Browser and computer use**

- [ ] 26. The browser tool opens a page, reads it, clicks and types in a form, and a saved site action replays.
- [ ] 27. The sign-in and secret-field cards hand over a value without logging it.
- [ ] 28. The screenshot and computer-use tools work on a throw-away app window.

**Channels, phone and voice**

- [ ] 29. A message through each configured channel (Telegram, iMessage) reaches a run and the answer returns.
- [ ] 30. The phone pairs with the daemon, lists the chats, opens one, sends a message and shows the answer.
- [ ] 31. The phone's live line, helpers sheet and Chats sheet show the same state as the daemon's API.
- [ ] 32. Talk starts, hears, answers aloud and stops; a silent session says where it stopped.

**The phone's screens**

- [ ] 33. Every Settings page of Dot Next opens without an error and saves one change that is still there after the app
  is opened again.
- [ ] 34. The Access, Permissions, Scheduled tasks and Agents pages load with data and with none.
- [ ] 35. The chat list's search, Pinned and Needs you heads and Working rows follow a chat through its states.
- [ ] 36. Turkish and English: Dot Next switched to Turkish shows no English string that has a catalogue entry.

**Install, update and recovery**

- [ ] 37. A fresh home starts, runs setup and answers a first message.
- [ ] 38. An old stored home (copy of last release's) loads after the update without data lost.
- [ ] 39. `dotx doctor` reports no problem on the fresh home.
- [ ] 40. The release build's docs site builds (`mkdocs build --strict`).

## Keeping the list true

An entry that can never be tried (the thing is gone) is deleted in a pull request; an entry the agent could not try
twice in a row for the same reason gets a fix item for its setup. A bug found by hand goes in as a new entry once it is
fixed, so it is tried every night.
