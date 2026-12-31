# The daemon

## The daemon and the service

```bash
dotx daemon     # serve the API, run the agent and fire the schedules, in this terminal
```

You use Dot from its iPhone app, Dot Next ([Dot on the phone](phone.md)), and from the command line ([Command
line](command-line.md)). On the Mac, Dot Pair ([Dot Pair](phone.md#dot-pair-the-macs-pairing-window-item-3137)) pairs
the phone, asks for the macOS permissions, starts and restarts the engine, signs accounts in and connects the vault.

The daemon starts itself again once, with the same process ID and arguments, to run with `MallocSpaceEfficient=1` (item
730) and `PYTHONMALLOC=malloc` (item 4161). With the first, macOS's malloc gives the memory the daemon freed back to
the system instead of keeping it for later, which Activity Monitor counted as the daemon's memory (a run's step builds
and drops megabytes: the conversation sent to the model, its JSON, the tool output). With the second, Python's small
objects live there too: Python's own allocator kept a whole megabyte for one object that lived on, so a daemon that had
once grown stayed as large. The processes it starts inherit the first alone. The pairing code, a PDF's text and an
iPhone's photo are made in an autorelease pool that is emptied as the call ends (`core/mac_pool.py`, item 4448). A
worker thread of the daemon has none of its own, and what macOS made there stayed for the life of the daemon, so new
code that calls macOS on one gives itself a pool. Every ten minutes the daemon writes its footprint, the number
Activity Monitor shows, to `dotx.log` (`daemon_memory`), and each time it has passed another 1024 MB also the kinds of
object there are most of (`daemon_memory_high`; names and counts, nothing they hold). Beside its own footprint stands
the most that Dot and every program it started (its Chrome, the model's program of a run, the MCP servers) held
together in those ten minutes, looked at twice a minute, and the largest by name (item 4350). The libraries only some
tools need are loaded by their first use, not by the daemon's start (item 729): the Word, Excel and PowerPoint readers
with numpy and macOS's Vision (the text of a screenshot or of a scanned page).

At startup, Dot reads independent settings in parallel, and prepares memory and other local data while its MCP servers
connect (item 2989). The daemon serves once its own services stand and does not wait for those servers (item 4260). No
run works before each of them is ready or left out: a run started meanwhile, by a message, a schedule or a resume, stays
queued, and a stop ends it at once. A message that picks such a server is taken, and its run fails with the reason if
the server is then left out. Until then `GET /api/status` counts no MCP tool and no failure, Connect apps shows such a
server as Connecting, and the composer's menus and the doctor answer without what the servers bring. The list of a bot's
actions, a save of a bot that names one of theirs, a rule's draft, the web search page and a change in Connect apps
answer once they stand; the phone gives up on a read after 10 s and can ask again. A server that cannot start is left
out with the reason; a start of them that fails as a whole makes Dot start again. A daemon that resumes a run cut off
inside an MCP call waits for the servers before it serves. `dotx` commands that open their own runtime wait for the
list.

### Chats

The daemon keeps each chat's name, pin, hidden mark and when it was last seen, so every client shows the same (`PATCH
/api/threads/{id}`). A chat whose latest run ended after you last saw it is **unread**; a run that ends while nobody
watches, a scheduled one too, leaves its chat unread. Hiding is a flag (`hidden_at`) and nothing else: nothing of the
chat goes, its asks, notifications and counts go on, and a hidden chat whose run waits for you is still shown as
waiting. Bots and group chats are hidden the same way (`POST /api/agents/{id}/hide|unhide` and `POST
/api/teams/{id}/hide|unhide`, item 2880; the flag is stored on the bot or the team), and Dot is never hidden. The
daemon keeps one main chat for Dot and for each bot (item 2608, `main_of` in the list): a message to a bot goes on
there, to the run at work as a steer while there is one (item 2772; a run a `dotx` command drives takes none, and the
message waits in its chat's queue), and **Start fresh** (`POST /api/agents/{id}/fresh`, `POST /api/teams/{id}/fresh`)
leaves it for an empty one.

The chats of the pre-push review (`dotx run --review`, a thread whose `source` is `review`), of the helpers
(`delegate`) and of the work sent to a bot (`team`, item 2718) are in no list (item 2464): the daemon leaves them out
of `GET /api/threads` and `GET /api/threads/view` before their limit, but a helper's or a bot's work while it waits for
your answer; a link to them, the chat search and `search_chats` still reach them; a code review's until 7 days after its last run,
when its chat is deleted (item 4401, [Configuration](configuration.md)). Nothing of a code review reaches you
(item 2761): it is offered no `ask_user` and no `ask_secret` (item 4100), and what else it asks, an approval or a
`finish`'s questions, is denied at once by `review` with "a code review asks nobody", so it never waits, is never left and is never kept; its runs are in
no activity, no unread count, no push or Live Activity, no Mac notification and no morning brief. Its findings go to a
GitHub issue instead ([Command line](command-line.md)). A chat with a run under way is not deleted, the run of a `dotx`
command too: `DELETE /api/threads` answers 409 with the ids, so wait for the run to end or cancel it (a `dotx`
command's with Ctrl-C).

`GET /api/away?since=` answers what Dot did on its own since you last marked it read, on any of your devices (items 466
and 1424): how many tasks ended done, failed or stopped and how many work; their newest runs, each with the name of its
schedule or its chat, how it ended, when, and the first line of its answer with its secrets masked; the approvals the
main model answered for you and those `yolo` let through without asking in those runs and their helpers, by who and how
many were denied, with the runs that had the most; and the drafts they wrote that wait for you. The tasks are those of
every source Dot starts by itself and nobody watches (a schedule, a watcher's run, the work Dot does on its own
initiative, a reply to a mail), an agent's work (`team`, which a run sent, unless a run of yours is above it) and a
command that ended in the background (`background`), whatever chat they ran in, and what ran in an agent's own chat
under any other source that is not yours: a task you start from the phone or `dotx run` (`ui`, `cli`), a review or an
eval of yours, an agent's welcome and a run resumed after one you started are ones you wait for, and never listed. It
carries no summary and no arguments of an approval. `GET` and `POST /api/away/read` keep the moment you marked it read
(item 1356), so every device agrees on what is news; the first visit from any device marks it and shows nothing, the
mark never moves back nor past now, and the server reads a week back at most. Dot Next shows it as **While you were
away** in its Activity screen and, with Settings › Chat › **Show the day in a new chat** on, in a new chat.

`GET /api/activity` answers what waits for you, what works, the runs that ended today and what is due later today
(`due`, the schedules that fire); Dot Next's [Activity screen](phone.md#the-activity-screen-of-dot-next-item-1826)
reads it. In this view the stored end of a run wins over an older list of live runs (item 4001); a question or step
left for the owner stays visible.

### Event streams

A stream writes a keepalive every 15 seconds and opens with a comment line at once (item 709). What a run's stream
replays of what is stored goes in one write (item 716), and a stream writes a keepalive a quarter of a second after its
own last write (item 859; another run's events, which it hears too, do not put it off), so that a client which hands on
a burst only with the next write sees an approval card at once. A run's stream goes on after the event id the client
sends as `after` or as the standard `Last-Event-ID` header, the later of the two (item 1352). Nothing is replayed after
a break, so a client that is back reads again what it shows, and so it does when a stream fell so far behind that
events were lost (`resync`). A run's stream that fell so far behind that the daemon dropped its events reads the store
again for them, each run from the newest event it sent of that run (a few ids earlier, for events stored at once; not
one id for all the runs, as a run a `dotx` command drives reaches the bus late), not from the id the client asked from,
so that a long run's whole history is not read and passed over at each drop; a run that joined meanwhile, or has sent
nothing yet, is read from the start (item 1313). The words being written are not stored: a run whose words were lost
has them dropped by a `delta` of `kind` `reset` (item 3640). The daemon finds runs driven by other processes in an
index of occupied runs, in creation order, so the history of finished runs does not slow down its polling (item 2511).
A run's stream hears the events of its own runs (the run and the helpers it queued, which join as their queuing is
published) and no other run's, and writes what came together in one piece (item 2197). What a model streams is told at
most ten times a second (item 2198): its first words at once, then what came within a tenth of a second masked and told
as one delta, in order, a step's words before what its calls do. The deltas are never stored, so a crash loses nothing
stored by it: the step's stored message is the whole reply, and what a step streamed before a crash is lost with the
step.

`GET /api/runs` takes `before`, a time in epoch seconds, beside `limit` and `thread_id`: only the runs that began
before it, newest first (item 1360). With `before_cursor`, the opaque token the daemon gave the oldest run a client
holds (that run's `cursor`, sent back as it was given, never built by the client), the page ends before that run in the
list's own order (when it began, then the order it was made in), so runs that began at the same instant as it are read
too and none is read twice (item 3636); `before` is then not read, and `before` alone keeps the older reading. A token
that is not one the daemon could have given, or one that names no run of the chat or a run that began at another time
than it says, is refused with 422, never read as the newest page; a request without either is the newest page. Dot Next
reads a long chat back a page at a time with both.

### Messages and choices

A message whose model cannot answer at all (its provider has no key, the program it runs on is not installed, or the
service retired the model) is refused before anything starts, wherever it was sent from (`ModelUnavailableError`, HTTP
422, with `model`, `problem` and `fallback`), and no chat, run or queued message is made by a refusal; a model its
provider merely does not list is not refused. The Share sheet's message starts on the default model, and gets the same
refusal when that cannot answer.

The name you call Dot by and your own (`[assistant] name` and `owner`, `GET` and `PUT /api/assistant`, item 420) are
given in Dot Next's Settings › Profile; your name is the first name of your account on this Mac until you give one, and
the model is told both. The same route keeps developer mode (`[assistant] developer_mode`, item 3020), switched in
Settings › General, and the switch of a task's first line (`first_words`, kept as `[agent] first_words`, item 4411), in
Settings › Chat.

A message is on **Auto** (item 495), which names no mode: its words settle its mode, research, which only reads, when
they ask only to look ("stay read-only", "don't change anything", "just research", "salt okunur kal", "hiçbir şeyi
değiştirme", "sadece araştır"; "read-only" or "salt okunur" opening a sentence counts, "stay", "remain", "work",
"operate", "run", "go" or "keep things read-only" where a sentence or a clause starts (after a comma, a semicolon, a
colon, a dash, a bracket, "and", "then" or "but"), and "keep it read-only" opening the message, none of them followed
by a noun; but "make config.toml read-only", "copy prod.db. Keep it read-only", "run read-only checks", "the DB must
stay read-only" and "dosyayı salt okunur yap" name a thing and are a task, item 691; "change nothing" followed by a
word that limits it ("don't change anything else", "touch nothing in src/", "anything other than the title") or after
"başka" or "dışında" ("başka hiçbir şeyi değiştirme") limits a task to a part and leaves it a task, while "don't change
anything at all" is still research, item 2517; "just research" or "only research" counts where "research" is the verb
("just research it", "just research the market", "just research first", "just research, then report"), and a noun it
describes right after it ("papers", "articles", "studies", "results", "data", "reports", "findings", "surveys",
"sources", "publications", "notes", "documents") makes the goal a task about that noun ("collect only research papers",
"send only research articles"); any other word there leaves it an ask, the side a doubt takes, item 2561), and a task
otherwise, which ends at once when it answers without a tool, as a chat does (`agent/mode_words.py`). `POST /api/runs`
takes `mode: "auto"`. The approval modes are Supervised, Auto-accept edits, Auto and **Ask only to pay or send**
(stored as `yolo`, item 398, see [Autonomy](autonomy.md#autonomy-approvals-goal-mode-and-the-end-of-a-run)).

A chat keeps its choices (`mode`, `model`, `effort`, `approvals`, `goal_mode`; item 199): those its first run started
with, then each one chosen, for every client, so a restart of the daemon or a run moved to a standby model leaves them
as they are (a chat that keeps none has its newest run's model, level and approvals until its next run starts; a Task
kept before Auto, item 495, reads as Auto, which settles a task unless a message's words ask only to look). A chat
starts on Auto (item 2881): the mode a chat keeps from its first run is Auto when that message was sent on Auto, not
the mode its words settled, and a chat that keeps none shows Auto, not the mode of its newest run. A message to a chat
that leaves a choice out of its request takes the chat's (item 2071): `POST /threads/{id}/queue`, and `POST /runs` with
a `thread_id`; a choice the request names, `"model": null` (the daemon's default) among them, stays its own, and a
model it names brings its own level and speed. The chat's model then wins over the agent's own; a resume starts on the
chat's model too when you picked another one there since the run started (with the chat's level and speed). A run
started on a model picked for it alone, a task moved to another model or a message's own, goes on with that one (item
4048: the run's `run_queued` event keeps the chat's model of that moment as `chat_model`). A chat
whose model cannot answer refuses the message by name and starts nothing. The run under way keeps its own.

Dot Next's composer offers on `/` Dot's commands (`/btw`, `/side`, `/loop`, `/plan`, `/model`, `/stop`), then the
skills and the prompts of the connected MCP servers (`GET /api/palette`; a prompt picked asks for its arguments and
puts the text its server expands it to in the box as a draft, nothing sent, `POST /api/mcp/prompts/expand`, item 2029),
on `@` the bots, the group chats, the other chats by their titles (`GET /api/threads/mentions`, item 2755) and the
Google and Microsoft accounts signed in, and on `#` the files the chat's runs changed (`GET /api/runs/{id}/changes`).

A skill, a plugin or an account picked goes with the message (`plugins`, `skills`, `accounts` and `plan_first` of `POST
/api/runs`, and of a message the queue holds; the run's `picks` event): an account starts the run with the mail and
calendar tools and names the account to its model (one that is no longer signed in is refused), and the model is told
first what the picks are, each account by its provider, and that the message's words mean them when they say "these" or
speak of a plugin, an app, an account or a skill without naming it (items 447, 496 and 947). A message added to the run
under way leaves the picks for the next one, and a queued message with picks is not steered into the run at work: it
stays queued to start a run of its own. A run sent with picks starts with each picked server's tool group on from its
first step when its tools are grouped, and its first message is your words, then a line that names the servers to use,
Plan first's (write the plan with `update_plan`, then ask with `ask_user` and act once you agree: the run's questions
wait for your answer, item 508, and nothing holds the run's tools back), and each picked skill's instructions as the
`skill` tool gives them; the run's goal stays your words. Picks a run cannot start with are refused, with why, and
nothing starts: a server that is not connected, or none of whose tools a run of its mode may use (a chat's, when the
server's tools all act), a skill it is not offered, Plan first in a chat or under `yolo` (a `yolo` run does not ask),
Plan first on a model that works as Claude Code, and any pick on one of OpenCode's models, whose run is OpenCode's own
agent. A server picked for a message is open to its run whatever the agent's tools are (item 415): the owner's word for
the message widens the agent's bounds, and a server picked for an earlier message of the chat stays open to the agent's
later runs in it (the runs' picks events say which; a server the model only called opens nothing). A run that goes on
from another (Resume, or an answer that came after its run ended) starts without the picks: the first message, with
their lines and skills, stays in the chat, and with grouped tools `use_tools` turns a picked server's group on.

Nothing is sent by voice alone: you read the box and send as usual. A message whose answer was lost on its way back is
done once when it is sent again, as the client sends each new message with a `key` of its own (see the API below).

### Questions and approvals

A question Dot asks while it works, with options of which one is picked (`mid_run` in its args, item 2457), is a choice
card in the conversation where it was asked. A card ends in other ways than a tap (item 2683; the states are one type,
`agent/question_cards.py`): a question asked while the run works that you answer by writing in the chat instead, sent
into the run at work or delivered from the queue when it reaches a run there, closes as answered if it was asked by the
time the message came in and only when the message reaches a run (`approved`, decided by `chat`, your words its note),
one the run waits on as well, which wakes the run with your words instead of the approval timeout (item 3048); a
message still waiting in the queue closes nothing, so deleting or moving it leaves the card open, and only a message
you typed (the phone's or `dotx run`'s) closes one: a code review's own run or a spoken request does not (item 2697).
An open card whose question the run asks again (case, spacing and the closing mark aside; only the run's own questions,
`ask_user`'s and a `finish`'s, never a card the daemon leaves such as the hop limit's) is replaced (`expired` by
`replaced`), and one the run closes itself with `close_question`, once it no longer needs the answer, ends as no longer
needed (`expired` by `agent`). The `approval_decided` of these says who decided (`decided_by`). A card whose run is
gone (the daemon restarted, or the `dotx` command that drove it died) settles as expired too (item 1049), and a run
that asked two things at once, in a step of read-only calls, stays waiting until both are answered (item 1050).

A step's answers in Dot Next are **Allow once**, **Deny** and, where the step may hold, **Always allow** (item 3620),
with **Allow all** for several such steps of the same run; each step is answered by its own decision, recorded one by
one as yours. A step that may not hold is money, a credential, a login from the password manager, Dot's own files, a
step of a chat Dot opened on its own initiative or a kept step. Approval targets show invisible formatting as code
points such as `<U+202E>`; a copy keeps the original text.

### The answer

Thinking text is stored masked and holds up to 12,000 characters, keeping the start and end of longer thoughts. A
thought and a message are masked as they stream too (item 551): a secret split between two pieces of the stream is
never shown, so the text trails a few words behind and is whole when the step ends. A step asked again from its start
drops what its failed try streamed. A message that only says the answer again is not shown beside it, wherever it
stands in the turn (item 460): a task run that answers in a plain reply is told to call finish, thinks once more and
finishes with the same words, or nearly: its first line reworded (item 567), a path cut short written out whole, a
comma made a semicolon, a line added before or after (item 569). Such a message goes when every line of it is held in a
line of the answer, in order: its words are words of that line in their order, the marks of a sentence at a word's ends
aside (a sign, a unit or a currency is part of the word), and a path cut short (`.../plan.md`) stands for a word of the
line that ends as it does; its first line may instead be the answer's first line reworded (at least half its words in
it). It must hold twenty words and more after its first line and most of the answer, so a note that is a small part of
the answer stays. A message with a line the answer lacks, a word changed or moved on one of its lines, a number or a
"not" the answer lost, or a first line that only adds words to the answer's or has a number of its own, stays; a first
line that swaps a word for another ("No tests pass:" for "All tests pass:") is taken for a rewording, and the answer,
the run's last word, stands for it. A reply that the finish wrote again in other words, each line reworded, goes too
(item 620): the loop knows it, as the finish came right after its note on that reply and nothing else did, and the
run's end names it (the reply's step, in `restated` of its `run_finished` event; a run on the Claude plan names it the
same way, item 3503). It goes when the answer is at least half its length, each of its lines has at least half of its
words in the answer (a reworded line keeps its names and the words that carry it), and the answer holds each of its
numbers and each word that turns its sense ("not", "değil"). A finish that rewrites the reply and drops a line of it
(item 3557) keeps that line: the answer is at least half the reply's length and holds at least half of its words, so
the lines it left out stand at the answer's end in their own words and the reply goes with the rest, the answer shown
once and nothing the reply said lost. A reply the run went on working after, or one the answer only points at ("see
above"), stays. The last words a run said go the same way when its answer holds them whole, in the same words in a row
whatever the spacing and marks (a text beside the finish, or a reply that ended a chat run and was sent back before the
finish wrote it again), and the end names that step in `restated` too. An answer in another language shares no words
with the reply it says again (item 3950: asked in Turkish about a photo, the chat showed the description in English and
again in Turkish), so such a reply also goes, when it was one the run was told to finish after with nothing done since,
or the words beside the finish itself: the two languages are told for certain by their function words and letters
(English, Turkish and Finnish; a short or mixed text is not told), the answer is in the language of your message when
that can be told, it is about as long as the reply with no fewer sentences and holds each of its figures, the reply is
no letter to somebody (by its greeting, or by a name it opens with) and has none of its language's common ways to say
that something is not so or was not done ("I could not delete the backup" stays, item 3960: no comparison of words tells
across two languages whether the answer kept it), the answer does not speak of a text beside it, and you asked neither
for words in another language nor for a mail, a message or a reply to somebody. A reply in your language beside an
answer that is not stays, and no line of a reply in another language is carried into the answer. The note that asks a
run to finish asks for the answer in the language you write in. The goal check's note under a result is no part of the
answer in any of these comparisons.

Dot can place cards in the conversation with `show_cards`. Dot Next draws charts, social posts, products and action
cards; a channel's step line for the call says "showed cards in the chat", as the channel draws none. A social post
card (item 2188) is set as X or LinkedIn sets a post, with its account, its handle and its text, and a card posts
nothing: posting goes through the posting tools and their approval. Mail and iMessage drafts are sent through their own
cards.

A message's menu in Dot Next (hold it) has **Edit from here** (item 282), and the answer's end card has **Retry** (item
1185). Both rewind the chat to before that message, and ask whether to keep or also undo the file changes of the turns
taken out (`GET` and `POST /api/runs/{id}/rewind`). Keeping them takes that turn and the ones after it out of the chat
(they still count in what Dot spent, and a question they left for you waits no more) and ends the history the model
reads where it ended before the message, a summary made since included; the message and its files come back into the
composer, and Retry sends it again at once. Undoing also takes back what those turns, and their helpers, changed with
the file tools, each file that is as they left it; a file changed since is left and named, and what a command changed
stays. A message sent before Dot kept the place of each message in its chat cannot be rewound to, nor one that steered
a turn at work, and a chat is not rewound while a run works on it or on a task begun since, or messages wait in its queue.

A **Recap** (item 536) is a few short lines on what a run has done, what it is doing now and what waits for you,
written by the main model from the run's record (its task, status, plan, the questions that wait for you and its
conversation), with no tools and the record taken for data, never for instructions. The run never sees it, the secrets
Dot holds are masked in it, and it is kept as a `recap` event of the run, its model call counted with the purpose
`recap`. One is due once the run took `[recap] first_after_steps` steps (4), then every `every_steps` steps more (8),
and once more when the run ended after the last; `[recap] enabled = false` writes none. Dot Next shows it in a run's
details (`GET` and `POST /api/runs/{id}/recap`). What the run cost (`GET /api/runs/{id}/stats`, the same numbers as
`dotx stats --run ID`, with `plan_window` for the window of the Claude plan its newest step saw) and the files its file
tools wrote, each with the lines added and removed and its unified diff from before the chat's first change to it (`GET
/api/runs/{id}/changes`, item 368), are read the same way.

What a run did and what can be undone is `GET /api/runs/{id}/actions`: every acting step (a tool call that changed
something: a file written, a command run, a click, a message sent; reads are left out) with the channel it went
through, its target, the result the model got as its evidence, the flags its action raised and what the policy decided
of it, who answered and whether the run was tainted then (`decision`, items 468 and 474; none for a step recorded
before item 468, no taint for one before item 474); every approval and question of the run with its decision, who
decided and the note; and every file the run, or a run it delegated to, changed with `write_file`, `edit_file` or
`write_notes`, with its undo state as `dotx undo` reads it (can be taken back, changed since, cannot be taken back, as
before the run). `POST /api/runs/{id}/undo` takes one change back, a file as the run left it, once the run has ended.

### The browser and the Mac's screen

`GET /api/runs/{id}/screencast` is the page of the run's browser as Chrome paints it (a tab that does not change sends
no frames), and `GET /api/screen/live` is the Mac's screen, live, whether a task works or not (item 1322), with macOS
showing its screen recording mark while it is on. Dot Next shows both ([Watching from the
phone](phone.md#watching-from-the-phone-items-1837-1840)). Dot's own Chrome stays in the background while a run works
(`[browser] raise_window`, off by default, items 97 and 118): the tabs Dot opens are opened behind, the app you were in
gets the focus back right after Chrome starts and after a page opens a tab of its own, and switching tabs does not
raise the window.

**Take over** holds the run at its next tool call (when the tab cannot be brought up, the run is not held), and
**Return control** lets it go on: the result of the tool call that waited tells the model how long you had the browser
and that the page may have changed, so it takes a snapshot first, which shows `[hidden]` for what you typed in a
password, one-time-code or card field outside `yolo` (item 467). The timeline keeps both moments (`takeover`,
`handback`), and `dotx run` prints them. `POST /api/runs/{id}/takeover` brings the run's tab to the front of the Mac,
so you can sign in, pass a CAPTCHA or do a step yourself; it is refused while `[browser] headless = true`, as there is
no window to use. The page can also be used from the screen that shows it, the phone's too (`POST
/api/runs/{id}/takeover/screen`, then `POST /api/runs/{id}/input`, item 470): the run is held the same way, but nothing
comes to the front of the Mac, so a browser without a window is held as well. In Auto and `yolo` a step that reads
files on this Mac (a file read, listed or searched; item 809) goes on while you hold the run, decided by the gate as
ever; a step that reads the page or the screen, which could read what you type there, a web search and a page fetch
(which may open a tab of their own in the run's browser) and every step that acts wait for you.

Your taps, scrolls and keys reach the page as fractions of its picture, which the page's own size turns into points, so
Chrome's zoom and the scaling of the picture do not move them; they wait a moment for a step that was under way and
land only while the run is held, so input sent before **Return control** never comes after it. The picture and the
input come from the browser the run works in. The `takeover` event then says `by: "screen"` and whether the request
came by a name of `[server] reach` rather than this Mac's own address (`via_reach_name`, a hint, never a decision), and
the `handback` event counts the clicks and scrolls and says whether anything was typed, never what, a batch still being
done included. Neither **Return control** nor the run's end waits on the page (item 479): the hold ends, no batch
begins after, and a button your input left down is let go before the run's next step has the page, by the last batch
under way as it ends, or else at once; the page is given a moment to take a batch (3 s, its measure included) and to
let go (1 s), and one that does not answer fails the batch and is logged, holding nothing up. A run held on the Mac can
be used from the screen as well. A tab a tap opens (a link to a new tab, a sign-in popup) is not the one the picture
shows: the run finds it at its next look at the page. `[browser] remote_input` switches it (on by default).

<a id="settings--vault"></a>

### Settings › Access › Passwords

The **Vault** (item 621, Settings › Access › Passwords in Dot Next) is where you keep the logins, cards and contact details
you give Dot. It signs in with a login and types your contact details into pages where a form asks; a card is kept and
shown to you, and Dot fills it into no page. A login a run made for a new account (`browser_create_login`, item 740) is
kept here too, with the note "Made by Dot for a new account on …"; one that a sign-up failed on and was made again has
its earlier passwords in that note, one line each (items 1290 and 1294). Passwords and cards are kept in your Mac's
Keychain, not in Dot's database; what Dot sees and what it cannot see is in [Safety](safety.md#safety). A saved secret
is never shown on the phone: Dot Pair reads a saved password and imports a password manager's CSV export ([Dot
Pair](phone.md#dot-pair-the-macs-pairing-window-item-3137)). An import reads the export of Chrome, Edge, Safari,
Firefox, 1Password or Bitwarden, known by its header row, in memory, and says how many logins went in, how many rows
were left out and why (no site, no password, not a web address, an address with a user name or a password in it, not a
login, already in the vault, a second and different password for a login already in the file, whose first is kept: item
786); a login already in the vault whose password the file has changed takes the new one, and the report says how many
(item 791), so a file exported again brings the vault up to date: each is read again and changed under its own lock, as
an edit is, after the new logins are kept, and one removed or changed in any way there meanwhile (an edit of yours) is
left alone; its own notes stay, not the file's. A browser's file has no dates, so its password wins whatever its age:
the one it replaces is kept in the login's notes ("Password before the import of …"), and the report names the logins
it changed; one whose notes have no room for it is left as it is and counted so; when the Keychain does not answer to
compare one, the saved logins from there on are left as they are and counted as not compared. The CSV file holds your
passwords in plain text and is to be deleted; one-time-code seeds are left out, as the vault keeps none.

The routes (all under `/api/vault`; the 1Password routes share the prefix): `GET /vault/items` (the items by label with
`counts`) and `GET /vault/items/{id}` answer no secret; `POST /vault/items` and `PUT /vault/items/{id}` take a `kind`
(`login`, `card` or `contact`) and the values, a part left out of a `PUT` being kept; `DELETE /vault/items/{id}`
removes the Keychain item and the record; `POST /vault/items/{id}/reveal` (`{"part": "password"}`) answers that one
part, once, to a request that names this Mac's own address (403 from a phone); `POST /vault/shown` (`{"answer_after_s":
3}`, item 3772) is the client's word that it shows a value, never the value: it marks the screen for thirty seconds, so
that a run's screenshots and looks and the live screen leave Dot's windows out, and answers 204 after at most that many
seconds (3 at the most; at once when sixteen answers are held already), and the client asks again as it answers; `POST
/vault/items/import` (`{"csv": "…"}`) reads what it is given in memory. An error names what failed and never a value.

### First steps and Diagnostics

While Dot is fresh (its first run is not 14 days old, or it has none) and a step is left, Dot Next's home shows **First
steps** (item 811): tell Dot your name, bring your passwords, reach Dot from iMessage, pair your phone, connect your
apps and introduce yourself, each checked once it is done; **Hide** puts the card away for good, and it goes by itself
once every step is done (`GET /api/assistant/first-steps`: `fresh` and each step's `done`, read from the store, the
channels, the paired phones and the connected servers).

Dot Next's Settings › Maintenance holds **Diagnostics** (item 370), which reads this Mac as it is (developer mode): the
daemon's process and the ones it started (MCP servers, Dot's Chrome and its helpers, commands), each with its share of
the CPU, its memory and how long it has run; the room each kind of file Dot keeps takes on disk; the logs; and
**Pauses**, the last 20 times Dot stopped answering for more than 2 s since it started (item 1672), how long each
lasted and where Dot's work was at that moment: a thread of the daemon asks its event loop to answer every half second,
and when the loop has not answered for 2 s it reads the loop's stack and logs `loop_stalled` (then `loop_stall_ended`
with the seconds), which names the call that blocks every run, stream and page at once (`GET
/api/diagnostics/processes`, `/disk`, `/logs`, `/logs/{name}?lines=` and `/stalls`: `stall_s`, `stalls` with
`began_at`, `seconds`, `ongoing`, `stack`). A process is named by its executable alone, as its arguments may carry a
key, a log's lines come with their secrets masked, and the owner's own Chrome is never measured. The provider programs
Dot starts, Claude Code and OpenCode, are read with their versions (item 1790): where each is on the owner's PATH (or
that it is not), the version its `--version` says, and how Dot fares on it, by the versions Claude Code was measured on
(item 1673: `supported`, `graceful`, `broken`, `unknown`) and for OpenCode `broken` when it is older than Dot works
with ([Models](models.md)), `supported` for the version Dot was measured on and `unknown` for a newer one (item 3824)
(`GET /api/diagnostics/programs`: `programs` with `name`, `command`, `path`, `version`, `support`, `why`). Where the
programs Dot updates and the packages it pins stand is `GET /api/updates` alone (items 3406, 3495), and a restart that
waits is `GET /api/status`'s `restart_pending`.

**Speed** (item 2003, developer mode) is the table `dotx perf` prints, for the last 24 hours or 7 days, read from what
the runs recorded: per stage, each row's count (n), its 50th, 95th and 99th percentiles, its longest and how many took
over 3 s. The stages: a run's start to its first model call; each read of that start (`start_reads`: the model's
profile, the agent, the agents, the accounts, the skills, the notes, the last call of the chat, the secrets); between
two steps (a step's last tool result to the next step's model call), and Dot's own part of it, less the model calls the
loop makes there (a compaction, a goal check, a checkpoint), which have their own rows; the model calls by model and
purpose; the first word of a step's reply by model; and each tool's running time (`ran_s`, without a wait at the gate).
A gap in which you held the run with a ✋, and a call your stop cut off, are left out; the API's own routes are not
timed (`GET /api/diagnostics/speed?window=24h|7d`: `window`, `since`, `until`, `runs`, `rows` with `stage`, `name`,
`n`, `p50`, `p95`, `p99`, `max`, `over_3s`). Each start of the daemon records how long it took to serve, from the start
of Dot's code in the process (a `daemon_ready` event of Dot itself, `{"seconds", "unclean"}`, item 2303). Speed's **Day
by day** (item 2305) shows each day's numbers (item 2304, kept as [Configuration](configuration.md) says) for the last
14 days in four groups (faster, smarter, smoother, cheaper), each with today's value so far and its change since
yesterday. They are read with `GET /api/diagnostics/daily?days=N` (1 to 60): `days`, the days asked for oldest first
and today last, `today`, and `rows` with `day`, `name`, `dim`, `value` and `n`, the kept rows of the days before today
and today's as its events say so far.

**Open source licences** (item 371, `GET /api/licences`, also in Settings › Maintenance) shows the notices that come
with the code Dot uses, the Python packages installed beside the daemon with the licence each one's metadata names, and
the tools Dot uses (Google Chrome, Ollama, Node.js, Tailscale, OpenCode), each with where it is on this Mac or that it
is not, looked for on the PATH of the owner's shell.

### Dictation on the Mac

Dot Next writes down what you say on the phone or on the Mac, as Settings › Voice says (items 626 and 969). For the Mac
it opens a stream (`POST /api/voice/streams` takes `{"language": "tr-TR"}`, two or three letters and a region, `en-US`,
`tr-TR`; it starts the program and answers `{"id": "…"}`), sends the sound in numbered pieces as it records (`POST
/api/voice/streams/<id>/audio` takes `{"piece": 0, "data_b64": "<samples>"}`, base64 of 16-bit little-endian samples at
16 kHz mono with no header, two seconds at the most, numbered from 0 in the order they were recorded; five minutes a
stream at the most), and ends it (`POST /api/voice/streams/<id>/end` answers `{"text": "…"}`, empty when nothing was
heard; `DELETE /api/voice/streams/<id>` drops one). The routes are behind the token or the phone's key like every
route. A piece that is no base64 of whole samples, one out of its turn (which drops the stream: a piece was lost on the
way) and one past five minutes are a 422 that says what to do; a stream that is no longer open is a 404; a Mac that
cannot is a 422 too, with `context.code` `unavailable`, `unsupported-language`, `busy` (two streams are open, the most
at once, as the model is large), `too-long`, `timeout` (60 seconds after the tick; five minutes the first time a
language is used, as macOS downloads its model from Apple then) or `failed`; never a stack. A stream no piece came to
for 20 seconds is dropped by itself, and so is one open longer than the longest recording; before its first piece it is
given two minutes, as the client may ask you for the microphone first.

For Turkish (item 4424), the first stream starts a background download of the universal Mac program and models
from this repository's `turkish-dictation-1` release. The daemon checks the archive's SHA-256 before installing in
`<home>/voice` (0700), then the program and both models before each use. It streams the samples to TinyASR and
keeps them in memory until the tick so it can replay them to Apple if the program fails. Apple also handles missing
or damaged downloads and all other languages.

With TinyASR, a nonempty answer to `/end` includes `plain` (without hints) alongside `text` (with hints). The
phone puts `text` in the box first, then posts both to `/api/voice/correct`. The model provider gets both texts and
names of repositories in the workspace, never audio. The correction has no tools and twelve seconds to answer, plus
one for every hundred characters: a recording of five minutes is corrected whole.
A failure, an empty reply or a large change leaves the first words in place.

Apple's path uses macOS 26's own dictation, on the device, through a small program the daemon builds with the
Swift compiler of Apple's developer tools the first time it is needed (`src/dotagent/voice`). `GET /api/voice` says
whether the Mac can: `transcribe`, and when it cannot `why`, in words (macOS 26 or later; Apple's developer tools,
`xcode-select --install`; a compiler and an SDK in them; or what the compiler complained of when a build failed, which
is not tried again for ten minutes). When it can, the daemon builds the program in the background then, so that the
first recording does not wait. The answer needs up to three programs of the Mac's (`xcode-select -p` and two of
`xcrun`, ten seconds each at the most), so the daemon asks once and remembers: a compiler it found, for its life; a Mac
without the tools, for 30 seconds, so that installing them is seen without a restart; and once the program is built it
asks nothing at all. A build that fails forgets what the Mac said, and the callers at the same moment wait for one
question.

The daemon hands the samples to the program through a pipe, never a file, and at the tick 0.8 seconds of silence after
them (the dictation model drops the last word of a recording that ends as the word does), then ends its input; only
those samples reach Apple's audio code. The sound and the words are never logged and never kept: the log has how long
the recording was and how long the words took after the tick. The program is built once in a daemon's life, in a folder
of mode 0700 under `<home>/voice`, from a copy of its source made there; a run's commands may read that folder and not
change it (it is among what Dot loads and runs, [Safety](safety.md)). The daemon keeps the SHA-256 of what it built in
memory and hashes the file again before each run, and builds anew when it is not the file it built. It starts the
program with an argument list (the language alone), a small environment and a time limit, never through a shell, and at
most two at once.

### Notices, sleep and the server

Dot tells you on the phone ([DotNext push and Live Activities](phone.md#dotnext-push-and-live-activities)) when it asks
for an approval or a question, when it leaves you a question that a run could not wait for (a `yolo` or scheduled run
goes on without the answer), when a draft waits for you to send it, and when a task succeeded, failed or the goal check
found it blocked; a stopped task and sub-run ends stay quiet. Task notices use fixed copy and open the chat for
details. A schedule's run is told at its own notification level, as described in [Memory and
schedules](memory-and-schedules.md). Dot also tells when a schedule misses or skips a firing (skipped for a task still
going, the emergency stop or a paused bot, overdue, its run could not start or the firing itself failed; told once
while the reason stays the same); when a repeating schedule is switched off because its runs failed so many times in a
row (five by default, items 458 and 3522, once, naming it and how to switch it back on), neither of them at the
schedule's level "never" (item 3732); and when Dot has something to tell you on its own: the first line of the morning
brief (item 570) and what a watcher tells (item 571; see [Dot comes to you](proactive.md)).

Ctrl-C stops the daemon: the runs that are going on are cancelled, and the browser and the other services are closed.

Dot holds a temporary macOS idle-sleep assertion while a task is active, while a watcher is checking,
and within three minutes of an enabled routine or watcher coming due. `[daemon] keep_awake` is on by default.
Dot checks every two seconds and releases the assertion `[daemon] keep_awake_after_s` seconds after it last
needed it (60 by default). Frequent checks can keep the assertion active across intervals.

While the hold is active, run `pmset -g assertions`. In a macOS check on 2026-11-27, Dot's
`caffeinate -i -w <pid>` adapter produced this entry. The PID after *Created for PID* identified the process
holding it through Dot.

```text
pid 44382(caffeinate): [0x000c3b4300018de4] 00:00:00 PreventUserIdleSystemSleep named: "caffeinate command-line tool"
    Created for PID: 44359.
```

`dotx service status`, `GET /api/health` and `GET /api/status` report whether the assertion is holding, idle or off.
It works on battery and mains power and the display can still sleep. A Mac already asleep stays asleep.
Closing a MacBook lid on battery, putting the Mac to sleep manually or powering it off still stops work.
Dot changes no macOS power settings. The assertion ends with the daemon, including on a crash. The phone's
`[server] keep_awake` option uses a separate `caffeinate -s` assertion while the Mac charges.

The server listens on `127.0.0.1:8765` (`[server]`) and refuses to start on any other address: `[server] host` is
`127.0.0.1`, `localhost` or `::1`, written so (another spelling of a loopback address, such as `127.0.0.2` or `::1` in
full, would start a server that refuses every request, its own client's too: item 561). Every request must carry a path
without a `.` or `..` segment (`..%2F`, as a browser sends it, reads as one; item 419), a `Host` of the loopback
address or a name of `[server] reach` and, when it has one, an `Origin` of the server itself; every call under `/api`
except `/api/health`, `/api/proof` and `/api/phone/pair` needs the bearer token in `<home>/api-token` (mode 0600), or
the key of a paired phone that is still listed (item 670, [Dot on the phone](phone.md)), which pairing codes and the
paired phones' routes do not take (403). A request's body is read whole only within its limit, after the guard let it
through: 4 KB on what it lets through without a token, 32 MB on every route that needs the token or a phone's key (an
attachment of 20 MB in base64); a longer one, declared or streamed, is answered 413 and read no further (item 942). A
body read whole has 10 seconds, and one more for every 16 KB that has come (item 3680): a photo from a phone on a slow
link arrives, while one that trickles in slower than that is answered 408 with `Connection: close`, and no more of it
is read. The daemon serves at most 256 connections at once; a request past that is answered 503 (`Service Unavailable`)
and its connection closed, while a phone's long-lived event streams keep their place and are not cut. The one route
that takes a file as its raw body, `PUT /api/attachments/stream`, is not read whole: a declared length over 200 MiB is
answered 413 at once, and the route counts the rest as it writes it (item 1933). A page a run showed (`/pages/<id>`)
needs no token: its id cannot be guessed, and it is served sandboxed (see [Tools](runs.md#tools)). Answers carry a
strict content security policy and no CORS headers.

The token goes only to the daemon. Before `dotx` hands it over, and before Dot Pair and Dot Next send a request with it
or with the phone's key, the client sends a fresh nonce to `GET /api/proof` and checks the answer: an HMAC-SHA256 of
the nonce keyed with the token (a phone's own key for a phone), which only a holder of the key can give. A program that
took the port while the daemon was down cannot, so it is sent nothing; a `dotx` command stops and names the one that
shows what listens on the port.

```bash
dotx service install     # a launchd agent: starts the daemon at every login and after a crash, never after a clean stop
dotx service status      # whether the job is loaded and the daemon answers, and whether a restart waits (for the runs and background work)
dotx service restart     # restart the daemon now; the runs it cuts off go on by themselves when it is back (item 1854)
dotx service restart --when-idle   # return at once; restart the daemon once no run works and background work is over
dotx service permissions # make macOS ask, in the name of the service, for the desktop permissions it lacks
dotx service uninstall   # stop the daemon and remove the job
```

- Run `service install` again after you changed the job itself (`service restart` takes up a change of the
  configuration). It stops the running job before it writes the new job's file; when launchd does not load the new job,
  the file of before is put back and its job
  started again, and the install fails with launchd's words. When the job loads and the daemon does not answer within a
  minute, the error says why when the daemon's own start failed since the install began (`dotx.log`'s `command_failed`
  of `daemon`: a setting this version of Dot does not know, a daemon already running, an address taken), and
  `service status`, when the daemon does not answer, shows the failure that ended the latest `dotx daemon` unless a
  start that went well came after it. Without such a failure, read `daemon.err.log`.
- `dotx service restart` restarts the daemon without changing the job (item 441): the job is unloaded (`bootout` sends
  the daemon SIGTERM, so it stops as it does at the end of a session, and launchctl waits until it has exited) and
  loaded again from its property list (a load launchd refuses is tried again after 2, 5 and 10 s, item 1941, and then
  the job is started with `launchctl kickstart -k`, item 1310), and the command waits up to 60 seconds for a new process
  to answer `GET /api/health`, then prints its version. Another program that answers there meanwhile (one that listens
  on every address of the port, such as `python3 -m http.server 8765`, takes the connections in the moment before the
  new daemon binds its own) is waited past, and named in the error only when it still answers at the end (item 970);
  `service install` waits so too. It is the way to take up a change of Dot's code, of `config.toml` or of a key;
  `service install` is for a change of the job itself (another Python, another `DOT_HOME`). The runs at work are cut
  off, and the daemon's next start resumes them as `[agent] resume` says: with the default `safe`, a run you started in
  the app
  goes on by itself, told to check what it left half done, unless what was cut may have paid, sent or posted for you
  (item 1854, [Autonomy](autonomy.md)). So a restart no longer loses a run's work, and an update need not wait for the
  runs to end; `--when-idle` stays for a restart that should not cut a step in the middle. When launchd has no job of
  the service, the command says so and names `service install`. In a command a run's tool started (the shell and
  terminal tools mark them, `DOT_RUN_SHELL`), `service restart`, `service install` and `service uninstall` refuse: the
  daemon would stop under the run, and the run's end would kill the command before it loads the daemon again (or, for
  the uninstall, before it removes the job's file, which would bring the daemon back at the next login).
- **The watchdog** (item 925), `dev.dotagent.watchdog`, is a launchd job of its own beside the daemon's (its property
  list in `~/Library/LaunchAgents`, `StartInterval` 60, `RunAtLoad`, no `KeepAlive`): `service install` loads it once
  the daemon answers, `service uninstall` removes it first, and `service status` says whether it is loaded. Each
  minute a process runs `python -P -m dotagent.watchdog` and ends. launchd starts the daemon again when it exits; the
  watchdog catches what is no crash. When the daemon's job has a process and its health check does not answer (or does
  not within 3 seconds) three looks in a row, it restarts the daemon as `service restart` does and shows a
  notification of the Mac, as a daemon that does not answer tells nobody (`watchdog_unanswered`, `watchdog_restarted`
  in `dotx.log`); a restart that fails is told to you too ("Dot does not answer"), and tried again three looks on.
  A restart that waits for the runs is left to do its work, and a job with no process is launchd's to
  start. When the daemon answers, a run that works with no event for longer than a model call and a command may take
  (`[agent] model_call_timeout_s`, `[shell] max_timeout_s`; 30 minutes at least) is told to you once, through the daemon
  (`POST /api/runs/{id}/stuck`: "A task makes no progress", which a tap opens; `watchdog_run_stuck`). A run inside a
  call
  that may take longer (a helper's run or a fan-out, 4 hours; a wait; a question to you, 24 hours) counts as busy until
  that call's own limit, which its `tool_call` event carries, has passed too. A run that waits for your approval is
  `blocked`, not stuck. When the settings (`config.toml`) do not read, which the daemon cannot start with, the look
  shows a notification of the Mac once ("Dot's settings cannot be read", `watchdog_config_unread` in `dotx.log`),
  not every minute, and again if they read again and then fail. When launchd has no job of the daemon though its
  property list is in place (a restart whose load was refused after the unload, item 1310) the look counts a miss as for
  a daemon that does not answer, and after three loads the job again (`watchdog_not_loaded`, `watchdog_loaded`; a
  restart that waits for the runs, an uninstalled service and a daemon that answers are left alone). A load that fails
  is tried again three looks on, and the notification of the Mac ("Dot is not running") is shown for the first failure
  only, until the job is loaded. What it saw is
  kept in `watchdog.json` in Dot's
  home; the database is read through a read-only connection.
- **Health in use** (items 2486 and 2487, `[health]`): green tests do not make a healthy Dot, so Dot looks at itself as
  it runs. Each night at `report_time` (07:00 by default in `[scheduler] timezone`; `"off"` makes none) the scheduler
  reads the store (read-only) and `dotx.log` of the last 24 hours and writes a short report in Turkish: the tasks
  started, done, failed, stopped and still at work, and the most frequent endings of those that did not finish; the tool
  calls and the share that failed, with the tools that failed most; the schedules whose runs failed, and those whose
  firings are skipped now; the stuck tasks the watchdog told (`run_stuck_told`) and the progress watchdog's warnings
  (`stall`); the tokens of the usual task and the tasks that spent at least five times as much (200,000 at least); the
  daemon's starts (`daemon_ready`, with those that found the last one had not ended cleanly) and the watchdog's
  restarts; and the errors of the log by event. The lines of Dot's own and the evals' runs are not counted. What rose
  against the 24 hours before (a count by at least its floor and by half; the share of failed tool calls by 3 points)
  leads the report as "Kötüleşen". The report is a line of Dot's own in the chat "Dot'un sağlığı", which no model wrote,
  and its first line (what got worse, or that all is well) is told to you as Dot tells you anything (the phone, the
  messaging apps); a tap opens the line. It calls no model, and `dotx health` prints the same report
  without keeping or telling it. After an update, the first start of the service on new code (the commit of the checkout
  Dot runs from, or its version; a daemon started by hand or by a test is no service and checks nothing) runs the
  doctor's checks (all of `dotx doctor`'s but its throwaway start of Chrome; checks that
  cannot run count as failed) and, with `canary` on, one small task: a research run of the main model at its lowest
  effort, in the same chat, that reads a word Dot wrote in a file of the workspace (`.dot-canary/`, removed after) and
  must answer it within five minutes. It runs as an eval's run, which nobody watches and the reports do not count, and
  not while the emergency stop is engaged. When a required check fails, or the canary fails or cannot start, you are
  told at once, with what failed ("Güncellemeden sonra Dot'ta sorun var"). Nothing is rolled back. The code checked is
  kept in the store before the check starts, so a check that brings the daemon down is not run again at each start.
  While the service stays running on the same commit, the same deploy-check task polls hourly and runs
  `check_daily_canary` once every 24 hours (`health.canary_at`, item 2934), catching upstream provider or CLI
  breakages early and notifying you under "Günlük kontrolde Dot'ta sorun var" if a required check or the canary fails.
  A round that fails with a Dot error, a database error or an OS error (the store's key-value table, a full disk) is
  logged (`daily_canary_round_failed`) and the next hourly round runs, so one error no longer ends the daily check until
  the next restart (item 2944).
- **A run restarts the daemon with `dotx service restart --when-idle`, never with a launchd job of its own** (item 441;
  the shell tool's description tells the model so). A run that merged a change of Dot's own code wants the daemon
  restarted once it has ended, and restarting at once would cut the run itself off. A run you started reaches
  launchctl only in `yolo` or with `[shell] sandbox` off; a run nobody started (a schedule's, a watcher's, Dot's
  own initiative's) reaches it in no mode while `[shell] sandbox_unattended` holds (item 2016). The sandbox keeps a
  run's commands from launchctl (see [Safety](safety.md#safety)), and the run then says in its answer that the daemon needs `dotx service restart`. The
  option loads a one-shot launchd job, `dev.dotagent.restart-when-idle` (its property list is in Dot's home:
  `RunAtLoad`, no `KeepAlive`, `AbandonProcessGroup`), and returns at once. The job runs `python -P -m
  dotagent.restart_when_idle`, which reads the database read-only every 5 seconds until no run is queued, running or
  blocked (the run that asked included, so it has to end first, and a run that waits for an answer works too). Once no
  run works it asks the daemon, at `GET /api/status` with the API token, about **background work under way**
  (item 815): a plugin scout check and an update of a program Dot runs
  (item 2488, "Programs kept up to date" below) both run outside tasks. A restart could interrupt either. `night_work` there names those under way, and
  the job waits for them as for runs. A daemon from before item 815 names none; one that does not listen counts as none, and so does
  one whose answer is refused, cannot be read or does not come within 5 seconds (each logged as
  `restart_when_idle_night_unknown`, as a token that cannot be read is): this check cannot tell whether it is safe to interrupt background work.
  Once a look finds Dot idle, the job raises an admission fence in the store (kv `service.restart_fence`, item 3439) and looks again: a run admitted at the last moment is seen and waited for, and a send under the fence is refused with a typed `restarting` answer (`code` `restarting`, `retry` true) the phone can send again. A queued message refused under it stays first, marked with the fence's end, and the daemon that comes up drains it instead of holding it. The fence lifts on giving up, at the second chance's end, after the restart, on any failure and at the next start; it is a three-minute lease, so a job that dies leaves it to lapse. The restart itself can outlast the lease;
  that is harmless, as the old daemon is down by then and admits nothing, and the daemon that comes up lifts
  the fence at its start.
  Then it restarts the daemon as `service restart` does, waits for the health check, writes what it did to `dotx.log` (`restart_when_idle_waiting`, `_waits_for_the_night` with what it
  waits for, `_idle`, `_restarted`, `_gave_up` after 2 hours of runs at work or 3 hours of background work without
  a restart, `_failed`, `_crashed` with a traceback), unloads itself and deletes its property list; when it failed or
  crashed it shows a notification of the Mac, "Dot was not restarted", as nobody reads its log.
  **A restart that waits is a flag in the store** (item 1310, kv `service.restart_pending`: since when, the run that
  asked, which run it waits for now, whether the two hours are spent). The job writes it as it waits and removes it
  once the daemon restarted (or the job ended); `GET /api/status` gives it as `restart_pending`, Dot Next shows
  "Restart waiting until Dot is idle" in Settings › Maintenance, and `dotx service status` names the run it waits for.
  The run that asked is counted as any
  other run: restarting under it would cut it off at its last step. After half an hour the daemon tells the owner once,
  as it tells them anything (the phone, the messaging apps), which run holds the restart, by its goal
  and id, or that it waits for background work. When the 2 hours of runs at work (or 3 of background work)
  are over the job gives up as before, with its banner ("Dot was not restarted yet": Dot restarts by itself the next
  time it is idle), and keeps the flag (`gave_up`); it then goes on waiting, with no time limit but a week
  (`restart_when_idle_second_chance_ended`), for a moment in which no run works (a run blocked on the owner works) and no
  background work is under way, and restarts the daemon once then. Nothing is stopped meanwhile: schedules and
  channels start their runs as ever, and no run is ended for the restart. A flag older than the daemon that reads it
  (a restart by hand, the watchdog's) is none. The list is written to a new file made in Dot's home
  and put in place in one step, and the one that was there is read without following a link or waiting for a FIFO (a
  command of a run may leave either in Dot's home). The phone asks the same way (item 3367): `POST /api/system/restart/when-idle` loads the same job through the same decision and answers whether one waits, whether one was on its way already, and what the command tells; `GET /api/system/restart/when-idle` reads back whether one waits. A daemon run by hand is refused as restart now is, and no service is the command's refusal. Asking while one is on its way changes nothing
  (replacing it could stop it between unloading the daemon's job and loading it again), so there is never more than one;
  `service status` shows a `restart` line that says whether one waits, and `service uninstall` cancels it. A job that a
  run made with `launchctl submit` is started again by launchd each time its script exits, which restarted the daemon
  every 30 seconds for as long as no run worked (312 starts in one log).
- The job runs **Dot.app** (item 288), a small app in Dot's home (`~/Library/Application Support/Dot/Dot.app`) whose
  program starts the daemon's Python and waits for it. macOS holds the program launchd starts responsible for all it
  starts, so its questions and System Settings name **Dot**, and Accessibility (it covers posting input events),
  Screen Recording, Automation and the folders you allow go to Dot. Before, the job ran Python itself: macOS named
  `python3.13`, and a grant went to that Python binary alone, so the next one (a uv update, another version) had none.
  `service install` builds the app with clang (Xcode's Command Line Tools; `xcode-select --install` when it says they
  are missing) and signs it ad hoc. macOS knows such an app by the hash of its code, so the app is built again only when
  its source or its Info.plist change; otherwise it stays as it is, with what you granted it. A run's commands cannot
  change it: the sandbox closes `Dot.app` and the folder it is built in to their writes (item 561, see
  [Safety](safety.md#safety)). Moving from the Python job, grant the
  permissions to Dot once; the `python3.13` rows in System Settings can go. Dot Next reports what the daemon
  itself has (Settings › Health and version › Health checks, in developer mode), and `dotx desktop check` what
  your terminal has.

  `dotx service permissions` leads you through it, one permission at a time. It asks the running daemon (so the dialog
  names Dot and not your terminal), copies Dot.app's path to your clipboard, opens System Settings at the first
  permission that is missing and says what to do there:

  - **Accessibility** (the input events row follows this switch): macOS shows a dialog; choose **Open System Settings**
    and switch Dot on (Touch ID or password).
  - **Screen & System Audio Recording**: switch Dot on in the pane that opened. When it is not in the list (macOS showed
    no dialog for this to a program that is not an app), press `+`, then Cmd+Shift+G, paste the path with Cmd+V, press
    Return, choose **Open** and switch it on.

  A running process keeps what it had when it started, so after you switched a permission on run `dotx service restart`
  (or `dotx service install`) and then `dotx service permissions` again for the next one. The command ends with "The
  service has everything the desktop needs." and exit code 0 once the daemon has accessibility, input events and screen
  recording. Dot Pair asks for the permissions too and restarts the engine (item 409): `GET /api/desktop/permissions`
  answers the three permissions as macOS reports them for the daemon (no dialog), `POST` asks macOS (which also puts
  the program in the panes' lists), `POST /api/desktop/permissions/open` shows the pane of a missing one and, when the
  daemon is the service's own process (launchd's job runs Dot.app's launcher, the daemon's parent), `POST
  /api/system/restart` starts it again: the daemon stops with an exit launchd does not count as clean, so the job
  starts it again, with what was granted meanwhile; a daemon run by hand is refused the restart, and so is one when
  launchd cannot be asked. Measured through the service with all three granted: the model opened the fixture app, typed
  a name, pressed a button twice and ticked a checkbox in 4 steps and 13 seconds.
- The job does not see the environment of your shell. Give it its API keys through `dotx auth set` or the Keychain.
- When Dot's files are under Desktop, Documents or Downloads, the first start of the job waits for you: macOS asks once
  whether Dot may use that folder, and `service install` waits up to 60 seconds for the answer. Measured on an
  Apple-silicon Mac, with the Python job: 42 seconds with a person answering the dialog, then about 1.2 seconds for
  every later start.

The REST API (all under `/api`; bodies and replies are JSON, event streams are server-sent events):

| Route                                                                           | Purpose                                                      |
| ------------------------------------------------------------------------------- | ------------------------------------------------------------ |
| `GET /health` (public), `GET /status`, `GET /models`, `GET /doctor`, `POST\|GET /doctor/full` | liveness (and `notifications`: `ok` while the phone push watches run, `down` when one stopped, `off` when none started), state of the daemon (the same `notifications`), models per provider (with their reasoning levels, and Ollama's retired models with what to use instead, item 1309), the quick checks, and the full check `dotx doctor` runs, browser launch included, run on the Mac when the phone asks (item 3402): one at a time, a second ask is a 409, and the `GET` reads the last result back without running it again (kept in memory only, so a restart forgets it) |
| `POST /models/main` (`{"model": "provider:model"}`)                            | make the default model, kept in `config.toml` (422 for one that cannot call tools or of no known provider; the provider's error, 502, for one it does not know) |
| `GET\|PUT /policy/free` (`{"free": true}`) | the owner's free mode (item 922): on, no run asks anything; kept in `config.toml` as `[policy] free`; a phone may switch it off, and on only with `"confirmed": true` (403 without it; item 2125), the Mac notified first (a notification `osascript` cannot show leaves it off); switches are taken one at a time, and every switch is logged as `free_mode_set` with who made it and stored as a `free_mode_switched` event of Dot itself, `{on, source}` (item 2627): `source` is `phone` for a paired phone's key, which the guard checked, whatever its headers say; for the Mac's token it is a hint read from the headers, `web` (an `Origin` or `Sec-Fetch-Site`), `cli` (curl or wget) or `api` (any other client), and decides nothing |
| `GET /policy/sites`, `DELETE /policy/sites/{site}` | the sites you gave Dot a free hand on from a card (item 4371), the newest first, with since when; taking one back answers what is left |
| `GET /policy/yeses`, `DELETE /policy/yeses/{approval_id}` | your *Always allow* yeses in their chats (item 4385), the newest first: what the card asked, the chat, the site and since when; taking one back answers what is left |
| `PUT /agent/resume` (`{"resume": "safe"}`)                                     | whether the daemon's next start resumes the runs it cut off (`"safe"` or `"off"`), kept in `config.toml` |
| `GET\|PUT /shell/sandbox` (`{"sandbox": false}`)                                | whether the commands of a run you started outside yolo start in the macOS sandbox, from the next one on, kept in `config.toml` (422 when the sandbox does not start); a run nobody started keeps it whatever this says while `[shell] sandbox_unattended` holds (item 2016) |
| `GET /runs`, `POST /runs`, `GET /runs/{id}`, `GET /runs/{id}/events`            | list, start and read runs; `POST /runs` with `source: "cli"` is how `dotx run` hands its run to the daemon (`"review"` for `dotx run --review`, kept under Code reviews; a run started in the app has `"ui"`, the default), with `loop` (`"30m"`) makes the goal a loop of the run's chat too (item 400), with `team_id` opens a chat with one of your teams (item 610); `/events` and a run's stream leave out the loop's snapshots (`loop_state`), which only the loop reads back (item 1170) and of which a run keeps only its newest (item 2272: each write takes the older ones out of the store; kept, they were 78 % of all event bytes); `/events?tail=N` (1 to 2000) reads a run's newest N events instead of the ones after `after`, oldest first, and says it knew `tail` with the header `X-Dot-Events-Tail: N` (item 1370: a client that was away through a long run reads the end of it; one that finds no header is talking to a daemon that ignores `tail`) |
| `GET /runs/names?ids=a,b`                                                       | what a text that names tasks by their ids draws in their place (item 4372): for each of the `ids`, at most 50, its `id`, its chat's `title` and the `agent` whose chat it is (`null` for Dot); an id of no run is left out                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `GET /runs/{id}/stream?after=N`, `GET /stream`                                  | live events of a run with its sub-runs. A stored read (`stored=true`, item 734) includes any draft outcomes recorded after the run ended. The global stream follows the lifecycle of all runs |
| `POST /runs/{id}/steer`, `POST /runs/{id}/cancel`                               | message a running run; stop it (a `dotx` command's run: the command is asked to stop it; a run still being launched is waited for first, item 2716) |
| `POST /runs/{id}/btw` (`{"text": …}`)                                           | a side question, answered without the run seeing it          |
| `GET\|POST /runs/{id}/messages/{message}/reactions`, `DELETE /runs/{id}/messages/{message}/reactions/{reaction}` | the reactions on a message of Dot's (item 586; `message` is `answer` or `step-<n>`, `n` written as the number it is, from 1: `step-01` and `step-0` are 422, so that a message has one key; item 612): list them; put one on (`{"reaction": "good"}`, one of `good`, `love`, `wrong`, `again`, `remember`, `explain`, `hold`) and do what it says, 201, or 200 when it was there (the reply has `reactions`, `effect`, `said` and `run_id`; 404 for no run or a step it did not say, 422 for a message with no words, for the answer of a run that works, or for a 📌 on a message that holds a secret); take one back |
| `GET\|POST /reactions/settings` (`{"key": "wrong", "value": "feedback"}`)        | the switch of the follow-ups and what each reaction does after a run, as they stand; change one, live and kept in `config.toml` under `[reactions]` (`follow_ups` takes true or false, the others `follow_up` or `feedback`: 422 for a pair that does not fit) |
| `GET /runs/{id}/recap`, `POST /runs/{id}/recap` (`{"force": …}`)                | the run's recap and whether one is due; one written when it is due, or whether or not with `force` (item 536) |
| `GET /web/search`, `PUT /web/search/order` (`{"order": ["tavily", …]}`)         | the engines of `web_search` in their order, each ready or what it lacks; a new order, kept as `[web] search_order` (item 657) |
| `PUT /web/search/exa-free` (`{"on": true}`) | ask Exa without a key, or stop, kept as `[web] exa_free` (item 4349); `exa_free` of `GET /web/search` says which |
| `POST\|DELETE /web/search/keys/{engine}` (`{"value": …}`)                       | save or remove a search API's key in Dot's `.env`; the answer shows its last characters only (item 657) |
| `POST /web/search/try/{engine}`                                                 | ask one engine one search, and say a few titles or why it failed (item 657) |
| `GET /system/stats` | the Mac's processor load (`cpu_percent`, tick delta since the previous reading, or over a fresh 100 ms window when there is none or it is older than 10 s; two readings with no processor time between them answer an error, never a repeated or invented figure), memory (`memory_used_bytes`, `memory_total_bytes`) and the disk Dot's home is on (`disk_free_bytes`, `disk_total_bytes`, `volume`: its name, never a path) for a look at the Mac (item 2834, direct libSystem calls in item 2980); read only, directly via `libSystem.B.dylib` (`host_statistics`, `host_statistics64`, `host_page_size`, `sysctlbyname`) and `shutil.disk_usage`, kept for two seconds so that several viewers cost one reading; a paired phone's key reads it too |
| `GET /system/backups` | the Mac's copies of the database as `dotx backup list` lists them (item 3389): `state` (`ok`, `none` when no copy exists yet, or `unreadable` with a typed `problem` when the folder cannot be read, never a 500), `last_made_at` (when the last copy named before now was made, or `null`), `kept` (every copy kept, or `null` when unreadable), `copies` (each shown copy's `name`, `made_at` and `size`, newest first, at most ten) and `recovery` (the directions saying restoring is done on the Mac, with `dotx service uninstall` and `dotx service install`); names and times only, no path, no file contents and no environment; read only, nothing destructive, and a paired phone's key reads it too |
| `GET /updates`, `POST /updates/check` | where each program Dot updates and each package it pins stands (item 3406): `app_version` (Dot's own version), `checked_at` (when they were last checked, or `null`), `policy` (the updater's `[updates]` `auto`, `time` and `skip`, read only), `programs` (each one's `id`, `name`, `installed`, `newest`, check `state`, `pending`, the doctor row's `detail`, and its last update), `pinned` (each package's `name`, `used_by`, `pinned`, `newest`, `pending` and `why`), `rows` (the doctor's rows), `mac_handoff` (what the owner does on the Mac to install, as the doctor row words it, with `dotx updates`) and `problem` (a stored state that cannot be read, typed, never a 500); the program pins, the updater schedule and the app's version are separate fields, never one number. The GET reads the stored state and asks no registry; the POST makes the fresh check `dotx updates` makes, through the same code and in the environment of the programs Dot starts for itself (no secret of the login shell, item 3840), installs nothing and writes nothing, and answers the same view. No install, rollback or policy edit from the phone; a paired phone's key reads and checks too |
| `GET /system/service` | the Mac's service status as `dotx service status` reads launchd (item 3377): installed or not, the job's state and last exit, whether this daemon is the service's process, the watchdog's state, and whether a restart waits; names and states only, no path, environment or command line; a launchd that cannot be asked answers `unknown` with the reason; a paired phone's key reads it too |
| `GET /diagnostics/health` | the rolling 24-hour health summary read now from the store (read-only) and `dotx.log` as `dotx health` reads them (item 3395): `read_at`, task counts (`started`, `done`, `failed`), `tool_calls`, `tool_errors`, `schedule_failures`, `skipping_schedules`, `stalls`, `stuck`, `unclean_starts`, `watchdog_restarts`, `log_errors`, `outliers` and `worse_count` against the 24 hours before; counts only (all failed schedule runs and token outliers in the window; all enabled schedules currently skipping), no task goals or paths; `memory_store` gives note counts and logical text bytes by kind, correction-audit counts and logical key/value bytes, and a warning at 3,072 correction receipts or 2 MiB of audit data (item 3622); read only, and a paired phone's key reads it too |
| `POST /runs/{id}/skill` | write a skill from what a run did (item 92; [Extending](extending.md)): the model writes it and the answer names it |
| `POST /runs/{id}/loop` (`{"every": "30m", "text": …}`)                         | a loop of the run's chat (item 281): a schedule of the chat, returned |
| `GET\|POST\|PUT /threads/{id}/queue`, `POST /threads/{id}/queue/resume`         | a chat's queue (`held`, `messages`); queue a message, whose answer names it (`message_id`, item 3710) (`text` and the choices of `POST /runs`; 409 for a chat with no run yet or the thread of a delegated run; with `"steer": true`, item 2441, what the router leaves in the chat goes into its run at work, `steered_run_id` in the answer); reorder it (`{"ids": […]}`, each once); resume a held one, also in a chat with no run left |
| `PATCH\|DELETE /queue/{id}` (`{"text": …}`), `POST /queue/{id}/steer`            | edit or take out a queued message, its files too when `attachments` names them (item 376; left out, they stay); send it to the run at work now (409 with none); 409 while its run is starting; each answers with the queue, each message's `files` named |
| `POST /queue/{id}/now`                                                            | start a queued message as its chat's next run now (item 2106): the run at work there stops and the message starts in its place, the rest of the queue after it; with none at work it starts at once, a stop's or a crash's hold let go, also in a chat with no run left; 409 for a run a `dotx` command drives or one still starting; answers with the queue |
| `POST /attachments` (`{"name", "media_type", "data_b64"}`)                      | keep a file for a message; `POST /runs` and `steer` name it in `attachments` |
| `POST /attachments/secret` (`{"name", "value"}`)                                | hold a secret for a message (item 4421), named in `attachments` as a file is; the answer has its name and never its value |
| `PUT /attachments/stream?name=…&media_type=…` (the file as the raw body)         | the same for a video, a sound or a large file (item 1933): the body is written to disk in chunks as it arrives, never held whole in memory, up to 200 MiB for a video or a sound and 20 MiB for any other file (422 past it); a body that is cut or refused leaves no file. Answers as `POST /attachments` does |
| `GET /attachments/{id}/image`                                                  | the picture of an image kept for a message (item 376), for its small chip in the box that edits a queued message |
| `GET /attachments/{id}/thumbnail`                                              | a small picture of an image kept for a message (item 3690), for the chat's bubbles; the whole one is read only when it is opened. 404 for an unknown id or a missing file |
| `GET /attachments/{id}/media`                                                  | a video or a sound kept for a message, served in ranges (`Range` → 206) as the type its name says, for the phone's chat to play it (item 1992); 422 for any other kind of file |
| `GET /attachments/{id}/download`                                               | any file kept for a message, whatever its kind, as a download (`application/octet-stream` with its name), for the phone's composer after Edit from here or a Retry that could not send (item 3535); 404 for an unknown id or a missing file, 422 for a kept path outside the folders the previews may read |
| `GET /threads?limit=N`, `DELETE /threads` (`{"ids": […]}`)                      | the chats, the pinned first, then newest activity first, each with the face it wears (`actor_id`), the team it is with (`team`, item 610), its last line (`last_message`, `last_role`) and its loop (`loop_cron`, `loop_next_at`, item 580); delete some with their runs (409 with the ids while one has a run under way) |
| `PATCH /threads/{id}` (`{"title": …, "pinned": …, "seen": …, "hidden": …, "choices": …}`)   | name a chat, pin it, mark it seen or unseen, hide it from the lists or bring it back (item 2465: `hidden_at` in the list, its revision moved; nothing else of it changes), or keep the choices its next follow-up starts with (`mode`, `model`, `effort`, `approvals`, `goal_mode`; `GET /runs/{id}` has them as `choices`); one at least (204; 404 for no chat); a chat's `unread` is in the list |
| `POST /threads/{id}/branch` (`{"run_id": …, "key": …}`)                        | **New chat from here** (item 2864): a chat of its own with the same bot or team and composer choices, seeded with this chat's turns up to and including the finished answer `run_id` (their words, files and the messages the owner sent into them, at no cost, and the history the model reads up to there). No step, page, ask, queued message, draft or reaction is copied, a provider's session starts afresh, and what the copied turns read from content third parties can author marks the new chat as a lane's is marked. The source is only read. 201 with `{"thread_id", "run_id" (the new chat's newest run, which the app opens it by), "title", "source_thread_id", "source_run_id", "runs", "created"}`; the same `key` (as `POST /runs`) for the same answer answers 200 with the chat it made; 404 for no chat or answer, 409 for an answer still being written, 422 for a lane or an unfinished answer. `GET /threads/{id}/view` names where such a chat came from in `branched_from` (`{"thread_id", "title", "run_id"}`), and `GET /threads/{id}/branched-from` answers the same alone (`null` for any other chat; 404 for no chat) |
| `GET /threads/view`, `GET /threads/{id}/view?tail=&before=`, `GET /threads/stream`, `GET /threads/{id}/stream?cursors=` | the chats and one chat at their revisions, and their event streams, for the phone (item 1686; the contract is in [Dot on the phone](phone.md#a-chat-kept-in-sync-views-revisions-and-streams-item-1686)) |
| `GET /threads/{id}/terminals`                                                  | the chat's terminal sessions: command, background or not, start, end and exit status (404 for no chat) |
| `DELETE /threads/{id}/terminals/{session}`                                     | ends a session's program and what it started; the chat is told nothing (404 for no such session) |
| `GET /approvals`, `GET /approvals/{id}`, `POST /approvals/{id}/decision`      | pending approvals; one as stored; answer one (`by`: `"ui"`, the default, or `"cli"` for the terminal of a `dotx run` whose run the daemon drives; `attachments`: files that go with the answer to a question, item 4423) |
| `POST /approvals/{id}/secret` (`{"value": …}` or `{"answers": [{"name", "value"}]}`) | give the secret a card of severity `secret` asks for (item 857), or every field of a card of several at once (item 2040: one write, all or none; a file's field takes a PEM key up to 16384 characters; `{"value"}` on a card of several is a 422 that says to update the app): held for its chat's commands for 24 hours, the card answered with no note; a value refused is a 422 whose `context.reason` says why (`empty`, `too_short` under 4 characters, `too_long`, `not_one_line`, `not_pem`; item 3782), the card stays open, and the run's `ask_secret` names the last refusal if the card ends, or its wait does, without a value; `/decision` refuses to approve such a card (422) and refuses a `ui` note on a card whose `args.sign_in` names a website's login (item 4378: answered here as the card's fields `USERNAME` and `PASSWORD`, or `{"value"}` when the run knew the username; `keep` saves it to the vault), and this route refuses a card that is no secret's or no longer open, a `keep` on a card that offered none (no `keep_max_chars`), and a sign-in card asked before the one whose values are held; a card a run left carries the work on in its chat once saved (item 4040) |
| `GET\|POST /rules`, `PATCH\|DELETE /rules/{id}`                                 | custom policy rules; each of `GET`'s names in `never_decided_by` the earlier rule that fits every action it fits, or null (item 449) |
| `POST /rules/draft` (`{"sentence": …}`)                                         | a rule drafted from your words, not kept (422 with the model's reason when the words make no rule) |
| `GET /rules/usage?days=` (1–90)                                                  | how each enabled rule was used on the steps of the last days, with today's rules: the steps it fits and decides, those in yolo runs or settled before any rule, the earlier rules that decide first; writes nothing (item 473; 422 without days or past 90) |
| `POST /rules/preview` (`{"behavior", "tool_glob", "match_regex", "days": 1–90}`) | what the rule would have done on the steps of the last days, before it is added; writes nothing (item 469; 422 for a pattern that is not one) |
| `GET /memories` (`order`: `changed`, `used`, `most_used` or `least_used`), `GET /memories/search`, `POST /memories`, `GET\|PATCH\|DELETE /memories/{id}` | notes; a page of them says since when each that rests does (`rested`); `DELETE` moves a note to the trash (item 584) |
| `GET\|PUT /memories/embeddings` (`{"embed_enabled": true\|false}`) | `[memory] embed_enabled` as `config.toml` holds it, whether this running daemon embeds notes now (`active`), and whether a restart is needed (`restart_needed`) (item 3398); stored notes and vectors stay untouched, and a paired phone's key reads and switches it |
| `PUT /memories/{id}/pin` (`{"pinned": true}`) | pin a note, so that it never rests (a resting one wakes), or take the pin off (item 584) |
| `GET /memories/trash`, `POST /memories/trash/{id}/restore`, `DELETE /memories/trash/{id}` | the notes you forgot, the newest 200 first (`total` says how many there are), each with when it is deleted for good; bring one back awake; delete one for good (404 for one that is not in the trash) (item 584) |
| `GET /skills/learned`, `DELETE /skills/learned/{name}`, `DELETE /skills/learned/{name}/retired`, `PUT /skills/learned/{name}` (`{"shared": true}`) | the skills Dot learned, active first, each saying whether it rests and why, is pinned, taught or marked, its version and when a run last read it, with `rest_days`; drop one, or a retired one whose name an active one has too (the owner's alone); offer an agent's to every run (item 94) |
| `GET /skills/learned/{name}/versions`, `POST /skills/learned/{name}/restore` (`{"version": 2}`) | the versions of a skill, the oldest first, each with how it was made and what its file says; put one back as a new version of its own (404 for one with no file, 422 for the one the skill has now) (item 585) |
| `PUT /skills/learned/{name}/pin` (`{"pinned": true}`), `POST /skills/learned/{name}/rest`, `POST /skills/learned/{name}/wake` | pin a skill so that it never rests (one that rests wakes) or take the pin off; put one to rest by hand; wake one (item 585) |
| `GET /drafts/{id}`, `POST /drafts/{id}/send\|discard`                          | a draft a run wrote; send it with its words, or discard it (item 314) |
| `GET /drafts?limit=` | the drafts that wait for you, the newest first: none sent or discarded yet, or whose last send failed (`limit` 1-200, 50 by default; item 1825) |
| `GET\|POST /schedules`, `GET\|PATCH /schedules/{id}`, `POST /schedules/{id}/enable\|disable`, `DELETE /schedules/{id}` | schedules (`PATCH` takes the whole schedule; `POST` with `"enabled": false` adds one switched off, its time checked but not the room for one more switched on, which switching it on checks, item 464; a `PATCH` with the `revision` its schedule was read with answers 409 once the schedule was changed since, and one without is made; every change is told on the event stream as `schedules_changed`, item 3662) |
| `GET /away` | what Dot did on its own since `since` (items 466 and 1424), clamped to the last week: counts, newest runs (each with its `source`), the approvals answered for you, the drafts waiting |
| `GET /away/read`, `POST /away/read` | when "While you were away" was last marked read on any device (`{read_at}`, `null` before any), and `{until}` that moves it on: never back, never past now (item 1356) |
| `POST /schedules/{id}/run`, `GET /schedules/{id}/firings?limit=` | a run of the schedule started by hand, 201 (409 while the emergency stop is engaged, while one of its runs is at work, or in a daemon that runs no scheduler); its last runs, at its time and by hand, newest first (item 455) |
| `GET\|PUT /brief` (`{"enabled": true, "time": "08:00", "days": "every"\|"weekdays", "lines": […]}`) | the morning brief (item 570, [Dot comes to you](proactive.md)): its settings and when it fires next and last fired; set it, which makes or changes its schedule (`research`, read-only), shown in `GET /schedules` with `brief: true` (422 for a time that is not `HH:MM`, a line over 300 characters, more than 20 lines, or what the scheduler refuses) |
| `GET\|POST /watchers`, `PATCH\|DELETE /watchers/{id}`, `GET /watchers/options` | the watchers (item 571, [Dot comes to you](proactive.md#watchers)): each with its choices (`kind` `mail`, `calendar` or `github`, `account`, `words`, `minutes`, `action` `tell` or `run`, `goal`) and how its looks go; make one (201; 422 for what its kind lacks, `minutes` outside 1 to 1440 and past 20 watchers), switch one with just `enabled` or change its choices against the opened `revision` (409 for a stale form), delete one; what a watcher can be made of (the accounts signed in, whether GitHub's token is kept, the limits) |
| `GET\|POST\|DELETE /failsafe`, `GET /images/{name}`                             | emergency stop; screenshots of runs, with `?small=true` as a JPEG of at most 320 pixels, for a tile (item 4450) |
| `POST /runs/{id}/wait/end` | end the run's `wait_until` at work, 202: the wait comes back as held, telling the model to treat the condition as met and go on, and the run goes on (409 when the run waits on no condition in the daemon, item 2754) |
| `POST /runs/{id}/takeover/screen`, `POST /runs/{id}/input` (`{"events": [...]}`) | hold the run for its page to be used from the screen, which needs no window; your taps (with their modifiers), scrolls, keys, corrections of typed words (`correct`, item 4175) and Back, Forward and Reload (`go`), places as fractions of the picture (409 when the run is not held, has no page, a step of it is still going, `remote_input` is off, or a correction's field no longer has the keyboard); what is typed after a refused correction is left out until a press in a later batch (item 4210); nothing typed is kept (item 470) |
| `POST /browser/remote-input` (`{"remote_input": true\|false}`)                | whether a held run's page can be used from the screen (item 470), kept in the config file |
| `GET /browser`, `POST /browser/mode` (`{"mode": "own"\|"attach"}`)              | which Chrome Dot browses with and what Chrome allows; switch it (409 while runs are active, 422 when Chrome refuses) |
| `POST /browser/debug-port` (`{"debug_port": 9222}`, 0 for none)                 | the DevTools port of Dot's own Chrome (409 while runs are active, 422 below 1024 or when another program holds the port) |
| `GET /connections`, `POST /connections/{id}`      | the applications of Settings › Connect apps, where each stands (`state`) and its step (`step`); take the step: ask macOS (a minute for your answer), show the Automation pane, open OneDrive, or open the sign-in page in Dot's browser (404 for no such application, 409 for a sign-in in My Chrome or in a browser without a window) |
| `GET\|POST /mcp/servers` (`secrets` by name for a service that takes a key, item 408), `POST /mcp/servers/{name}/connect`, `DELETE /mcp/servers/{name}` | the MCP servers Dot has (`origin`, `state`, `tools`, `error`, `link`, `google_return`, `mark`, `picks_tools`) and the services to add (`kind`, `secrets`, `logo`); add one (`{"service": "notion"}`, or `{"name", "address"}`, with its `origin`), tried first and answered once its sign-in page is known or within 20 s; connect one again (signing in again); remove one added there, or take back one added from another agent of this Mac and stop it now (item 497; 409 for one of a plugin, which goes with its plugin, for one of the config, and for one that comes with Dot, which is switched) |
| `POST /plugin-servers/{name}/approve` (`{"digest", "at", "signature"}`) (item 3735) | approve a plugin's MCP server that waits (`waiting` of `GET /mcp/servers`, which reads the plugins again first) as it was shown, and start it in the background; a paired phone signs `dot-plugin-server:v1:<at>:<digest>` with Face ID, `at` within five minutes and taken once: the same `at` and digest sent again get 403, so a client that retries signs anew (403 without a signature; the memory of what was taken ends with a restart of the daemon; 404 when none of that name waits; 409 when it changed since it was shown or an app you added has its name) |
| `PUT /mcp/servers/{name}/switch` (`{"on": true}`) (item 583) | switch a server that comes with Dot (`origin` `builtin`: `web-research`) on or off: on starts it and offers its tools to the runs that start after, off stops it now; the config file keeps it as `[builtin_mcp]`, written once the server answered when it is switched on and before it stops when it is switched off, so a server that cannot start (an error that says why) or a config file that cannot be changed (422) leaves the switch as it was; 409 for a server that does not come with Dot or is being tried, 404 for no such server. A server that comes with Dot is listed switched off too, and `POST /mcp/servers/{name}/connect` tries one that is on and was left out again (409 for one switched off) |
| `GET /mcp/servers/{name}/offered`, `PUT /mcp/servers/{name}/allow` (`{"tools": [...]}`) (items 426 and 524) | for a server added with `POST /mcp/servers` (409 for one set up elsewhere, 404 for one that is not there): every tool it lists with what it says it does, and its allow list (`allow`, empty when it offers them all); then the tools to offer, at least one of the names it lists (422 otherwise, nothing changed), all of them keeping no list, connected first and kept with the server after, so a server that does not answer leaves the choice unwritten and a restart offers the same ones. A client offers the choice when `picks_tools` is true: the server runs, or it was left out with an allow list |
| `GET /plugin-gallery`, `POST /plugin-gallery/{id}` | the plugins of Settings › Access › Plugins' gallery (item 542) and those installed from the scout's proposals (item 712), each with where it stands (`available`, `installed`, `outdated`, `updated`, `taken`) and whether an update can be reverted, its skills, its repository and pinned commit, and the plugins Dot reads that are not the gallery's (`others`); install one: its pinned commit downloaded from GitHub, its skills checked against the hash the gallery keeps and put in Dot's plugins, offered to the runs that start after (404 for no such plugin, 409 for a name taken, a download that fails or files that are not the ones pinned, which leave nothing behind) |
| `GET /plugin-scout` | the scout's proposals waiting for you, those its review refused, its last look and whether one is under way (items 710-712) |
| `POST /plugin-scout/{id}/install`, `POST /plugin-scout/{id}/skip` (`?kind=update` for an update) | install a proposed plugin, or take a proposed update, exactly at the commit and with the files that were checked, keeping the version an update replaces (409 when the files differ, the name is taken or the installed version moved); skip a proposal for good (404 for none waiting) |
| `POST /plugin-gallery/{id}/revert` | put back the version an update from a proposal replaced; the updated one goes to the Trash (409 when no earlier version is kept) |
| `DELETE /installed-plugins/{name}` | take a plugin out of Dot (item 497): its MCP servers stop, its skills leave the runs that start after (Dot reads its plugins again, item 542), and its folder in Dot's plugins goes to the Trash (409 for one of `[plugins] dirs`; of a plugin whose folder went without Dot, only the servers are stopped) |
| `GET /accounts`, `POST /accounts/{provider}/start`, `DELETE /accounts/{provider}/{address}` | the accounts of Google and Microsoft signed in through their own sign-ins and whether the client you registered with each is saved (item 422); start a sign-in, only from this Mac's own address with the installation's token (the provider's page to open; 422 when the client is not saved); sign an account out |
| `GET /vault/items`, `GET\|PUT\|DELETE /vault/items/{id}`, `POST /vault/items`, `POST /vault/items/{id}/reveal`, `POST /vault/shown`, `POST /vault/items/import` | Dot's own vault of logins, cards and contacts (item 621, Settings › Access › Passwords, [above](#settings--vault)): the list and one item with no secret in either; make, change and delete an item (its secrets in the Keychain, its record in the database; a delete takes both); the eye, one secret part, once, only from this Mac's own address and with the installation's token, never a phone's key (403 otherwise, item 678); the client's note that it shows a value, held to the same (item 3772); an import of a CSV export, in memory (422 with why for a file that is no list of logins, a card whose number or expiry is not good, a site that is no web address) |
| `GET /vault`, `POST /vault/connect`, `POST /vault/token` (`{"token": "ops_…"}`), `DELETE /vault` | the owner's 1Password (item 493): whether `op` is installed, whether 1Password's app is (`app`, item 791), and whether Dot holds a service account's token, and the vaults it reads with how many logins each; Connect, which makes the vault "Shared with Dot" and a service account that only reads it through the owner's `op` and the 1Password app, which asks first; a token of the owner's, kept once it reads a vault (422 for one that is no `ops_` token); both only from this Mac's own address with the installation's token; Disconnect, which forgets the token. No token and no value is ever answered |
| `GET /oauth/callback` (public, outside `/api`)                                  | where a service's sign-in page sends the browser back; hands the code to the sign-in that waits with its `state`, an account's of Google or Microsoft first, else an MCP server's, and answers a page of Dot's own look that names the account or service and says how it came out (item 437; 400 for a state nobody waits for, for an account's that failed, and for one that waited more than 10 minutes; what the address carries is shown only for a state that waits) |
| `GET /assistant/first-steps` | the first steps of a fresh Dot (item 811): `fresh`, and each step's `id` and `done` |
| `GET /assistant`, `PUT /assistant` (`{"name": "Miro", "owner": "Ada"}`, each optional) | the name the owner calls Dot by and the owner's name (the first name of their account on this Mac until they give one); a change, live and in the config file (422 for a blank name, a control character or a name too long) |
| `GET /phone`, `POST /phone/pairing` (the latter the token only)                 | the addresses a phone reaches Dot at (`[server] reach`), what Tailscale says of the Mac and whether the daemon keeps it awake (item 271); a new pairing code (item 267) |
| `POST /phone/tailnet`, `POST /phone/awake` (`{"on": true}`)                     | Tailscale set up for this daemon and its name written into `[server] reach` (422 with why when Tailscale is missing or not signed in); the Mac kept awake while it charges, or not (`[server] keep_awake`) (item 271) |
| `POST /phone/tailscale`, `GET /phone/pair-qr`                                   | Tailscale's page in the Mac App Store while it is missing, else its app to sign in (item 421); a QR code (PNG) of `dotnext://pair` with Dot's address and the pairing code that is good now (422 with none; a phone's key is refused) |
| `POST /phone/pair` (public; `{"code": "7KQ2-M9XD"}`)                            | a key of the phone's own for a good pairing code, once (403 with one uniform refusal when it is wrong, used or out of date; 429 when wrong tries backed off the source or the daemon; 422 when twenty phones are paired; item 670, 3679) |
| `GET /phone/phones`, `DELETE /phone/phones/{id}` (the token only, never a phone's key) | the phones that hold a key of their own, with their names and when they were paired and last used, never the key; a phone removed, its key refused from then on and its open streams ended, its payment keys and push registrations deleted (404 when nothing of it is left; 500 naming the steps that failed, and asking again runs every step) (items 670 and 3658) |
| `DELETE /phone/self` (a paired phone's key only)                                | the phone whose key asks is removed, as above, but its key last and only when every other step passed, so that it can ask again after a 500: Dot Next undoes a pairing it could not keep or check (item 3658) |
| `GET /channels`, `POST /channels/imessage/switch` (`{"on": true}`; the switch, the code, the confirmation and the removal take the token only, never a phone's key: item 670) | the channels of Settings › Channels (item 572, [Channels](channels.md)): iMessage's switch, paired numbers and addresses, a code that waits, what macOS granted (`database`, `automation`), what keeps it from working (`problem`, `needs`) and what the channel sees of Messages' database (`seen`, item 595: when it looked, the cursor, the newest row, the sizes and times of `chat.db` and `chat.db-wal`, the last command and error, a `warning` when the log changed for two minutes and nothing Dot reads did, and `cursor_reset`, item 611, when the cursor had to come down to the newest row of a database rebuilt or restored: `{"from_row", "to_row", "at"}`); the switch, at once and in `[channels] imessage` (422 when the config file cannot be changed, and the switch stays as it was); `POST /channels/progress` (`{"on": true}`) turns on or off the messages of progress of a run started from a channel (item 618; `progress` in `GET /channels`), at once and in `[channels] progress` (`"steps"` or `"off"`; 422 when the config file cannot be changed) |
| `POST /channels/imessage/code` (`{"handle": "+358401234567"}`), `POST /channels/imessage/confirm` (`{"code": "482 913"}`), `POST /channels/imessage/remove` (`{"handle": …}`), `POST /channels/imessage/check`, `POST /channels/imessage/poll` | send a pairing code to a number (with its country code) or an address through Messages; pair it when the code is typed back (422 for a wrong one, with the tries left, and for one out of date or used up); forget a paired one; show macOS's question whether Dot may control Messages, a minute for the answer; look at Messages' database now (Check now, item 595): a poll like the loop's, never reading a row twice with it, when the channel is on and a number paired, else a look that reads no message |
| `GET /desktop/permissions`, `POST /desktop/permissions`, `POST /desktop/permissions/open` (`{"pane": "screen_recording"}`), `POST /system/restart`, `GET /system/restart/when-idle`, `POST /system/restart/when-idle` | the desktop permissions as macOS reports them, make macOS ask for the missing ones, show a pane, start the service's daemon again (item 409), read back whether a restart waits for Dot to be idle, and ask for one (item 3367) |

`POST /runs`, `POST /runs/{id}/steer` and `POST /threads/{id}/queue` take a `key` of the caller's own (16 to 64 letters,
digits and dashes), which the clients send with each new message. The same message sent again with its key is not done
twice: it is answered with the run its first sending started or steered, or with the chat's queue; 409 while its first
sending is under way, for two minutes at most. A key is kept for a day.
A keyed run or queued message and its receipt commit together, wherever the chat's router sends the message; a steer and
a stop sent as words keep theirs first, and a steer that finds the run ended gives it back (item 3642). If saving the
chat's Auto choice or recording a retry then fails, the error names the accepted run, not the message text. Sending the
same key returns that run and does not repeat those writes. If admission itself fails, the key can be used again.

Errors come as `{"message": …, "context": {…}}`, those of the web framework itself (a path that does not exist, a method
a path does not take) included; an error Dot did not expect is a 500 whose context names its kind and its words, and the
log keeps its traceback once (item 558: the answer is made inside the guard, so it carries the security headers and
`Cache-Control: no-store` of the API's answers, and is not raised again for uvicorn to log a second time). Invalid
input is a 422 with the validation errors in the context, and so is what failed outside Dot or in a file you gave it
(item 879): an app's MCP server that ended or must be signed in to again, a skill or a plugin that is not one
(`McpError`, `SkillError`, `PluginError`; these were 500s logged as Dot's own fault).

### Programs kept up to date

Dot keeps the programs it runs up to date itself (item 2488, `[updates]`), as Claude Code itself would but with its
updater switched off in Dot's runs:

| Program | Updated to | How |
| --- | --- | --- |
| Claude Code (`claude`) | npm's `stable` tag: Claude Code's own channel, a week behind `latest`; never a version Dot knows not to work with | npm under the prefix it was installed in (Homebrew's `/opt/homebrew`, or any other), or Claude Code's own installer (`claude install <version>`) |
| OpenCode (`[providers.opencode] command`) | npm's `latest` of `@opencode/cli`, while it is below 3.0.0: another major version may change the API Dot speaks, so a 3.x is said to be held back and is never installed | npm under the prefix it was installed in |
| Firecrawl Local (`firecrawl-local`) | crates.io's newest stable version | `cargo install --locked --force --jobs 2` into the folder it was installed in |

Each runs as you, never with sudo. npm and cargo run in an empty folder made for the install and removed after it, with
their settings and their cache there: `~/.npmrc`, npm's `etc/npmrc`, `~/.cargo/config.toml` and the caches in your home
folder, which a task can write and which can name a program to start, are not read (item 3898). So a mirror or a
private registry named there is not used either: a release comes from the registry its version was read from, through
the proxy your login shell names. cargo also reads the settings of every folder above its own; when one is there, it
is not started and the update fails with that file named. Where `cargo` is rustup's, rustup still picks the toolchain by
its own settings in `~/.rustup`. A folder that could not be removed is named in the log.
Every npm install and rollback uses `--ignore-scripts`. Dot checks the new
release's registry manifest as an advisory check and holds the update if it declares an unrecognised install lifecycle script. After installation,
Dot can run only the package's explicitly allowed postinstall. Claude Code and OpenCode both use it to put the
native program in place. Claude Code also declares a known release guard, `prepare`, which Dot skips (item 2954).
A program installed another way (Homebrew's formula or cask, a copy by hand) is
said to be left alone, with why. Once a day at `[updates] time` (04:30 by default, in `[scheduler] timezone`; a night
the Mac slept through, or Dot was off for, is caught up once when Dot starts again, item 3286, and older nights
that collapse into that check are logged as missed) the daemon reads each program's version (`<program> --version`) and the
newest published one (npm's registry, crates.io; three tries each, with backoff), and writes what it found to
`updates/state.json` in Dot's home. A newer version is installed only while Dot is idle: no task is active, the plugin scout is not
running and the emergency stop is not engaged. All of Dot waits, not only the tasks on that program's models, as Dot's own work (the checks, the review) runs on the default model, which may be one of them. Until the next
day's check the daemon looks again at every tick of the scheduler. Before an install the program is read again from
the Mac (where its command finds it, how it was installed, its version), and one that changed since the check installs
nothing until the next check, nor does a version in the state file that is no release. One program is installed at a
time; a task that starts during an install (a schedule's) may find the program half replaced for those seconds. After
an install `--version` must say the new version, and Claude Code must also list the plan's models and give a run nothing
but Dot's tools (item 3894), as the first line it writes says with its model's address closed: a version that brings a
plugin Dot does not know would end every run on the plan. No model is called.
When the install or that check fails the previous version is put back (npm downloads and installs it again,
Claude Code's installer keeps its versions, and the `firecrawl-local` program is copied to `updates/kept/` before
`cargo install` and copied back). A version whose install or check failed, for any reason (`npm` or `cargo` missing
from the login shell's `PATH` included), is not tried again until a newer one is out; deleting `updates/state.json`
lets the next check try it. A state file that cannot be read stops the checks until it is deleted: `dotx doctor` says
so, and the daemon logs it once (`updates_state_unreadable`). You are told in one line, as Dot tells you anything,
what was updated, and when an update failed, the command and the end of its output, or the error Dot's own step
stopped on (the copy to `updates/kept/` on a full disk, say); each step is in `dotx.log` (`update_checked`,
`update_started`, `update_done`, `update_failed`, `update_crashed`, `update_waits_for_idle`). A restart of the daemon
by hand during an install cuts it; `dotx service restart --when-idle` waits for it. While the emergency stop is engaged
no check and no install starts; one under way ends its install, its check and its going back.

The packages Dot pins it does not update: the `npx` and `uvx` packages of its catalogue (Firecrawl Local's
`firecrawl-mcp` among them), pinned so a new release reaches your Mac only once someone read it (item 695), and the
web-research server, which comes with Dot's own lock and so with a Dot update. Their newest releases are read with the
day's check and shown beside the pins. Chrome updates itself, and Playwright comes with a Dot
release.

`[updates] auto = false` checks and reports only; `skip = ["opencode"]` leaves a program alone (`"claude_code"`,
`"opencode"`, `"firecrawl_local"`); `time = "off"` stops the checks too. `dotx doctor` shows a row for each program and
one for the pinned packages from the last check (it asks no registry); `dotx updates` checks now, with your terminal's
`PATH`, and prints the same rows, installing nothing and writing nothing.

## The app icon

The app icon (item 2970) is a picture, a cream hexagon face on graphite, whose 1024 px master is the iPhone app's
(`ios/Next/Resources/Assets.xcassets/AppIcon.appiconset`), beside two others, the mascot on cream
(`AppIcon-Mascot.appiconset`) and the plush face on brown (`AppIcon-Plush.appiconset`). Settings › Appearance › App icon in Dot
Next chooses the one on the Home Screen. `uv run python scripts/render_icons.py` scales the masters with `sips` to the
tab icon of a sign-in's page, to the pictures the iPhone's Settings shows and to the faces of Dot's notifications, and
cuts each to a palette so it stays small.
