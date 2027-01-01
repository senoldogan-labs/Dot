# Runs and tools

## How a run works

A run is a loop. The model answers with tool calls; Dot checks each call against the [policy](safety.md#safety), runs the ones
that pass (up to `parallel_tools` at once) and hands the results back, until the model calls `finish`.

Before its first model call a run reads what it starts with, and what needs nothing else it reads at once (item 1918):
the model's profile, its agent and the team, the accounts signed in, the skills offered, the notes recalled for its
goal, when a model last answered in its chat; the first of them that fails ends the run with
its error, as before. The profile counts each finished run's events once and again only when they change, and a skill's
frontmatter is parsed again only when its file's text changed. The `model_call` event carries the call's `seconds` and
`first_token_seconds`: how long it took and when its first word came. A reply that is tool calls and no words is timed
at its first call's start (item 2303), and a step on your Claude plan leaves a `model_call` of its own too, timed from
when the model was asked (your message, or the end of the calls before it) to the step's end, its first word when the
reply began. A run you started in a chat records once when its own first words streamed (`first_text`, `{"seconds",
"model", "says"}`, from the run's start, `agent/first_text.py`), which the *Looking into it…* line does not measure; a
run Retry started names the run it was sent again for (`retried`, `{"retry_of"}`; the phone sends `retry_of` with `POST
/api/runs`).

While a step's model writes a tool call, which a long file or command makes slow, the run's live stream sends
`tool_preparation` (item 4008), `{"step": 7, "preparing": true}`, and the phone's work line says "Preparing the next
step". It says only that a call is being written: none has been sent, allowed or started. Dot's own models and your
Claude plan both say it. It is told once until a retry starts the reply over, on the plan once for each call, and
`false` follows when the reply ends, fails, is stopped or is cut short by a message of yours. Both are live only: never
stored, never replayed and never read by a model. A `false` can be lost on a slow connection, so the phone also ends the
sign at anything the run does next, at a disconnect and at a gap; it is not ended by time, since a long file takes
minutes. A provider whose stream does not mark a call says nothing.

While a command of the `shell` tool runs, a chat that is open sees the end of what it has printed under its opened step
(item 4021): the live event `tool_output`, `{"call_id": "…", "text": "…"}`, at most once a second and at most 20 lines,
each in place of the one before. It is live only like the sign above, nothing is made for a run nobody watches, and
the result the model reads is the same with and without it. The text passes the masks of a finished result, over far
more of the output than is shown. What cannot be judged yet stays back: a line that has not ended, a private key and a
list given to a secret's name until they close, a known secret of several lines until it is whole, and a line too
long to keep.

Every run's prompt, on Dot's own models and on your Claude plan, tells the model to analyse thoroughly and recommend
boldly (item 1023, your word of 2026-11-07): an analysis weighs every side that matters, its evidence, risks and costs,
and a recommendation names the option it would take and why, even a big change, rather than a cautious list. What a
run does is still what you asked.

`GET /api/prompt` previews a new tool-capable chat (`mode` also accepts `task` and `research`). It masks known secrets
and assumes configured helpers have keys. It excludes turn history, recalled notes, debugging addresses and provider wrappers.
The Mac and paired phones can `PUT` `{"text":"…"}` (up to 20,000 characters, no secrets) at
`/api/prompt/sections/<key>` or `DELETE` to reset. The preference keys `owner_instructions`, `owner_persona`,
`owner_style` and `owner_workflow` take nonblank text and stand after the rules; they grant no permissions. Every
rule section is editable too (item 3210): a saved text replaces the built-in section where it stands in later runs,
saving it empty empties the section, and `DELETE` brings the built-in text back. A section a run does not have
(its tool is not offered, there is no agent or lead) stays out of that run. Safety sections carry `safety: true`
and a `warning` naming what only the text holds and what code still enforces, for the phone to show before saving;
saving one is never refused for being a safety section, and the other sections' `warning` is `null`. Approvals, the
vault and the secret guards are code, not prompt text, so no saved section changes them. The limit is 20,000 Unicode
characters per key and 40,000 total. Use `editable` for edit access; listed parts are edited on their own pages
and refuse here. Invalid saved text returns 422 naming the section; runs omit that text while keeping valid
siblings. Replace or reset the invalid section.

A chat keeps its turns on one page (item 374): each earlier turn reads as its question, what it did and its answer,
with no "open run" to hop through. The work log is in event order. Two or more consecutive successful calls make one
row, folded by default, such as “Ran 2 commands and read 1 file” or “Took 2 steps on the Mac.” Open the row to see each
call and open a call for its arguments and result. A running, failed or redirected call has its own row. Thinking has
its own “Thought” disclosure between the calls or before a message. Pages and cards the run showed stand where they
came. Settings › Chat › **Fold steps**, on until turned off, starts a finished task's “Worked for …” line folded.

How much of the work a chat shows is set in Dot Next ([Phone](phone.md)): Settings › Appearance › **Steps in chat**
(**Show all**, **Hide successful**, **Hide all**, the default, or **Zen**), and Settings › Chat › **Show steps**, which
a chat's This chat sheet overrides for that chat alone. While a run works, one line under the conversation says what it
does now, in a few words from its latest event, with the face of who works: "Typing…" while the model writes,
"Thinking…" while it streams its thinking, and for a file, a search or a page what it is about ("Reading README.md…",
"Searching the web for “Dot”…", "Reading github.com…", one line cut at its end). A command is said by
the title its model gave it (item 4000), and by "Working…" without one; the command itself stays in the steps. Other work has its own words ("Working
on the Mac…", "Waiting for Scout…" for a message to an agent, and so on). The words change only when an event changes
what the run does, never on a timer while the same work goes on. States of their own are said too, each from its event:
"Waiting to start…" for a run in the queue, "Waiting for you" while an approval asks you, until it is answered (a
question left for later is no wait), "Waiting for you to step away from the Mac" while a desktop step waits for nobody
to touch the Mac (item 2222), and "Stopping" once Stop was pressed, these three still and without the "…" (item 2662).
Pressed while the run works, the line shows the steps; while those steps draw what the run does, the line says only
"Hide steps" (item 2240).

What the run says on the way to its calls ("Checking the domain now") is its work told, not a message (item 1131): it
folds with the steps, and the line says the newest of it while the step's calls run ("Checking the domain now…"); shown
with the steps, it reads as a quiet note among them, named a progress update to a screen reader, where the answer is
named Answer (item 1182). No model says before its words whether calls follow them, so what they are is known while
they stream only where the run's own rules say a reply with no call is not the answer. In Dot's own loop, once a task
or research run used a tool, short of its limit and of the last time it is told to finish, they are an update from the
first word and stream folded with the steps (item 1162; 443 of 498 steps with words in the owner's week went on to
calls). Elsewhere they may still be the answer: every step of a task on OpenCode, whose last reply is the answer when
it calls no finish, and of a task on Claude Code, whose last reply is the answer once it was told to finish as many
times as Dot's own loop tells it (item 1694; 45 of 68 of the owner's Claude Code tasks in a week ended with no finish
before), and a first step. Those stream in sight (item 1166), drawn as the message they most often stay (item 1182),
and their step's end makes them the message when it calls nothing, or nothing but finish, or folds them with the steps.
Nothing is said that the run is not doing: while it writes a message the line is not there.

A step that waits on something is said on a quiet line of its own in the line's place (item 1909): the terminal's mark,
“Waiting · pull request #554 is merged”, **Details**, which opens what it waits on under the line, and **Stop** on a
`wait_until`, which ends the wait and not the run (item 4413). Neither line stops the run (item 2982, the owner's decision of 2026-12-09: the composer's send is the run's **Stop** while the run works and the
box is empty, and the Send again as soon as there are words, which steer the run; `/stop` stops the run from the box
too). Once the run is over, **Show all** and **Hide successful** fold its steps under “Worked for 2m 14s”, how long it
took, pressed to show the steps and again to fold them back (items 1904 and 2662); **Hide all** draws that line only
with Settings › Chat › **Show working time** on, which is off until turned on (item 2861). A run that took no step of
its own leaves no line either way. Holding an answer offers to show its steps too (item 1064). Approvals, questions and
messages stay in sight whatever is chosen.

With **Show steps** off (items 1915, 1976 and 2128) the chat is told as a conversation: no call, thought, restart or
change of the memory is drawn while the run works or once it ended (a failed one neither, and no *Worked for* line),
unless you open the work from the line below while it goes on (item 3999); the pictures of its steps always show;
what the run says on the way to its calls is drawn as one of its messages and stays where it was said; a call is never
a message of its own (the owner's word of 2026-11-27: stacked "Code run" and "Running a command" lines read as noise).
The one line under the conversation says what the run does now, in plain words and never by a tool's name ("Reading
README.md…"; a tool with no phrase of its own is "Working"), and wears the bot's face; pressed, it opens the steps in
the chat until it is pressed again or the run ends (item 3999). The line says the call at hand rather than words already
shown above it (item 2472).

While a task you started in a chat is at its own work (a call, its model typing or thinking), the line says in a few
words of your language what it is doing ("Gistsmith için kanal araştırıyor") (items 2555 and 2556,
`agent/work_words.py`, `[agent] work_words`): the main model writes them from your message, the first line of what the
newest step said and its last four calls (each tool and the one argument that says what it is about, masked as a
`narration` names it), never from a page or a mail, each time the step changes and at most once every 6 seconds, as a
`work_words` event the task's model never reads. Only while the chat is open (item 4304): a step nobody saw is
passed over with no call, and coming back to the chat mid-step gets a later step's words, the line saying the step's
own words (or the last phrase told) until then. The chats list, the Live Activity, a push and a voice call never
showed these words. Its calls are the task's
own, counted in its usage; a call that fails
or takes more than 15 s is logged and the line keeps the step's own words. Waiting to start, for you, for you to leave
the Mac and for its stop are said as before. A schedule's, a helper's or a review's task has none. The daemon still
records a `narration` event beside a call's `tool_call` (`agent/narration.py`), in every harness; no model is asked for
it, and Dot Next draws it as no line.

A task you start in a chat says its first words the moment it starts (item 2018, `agent/first_words.py`, `[agent]
first_words`, switched live in Settings › Chat › **Say a first line at once**, item 4411): *Looking into it…* at once, then in its place a line of the main model of what Dot looks at first,
written from your message and, in a chat with an earlier exchange, that exchange too (item 3558: the previous message
and what Dot said to it, a question it still waits on named as one, so a short follow-up's line fits the chat it is in;
a chat's first message is written from that message alone) while the task gets ready and takes its first step ("Looking
at your calendar first."), spoken to you, in the informal you where your language has one (item 2267). The line is told
only while the task has said nothing yet (no words of its own, no call, no question): once it speaks the call is
dropped, so the line is never a second voice beside the task's own words, and a model that fails or takes more than 12
s leaves the first words as they were. The task's own words take their place (item 2573, the owner's chat of
2026-12-03, where the line stood in one bubble and the answer came in a second): once it writes words drawn as a
message (its answer as it streams, or a message with no call after it) or ends with an answer, the first words are no
longer drawn, live, on a chat opened later and in an earlier turn, so your message gets one message of Dot's; a task
that ended with nothing of its own keeps them. Neither is a message the task's model reads; the line costs one short
call of the main model and nothing of the task's steps. A schedule's, a helper's or a review's task has none, and a message
said in a call keeps the words said at once: no model is asked for a line there (item 4337).

The first task of a new chat, typed or spoken, also asks the main model for the chat's title (item 2261,
`agent/chat_title.py`, `[agent] chat_titles`): a few words about the request, in your message's language, without a
“Chat title:” label in place of its first line cut at 60 characters, written only while the chat still bears that first
line, so a name you typed meanwhile stands; a model that fails or takes more than 20 s leaves the first line. The
lifecycle stream (`/api/stream`) and the list's stream carry the task's `chat_titled` event (item 2900); Dot Next reads
the new title on the chat's `thread_changed` (a title moves its revision).

A task your message starts in the app is told, in the note under your message, how its answer reads (items 2266 and
2953): short by default, the outcome first in one plain sentence, then only what you must know or do next, in at most
four short paragraphs or a short list, and one short offer when there is an optional next step beyond what you asked
(in yolo and in free mode no offer: a next step Dot can take is taken and reported, item 3609); no restating of your
request and no evidence dump, command output or file list, which the task's steps keep; details, file lists and proofs
only when you ask for them or when they are the deliverable; a text you asked for (a report, an analysis, a draft, a
list, code) whole. The goal check reads the task's record of what it ran and saw next to the answer, so the proof does
not need to stand in the answer. A helper's report, a schedule's answer and a review keep their own form, and a message
on a channel its own ([Channels](channels.md)).

A helper at work stands as a row at the chat's end, under what Dot does now and also when no run of the chat works
(item 4407): who works, on what, for how long, a tap to its chat and its Stop. Three stand at most, and from two up a
line over them says how many work and opens the list of all. Among the messages there is none (item 2677): no row of a
helper, no group of them and no "Message from <bot>", and the row goes when its helper ends. The
**Helpers** line of the chat's ⋯ menu counts those at work and opens the same list (item 3999), each opening
its own chat (This chat › Helpers lists them too); what a helper answered still reaches the run that asked it, and a
work order's report still stands as Dot's note. One thing of a bot's run is told in the chat (items 2719 and 2738):
when its run ended failed or was stopped, a line says so, "Scout failed" or "Scout was stopped", in every way of
showing the work and in every turn of the chat, and none when a work order's report tells that attempt's end. A helper
that is no bot's message, a run that ended well and a run still at work have no line.

A helper's chat shows its steps as the chat that started it does, unless its own This chat sheet chose, and opens as
the bottom sheet from the chat's Helpers sheet; a helper is listed by its goal's first sentence, a label it opens with
("Task:") left out, and what it does names a file by its name, never its path. Every list of helpers, This chat ›
Helpers and the Helpers sheet, draws one row (item 2760): the face of the bot at work with a ring or dot in the colour
of how the helper stands, who works on it (the bot's name the daemon sends, else its job, item 4407) and "· Working" in that
colour, its time and a chevron, and under them its job (a work order's attempt by its order's title); never its
provider, model or level, which its own This chat says; the Helpers sheet adds what it does now as a quiet third line
and a Stop glyph of the row's size (the owner's look of 2026-11-28). The This chat sheet leads each row with its glyph,
the model's with its provider's mark, and its Cost row says the run's estimated dollars ("~$0.42", "On a plan", "Cost
unknown"; the tokens from a Mac that gives no estimate).

A run says what it does as it works, in a short line with its calls, as a colleague would in a chat ("On it: …", "Found
it, now …"): those lines are its messages in the conversation. A long chat draws its newest messages and steps first;
scrolling up to *Load earlier activity* draws the older ones the phone holds, then reads older turns from the Mac (`GET
/runs?before=`), and Find in chat looks through all of them (items 2115, 2633 and 2673).

**Dot's mascot** stands in the header of a chat with Dot in Dot Next and plays a clip for what Dot is doing
([Phone](phone.md), items 3009, 3064 and 3067). While a task works and neither writes its answer nor waits, Dot's side
of the transcript ends in a bubble of three typing dots, which the live work line replaces, with the visible “Thinking”
caption, while it says what the task does (item 3139); the fold button alone does not. Settings › Chat › **Show Dot in
chats**, on until turned off, turns off both the mascot and its extra typing bubble; the ordinary live work line and
its steps stay. An agent's, a team's and a helper's chat keep their own header, as does a chat opened from elsewhere
(Activity, an agent's page), whose header names the chat.

`finish` takes the `answer` and a `success` flag. The `answer` is the complete message the user reads (the findings,
the figures or the text that was asked for, with the links to the sources), and it is the result of the run: Dot Next
shows it as the last message of the conversation, `dotx run` prints it. A `chat` turn has no `finish`: its plain reply
is the answer (a small model that is offered both writes the call out as text).

- Old tool results and screenshots are trimmed, and the oldest part of the conversation is summarised by the main
  model (Dot's own side work). Dot normally uses a budget of 400,000 tokens (item 2729); for a local Ollama model it
  also respects the smaller window it requests (`num_ctx`, item 2823), a cloud model keeping the 400,000. It shortens older tool output at `context_elide_share`
  (0.6, usually 240,000 tokens) and summarises older messages at `context_summarise_share` (0.85, usually 340,000).
  When a provider rejects a prompt for being too long, Dot uses a smaller budget (stepping back to a gentler cut when
  halving would squeeze below the fixed prompt floor), remembers that smaller ceiling for that model on later steps of
  the run (item 2925), and tries that same step once if
  the prompt shrinks. It keeps your latest message; if that still does not fit, the rejection follows the usual
  error handling. A longer context means fewer summaries and more input tokens per step. The
  summary may use a tenth of the context, of the run's window as well as the writer's, and never more than 1 500 words,
  so a long run's summary does not grow with
  each compaction until every step compacts, and does not cost the main model minutes of writing. A compaction keeps as
  many of the newest messages as fit next to the system prompt, the tool definitions and its note in 85 % of the size at
  which it starts (340 000 tokens), and
  never less than the model's last reply with its results, so the steps after it have room: when that reply's results
  are too large for the window, Dot shortens the largest of them to fit; when they still cannot and you wrote last, it
  keeps what you wrote and summarises the reply before it too. A summary that would leave the prompt over the window
  gives way to the newest part of the conversation as it was. When nothing fits, the run ends with an error that names
  `num_ctx` rather than summarising again (items 2823, 3788 and 3750). A first message far over a window smaller than
  the usual budget ends the run with the same error, before it is sent. The notes recalled for a message are handed
  again after a summary only when they fit; a summary that leaves the prompt above 85 % but inside the window is
  kept, and the run summarises again only once its prompt has grown past that size by the 15 % of the starting size a
  compaction leaves free, or past the window, not at its next step. Its writer may write the words of a summary at its limit and slack and 4 000 tokens of thinking at most (7 000 tokens for 1 500 words, item
  1191: a writer that ran on wrote 35 060 tokens in 400 s while its run waited; a writer on the Claude plan,
  `claude_code`, is not held to it, as the `claude` command takes no such limit). It is tried three times: a summary
  cut off at that cap is asked again once, whole and shorter and without reasoning, a summary far over the limit is
  asked again with the limit and the overrun in front, and one that lacks a section (a section is there as a heading,
  not as a word of a sentence) is asked again once with the missing sections named and
  the first draft carried along. One that names a path, link or id found nowhere in the conversation is asked again
  once too, within those three tries, with the names carried along (item 3751); the first draft stays unless the new
  one names fewer and lacks no section the first had. When the main model gives no text,
  a summary far too long or cut off at its cap at every try, an error or a timeout, the run's own model writes it, and while the main model is paused after
  a quota, rate-limit or key error (see `standby`) the run's own model writes it without asking the main one (item 240);
  the `compacted` event names the main model's problem; when neither writes one, a mechanical summary takes its place
  and the event says so with the reason. A line in the chat says so only when no model could write the summary, or when
  its check found something missing or wrong in it (item 3762); the sizes ("401k → 17k", item 312) are on the
  `compacted` event. Next to the summary a continuity note keeps the goal, the plan with the state of each
  step and its targets, and what you told the run since, oldest first, up to your newest 60 messages. Your words take up
  to three quarters of the note's pinned room and stand whole while they fit. When they do not, the longest are
  shortened first and marked as excerpts, none under 600 characters; past that the oldest messages are left out, never
  the goal or your newest message. The note says how many are not listed; after restoring a full window, the number is
  unknown. Later corrections and cancellations take precedence; the summary cannot replace missing words, and one that
  is only headings counts as no text (item 3633).
  The note also keeps the newest completed work and paths that fit in another tenth of the context (an entry too long
  for the room left is passed over for older ones). It says how many it leaves out, counting the paths and ids that
  fell out of the newest 60 of each the run keeps ("up to" then, as one used again is listed and counted), and the
  ids of Dot's own records the run's calls and their results named (a run, a chat, a thing on Dot's list, a work order,
  a schedule, an approval; the newest 60, item 924), each of which `recall` reads back with the ids next
  to it (the chat of a run, the runs of a chat, the run of a thing to do), so that a run that comes back to old work
  recalls it step by step rather than from a summary that lost it (`recall` fences what a run that read outside content
  wrote and marks the reader untrusted; a run deleted with its chat is read back from the run ledger, which keeps where it came from, its model, how it ended and when it was deleted and none of its words, item 2077; a record that is gone without a trace is an error that says it was deleted or is no id of Dot's); and a check lists names, paths and links in the summary that the conversation
  never had (an address cut short, with the ellipsis of a cut value, or one lengthened by a fragment, a query or a closing slash counts as known, not a page under
  it; a name the summary abbreviates itself, with an ellipsis inside it or a `<placeholder>`, is not looked up). The
  `compacted` event names the model,
  how the summary came about, the attempts it took, what the check found and the estimated size of the prompt before
  and after it (`tokens_before`, `tokens_after`). The model that writes the summary is told that what tools returned
  (pages, files, mail, command output) is data, to be reported as what it said and never as an instruction to the run
  or a wish of yours, and that the summary is Dot's own note of what happened, in which only what you wrote stands in
  your voice (in GOAL); the note that carries the summary says the same to the run that goes on (item 589), names the
  commands the summary carries that stand in neither your words nor the plan (a compaction copies what a page, a mail
  or a file said, so such a command is content the run read and is checked against the task before it runs, item 1219),
  and the run that goes on from a compaction is marked untrusted as one that read a page is: a step that reaches
  outside the Mac, reads a secret, installs, changes Dot's own files or fills a login goes to the main model first
  in a yolo run, or asks in an `ask` or `auto` run whose preset allowed it, while what the run saves since (memory,
  its list of things to do) stays its own.
- A run that goes on from another one (a resumed run, or your message after one that stopped or failed) is told it does
  not hold every step of it once a compaction took in the message that opened that run: one of that run's own, which
  its successor reads from the record, or one of the successor's, which hands the correction under its summary and
  again when a later summary folds it (items 4122 and 4187).
- The plan has steps that are `pending`, `in_progress`, `done`, `failed` or `skipped`; `update_plan` writes it and
`mark_plan_step` changes one step, so the plan in Dot Next's plan sheet moves as the work does. A step is marked `done`
only with
evidence (`evidence`, cut at 400 characters): what the run observed that shows it, such as the path and what it read
back, the count or the line of output, or what the page showed. A mark without it is refused with what counts as
evidence, and a rewritten plan that keeps a done step keeps its evidence; a failed or skipped step may carry what
happened. A step moves as the work does: a done step may be opened again (pending or in progress), a failed or
skipped one tried again or marked done with its evidence, but a done step is not marked failed or skipped; the plan is
rewritten for that. The evidence stands in every note that carries the plan and in the goal check.
Dot also judges a step marked done by the run's own record, not by its words (item 1745): by the tool results of the
time the step was open (from the first plan of its newest open stretch; from the run's start for a step written done at
once). It is **shown** when one of them shows anything (the step keeps the ids of the newest three calls, `shown_by`),
**unverified** when the newest browser or desktop act of that time left a step that was not seen to hold and no read,
look or command came after it, and **none** when no tool result of that time shows anything. The mark is kept either
way; one that is not shown reads `[done, not verified]` in the plan the model reads
its result says why and to mark it done again once a look shows it (a mark judges it again),
and the run's account lists it. A step a helper's report closed is not judged. A
step that must wait for others names them (`depends_on`, step numbers; a cycle or a number outside the plan is refused),
the plan reads `(after 1, 2)`, and the result of every plan change says which steps are
ready now (open, waiting for nothing open or failed) and which are held by a failed step. Steps that are ready together
are independent, so the run can hand each to `delegate` in one turn, naming the step (not one with a `brief`, which
went to its helper already, below: delegated too, its work would be done twice); the delegated run's report then
closes the step (done with the report's start as evidence, or failed) without a mark of the run's own, unless the
call stopped waiting (below): a report that comes late closes nothing, and the run marks the step itself; a step the plan
does not have (a slip, or a delegate before the plan) does not stop the delegation: the run goes, the result's first
line says the step was not in the plan, and nothing is marked. A `delegate` call waits up to four hours for its
run's report, or until a message of yours reaches the run ([Delegation](#delegation)). **Fan-out** (item 927) does it by the plan rather than by the model: a step of `update_plan` may carry a
`brief`, an instruction a run that cannot see the conversation can follow, and when two or more pending steps with one
wait for nothing open, they run at once as helpers of the run, at most `[agent] fan_out` (3; 0 or 1: none), as
`delegate` runs them (the run's model and bounds, research for a research run), while the plan shows them in progress;
each comes back marked done or failed with its report as the evidence, and the reports are in the plan's result, fenced
and marking the run untrusted when a helper read content third parties can author. A message of yours ends the fan-out's wait as it ends a `delegate` call's (item 3070): the helpers go on in the background, their steps stay in progress, and their reports reach the chat when they end. A single ready step is the run's own,
and a helper's own plan fans out nothing, nor does the plan of an agent whose role leaves `delegate` out. The DeepSeek Harness super-agent article measured that a model left to decide
hands no work to helpers (5 tries of 5), and on the owner's Mac 4 runs of 127 were helpers; more helpers at once spend
more tokens for less time. A run that calls `finish` with steps still open is asked once to close them; the conversation draws no line
for it (item 852), the plan's marks show the steps. A plan can also hold the run's targets (`targets` of `update_plan`,
at most 600 characters): for a goal that names an outcome, what the run will reach and how its own tools measure it.
They stay until new targets
replace them (an `update_plan` without `targets`, or with an empty text, keeps them), are
printed under "plan" by `dotx run`, go into every note that carries the plan (a compaction, a
reminder, a resumed run) and, in goal mode, to the goal check.
- How much help a run gets depends on its model. Every model has the same 400 000-token context (item 2729), and
  `tool_output_chars`, the most one tool result may carry (12 000 characters), is the same for every model. The text of
  a page or an application window in a browser or desktop result takes what is left next to the rest of the result, and
  never less than half the result, so a page is shortened instead of left out. A run carries every tool its model is
  offered; none is left out for want of room. Dot asks Ollama for a context of `[providers.ollama] num_ctx` (65 536) for a
  model that runs on this Mac, where it sets the memory of the model's cache, and `num_ctx_cloud` (262 144) for a cloud
  model, whose tag is `cloud` or ends in `-cloud` (`kimi-k3:cloud`, `gpt-oss:120b-cloud`) and which runs on Ollama's
  servers: these two settings are Ollama's, and a run compacts at 340 000 tokens whatever they are, so one set below
  that lets Ollama cut a long prompt itself. A model of the `weak` tier is reminded in task and research runs, every `reminder_every` steps, of the goal,
  your messages, the plan and its newest actions. `tiers` in `[agent]` sets a model's tier by hand; with
  `scaffold = "measured"` a model is weak when at least `profile_min_calls` tool calls of its newest 30 finished runs
  were measured and at least `weak_refusal_share` of them were refused before they ran (an unknown tool, or arguments
  that were not valid JSON or did not fit the tool). `scaffold = "fixed"`, the default, keeps every model standard.
  Every model, after three acting steps in a row whose `browser_act`, `safari_act` or `desktop_act` calls carried
  one step each on the same page or application, is told once to batch the steps it can predict into one call (each call costs a model
  round trip; `dotx stats` counts the single-step share), and the timeline shows the note; `steer_single_actions =
  false` in `[agent]` turns it off. Every tool result records its channel (a command, an API, the web, the browser and
  the Safari tools, the desktop, or the run's own tools), and `dotx stats` shows the calls per channel and the share of
  the acting calls that went through a GUI: the prompt sends the agent to a command or an API first, the browser second, the desktop last.
- `tool_surface` in `[agent]` decides which tools a run's model sees. `full` offers all of them at every step. `grouped`, the default
  since item 1280, starts with the core tools (files, the shell, the web, searching and saving notes, delegation, skills,
  the plan and `finish`) and the groups the thread already used. The other groups (`browser`, `desktop`,
  `safari`, `schedule`, `terminal`, `drafts`, `accounts`, `phone_app`, `team`, `pages`, `waits`, `recon`, `skills`, `judge`, `codes`, and `mcp__<server>` for
  each MCP server) are
  listed in the system prompt with what they are for and
  their tools, at most 16 of a group: in a bigger group, those that share the most words with the run's goal first. A
  server's line says what the server is for, in your words, Dot's or the server's own, quoted as its claim
  ([MCP servers](extending.md#mcp-servers), item 659). The
  model turns a group on with `use_tools`, by its name, an MCP server's name without its mark or a tool in it (item
  3958). A call to a tool whose group is off runs as any call does (its arguments
  checked, the policy and the approval the same), and only a call that was let through to its tool turns the group
  on; its result then says the group was off and is on now, and the next step offers the group's tools (items 742,
  4098 and 4148). A group stays on for the rest of the run. `auto` is `grouped` for a
  model of the weak tier, and `full` for every other model. A run
  of more than 128 tools starts `grouped` whatever the setting (item 524): some providers take no more in one request
  (Gemini documents 128 function declarations, and OpenAI's API has answered more with a 400), and an MCP server may
  offer any number of tools. The groups a grouped run has on (those its chat used, the servers picked for its message,
  those it turns on) may still bring a request past that; it then fails with the provider's error.
- Both prompts tell every run four rules of work in the user's projects (item 851):
  - in a project outside its workspace, work in a git worktree of its own, never in the main checkout;
  - put a site or an app live only through the project's own release (its CI), never by hand and never from a build
    made for local testing;
  - say of the user's own products only what their source says, and mark what it could not check as not verified;
  - keep to the plan and the timing it wrote, or say first that it departs from them.
- `prompt` in `[agent]` decides how much the system prompt says (item 280). `full`, the default, says how to work and
  has a section for each kind of tool (the web, the browser, the desktop, memory, schedules) with what the tools' own
  descriptions do not say (item 4419), and that a file is found by name
  with Spotlight (`mdfind -onlyin ~ -name`), not with `find` or `grep -r` over the home folder, and with `find` in one
  folder for a hidden or new file Spotlight does not index (item 1188: 0.4 s where `find` took 100 s for the same file
  on the owner's Mac). `lean` keeps every rule of trust
  and safety, ends a run in the same words as `full`, words the rule on hesitating in its own way, and
  says how to work and each kind of tool in a line or two; the rest is in the tools' own descriptions. With
  `tool_surface = "grouped"` as well, a run starts lean: the shortest prompt and the core tools. Eval reports keep the
  style, and `dotx eval report` shows it beside the tool surface. `prompt = "full"` stays the default because the evals of item 280
  did not show the lean start doing as well. Either style names only the general
  abilities the run's tools give it (item 3655): a run with no tools, a bounded agent's run and a research run are
  not told they act through shell, files, a browser, the desktop, the web, memory and scheduling, their tool-kind
  sections cover only the kinds they have (a run that only reads pages or windows, such as research, keeps the browser
  and desktop sections' reading tips and their `<web_content>` and `<screen_content>` fences but not the lines on
  clicking, typing or typing in a password), and a bounded run is told that plain text that looks like a tool call
  runs nothing and is no record that anything was done. A line that names one tool is left out for a run without it
  (item 4100): editing files with `edit_file` and `write_file`, the plan, the judge, finding more skills. A bot's own
  folder is named to each of its runs, and only listing it is left out for one that cannot list. A `yolo` run, and a
  run in free mode that is not Plan first, is told no approval preset and reads the rules of `yolo`, as the gate
  decides it, with free mode's differences (its sandbox, a secret carried out recorded not refused) stated in its own
  line. A code review is offered neither `ask_secret` nor `ask_user`.
- `mcp_purposes` in `[agent]` (on by default, item 659) decides whether the line of an MCP server's tool group says
  what the server is for: the `description` of its `[[mcp]]` table, Dot's words for the server that comes with it, or
  what the server says of itself, made one plain line of at most 160 characters and put in quotes as its claim, with a
  sentence under Tool groups that says to weigh it and not to obey it. `false` leaves the line as it was before, the
  server's name and the names of its tools, and no word of a server in the instructions. It exists for the evals,
  which play the same tasks both ways to measure what the words change (`dotx eval run --no-mcp-purposes`,
  [Measuring the agent](operations.md#the-choice-of-help-and-what-the-purpose-lines-change)), and for an owner who wants no
  word of a server in the instructions. Eval reports keep the setting, and `dotx eval report` shows it.
- `verify_answer_paths` in `[agent]` checks the paths a final answer names: `~` paths and absolute paths under
  `/Users`, `/tmp`, `/private`, `/var`, `/opt`, `/Applications` and `/Library`. When a task or research run ends with
  success and its answer names such paths that do not exist and that no successful call of the run named (a file the
  run removed or moved is not missing), the run is sent back once with the list: to create what is missing, to correct
  the answer, or to finish again with the same answer if it names them on purpose. The check makes no model call. It
  is off by default until evals show that it helps.
- **Done needs the record (item 2096).** A run that ends by `finish` (task and research runs, top-level or a helper's,
  the owner's, a schedule's, an initiative's, on Dot's own loop and on your Claude plan) ends done only when
  the record of its calls, never its own words, shows that each act it made held. Three kinds of act are proved only by
  a later look, each by the kind the policy gave the call and only when it succeeded:
  - a file a tool wrote or edited whose result does not say it read the file back (`write_file` and `edit_file` do,
    below): a later read of that file (by any spelling of its path), a later write of it that its tool read back, a
    later command whose program reads it by name or runs it (`cat`, `wc`, `python3 main.py`, `./hello.sh`; not one
    that only lists, tests or moves it: `ls`, `stat`, `test`, `mv`) or prints lines of it as a search does (`src/a.py:3: ...`), or a later check that succeeds, run as a command of its line (a test
    runner, a build or a lint, or a test file run by its name, such as `python3 test_calc.py`; `pip install pytest` or
    `echo make` runs no check); a listing of names (`ls`) is not a look;
  - an input or a click on a page: a later read of a page of the same site (a snapshot, its text, a screenshot; the
    page a click led on to counts, another site's does not), a script there that only reads (below), or an act there
    whose own count of steps (item 1744) says each step was seen to hold. A script run in the page (`browser_eval`)
    that only reads is no such act: what it returns is the page as it stands, so it leaves no act open and is the look
    at the acts before it on its site (item 2275). Whether it only reads is read from its text by a list of what
    reads, so that anything the list does not name is an act: every call is of a function the script writes itself, of
    one of its parameters, or by a reading name (`querySelectorAll`, `map`, `getAttribute`, a `fetch` with no method
    but GET and no body, a wait);
    it changes only the lists and objects it made itself and assigns only to its own variables; and nothing is called
    through a computed name. A click, a field or the page's content set, an event, a submit, a way elsewhere, a
    request that writes, the page's storage written, code given as text and a function of the page's own called are
    all acts, and so is a script Dot cannot read as code. Of the 250 scripts your runs ran to 2026-11-30, 187 only
    read by this list and each stood as an unproven act; 7 of the 15 runs that ended not verified in those days would
    have had no act left open. Not read: a reading name a page gave another meaning, a GET the server acts on, and an
    alias a script takes pains to hide (a function of the page's handed to the script's own as a parameter and called
    there). Your rules and the policy still take every script as a step of medium risk,
    whatever its text;
  - an input on the screen: a later look at the same screen, or such an act.
  Every other successful call is its own evidence: a command with its exit status and output, a message, mail or post
  its tool recorded as sent, a commit, push or pull request by the command that made it, a value fetched, a schedule,
  a note or a memory saved, a change of Dot's own files
  (a theme), a picture `generate_image` shows the model as it writes it, a helper's report. So is a file `write_file`
  or `edit_file` wrote (item 2568): after its write each reads the file back from disk and compares it with the bytes
  it meant to write, and a file that does not hold them fails the call with the path, the size written and the size
  read; the file changed all the same, so it stays an act the run must look at before it ends done. So does a write
  that ran out of time once it had begun to change the file; one stopped before that changes nothing (item 3703).
  Models forgot the read after many edits, and 16 runs in four days on the owner's Mac ended not verified with
  their work in place. The read-back says the bytes landed, not that they are the right ones: whether the change does
  what the goal asked is still the goal check's to judge, as it was after a read. A file a command writes (a
  redirect) is the command's own record, as before. A failed call proves
  nothing, and a step you did yourself when a rule handed it to you is none of the run's: it is no act, no file the
  run wrote and no evidence (item 2166). A
  run that made no act at all (it read, searched, fetched and answered) needs no evidence. A goal that asks for an
  answer alone is reached by the answer, though the run made calls the answer does not rest on (item 4304); an act
  the answer claims still needs the entry of the act itself, and a page or a mail saying it happened is not it.

  A `finish` with success that leaves such an act open is sent back once with the list (the `evidence_reminder`
  event): read the file back, look at the page or the screen. A second such finish, and any at the run's limit, ends
  the run **not verified**: stored `failed` with `end_reason` `unverified`, its answer kept with the acts under a
  "Not verified:" line, and the goal check is not asked. Dot Next says "Not verified" in amber, on the answer, not
  "Failed"; in the chat list the chat keeps its last words, and while it is unread its row says "Not verified" (item
  2264); the push says "A task is not verified"; no schedule tries it again (its acts would run twice), and it counts
  toward a schedule's switch-off as a
  failure does. A chat turn ends at its reply
  and is not held to it. What the record cannot tell: that a look was careful. A model can read a file back without
  reading what it holds; the goal check, in goal mode, reads the looks against the goal. Nothing is asked or refused
  that was not before, in any approval mode.
- **What you asked for is owed (item 2581).** A plan or a ranked list you ask for in a task or research run of your own
  (your chat or `dotx run`; not a schedule's, a helper's or Dot's own) is owed as a page, as the prompt asks (item
  2575): "bir plan yap", "planı oluştur", "plan ne olmalı", "make a plan", "what should the plan be", "roadmap",
  "ranked list", "shortlist". The verb alone ("plan the launch", "tatilimi planla") is not read: it tells a run to plan
  before it acts as often as it asks for a plan. Only your own words are read: not text in quotation marks, a quoted (`>`) or fenced block,
  a paragraph in brackets (a note a client adds), the attachments or Dot's earlier answers. A request for text wins
  ("metin olarak", "sayfa yapma", "as plain text", "no page"), and a subscription is no plan ("Claude plan", "plan
  limit"). As the run starts it writes an `outcome_owed` event: an id, the kind (`page`), that your words set it, the
  version of the rule and the run whose request set it; it is only ever added to. A run that goes on from another
  (Continue, a resume) takes over what that run did not deliver, and your words there can withdraw it (a request for
  text writes `outcome_superseded`). The page is delivered when the run's record has a `page_shown` event (only
  `show_page` writes one) whose page is a row the same run showed; nothing else is read, no browser, file or command.
  That proves a page was shown, not that it is a good plan.

  A `finish` with success that has not shown it is sent back once (`outcome_reminder`: show it with `show_page`, then
  finish with a line that names it), on Dot's own loop and on your Claude plan; that one send-back is shared with the
  acts above, and a run past its limit, or on OpenCode (which has no send-back), is not sent back. Where the end is
  stored, in the same write as its `run_finished` event, every run that owes something is assessed, whichever harness
  ran it and however it ended (its `finish`, a plain reply, the limit, OpenCode's last reply): `run_finished` keeps the
  assessment (`outcomes`: each outcome held, with the ids of the events that show it, or missing). A run that ended
  done (not waiting for you, not a part handed back, not a finish that says what it needs from you or names a question
  for you) with a page still missing ends **partly done**: stored `failed`
  with `end_reason` `partial`, which only that end writes and nothing reads from the answer, and its answer kept whole.
  Dot Next says "Partly done: the plan you asked for was not shown as a page" in amber, not "Failed"; the chat list
  says "Partly done" while it is unread; the push says "A task is partly done"; Continue goes on with what is missing.
  A schedule does not try it again, and it does not count toward a schedule's switch-off. A wait for you, a stop, a
  failure and a part handed back stay as they were, the assessment recorded with
  them. Nothing is asked or refused that was not before, in any approval mode.
- A run has no step limit. Outside a chat, `finish` does not end it while the plan has a step that is not done, failed
  or skipped: the run is sent back, up to `stall_limit` times, and then the goal check or the progress stop takes over
  (see [Autonomy](autonomy.md#autonomy-approvals-goal-mode-and-the-end-of-a-run)). It ends when the model calls `finish` with the plan closed, when the progress watchdog stops it (see
  [Autonomy](autonomy.md#autonomy-approvals-goal-mode-and-the-end-of-a-run)), when a model call still fails after its retries and
  the wait for a model out of reach, at the default ceiling of 120 minutes or 10,000,000 tokens (or the limit you set),
  or when you stop it. A stop is honoured in the middle of a step (item 3784): during the model call, its tools, a
  proof check or the wait for your answer, and after a reply before its tools run, the run ends stopped and nothing
  more of the step runs. A second stop while the run is still closing up (another Stop, the emergency stop, a restart)
  cuts nothing short: the open card is closed and the results of the calls that had ended stay in the chat (item 3659).
  When another engine is handling the run, Stop also interrupts a waiting Dot tool without waiting for the engine
  to disconnect. It leaves other runs alone and cannot undo actions already sent (item 3980).
  In goal mode the goal
  check can also end it (see [Autonomy](autonomy.md#autonomy-approvals-goal-mode-and-the-end-of-a-run)).
  The check judges this run's request and your words to it, not an earlier unfinished request in the same chat. A
  continuation keeps the owner words it explicitly carries. The separate review of actions still keeps the chat's
  instructions.
- Every end says why it is one: a run's `run_finished` event carries `end_reason`, the same ending the store keeps
  (`store/endings.py`), so a page or the phone says why a run did not end done without reading it out of the answer
  (item 2236). A result the run wrote itself, its report, is its answer and stands whole; the words the daemon wrote
  for the end itself (a fault inside Dot, a stall, a limit, a stop, a restart, a run that never started) stand once, in
  the line that says the run failed. The run as the phone and the API read it also carries `failure_reason`: why it
  failed, in one stable line derived from its status, its result and its
  `end_reason` (`store/endings.py::failure_reason`, item 3250), and `null` for a run not shown failed, one only the
  goal check's own trouble ended among them (item 2981).
- A goal that names an outcome instead of a task (grow, earn, reach, as many as possible, find a way) is held to the
  outcome in task and research runs: the model is told to record measurable targets in its plan before it acts, to
  measure after each round and change its approach when a round brought nothing, and to call `finish` only once the
  targets are met, when the next step needs something only you can give, or at the run's limit, then with `success`
  false, the numbers reached and what is missing. A precise request is still done exactly as asked. A chat is not told
  this: its turn ends with its reply.
- A reply without a tool call ends the turn in `chat` mode and when the run has not used a tool yet. Otherwise it is
  nudged towards `finish`; after `finish_nudges` nudges in a row the reply itself becomes the result. A step with tool
  calls starts the count again, so a status line written between tool steps does not end the run. A run on your
  Claude plan ends the same way (item 1694): a turn of Claude Code that ends after the model worked without calling
  `finish` is answered with the same nudge, a `finish` with plan steps open with the same reminder, and in goal mode
  its `finish` goes to the same goal check, read from Dot's record of its calls, which settles it or sends it back to
  work with its reason, `goal_patience` times.
- A reply the model service cut short (at its output limit, or for another abnormal reason it gave) is never taken
  as the answer, in any mode: the model is told how the reply ended and asked to go on with its tools or give the
  complete answer again in fewer words. Each such reply counts as a nudge; after `finish_nudges` of them in a row the
  run fails with "The model's replies were cut short" and the reason the last one ended with. A reply in which the
  model declined (it ends with `refusal`: Anthropic's stop reason, and a refusal of an OpenAI model, on either of its
  wires) is never taken as the answer either (item 552): with words, it goes the text-based refusal way (the one note
  with the task's grounds, item 1889); with no words at all, it moves to an available standby or main model of another
  family when grounds exist and that model can take the run over (item 4048), else the run ends at once, failed under "The model declined this task" (item
  3043).
- The markup a model writes its tool calls in (DeepSeek's `DSML` tags between full-width bars) is cut out of a reply
  and of a `finish`'s answer before anything is stored, shown or sent to the model again, and the daemon logs
  `model_call_markup_cut` (item 4042). Only markup that stands as a call goes: a call written whole as words, or its
  closing half at the end. A tag that prose or a code block talks about stays. A call written as words is not run. A
  reply that was nothing else, in tags or as a JSON call of a tool the run has, is told once that it was no call, and
  a second one in a row counts as an empty reply (item 4098). Words streamed while a reply is written are not cut. The
  phone cuts the same from answers stored before.
- A call that cannot run tells the model why in one sentence: the arguments its tool needs and did not get, a name no
  tool of the run has, no name at all, or a reply cut at its limit, whose last call may be half-written. Only a call
  that went through to its tool turns the tool's group on (items 4098 and 4139).
- A `finish` in the same reply as a call that did not work (an error, a refusal of the policy, a step kept for you; the
  plan's bookkeeping apart) does not end the run: its answer was written before the model saw the result. The run is
  sent back once with a note naming the call, and the timeline's data has a `finish_after_failure` event (item 552).
- A `finish` that is not the last call of its reply does not end the run either: it gets an error result saying that
  `finish` must come last, the calls after it run as any call does, and the model calls `finish` again once it has read
  their results (item 685).
- A reply the service's content filter stopped (it ends with `content_filter`) while it held words and calls loses the
  calls, and the run goes on with the words; a second such stop in a row moves the run to its first standby model
  that can take it over, as below, instead of ending cut short (items 4139 and 4148). One with no words is a
  refusal, above, to a task with grounds. One with no words of a task without them (item 4217), one with words and no
  call, and any on Antigravity, is no nudge: asked again with the same conversation the model is stopped again (item
  437). The run then moves to
  its first standby model that can take it over, as for spent credits (item 1889), and replies that stay empty after the nudges do the same; with none left it fails
  on its own model, saying that the filter stopped it and that another model would answer (see [Helpers and
  standby](models.md#models-and-providers)); the model is not paused for other runs. A final answer that declines a
  task in scope moves the run, with the task's grounds, to the first standby model, else the main model, whose family
  is not the declining model's (item 2201; this move is not the other-family check that item 2725 removed); a
  model that still declines does the parts it will, and a third no ends the run with the model's words and its page
  offers **Restart on…** (see the same page).
- A run whose end the goal check did not accept, or could not check, is stored failed, and the cause is kept apart on
  the `run_finished` event's `end_reason` (the same ending the store keeps) so that the run's end line, the
  phone and the API do not collapse them (item 2502):
  - `unmet_evidence` — the check ran, and the evidence does not show the goal reached (a continue, or a blocked verdict
    that is not a real wait on you, once the rounds of further work are spent or the run is at its limit). The note
    starts with "the evidence is not sufficient".
  - `provider_refusal` — the model refused the check (it declined, or a filter stopped the reply). The note starts with
    "the model provider refused the check".
  - `malformed_verdict` — the reviewer returned output that is not a verdict. The check asks once more, without
    saying so, before it gives up (`_ATTEMPTS` in `agent/review.py`, with the standby models after it when the
    first one cannot answer). The note starts with "the reviewer returned malformed output".
  - `unavailable` — no model could answer the check (a quota, a rate, a key, a server, a connection, or a reply the
    provider's wire broke, which is not the reviewer's answer). The note starts with "the check could not run". A run
    stored before this as `goal_check_unavailable` is the same cause; a stored `goal_check_refused` whose note is the
    check's own older wording stays that ending.
  None of these is stored done, and a schedule does not try them again. What the owner reads of them differs by who
  failed (item 2981, the owner's decision of 2026-12-09). The check's **own trouble** (`provider_refusal`,
  `malformed_verdict`, `unavailable` and `goal_check_unavailable`) says nothing the owner can act on, and the run's
  work stands: Dot Next shows such a run as a plain finished answer, with no "Not verified" card, none of the
  reviewer's words and no **Continue** (the chat list marks it done, and the push says "A task is done"). The stored
  status and `end_reason`, the `goal_check` event with its `error` decision and reason, the note under the mark (This
  chat, "Did Dot reach the goal?"), the log and `dotx stats` keep the fact. The check's trouble never changes how the
  **agent** ended: a run whose finish said it failed (`success: false`) and whose check then faulted stays that
  failure, stored `failed` with the agent's own words and no note of the check, and is shown as one. A check-trouble
  run that says what it needs from the owner waits on them ("Waiting for you"). The chat's tasks and Home's "while you
  were away" rows, and the face at a live run's end, read the same
  `end_reason` (`ChatTaskView` and `AwayRun` carry it). A check that **found the
  goal not reached** is an outcome the owner can act on and is still told: `unmet_evidence` says "Not verified: the
  evidence is not enough", any other end the check did not accept (`goal_check_refused`), "…: Dot could not confirm all
  of it", not "The task failed" and not that it stopped before it was done, which only a run that was cut off says
  (item 2249); both keep **Continue**, which tells the next run what is missing, and the push says "A task is not
  verified". A helper's final check that finds its goal not reached hands the part back to the run that asked, as its
  own finish without success does (below); a check of a helper that the provider refused, that returned no verdict, or
  that could not run fails the helper with the same cause.
- What one of your bots answered for its part reaches the run that handed it the part; the chat draws no row of it
  (item 2677: until then a folded "Message from <bot>" stood there, items 668 and 2250), but for a run that failed or
  was stopped, which has no answer to show: one line, "Scout failed" or "Scout was stopped" (item 2719). Its own chat, a
  tap away in **Helpers** of the chat's ⋯ menu, holds its words.
- A helper, or a bot another run asked for a part, whose `finish` says it did not reach its goal ends done, handed
  back (`handed_back`, item 2243): its answer says why, its own chat shows that answer and no failure notice, and the
  run that asked reads "ended as handed back" with it, a part not done (its plan step is marked failed), and decides
  what comes next. A limit, a stall or an error of the model still ends it failed; Dot's loop, Claude Code and OpenCode
  all end it so.
- A run that cannot go on without decisions only you can make ends with them as questions (item 2130): its `finish`
  names each one (`questions`, at most six, with options where there are some, the recommended one marked), and they are
  left on the chat as `ask_user` leaves a question, on the one card of the chat's questions (one Submit answers them
  all), while the answer says in a line or two where the work stands. Your answers carry the work on in that chat. The
  run ends **Waiting for you** (`owner_wait`) with goal mode on or off, offers no Retry or Continue, and the goal
  check's words, which the daemon keeps under the answer, are shown only in This chat,
  never as the answer's. The wait is checked against the cards still open, and what
  made it one goes with the end (`pending_questions`, `pending_approvals` and `wait_noted`, on `run_finished`; item
  2502): with no card open, no need said and no such note it is not a wait. `wait_noted` says the scheduler started
  this firing, or the one it resumes, under the note that you were asked already; the note's tag in a goal, a watched
  address or a check's output does not set it (item 3733). A
  finish that says the goal is reached while one of its questions is still open ends waiting too, on Dot's loop,
  Claude Code and OpenCode alike, not done, and so does a run that asked with `ask_user` and went on without waiting
  (item 2720: a question of its task, one it left or one of the run it goes on from, is not settled until you answer
  it, whatever the finish said); an end the goal check did not accept stays failed with its own cause, a
  pending question beside it or not. A question that asks for a secret refuses the finish, as
  `ask_user` refuses it. In every mode, yolo and free too, a question left so is a card nothing waits on, as a question
  `ask_user` leaves there is.
- A finish does not end a run while a question it asked with `ask_user` is open (item 2888). In a run you watch and
  can answer while it works (not yolo or free mode, not a helper's, a schedule's or another run nobody watches), the
  run waits instead: its status is `blocked` ("Waiting for you"), its context is kept, and your answer, or any
  message you send into the chat, goes on in the same run as its next turn, with no new run and no second copy of
  your message. The wait is `[policy] approval_timeout_s` long and is no part of the run's own limits; a finish that
  names its own questions (`questions`) still ends at once. When the time passes the run ends **Waiting for you** as
  before, and a stop or a restart of the daemon ends it as it ends any run; in each case your answer starts a run on
  the chat, whose message shows the answer alone: the request it goes on with is the message of the run that asked
  (the run's goal still holds both for the daemon). A yolo run and one nobody
  watches end at their finish, as before.
- `finish` can say what the run could not do without you that is not a decision (`needs_from_user`): Dot Next shows it
  under the answer, and `dotx run` prints it after the answer. A run that failed so is stored `failed`, but it reads
  "Waiting for you", not "The task failed" (item 1061). A run the goal check found waits on you ends done and waiting
  ([Autonomy](autonomy.md), item 2070), and reads the same. A helper's stands under its report to the run that asked,
  which is told that you have not seen it and asks you itself (item 4381).
- A small model with the full tool list sometimes writes the `finish` call out as a plain message (`gpt-oss:20b-cloud`
  did in most trial runs). Dot does not reinterpret such text: it is nudged first when tools were used, otherwise it
  becomes the result as written. Use a larger model as `main` for task and research runs.
- At most `max_concurrent_runs` runs go at once; the others wait. Delegated runs do not count. The default, 0, sets no
  limit.
- Runs at work at the same time know each other (item 301). Each chat has its own tabs, which no other chat's run
  reaches, and the browser keeps the tabs of a chat with a run at work however long they idle. Each run's model is told
  which other runs are at work, with their goals, the sites of their pages, the applications they drive and the files
  they changed, whenever that changes. A call that would type or click in an application another run acted in within
  the last 120 s, or change a file another run changed since this run last read it (or that it never read), does
  nothing and tells the model why, so that it works elsewhere or reads the file again first. Item 305 closes the other
  paths to the same app and file: a batch of desktop steps stops at the step that moves to an application another run
  holds (the steps before it stay done); the applications an AppleScript names count as driven, so a script into one is
  refused the same way; app names match whatever their case; the check and the footprint are one step taken right before
  the call runs, again after a wait for your approval; the files a shell or terminal command, or a shell line of an
  AppleScript (also one that drives a free application), writes or deletes (a redirect, `cp`, `mv`, `rm`, `tee`,
  `sed -i`, ... and a whole folder for `rm -r`) count as changed by it, as far as the line names them; the files a run
  changed stay its own for the other chats' runs at work after it ends, until they read them again; and the browser's
  mode and its debugging port do not change while another chat's run is at work. The prompt tells each run to leave the
  other runs' apps and files to them and to stop, kill or quit no process or app it did not start. Only the runs of one
  daemon know each other (a `dotx` command that works in its own process has its own; `dotx run` hands its run to a running daemon, item
  1203), a path only the running line knows (`$(...)`,
  `find -delete`, git) leaves no footprint, and a process killed by name (`pkill`) is kept to only by the prompt.
- Runs, their events and their conversations are stored in a SQLite database (WAL mode; the daemon writes through one
  connection, one writer at a time, and waits out a lock held by another process with logged retries before it gives an
  error; a token count that cannot be written is logged, not fatal to the run), so a client can replay them. The
  `run_queued` event of a run of the owner's message (from the phone, `dotx run`, a spoken request, a
  channel such as iMessage, at once or from the chat's queue) also keeps the mode asked for, `mode_asked` (the chat's or the message's,
  Auto too), and why the run got its mode, `mode_reason` (item 2579): `asked` for a mode named, `only_looks` with the
  words found (`mode_phrase`) when Auto chose research, `default_task` when Auto chose a task. A queued message keeps
  them, as it keeps its mode, until its run starts. Runs Dot starts on its own words, and events from before, have
  neither. The end of a run that started is one write: its status, the scores of the notes it used and the event that
  tells of its end are stored together or not at all, and a delegated run whose end could not be stored is an error for
  the run that delegated it. A run that is stopped stops the runs it delegated, and its end is stored after theirs,
  so that its page shows each of them ended (the attempts of its chat's work orders too, item 907: a Stop of the lead, or the emergency
  stop, stops them and cancels their orders, while a turn that ends on its own leaves them going); a run stored the
  other way, before item 197, reads how they ended from the
  database. An end the database refused (a full disk, say) is tried again every half minute until it is stored, with the
  event that tells of it and what follows it (the chat's next message). Before the write, the decided end of a run is
  kept in a private file under `<home>/run-ends/` (item 4086), and removed once the database holds it. A later start,
  or the look for dead `dotx` commands, stores these ends first, at the time they were decided. An end recorded while
  the secrets file
  (`<home>/.env`) cannot be read is stored all the same, its answer, what it needs and the words of its error withheld,
  as they cannot be masked of that file's values; the kind of its error stays (item 3723). The row is marked
  `ending` before that write, so the run reads as ending rather than as still working, and
  a Stop does not add a second end. If even that mark is refused, it still reads `ending` from the end this
  process is holding, and a Stop says the end is on its way. A run that could not be started is stored as
  failed with that event too, so a client that showed it queued sees it end. A run that a crashed daemon left behind
  without a restorable end is marked as failed the next time Dot starts, as ended at its last event (the runs it
  delegated before it), and so is one that a `dotx` command left when it died, by the daemon within half a minute when
  it runs. A restored end is not counted as cut off. With no readable end (the disk refused the file too, say), or
  if the database still refuses the recovered end, ordinary interruption recovery applies. Either interrupted run
  can be resumed, and
  so can a run that a shutdown of the daemon cut off; a run of your chat that the daemon's restart, shutdown or crash
  cut off goes on by itself when it starts again, unless what was cut may have paid, sent or posted (item 1854, see
  [Autonomy](autonomy.md#autonomy-approvals-goal-mode-and-the-end-of-a-run)), and unless it was holding for your ✋
  when it was cut: nothing Dot does by itself takes held work up, what you do does: Continue, a message, or once the run has
  ended a 👎, 🔁 or ❓ (item 4288; Dot's own loop takes a ✋ in before its next step, so one given while a step runs is not
  yet a hold). A schedule's run that either cut off is not resumed on its own:
  the scheduler starts it once more as a new run of the schedule, unless it sent something out (item 1206, see
  [Schedules](memory-and-schedules.md)); that run's page shows a line saying it is a try, with the way to the run it
  tries again. A run of yours that a passing error of the model service ended (a provider error, a timeout) is
  tried once more on its own at once, as a resumed run, when it had made no tool call with a side effect (nothing
  written, sent, paid, posted or deleted, no work handed to a helper, no question asked) and left no call without
  a result, so nothing it already did is done twice; the try is not tried again, a run that did any of those waits
  for you, and so does every other end (a lasting error, a stall, a limit, the goal check's no).
  `[agent] resume = "off"` leaves that run to you too (item 3251). A run you started in the app that the Claude
  plan's usage limit ended goes on by itself a minute after the reset, with its held queue (item 4066); the
  chat says when (`auto_resume_at`), and "Don't go on" cancels it (`POST /api/runs/{id}/auto-resume/cancel`). It goes
  on once, also after Dot restarts or the Mac sleeps through the reset. A start that fails is tried again at most
  three times, five minutes apart; then you are told once and the run waits for you. So it does, and you are told,
  when its last step was cut while it may have paid, sent or posted, as after a restart, and when a row of its chat
  cannot be read, which holds up no other chat (item 4155). The calls of the helpers it started count too (item 4209),
  and all are judged by one rule, also those of a run on your Claude plan (item 4221); a
  helper's late report does not wake that chat, and your next message there starts as ever. Your Resume tap, a starting message,
  Stop, the emergency stop, or moving it to a picked model (item 4048) drops it; a tap that is refused, as while the
  plan's window is still used up, leaves it waiting, and you are told when a run you did not start (a schedule's in the same chat)
  takes its place. A waiting message goes on after it. A run that goes on, by itself or by your tap, takes the
  stricter of its own approvals and those its chat has got since it started, by your choice there or by a new default
  of its bot or of Dot; a task takes those of the chat it is a task of (item 4209). One that was started freer than
  its chat stays so. One that meets the limit again arms again only after a tool step, at most five times in a
  row; no
  reset named, or `[agent] resume = "off"`, arms none. The chat's next queued message is not held by
  that failure, though: it starts on its own after a failed run, as after a done one, unless the model declined the
  task, a limit (of minutes, tokens or the plan) or a stall ended it, which hold the queue until you resume it, or,
  for the plan's limit, until the run goes on by itself after the reset (item 4066), as your stop and the
  emergency stop do (item 3129). A queue held because the daemon crashed stays held while the
  resumed run works, and opens when that run ends done or fails in a way that moves the queue. The queue of a chat
  whose cut run the daemon did not resume when it started (a run of a messaging
  app, a schedule or `dotx`, a helper's, one with a call held back, or any with `[agent] resume = "off"`): nothing would
  end it done, so the daemon holds the queue as it starts and the chat offers **Resume** (item 2716). A resumed run
  keeps the ledger and the progress ladder of the run it goes on from when those were stored, and one the daemon
  resumes on its own keeps the goal check's rounds and the plan's reminders too, while a run you resume by hand starts
  them again (item 3070: one that failed with "the goal is still not reached after 4 rounds" failed again at its first
  finish),
  and its note says so; when they were not, or cannot be read, the note says they start again (see
  [Autonomy](autonomy.md#autonomy-approvals-goal-mode-and-the-end-of-a-run)). What the calls before the cut showed goes
  on too, whoever resumes it: an act the run made and never looked at holds its end as it would have without the cut
  (item 3786). A run stores them, masked as its events
  are, as each step begins, after its calls and after a compaction, the newest alone kept (item 2272); a step that changed
  neither, under the same secrets Dot holds, stores nothing new, and a string masked once is not masked again while
  those secrets stay the same; a secret Dot comes to hold mid-run is masked in all of it at the next store (item 2320).
- What Dot starts in a process group of its own (a run's shell command, terminal session, Claude Code program or
  code-mode script, and OpenCode's server, which serves several runs and is none's own) is written down while it works,
  one file under `process-groups` in Dot's home (its process group, when its leader started, the run if it has one, the
  start of its command, and the Dot process that started it), and forgotten when Dot ends it or is done with it (item
  1670). A crash or a `kill -9` of the daemon leaves those groups at work, adopted by the system: a `claude` program
  spending your plan, a build or a loop, out of reach of any Stop. When Dot starts again, before anything else runs, it
  ends each group whose Dot process is gone and whose run, if it has one, no longer works, with SIGTERM and, 3 s later,
  SIGKILL, and logs `orphan_group_stopped` (the group, the run, the kind, the signal). It ends a group only while it is
  still the one written down: its leader started at the same microsecond, or, its leader gone, each process left in it
  started after that leader did; a process that only reuses the number is never signalled. The groups of a `dotx run`
  that still works are left. The note of a run that goes on from one of those runs (a resumed run, a resumed helper)
  names what was stopped ("a shell command started at 10:41:05: npm run build") and says it no longer runs. A clean stop
  or restart ends its runs' groups itself, as a Stop does; what a terminal session the daemon's end closed was doing is
  not named.
- The Claude Code program of a run on your Claude plan that is cut off from outside (it ends before its result and
  nobody ended it: killed, crashed) does not end the run (items 1580 to 1582). Dot logs how it ended
  (`claude_code_program_cut`: exit code, signal, the end of its stderr, its steps, the seconds since its last line;
  `claude_code_programs_ended_together` when several programs are cut in one second) and, unless the cause is Dot's own
  (your Stop, the emergency stop, the daemon's stop, the plan's limit, the run's limits, the silence watch) or a call that
  may have sent a message or mail, a payment or a post for you was in flight, starts the program again in the same
  session and the same run (a new session when the resume is refused), after 2 s and after 10 s, at most
  `[providers.claude_code] continue_cut` (2) times. It is
  one run all through: its id, its events and its steps go on, the run that delegated it keeps waiting for it, and a
  helper that works in the background stays one; each continuation is recorded, and
  `dotx run` prints it, with how the program ended and whether its session was resumed. A second program that is cut
  too is continued again until the count is used up; then the run fails
  with the exits of all the cuts in its context. The chat keeps the session for its next message unless the run ended in an
  error or its last reply was cut at the model's output limit: a stopped run and one cut at its limits keep it too (see
  [Models](models.md)).
- A message sent to a running run (steering) reaches the model at once: a step whose model is still answering is cut
  short and asked again with the message (item 509), on the Claude plan too, where Claude Code is asked to end the reply
  (item 4313; a version that does not offer it reads the message once the reply is written); it joins the work and
  replaces none of it unless it says so; a tool already at work finishes first (a `wait_until` ends at
  its next check, item 1685), and a step past the run's limit ends with its finish. It also clears the run's
  untrusted mark (see [Safety](safety.md#safety)); a reaction on one of its messages reaches it the same way and
  clears nothing (see
  [Reactions on Dot's messages](#reactions-on-dots-messages)). The note stored under the goal of a run that your message
  started in the app tells it how to answer such a message (item 2955): in one short line of text before it goes on
  ("Okay, I'll also check X") when the message changes the plan or asks something, and with no reply when it only adds
  detail.
- In an ordinary chat, accepting that extra message also saves it until its words enter the transcript or its
  late-message queue. A run already ending reads it no more: it waits in the queue and starts as the chat's next run,
  unless that end holds the queue.
  If the run's process disappears first, recovery places the unread message in the queue, held until you resume. This is not a receipt from the model or any outside service.
- The store can attach a private receipt to a steering event, pointing only to words identified at intake. It stores offsets and a digest, not a second copy of the words.
  The public event is unchanged; the receipt does not redact it. A missing receipt, an ambiguous source, or a patterns receipt the current masking rules cannot reproduce leaves the source unknown; a malformed or otherwise mismatched receipt raises an error.
  The digest detects a mismatch, not a writer who can alter the database. Deleting events with an older version can leave opaque references, not extra copies of the words.
- A run belongs to the daemon, not to the client that started it: leave the chat and it goes on, its status stays live
  in the chat list, and you can steer it when you come back.
- `dotx run` hands its run to the daemon while one runs (item 1203, [The command line](command-line.md)): it is then
  the daemon's own run, in its Chrome. A run of a `dotx` command's own process (`dotx resume`, `dotx chat`, and `dotx
  run` with no daemon) is in the app too while the daemon runs: it is listed as working, and Dot Next follows it live,
  as it follows the daemon's own runs, though its text comes whole at each step rather than as it is written. Its Stop
  asks the command to stop it, which it does within a second. A question or an approval of it can be answered in the
  app, which ends the prompt at its terminal; the first answer stands, wherever it was given. It takes no steering from
  the app: a message sent there waits in the chat's queue. A chat has one run at work at a time, whichever process
  drives it: a second is refused (409), and the run a `dotx` command left at work when it died is closed first.
- A message you send a chat of Dot's while its run works is first asked of the main model (item 915):
  is it a request of its own (another task, question or topic), or part of the work under way (a correction, an
  addition, a detail, an answer, a change of plan, a stop or a thanks)? One of its own starts at once in a chat of its
  own, with the choices it was sent with, and the chat at work shows a line, *Started in a chat of its own*, that leads
  to it. The line remains when you reopen this part of the chat, even with steps hidden. A task already
  shown inline keeps its own link instead. The request never waits for the work under way. The question holds your two
  messages and nothing the run read. When it is part of the work, when it cannot be told, when the main model fails or
  does not answer in 5 seconds, and for a message to an agent's chat, a team's (it works as the team),
  one held by a ✋, one for a single
  message's level or one with picks, it waits as below. `[agent] busy_parallel = false` queues every message. A bot's
  main chat (item 2608, [Bots](agents-and-campaigns.md#bots)) is the one chat the owner has with it: a request of its
  own sent there never starts in a chat of its own. With `chat_tasks = 1` it waits in the chat's queue, and no model is
  asked; above 1 it may start in a lane of the chat, as below. This is
  the router of DeepSeek Harness's Super-agent design (2026-11-01): with one session that does the work itself, a new
  request waits; in its measure, a model left to decide whether to hand work out did so in none of five runs.
- Several tasks in one chat (item 1984, slice 1 of [item 1982](https://github.com/senoldogann/Dot/blob/main/roadmap/1982.md)'s design): with `[agent]
  chat_tasks` above 1 (1 by default: the owner switches it on, as their Dot's `config.toml` says), a request of its
  own sent while the chat
  works starts in a **lane** of the chat rather than a chat of its own: a thread of its own (`threads.lane_of` names
  the chat) that the chat list does not show, whose first run is given what the chat said so far (the owner's words
  and Dot's reply of the chat's newest runs and its lanes', not their steps), in front of the owner's words, which
  stay its goal. A lane keeps everything a chat keeps per thread: one run at a time, its own queue, history, browser
  tabs, resume and taint. At most `chat_tasks` tasks of a chat work at once, the chat's own run included, counted in
  one write of the store so that two requests at once cannot both pass; a request past that waits in the chat's queue
  as before. The answer to a question card a run left goes to that task, and it is delivered and the card decided under one lock that the run's own `close_question` and asking again hold too (item 2720), so a run that reads the answer and closes the card in the same moment cannot make the decision fail with 409 after the answer was handed over: when another run works on its thread then,
  it waits in the thread's queue (it cannot be steered into the run at work) and starts the asker's continuation once
  that run has ended. The run that goes on with the asker's task takes its answers (item 2280): when a run left
  several questions, the first answer starts its continuation and the others, given while it works, reach it as
  answers at its next step instead of waiting behind it; the continuation is told which of its questions are still
  open, so that it does not ask them again; one that starts from the queue takes the other queued answers to the same
  run with it; and Send now on a queued answer hands it to that run. A queued answer is neither edited nor taken out of the queue (item 3070): its card reads answered, and nothing else would carry the answer on. The answer to a step a task kept for the owner ("I did it", "Allow once", the yes to a kept send)
  follows the same rule (item 2298): given while another task works on the thread, it waits in the queue as the
  owner's note and goes on with the task that kept the step, still as Dot's words that vouch for nothing. `POST /api/threads/{id}/stop` stops every task of the chat (a lane names its chat), each as its
  own Stop would, so each holds its queue, and a request the main model was still being asked about
  starts nothing: it waits in the chat's held queue (item 3823).
  Each run a Stop stopped, this one's or `POST /api/runs/{id}/cancel`'s, keeps a `stopped_from` event (item 2619) with
  where the stop came from, `channel` alone: `phone` for the paired phone's key, `api` for every other client (the
  server cannot distinguish the browser from another client using the installation token, and ignores caller-supplied
  browser headers), and `imessage` for a [channel's](channels.md) `/stop`. A failed event write is logged as a warning
  and does not turn a successful stop into an error response. A run that had already ended keeps none.
  Deleting a chat deletes its lanes. A lane given the words of a chat or lane one of whose runs read content third
  parties can author keeps that mark, as a chat keeps the mark of a deleted run whose words it holds (item 2608, item
  952): what reads the lane later reads it marked (a skill saved from it, the note a long Claude Code session of it is
  started anew from). Its first run, the owner's message, starts as the same message would in the chat. With
  `chat_tasks = 1` all of this is as before.
- Where a message goes in a chat with several tasks (item 2012, slice 2): with `chat_tasks` above 1, a message sent
  to a chat (or one of its lanes) with the owner, Dot's own or one of their agents' (item 2131: an agent's lanes are
  the agent's, as its runs are; a team's chat is not routed), with no other agent, one-message level or picks, goes
  where it belongs, in this order. A message that is only a stop (*dur*, *durdur*, *stop*) while a task works stops every
  task of the chat; quoting one task's message, that task alone, and nothing when that task does not work. A quote of a
  task's message (Dot Next's **Quote**) goes to that task, found by the quoted words: steered into its run at work,
  else its next message.
  `/new <words>` starts a new task. With no task at work and none waiting on the owner (a question card left
  unanswered, or a reply ending with a question within the last day), it goes to the thread it was sent to, as
  before; so do words said in a call on the iPhone when that thread's own question is all that waits (item 4359).
  Otherwise the main model is asked which open task it belongs to, or whether it is a new one, shown the
  owner's own words of each task and a task's question only when the run that asked read nothing a third party
  wrote. The thread it was sent to takes it as before; another task at work gets it in its queue (the model never
  steers a run), as words carried from that task's run, which start its next run carried when they start; another
  task that ended asking starts its next run with the words carried from its last run. Either way the run starts as
  tainted as that run ended and the words clear nothing a thread kept marked; a new one starts a lane. A doubt, a model that
  fails or 5 seconds without a verdict queues it where it was sent. A task that would start while the chat has
  `chat_tasks` at work, by any of these ways or where it was sent, waits in that thread's queue, held for a free
  task, and starts when one of the chat's tasks
  ends; a Stop of the chat turns that hold into the owner's, and so does a run of that task that ends in a way
  that holds its queue (a refusal, a limit, a stall: item 3129), while a plain failure lets the message start
  once a task is free. The queue's answer says where the message went
  (`routed`), and says it again when the same message is sent again with its key (an answer that was lost, item
  2615). The phone keeps the message in the chat it was sent to (item 4045): one that waits for a task says its place in
  that task's queue, and whether that queue is held, and one that started a task has that task's line under it; both
  hold though the phone heard none of the task's events. A move (`POST /api/queue/{id}/move`, and
  `POST /api/runs/{id}/move` for a task's run at work, which is stopped first) sends a message to another task of the
  same chat, as the owner's own word, or to a new task (`to_thread_id: null`). A run that a `dotx` command drives is not
  moved (409), nor is one already being stopped or one that finished before the stop reached it. A move is checked
  as a queued message is before anything moves, and goes back to its queue only when nobody got it (item 3729); a message with picks, for one
  level, for another agent than the chat's own, following a reaction, or answering a question card stays where it is.
  A queued message that may start so says it (`separate` in the queue's view: a plain message of a chat with
  `chat_tasks` above 1 that is not a team's). To move it to a new task, choose **Run separately** in the queue
  sheet (items 2131 and 2674). After a restart of the daemon a queue held for a free task waits for the
  owner's **Resume**.
- Once a new instruction reaches Dot's model loop, it takes precedence over a reply that becomes ready
  at the same time. In a step already recorded, tools that have not started are marked **Not run: superseded**;
  an action already under way keeps its real result. A tool waiting for your approval gives way at once: its
  card is closed and nothing a yes would have recorded (its pace, spend, payment allowance or correspondent)
  is recorded for it. A step past its yes that waits out its site's pace spacing gives way the same way, and its
  correspondent and spend are recorded only once that wait is over (item 3791). One superseded or stopped after that
  record and before its action starts has its spend and pace taken back (item 3684). A quiet reaction and a note of Dot's from another run (a helper's report) do not stop a step, and the final
  step past the run's limit still ends at that limit (item 3632).
- A follow-up sent while a run works is always a steer (item 2441, the owner's decision of 2026-11-28; item 2772, the
  owner's decision of 2026-12-07): a message written while a run works goes through the same
  way as a queued one (`POST /api/threads/{id}/queue` with `"steer": true`): a stop, a quote, `/new`, the main model's verdict
  with `chat_tasks` above 1, or the request of its own of `busy_parallel` with `chat_tasks = 1`. An unrelated request
  starts a task of its own, whose line stands under it in the chat (item 4046), and the run at work is not given it. What
  the router leaves where it was sent (it belongs to that task, a
  doubt, a model that fails or 5 seconds without a verdict, a chat that is not routed) goes into the run at work there
  instead of its queue, as a steer did before (`steered_run_id` in the answer); with no run at work any more it is
  queued and starts as the chat's next run. One that reached the run as its end was checked, too late for it to read,
  waits there as the message it was: it starts once the run has ended done or failed, and waits in the held queue
  after an end that holds it (item 3129), keeps the source it was sent from (a spoken one still waits for your tap) and, for a reaction's queued follow-up,
  the context it follows up (item 2737). A message the run was taking when it was stopped, not yet written to the
  chat, goes back the same way; one already written stays in the chat and is not queued again (item 3849). So a steer
  waits on the same one call of the main model a queued message
  does, and on none where nothing is routed: measured on 2026-11-28 with a scripted router that answers in 0.8 s, 808
  ms for a steer and 811 ms for a queued message (the median of 8 sends each), against 9 ms for a steer straight to
  the run. A held queue and a delegated run take the steer straight to their run (`POST /api/runs/{id}/steer`), as
  before. A message still waiting when a helper ends has no queue: a line on the helper's run says it was not read and
  holds your words, you are told once for each such message (a tell made as the daemon stops may not arrive; the line
  stays), and the words are sent to no other run (item 4085).
- The tasks of a chat (items 2013, 4045 and 4046): each stands in the chat as a line under the message that started it,
  with how it stands (*Working*, *Waits for you*, *Done*, *Stopped*, *Failed*), and a tap on it opens the task's own
  screen, whose Stop stops that task alone. The run's Stop, the composer's send over an empty box (item 2982), stops
  every task of the chat. The queue sheet lists the chat's waiting messages and then its tasks', and **Resume queue**
  lets each held queue among them go on. Only a stop is told in a toast (*Stopped every task*): where any other message
  went, the chat shows. With a Mac from before item 4043 the chat's ⋯ menu has **This chat's tasks** with their
  number, which opens the list of them in a sheet. With
  `chat_tasks` above 1 Dot Next sends every message of a chat of Dot's own or an agent's through its queue, which
  routes it. `GET /api/threads/{id}/tasks` and the chat's view (`tasks`) say the tasks; a thread's revision is the
  newest of its family's (the chat's and every lane's of it), since the chat's view and each lane's show the chat's
  tasks, so a change of any of them moves every one's view.
- A task handled beside the chat (item 2759): every run of a lane of the chat started by the owner's own message is
  told to the chat when it ends, however it ends (item 4043), in a short note of Dot's with none of its result and no
  mark of outside content: the task's title, how it ended, that the owner saw it in this chat and it is not to be
  repeated, and the chat to read. A spoken task, or one that spoken words were sent on to, is told only when it ends
  done, and only when the chat's own run was at work as it started or it was resumed after a cut-off: the run that
  reads its note asks as a spoken one does (item 2652), so telling more of them would make a run of a typed message
  ask for no reason of its own. A chat of its own the main model's split started while the chat's run worked hands its
  result when its run ends done: the note ("While this chat's run worked, the owner handled “<task>” in another chat
  with <who>; its result follows") holds it fenced and cut to 4000 characters, marked as content third parties
  can author when the task ended so. Either way the chat's run at work reads it at its next step, as a helper's
  report. With no run at work in the chat it waits for the chat's next run, which reads it at its first step; unlike a
  helper's report it starts no run (the store keeps it, `task_results_untold`, so a restart loses nothing). One that
  reached the run while its end was checked, too late for it to read, waits the same way for the chat's next run. Only the
  owner's own message counts (typed, or spoken in the app as said above): a helper's, a review's or a run of Dot's own hands nothing,
  and a later run of a split's chat, started while nothing worked in the chat, hands nothing by itself. A task that is cut off and
  resumed (by the daemon when it starts again, or by your Resume) is followed again, its resumed run handing the result on when
  it ends (item 3070); one nothing resumes is not followed, and **Send to the chat** still hands it. **Send to the chat** in the ⋯ menu
  of a task of the chat (a lane) hands the task's newest result on demand, and the toast
  says where it went. Its route, `POST /api/threads/{id}/send-result`, takes a chat the split started too, whose ⋯ menu
  has no such entry: nothing the app reads names the chat a split started it from. A result is handed once: its run
  keeps a
  `result_sent_to_chat` event (the chat, `auto` or `owner`, and the run that read it), and pressing it again says
  *This result was already sent to <chat>*. A helper's or a review's chat, a chat that is no task of another and a
  task at work are refused. For a chat of its own that the split started, and on a Mac from before item 4043, the chat
  draws the note as one line, *Task finished: <task>*, cut at its end (the `steer` event's `source: "task_result"`,
  `shown` and `task_thread_id`), in the run's work as a helper's report is, and in an earlier turn too, never as the
  owner's message; a tap opens the task's chat, where the result is. None of the result is drawn (item 4042). A task of
  the chat already stands there with its own line, so no second one is drawn (item 4045).
- A message that cannot steer the run at work (a run a Terminal command drives, a free task of a chat with several,
  one that reached the run too late) waits in the chat's queue: it starts as the chat's next
  run, with the mode, model, reasoning, approvals and goal mode it was sent with, once the run before it has ended
  done or failed, one message after the other (item 3129). Your stop, the emergency stop, the model declining the
  task, a limit (of minutes, tokens or the plan), a stall or a crash of the daemon holds the queue until you resume
  it, or, for the plan's limit, until the run goes on by itself after the reset (item 4066); a shutdown of the
  daemon does not, and once the run it cut off is resumed and the new run ends done or fails,
  the queue goes on (a run the daemon does not resume on its own leaves its queue held for you, as after a crash). A
  stop also holds what was about to start (item 3722): a message queued behind a run that has ended and is still
  tidying up stays in the held queue, and a run still in its checks when you stop its chat, engage the emergency stop
  or the daemon shuts down does not start (one being stored at that moment is stopped as soon as it is stored; after a
  shutdown the message starts when Dot is back). The emergency stop holds the queue of every chat with a message
  waiting. Whatever fails in the steps after a run's end (the tabs, the front of the Mac) is logged and the queue moves
  on all the same.
  The daemon keeps the queue, so it goes on with no page open. A message whose run could not start (the database
  refused a write of its start) stays first in the held queue, and that run never works (item 2523). **Send now** on a queued message (item 2106,
  `POST /api/queue/{id}/now`) does not wait: the run at work on the chat stops, and that stop starts the message as the
  chat's next run instead of holding the queue, the rest of the queue after it; with no run at work it starts at once,
  a hold of a stop or a crash let go for it (a hold for a free task stays). It starts once, whether the stop or the
  run's own end gets there first; a run a `dotx` command drives is not stopped from there (409). **Add to task** in the
  queue sheet sends a queued message into the run at work instead (steered, `POST /api/queue/{id}/steer`); Dot keeps
  it until the run has read it, so that after a restart or crash before that it is back in the queue, held (item 4326;
  not the answer to a question or a kept step, nor a message to the run of a delegated task). A message
  starts once, and only after the run at work on the chat has ended, in whichever process that run worked: the daemon
  moves the queue of a chat whose run a `dotx` command drove once it sees that run end, and holds it when it starts
  after such an end. While a message's run is starting, editing it, taking it out or steering it is refused (409).
  **Queued** in the chat's ⋯ menu, and a tap on the note under a queued message, open the queue sheet (items 1383 and
  4163): a message there is moved a place up or down (`PUT /threads/{id}/queue`, item 1348), edited, removed or sent
  now, and **Resume** lets a held queue go.
- `/btw <question>` (or `/side <question>`) in the composer of a run (the `/` panel offers both)
  asks on the side: the run's model answers from what
  the run has done so far,
  without tools, and the run neither sees the question nor stops for it. Several can be asked at once. The question and
  the answer are `aside_question` and `aside_answer` events, never messages of the conversation; the answer has the
  secrets Dot holds masked, as a run's own replies do (item 551).
- `/loop <rhythm> <message>` in the composer of a run (item 281) or of a new chat (item 400; the `/` panel offers it in
  both, `/loop 30m check the build`) makes the message a loop of the chat: the message goes at once (in a new chat, as
  the message that starts it), and a schedule of the chat (item 291) asks it again every 5, 10, 15, 20 or 30 minutes or
  every 1, 2, 3, 4, 6, 8 or 12 hours, in the chat, as its follow-ups start (its model, reasoning level, speed,
  approvals and goal mode, and as its agent in a chat with one of yours, item 463). Each run of it is told how the loop
  ends: it deletes its schedule (`schedule_delete`) once the work is done for good. The loops of the chat are listed in
  This chat under **Working in the background** (item 1334), and Settings › **Scheduled tasks** holds them with every
  other schedule. A rhythm a cron expression cannot keep exactly, or one shorter than `[scheduler] min_interval_s`, is
  refused (422); a new chat then starts nothing, nor when `[scheduler] max_schedules` are switched on already.
- Files can go with a goal or a steering message (**+** in Dot Next takes a photo or a video with the camera, or opens
  the photo library or Files, [Phone](phone.md)): at most 10, of 20 MB each, a video or a sound up to 200 MB, sent as
  the raw body of `PUT /api/attachments/stream` and written to disk as it arrives, as is any file over 2 MB (item
  1933). A video is played from `GET /api/attachments/{id}/media` (item 1992). Text, code, PDF, Word, Excel and
  PowerPoint files are put into the message as text (a long one shortened, with its path to read the rest; of a scan,
  which has no text of its own, the run is told that `read_file` reads it, item 4461), images go
  to the model as images or, for a model that cannot see, as the main model's description. A Word document (`.docx`)
  reads as its paragraphs and tables in order, headings and list items marked as Markdown marks them; a workbook
  (`.xlsx`, `.xlsm`) sheet by sheet, each cell after its address and a formula with the value Excel last worked out for
  it (up to 100,000 cells, and 50 places of its rows for each of those, so that a sheet whose rows run far to the right
  with little in them is read in part, and the text says where it stops); a presentation (`.pptx`) slide by slide, with
  its tables, its charts' series and its notes; `read_file` reads such a file on disk the same way. A file of before
  2007 (`.doc`, `.xls`, `.ppt`) or one locked with a password is refused, saying what to save instead, and so is a
  package that is damaged, or has a part packed in a way Office does not use, as a file that cannot be read. So is a
  package that unpacks to more than Dot reads (item 693): parts that declare more than 200 MB in all, a part of more
  than 64 MB, an XML part of more than 16 MB, or more than 24 MB of XML parts that the readers load into trees. Excel
  worksheet XML is streamed and counts toward the package-wide and per-part limits, and a workbook's
  `xl/calcChain.xml`, which Dot's reader never opens, keeps the 16 MB limit of one XML part but is left out of the 24
  MB. Dot also refuses a package with more than 10,000 parts or a part of 1 MB or more packed 200 times smaller than it
  unpacks to. Before reading a document, each part is unpacked in chunks up to the size it declares, and a part that
  declares less than it holds is damaged, so a small file that unpacks to gigabytes cannot take the daemon's memory. A
  video or a sound (a voice memo) is kept as it came, with no text read out of it, and the run is told to watch it with
  `watch_video` (item 1213, [Watching videos](video.md)). Anything else is refused at upload. The files are kept in
  `workspace/attachments/`, where the agent's tools can open them; one named like a file Dot keeps next to it
  (`meta.json`, `text.txt`) gets an underscore before its name.
- A file opens from the conversation (item 195): a file a message names (Dot's or your own), a file you attached and a
  file a step wrote open in a preview sheet in Dot Next ([Phone](phone.md)). Dot names the files it made by their full
  paths (under `~/` or `/Users/<you>/`), and a file named by its name or the end of its path opens too (item 1077): in
  code with a suffix files have (`README.md`, `site/index.html`, `total.py`), in words a document's (`notes.md`,
  `report.pdf`, `page.html`, `.txt`, `.csv`, `.docx`, `.xlsx`, `.pptx`), found in the workspace (the workspace's own
  path, else the newest file in it whose path ends so, searched folder by folder from the top past hidden folders and
  the packages and builds of a project such as `node_modules`, item 1088; a full path in words may go through a folder
  of capitalised words such as `Application Support`). Dot Next draws a name in a message as a file to tap only once
  the Mac said it can show it, and as the words it was written as until then and when it cannot, so a name of a file
  not written yet is plain text (item 4037). The sheet shows a PDF's pages as pictures the daemon draws with
  Core Graphics (a page more than 20,000 px tall at the width asked is refused rather than drawn, item 386), an image,
  a video or a sound streamed from the Mac, a text file by its format, a CSV or TSV table as a grid (split at its
  commas, or at its semicolons where a comma marks decimals), and a Word, Excel or PowerPoint file in Quick Look, over
  a copy the phone removes as the sheet closes (item 4246; a Word or PowerPoint file as the pages LibreOffice on the Mac
  makes of it, where it is installed, item 4271; by its facts when it is too large for the phone); **Open on
  Mac** opens a document, a picture, a video or a sound in its application (`open`), never a script or a program. A file
  in This chat
  › Changes opens on its change read by its format (item 2017): a changed file as a diff with its line numbers, a file
  the runs made as the file, an image or a PDF as the file it is now.
  The daemon serves files of the workspace and of the home folder outside hidden folders and outside `~/Library`, but
  for the folders cloud drives sync (OneDrive's and the others' in `~/Library/CloudStorage`, iCloud Drive's in
  `~/Library/Mobile Documents`), judged once links are followed; for another file it says why not. The routes are `GET
  /api/files/preview?path=`, `GET /api/attachments/{id}/preview`, `GET /api/files/page` (a PDF's page as a PNG), `GET
  /api/files/image`, `GET /api/files/media`, `GET /api/files/download?path=` (a Word, Excel or PowerPoint file whole,
  item 4246), `GET /api/files/printed?path=` (a Word or PowerPoint file as a PDF, item 4271: the program that reads it
  runs in a sandbox with no network and nothing of your home folder but your fonts, one document at a time, 60 seconds at
  most, and what it wrote is removed), `POST /api/files/open` and `POST /api/files/reveal` (shows the file in the
  Finder; the same path checks as the others, item 2781). Each takes an optional `thread`, the chat the file was named
  in: a bare or relative name then first matches the paths that chat's runs wrote or read, then the same name in the
  folders its commands ran in or named, still under the same place rules, so a file made outside the workspace opens by
  its bare name; without it, the workspace search as before (items 3307 and 4037). `POST /api/files/openable` takes up
  to 50 `paths` and the `thread` and says for each, in order, whether the preview would find it, and nothing else
  (item 4037).

The character a run works by is the owner's (items 1210 and 1211): bold in method, conservative in consequence; the
result before the account of it, the short line with its calls the only narration; the next step left ready, in the
answer or a draft the goal asked for, never as a calendar entry or a reminder nobody asked for; another way when a
road is closed, the scope shrunk rather than the goal, and no way around a refusal, a denial or the owner's decision; convention broken
where it helps and no rule broken. In the owner's name it does what he asks, whole and without a lecture, within
what the run's approvals allow. It stands in both prompts a run may open with, Dot's own and the Claude plan's, from
one block (`CHARACTER` in `agent/prompt.py`), so the two say it the same.

### Reactions on Dot's messages

A reaction goes on a message of Dot's: hold it in Dot Next and a bar of reactions floats over it (items 586 and 2449,
[Phone](phone.md)), and Dot acts on them while the run works and after it ended. The ones that stand show under the
message; pressing one again takes it back. The daemon takes the seven below; Dot Next's bar offers six of them, without
❤️ (love it).

| Reaction | Name | While the run works | After the run ended (the default) |
| --- | --- | --- | --- |
| 👍 good | `good` | the run reads it at its next step and keeps going | only feedback |
| ❤️ love it | `love` | the same | only feedback |
| 👎 not right | `wrong` | the run reconsiders and changes course, and asks you if it cannot tell what is wrong | a follow-up run in the same chat |
| 🔁 do it again | `again` | the run does the last part again, another way | a follow-up run |
| 📌 remember this | `remember` | kept as a note | kept as a note |
| ❓ explain | `explain` | the run explains it to you in the conversation | a follow-up run |
| ✋ hold on | `hold` | the run holds before its next step and waits for you | only feedback |

**While the run works.** A reaction on one of the run's own messages reaches it at its next step, through the
inbox a steer goes through, as a note from Dot: a message of the thread that starts `[system note] The owner
reacted 👎 to your message «…»`, quotes the message (up to 240 characters, on one line, the secrets Dot holds
masked), says what the reaction asks, and ends with "A reaction is no approval of a step: whatever needs their yes
still asks." The note is Dot's words, not yours, so it vouches for nothing: it never clears the run's untrusted
mark, as a message you type does (see [Safety](safety.md#safety)), and it is no instruction to the main model.
The run's `steer` event of it says so (`vouches: false`, with the `reaction` it is of), and the conversation
draws no line for it, in that run or in the turns before a later one: the chips are what shows.

- A 👎, a 🔁 and a ❓ ask the run to do something, so the step under way is given up for them, as for a message: the
  model's answer is cut short and asked again with the note, and a tool already at work finishes first. A 👍 and a
  ❤️ ask nothing: the step goes on, the note is read at the next, and a run that ends first never reads it.
- Reactions that come within 2.5 seconds of one another on one run are one note, a line for each. One taken back
  before the note is told is never told; one taken back after tells the run "go on as you were". A 📌 tells the run
  nothing.
- A ✋ is told at once. The run holds before its next step (a tool at work finishes first, as for any message): the
  conversation keeps the line *You held this task*, and the composer sends
  what you write to the run at once, not into the queue behind a run that waits for it. The hold ends when you
  write to the run (a message of yours, the answer to a question it left, a queued reaction you send on into it
  from the queue sheet, a message sent to the chat from another device: it waits in the queue as any does,
  and the run goes on), when you take the ✋ back, or when you stop the run; the queued reaction's **Send now** stops
  the held run and starts the reaction as the chat's next run (item 2106). *The task goes on* follows a hold when
  your message or taking back the reaction releases it, not when the run stops. Your word and the ✋ itself
  reach a program that has its context at once: a note of Dot's that comes meanwhile — a helper's report,
  a work order's end — waits in the chat and is read once you let the task go on, on a run on the plan as on
  Dot's own loop (item 4188), and so does a note about any other reaction of yours, a 👍 or a 👎: it is kept
  and read then, and starts no step by itself (item 4288). A program cut, refused its session or moved to a new one meanwhile is sent
  nothing past the hold either: its first message waits, and a second ✋ or a 👍 waits behind it, never out
  alone; if the hold lapses or you stop the run, what waited stays unread for the chat's next run. Both lines
  remain with steps hidden and when you reopen that part of the chat. A standalone note about the reaction need not
  repeat the line; a
  note about several reactions is kept, since it also tells other feedback. A run held and forgotten stops after `[reactions]
  hold_minutes` (60): it ends cancelled, as one you stop does, with a result that says why and what it did kept in
  the chat, so that held runs never keep the places the daemon has for runs (`[agent] max_concurrent_runs`). The
  time it waits counts toward the run's limits as the wait for an answer does. A run on one of OpenCode's models
  gets the note and no hold.

**After the run ended.** A 👎, a 🔁 and a ❓ start a follow-up run in the same chat, as your own message would if you
typed it in the box: its goal is "My reaction 👎 to your answer above: that is not right. Reconsider it and change
what is wrong; ask me if you cannot tell what." (🔁: "do it again, another way."; ❓: "explain it to me."; for
something the run said in a step, "your message" stands for "your answer"). It starts as a run of the chat with
what the chat chose (its mode, model, reasoning level, approvals, goal mode and agent, as a message you type
there), and the chat goes on at the run it starts, as it does for your message (item 451). When a run
works in the chat it waits in the chat's queue as a message does: edit it (files too), take it out, start it now
with Send now, or add it to the run at work (**Add to task**). The files you put on it go with it, whether it
starts as the chat's next run or
is sent on. Sent on, its words stand in the conversation as your message, on the run's page and in the turns before a
later run, while the run reads a note that vouches for nothing. Started as the chat's next run in Dot's words for the
reaction, it is no message of yours: the conversation draws none for it, on its page or in the turns before a later
run, as a messaging app sends none for a reaction, and the chip on the message reacted to says it (item 844; the run
keeps the reaction, `follows_reaction` of the run in the API). Words you wrote over them in the queue, or a file you
put on it there, make it your message, drawn as any. The model reads the goal as before.

- The goal holds no quote of Dot's. A reviewer takes your words as your instruction, and what Dot said may repeat
  what a stranger wrote, so the message is quoted under your words, for the run alone (up to 600 characters), as
  Dot's own earlier text and no instruction.
- The run starts as untrusted as the run of the message, or the chat's last run, ended, as any follow-up does
  (item 508): a message you type starts a run unmarked, and a reaction is too small a word to vouch for what a run
  read.
- At most one follow-up run starts for a message and a reaction (taken back and put again, it starts none more; a
  message has one key, `answer` or `step-<n>` with `n` written as a number from 1, so `step-01` is no second name of
  `step-1`: the daemon refuses it, item 612), and at most `[reactions] follow_ups_per_hour` (20) in an hour in all;
  past that the reaction is kept as feedback and the answer to the request says so. What a delegated run said is kept
  as feedback and
  starts nothing.
- A 👍 and a ❤️ are kept as feedback, and so is anything a setting says is only feedback (below). The reaction is a
  row of the store (it stays until it is taken back, and goes with its chat), and an event of its run
  (`reaction_added`, `reaction_removed`: the chat, the message, the reaction, what it did and the run it started),
  which every page hears.
- A run of a `dotx` command that still works takes a reaction as feedback only: nothing can steer it from the
  app. A reaction that reaches a run as it ends, before it reads the note, is done as after the run, and
  clients hear what it came to (the run it started) as they hear any reaction.

**The pin.** A 📌 keeps the message as a note, which you chose: its words on one line, the marks of its Markdown
left out, cut at a word to the size of a note (`[memory] max_chars`, 600) when it is longer, tagged `from-chat`,
one of yours (it never rests, as a note you wrote yourself in Settings › Access › Memory does not). It is marked as read
from outside content when the run it came from read some at any point, as a note a run saves while it reads such
content is: such a note is never handed to a run on its own, and a search that finds it marks the run that read it
(see [Safety](safety.md#safety)). A message that holds something that looks like an API key or a private key, or a key
Dot holds, is not kept, as the memory tools refuse such a note: the 📌 is refused, says why and stays off.
Taking the 📌 back forgets the note when it is as it was made; a note that was there before, or that you changed
since, stays.

**Settings.** In Dot Next, Settings › Chat › **Reactions** has the switch **Reactions start a follow-up** (`[reactions]
follow_ups`; off, every reaction is only kept as feedback and a 📌 still makes its note) and, for each of `good`,
`love`, `wrong`, `again`, `explain` and `hold` of `[reactions]`, what it does after the run it is on has ended: **Start
a follow-up** or **Keep as feedback**. A change holds at once and is kept in `config.toml`. `follow_ups_per_hour` and
`hold_minutes` are set in the file. The routes are in [the daemon page](daemon.md#the-daemon-and-the-service).

### Messages Dot has read

**Seen (item 2945).** A message you send while a run works is marked seen once the run has read it, at its next step:
the run's `steer_seen` event (`{"reaction": "👋"}`), emitted right after the message's own `steer` event, once for each
message of yours that it reads. Dot Next turns the message's ticks to seen (item 2947). A note of Dot's (a helper's report, a work order, the note of a reaction of yours), the
answer to a question a run left and a message that reaches the run too late to be read get none.

## Tools

| Area            | Tools                                                                                                              |
| --------------- | ------------------------------------------------------------------------------------------------------------------ |
| Shell and files | `shell`, `read_file`, `write_file`, `edit_file`, `list_dir`, `find_files`, `search_files`, `write_notes`           |
| Code            | `code_run` (item 1501): Python the model writes, which calls its tools as functions in a sandbox and prints what it needs ([Code mode](code-mode.md)); a shell line to the policy |
| Terminal        | `terminal_open`, `terminal_send`, `terminal_read`, `terminal_close`                                                |
| Waits           | `wait_until` (item 887, in the core since item 2262): a wait in code for a check, an address or a file             |
| Web             | `web_search`, `web_fetch` (item 2773: one tool with a `mode`: `text`, `crawl` or `fields`, which were `web_fetch`, `web_crawl` and `web_extract`); `judge_items` (tool group `judge`, offered once the Google key is saved): a list ranked by one question asked of every item |
| Browser         | `browser_open`, `browser_snapshot`, `browser_find`, `browser_links`, `browser_read_text`, `browser_requests`, `browser_extract` (item 714), `browser_captcha` (the human check in front of the page, [Captchas](captcha.md)), `browser_handoff` (a check Dot could not pass, left to the owner on a card and opened for them in a plain window once they are ready, items 4071 and 4080), `browser_console` and `browser_viewport` (item 746), `browser_wait_text`, `browser_act`, `browser_eval`, `browser_scroll`, `browser_screenshot`, `browser_upload`, `browser_back`, `browser_new_tab`, `browser_switch_tab`, `browser_close_tab`, `browser_create_login` (item 740), and, while 1Password is connected or the vault holds a login, `browser_logins` and `browser_fill_login` (items 493 and 621) |
| Vault           | `vault_contacts` (item 621): the contact details you saved in Settings › Access › Passwords and the billing address of each card, for a run to type where a form asks; it never shows a password, a card number, an expiry or a security code (a card is kept, and no tool of a run fills it) |
| Video           | `watch_video` (item 1212, tool group `video`): a video file or a link, as frames with their moments and a transcript by the minute ([Watching videos](video.md)) |
| Pictures        | `generate_image` (item 1969, tool group `images`; a plugin, off by default until `[image_generation] enabled = true`, item 3259): a PNG saved in the workspace and shown in the chat, drawn by Dot's browser from an SVG or HTML the run writes, a photo from Google's picture model on the owner's `GOOGLE_API_KEY`, or an edit of a picture the owner attached (`image`, item 2911) by the same model ([Making pictures](image-generation.md)) |
| Scopes          | `scope` (items 2215 and 4377; `action`: `add` or `list`): a bug bounty program's scope registered by the run, and the owner's hosts and the scopes listed ([Recon](recon.md)) |
| Recon           | `recon` (item 776): the addresses, TLS certificate, HTTP headers and technology of a site, and with `depth = "ports"` the open ports of a host in `[recon] owned_hosts` or a registered scope ([Recon](recon.md)) |
| Security scan   | `security_scan` (item 781): the forms of a page on a host in `[recon] owned_hosts` or a registered scope, tried with benign SQLi, XSS, login-bypass and default-credential payloads, which submit the forms, so a research run only lists them (`depth = "forms"`, item 2536) ([Security scan](security.md)) |
| Desktop         | `desktop_apps`, `desktop_open_app`, `desktop_snapshot`, `desktop_read`, `desktop_act`, `desktop_screenshot`, `desktop_clipboard_read`, `desktop_clipboard_write`, and the pages of the owner's own Safari: `safari_open`, `safari_read`, `safari_act`, `safari_eval` (item 1959, [Browser and computer use](browser-and-computer-use.md#the-owners-own-safari)) |
| iPhone app      | while Dot Next is open on a paired phone as the run starts (items 2051 and 2127, tool group `phone_app`): `phone_calendar_events`, `phone_location`, `phone_contacts_search` (item 2621), done by Dot Next on the iPhone while it is open there ([Dot's asks to the phone](phone.md#dots-asks-to-the-phone-item-2051)) |
| macOS           | `apple_script`; `code_fetch` (tool group `codes`, offered once `[policy] code_sources` names an application): the newest one-time code of Mail or Messages |
| Memory, time    | `memory_search`, `memory` (`action`: `save`, `update` or `forget`, item 2775), `schedule_create`, `schedule_list`, `schedule_delete`, `schedule_change` (its time, off or on, not before a day, what it runs first; item 4384), `todo` (Dot's own list, item 715; `action`: `add` or `drop`, item 821), `report_fault` (a fault of Dot's own, noted in the [book of problems](repair.md), item 4379) |
| Orchestration   | `delegate`, `update_plan`, `mark_plan_step`, `ask_user`, `notify` (item 3132: reaches the owner where they are, a tap opens the run), `ask_secret` (a key or a website's login on a card, items 857 and 4378), `close_question` (closes a question card it left open, item 2683), `finish`, `use_tools`, `recall` (a record a compaction named, read back, item 924) |
| Team            | `create_agent`, `create_team` (a team of agents, item 864), `message_agent`, `assign_work`, `work_orders`, `review_work` (work orders the agents work on without the lead waiting, item 907) |
| Chats           | `agents_now` (what the other agents do now, item 890), `chats`, `read_chat` (the chats of this Mac, found, and read by id or by an agent's name, items 953 and 4408), `search_chats` (what was said in any of them, found by its words, item 1740), `send_to_chat` (a note to the run at work in one, item 957) |
| Pages           | `show_page`, `show_cards` (item 1967)                                                                              |
| Drafts          | `draft_message`                                                                                                    |
| Mail, calendars | `mail_search`, `mail_read`, `calendar_events`, `mail_draft`; `pass_reply` (item 926, tool group `replies`): a reply to a mail a chat sent, handed to that chat; task and chat runs only (item 2537) |
| Skills          | `skill`, `find_help`; `skill_save` (item 893, tool group `skills`): how the owner said to do a kind of work, kept   |
| MCP             | `mcp__<server>__<tool>`; the server `web-research` comes with Dot (item 583): `mcp__web-research__web_scrape`, `web_map`, `web_extract` and the crawl tools `web_crawl_start`, `web_crawl_status`, `web_crawl_results`, `web_crawl_cancel` (its search is a rung of `web_search`, item 655) |

The shell and the file tools work in `<home>/workspace` unless a path says otherwise. Dot is told to change the text
of a file with `edit_file` and to write a file whole with `write_file`, and to keep the shell for running things
(tests, builds, git, formatters), one mechanical change across many files and a file that is not UTF-8 (item 382): what
the file tools change goes into the undo journal, shows in Changes and can be undone (within the journal's limits on
a file's size and a run's copies, under [Autonomy](autonomy.md)), and what a command writes does not. Nothing stops a
command from writing a file. `edit_file` also reads its texts by
the names other agents' edit tools give them (`old_text` and `new_text`, `old_string` and `new_string`; item 879:
a model on the owner's Mac sent them 17 times in two days, each call refused), `write_file` reads its `content` as
`file_text` too (item 1902: Claude models sent that name, the one Anthropic's text editor tool gives it), `search_files` reads its `pattern` as
`query` too (item 1176: a run on the Claude plan sent that name four times), `search_files` and `find_files` of a
path that is not there fail with "path does not exist", as `list_dir` and `read_file` do, not as a failure of
ripgrep's own (item 1283), `search_files` reads its pattern in ripgrep's own regex syntax, which its description
names (no look-around, no backreferences, a match within one line), and fails a pattern ripgrep cannot read as the
call's error with ripgrep's reason, not as a failure of ripgrep's own (item 1988), `search_files` and `find_files` show 300 lines and read at most 2 MiB of ripgrep's output as it
comes, ending the search at that and saying so, so that a word a tree holds everywhere no longer costs the daemon
the 1.8 GB that 397 MB of matches did (item 1956), and a wait or a count asked past its
bound is read as the bound (`terminal_send` and `terminal_read`'s `wait_s`, 60 s; `browser_wait_text`'s `timeout_s`,
60 s; `memory`'s `limit` for a search, 20), never a bound that keeps an action safe. Any error of a tool fails that
call, not the run: the model reads what went wrong (for an error no tool expects, its kind and its words, while the log
keeps its traceback) and goes on. A read-only tool's call that failed early on a timeout inside the tool or lost its
connection on the way is tried once more, after a random pause of a quarter to three quarters of a second, with what is
left of the call's one time limit (none when less than half a second is left, so a call cut at its limit is not tried
again), as a second read changes nothing; any other failure (a bad argument, a refusal, a rate limit, a page that is not
there, an error the tool answered with) is not, nor is an acting tool's call (item 3683). A browser or desktop step
whose call fails, with an error it answered or one it raised (cut at its limit, a fault), or before it runs while it
is judged (a locked Mac, no window: item 3794), is followed by a read of the
page or the window (`browser_snapshot`, `desktop_snapshot` of the app it named): the result shows its first line, then
what the step answered, then what the read answered, and the step stays a failed step in its record (item 3683). After
an error the step answered or one from judging it, the result starts `[fallback] … The original action was not
performed.`; after one it
raised, which may have come once the step was done, `[fallback] … failed partway; … The original action may have been
performed: check the page or the window before trying again.` The read is a step of its own, checked against the other
runs, decided by the gate and waiting while you hold the run (item 809); a refused or steered step, or one you did
yourself, is not followed by one.
`edit_file` changes the text it is given and nothing else: a file that breaks its
lines with CRLF keeps them, in the new text too, a file that is not UTF-8 text is refused, saying so, for the shell
to change, and an empty text to replace is refused (item 556). A text found more than once is refused
unless `replace_all` is set, and the error names the line where each one starts (item 1181), so the run widens
the text from what it read rather than reading the file again. A file the file tools make gets the permission bits
any program's new file gets (`0666` less your umask), and a file that was there keeps its own. `read_file` reads a
long file in pages of lines, including the text of a PDF, each page ending with the line to go on from. It consumes
text in bounded chunks and refuses an image, PDF or Office file over 64 MB before handing it to its reader (item
2512), and a PDF locked with a password, saying so (item 4455). A page of a PDF that has no text of its own, as every
page of a scan, is read from its picture by macOS on this Mac (item 4461). The picture stays here; its words go to the
model as any file's do: a line for each row, with a tab between what stands apart in it, as an amount does from its
words, from a page that went into the scanner askew, on its side or on its head too. They are headed by the page's
number and by a warning that a letter may be wrong and, where a row holds what stands apart, that the row may be. A page
whose picture holds no words Dot could read is named, and so is one macOS failed on twice. A page takes about half a
second. A part of a long scan ends once it is full or after 25 seconds and names the line to go on from, and the next
part reads none of its pages again. An image goes to the model as an image, an iPhone's HEIC photo too, which macOS
draws first (item 556).
A command may carry a few words of what it does in your language (`title`, item 4000): the phone's steps show them in its
place; what is weighed, and what a card asks you about, is the command.
A shell command runs with the `PATH` of your login shell, in its own process
group (cancelling a run ends the whole group) and under a timeout (`[shell] default_timeout_s`, at most
`max_timeout_s`). A command that times out is said to be killed only once its whole group is gone; a group still there
five seconds after the stop is answered as not confirmed gone, and Dot goes on stopping it until it is, a refused
signal included (item 3686). Output longer than one result holds is kept whole, up to 8 MiB of it, in
`<workspace>/shell-output/shell-<time>-<id>.txt`, masked before it is written with the secrets Dot holds and the
values the chats' cards hold, and the result shows its start and end and names the file and the line to read on from
with `read_file`, in the words an MCP answer kept whole is named in (item 4058); a stopped or timed-out command keeps
what it printed the same way. What is kept is the output as a result shows it: leading and trailing whitespace is
stripped, as it always was, and a byte that is not UTF-8, or a NUL, is the replacement character, so the file of
binary output can be larger than the 8 MiB printed. A result short enough to show whole writes no file; one a
command schedule's firing printed writes none either, since no model reads its result and the file would go unnamed.
Past 8 MiB the start and end are kept and the bytes omitted between them are counted in the result and in the file,
which does not claim the whole, and a secret the cut divided is masked at the cut edges. A write that fails part
way leaves no partial file. What a command that reached the network printed is kept in
`<workspace>/shell-output-web/` instead, and reading it back counts as untrusted content, as a crawl's pages and an MCP
answer kept whole do; reading any other output back does not. A kept output goes fourteen days after it was written,
when the next one is kept. An AppleScript (`apple_script`) ends with its
call as well: one whose run is stopped or whose call
times out is killed with the commands it started (it runs as the leader of a process group of its own, which is what
is killed, and a process that does not exit when killed is logged, never raised in place of the timeout's own error,
item 1299), after `[desktop] osascript_timeout_s` or the `timeout_s` the run gives a script that starts an
application or works on a large document (at most 110 s, item 1180); the application may go on with what it was asked,
which the timeout says and the tool's description too (item 2951), so that the model looks before it sends a
timed-out script again, as a mail would otherwise be sent twice. A tool's own limit (the `timeout_s` its `tool_call`
event carries) holds the time the tool spends, not the time its call spends at the gate or in a hold of the run: a `tool_result` carries `seconds` (the whole
call), `waited_s` (at the gate, and in a hold), `ran_s` (in the tool, item 1406) and `ran` (whether the call reached its tool
at all, item 2356), and a tool that is still running
more than five seconds past its limit, cut or not, is logged as `tool_overran`. The calls a `code_run`'s code makes are calls of the run's own with the same two events, which carry `"via": "code"` and `"parent_call_id"`, the id of the `code_run` call (item 1501; [Code mode](code-mode.md)). `web_search` climbs a ladder of engines until one answers. Settings › Web search orders them (items
655 and 657, `[web] search_order`): each engine in the owner's order, one whose key is not set passed over and said
to be, the browser rung only with Dot's own browser and the web-research rung only while that server runs; its Try asks
one engine one search. The search APIs that take a key of their own are Brave's Search API (`BRAVE_SEARCH_API_KEY`),
Tavily (`TAVILY_API_KEY`), Exa (`EXA_API_KEY`) and Serper (`SERPER_API_KEY`), each key saved on that page in Dot's
`.env`; a limited key benches its rung for a minute, a refused one is said to be. Exa also answers without a key, a few
searches at a time (item 4349): off until you turn it on (`[web] exa_free`), with **Turn on** on the card Dot shows
once, under the first search of a chat, or in Settings › Web search. No model turns it on, in no mode, and nothing waits
for it; once its free searches are used up for a while, the next engine answers. The web-research rung asks the search
of the server that comes with Dot (DuckDuckGo, Google read in Camoufox, Yahoo, each result with its date), which a run
is no longer offered as a tool of its own. With no order, `[web] search_backend` (default `auto`; `dotx doctor` shows
the ladder) is: the owner's SearXNG instance when `[web] searxng_url` is set (its own engines compose the answer, no
key; a loopback instance is the usual case and is trusted configuration), then the hosted search of Ollama when
`OLLAMA_API_KEY` is set (no bot check), then the Anthropic API's own web search when `ANTHROPIC_API_KEY` is set (relayed
by `[models] search`, Haiku 5.5 by default; the API bills $10 per 1,000 searches next to the tokens, a failed search is
not billed; `[web] anthropic_search = "first"` puts it before Ollama, `"off"` leaves it out), then the search APIs whose
keys are set, then the web-research server's search while it runs, then the HTML pages of DuckDuckGo and Brave Search
(no key), then DuckDuckGo opened in Dot's own Chrome when the run's browser is Dot's own with a visible window (its bot
check runs there and passes; a headless Chrome is shown a CAPTCHA, measured 2026-10-11). An engine that limits this
machine is benched (DuckDuckGo 10 minutes, Brave 90 seconds, Ollama 1 minute, SearXNG and the Anthropic rung 2 minutes)
and the searches of that time skip it at once. An Anthropic answer in which the relay did not search is no result: the
next rung is asked (a search that found nothing has its result block). The same query within 10 minutes is answered from
memory, when it was asked of the same rungs for at least as many results; a larger `max_results` or another
`search_backend` climbs again (item 554). The first line of a result names the engine that answered, every rung skipped
with its reason (for an engine that answered with an error: the HTTP status and the start of what it said, secrets
masked, so an engine that is down reads differently from one out of credit; the log's `search_engine_failed` and
`search_engine_benched` carry the whole context), and the age of a remembered answer. Bing is not a rung: without a
session its page answers some queries with the results of another query. `web_fetch` shows a long document in parts
of at most `[web] fetch_chars` characters (6,000, under the run's `tool_output_chars`; item 2614), and the run passes
`start` for the next part. It reads HTML and PDF and refuses
localhost, LAN and cloud-metadata addresses unless `[web] allow_private_hosts` is set (a page the browser reads for the web tools is held to it before each of its requests goes out, those of a frame of another site excepting the first, item 1319, [Safety](safety.md)). A site whose TLS certificate does not verify (a name it does not cover, expired, self-signed) is not tried again and is not told as a failure in transit: the result says the certificate does not verify and another try will not help (item 1285). A body is read as it comes and
inflated a piece at a time (gzip or deflate, once): a body in more codings, or in one Dot does not read, is refused, so
that a few hundred bytes of nested gzip are not gigabytes in memory (item 554). A page that turns the plain request away
(HTTP 401, 403, 429, 503 or 999, LinkedIn's refusal), closes the plain request's TLS handshake (some sites answer only
a hello that offers HTTP/2 first, as Chrome's does; a certificate that does not verify is not tried, item 960) or shows
little text without JavaScript is read in the run's Chrome, in a tab the owner does not work in that closes after the read: a scratch tab of Dot's own Chrome, or a tab
opened behind the owner's in the owner's attached Chrome (item 98); the first line of the result says so. That Chrome is
held to the same rule (item 554): a page it was served from a private or local address, in any hop of its redirects or
where it landed, is not given back (the request for it may have been sent: a redirect of the page can have made Chrome
send one, which a plain request would not), and the crawl's reading in the run's own tab holds the page it landed on to
it likewise. A host that refused a plain request once is remembered for the run, and the next fetch of that host goes to
the browser first. A long document comes in parts, the end of each saying where the next one starts; the run keeps
the last 64 documents it read (item 3959), 6,000,000 characters in all, and a call with a `start` takes the next part from the
text the run was shown, not from a new download, whose text may be shorter (a page read in the browser comes back as
its JavaScript shell); the first line of such a result says so, and a call without `start` reads the document anew
(item 956). A `start` for a document the run does not hold is refused, with nothing downloaded. A PDF's text is cut at
`[web] fetch_max_bytes` characters (3,000,000) and the result says so. A title and the address above a page's text are
cut at 200 characters, and the title and description count in the part's size (item 3714). The plain request
itself sends the headers a browser's address bar sends (`Sec-Fetch-*`,
`Upgrade-Insecure-Requests`) with the same user agent. A page that refuses the browser too says that, with both answers,
and names the next rung in one line: another source, `web_search` with the address as the query for the hosted search's
snippet, or `browser_open` and Take over for a login wall. A page that is not there (HTTP 404 or 410) is reported with
the links of the host's front page that share a word with the address asked for (a dozen at most), so the next turn
opens the right page instead of guessing another address; the system prompt says the same (find a page with `web_search`
or a `web_fetch` crawl, never by trying `/careers/` on a hunch). `web_search` returns up to 10 results; a larger `max_results`
is lowered to 10 and the result says so.

**Crawling and extraction.** `web_fetch` is one tool with three modes (item 2773). A call that names no mode reads one
page, as it always did; a call is held to the limits of its mode (a plain read runs beside other calls, is cut at 90 s and is
tried once more, within those 90 s, after a timeout inside the tool or a lost connection; a crawl runs alone, is cut at 900 s and is never repeated; an extraction runs beside other
calls, is cut at 600 s and is never repeated), and a field of another mode, or a mode there is not, is refused with the
fields it accepts. An agent saved before with `web_crawl` or `web_extract` among its tools is read as having `web_fetch`, and an agent
whose list names `web_fetch` has its three modes: a list that allowed reading pages now allows a crawl and typed fields
too, each still judged by its own rules and approvals.
`web_fetch(mode="crawl", url, scope, max_pages, max_depth)` reads many pages of one site in one call:
breadth first from the start address, following the links within the scope (`prefix`, the pages under the start
address's folder, or `host`, every page of its host; a start address that redirects to the same site's other form,
`example.com` to `https://www.example.com/`, `http` to `https`, moves the scope to where the site answers from, so its
links are followed, and a page a redirect carries out of the scope is left out, item 1298), several fetches at once and the requests to one host spaced apart,
within the limits of `[web.crawl]` (`max_pages` 50, `max_depth` 3, `concurrency` 4, `per_host_spacing_s` 0.5; a call may
ask for less, never for more). Every page comes back as one clean text document (title, address, description, then the
text as `web_fetch` renders it, at most `page_max_chars`), each in its own `<web_content>` fence, under an index that
lists the pages with their depth, size and how they were read, the addresses left out and why, and how many more
addresses were found within the scope but not read. What the pages and their links wrote of the index (their
addresses, their titles clipped to 200 characters, the addresses left out, the ones `robots.txt` disallows) stands in a
fence of its own (with the scope's move and the sites its pages linked to outside the scope, by how many links each), and the lines outside it are Dot's; the links listed for a page that is not there, and the JSON of
the `fields` mode, are fenced the same way (item 554). A page is downloaded up to `[web] fetch_max_bytes` (3 MB) and a PDF up
to `pdf_max_bytes` (30 MB), told by its type or its first bytes (item 3704). An address that answers with
binary bytes is refused naming its type and size, "over" that size when the download was cut at the cap.
A page that shows little text without JavaScript (fewer than 400
characters and three or more script tags) is rendered once in Dot's own browser tab and read from the screen
(`render = "auto"`; `"never"` fetches only, `"always"` renders every page); PDFs are read as `web_fetch` reads them. A
page that cannot be read (a character set nobody knows, a PDF that is locked or will not open) is left out with its
reason, and the pages read stay (item 554); a level the page limit cuts goes on at its own depth, so no page is read
past `max_depth` or listed one level too shallow. A page that turns the plain request away is read the way `web_fetch`
reads one, in a tab the owner does not work in, and
the index says so (`rendered; the plain request got HTTP 403, read in the browser`); its links are not followed. A page
that refuses the browser too is left out with both answers. `robots.txt` is read once per host: with `robots = "report"`
the addresses it disallows are named in the index but fetched, with `"obey"` they are left out. The crawl goes through
the same client as `web_fetch`, so the address rules and the browser's host lists hold for every page. When the pages do
not fit one result, each becomes a Markdown file under `<workspace>/crawl/<host>-<time>-<letters>/` (a long or unusual
host is cut and made safe) with an `index.md`. When the files cannot be written, Dot takes away the files it made in the half-written folder and the
folder if that left it empty (what it could not take away is logged and left), and the result gives the error, the index and as many pages as fit (item 3714). The result of a crawl that was written says
where: the run reads the ones it needs with `read_file` or hands them to `web_fetch` mode `fields`, and reading them back
counts as untrusted content as the crawl did (item 494).

**Notes of a run.** `write_notes(content, append)` keeps the notes of a run in one Markdown file,
`<home>/workspace/notes/<run id>.md`: a long research run writes what it found there as it goes, with sources, instead
of holding it all in its context, and names the file in its answer. The file is in the undo journal like any file write.
It is the only file a `research` run may write, and the write lands on that file or nowhere: a link at the notes folder
or at the file, which a command of a `task` run can make, is refused, never followed (item 556).

**Pages in the conversation (Experimental (Deneysel), see [Maturity](maturity.md)).** `show_page(title, html | path)`
shows you a page the run writes in HTML, in the chat: a chart, a table, a diagram, a 3D view, a mockup, or a plan or a
ranked list (item 2458), a short one too (item 2575): the run's reply is then a line or two that names it, and the page
is a document, an h1 title, a summary of two lines, the line that matters in `<aside class="callout">` (a blue box) and
the steps in `<ol class="steps">` (numbered on a thin line, each a bold title over its detail and links), which the
page's default style draws. In the chat it stands as a file does (item 4346): a card with its title where its event was
recorded, also after a cold reopen, and a tap opens the page full screen (item 2028; it loads from the paired Mac, only
then, in a sandboxed web view with no key and no bridge). Its words keep 16 points from the screen's sides: a page whose
own words begin nearer the left edge, as those written before item 4346 do, is given the margin as it opens.
It is painted in Dot Next's colours (item 2681): the theme chosen on the phone and the scheme on screen, the chart
palette included, sent as CSS variables (`--background`, `--foreground`, `--accent`, `--text-*`, `--space-*`,
`--radius*`, Dot's chart palette and others), and it takes the new ones when the theme or the system's scheme changes.
The phone also sends its type at its text size and the app's spacing and corners, which the page draws once its default
style reads those variables (item 2672). A document is shown as its text, not as a picture of it, so that it stays
sharp zoomed (the tool says so to the run). Its default style draws its text at the conversation's size on the app's
leading, its headings, tables and code as the chat draws them, and a `.card` on the app's surface; its pictures shrink
with the conversation's width, and code and a table wider than the column scroll in their own box, never the page
sideways (item 2672). The chart palette (item 2116) is one look for every chart in the chat, a page's and a chat
card's: eight series hues in a fixed order (`--chart-1` to `--chart-8`), each at 3:1 or more on every surface of every
look in both schemes and, in that order, told apart by colour-blind eyes (ΔE ≥ 9 OKLab×100 between neighbours under
protan, deutan and tritan simulation); a one-hue ramp for a magnitude (`--chart-seq-1` to `-5`); two poles and a grey
middle around a midpoint (`--chart-div-neg`, `-mid`, `-pos`); a gain and a loss (`--chart-pos`, `--chart-neg`). The
tool asks a run to use them, with quiet axes and gridlines and one face, unless you asked for a design of your own. Its
scripts run sandboxed: its origin is opaque, so they reach neither the API nor the app around
them. They fetch nothing but libraries from cdn.jsdelivr.net, unpkg.com, cdnjs.cloudflare.com and esm.sh, submit no
form and ask for no camera, microphone or position. Full size, a link you tap opens in the app's browser sheet, as an
answer's link does, and one within the page scrolls to its place (item 3923); the page cannot load another page in its
place, and its own scripts can open none. When you are to pick between things that are seen (a layout, a logo, a design), the system prompt
asks for the options drawn side by side on one page, Dot's pick marked: open the page full size and tap one, and its
words stand in the message box for you to send (item 658). A page of up to 500,000 characters is kept in
the database under an id that cannot be guessed, which is all it takes to read it (`GET /pages/<id>`, no token, never
cached); it goes with its chat, and with the events of
its run under `dotx prune`. `dotx run` prints the page's address. The tool is in the group `pages`, with `show_cards`. The system
prompt asks for a page whenever an answer holds something with a shape (figures to compare, a trend, a ranking, a share,
a timeline, the steps of a process, how parts connect, a place or a layout), rather than a long list or figures in text,
one page a question and none for a single number. The plain chart, table or diagram that answers the question is enough
(item 4419); the tool names the hosts a library may come from (item 521). A
page the run made in its workspace (an `.html`, `.htm`, `.xhtml` or `.svg` file) is shown by its path instead of its
HTML (item 598): the file must lie in the workspace once its links are followed and not among the pages a crawl, an MCP answer or
what a command fetched kept there, and the call is judged as a read of it, as `read_file`'s is. The files beside it that it names
are written into it, since a shown page loads nothing of this Mac (item 600), and so are the workspace's files a page
given as HTML names by a relative path, as if it stood in the workspace (item 1007: a picture Dot made, named
`cv/shot.png`, left the page empty): a style sheet becomes a style block, a
script its text, and a picture, a sound, a video or a font of the page, of its styles or of a tag's `style` a `data:`
address, each when it is one `read_file` reads without a question (in the workspace, not protected, not Dot's own, not a
crawl's, an MCP answer's or fetched by a command) and the page with it stays one page (500,000 characters): a file that would not fit is
measured before it is read and left out, and the page is shown without it; a page that still comes out longer (a file
that grew while it was read) is shown as it was written. A sheet a style imports (`@import`) is not written in. The
answer names the files left out. What a script loads by itself (a module's imports, a fetch) does not load. What a page
commonly names is told the same way (item 612). The pictures of a `srcset` (of an `img`, and of a `source` in a
`picture`) and the icon of the page (`<link rel="icon">`, `apple-touch-icon` and the like) are written in as a tag's
picture is; Chrome draws a `srcset` whose pictures are written in from its last candidate, whatever the screen. A frame,
an object and an embed load nothing in a shown page (its policy has no frame, object or default source), so the files
they name are not written in: the answer names them as not loaded, and says to write what they hold into the page. A
picture that three `img` tags or more name by their `src` is written once, in a table at the end of the page that a
small script of Dot's gives the tags from (each tag keeps `alt` and its other attributes and takes `data-dot-pic` in the
place of its `src`), so that an icon in each row of a thousand is in every row and its bytes are in the page once; a
picture named fewer times, or by a tag with a `srcset`, is written where it is named. Each file is found, read and
encoded once however often the page names it. Writing the files in has ten seconds (a page that names files by the
thousands is looked at for that long): after it the rest of the page is shown as written, and the answer says so. A
page that names a picture, a sound or a video by a web address (`http:`, `https:`, `//host`: in a tag, a `srcset` or
its icon) is refused and not kept, with those addresses and how to write them in, since its policy loads them only from
`data:` and `blob:` and the owner would see a broken picture or an empty player (item 1721); what its styles name (a
sheet or a font of another host than the libraries', a background) is not refused, as the page is drawn without it. A page longer than 500,000 characters is refused with its length and how to make it shorter (fewer
pixels, JPEG or WebP, a video as a few frames, a chart from its data, or pages of their own): a file named by its path is
written in as base64 too, so it takes as much room. The pages of one step are shown one after the other in the order of
the calls, so they stand in the conversation in that order (item 1721). The
tool's answer gives the page's address on this Mac (`/pages/<id>`), which the run's browser may open to see what it
showed (item 601, [Browser](browser-and-computer-use.md)).

**Saved outputs (item 2858).** A page shown in a chat can be saved: `POST /api/saved` with its `page_id` gives it an
identity of its own, a title (the page's), a kind (`page`) and the chat it came from, and keeps the page as revision 1.
Saving the same page again changes nothing. A page is kept for as long as its run's events are, but a saved one is
copied and stays. `GET /api/saved` lists the saved outputs, the pinned ones first (the last pinned on top) and then the
most lately changed, `?q=` searching the titles whatever the case and `?page_id=` finding the output a shown page was
saved as; `PATCH /api/saved/{id}` with `{"pinned": true}` pins or unpins one, and `DELETE /api/saved/{id}` removes it with
all its revisions. When Dot shows a page again with `show_page` under the title of an output saved from that chat, it
becomes that output's next revision (a page identical to the current revision adds none; another title, or another
chat, is a page like any other, and saving it by hand with the same title does the same). `GET /api/saved/{id}` lists
the revisions, the newest first, each with a `page_id` that opens at `/pages/<page_id>` in the same sandboxed viewers as
any shown page. `POST /api/saved/{id}/restore` with `{"revision": n, "expected_revision": m}` publishes revision `n` as a
new current revision, a copy under a page id of its own, and removes none, so a restore can be restored in turn;
`expected_revision` is the revision the caller saw as current, and another change since answers 409 and writes nothing.
In Dot Next the bookmark at the top of the opened page saves it (item 2867), and a second tap on
the filled bookmark removes it. Settings › **Saved** lists the outputs, pins and removes them, searches the titles and
opens one with a picker of its revisions and **Restore**. A restore that another change got in front of restores
nothing and says so.
**Deleting a chat deletes the outputs saved from it**, with their revisions, and nothing else deletes them.

**Cards in the conversation (item 1967).** Charts and product cards are Experimental. `show_cards(cards)` shows up to six validated cards, in order, as one stored
`cards_shown` event that Dot Next draws live and in history: a social post (item 2188: `platform` x, linkedin, and
since item 2357 facebook, threads, bluesky, mastodon (a
`user@instance` handle, its posts on that instance) or instagram,
`state` draft or posted, the text, the author's name, handle, verified mark and workspace avatar, left out for the
owner's own post, drawn with no handle, the post's url on its platform's site once
posted, the post it answers in `in_reply_to`, drawn above it as a thread, a note of up to 80 characters and up to four
raster images; copy, **Open on X** or **Use this draft**, which writes the words into the message box and sends nothing;
the posts next to each other one sideways row; an earlier Dot's `post_draft` is drawn as the owner's draft; a card's
"posted" is the run's word), a chart (line, bar,
area, pie or scatter, drawn at the card's own width so its ticks and legend keep the UI's text size in both schemes,
with its legend), in the app's
card look (a `--surface` on the phone's `--radius-section` corner with `--pad-card` of room, its title a step over the
conversation; item 2672), and products (item 2123: up to
twelve items, each a title, a price in an ISO 4217 currency, a store, an https product link, an optional workspace photo
and a short note such as "in stock"), drawn as a row of cards that scrolls sideways and stops on a card. A tap opens the
product's sheet (item 2124): Close, the store with its icon and Share over the photo, the photo large, the title, the
run's note, the price,
**Open in store** (the product's page in the browser) and a box, **Ask about this product**, whose message goes to the
same chat with the product quoted at its start (its title; its price, store, note and site, the link's host alone: the
composer's quote of item 1972), shown over the box as it will be sent, so that nothing the run wrote rides on your
message unseen; the run answers about that product; a swipe, or the arrows, go to the card's other products. The
composer's draft stays as it is. The sheet reads the card's event, so it opens from history too. Opening
a link is not a purchase: buying asks as a payment always does. The call is a `meta` action of no risk, so it asks
nothing in any mode. A card is data: it carries no markup and no approval, and nothing is sent or published by it.
A table is markdown in the answer. Images are workspace rasters named by a relative path, read through a held path under the rules of `show_page`'s files
and stored with the other images. Dot Next draws the chart cards natively where they were shown, live and after a cold
reopen (Swift Charts, in Dot's chart palette; a chart that breaks the daemon's bounds is left out), in the app's card
look: its title a step over the conversation, its ticks and labels in the app's quiet ink at the UI's text size, and a
legend of the app's type, a pie naming each slice's value and share (item 2681). The products cards and the post cards
are sideways rows (Use this draft, in a draft's menu, puts the words in the composer after any draft there). It draws
an action card (item 2942) from the phone's own lists: the app's mark, name and line and one button that opens the
Connect apps sheet at the app, where Connect takes the daemon's own step and the daemon says what a phone may start (an
app only the Mac can connect says so there), or the settings page; the card reads where the app stands as it appears,
when the sheet closes and when the app comes to the front, and again every five seconds while Dot connects the app, so
it says Connected when the owner is done. The channels draw no
card. The system prompt does not ask for cards, and the run's answer must not depend on one.

**Action cards (item 2941).** When a run needs something only you can do in Dot's own screens, it shows an action card
instead of describing the steps: `show_cards` with `kind` `action`, an `action` of `connect_connector` (connect an app of
Settings › Connect apps), `choose_scope` (choose which tools of a connected app Dot may use) or `open_setting` (one of
Access, Browser, Connect apps, AI services or Scheduled tasks), and a `target`: the app's id in Connect apps' list
(`github`, `gmail`) or the setting's page. The run writes no label, line, icon or address, and an app or a setting that
Dot's lists do not hold is refused. The card comes from those lists: the app's own icon, its name, a line of what it is
for and one button, which runs Connect apps' own step (the key's form, the sign-in page, Connect) and never an address
of the run's. The card's state is read where it is shown, so it says **Connected** once you have connected the app and
come back to the chat, and again when the chat is opened later; a second card (**Choose**, which opens the app's tools
to tick) is the next step. As for every card, the run's own words must carry what the card says: the channels draw

A post card shows a draft or a posted post and nothing more: no button of it posts, and the daemon keeps no share of a card (item
2732 removed the Share, the accounts it posted from and the run that did it). Asked to prepare, draft or suggest posts or
replies, a run shows them as post cards' drafts (a reply with the post it answers in `in_reply_to`) and posts nothing;
asked to post, it posts with the browser tools under the policy, as for any public action (item 2359).

`web_fetch(mode="fields", sources, fields)` pulls named fields out of pages or files as JSON without the pages entering the main
model's context: for every source (an address, or a file: a path, or the name of a file in the workspace such as the
Markdown files a crawl wrote, read as a file even when the name looks like an address, `notes.md`) the main model
 is asked once for every field's value and the exact words of the source it comes from, and each quote
is checked against the source, so the result says per field whether the value is `verified`; a value whose quote the
source does not hold is kept and marked `verified: false`, a claim to treat as one, and so is a value the main model
gave without a quote. A file's text goes to the main model, so a file in a protected location is refused, as `read_file`
refuses it. A file over `[web] fetch_max_bytes` (3 MB), and a PDF of the web whose text is longer than that many
characters, is not extracted, and the reason says how to read it instead (item 3704). A source that cannot be read or
extracted is listed under "Not extracted" with the reason; while the main
model is paused after a quota, rate-limit or key error, no source is read or sent to it, and each is listed with the
pause (item 240); of the sources read at once, those already sent when the pause came are the one exception, as one
whose text was being read when it came is checked again before it is sent. At most 20 sources and 20 fields per call.
Four sources are read and extracted at once (item 773: six job lists one after the other took 200 s), and the result
tells them in the order they were given. A call has 10 minutes, and ends at its own time rather than at the tool
timeout, which would lose every extraction already paid for (item 554): the sources it is in when the time runs out and
the ones it did not reach are listed under "Not extracted", and what was extracted comes back.

A terminal session is for a program that does not run to its end by itself: one that asks questions (an installer,
`npm create`, `ssh`), a REPL (`python3 -i`, `psql`), or a server that must stay up while the run goes on.
`terminal_open` starts it on a pseudo-terminal of its own, with the environment of the shell tool, and returns its
first output; `terminal_send` types into it and returns the answer, `terminal_read` waits for more (a server's log),
`terminal_close` ends it and everything it started. The output is read as plain text, without a terminal emulator, so
full-screen programs such as vim or htop show as garbled text. The command and every line typed into it are judged as
a `shell` command is, a line typed in parts as a whole. Typing never holds Dot: what the program has not read yet waits
for it, up to 64 KB, and past that `terminal_send` fails with an error that says so until the program reads. A key a line editor acts upon (Tab, an arrow, a Ctrl- shortcut
other than Ctrl-C, Ctrl-U) leaves a line Dot cannot tell, and running it asks; once a line has run, the program may be
in another directory, so later lines are judged from the home folder. A chat keeps at most `[shell] terminal_sessions`
sessions whose program runs (3; 0 removes the tools); one whose program ended does not count, and stays to be read, its
exit status with it, until a read or `terminal_close` closes it (item 1990). Each is closed after `terminal_idle_s`
without use (30 minutes) and all of them when the daemon stops; the end of a run closes none, so a server it started
stays up for the next message. Dot logs an error from an idle cleanup round and continues checking for idle sessions.

**A helper can hand off its pull request checks (items 1953 and 2046).** Once the PR is pushed and open, the helper
calls `terminal_open` with `background: true` and a single `gh pr checks <number or GitHub PR URL> --watch` command.
Add `--fail-fast` to report the first failing check. The watch starts in the helper's working directory and sandbox
and appears in the top-level chat that delegated the work, where it can be stopped. The helper can finish as soon as it has
the session ID. It reports the PR URL and whether it started a watch. If it could not start one, the parent can
register the watch in its chat.

The daemon waits in the background terminal, with zero model turns while it polls. The chat receives the terminal
session ID and exit status once the command ends, including an error contacting GitHub. The check output is available
through `terminal_read`. The daemon's usual rules for background commands apply, including stop behavior and delivery
to a run already at work in the chat. This handoff is available to delegated runs in the daemon.

`wait_until` (item 887, after OpenMausBot's waits) waits for something to happen, checked in code, with no model turn
spent on the wait. It names one condition:

- a command that only reads on this Mac: it holds when the command exits 0 (`test -f out/report.pdf`, `grep -qE
  'done|Error' build.log`);
- an address: it holds when the address answers 2xx or 3xx;
- a file: it holds when the file is there.

`contains` narrows each one to output, a page or a file that holds a text. The tool checks at least every `every_s`
seconds (2 to 600, 10 by default) for up to `within_minutes` (60 at most, 10 by default; 0
looks once, now), and sooner at first: the
pause before the next check is a tenth of the time waited so far, 1 s at least and 5 s for an address (item 4092). For a
file or a command it is 5 s at most, whatever `every_s` says (item 4392), so that a wait ends soon after its condition holds. A command may run as long as the wait
has left, so `sleep 120; test -f out.zip` within 3 minutes is checked after 2 (item 2420); an address that does not answer within 60 s is a
check that failed. It also reads `condition` as the
command and a `timeout_s` in seconds as `within_minutes` (item 1340): the names a model on the Claude plan guesses
before it looks the tool up. It says when the condition held and after
how many checks, or what the last check saw. On the owner's Mac, the runs of one week slept and polled 131 times in 41
runs (`sleep 60; gh pr checks …`), each poll a model turn.

Each condition is classified as the tool it stands for, under that tool's name: a command as `shell`, an address as
`web_fetch`, a file as `read_file`. So your rules for those tools (on the phone, Settings › Access › How Dot asks,
under **Rules**) bind a wait as they bind the tool.
A command is a check only when the shell guard reads it as reading on this Mac: risk `safe`, with no flag, no file it
changes and nothing it fetches. It runs again and again, and a line that sends, writes or removes would do so each time,
so any other line is refused before it runs. That includes a line the guard lets run unasked as `low`, such as `git
pull`, `git commit`, a script or `gh pr checks`, and a line that reaches the network even when the guard reads it as
safe (`git ls-remote`). Such a step runs once with `shell`, and the wait is on what shows it is done:
a file, or a public address.

An address is checked where `web_fetch` may go. That excludes an address on the local network unless `[web]
allow_private_hosts` is set, and such an address ends the wait at once: no later check reaches it either. Only the
status and whether the page holds the text come back. A file is judged as `read_file` judges it, so a protected place
asks, and it is opened as `read_file` opens one, with no link followed along its path (item 681). A link that came there
after the call was allowed ends the wait, and it is not read. Only whether it is there and holds the text comes back.
The owner's stop and the emergency stop end a wait as they end any call.

**A bare timer is refused (item 2754).** A command that only sleeps, or sleeps and then runs something that always
succeeds (`sleep 90; echo ok`, `sleep 5 && true`, `timeout 60 sleep 90`), holds however things stand, so it is refused
before it runs, with words that send the model to a real condition (a file, a process, an address, a command's output)
or to go on without waiting. The rule: every simple command of the line (split at `;`, `&&`, `||`, `|`, `&` and line
ends) is a `sleep`, a `timeout` around nothing that checks, or `true`, `:`, `echo`, `printf` or `exit 0`, and one of
them sleeps. A command that checks anything is waited on: `sleep 30; test -f out.zip`, `until test -f out.zip; do sleep
2; done`.

**You can end a wait (item 2754).** A wait at work has an X: on its "Waiting for a condition" row with every step shown,
and **Stop** on the waiting line under the conversation ("Waiting · …", beside Details, item 4413). A press of either
ends the wait at once, a check's command with it (`POST /api/runs/{id}/wait/end`). The result is a held condition, not a
failure: "The owner ended the wait: treat the condition as met and go on", with the checks so far, and the run goes on;
it is not stopped. Only a wait of the daemon's own runs can be ended so: a `dotx run` in a terminal waits on its own.

**A hold of the Mac stops a wait's command (item 3773).** While your phone holds the Mac
([Computer use](browser-and-computer-use.md#computer-use)), no command check starts, and one at work is killed when the
hold is asked for. Its process group is recorded as a `shell` command's is, so a restart knows of it. The wait goes on:
the check is asked again every `every_s` and runs once you let go. `within_minutes` keeps running meanwhile, as no time
limit of Dot's is stretched for a hold, so a wait whose minutes run out while you hold the Mac ends as not held, with
the pause as what it last saw. A check whose command ran out of time and whose processes are not confirmed gone ends the
wait with an error, so that no second one runs beside them. An address and a file are still checked: neither runs anything.

**Your message ends a wait (item 1685).** A message you send to a run while it is in `wait_until` (a steer, a queued
message you send on with Send now, the answer to a question) ends the wait at its next check, not as a failure: the
result says "The owner wrote while you waited; their message follows this result. Read it and answer before waiting
again." with the number of checks and what the last saw, and the model reads your message with it. Before, a run sat
13.7 minutes in a wait while your words waited for it. The report of a helper that ended ends a `wait_until` in the same
way (item 4406): the result says "A helper ended while you waited; its report follows this result.", names the helpers
of the chat still at work, or says that none is, and tells the run to wait again only if it still needs the condition. A
note about a reaction, a work order or a note from another chat ends no wait. A wait ends once on a message or a report:
a second wait that starts before the model read it runs its course. In Dot's own loop the message waits in the run's
inbox until the next
step; on the Claude plan (`claude_code:`) the program takes it in right after the result of the tool at work, which
it says (measured on Claude Code 2.1.331), and until then it counts as unread. A run on OpenCode is not ended early yet,
and neither are the other long waits (`delegate` already is, item 1351; a long `shell`, `terminal` waits, browser waits,
`watch_video`).

A command that runs long and ends by itself, as an eval or a long build, past the 30 minutes that `shell` may wait
(`[shell] max_timeout_s`), or for minutes while the run has other work to do (item 508), goes to a terminal session in
the background (`terminal_open` with `background`, item 229): it is not closed while it runs for being left unread, and
the run that started it can end. When it ends by itself, its chat is told once (item 437), and never in a message of its
queue: the Queued list of the composer does not show it, and a stopped chat is not left paused with it. A run at work on
the chat is told at its next step, in a system note that says which command ended, with its exit status and how long it
ran, and nothing it printed, which the run reads with `terminal_read`, as untrusted; it is Dot's note, so it clears no
untrusted mark and is no instruction of the owner. When no run works on the chat, a run is started to tell it, with the
chat's choices, as the end of a run starts its queue's next message; its goal says the same words, Dot wrote them, so it
opens as a note and starts as untrusted as the chat's last run ended. That run starts only when nothing waits in the
chat's queue and the queue is not held, the chat's last run ended done and the emergency stop is not engaged (item
553: a command that ends after you stopped the chat, or while the stop is engaged, starts nothing); otherwise the run
that starts next, a queued message's, or yours after a stop or a failed run, is told at its first step, so your queued
messages and their order stay as they were. This chat › **Working in the
background** lists each of the chat's commands at work, with when it started and a **Stop**. The chat's waiting
line shows them too (item 4413). A command stopped there,
closed by the run or ended by the daemon's
stop tells nothing, and neither does one whose end a run has read itself with `terminal_read` before it was told (item
427): a run that waited for its command and saw it end is not told the same again. A delegated run is offered `background` for
one command only, a single `gh pr checks <number or URL> --watch [--fail-fast]` handed to its parent chat (item 2046,
above); any other command it sets there is refused. Neither does a `dotx` command, which
ends with its run: a command in the background lives as long as the daemon. The end of a helper that a run stopped waiting for tells the chat
the same way ([Delegation](#delegation), item 1351).

### Drafts

`draft_message` writes an email (Mail) or an iMessage (Messages) for you to send (item 314, after Grok's drafts): a
card in the conversation, where it was written, with the recipients, the subject and the words; an email's card says it
goes from Apple Mail's default account. **Send email** or
**Send message** hands it over as it stands; **Edit** turns the card into a form first, and **Discard** drops it, after
asking, with nothing sent. Nothing goes out before Send, whatever the run's approvals, a `yolo` run's too: a draft is
how a run has you look first, and the run goes on at once without waiting for your answer. Writing a draft changes
nothing outside Dot, so the policy allows it (a `notes_write` action, `safe`); a key in it, in an address too, is
refused as it is anywhere else. The tool is in the `drafts` group, and its tool result tells the model not to send the same message
another way. A run's drafts stand in one row that slides sideways where its first draft was written, each card as tall
as the tallest and the next one peeking in, and the phone draws the chat's waiting drafts so (item 2328: four drafts of
a team's outreach stood one under another on the owner's phone). While two or more drafts wait, each card has a tick,
and a bar after the row sends the ticked ones together, one after the other, each with its own words. A draft can be answered long after its run ended, and on
another screen: an open app shows the answer as it comes (the lifecycle stream carries `draft_decided`), and the
phone hears of every new draft ("Dot drafted an email", with the recipients and the subject). A message draft to a
number or address you paired with the iMessage channel is refused, when the
run writes it and when you press Send on a card whose recipient you changed to one: that conversation is yours to
write in, and Dot reads what is written there as your command
([Channels](channels.md#who-may-command-dot-through-this-channel)).

Send gives the draft to `osascript` with a fixed script for Mail or Messages; the recipients and the words reach the
script as its arguments, never as words of the script (`drafts/scripts.py`), and after `--`, so that a subject or a
message that starts with a dash is not read as an option of `osascript` (`-e` would add a line of script). A send the
application refuses leaves the draft "Not sent" with what the application said, and **Send again** retries it. Mail's
`send` answers whether it sent, and an answer of false (no account to send from) is a refusal too: the script ends in
the error "Mail did not send the message" (item 558). A message to several people is handed over one recipient at a
time, and one that fails partway leaves the draft "Not sent" with the names of those it had reached, which you take off
the recipients before you send it again, or they get it twice. When Apple Mail crashed or quit while it was making
the email (`osascript` error -609 or -600 at a statement before the send, which its error names), nothing went out:
Dot starts Mail, waits until it answers (up to 30 seconds), and tries the same send once more (item 2331); a failure of
that second try is what the card says, with what Dot did ("Dot started it again and tried once more, which failed
too"). Mail gone at the send itself is never tried again, as the email may have left: the card says to look in Mail's
Sent mailbox first. A draft in your Gmail or Outlook (`mail_draft`, item 2047) does not go through Mail at all: Send
sends it through the account. A Mail draft names no sending account, so Dot does not move it to one. A second press, here or on another screen, finds the
draft taken (409). A draft the daemon was handing over when it stopped is marked "Not sent" at its next
start, as whether it went out is not known: look in Mail's Sent mailbox or the conversation in Messages before you send
it again. Drafts are kept in the `drafts` table and go with their chat, or with the events of their run when those age
out, once they are sent or discarded: a draft that waits, failed or is being sent stays (item 686). The API: `GET /api/drafts` (the drafts that wait for you, newest first, a failed send among them: the iPhone app's Activity lists them as Ready, item 1825), `GET /api/drafts/{id}`, `POST /api/drafts/{id}/send` (`{"to", "cc", "subject", "body"}`: the words that
go; a message has no cc and no subject) and `POST /api/drafts/{id}/discard`. The scripts were not run against Mail or
Messages themselves, which would send for real: the tests compile them, and give them to a stand-in of `osascript` that
writes down what it was handed.

### Mail and calendars

`mail_search`, `mail_read` and `calendar_events` (item 424) read your mail and calendars in the Google and Microsoft
accounts you signed in ([Accounts](extending.md#accounts-googles-and-microsofts-own-sign-in)), through Gmail's, Google
Calendar's and Microsoft Graph's own APIs, so that neither Mail, Outlook nor a browser has to be open. They are a run's
only once an account is signed in: until then neither they nor their part of the prompt are in it, but on a Mac the
first two are, for its Mail app (below). `account` is the address of one of the accounts: the run's prompt names them,
says that they take no other address, not even one of yours that its notes name (item 2073), and an address no account
has is refused with their list. `mail_search` takes Gmail's search words (`from:ada is:unread newer_than:7d`) or
Outlook's (`from:ada`, `subject:invoice`) and, without any, lists the newest messages of the inbox; `mail_read` reads
one whole: its people, its date, its text (the HTML of a message with no text made text) and the names of its files (it
reads its `message_id` by the name `id` too, the one `mail_search`'s list gives it; item 2602);
`calendar_events` lists the events between two days or moments, in the Mac's time zone, each repeat on its own, with
your answer to each. A list the provider cut says so (more messages match, or the time may hold more events), so that a
run narrows its search rather than taking the first page for all there is. Graph searches no events: with words to look
for, an Outlook calendar is read a page of 100 events at a time, up to ten pages, and its next pages are followed only
on Graph's own address, as they carry the account's token. They only read: nothing is sent, moved or marked read, so
research runs have them too, and the policy sees a read through the network (`network`, `low`).

`mail_search` and `mail_read` also take `mac` as account (item 4462): the Mail app of this Mac, with every account you
added to it, such as iCloud or a mailbox of your own domain, and with no account signed in to Dot. Dot reads it with
fixed scripts of its own (`connectors/mac_mail.py`), whose arguments are the words of the call, so nothing a run or a
mail says is a word of a script. They run in Dot's own process and not in the run's sandbox: macOS turns every script of
a run nobody started away ([Safety](safety.md)), so a schedule that looked into iCloud read nothing. An `apple_script`
for Mail is therefore not started on macOS 26.6.2 and later in a run that has these two and whose scripts are in the
sandbox: its error names them. Mail is started hidden when it is closed, and stays open; it is asked for new mail before a search, once a minute at most, and waited
for up to 10 s (25 s when it has just started), or for 5 s (10 s) where it cannot say how busy it is, as on macOS 26.
A query takes words of the sender or the subject, `from:`, `subject:`,
`is:unread`, `after:`, `before:`, `newer_than:`, `older_than:` and `in:` with `inbox` (as without it), `junk`, `sent`,
`trash`, `drafts` or `anywhere`; what Mail cannot be asked, such as `has:attachment` or `OR`, is refused with these
words rather than looked for. A search looks at the last 3 days, then 30, a year and as far back as the query goes,
until it has as many messages as were asked for; of more than 5,000 that match, only 5,000 are looked at, and the answer
says so. The policy sees a look into an application (`desktop_observe`): a research run may take it, and Supervised,
which asks before a change, lets it through as it does every read. Its risk is that of the script that would read Mail
(`medium`), so a preset that asks about that one asks about this; a rule of yours for it names `mail_search` or
`mail_read` and finds the target `Mail`. `[desktop] read_mail = false` takes `mac` away, as `enabled = false` does.
macOS asks you once whether Dot may control Mail; a run nobody started does not wait for that answer and says where you
give it.

An email for you to send from one of these accounts is a `mail_draft` (item 2047): a draft in that account's own Drafts
(Gmail's drafts API, Graph's messages), a reply in the thread of a message `mail_search` found (`reply_to`, its id:
Gmail gets the thread and the `In-Reply-To` and `References` headers, Graph's `createReply` makes it) or a new mail. Its
card is the one of [Drafts](#drafts), with the account it goes from and **Open in Gmail** or **Open in Outlook**, the
draft's own address there, so you can change it and send it in the mailbox too. **Send email** on the card writes the
card's words into that draft and sends it through the account (Gmail's `drafts.send`, Graph's `send`). Send from one
place: Dot keeps the draft's version as it last wrote it (Gmail's message id, which every save changes; Graph's
`changeKey`) and reads it again first, so a draft you changed in Gmail or Outlook after the card was shown is not
written over: the card says "Not sent: it was changed in Gmail after this card was shown…", and a run asked to write it
again is refused the same way. **Discard** deletes it from the mailbox; one already gone from it (sent or deleted there)
is dropped all the same, and so is one the mailbox could not be asked to delete (the account signed out, the provider
refused), whose card then says it stays in that account's Drafts, or may stay after a 5xx or a lost answer. As with
`draft_message`, nothing goes out before your press, whatever the run's approvals, a `yolo` run's too: the policy sees a
draft (`notes_write`, `safe`) and a key in it is refused. A run writes again a draft of its chat that still waits by
calling `mail_draft` with `draft`, its id; it is read again under the draft's lock, which Send and Discard hold too, so
a draft you sent or discarded meanwhile is a conflict before anything is written to the mailbox, and the run's words do
not go out in place of the card's. The lock holds within the daemon's process (its runs and its routes); a run of `dotx
chat` or `dotx resume` runs in its own process, where the check of the draft's status before the write is all there is.
Only tasks and chats have the tool, in the `accounts` group (a research run's prompt does not name it). A write to the
mailbox is made again only after a 429, the provider's word that it did not take it: after a 5xx or a lost connection it
may have, and a second call could make the draft twice or send it twice, so the card says "Not sent" with "whether it
took the call is not known" and you look in the Sent folder first. A sign-in reads only: a draft is made only in an
account you allowed drafts and sending (in Dot Pair, on the Mac,
[Accounts](extending.md#accounts-googles-and-microsofts-own-sign-in)); another is refused before anything is asked of
the mailbox, with that advice. The tests run against a stand-in of both APIs (`tests/smoke/test_mail_drafts.py`).
Another address's email is still a `draft_message`.

What they return is written by others, since anyone can send you a mail or an invitation: it comes inside an
`<account_content …>` fence and marks the run untrusted, as a web page does ([Safety](safety.md)). A token the
provider turns away before its time is refreshed once and the call made again; a call the provider answers with 429 or
a 5xx, or that does not reach it, is made again after the wait it asks for (half a minute at most), three times in
all; any other refusal is the call's error, with the provider's own words. The tools are in the `accounts` group.
Their tests run against a stand-in of both providers after a real sign-in into a keychain of their own
(`tests/smoke/test_mail_calendar.py`).

## Delegation

`delegate(goal, model?, step?, wait?)` hands a sub-goal to a separate run with a conversation of its own and returns
its result, so a long investigation does not fill the parent's context. The goal's first line names the job in two to six
words of your language, which is the helper's title in the lists (item 4406). The helper takes the model named by `model`
when that model can answer; with none named it runs on the parent's current model (one model per task, item 2725).
Several calls in one turn run side by side (up to `parallel_tools`; a group chat's lead sends its agents their parts all
at once, as many as the team has, up to eight, when its reply's calls all send parts, item 831, and its `message_agent`
calls return at once whatever the step, item 2893), which is how a plan's
independent steps run at the same time; `step` names the plan step the part is, and the report proposes its status. The
parent applies the closing after collecting the turn's results (see the plan above). Two calls of one turn that name
the same step close nothing: their closings conflict, so the step stays as it
was and a note tells the run to read the reports and mark it itself (item 3788). A delegated run cannot delegate again
(the depth is one), nor start once the run that delegated it has ended (item 941: it would take none of that run's
taint and guards), nor ask you a question (its approvals still come to you); it does not take one of the `max_concurrent_runs` slots, starts as untrusted as its parent, and ends
when the parent is stopped. The parent's result names the model the delegated run ended on. The model cannot choose
the delegated run's mode: a research run's helper does research and only reads, and any other run's helper, a chat's
too, is a task run.

The child's first message is its goal and, under it, the state the parent already measured (item 1362): the parent's plan
with the evidence of each closed step, the files it wrote or edited, the newest result of each check it ran, and the
failed calls it left unresolved or resolved, at most 3000 characters. The parent need not write that down in the goal,
and the child starts from it instead of reading the same files and running the same checks again.

**A wait that is cut (item 4406).** A call of `delegate` or `message_agent` that waits, or of `update_plan` that waits for
the helpers it handed the plan's steps to, can be cut while its run goes on: it meets its own time limit (one hour for
`message_agent`, four for the other two), or the program that drives a run of the Claude plan is killed and started
again. The helper is not stopped, and a plan's step stays in progress until the run marks it. The helper works on in
the background, the run is told so in one note ("The call that waited was cut, not the work: ..."), and the report comes
when the helper ends, as below. A run that ends done without having read that note, its call still open, takes the helper with it: its answer does not wait for the part, and nobody
would want the report. A run that is stopped or fails stops its helpers as always, and so does the daemon's own stop.
With eight helpers already in the background of the chat there is no room, and the helper of the cut call is stopped.

A helper whose work is done but holds an act that no later call was seen to confirm reads to the run that asked as "not
verified (its work may stand: check the acts listed under its answer before you send it again)", not as failed (item
4406); its stored status and the plan step's stay failed.

**A wait that a message ends (item 1351).** While a run waits for its helpers, a message of yours that reaches it (a steer, a
queued message sent on, the answer to a question) ends the wait of every `delegate` call of that turn at once (a note
of Dot's, such as another helper's report, and a reaction of yours, a hold or a note, do not, item 2717), as a model call gives way to one (item 509): the call returns with the helper's run id and that it keeps
working in the background, the helper is not stopped, and the run reads the message and goes on. The helper's
report is not lost. When it ends, its chat is told as a command in the background that ended is (item 229): the run at
work in the chat reads the report at its next step, in a note of Dot's (its `steer` event says `of_dot: true`, `source:
"helper_report"` and the helper's `helper_run_id`, item 1686, so a client draws it as Dot's row, not the owner's
message; the phone folds it to one line, "A helper reported back", that opens to the report alone, without
the note's words to the model, item 2329, and the event carries the report's own words and its author as fields, so
that no client reads the note's words (item 2899: `report`, and for a bot's reply to a message `agent_id` and
`agent_name`, which make the line "Scout reported back"; an event written before the fields is
read by stripping the note's wrapper, the system note, the run's id, the fence and the lines the note adds after the
report); a work order's note to its lead says `source: "work_report"` with the
order's fields, item 2451, and the try's run in `attempt_run_id`, item 2588; every other note of Dot's from another
run says `of_dot: true`), and a chat with no run at work gets a run started to read it (its source is
`helper_report`, with the chat's choices and agent), unless the chat's queue holds or
waits, its newest run did not end done or the emergency stop is on: the next run of the chat then reads it at its first
step, so the queue and its order stay as they were. A newest run that nothing of yours ended does not hold the report
back (item 1669): one a stop, restart or crash of Dot cut off, and one your Claude plan's usage limit ended once the
plan's window has reset (with a reset still ahead, Dot wakes the chat 30 s after it). Your Stop and a run that failed of
its own still leave the report to your next message. The report is fenced as third-party content when the helper read
some, marks the run that reads it as that content does, and carries the Verification note. It closes no plan step:
the note says the step it was started for stays as it is, and the run checks the report and marks it itself. `wait`
false starts the helper and returns at once, for a run that has other work or nothing left but to say what it waits
for: it ends its turn, and the chat is woken when the helper ends, with no model call and no blocked tool call
meanwhile. A chat lets at most eight helpers work in the background. Stop is not changed: a Stop of the run stops
its helpers too, those it still waited for and those it stopped waiting for, and their ends are stored before its own;
what a stop ended is told to nobody. A run that ends done leaves its helpers at work; one that fails or is stopped stops
them. A helper the store cannot keep when its run lets it go is stopped, and the call that let it go fails with the
store's error. A report is kept in the store (the key `detached_helpers`) until a run has read it: one handed to a run
that ends without reading it (stopped, failed, or still waiting for a place to run) waits for the chat's next run, and a
command schedule's run, which asks no model, is handed none, so it is told after that run. A note of another chat or a
work order that reached a run too late to read stays in its chat as a message, and marks the run as reading it would
have; a command's run takes none. When the daemon stops or crashes, a helper ends with it as every run does (a run the
daemon's stop cuts keeps the helpers it let go on, as it did not fail), and the next start resumes it (item 1668): a new
helper run of the same parent in the helper's chat, with its goal and choices, whose first message is the resume note
(how it was cut, the calls of its step and how each ended, its plan), and which is kept in the old one's place, so that
the chat is told its report when it really ends. The parent's run
stores a `helper_resumed` event (`run_id`, `from_run_id`, `step`), which no page draws, and the report the chat reads
says a restart cut the helper off and Dot resumed it. A helper is not resumed when `[agent] resume` is `off`, when it was
cut longer ago than `resume_within_s`, when another run went on in its chat, when it was itself resumed after a restart (no loop of
restarts). As for the parent, a call interrupted while it ran holds the helper back if its kind is unknown or it may
have acted outside Dot (for example a payment, message, upload or release). In these cases its
chat is then told that a restart cut it off, that it did not fail and why it was not resumed, so the run delegates the
work again rather than taking it as a failed part. A helper the run still waited for when the daemon stopped ends with
that run, whose own resume note names the cut `delegate` call. On the phone
**Helpers** in the chat's ⋯ menu says how many helpers work now, whichever run asked for them (items 3999 and 4407), and opens a sheet
that names what each does now and has **Details** and **Stop**. In a group chat the helpers are the
team's members (item 2896): the menu counts them after the lead's run ended too, while a member it let go works on, and
their sheet leads with "N helpers at work" while two or more work.
A call of `message_agent` (item 2263) is released the same way, by your own message only (a note of Dot's from another run
does not release it): the agent is not stopped, and its reply reaches the chat as a note that names the agent when it
ends (item 2717). Dot Next draws that reply by where it came: in a group chat it stands as the member's own message
(item 2912: the member's face and name over its report, drawn as Markdown with the files it names as chips, its event
says `group: true`); in any other chat it stays the one quiet folded line "Scout reported back", which opens to the
report. The lead of a group chat is released from its `message_agent` calls to the team's agents at once
(item 2893, as `delegate` with `wait` false is): each returns when the agent's run has started, so the agents work
side by side whether the lead sends their parts in one step or in several, and the chat keeps at most eight of them
going (a ninth is refused before it is launched). New words of the lead to an agent that still works on a part of the
chat reach that run as a note before its next step, marked as the lead is, and start nothing (item 4406; its `steer`
event says `of_peer: true`, and the note's fence names `Dot`); the same part sent twice, in one reply or later, is
refused, and so are a note past the twelve a run takes in and one to an agent whose approvals ask the owner less than
the lead's do now (the lead waits for its reply and sends the rest as its next part). The replies are held two seconds
(`GROUP_REPORT_GRACE_S`) so that agents that end together are told in one
run, and each note says which agents still work. Your Stop of the chat also ends the helpers a lead that ended done
left at work, which it did not before. A `message_agent` outside a group chat, or to an agent that is not in the
team, and a `dotx` command's, wait as they did.
An agent of a group chat that works at the lead's message keeps `message_agent` (item 2895), the one delegated run that
does: for it the tool writes to another agent of the group, whose run reads the message as a note before its next step
(`steer` event with `of_peer: true` and `reaction: "quiet"`, so that no model call gives way to it and a run about to
end reads it first), starts no run, and is refused when the other does not work, when it says nothing (ok, ready,
thanks), or past four messages a run, two to one agent, or twelve notes taken in. An agent that ends done says its
answer to the agents of the chat still at work the same way. The work orders keep waiting as before (a plan's fan-out ends its wait on a message of yours, as a `delegate` call's does, item 3070). The helper of a run of one of your agents carries the agent's id (item 553): its tools are those the
agent is bound to, as its parent's are, and its prompt holds the agent's instructions. A step it hands to you, or a
question for your yes, that nobody answers in time is kept where its parent keeps them, with `[policy] unanswered =
"park"` (item 485, [Autonomy](autonomy.md#autonomy-approvals-goal-mode-and-the-end-of-a-run)): your answer goes to the
parent, or to a run that goes on from it.
