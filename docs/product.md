# Product principles

What a change to Dot is judged by. [Design principles](design.md) cover how it looks, the
[threat model](threat-model.md) what it protects, and [Development](development.md) how it lands.

## The iPhone is where Dot is used, the Mac does the work

- Dot Next, the iPhone app, is where a person gives work, follows it, answers and changes settings. The Mac runs the
  tools and the schedules and calls the models ([Project overview](overview.md)). `dotx` also works from a terminal.
- What cannot be done from the phone is a bug. The exceptions are what the daemon refuses a phone's key on purpose
  and what macOS takes only at the Mac ([Phone](phone.md)).
- Add no new Mac window and no web interface. [Dot Pair](phone.md#dot-pair-the-macs-pairing-window-item-3137) is the
  Mac's window.

## Dot does the work

- Dot does what it was asked, checks that it holds and goes on. A task run that never looks at what it changed does
  not end as done; a chat turn is not held to this ([How a run works](runs.md#how-a-run-works)).
- In `yolo` and in free mode nothing asks but a payment and, in a run started by voice, a message, a post, a release or
  a deletion that no **Always allow** of the owner's covers ([the freedom contract](freedom.md#the-guarantee)).
- A payment waits for the owner's yes in every mode. No model and no rule answers it.
- The packaged default is `approvals = "ask"` with free mode off: what the policy raises waits for the owner, what it
  refuses is refused, and the rest runs ([Autonomy](autonomy.md)).
- In `yolo` and free mode a new question or a new refusal is a regression.
  [The mode table](freedom.md#what-each-flag-does-in-each-way-a-run-stands) holds what each mode answers, and a change
  that moves a cell changes the owner's contract.

## Finished means seen working

- A merge or a passing test is not the end. Open the screen or run the feature and see it work; the
  [run-dot-next skill](https://github.com/senoldogann/Dot/blob/main/.claude/skills/run-dot-next/SKILL.md) does that for
  an iPhone screen.
- A feature counts as proven only by real use or a live check, not by code and tests ([Maturity](maturity.md)).
- A page under `docs/` says what Dot does now. A change in what Dot does changes its page.

## Speed is a feature, slowness is a bug

- A wait a change adds to a run or a screen needs a reason. In `yolo` and free mode no step waits for the owner beyond
  the asks above ([Freedom](freedom.md#the-guarantee)).
- Measure instead of guessing: [Development](development.md) has the harness that times real browser and Mac work.

## Nothing hides an error

- No catch-all, no silent default and no fallback that hides a failure. Fix the cause, not the symptom
  ([REVIEW.md](https://github.com/senoldogann/Dot/blob/main/REVIEW.md)).
- An error says what failed and what to do next.

## Only what was asked for

- Add no feature, setting or screen nobody asked for.
- A feature that is removed takes its code, its docs and its tests with it.

## Words are the owner's, gates are code

- The prompt's rule sections are the owner's to rewrite, from the Mac or a paired phone, safety sections included
  ([How a run works](runs.md#how-a-run-works)).
- The gates in code hold whatever a prompt says: approvals, the vault and the secret guards are not prompt text.
