# Writing a change

How a change gets good, for whoever writes it. How it lands is in [Development](development.md).

The owner reads none of the code. They see whether Dot does what they asked, whether something else broke, and how long
it took. A change is good when its cause was found, nothing else moved, and another person can check it in ten minutes.

## 1. Before the first line

- Say in one sentence what the owner will see that they do not see now, and which of the [goals](goals.md) it moves.
  Without that sentence, ask first.
- Read the whole function, everyone who calls it (`rg`), and the item its comments name (`roadmap/<n>.md`,
  `git log -S '<words>'`). Most lines that look odd here were put there by a report. Know which before one goes.
- A brief, a finding and a review are claims. Check each in today's `origin/main`. One that does not hold is a result:
  say so with the line that shows it, and stop there.
- Look for the same work: open pull requests, the board, `rg <path> roadmap/`.

## 2. The failing test first, and seldom another

- Write the test that shows the fault, run it, and keep its failing line. A fault you cannot make fail is one you have
  not found: go back to reading.
- Look where the fault lives, as the owner meets it. The first test of item 4031 read a browser's start switches, while
  what it guarded against came in later, over the connection: it would have stayed green for ever.
- Wait for the event itself, never for a number of seconds.
- That one is often all. Each further test is run, read and kept true by every later change, so it earns its place only by
  a mistake in our code that it alone would notice: name that mistake first, and look whether a test that is there
  notices it already (`rg <the function> tests/`). An assertion or a row there is better than a new test, and no test is
  better than one nobody would miss.
- Not worth writing: a test that cannot fail; that says a constant, a type, a sentence or the lines of a workflow again;
  that tries a library; that checks that something removed is still gone; a row beside five that take the same branch.
  A change of comments, words, layout or docs gets none. "No new test, because" is a good line of a hand-over. Items
  4239 and 4489 took a thousand such tests out.
- A test that starts Dot, a process or a screen is for the story no unit test can tell. Over two seconds, it holds up
  everybody: look for what it waits on.
- A test that failed and then passed at the same commit is mended that day, or deleted. `tests/quarantine.toml` is only
  for one that guards money, a secret, an approval or a lost message while its mending is under way.
- When the change is done, take its sources out once (`git diff origin/main -- <the changed sources> > <file>`,
  `git apply -R <file>`), and the test must fail for the reason you fix, not for a missing name. Then put them back.

## 3. The smallest change that removes the cause

- Fix it where it is made, not at each place where it shows.
- Delete before you add. Try the change without the new class, the new option and the helper used once.
- A caller says what it means: no default parameter values, no flag that picks a behaviour (write two functions), no
  `getattr(x, "y", None)`, no `or` that hides a missing value.

  ```python
  # An example. A caller that forgets the chat says nothing, and the owner's note is lost.
  async def tell_saved(file, chat=None): ...

  # The one caller that has no chat says so.
  async def tell_saved(file: SavedFile, chat: Chat | None) -> None: ...
  ```

- After each `await`, ask what may have changed: the run was stopped, the tab closed, a second caller came in. What is
  begun is ended in `finally`. No lock is held over a call to the network or to a page.
- A limit, a list of words and a pattern each cut something honest too. Find the honest case nearest to the edge and
  put it in the test.
- An error says what was tried, what came back and what to do next. Nothing is swallowed, and nothing falls back in
  silence.
- Half-way through, compare the size with what was asked. Over 400 changed lines without tests, or an idea the brief
  does not name: ask first.

## 4. Many helpers, one author

Helpers make you faster at reading and at breaking. They do not decide.

- **Readers**, many at once, before any code. One question each: who calls this, where is this state shown, which
  sentence in `docs/` speaks of it, which item made it so. Each answers with `file:line` and the line itself.
- **One builder for each file.** Two never write in the same file. What passes between them (names, types, who tells
  whom) is written down before they start.
- **Breakers**, after the code. They get the goal and the diff, not your reasons, and one question each:
    - wrong, empty, huge and repeated input;
    - stopped half-way, two at once, a restart in the middle;
    - what a web page, a mail or a file written by someone else can make of it; payments, secrets, permissions;
    - which other feature reads what changed here;
    - each sentence in the diff: is it true in the code;
    - what can be left out.
- A breaker brings a failing test or a trace with line numbers, or says that it found nothing. You check each finding in
  the code yourself. What has no failing example is an opinion.
- Go round again until a round brings nothing new, then stop.

## 5. Read it as the reviewer will

- `git diff origin/main...HEAD`, line by line. Does each line serve the sentence of step 1?
- Search `docs/`, the tool texts, the phone's strings and the item's record for the old words. A sentence that was true
  before the change is the fault found most often in review here.
- A comment says why, in a line or two, and only what the code cannot say.
- Rebase on today's `origin/main`, and run the guards and your tests once after the last edit.

## 6. Hand it over

```text
Cause: what was wrong and why, src/dotagent/x.py:120
Change: what is different now, in a sentence or two
Fails without it: test_x.py::test_y -> the failing line, copied
Passes with it: the command, and its last line, copied
Not run: what, and why
Not sure of: what
Also touches: the other features that read what changed
```

- "Should pass" is no result. "Not run, because" is a good one: somebody then runs it. Two tests of item 4048 were
  handed over as passing and could never pass; finding that out took longer than the fix.
- What you are not sure of goes first when it matters most.

## 7. Get better

- After each review, write the rule it teaches in one line of your own notes, and read those lines before the next
  hand-over. A finding is worth its time once.
- Say when a brief is wrong or a smaller way exists, with the way you would go.
