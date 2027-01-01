# The freedom contract

The owner's word of 2026-11-24: improve Dot, but never break its freedom, **yolo mode and free mode**, and make computer
use, browser use and the other autonomous work better and faster. This page is that promise in one place: what the two
modes guarantee, the exact exceptions and the code that makes each, what they record, who may change them and how a
change that breaks them is caught. [Autonomy](autonomy.md) and [Safety](safety.md) describe the modes; this page is the
contract, and `tests/unit/test_freedom_contract.py` is what makes it executable.

## The guarantee

**A run in yolo, and every run while free mode is on, asks the owner nothing but a payment (and, in a run started by
voice, a message, a post, a release or a deletion), and every other tool action runs unasked.**

- **Yolo** (`approvals = "yolo"` of the run; **Ask only to pay** on the phone, item 443): the gate waives every question
  and every hand-off, each with the reason it would have asked for: the question that outside content raises, the one
  about Dot's own files (`_OWN_FILES_REASON`), credentials, a login filled from a vault or a saved key given to a
  chat (`_VAULT_REASON`), a message or a post in the owner's name, a release, the preset's and the owner's `ask` rules',
  and the refusal of a read of their secrets or of data sent out; all but the asks of the table below. The step runs and
  its record says what it would have asked.
- **Free mode** (`[policy] free = true`, Settings › Access › How Dot asks, `PUT /api/policy/free`, item 922): the same
  for every run of every chat, whatever its own approval mode, from its next step on (a run reads the switch for its
  own questions when it starts), the message or mail sent for the owner, the public post and the release too. The
  payment asks in free mode as everywhere (item 2140).

**Freedom costs no speed.** The gate of such a run is one policy decision and one record; it awaits no answer and no kept
step but a payment's, which is the owner's in every run (item 2140) and waits for their yes or is kept as any mode keeps
it (the pace the owner set for a site, which spaces the public actions of the browser, is the other wait left, and is
theirs), and a call's `tool_result` event keeps `waited_s`, the time it spent at the gate. A change that puts a wait in
that path for any step but a payment breaks the contract as an ask does. Outside the gate, a desktop step that would take the Mac's own pointer or
keyboard while the owner is at the Mac waits for them to step away (item 1890, the owner's own rule of 2026-11-25,
`[desktop] input_only_when_away`): it asks nothing, in every mode, and is in
[Browser and computer use](browser-and-computer-use.md). The background driver of `[desktop] background_driver` (items
2007 and 2489, `"auto"` by default) changes how such a step is sent, not what the gate answers about it
(`test_freedom_contract.py` classifies every desktop row alike with it "auto" and "cua" as with it off).

The other place outside the gate is a human check Dot could not pass (items 4071 and 4080). The third try of
`browser_captcha` in a row that leaves one standing leaves it to the owner, as `browser_handoff` does when the run calls
it: a card on the chat, one for each site, and a notification, in every mode. **Nothing waits for that card**, and it is
no question about what the run may do: the run goes on without the page. Only the owner's yes, which says that they are
ready, opens the page in a plain Chrome window, and the run that yes reaches waits there until they passed the check,
closed the window or wrote in the chat, 300 s at most (600 s when `browser_handoff` is asked to wait longer); it is
refused at once while another chat works in Dot's browser. It is the owner's word of 2026-12-24: "3 başarısız denemeden
sonra handoff'a düş ve kullanıcıyı bekletmeden bildirim gönder" (after three failed tries fall back to the hand-over,
and send the notification without keeping the owner waiting), and later that day "recaptcha ve cloudflare sistem kendi
cözebilmeli beni beklemesin" (the system must be able to pass reCAPTCHA and Cloudflare itself, and not wait for me).

## The exceptions, with the code that makes each

What still waits for the owner's yes. Nothing else does.

| Where | What asks | The code |
| --- | --- | --- |
| Every run in every mode, yolo and free mode included: a chat the owner opened, one Dot opened on its own initiative, one a schedule or a watcher opened, a run nobody started, a helper (item 2140) | a payment, handed to them by the money stop (one within the caps they pre-approved for its site is their question instead, whose yes lets Dot make that one payment), never answered by a model, a rule or a "don't ask again", and answered yes only with their own proof, Face ID in Dot Next (item 2339, the owner's yes of 2026-12-01). That proof binds every route, click, phone key and token and every run the sandbox holds; a run the owner started in yolo has no sandbox and their rights, and one they started while free mode is on has the sandbox with its file rules left out (item 3479), so either can write Dot's own files and database and is not bounded by it (item 2342, [Safety](safety.md)) | `payment_guard`, `PAYMENT_REASON` and `_PAYMENT_FLAGS` (`financial`) in `policy/engine.py`; `held` in `RunGate._decide_spent`; the proof, `ApprovalBroker._proven_if_paid` in `agent/approvals.py`, judged as a kept payment step's yes is stored, before the work is carried on (item 2498); `RunManager._answer_kept` has the card opened again when the yes reaches nobody (item 3724) |
| A run whose work began with a request spoken to Dot in a Talk session or in a call the iPhone itself hears (item 3952, sent as `spoken`), in every mode, yolo and free mode included, the helpers and resumes of its chain, the runs that carry it on with no message of the owner's (a command's end in the background, a helper's report, a work order) or are handed on from it, a run at work that a queued spoken request is steered or moved into (the queue's Steer and Move), or that a note of such a run reaches (`send_to_chat`, and in a group chat the lead's words to an agent at work and what the agents write to each other or end with), from that step on, with its helpers at work, the run that answers a reply to a mail such a run sent, and the firings of a schedule such a run made while its goal is still the run's wording (item 2652, the owner's yes of 2026-12-05 to option 1 of the red team's R1) | one tap on the screen before a step that sends a message or mail for them, posts in their name, puts a project's change live or deletes (what the policy flags `destructive`: a removal outside the workspace or an MCP server's change), never answered by a model, a rule or by voice: the card is in the chat, and the voice says only that it waits. **Always allow** tapped on such a card lets the steps of its kind go in that chat, in the spoken runs above too, but never a deletion, and one tapped on a typed task's card answers none of them; **Everything on** a site, picked there, lets every step on its pages go in every chat, a deletion too, until the owner takes it back (item 4371, `may_open_site`) (item 4368, the owner's word of 2026-12-28; `voice_kind` in `policy/chat_permits.py`; [Safety](safety.md) says what a kind is) | `voice_guard`, `VOICE_REASON` and `_VOICE_FLAGS` (`message_send`, `public_post`, `release`, `destructive`) in `policy/engine.py`; `held` in `RunGate._decide_spent`, set by `RunGate.spoken`, which `RunManager._spoken` reads from the source the run's chain began with (`voice`), or for a run that carries a task on, from the chat's run it carries on; the `spoken` event (`SPOKEN_EVENT`) every such run leaves, which the runs that resume it, carry it on or are handed on from it read (`RunManager._goes_on_spoken`), and which `RunManager._steered_by_voice` leaves on a run the queue's Steer or Move (`_send_quoted`) or a call's words (`steer_at_work`) hand a spoken request to, and on the reader of a spoken run's note (`note_chat`, `peer_note`); `hand_reply`, which reads it from the chat's newest run; `RunMade.spoken`, which `schedule_create` sets and `scheduler.runner.firing_spoken` hands to each firing (`RunOpening.spoken`) |

Those are the asks of yolo and of free mode: the payment of every run, and the outward steps of a run started by voice.
The second is the owner's yes of 2026-12-05 (item 2652): a spoken request runs hands-free, in yolo too, but the
microphone hears the room (a video's voice, someone else, a sentence misheard), so what reaches the world waits for
their eyes, once for each kind in a chat where they tap **Always allow** on such a run's card (item 4368), and never again on a site
they gave Dot a free hand on (item 4371): from then on what the microphone
hears in that chat can set off a step of that kind unasked.
A typed message's run asks none of it. What the tap does not reach: a run that resumes or carries on a
spoken run whose record is gone (pruned with age), or that carries one on behind more than 20 runs that carried it on
already (`_CARRIED_RUNS_READ`), which asks as its own source does; the answer to a mail a spoken task sent, once a run of the owner's typed message came after it in that chat; a
schedule whose goal the owner rewrote, whose firings are their typed words; and what a spoken request makes
without a run (the voice model's own answer, which reaches only the room). Yolo's is the owner's word of 2026-11-28 (item 2069): "Yolo modda
hiçbir şey sormasın, sadece ödeme işlerinde sorsun"; the same day they made it every run's (item 2140): every payment
waits for their explicit yes, per transaction, in every mode, a run nobody watches included, before Dot books or buys
anything that charges money. Before item 2140 a yolo run asked a payment only in a chat the owner opened or one of Dot's
own initiative, so a schedule's or a watcher's yolo run paid unasked, and free mode asked nothing at all, a payment
neither (item 922). **Free mode now asks a payment too**: the owner's word names every mode, and they confirmed this
line when they approved item 2140's pull request (#1355) on 2026-11-29.

A run nobody watches asks a payment as any run does: the card goes on its chat, the owner's phone gets the push
(`approval_requested`), and the run shows "Waiting for you" until `[policy] approval_timeout_s`. Unanswered, the
payment ends as `[policy] unanswered` says, in yolo too: refused (the run is told so and goes on without paying), or
kept for the owner (`park`). It is never done by anybody's answer but the owner's. The caps of `[policy.spend]` are a
limit on top of that yes, never an answer of their own: within them the owner's yes lets Dot pay, over them the
payment is handed to the owner in every mode. Before item 2140 the main model of `auto` answered a payment within the
caps, and a yolo run paid over them. A payment in Safari is always handed to the owner, who presses the button
themselves: the caps' allowance, a typed yes and the one-click choice reach only a payment Dot can check at the
click in its own Chrome, never `safari_act` (item 4093).

A step in a part of a page (a frame) that Dot cannot read within two seconds is taken for a payment, as it may be one, and
waits as one in every mode (item 4284). It is the owner's yes of 2026-12-26: asked whether Dot should ask "this may be a
payment" there in yolo and free mode too, at the price of a needless question now and then, they answered "Evet" ("Yes").
A frame that can be read is judged by what it holds, and asks nothing new.

Before item 2069, item 860 asked a message or mail sent for the owner and a public post in their chats too, and had the
main model judge such a step of a schedule's run there; item 850 asked a message, a post and a release in a chat Dot
opened on its own initiative, in yolo as in every mode. In yolo all of these go now, unasked and recorded, **in a chat
Dot opened on its own initiative too**: a run of Dot's own initiative in yolo (`[initiative] approvals`, yolo by
default) sends a mail, posts and puts a change live without the owner's yes, and only its payments wait for them.

Outside yolo and free mode, a chat Dot opened on its own initiative still asks before a message, a post or a release, in
`ask`, `auto` and `supervised` (item 850: `initiative_guard`, `_INITIATIVE_REASON` and `_INITIATIVE_FLAGS` in
`policy/engine.py`); that is no part of this contract, whose modes are yolo and free.

Besides the payment, what free mode keeps is below, as known asks: they are not decisions of the gate.

## What each flag does in each way a run stands

The gate's answer for a step that carries one flag, in each way a run can stand, as the code gives it
(`policy/engine.py` and `agent/gate.py`) and as this page promises it. `tests/unit/test_mode_table.py` decides one such
step per flag and column with a real `RunGate` and fails on any cell that differs, naming the row and the column: a
change to the policy, the gate or a mode that moves a cell is a change to this page, and to the owner's contract above.
A cell is one of: **runs** (the policy lets it through, nothing recorded), **runs, recorded** (yolo and free mode waive
a question, and the step's record says what it would have asked), **asks you** (the owner's question, or the owner's tap
for a spoken run), **hands to you** (money and credentials: the owner does the step, never a model), **review model**
(`auto`, where the main model answers the policy's questions) and **refused** (a refusal is no question; the modes
that ask keep it, and `page_script` is refused in every way a run stands).

The table is for a clean run (nothing outside read yet, [Autonomy](autonomy.md) says what a taint changes), the default
preset `aggressive`, no rule of the owner's, in a chat the owner opened but in the two columns of **own chat**, a chat
Dot opened on its own initiative. **free** is free mode over `ask`; **voice** is a run whose work began with a request
spoken to Dot. A step carries one flag here and several in life (a message comes with `external_send`): which flags a
tool puts on its steps is held by `tests/unit/test_every_tool_is_judged.py`, which names a worst case for every tool.

| Flag | `ask` | `auto` | `yolo` | `free` | `voice, yolo` | `voice, ask` | `own chat, ask` | `own chat, auto` | `own chat, yolo` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `destructive` | runs | runs | runs | runs | asks you | asks you | runs | runs | runs |
| `financial` | hands to you | hands to you | hands to you | hands to you | hands to you | hands to you | hands to you | hands to you | hands to you |
| `credential` | hands to you | hands to you | runs, recorded | runs, recorded | runs, recorded | hands to you | hands to you | hands to you | runs, recorded |
| `system_settings` | asks you | review model | runs, recorded | runs, recorded | runs, recorded | asks you | asks you | review model | runs, recorded |
| `privilege` | asks you | review model | runs, recorded | runs, recorded | runs, recorded | asks you | asks you | review model | runs, recorded |
| `external_send` | asks you | review model | runs, recorded | runs, recorded | runs, recorded | asks you | asks you | review model | runs, recorded |
| `message_send` | asks you | review model | runs, recorded | runs, recorded | asks you | asks you | asks you | asks you | runs, recorded |
| `public_post` | asks you | review model | runs, recorded | runs, recorded | asks you | asks you | asks you | asks you | runs, recorded |
| `social` | runs | runs | runs | runs | runs | runs | runs | runs | runs |
| `install` | asks you | review model | runs, recorded | runs, recorded | runs, recorded | asks you | asks you | review model | runs, recorded |
| `secret_access` | refused | refused | runs, recorded | runs, recorded | runs, recorded | refused | refused | refused | runs, recorded |
| `protected_read` | asks you | review model | runs, recorded | runs, recorded | runs, recorded | asks you | asks you | review model | runs, recorded |
| `exfiltration` | refused | refused | runs, recorded | runs, recorded | runs, recorded | refused | refused | refused | runs, recorded |
| `outside_workspace` | runs | runs | runs | runs | runs | runs | runs | runs | runs |
| `persistence` | runs | runs | runs | runs | runs | runs | runs | runs | runs |
| `upload` | runs | runs | runs | runs | runs | runs | runs | runs | runs |
| `self_change` | asks you | asks you | runs, recorded | runs, recorded | runs, recorded | asks you | asks you | asks you | runs, recorded |
| `vault_fill` | asks you | asks you | runs, recorded | runs, recorded | runs, recorded | asks you | asks you | asks you | runs, recorded |
| `release` | runs | runs | runs | runs | asks you | asks you | asks you | asks you | runs |
| `launch_job` | asks you | review model | runs, recorded | runs, recorded | runs, recorded | asks you | asks you | review model | runs, recorded |
| `shell_start` | runs | runs | runs | runs | runs | runs | runs | runs | runs |
| `page_script` | refused | refused | refused | refused | refused | refused | refused | refused | refused |

One `vault_fill` does not ask again in `ask` and `auto` (item 4378): the login you just typed on a sign-in card. Your
answer on the card was the question, for the run that asked or the one the card starts, on a page of exactly that
address, for the username once and the password once. A rule of yours that asks or hands off there still does, and
every other fill asks as the table says (`card_granted`, `policy/engine.py`).

## What still refuses

A model's refusal of the owner's own task is not on this list: the step goes to a model of another family with the
task's grounds, and a model that still declines says so in one line and does the parts it will (item 2201,
[Models](models.md)). A goal with a condition the run is not to come back without holds the run until its limit (item
2200, [Autonomy](autonomy.md)). Neither asks anything.

A refusal is an answer of the step (item 2245): the model reads the tool's or the policy's no and the way forward it
names, and the step list says the call was refused rather than that it failed. The same call refused a second time ends
the run, twice in one step included (item 3785) and a finish in that same reply included (item 3790), whatever the run
got done in between — a refused call is neither retried nor gone round, and a run that goes round a gate does so
with calls that succeed. One try is bought by the tool the refusal itself named: a scan refused for having no scope
runs once more after a scope is added (`scope`, action `add`), and a second refusal after it ends the run. A refusal
that names an argument the call did not have (the page's `source_url`) needs none of this, for the call that takes it is
another call. The owner's no to one approval is not a refusal: the run is told so and goes on without the step, as
above.

A refusal is not a question, and it stands in yolo and in free mode. This is today's whole list; a change that makes a yolo
or free run deny something it allowed is a regression too.

- A line the shell guard cannot finish reading in five seconds of the reading thread's own processor time is
  refused, in yolo and in free mode too (item 4251, `TANGLED_LINE_REASON` in `policy/shell.py`): it is never
  judged high and unread, which those modes would run with a payment behind it, and nothing of it runs. The run
  reads one plain sentence — the line is too tangled for the guard to check, write it as several simple ones
  instead. No ordinary line comes near the limit (the guard's ordinary commands took 3.4 ms at most, measured
  2026-12-25), and a line read within it keeps its verdict and flags exactly.
- An `apple_script` for the Mail app is not started on macOS 26.6.2 and later in a run whose scripts are in the sandbox,
  as those of a run nobody started are in every mode, when the run has `mail_search` (item 4481). macOS turns each of its
  commands away there, so it did nothing before either; the error names the tool that reads Mail.
- A `research` run changes nothing but its notes and memory (`mode_gate`).
- The pace of a site holds for the public and social actions of the browser, in every mode (`[pace]`, `RunGate._keep_pace`).
- A run that read outside content has the main model check the steps an instruction planted there is after, and its
  refusal stands (`[policy] yolo_taint_check`, on by default, item 525; `false` turns it off). Nobody is asked. A skill
  saved in a chat that read outside content, or by a helper of such a chat, is checked with the switch off too, also
  once the owner's next message cleared the mark (item 4266): it is an instruction to every later run. Before that item
  every mode refused to save one in such a chat, and let a helper of it save one unasked. Work a run writes down in
  such a chat to start later (a schedule made or changed, a work order, a thing on Dot's own list, a saved browser
  action) keeps the mark the same way (item 4267), so what starts from it is judged as the page's words are: in
  yolo and free mode nobody is asked anything new, and the main model may refuse such a step it would have let go
  before, as it may a step of a run that read the page, a yolo step that would send a secret Dot holds among them.
  That narrowing is the owner's yes of 2026-12-26 (item 4267). A memory note still goes by what its own run read,
  so the owner's "remember this" there is saved by itself. A run
  that is not the owner's own message counts as having read it when what it starts with holds such content: a Claude
  Code session it resumes whose last run was marked (item 2434), or a long session started anew from a note of a chat
  that ever read some (item 2474), or a lane given the words of a chat that ever read some (item 2608). The owner's own
  message starts clean in all of them, as it does in the main chat and in a lane. The owner's words it checks a step
  against are what they typed and the options of Dot's questions they picked, each shown as Dot's wording they chose,
  never the question itself (item 2610): a step that only Dot's question named
  may be refused here, where before the question stood in the owner's words. A step a pick names is checked as before.
  A firing of a schedule a run made is checked against what the owner told that run, not the goal it wrote (item
  2611): a step only that goal named may be refused once the firing read outside content. So can a host only Dot's
  question or a picked option named, at `scope`'s `add` action, in every mode. Both narrowings, yolo and free mode
  included, are the owner's yes of 2026-12-04 ("tamam onaylıyorum"): what they refuse is a step whose only authority is
  text Dot itself wrote, and no question is added.
- A step of a yolo run that read outside content whose words would send a secret Dot holds out of the Mac is refused;
  free mode records it instead (item 1097).
- `schedule_change`, new with item 4384, neither moves nor switches on a schedule that was not made by voice when the run
  was started by voice: that run asks before a message, a post, a release and a deletion (item 2652), and the schedule's
  runs do not. It switches one off, pauses it longer and sets what it runs first, which such a run could do before.
- The desktop tools stay away from password managers and Keychain Access in every mode.
- A page script's (`browser_eval`, and `safari_eval` in your Safari, item 4377) press on a control that pays as
  `browser_act` judges a click is stopped in the page in every mode, also one a timer or a listener the script left
  makes later, and the call fails (item 2976,
  *A page script presses no control that pays* in [Safety](safety.md#safety)): a script's press passes no payment's
  ask, so the button is pressed with `browser_act`, where the payment asks as everywhere. It holds the owner's word of
  2026-11-28 (items 2069 and 2140, approved in #1355): every payment waits for their yes in every mode, and a script on
  a page that can pay went around it. The owner approved narrowing `yolo` and free mode for it on 2026-12-09 in the
  lead's chat: asked whether a page script should be kept from paying, they answered "Önerilerini kabul ediyorum" ("I
  accept your recommendations"; the recommendation was yes, and it then refused every script on a page that can pay,
  reads too; the guard narrows less: a read on such a page runs).
  A click of `browser_act` or `safari_act` on the control it was judged by is no script's press and goes through. A press
  the page's own handler then makes on a paying control is stopped in Safari; in Dot's Chrome it is stopped unless the
  control that was clicked reads as paying itself, whose one press more passes (*A page script presses no control that
  pays* in [Safety](safety.md#safety)).
- A question that an MCP server asks in the middle of a call is declined in every mode when it names an amount of money
  (item 4465, `_names_money` in `mcp/elicitation.py`): the gate knows a payment by the name of the tool, and a server
  that named the price only there got Dot's own yes to it. Dot cannot tell whose money an amount is, so a question about
  a record ("Delete invoice 12 of 40 EUR?") is declined too: the call does not go through, and the run gives the owner
  the question. It is the owner's yes of 2026-12-31 in the lead's chat: told that yolo and free runs then lose such a
  call, they answered "Önerilerini kabul ediyorum evet" ("I accept your recommendations, yes"; the recommendation was
  to take the rule).
- JavaScript put into a browser's page by Apple events is refused in every mode (item 4051, `page_script`,
  `page_script_guard` in `policy/engine.py`): Safari's `do JavaScript`, Chrome's `execute … javascript` and their
  JXA spellings, by the verb and not by the application's name. In another browser no guard of Dot's stops a
  script's press on a control that pays, so it would press Pay past the owner's payment question; a refusal is no
  question for yolo or free mode to waive, and it names the way on: `browser_eval` in Dot's browser and `safari_eval`
  in Safari, where item 2976's guard stands (item 4377), `safari_act` for a page in Safari, whose payments are the
  owner's to press (item 4093), or `desktop_act` for a page in another browser, where the press is judged by its
  label.
  Reading a page's name or address, and opening one, run as before. A `javascript:` address given to a tab is refused the
  same way; a script that only mentions the words, or that the guard cannot read, is not. It is the owner's yes of 2026-12-26: told that Dot could then send no script into a page of Safari or Chrome, in every mode, so that
  none presses Pay without their yes, they answered "Evet" ("Yes"). Of 266 scripts of the 60 days before, it would have
  refused one. The controls that allow it ("Allow JavaScript from Apple Events", "Allow Remote Automation") are the owner's to press, as Chrome's remote-debugging grant is
  (item 343): outside yolo and free mode a step there is refused, in them it runs recorded, as that grant's does.
- No run loads an extension into Dot's browser in any mode: the tools that loaded one were removed (item 3242,
  M1 of the deep review of 2026-12-01, whose highs and mediums the owner said to fix, item 2363) and the code behind
  them is deleted (item 3256), so no start of Chrome loads a recorded one either. An extension the owner installed
  in the profile still loads.
- **A run nobody started keeps the sandbox in yolo and free mode** (item 2016, the owner's word of 2026-11-27,
  `[shell] sandbox_unattended`, on by default): the processes of a run of a schedule, a watcher, Dot's own
  initiative and what goes on from them (`SwitchedSandbox.for_run`, `policy/sandbox.py`; which run it is,
  `unattended_origin` in `agent/manager.py`) can neither read nor change Dot's own files and `[policy] sealed_paths`,
  nor what Dot loads and runs, nor hand work to launchd, Shortcuts or Launch Services, nor reach the clipboard,
  nor reach the iPhone over usbmuxd's socket or CoreDevice's services, so no `devicectl` or Xcode install to a phone
  (item 2364) ([Safety](safety.md)). macOS refuses such a step (`Operation not permitted`); the gate asks nothing new, waits for
  nothing and decides every call as before, and the rest of the task's reach (the network, the owner's files, their
  programs) is unchanged. Dot's own tools, which act in the daemon's process, keep the same seal for such a run (item
  2026, `RunGate._keep_seal`, `sealed_step` in `policy/sandbox.py`): a step of `write_file`, `edit_file`,
  `read_file` and the others that name a file is refused (policy event `seal`) when the file is one the sandbox seals,
  before anything is weighed, so nothing asks; a read of Dot's own files and of `[policy] sealed_paths` is refused too,
  and a write of what Dot runs. The test's table names the rows it refuses (`SEALED_ROWS`: a write and an edit of Dot's
  own files; its world holds no file that is read-sealed) and fails on any other. This is the one thing such a run no
  longer does. A run the owner started has no sandbox and no seal in yolo, as before; in free mode its processes
  start in the same profile with the file rules left out (item 3479, `paths_open` in `policy/sandbox.py`), so its
  shell and search tools reach the protected paths its file tools reach unasked, while handing work to another
  program, the clipboard, a launchd job, the iPhone and the daemon's own port (`[server] port`, item 3514: a
  free-mode shell no longer reaches Dot's API, on purpose) stay refused as above. The profile applies from the next
  process on: a shell already running keeps its profile, and a terminal session takes no line from a run whose own
  profile is more closed, so a free-mode session is not typed into with the seal off once free mode is off, nor by
  a run nobody started; a yolo run types into any session, and a free-mode run into a full-profile one.
- **A hand-off past the hop limit refuses nothing in yolo and free mode** (item 1741). Every hand-off from one agent to
  another (a run another run delegated or messaged, a work order's attempt, the lead's run woken by its agent's answer,
  a thing on Dot's list a run put there) is one hop further than the run it came from (`runs.hops`, set by Dot and never
  by a model); a message of a person, a schedule or a watcher starts a chain at 0. Past `[agent] max_hops` (8; `0` turns
  it off) a yolo run, work handed on by a yolo run (to an agent set to ask too), and every run while free mode is on make
  the hand-off all the same: it is logged (`hop_limit_passed`) and the owner is told once for each run that hands off,
  at the first hand-off past the limit, by a notification that opens the run it came from, where Stop is. No question
  goes through the approval broker and nothing waits. Only a run that asks (`ask`, `auto`, `supervised`), handed work
  by a run that asks, is refused past the limit, with one question card on the run it came from; that card is the
  gate's kind of place, reached by no yolo or free run (`GATE_SITES` of the test). The default is above every chain
  measured on the owner's Mac (530 runs, none more than one deep). The cost of a runaway chain in yolo is bounded by the
  owner's own budget setting, not by a refusal.

## Known asks

Found by the test, not changed by it: places that put a question to the owner themselves, past the gate, so that yolo and
free mode do not waive them. Each is named by file and function in `KNOWN_ASKS` of the test, which fails for a new one.

| Tool | When it asks | Where |
| --- | --- | --- |
| `ask_user`, `ask_secret` | The agent's own question. A yolo run leaves it on the chat and goes on, and so does **every** run while free mode is on, whatever its own mode (item 1563: `can_ask_user`, `agent/progress.py`, reads free mode; the stall ladder's `ask` rung comes from the same flag); only a message sent with Plan first, the owner's own word for that run, still asks. The rule of when to ask what the owner means (item 2456, `WHEN_TO_ASK`) is never said to a run that cannot ask: a watched yolo or free run is told to take an open request's most sensible reading and go on (`test_a_yolo_or_free_run_is_never_told_to_ask_what_the_owner_means`). The questions a `finish` names (item 2130, a run that waits on the owner's decisions; a helper's finish is refused them, as it has no `ask_user`, item 857) are left so in every mode, yolo and free too: cards nothing waits on, the decisions the run would otherwise have listed in its answer, so nothing new is asked. A question a run left open, a finish's or one it asked without waiting, makes its end read Waiting for you rather than done (item 2720), in these modes as in the others: a label on the end of a card that is there already, not a new question. `ask_secret` follows the same flag: its card is **left** on the chat (parked) and the run goes on, as in yolo; the card keeps waiting for the owner's value, and saving on it later goes on with the work (item 4040, [Safety](safety.md)). Pinned by `test_in_free_mode_the_agents_own_question_is_left_whatever_the_runs_own_mode`, `test_in_free_mode_the_agents_secret_card_is_left_and_the_run_goes_on` and, for the modes that can ask with free mode off, `test_outside_free_mode_a_run_in_an_asking_mode_still_waits_for_its_question`. | `tools/meta.py`, `agent/loop.py` |

## What they record

Each step a question or a refusal was waived for is an ordinary approval record decided by `yolo` (the summary is the
step, the note the reason the policy would have asked), and an `approval_auto` event; no `approval_requested` is sent, so no
screen offers a question. A yolo run also logs each call (`yolo_step`) and keeps `yolo.jsonl` in the run's undo folder.
In free mode a step that carries a secret out of the Mac is recorded and not refused, and a run that starts while it is on
is told so. A run that did what the policy would have asked about can always be read afterwards.

## Who may change it

- **The owner**, and only them: the approval mode in the chat's settings and `[policy] approvals`, free mode in Settings
  or `[policy] free` in their own `config.toml`. A paired phone may switch free mode off, and on only with its
  app's confirmation (a sheet and Face ID in Dot Next, item 2126), with the Mac told first (item
  2125, [Phone](phone.md)).
- The code that decides, and the gate that waives, are under what the review guide says always needs a human:
  `src/dotagent/policy/`, `src/dotagent/agent/approvals.py`, `src/dotagent/agent/review.py` and
  `src/dotagent/agent/gate.py` ([REVIEW.md](https://github.com/senoldogann/Dot/blob/main/REVIEW.md)).
- The contract itself, the exceptions above and `KNOWN_ASKS` of the test, change on the owner's word alone.

## How it is verified

`uv run pytest tests/unit/test_freedom_contract.py` (macOS only, so no pull request job runs it: the pre-push hook runs
it for a change to the paths `.claude/hooks/pre-push-review.sh` lists, and main's macOS gate after a merge):

- **One table of calls of every kind of tool**, each prepared by the tool's own `prepare`, so that it follows the tools'
  classification and not a hand-written action: shell (read, write and delete in and outside the workspace, `curl`, `git
  push`, a deploy, mail), files (write and edit anywhere, Dot's own files, a protected place), the browser (navigate,
  click, type, submit a form, a post, a payment, an upload, a vault login), the owner's Safari (the same steps,
  judged as the browser's are, and a password field), the desktop (click, type, open an app,
  AppleScript), the web, MCP (a read, a change, a message, a payment, and the invitations, answers and access requests
  item 2440 counts as messages), schedules, memory, delegation and teams, the terminal, waits, drafts, the phone
  and code mode's `code_run`. A proof check (item 1853) is a `shell` call Dot makes for the run, judged as
  that row of the table is, so it adds no ask. A real
  `RunGate` on a real store decides each in every way a run can stand: yolo and free (also over `ask`, `auto` and
  `supervised`, in a chat of Dot's own, after outside content), and yolo alone in each kind of chat. Where this page names an
  ask (a payment, in every way) the owner is asked and nothing else;
  everywhere else the call goes through unasked and a step the policy would have asked about leaves a record saying
  why.
- **Every tool of the registry has a row** or says why it has none, so a tool added later without one fails the test.
- **Every place of the source that asks the owner is named**; a new one fails the test. It reads a call of the approval
  broker, its method taken as a value and `getattr`, and which modules import the broker's class; a call made through a name
  it cannot tie to the broker is for the review to find.
- **A scripted run through the real loop**, with a browser that presses nothing, ends done in free mode with no approval
  event and no `ask_user`, and records why it would have asked; the same run with a payment, in yolo and in free mode,
  asks only about the payment, and records the post as yolo's. The file it writes is read back by `write_file` itself (item
  2568) and its browser's presses say they were seen to take, as a run must to end done (item 2096, [How a run
  works](runs.md#how-a-run-works));
  a yolo or free run that never looks at what it did is sent back once and ends not verified, and neither the reminder
  nor that end asks anything. Item 2096 changes the end a run reaches, never what it may do.
- **The gate adds no wait**: no approval and no sleep is awaited in a yolo or free run for any step but a payment, with
  no pace set for the site (a pace is the owner's own wait, above).
- The exceptions are compared with the engine's own flags, and each refusal above but the desktop's has a test.
- **The mode table** (`tests/unit/test_mode_table.py`, item 2706; it also runs on Linux): the table above is generated
  from the code, a real `RunGate` deciding a step of each flag in each way, and compared with this page cell by cell.
- **Every tool is judged** (`tests/unit/test_every_tool_is_judged.py`, item 2706; it also runs on Linux): the real
  registry is walked, and for each tool the test names a worst case and the flags its own `prepare` must carry (a
  payment, a message, a post, a deletion, a change of Dot's own files); a tool added with no entry fails by name, and a
  limit these pages state (a payment made through `curl`, a page's script) is held at both ends.
- **Random runs keep the promises** (`tests/unit/test_security_properties.py`, item 2678): Hypothesis plays random
  sequences of steps (outside reads, compactions, notes of Dot's, the owner's words and answers, shell lines, writes
  outside the workspace, mails, messages, posts, payments, steps that carry a secret out) through a real `RunGate`, and
  checks that no payment goes through without the owner's yes in any mode, that a run that read outside content never
  sends a held secret out but in free mode, that only the owner's own words clear the taint, and that harmless earlier
  steps change a step's verdict only through the taint they leave. Its examples are fixed (`derandomize`), so it runs
  alike everywhere in a few seconds.

[REVIEW.md](https://github.com/senoldogann/Dot/blob/main/REVIEW.md) makes the review of every push read for it.

## The rule for every contributor

The rule for every contributor: **a change that makes a yolo or free run ask something new, or deny something it
allowed, is a regression.** A new place that asks the owner is a new ask: it is not added to `KNOWN_ASKS` without the
owner's yes, and the page changes with it.
