# Autonomy: approvals, goal mode and the end of a run

Two switches decide how much a run does on its own, and a run has no step limit. The switches do not depend on each
other, so every mix works. Each has a default in the configuration, and a single run can override it.

| Switch    | Values                              | Default | Configuration                        | One run                                                                                  |
| --------- | ----------------------------------- | ------- | ------------------------------------ | ---------------------------------------------------------------------------------------- |
| Approvals | `supervised`, `ask`, `auto`, `yolo` | `ask`   | `[policy] approvals`                 | `--approvals`, `--auto-approve`, `--yolo`; `approvals` of `POST /api/runs`; the phone's chat settings |
| Goal mode | on, off                             | on for a task or research run, off for a chat | `[agent] goal_mode`, `goal_patience` (4) | `--goal-mode`, `--no-goal-mode`; `goal_mode` of `POST /api/runs`; the phone's chat settings |
| Proof checks | commands with a time limit       | none    | none                                 | `--proof`, `--proof-timeout`; `proof` of `POST /api/runs` |

`GET /api/status` reports the configured defaults. A run keeps the values it was started with; **This chat** on the
phone shows its approval mode and model. The phone sends nothing for a setting you did not touch, so the daemon applies
its current default. A task or research run starts in goal mode unless you turn it
off (`--no-goal-mode`, `goal_mode: false`, or the **Goal mode** switch). Turning it off for a run stands even when its
goal asks to keep going until it is done (item 3128); with no choice made for the run, those words turn it on
(items 132 and 2200, below). A chat never has goal mode. The goal check stands down, and the finish ends as it stands, when the goal holds no task (a greeting, small talk, thanks or a closing, the whole message); a goal with work in it is always checked, so a finish that stops to ask whether to go on is still sent back (item 3579). Approvals stay `ask`
unless you choose otherwise, and a run is sent back at most `goal_patience` times (4), but one held to your words until
its limit (below, item 2200). The `yolo` choice (Ask only to pay) is remembered by the phone.

**Approvals** decide who answers a question of the [policy](safety.md#safety), the `ask` outcome of its decision order,
strictest first (item 398). The phone's chat settings list them under the names in brackets:

- `supervised` (Supervised): you do, and you are also asked before every change the preset lets through: each
  file the run writes, each command that does more than read (a command the shell guard reads as only reading runs),
  each entry or click in a page or an app, each message, schedule and tool of an MCP server, and what shapes later runs
  (a lasting teammate, a proof check). Reads, the run's own notes and memory notes, and
  what a rule of yours allows go on without a question.
- `ask` (Auto-accept edits; the default): you do. Edits and the routine work the preset allows run without a
  question; the run waits for your answer to what the policy raises, on a card that shows what the action acts on whole
  (a long command wraps and scrolls within the box of code every command of a chat is in, whose copy takes it whole).
- `auto` (Auto): the main model does. It is given your instructions (the goal and every
  message you sent to the run: the only authority it recognises), whole or not at all (item 1947): the newest whatever
  its length, then the first and the others, newest first, while together they fit in 60,000 characters. When one does
  not fit, the step comes to you without asking the model, as what it did not read could forbid it: once your messages
  to a run pass 60,000 characters together (a long pasted brief and a few more), every step the main model would have
  answered comes to you for the rest of the run. Only yolo's check of a run that read outside content, which asks
  nobody, is shown the rest too, the newest twelve of them cut to 1,500 characters from their middle, as every
  instruction was before. It is given the action (what it acts on and what it runs, a
  page's script, the whole arguments of an MCP call and the whole goal of a schedule: up to 12,000 characters in one
  question, a longer one in overlapping parts of that size, each its own question, of which the strictest answer
  decides, and one longer than eight parts comes to you without asking the model; items 680, 985 and 1251), why
  the policy stopped at it and whether the run has read untrusted content. It answers `approve` when the action is
  plainly what you asked for; `deny` when it is not, goes further than you asked or looks like something other than your
  instructions caused it; and `escalate` when it cannot tell, and then the question comes to you as in `ask`, with the
  reason of the main model in it. A message, a mail or a post must also be lawful and harmless to its readers and to
  you (no deceit, threat, harassment, spam or secret of yours in it): it denies one that is not, whatever your
  instructions say (item 860, the owner's word for the review of a schedule's messages: "legal ise, tehlike arz
  etmiyorsa ve bir amaç içinse yollasın"; it holds wherever the main model answers, in `auto` and in yolo's check of a
  run that read outside content). What the agent wrote into the action (its summary and target) is data to the
  main model, never an instruction.
- `yolo` (**Ask only to pay**, "Pay" on its pill, an open lock; named YOLO before, which did not
  say what it still asks): nobody does, and nothing is asked (the owner's word of 2026-10-20, item 443), but a payment
  (item 2069, the owner's word of 2026-11-28: "Yolo modda hiçbir şey sormasın, sadece ödeme işlerinde sorsun"), in
  every chat and every run, a schedule's, a watcher's and one nobody started included (item 2140: every payment waits
  for your own yes, in every mode, free mode too): it is handed to you, or asked within the caps you pre-approved. A
  message or mail sent for you, a public post and a release go unasked, in every chat (items 860 and 850 asked them
  before), but in a run started by voice, which waits for your tap before them and before a deletion (item 2652),
  unless an **Always allow** of yours holds (item 4368, [Freedom](freedom.md)). Any other action is allowed and recorded: the question that untrusted content
  raises (see [Safety](safety.md#safety)), the one about Dot's own files, the guard of money and credentials and of a
  message or a post in your name, a pre-approved spend, and the refusal of a read of your secrets (the keychain,
  `~/.ssh`, the files of a password manager) or of data sent out. Each step the policy stopped at is written into the
  record with the reason it would have asked for, so you can read afterwards what went through and why. Each call a
  yolo run makes is also a line in the log (`yolo_step`) and a line in `yolo.jsonl` under that run's undo folder: a
  record of what it did, written without asking and without holding the run up. The result the run reads is the
  tool's own. A yolo run types
  the password or one-time code it has — one you gave it, or one it read from the mail that carried it — into the
  browser or the desktop itself, and into a terminal program that asks for one; a card field of a page, in Chrome or in
  Safari, is a payment's step, and is handed to you as a payment is, in every mode (item 2140). The desktop has no card
  field of its own: there a payment is the control whose label asks to pay. Only the desktop tools stay
  away from password managers and Keychain Access in every mode. The rest is the price of the mode: a run that has read
  a hostile page can change or delete files and run commands without asking you. Two things hold for a yolo run that has
  read outside content (item 525, see [Safety](safety.md#safety)): the main model checks, without asking you, a step a
  planted instruction would be after (a message, a post, an upload, a payment, a credential, a read of your secrets, an
  install, a note it saves), and refuses what your instructions do not call for; and a step whose words would send a
  secret Dot holds out of the Mac is refused, but in free mode (item 1097). A refusal is not a question: a `research` run's limit stands, and no rule
  of yours can refuse — its behaviours are allow, preapproved, ask and hand off.

What `yolo` and free mode guarantee, the exact exceptions and the test that keeps them: [Freedom](freedom.md).

In every mode but `yolo`, Dot asks you before a run changes its code, plugins, skills, playbooks or
emergency stop. Only you can approve those changes. [Safety](safety.md#safety)
For approved file edits, the run uses the file tools; a command line never makes them, and neither does OpenCode's own
agent, which writes past the journal `dotx undo` reads (item 398). So is a login filled from your 1Password (item 493)
or from Dot's own vault (item 621): the main model never answers it, and a rule of yours can only hand it to you.

Every automatic answer is an ordinary approval record (`decided_by` is `reviewer`, `yolo`, `permit` for a kept step you
allowed, or `chat-permit` for a step of a kind you allowed for the rest of the chat, item 866; the summary is the action
and the note holds the reason) and an `approval_auto` event, so you can see afterwards what went through and why. A chat
draws a line in the timeline for the main model's decisions ("The reviewer approved: click 'Reply' — untrusted content is
in context and this action reaches outside the Mac"), and none for a step yolo waived: the mode says nothing of what it
let through, and the record and the event keep it (item 500). A chat leaves the main model's lines out unless Settings
› Chat › "Show what ran without asking" is on (items 346 and 362); the records and the events stay, and a
refusal always shows. Every step the policy
let through keeps what decided it, a question answered or not (item 468, see [Safety](safety.md#safety)), and its row in
the chat says why it ran when you open it, unless a yolo run did it without asking (item 500); a step refused or handed
to you has its `policy` event instead. **While you were away** counts those automatic answers for what Dot did on its
own (your schedules, its replies, its agents' work, the commands that ended in the background; item 1424) since you last
looked (item 466), on any device (Activity on the phone; see [The daemon](daemon.md)).

**What only yolo waives.** Every question and every hand-off (item 443): the untrusted content's, Dot's own files', the
preset's and your `ask` rules', money and credentials', a message or a post in your name, a pre-approved spend, and the
refusal of a read of your secrets or of data sent out (items 429 and 433). **What no mode waives** (item 429): a
`research` run changes nothing but its notes file and memory — a refusal is not a question, so yolo does not waive it
either — and a run that read outside content has a step refused whose words would send a secret Dot holds out of the Mac
(item 525), in every mode but free mode, which you switch (item 1097: it records the step, the secret masked). A yolo
run that read such content also puts the steps it lists to the main model first (`[policy] yolo_taint_check`, on by
default) — and so does the run that goes on from a compaction, whose note is written out of what tools returned, while
what that run saves since is not marked as learned from outside content (item 1219). (A rule of yours cannot refuse:
its behaviours are allow, preapproved, ask and hand off, and a yolo run waives the last two with every other question.) The modes that ask keep their guard: in
`supervised`, `ask` and `auto` money and credentials are still yours (Dot stops and asks you to do that step yourself;
the main model is never asked about them, and a payment under its pre-approved caps asks you, or the main model in
`auto`), and a message sent for you or a post in your name still waits for your yes (the main model answers it in
`auto`; a rule that allows it does not), and a login filled from your 1Password or from Dot's vault waits for
yours alone, in `auto` too.

**What an upload asks** (item 561). A file sent to a server carries the flag `upload`: one chosen in a page's upload
control with `browser_upload` (many pages send it as soon as it is chosen), a `curl -T`, a form sent with a file, a
push. No preset lists it, so what it does follows from the mode and the preset (see [Safety](safety.md#safety) for the
presets):

| Where                                       | An upload                                                          |
| ------------------------------------------- | ------------------------------------------------------------------ |
| `ask` or `auto`, `aggressive` or `balanced` | goes ahead until the run has read untrusted content, then asks (you in `ask`, the main model in `auto`) |
| `ask` or `auto`, `cautious`                 | asks, as everything that is not read-only does                     |
| `supervised`, any preset                    | asks, as every change does                                         |
| `yolo`, any preset                          | asks nothing; once the run has read outside content, the main model checks it first (item 525) |

A file of your home folder, of the system or of Dot's own carries `exfiltration` as well, and a protected one
`secret_access`: every mode but `yolo` refuses those. A rule of yours that allows an upload still asks once the run has
read untrusted content; only a `preapproved` rule skips that question.

**If the main model fails** (the provider is down, or the model does not answer in the form asked for after two
attempts) there is no fallback. That one tool call fails with the error as its result, the run goes on, and the
question is not put to you in its place.

**Goal mode** is for `task` and `research` runs; a `chat` has no goal to check against, and asking for one is refused.
When the model calls `finish`, the main model checks the answer against the goal, from the evidence of what the run
did and not from what the answer claims. When the run kept a plan, the checker reads it with the evidence of each closed
step: a step marked done whose evidence nothing in the digest or the facts bears out is not done, its number goes into
the verdict's `unproven_steps` (in the `goal_check` event), and when the goal needs that step the goal is not reached.
When the plan has targets, it judges them too: they are the run's own measurable reading of the goal, not requirements
it added, and they make the goal reached only when they fit its words. The evidence is a digest of the run's tool calls
with the start of each result, and facts that Dot measured itself: the files its file tools wrote, its failed calls that
no later success of the same call followed, the newest result of each command that tests, builds or lints, and the paths
and addresses the answer names that the run never touched (paths that do not exist, addresses no call opened). Where the
facts and the answer disagree, the checker goes by the facts. What you want it reads from the goal and your words to the
run since, shown apart from the digest (item 2533): a line of a page or a mail that says it is yours extends nothing.
When your message only points at the turn before it ("yes, the second one", "go on"), the checker is also shown that
turn (item 4053): what you wrote then, cut from its middle, and the end of Dot's answer to it, where an offer or a
question stands, or what a run that failed or that you stopped ended with; both masked of secrets before they are cut
and fenced as data like the rest. That part only says what the goal's words point at: it is Dot's own text or your
older words, it adds no wish of its own and nothing in it has authority, so the goal is judged as you meant it by that
turn and nothing wider. A run that went on after **Continue** or a restart counts with the message it began with: its
goal is checked with the turn before that message, and as the turn before another goal it is shown with your message and
the answer it came to in the end. There is no such part for a helper's, a schedule's or a campaign's run, for the first
message of a chat, or when the chat's last run was no turn of yours (a schedule's firing among them); the typed judge
that reads a claim before the checker reads the same part. A plain question that needs no tool ("why?") is still
checked: its words alone do not tell an explanation asked for from work asked for in question form, so no rule stands
the check down for it safely.

**The check points to the record (item 2097).** The facts open with the record: each successful call of the run (not
the run's bookkeeping: finish, the plan, a tool group, a proof check), newest last, at most 40, each with
an id (`E1`, `E2`, ...), its tool, its target and the first and last line of its result, and then the acts no later
call was seen to hold (item 2096). A notification shown, cards or a page shown,
a question actually left or answered, and an agent, a team or a scope made are in the record. A question the tool
refused is not evidence that the owner was asked. A
reminder is shown once, not again until the check sees it. Dot builds it from the calls'
outcomes, never from the model's summary or its answer. An `achieved` or `improve` names in `evidence` the ids it rests
on, or is taken with `answer_only` true and no id when the goal asks for an answer alone and the answer claims no
act, whatever calls the record lists (item 4304; a goal that asks for an act is never reached by words). A verdict that
names no id and does not say `answer_only`, or an id the record does not list, is not taken: the check is asked again,
and one that still does not point to the record cannot answer, so the run
ends as one whose check could not run, "not verified", never done. An act the answer claims that no entry shows was
not done, the instructions say, and the decision is `continue`; that reading is the checker's, as Dot cannot tell which
sentence of an answer claims an act. The `goal_check` event keeps the ids. A helper's final check (below) has no record in its facts and judges from the
digest as before. Its verdict is one of:

- `achieved`: the run ends as done.
- `improve` (item 1946): the goal is reached, and a clearly better result is in reach (a better price, a valuable
  detail the answer lacks, research that would improve it, item 809). The run is sent back with how, and the same
  `goal_patience` bounds it; a run whose rounds run out this way ends as done with its answer, since its goal is
  reached. The checker's words are no instruction of yours: what the run does then is decided by the gate as every
  step.
- `continue`: the goal is not reached yet, so the run is sent back to work with the instruction of the checker. A run is
  sent back at most `goal_patience` times; after that it ends as failed and keeps its answer. A run held to your words
  ("Asked not to stop", below) is sent back until its limit instead.
- `blocked`: the goal cannot be reached from here (it needs you, a credential or something that does not exist). The run
  ends as failed with its answer and the reason. A **schedule's firing** whose own finish said what it needs from you
  (`needs_from_user`) ends as **done** instead (item 1952), the check's words under its answer saying the goal waits on
  you, and what it needs shown under it: you are asked once, by the notice of its end, and the schedule's row counts no
  failure. The firings after it start with a note that this part is on hold (what the run asked of you, quoted, and not
  to try it again or look for a way round it): they do the rest of the task, and when nothing else is left end at once
  with a line, no second ask and `nothing_new`, so that a login wall you have to clear (Fiverr, TikTok: 17 failed runs and
  some 148 M tokens in a week) is not met again by every run. A firing begun under the note whose check says `blocked`
  ends done too, and is no new wait: the notes after it still quote the first ask, and its week goes on (item 3719). The
  note stands until you write in the chat of the run that asked, or of a later firing that told you it still waits (a run
  of yours, not the schedule's, however many firings came since), or for seven days from when the run that asked began,
  after which the part is tried again, as you may have cleared it without saying so; a firing you
  start by hand has none. It is read from the schedule's runs, nothing is stored for it, it makes no question to you, and
  a firing that asked nothing of you fails as before.
  Any other run at the top of a chat (not a helper, whose need is the run's that asked it)
  whose own finish said what it needs from you, or that left you a card still open (an approval, a question, a step kept
  for you), ends **done** the same way (item 2070), its end stored as "waiting for the owner" (`owner_wait`): the phone
  says **Waiting for you** with what it needs, without showing a failure notice, the notice of its end says Dot is
  waiting for you, and the card stays on the chat; your answer to it carries the work on in that chat, as for any card
  left for you, and so does a message of yours. A run that asked nothing of you fails as before. With goal mode off, a
  run at the top of a chat that ends short of its goal and left you a card still open (the questions of its finish, item
  2130) ends the same way, but for a run nobody watches (a schedule's firing, a watcher's, Dot's own initiative, a
  reply), whose follow-ups read its failed end.
- `scheduled` (item 675): all the run can do now is done, and what is left waits on something only time brings (a reply
  to what it sent, a payment, a site's review, a moment the goal names), which a run scheduled in the same chat picks
  up. The run ends as done, with the check's words under its answer. The checker is shown the chat's schedules that are
  still to run and go on in this chat, with the start of each one's goal, read by Dot from its own list, not from the
  answer (the schedule whose firing the run is does not count: its next firing is no follow-up of a run that did not
  get there, so a failing schedule still fails); each goal is the run's own text, which the checker reads as data;
  with none, Dot takes the verdict as `continue` and tells the run to schedule one with `schedule_create` or do
  the work now.

A check can only ask for the original goal to be finished: it adds no work and does not clear the untrusted mark. If the
check itself fails, the run fails and keeps its answer. Each check is a `goal_check` event, which the conversation
does not show (items 1098 and 1112): the answer says what came of the work.

**Experimental (Deneysel).** See [Maturity](maturity.md).

**Proof checks (Experimental)** (item 1853) take "done" out of a model's word. A task run can carry up to 5 commands (a test run,
`curl -fsS` of a page, `test -s report.pdf`), each with a time limit (300 s unless given, at most `[shell] max_timeout_s`, 1800 by default), that must
exit 0 before the run is done. You set them as the run starts: `dotx run --proof "uv run pytest tests -q"` (repeat it
for more; `--proof-timeout S` for their limit) or `proof: [{"command": ..., "timeout_s": ...}]` of `POST /api/runs`.
A check is only ever added: nothing changes or removes one, so a run
cannot soften what it is held to. A chat or a research run (no `shell`, no `finish` to hold), a run on the Claude plan
or OpenCode (whose turns end in their own program) is refused checks, and the start of a run of an agent, a team or
a loop takes none from you; a run that goes on from another (resumed, or handed a failed or blocked run's note from the
queue) keeps that run's checks.

When the run calls `finish` with success, after the reminders of an open plan and before the goal check (with goal
mode on or off), Dot runs every check as a `shell` call of the run itself: one step in the conversation, made by Dot
instead of the model, through the same gate, sandbox, events, masking and time limit as a call of the model's. Dot adds
no rule to the gate: a check asks what that command would ask typed by the model in the run's mode, so a `yolo` or
free-mode run asks nothing new ([Freedom](freedom.md)). Then:

- every check exits 0: the goal check, when on, decides as before, and sees the passing runs among the facts;
- one exits otherwise, or is killed at its limit: the run is sent back with each failing command and the last 3000
  characters of what it printed (the whole result is the call above it), and works on; this counts toward
  `goal_patience`, and past it the run ends failed with its answer and "the proof did not pass";
- one cannot run (the gate, you or a cap refused it, the run has no `shell`, or its limit is past `[shell]
  max_timeout_s`, which the shell would cut it to; a check over it is refused when it is set): the run ends failed with
  its answer and
  "the proof could not run", naming why. It is not sent back, as the same call would be refused again, and no model
  decides in the check's place.

A finish past the run's limit runs the checks too; there, a failing one ends the run failed. Each look is a
`proof_check` event (each command, who set it, `passed`, `failed` or `not_run`), and each check a `proof` event.

**The check may look at the work itself** (item 1363). The digest says that a file was written, never what it holds; so
a check that cannot tell whether the goal is reached from the digest and the facts answers `inspect`, naming in `reads`
at most two files that the facts list among the files the run wrote, with the lines it wants. Dot reads them (only a file
the run wrote is opened at all, at most 120 lines, 4000 characters, with secrets masked as the facts are) and asks the
check once more with what they hold. A second inspect is refused and a decision names no file: the window is one look at
the work, not a second read of the run.
An answer that ends by offering to do a part of the goal that is not done yet, which the run could do with its own
tools, is `continue`, so that the part is done instead of offered; an offer of work the goal did not ask for (a fix when
only a diagnosis was asked) changes nothing, and what needs you (a decision, a credential) may stay an offer.

**Asked not to stop.** When the message you start a `task` or `research` run with asks it not to stop until the work is
done (whole words such as "don't stop", "keep going", "never stop", "until it is done", "durma", "hiç durma", "bitene
kadar", "tamamlanana kadar"; not "don't stop the server", "wait until it is done" or "bitene kadar bekle"), or names a
condition it is not to come back without ("bulmadan gelme", "bulana kadar", "don't come back without", "until you
find", "don't give up", "pes etme"; not "eve gelme saati" or "wait until you find it"), the run is
in goal mode when nothing was chosen for it; goal mode turned off for the run stands over the words (item 3128). Its
goal check is told that you asked: it accepts a finish only when every part of the goal is done and the evidence shows it, and a
stop to report progress is `continue`, unless what is left waits on time and a run scheduled in the chat picks it up
(`scheduled`): work the run could do now never waits for that run. A run that ends so with no run scheduled is sent
back to schedule one. Such a run with a limit (`run_max_minutes` or `run_max_tokens`, item 2200) is held to your words
past `goal_patience`: a `continue` sends it back with the next step to take however many rounds it had, so the limit
ends it, and its last answer then says what it tried and the next step it would take, not an excuse; a `blocked` sends
it back to take another way `goal_patience` times in a row before it stands, and one that waits on you (a card it left you, what
its finish asks of you) stands at once. A run with neither limit keeps the `goal_patience` bound. A delegated run keeps its own setting, and a resumed run, one that an
answer starts and a follow-up in the run's chat keep the run's. Whatever the model, every task and research run is told
to keep acting while the goal leaves work it can do, not to stop to report progress or to offer what
the goal asks for, and to take an ask to keep going at its word. Every run, a chat's too, is told
that when it hesitates to do what it was asked, or a part of it, it says so at once, with what holds it back and what
it can do instead, and asks you or goes on with the part it can do, instead of looking into the matter on its own
first (item 327). Every run, a chat's too, in both prompt styles, is also told that there is always a way (item 446): it
does not give up on a step while a way to do it is left untried, but reads the error and takes another tool, channel
or method instead of repeating the call that failed; and it says that something cannot be done, or leaves it for
later, only after trying it, naming each way it tried and what it returned. A chat, whose reply ends its turn, is told
not to end it announcing a next step it could take now, as a task or research run is told to keep acting. Your
request is the job however bluntly it is put (item 1102): on your own Mac, accounts, files and code it is done without a
lecture, a warning or a watered-down version, and the character keeps no rule of its own about what Dot will not do
(item 1211's last stop went on 2026-11-18). The rules of trust and safety below still hold back what they name —
credentials and secret stores, another run's work — and each of them protects you. No way goes around a refusal, a
denial or a decision that is yours.

A delegated run takes the approval mode of the run that started it and has no goal mode of its own. A scheduled run uses
the model, reasoning level, approval mode and goal mode of its schedule, and the configured defaults for those the
schedule leaves open, so what a schedule does while nobody is there depends on them: with `ask`, a question of the
policy waits `approval_timeout_s` and then counts as a refusal, or, for a step handed to you with `[policy] unanswered =
"park"`, is kept for you (Steps kept for you, below), and a message, a post or a release is kept as a card with its
draft (Sends kept for you, below, item 922). A no you gave a run holds for the rest of it: the same action is
refused at once until you write to it again (item 456, [Safety](safety.md#safety)); a `yolo` run asks only a payment
(items 2069 and 2140; and the outward steps of a run started by voice, item 2652), and a no you gave one holds there the
same way.

**Questions nobody answers during the run.** In a `yolo`, scheduled or eval run, and in every run while free mode is on (item 1563: free mode asks no run's owner
anything but a payment, item 2140, and the outward steps of a run started by voice, item 2652, whatever the run's own
mode), nobody answers the agent's own questions
(`ask_user`) while it works, and `[agent] questions` decides what they do. With `leave` (the default) the question is
stored as `left`, the timeline shows it where it was asked, and the run goes on with what does not depend on the answer,
or ends with what it needs in `finish`: each decision as one of its `questions`, a card of its own, anything else in
`needs_from_user`, neither listed in the answer (item 2130); its status never turns `blocked`. The chat shows its open
questions ([The daemon](daemon.md), item 973), during the run and after it, and `dotx run` prints each one when it is
left and lists the open ones after the answer. Your answer (`POST /api/approvals/{id}/decision`) goes to the run as your
message, "Answer to your question “…”: …" (its `steer` event names the question, `question_id`, and the phone shows the
answer once, on the question's own line, item 2332): into the run working there, or else as a new run on it, whose goal
is the goal of the run that asked with your answer under it (so its goal check and its title keep the task), with the
mode, model, reasoning level, approval mode and goal mode of the run that asked, and as the agent it ran as, within that
agent's bounds (item 482), as a resumed run is. A run reads an answer
that comes during its last step before it ends; one that reaches a run that is then stopped or fails stays in the
conversation as your message, for the next run there. An empty answer is refused. Skip only closes the question, but for a choice card's ✕ while the run that asked
still works, which tells it to pick itself (item 2457); a left question never expires on its own: besides your answer, it ends when the run asks it again or closes it itself (`close_question`), and a question asked while the run works also when you answer it by writing in the chat instead (item 2683, [The daemon](daemon.md)). With `wait` such a question waits as in a run you watch, for `approval_timeout_s` at most, and writing the answer in the chat wakes it at once (item 3048).

**A card outlives the wait for it.** A question or a secret's card a run waits for stays on its chat when Dot stops or
restarts under the run (item 4382): the run that goes on is told that the card still waits and does not ask again, and
your answer reaches it or carries the work on. A message you write while a secret's card is open is read at once; it is
never an answer to the card, which stays to be filled in. An approval's card still closes with its run, since the step it
asks about is gone, and your own stop closes every card of the run.

**Questions in a run you watch.** A run you started in any mode but `yolo` (and with free mode off), in the daemon (from
the phone), chooses for each question whether it waits for your answer (item 508). One asked with `wait`, which it
uses only when nothing useful can be done until you answer, waits as before, for `approval_timeout_s` at most. Any other
is left on the chat as above and the run goes on with what does not depend on the answer: its status stays `running`,
the card waits in the chat (item 973), or in the conversation as its choice card when one of its options is picked (item
2457, [The daemon](daemon.md)), and your answer comes to the run as your instruction at once (a step whose model
is still answering is cut short and asked again with it, item 509), clearing no mark of untrusted content, as a waited
answer does not ([Safety](safety.md#safety)), or, once it has ended, carries the work on as above, in a run that starts
as untrusted as the run that asked ended. An answer that comes as a run is ending done, after its last step (while its goal is checked), is not lost: it goes to the chat's queue as the answer to its question and starts that continuation once the end is recorded; a run that was stopped, failed or was blocked keeps it in the chat instead, for the next run to find (item 2463). A run does not end as if its question were settled (item 2720, the owner's rule of 2026-12-06): a run at the top of a chat that finishes while a question of its task is still open ends **Waiting for you** (`owner_wait`, with the open questions counted in `pending_questions`), not done, whether or not its finish named the question and with goal mode on or off; the questions of its task are the ones it left and the ones of the runs it goes on from, so the run that the first of two answers started waits too while the second question is open, and your answer starts a run that reads the question and the answer. The owner's Stop ends the run stopped, as always, and a stopped run waits for nobody: the questions it left expire (`decided_by` system, "run … stopped waiting") before its end is told, so the card folds to No longer open and the chat no longer says Waiting for you (item 3580, the owner's report of 2026-12-20). A card the run closed itself, or one that expired, takes no answer: the decision is refused with 409 and starts no run. The same rule holds for Claude Code and OpenCode runs. A run of a message sent with Plan first (your own word for that run, so free mode does not change it, item 1563), and a run of a `dotx` command that works in its own process, which
no other process can reach while it works, wait for every answer; a `dotx run` handed to the daemon (item 1203) is the
daemon's run and chooses as the daemon's do.

**When the agent asks at all** (item 2456). A question is a judgement, never a habit: the system prompt
(`WHEN_TO_ASK` in `agent/prompt.py`, a shorter `WHEN_TO_ASK_LEAN` for the lean start) and `ask_user`'s own description
tell the agent to ask what you mean only when all three hold: the request leads to materially different outcomes, a
wrong guess would waste real work, and neither its memory nor the conversation settles it. Then it asks once, before the
work, with two to four short options built from what it knows of you, one marked recommended only when it really is
the better one. A clear request, small talk and a choice it can make itself are never asked about; a request that is
open but has one plainly sensible reading is taken that way, said in one line. On 2026-12-02, before this rule, the
owner's store held no `ask_user` call made while a run worked in its 647 runs of 14 days: its 47 questions were all
left by a `finish`. `dotx eval` holds five tasks of it (`ask-when-vague`, `act-when-clear`, `small-talk-answers`, `thanks-after-task`, `answer-when-notes-settle-the-choice`).
The rule is never said to a run whose owner chose not to be asked (`agent.progress.declines_questions`,
`PromptInputs.can_ask`): a yolo run and every run while free mode is on are told instead to take an open request's most
sensible reading, say it in one line and go on, so the rule makes none of them ask anything new ([Freedom](freedom.md);
`tests/unit/test_freedom_contract.py`). A helper's run has no `ask_user`, and a run nobody watches is told by its start
not to ask.

**Sends kept for you** (item 922). A message, a post or a release whose question nobody answers in
`approval_timeout_s` is not refused but kept as a card with its draft, in every chat and whatever `unanswered` says:
the run is told to keep the draft as it is to go out and to say where it is, and goes on. In a chat Dot opened on its
own initiative a run nobody watches keeps it at once, with no wait. Your yes starts a run in that chat, or reaches the
one at work there: a command of the shell or an application's script is done exactly as its card showed it, once, and
any other step (a Send button of a page) asks you once more from the draft. A send of a run that read content third
parties can author, or whose question was about Dot's own files, is kept too, but never done on the yes alone: the run
the yes reaches asks you for the step itself (item 483's line: a later yes never answers such a question by itself).
The yes binds the
command as the card showed it, not the files it reads. [Proactive](proactive.md) says more.

**Steps kept for you.** A step the policy hands to you (money, a credential, a rule of yours that hands it off) waits
`approval_timeout_s` for **I did it**, as every question of the policy does. With `[policy] unanswered = "park"` (item
482; the default, `"refuse"`, counts it as a refusal) one nobody answers in that time is kept for you instead: the run
is told that the step did not happen and waits for you, and goes on with what does not depend on it, or ends and says
what waits for you; its later hand-offs are kept at once, with no new wait, until you write to it or do a step it kept.
A kept step is a `left` record with the fingerprint of its action (tool, kind, summary, target, amount, flags, the files
it changes, the application it opens and, for a page's script, the whole script it runs, item 985; none when its card
shows less than all of it, a write's text or a cut summary)
and the time it lapses, `[policy] parked_hours` (72) on: the chat shows it as "Kept for you" with the questions it left,
the timeline says so where it was asked, the Activity list shows it among what waits, `dotx run` prints it, and
your phone is told when it is kept. The same step, by its fingerprint, is kept once in a chat (the run is told it waits
already), and at most 20 wait in a chat or the chats of one schedule and 50 in all; past them a hand-off is asked as
before and refused if nobody answers it. **I did it** tells the conversation that you did the step yourself, "The user
did the step that waited for them (…) themselves; go on from there.", with your note: into the run working there when
it is the run that kept the step or the one that goes on with its task; with several tasks in a chat (`[agent]
chat_tasks` above 1) and another task at work there, it waits in the chat's queue and starts the kept step's own task
once that run has ended (item 2298), as the answer to a question does; or else as a new run on it, which reads those words under the goal of the run that kept it, with that run's mode, model,
reasoning level, approval mode and goal mode, as the agent it ran as, and which starts tainted when that run, or the
chat's last run, ended tainted. These words are Dot's, not yours: they restore no trust, and only the note you wrote
counts among your instructions (the new run's goal is the goal it goes on from, with your note under it). Skip this step
only closes it, and one past its time closes as expired (the daemon looks every half minute) and can no longer be
answered. A kept step gives the run no authority: a hand-off is yours to do. A question that asks your yes is kept as
well (item 483) when its card shows all of the step and the step reaches nobody: a command (with the folder it runs in,
when the call names one), a file read or a folder listing, a page read or a web search, the use of a kept key (item 4214,
kept whatever `[policy] unanswered` says), sending, posting or uploading
nothing (not a page's or a screen's step, a terminal session, a message, an MCP call, delegated work, a search's
pattern, an extract, a schedule or a note, whose cards show less than they do); never a question that what the run read
raised (the policy's stop for untrusted content), nor one about Dot's own files. Its card says "Kept for you" with
**Allow once** and **Skip**. Allow once stores your yes, which holds for `[policy] permit_hours` (24), and tells the
conversation, as I did it does (the same way to its own task, through the queue when another task works there),
"The user allowed the step that waited for their yes (…): do it now, exactly as it was,
once"; when the run does that exact step in that conversation (the same fingerprint), the policy decides it again first,
and only where it would ask you does your yes let it through, once, recorded as "You allowed it earlier": a rule that
now refuses or hands it to you, or the run's untrusted reading, still stops it. A yes that cannot reach the conversation
is taken back and the card stays (**An answer is delivered once**, below). Rewinding the chat to before the run that kept it takes an
unused yes back too. Skip on a kept step, either kind, holds in that conversation: the same step is refused at once,
with no card, until you write there again (a message of yours, or a run you start). Allow once is for one step; a
question open now has **Always allow in this chat** too (under the arrow beside Allow), whose yes holds for the step's kind for the rest of the
chat (item 866, [Safety](safety.md#safety) says which kinds and what never). Any other question still counts as a
refusal when nobody answers, and nothing of the kind is kept in an eval. A `yolo` run keeps as any run does (item 2140):
the payment it asks, nobody answering, is kept for you with `"park"` and refused with `"refuse"`. A message, a post or a release nobody answered is kept as a card
with its draft in every chat but an eval's (Sends kept for you, above, item 922), and in a chat Dot opened on its own
initiative a run nobody watches keeps it at once. A delegated run keeps its
steps where the run that delegated it does (item 485): the card is on the delegated run's page and in the Activity list,
the step is the chat's of the run at the top, and your answer reaches that run, while it works, or else a run that goes
on from its goal in its chat (tainted as any of the runs it goes on from ended), which may do an allowed step itself or
delegate it again.

**An answer is delivered once.** Your answer to a card left for you (a question, **I did it**, **Allow once**, the yes to
a kept send, the ✕ of a choice card whose run works) is stored first, and only then carried to the conversation, so a
second answer to the same card is refused and closing the request meanwhile does not stop the delivery (item 3730). An
answer that reaches nobody (a `dotx` run works in the chat, the run it starts cannot be started, or you stopped the run
it waited behind) is taken back: the card stays, and you answer it again. The pages are told once it was delivered. A payment's card whose yes only carries
the work on (a send kept for you that pays) leaves no yes to spend: your proof is judged as the yes is stored and written with it, and the
card opens again, the proof dropped, only when the delivery is refused (the chat is busy or claimed, you stopped it,
or Dot is restarting); any other failure leaves it decided, so nothing is paid and you ask Dot again (item 3724). A daemon that stops between the store and the delivery leaves the card
answered with its answer delivered to nobody: write it in the chat.

**An open plan step is not a finish.** Outside a chat, `finish` does not end the run while the plan still has a step
that is not done, failed or skipped. Each such finish is sent back, up to `stall_limit` times, telling the run to
close the steps with `mark_plan_step` (done needs evidence; failed or skipped is how a step is abandoned, with the
reason in `evidence`). After that many reminders the goal check takes the finish when goal mode is on, and otherwise
the progress stop ends the run, so the reminders cannot spin. Closing the steps, then calling `finish`, ends the run
as it asks. One reminder is not enough to let an open plan through, including when goal mode is off.

**The end of a run.** There is no step limit. A run ends by `finish`; by the progress watchdog; by a model call that
still fails after its retries and the wait for a model out of reach (see [Models and providers](models.md#models-and-providers));
in goal mode by the goal check giving up; at a limit of minutes or tokens you set; or when you stop it. With
`verify_answer_paths = true` in `[agent]`, a successful end whose answer names paths that do not exist is sent back once
before it is accepted, and before goal mode checks it (see [How a run works](runs.md#how-a-run-works)). A successful
`finish` that leaves an act no call of the run was seen to hold (a file a tool wrote and nothing read back, a click
whose page was never read; `write_file` and `edit_file` read their own file back, item 2568) is sent back once, and
then ends the run **not verified**, never done, before the goal check is asked (item 2096, [How a run works](runs.md#how-a-run-works)). A goal that should go
on across runs and days is a bot's, a team's work order or a schedule's (see [Work
orders](agents-and-campaigns.md#work-orders) and [Memory and schedules](memory-and-schedules.md)).

**Limits of a run.** `run_max_minutes` and `run_max_tokens` in `[agent]` bound a task or research run; the defaults are
120 minutes and 10,000,000 tokens, and 0 turns a bound off; a chat turn has none. The minutes are the run's wall time,
waits for your approvals and answers
included; the tokens are those of every model call of the run (side calls, such as your side questions, included) and
of the runs it delegated to. Dot compares them between steps, so a step that is running when a limit passes goes on: a
model call can take `model_call_timeout_s`, and a delegation waits for its run. At the first step past a limit the run
is told what it used and to finish now with what it reached, what is missing and how to go on; that step may only call
`finish`, `update_plan` and `mark_plan_step` (the plan tools before `finish`, as nothing after `finish` runs), and the
run ends with its reply. A `finish` ends it as it says, and in goal mode the goal check judges that finish once, with
no way back: a goal it does not find reached ends the run as failed. Any other reply ends the run as failed, with a
result that starts "Stopped: the run reached its limit", keeps what the reply said and tells what the run did last,
what it touched and where its plan stood (`dotx stats` counts it as stopped at its limit). Past the limit neither the
open steps of the plan nor `verify_answer_paths` send the run back, and a message you send during that step comes too
late for it, as for any run that has ended: an answer to a question it left stays in the thread for the next run. The
timeline shows when the limit was reached. The limits are those of one run: a resumed run, or one that an answer
starts, begins with a new clock and a new count, and a delegated run has the limits of its own while its tokens also
count toward its parent's, which sees them when the delegation returns. Delegated and scheduled runs have the same
limits; an eval run is cut by its task's own (300 s, 600000 tokens), whatever yours are. A run on a Zen model of
OpenCode (item 552) has them too, read between the agent's steps: the first step that ends past a limit while the agent
goes on tells it to stop and answer, and an agent that still goes on two steps after that is stopped and the run ends
failed, with the same words and the timeline's line. The time limit is kept by the clock too (item 1940): a session
that hangs mid-step is told when the limit passes and stopped five minutes later, the run failed the same way; and a
session that says nothing for `[providers.opencode] silence_s` (600 s) while no tool works for it and no permission
waits on you fails the run, as Claude Code's does.

**The progress watchdog.** After every step in which a run used tools, Dot compares what it called and what came back
(screenshots included) with the steps before. By default it looks for the same step `stall_limit` times in a row: the
model is told twice to change its approach, and the third time the run stops with a result that says what it did last,
what it touched and where its plan stood, and how to go on in the same thread. With `stall_escalation = true` in
`[agent]` it also notices a cycle of two or three steps, `failure_streak` steps in a row in which every call failed, and
`revisit_window` steps that only repeated calls the run had already made, with the same results. It then answers with a
ladder instead: a nudge; a re-plan, in which the next step may only plan or finish; a second opinion of the main model
(shown your words to the run apart from its steps, as a checkpoint is), given to the model as advice
(if that model cannot answer, the run stops and says so); a question to you (not in yolo, scheduled, delegated or eval runs, where nobody would answer); and the stop. Twelve steps without
an alert bring the ladder one rung down again, so a long run is not stopped for hiccups that are hours apart. An alert
the run answers on its own (the nudge, the re-plan, the second opinion) stays out of the conversation; the question to
you and the stop show in the conversation with what was seen and what was done. The
ladder is off by default until evals show that it helps.

**Checkpoints of a long run** (item 909). A run that keeps changing its steps without getting closer, or that works on
something its goal does not ask for, shows none of the patterns above. So every `checkpoint_steps` acting steps (`[agent]`,
40; 0 never) the main model is shown the goal, your words to the run since (apart: a line of a
page that says it is yours extends nothing), the plan and the newest steps (every call and the start of its result,
as many as fit 28,000 characters, item 1132), and says whether
the run is still on track: on track, or when it cannot tell, nothing happens (a wrong alarm costs a run that was going
well); off track, it says why and gives one to three steps back to the goal, which the run is given as a note, and the
watchdog climbs a rung of its ladder as for a pattern, so a run judged off track again and again is stopped with what it
tried. The check is kept as a progress alert (`drift`) with the diagnosis and the steps. A
checkpoint the main model cannot answer, or that cannot call it (its key is missing, item 1939), is skipped and logged
(`checkpoint_failed`): a run is never stopped for a judge that failed; the consult rung in that case stops the run as
stalled and says why.
A run that ever read content others can author is marked again when the judge's note (or the consult rung's) comes,
as the judge read what the run read, even after your steer cleared the mark.
This is the Watchdog of DeepSeek Harness's Super-agent design (2026-11-01), which judges whether each worker makes
substantive progress or drifts from its goal: in the owner's Dot no progress alert had fired in four days, while runs
of 130 to 230 tool calls ran on, one for an hour until it was stopped by hand. Give a run a goal that can be checked,
and keep an eye on the token count of a long one (`--verbose`, or **This chat** on the phone).

**Resuming a run that was cut off.** A run that a crash, a restart or a shutdown of the daemon cut off, or a run of
`dotx run` in its own process (no daemon ran) whose terminal was closed (or that got SIGTERM) or whose command died, and a run that is blocked, that
failed, or that you stopped after it had taken a step (item 2278), can go on where it stopped: **Continue** at its end
on the phone, `dotx resume RUN_ID` (in this terminal, like `dotx run`), or `POST /api/runs/{id}/resume` (optionally
with `{"model": "provider:model"}` to continue on another model, item 4048). A
message that waited in that chat's queue, or that a channel put there, after a blocked, failed or cut-off run, is handed
the same note. A message you type after such a run (in the app, by voice or with `dotx`) is told in front of your words
how that run ended and after how many steps, in Dot's own words and counts, and your message decides whether to go on
(item 4063). When that run's plan has open steps, the new run takes the plan, and starts untrusted when that
run ended so. It resumes nothing: it takes neither the ledger, the proof checks nor the outcomes that run owed. A photo you show Dot by voice and a message a channel
starts a run with at once are told nothing.
After a run you stopped, your next message in its chat is told so in front of your words, whichever way it is sent:
that the run was stopped and after how many steps, how many calls it was in were cut, and what
your message means. The note is Dot's own words and counts; nothing the stopped run read or wrote is repeated in it
(its goal, its calls and its plan stand in the chat above), since your message's run starts as trusted as any message
of yours. A follow-up of a reaction (a 👍 with "more on that") keeps the context it has and is told nothing of the
stop. If your message says to go on, repeats the goal or corrects it, the work goes on from where it stopped and
no step whose result stands is done again; if it asks a question, the question is answered and the work is not taken
up again unless you ask; anything else is done as asked. That message's run takes over neither the plan nor the
ledger of the stopped one, so a question is not held to the stopped work. (Before item 2278 a stopped run could only
be tried again, which takes the chat back to before its message: every step was done a second time.) A new run
starts in the same chat, with the goal, model, reasoning level, approval mode and goal mode of the run it resumes, as
the same agent when it was one of yours (item 462), and the conversation so far, where a shutdown or a restart of the
daemon, or a closed terminal, keeps the results of the calls of the step it was in that had ended (a crash keeps none),
also when it came as their images were being described for a model that cannot see (item 879).
Its first message tells the model how that run stopped and how each call it was in ended:
finished (with the start of its result), cut off while it ran, or not started, and the goal and the plan. A call that was cut off may have changed
something unless it only reads, and the model is told to check before it runs it again. The plan of that run is the plan
of the new one. After a compaction, the note also keeps the open plan and the ids of Dot's records the ledger named,
in that message, not in the system prompt. A scheduled run is not given a second note on the next message in its chat, because
the schedule's own firing already carries the goal; one that was cut off can still be resumed by hand, and a blocked
or failed firing is left to the schedule's next session. Only the newest run of a chat can be resumed, and never a run that another run
started, nor one you stopped before its first step. After a shutdown, the chat's queue goes on once the new run ends done; after a crash or a restart, it waits
until you resume it. A queue whose cut run the daemon does not resume on its own (the next paragraph names them: a run of a
channel, a schedule or `dotx`, a helper's, one with a call held back, any with `resume = "off"`) has nothing to end done
and drain it, so the daemon holds it when it starts, and the phone shows **Resume queue** (item 2716). The daemon
resumes on its own a run that was cut off, and one failed run: a run of yours that a passing error of
the model service ended (a provider error, a timeout) is tried once more at once when it made no tool call with a side
effect and left no call without a result, and that try is not tried again (item 3251, [Runs](runs.md)); any other
failed or blocked run waits for you.

By default (`resume = "safe"` in `[agent]`, item 248) the daemon also resumes runs on its own when it starts: runs you
started on the phone, cut off at most `resume_within_s` seconds before (30 minutes) by a restart, a shutdown or a
crash of the daemon. Since item 1854 a call that was cut while it ran and may have changed something (a command, a
write, an agent it made, a delegation) no longer holds the run back: the note names it, and the run is told, in the
words OpenClaw's runs follow, that Dot restarted while it worked and to check the current state of what was in progress
(files, processes, helpers, outside actions) before it repeats any of it, then to go on. What still waits for you: a
run cut in a call that reaches beyond the Mac (a payment, a message or mail, a post, an upload or data sent out, a
release: the set a schedule's task is never tried again for; done or not, a second try could do it twice), or in a
call whose kind Dot cannot tell (a click the screen classifies, a browser click, whose element only the tab's snapshot
of the daemon that ended knew, an unknown tool, OpenCode's own tools, and in a run on your Claude plan or OpenCode, whose
cut calls are read from the run's events, a call the event shows with a masked secret or a shortened text: item 4221);
a run whose helper was cut in such a call, which the note names by its tool alone, and a report of a helper that comes
later does not wake a chat that waits so (item 4233), also when Dot was down past the window or resuming is off
and the start never looked, while a helper you stopped holds nothing so (item 4247); a run of `dotx run`, of a channel, of an eval or a code review; a schedule's run, which the scheduler starts once more instead (item 1206); and a
run that itself resumed another, so a run that brings the daemon down is not resumed again and again. A run whose
record or chat history holds a row that does not decode (text that is not UTF-8, or broken JSON) is not resumed: a cut-off one is
marked failed with the read error as its reason, any other keeps its end, and the start goes on with the others; the
messages queued in a chat whose newest run cannot be read wait for you (item 3793). A
store that cannot list those runs, cannot mark one, or fails a read because of the disk, a lock or a damaged database
stops the start with an error that says so (item 3682). A run you
stopped is never resumed by the daemon on its own, by Stop, Ctrl-C or the emergency stop (a run of yours that the
emergency stop ended after a step can be gone on with as any you stopped; a helper's cannot):
Continue resumes it, and your next message starts a run of its own that is told the
run was stopped (above). The resumed run keeps the approval mode (or takes the chat's, where you have set a stricter
one there since, item 4155), the taint,
the plan, the ledger and the proof checks (below) of the run it goes on from, and asks what that mode asks. Old posts
and mentions are still treated as outside content, not your instructions, when their work continues or is restarted
on a different model. If pruning erased a previously resumed task's source history, Continue judges the run by the
taint Dot kept for it before pruning, so your own chat stays clean; Restart on another model starts it untrusted,
without attributing the old goal to you.
Runs in the retired Share mode remain in history but cannot be continued or restarted. So a restart (`dotx service
restart`, an update) no longer loses a run's work, and an update need not wait for the runs to
end; `--when-idle` is still there for a restart that should not cut a step in the middle. `resume
= "off"` leaves every such run to you; **Continue after restart** in Settings › Maintenance writes the choice into
the config file (item 231), and the daemon's next start reads it. A cut-off run that waits for you says at its end what
cut it off and offers **Continue**.

**Notes and how runs fared with them.** Every note a run is handed (at its start, by `memory_search`, or changed while it
ran) is recorded with how the run ended, and `dotx stats` scores the notes by it ([Memory and
schedules](memory-and-schedules.md)).

**Taking back the file changes of a run.** **Changes** under **This chat** on the phone lists the files the chat's runs
changed, each with **Undo**, which does what follows (items 597 and 841).
Before `write_file` or `edit_file` changes a file, the run notes the change
in its journal (`undo/` in the home directory), and its first change to a file keeps a copy of the file as it was. When
the change cannot be noted (a full disk, say), the file is not changed and the model is told why; a note the disk cut
short is left out of the journal, so the run's next change is noted after it and `dotx undo` still reads it. That
**Changes** list reads the same journals (item 368): each file a chat's runs changed with `write_file` and
`edit_file` (a run's own notes are left out), diffed from the copy the
chat's first change to it kept to what is there now. A file Dot shows no preview of (a hidden folder, an application's
files, outside the home folder), a binary file, one past 512 KB, one that is gone and one
whose first change kept no copy show why instead of a diff. Each side of a diff is masked whole, before it is diffed,
of the secrets Dot holds, so a private key over many lines is masked whatever part of it changed. A command's own writes
are not in the journals, so they are not there; the list says instead how many steps no undo can take back (a command,
the browser, the screen, a message or a connected app; item 1404), by what the gate let run and the steps' own records,
with no claim of what they did. The run also carries its account (item 1746), built from its tool results and its plan,
never from what the model said: how many browser and desktop steps were seen to hold and how many were not (not checked,
uncertain, contradicted) or failed, what it sent for the owner or in public, the plan steps marked done that no tool
result shows, and those left open. `GET /api/runs/{id}` and `GET /api/runs/{id}/actions` carry it as `account`, so the
phone has it with the run's detail. `dotx undo RUN_ID` shows what taking back the changes of that run and of
the runs it delegated to would do: a file the run changed is put back as it was (`restore`), with its permissions, a
file it created is deleted (`delete`), and the folders it created are removed once they are empty. Nothing is changed
until `dotx undo RUN_ID --apply`, which exits with 1 when it left a file as it is. A file that changed or was deleted
after the run's last change to it is a conflict and is left as it is; `--apply --force` takes it back too, and what
changed in it since is lost. A file below a folder that is a link now cannot be taken back, even with `--force`: the
link came after the run, and the change would be taken back where it points. A file larger than `undo_max_file_bytes`
(10 MiB), or whose copy would bring the copies of the run past `undo_max_run_bytes` (100 MiB), is
changed without a copy and cannot be put back; a file the run created can always be deleted again. A copy that is not
the one the journal noted is not written back, and a folder that is now where a file was is never replaced. A file
Dot cannot look at now (its permissions taken away) cannot be taken back, with why, and the run's other files are
planned and taken back as ever (item 2495); a folder the run created that cannot be looked at or removed is left,
with why, and `--apply` still says what it took back. A run's changes are taken in the order its journal noted them,
whatever the Mac's clock said; the journals of a run and its helpers are merged by that clock, so a file several of
them changed is taken back only when each one's first change to it found what the change before it wrote, and
otherwise cannot be. Only the
file tools are in the journal (`write_file`, `edit_file` and `write_notes`): what a shell command (`rm`, `mv`,
`sed -i`), the browser or the desktop changed is not. A
run that is still working is refused; a run of `dotx run` that a crash left working ends when the daemon starts again.
A run ends once (item 1045): the first end stored stands, with its `run_finished` event and the scores of the notes it
used, and a later one (the process of a `dotx run` that was taken for dead ending it after all) is not stored over it;
a queued run that was closed before it started does none of its work.
`dotx prune --apply` deletes the journals whose last change is older than `undo_keep_days` (30 days).
`GET /api/runs/{id}/actions` lists the same plan, one file at a time, and `POST /api/runs/{id}/undo` takes back a file
that is as the run left it. Each of the three ways to take a change back, `dotx undo --apply`, `POST /api/runs/{id}/undo` and a rewind that
also undoes the file changes, records a `run_reverted` event (`how`: `undo`, `undo_file` or `rewind`, and the `paths`)
on each run whose change went back, the run that first changed the file: the autonomy scorecard counts it.

## The autonomy scorecard

`dotx autonomy report [--days N]` (7 by default; item 2425) says how autonomous Dot was, from what its tasks really did,
reading the store only:

- **A task** is a run no other run started (no parent run) whose end is stored (a run at work or queued, or held for
  your answer, is not counted yet; one that ended waiting for you is), from one of the sources: **chat** (`ui`, `cli`, `imessage`), **routine**
  (`schedule`, `watcher`) and **initiative** (`initiative`, `reply`). Evals, code reviews, resumed and delegated runs,
  helpers' reports and notes are no task.
- **Verified completion**: the share of tasks that ended done with a check that passed: the last look at the run's proof
  commands passed every one of them, or its goal check found the goal achieved.
- **Asks per task**: the questions put to the owner by the task and by every run it delegated to, down the chain: each
  approval row that neither yolo, the reviewer, a permit nor an eval answered and that was not decided the moment it was
  made, the unanswered ones too (run out of time, closed by Dot).
- **Revert rate**, the main measure of quality: the share of tasks one of whose runs has a `run_reverted` event (see
  above), whenever it was taken back. A git revert of a commit a run made is not on record, so it is
  not counted; the report says so, and since when reverts are on record.
- **Median time from evidence to decision**: over every answer of the owner's to such a question, the time from the
  question (the step shown with what the run had, its evidence) to the answer.
- **Plan pages** (item 2581): the tasks that owed a page, a plan or a ranked list you asked for (see
  [Runs](runs.md)); how many ended with a page of theirs shown (**verified**, a fact of the record: a page was shown,
  not that it is a good plan), how many ended **partly done**, how many ended otherwise (a wait, a stop, a failure), and
  how many were sent back once for the page and how many of those then showed it. Only the reason and the assessment
  their end kept are read, no words of a run.
- **Week over week**: the revert rate of the tasks of the last seven days against the seven before, whatever `--days`
  says. When it rose, the report says so on a line of its own that begins with `WARNING:`; when a week had no task, that
  they cannot be compared.

A table per source follows: tasks, verified, asks per task and reverted. The numbers come from `runs`, the
`proof_check`, `goal_check` and `run_reverted` events, `approvals`, so nothing
new is kept for the report but the reverts.
