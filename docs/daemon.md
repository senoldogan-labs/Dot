# The daemon, the web UI and the desktop shell

## The daemon, the web UI and the service

```bash
dotx daemon     # serve the API and the web UI, run the agent and fire the schedules, in this terminal
dotx open       # open the web UI of the running daemon in your default browser, signed in
dotx url        # print its address with the sign-in token
```

The installed service starts with `MallocSpaceEfficient=1` (item 2989). A foreground `dotx daemon` or older service
without that setting still starts itself again once, with the same process ID and arguments (item 730). With the
setting, macOS's malloc gives the memory the daemon freed back to the system instead of keeping
it for later, which Activity Monitor counted as the daemon's memory (a run's step builds and drops megabytes: the
conversation sent to the model, its JSON, the tool output). The processes it starts inherit it. The libraries only
some tools need are loaded by their first use, not by the daemon's start (item 729): the Word, Excel and PowerPoint
readers with numpy, macOS's Vision (the text of a screenshot) and the push notifications' sender with aiohttp, about
40 MB. Measured on an M4 with the owner's database: 184 MB after start before, 132 MB after.

At startup, Dot reads independent settings in parallel, and prepares memory and other local data while it discovers
the configured tools (item 2989). The daemon waits for its startup checks and tool list before it serves. If a
configured server cannot start, that server is left out with the reason, as before.

The web UI is laid out like a chat app: the chats in a sidebar on the left, one page on the right, and the settings on a
page of their own.

The sidebar opens with your **Bots**, as the phone's home lists them (item 2256): one list for bots and group chats
(item 2721), Dot first, then the pinned ones, then those that need you, work or have an unread chat, then the rest by
latest activity. A group chat shows two of a team's bots' faces and its name, to its page; a bot has its face and its name, the time of
its newest chat and the unread dot, to its conversation. A row shows nothing else (the owner's ask of 2026-12-08): where a bot or a group chat stands (Needs you
or Working…, item 2277) is its face's, and its name for a screen reader says it, with the unread. The section folds. Under them it lists your chats (the conversation threads) as one list, newest activity first, the pinned ones
above it, and a chat opens at its latest run, with its own row alone marked as the page's: its bot's or its group's row is
not marked with it (item 2879), while a group chat's own page marks that group's row. Every row of the list, a chat's, a
bot's and a group chat's, is a settled card of one height (items 2878 and 2905): 12 px of room above and below its words
and 14 px at the sides, a rounded corner, and the open row a soft fill of the look's own (`--surface-3`) with no border,
so the cards look equal wide and at a phone's width. A chat is a row of two lines (items 1327, 2872 and 2905): its agent's **face** (item 2256, where two letters stood until then: 24 px in every row,
`--side-icon`, still, living while its run works; a group chat's two of its bots' faces) and name in the small muted ink, with the time (item 121,
"now", "5m", "2h", read again each minute) and the dot of an unread chat at the right, and the chat's title under them, 16 px
(18 px on a touch phone, whose `--text-lg` is larger) in the regular weight, on one line cut by an ellipsis. A chat whose title is its agent's name, or that has none, shows the
name once, on the title line, beside the same face. That is all a row shows (the owner's asks of 2026-12-08): no last words,
no mark of a loop, a team or the helpers, and no word of where the run stands; the row's name for a screen reader still says
them, how often a loop asks again and when next ("Loops every 30 minutes, next 15:30", item 580, 590 and 592), what it delegated
(item 507), the state of the run and what waits. A chat is the team's when it leads it, else the agent's of its latest run, else Dot's.
Each chat stands once (item 202), in the iPhone app's sections (item 1920): **Pinned** first, then **Needs you** (what
waits for you), **Working** (what works), then the days, all in the list that scrolls. While its latest run works or waits
for you, a chat leaves its day for Needs you or Working, and goes back once the run ends; a pinned chat stays under Pinned,
saying there what it does. Working's label counts what works and folds it; Needs you has no fold and no count: a step that
needs your answer is not folded out of sight. Working's fold is kept in that browser under a key of its own, so that one
kept from before item 836 is not read as it. A chat at work wears its agent's face living (and says it works in its name for a screen reader); a chat whose run waits on
its helpers, or that rests while something works for it (a helper let go, a command in the background, its loop), says so in
that name too (item 2010; read from `GET /api/threads/view` beside the list, so a phone with no link shows what the list
alone tells). Nothing hangs under the
row: a click on it opens the chat, whose conversation and Lineage hold those runs. A run another run delegated stands under the
chat its work came from, never as a row of its own, also once the run that delegated it has ended (item 1074: a work
order's try outlives the lead's turn that gave it): that chat stands at work while it works, and the home's Today strip
lists no such run either. A chat that waits for you (item 836) stands under Needs you as its own row with its menu: its
name for a screen reader names each thing that waits (without the policy's reason for asking, item 1979) and how it waits. A chat
that waits while its run goes on (a step kept for you, item 482) stands once, with what waits. What waits that is no
listed chat's (a run whose chat is not listed) is a row of the same shape: its agent's face and
name and what waits. A search keeps what waits in sight, and its Enter and the arrows walk the rows in the
list's order as the search finds them. There is no Select button over the list (item 2885): choosing chats starts from a
row's menu. The
chats are one list under no day's heading, the latest activity first (item 2763; until then Today, Yesterday, Previous 7
days and a folded **Settled** for the chats resting past a week).
**The chats a channel's messages made** (item 619, [Channels](channels.md): today the **iMessage** chat, a thread whose
`source` is the channel's id) leave the list for a section of their own at the foot of the list, under the chats, with
its name and how many chats it holds: **iMessage 1**, with no mark (items 828 and
855). Its label folds it, and the fold is kept between visits. The chats of Dot's own initiative (a chat for each thing of its own list and one for
each look for work, [Proactive](proactive.md#on-its-own)) and of the schedules stood above it as **Dot's work** (items 822
and 855) until item 2763: they are in no list now, so that the list holds your own chats; one that waits for you or
works stands in **Needs you** or **Working** like any chat, one you pinned stays under Pinned, and a search and a link
reach the rest. An **Agents' work** section stood under it (item 1082) until item 2718 gave every piece of work sent
to a bot a chat of its own, in no list; it is gone. The chats of the pre-push review (`dotx run --review`, a thread whose `source`
is `review`), of the helpers (`delegate`) and of the work sent to a bot (`team`, item 2718) are in no list (item 2464): the daemon leaves them out of `GET
/api/threads` and `GET /api/threads/view` before their limit, but a helper's or a bot's work while it waits for your answer, whose ask
then stands under Needs you, counted as any; a link to them, the chat search and `search_chats` still reach them.
Nothing of a code review reaches you (item 2761): what it asks, an approval or a question (`ask_user`, `ask_secret`, a
`finish`'s questions), is denied at once by `review` with "a code review asks nobody", so it never waits, is never left
and is never kept; its runs are in no Needs you, no activity, no unread count, no push or Live Activity, no web or Mac
notification, no morning brief and not on Dot's card of the Agents page. Its findings go to a GitHub issue instead
([Command line](command-line.md)). The chats themselves have no heading and no fold (item 855: a **Chats** label named the list and
folded it; item 2763: nor do days); the labels of the groups above them (Pinned, Needs you, Working) are small and quiet,
and there is no button of Select at the right of the first of them (item 2885).
Folded over a chat you have not read, the label shows the accent's dot after its count. Its chat is a row like any
chat's, with its menu; Select and the arrow keys reach it, and a search shows what it finds in it, folded or not. A
chat of it at work stands with what works like every chat (item 202) and comes back once the run ends, and one you
pinned stays under Pinned.
Above the list: a search over the titles (⌘K or `/`) with three small buttons at its right (item 1328, after the reference
app's): the **agents' menu**, the **+** that makes a new agent (item 1259, where item 834's new chat stood until item 1245: a
dialog of its face (shape and colour), its name, what it should do and its instructions, which the main model
writes (item 2150, [Bots](agents-and-campaigns.md#bots)), then its page, whose box starts its conversation; its
actions start at the defaults and are set with Edit) and a **message to Dot** (the home with the cursor in its box). Dot is
one conversation, as each agent is. The agents' menu lists Dot and your agents, each its face, its name and how many chats it
has, to its conversation (items 1245 and 2609 for Dot: its main chat, which the daemon keeps as Dot's one chat (item
2608), else the home; item 1233 for an agent:
its main chat, where a message to it goes on; its page while it has none), and under them
**All agents** (the page of every agent and team) and **New agent**. Until item
1328 Dot and the agents stood as faces under the search, and Schedules as an icon in the head (item 855); there is
no **Routines** icon now: its page is **Scheduled tasks** (item 1337), a row of Settings under Bots (`#/settings/schedules`; a
Mac's nav and a phone's sheet), and the links to it in the Agents page, the teach toast and the notifications lead there. An agent made, changed or
deleted on a page shows in the menu at once, and one a run made once that run ends. In the foot stand three small icon buttons
(item 1328): **Settings** (item 999; named with your name for a screen reader), **Connect apps** ([Connect
apps](extending.md#connect-apps), items 492 and 545, which opens [Settings ›
Connect apps](extending.md#settings--connectors)), and **Watch the Mac** (item 1264). While the sidebar is closed the top bar holds the
sidebar's opener alone, the size of the sidebar's own buttons and of the side panel's switch and close (in Dot.app the
sidebar's head, its opener and the settings' Hide sidebar are 32 px, so that they fit beside
the traffic lights: item 1273). The top bar
shows only what needs you: the bell of the approvals waiting — a click opens the chat of the one that has waited
longest, its card and its buttons there, and the home when nothing waits (item 444) — and the connection to the daemon
while it is being made or lost; what waits and what works stand at the top of the list, under Pinned. A page's name in the top bar has an (i) beside it
that shows, under the bar, the line that says what the page is for (item 848: Handoffs and the pages of the
settings open on what they hold, the line under their breadcrumb since item 1336), and so do the parts of the Agents page
and the plugins' proposals; a row of the Memory and Vault pages shows one action and keeps the rest in its **…**; a
schedule's row shows its switch, **Run now** and **Edit**, and keeps **Delete** there (item 1337). Every icon draws about the same area at its size, with the same stroke (item 849): a "+", a speaker or
a microphone no smaller than a copy beside it, each shape seen through a frame of its own (`icons.js`). The sections
at the foot (a channel's) fold on a click of their label, and the folds are kept between visits. The
sidebar's head holds the button that folds it away, at its left, and the title. **Select**, in a chat row's menu, turns the list
into checkboxes (the row whose menu it was ticked, a box on every other; the bar over the list says how many are ticked and has Select all, Delete and Cancel, and Escape leaves it as Cancel does; item 2885), each row keeping its face and the mark of
its loop (item 635): tick chats (or Select all) and **Delete** asks once, then removes them with every run, step, event
and approval of theirs; they leave the list at the yes, while the daemon deletes them, and come back with why if the
delete fails (item 1248). A chat with a run under way is refused, the run of a `dotx` command too: wait for the run to
end, or cancel it (a `dotx` command's with Ctrl-C). Escape leaves the selection. Under 860 px the sidebar becomes a
drawer. On a touch screen of a phone's width it has no X (item 888): a chat you choose closes it, and so does a swipe
to the left; a narrow window of the Mac keeps its button. On a phone the list is the home (item 991, the owner's
ask of 2026-11-05 for a plain one), and the drawer is the same sidebar as a Mac's, a finger's room larger (item 1328; the
agents' rows of item 1265, the initials at the head and the foot's tiles are gone): the search with its three buttons,
the chats, the dock and the foot's four buttons, Settings among them ([Phone](phone.md)). The list stays where you scrolled it while it is painted again (a chat deleted, pinned, renamed or marked, chats
deleted under Select, a run that starts or ends, a follow-up in the open chat): it brings the open chat into view only
when the page comes to another chat (item 204).

A chat's menu opens from the **…** button at the right of its row (shown where the pointer
rests or the focus is, over the time, and always on a touch screen), from a right-click on the row, or from the
context-menu key (Shift+F10); the arrow keys walk it and Escape closes it. **Pin** keeps the chat under **Pinned**,
above the list, the last pinned first, however old it grows; **Unpin** puts it back in the list by its activity. **Rename** makes its
name a field in the row: Enter or leaving the field keeps a new name, Escape leaves the old one. **Copy link** puts the
chat's address (its latest run) on the clipboard, for this browser or another one signed in to this Dot. **Select**
starts choosing chats with this one ticked, **Hide** takes it out of the list (item 2465), and **Delete** asks first,
as Select's does. A hidden chat stands under **Hidden** at the foot of the list, folded with its count, where its menu
says **Unhide**; on a phone's width a finger's swipe to the left on a row hides it, or under Hidden brings it back, and
the toast that says so has Undo. Hiding is a flag (`hidden_at`) and nothing else: nothing of the chat goes, its asks,
notifications and counts go on, and a hidden chat whose run waits for you stands under Needs you like any. A bot's row
at the head has Hide and Unhide in its menu too, and the same swipe (`POST /api/agents/{id}/hide|unhide`): a hidden bot
stands under its own **Hidden** fold under the others, its schedules, watchers and runs go on (the toast says so), and
while one of its chats waits for you it stays in sight; Dot is never hidden. A group chat's row has the same Hide,
Unhide and swipe (`POST /api/teams/{id}/hide|unhide`, item 2880): the flag is stored on the team (`hidden_at` in
`GET /api/teams`), as a bot's is on the bot, so a hidden group stays under Hidden after a reload and on the phone. The
daemon keeps the pin, the name and the
hidden marks, so every browser and the phone show them.

A chat whose latest run ended after you last saw it is **unread**: a dot in the accent colour at the right of its row,
under its time, and "unread" for a screen reader. Opening the chat marks it seen, and so does
having it open while the page is in view (shown, in a window that has the focus), so a run that ends in front of you
leaves no dot. **Mark unread** in a read chat's menu (once its run is over) brings the dot back until the chat is
opened again or the page comes back into view, and **Mark read** clears it. The daemon keeps when each chat was last
seen, so the phone and the desktop agree; the chats there when Dot learnt this are taken as seen, and a run that ends
while nobody watches, a scheduled one too, leaves its chat unread.

Over the home's **Today** strip, when a new chat shows the day (below), **While you were away** (item 466, `GET
/api/away?since=`) says what Dot did on its own since you last marked it read, on any of your devices (item 1424: until
then it told of your schedules alone): how many tasks ended done, failed or stopped and how many work; their newest
runs, two then **Show N more**, each with the name of its schedule or its chat, how it ended, when, and the first line of its answer with its secrets masked; the approvals the
main model answered for you and those `yolo` let through without asking in those runs and their helpers, by who and
how many were denied, with the runs that had the most, two then **Show N more** too; and the drafts they wrote that wait
for you. The tasks are those of every source Dot starts by itself and nobody watches (a schedule, a watcher's run,
the work Dot does on its own initiative, a reply to a mail), an agent's work (`team`, which a run sent, unless a run of
yours is above it: you wait for that run, and for the work in it) and a command that ended in the background
(`background`), whatever chat they ran in, and what ran in an agent's own chat under any other source that is
not yours: a task you start from a page, a phone or `dotx run` (`ui`, `cli`), a review or an eval of yours, an agent's
welcome and a run resumed after one you started are ones you wait for, and never listed. Dot keeps no record of who was
looking while a run worked, so the simplest rule is the one that lists none of those (the chat's unread dot says such a
run ended). It carries no summary and no
arguments of an approval. **Mark as read** moves the moment on, and Dot keeps it (item 1356, `GET` and `POST /api/away/read`), so the Mac and the
phone agree on what is news: marking it on one clears it on the other when it next reads. The first visit from any
device marks it and shows nothing (a browser that kept its own moment before hands it over once), so the card never pours
out the past, the mark never moves back nor past now, and the server reads a week back at most.
A run started with **Run now** is one of them.

Above the chats stand, while they have rows, what waits for you (the approvals and questions runs wait for, those
left or kept for you, and a run whose browser you took over) and what works (the runs going on, and a run delegated
by another; a schedule about to fire is no work yet, and stands under the home's **Due
today**, item 608), each a chat's row under a label, **Needs you** and **Working N** (items 836 and 2102); a row opens the run. A run at work that is no chat's latest run is drawn as a
chat is (item 705): its agent's face, living, and name over what it is. They are `GET
/api/activity`, which carries the runs that ended today too, for the home's **Today** strip; the Activity page that
showed it all is gone (item 364), and its address leads to the home. A run that ended shows how long
it took and what it cost in tokens. The rows of what waits and what works, and the strip, follow the lifecycle
stream, so a run moves between them the moment it starts, waits, is taken over or
ends. The stream replays nothing after a break of the connection (the network dropped, the daemon restarted), so once it
is back every page that follows it, the run's page and its queue among them, reads again what it shows; so does every
page when the stream fell so far behind that events were lost (`resync`). A page that cannot read again keeps what it
showed and says so. A stream from which nothing came for 35 seconds, not even the keepalive the daemon writes every 15 (45 seconds before item
1522), has stopped without closing (a network that changed, a Mac that slept), and a connection that answered nothing in
8 seconds is no better: the page cuts it and makes it again (item 200), after 0.5, 1, 2, 4, 8 and then every 15 seconds,
at once when it is back in view or on the network, and from the last event it read (`after` and `Last-Event-ID`).
A run's stream goes on after the event id the client sends as `after` or as the standard `Last-Event-ID` header, the later of the two (item 1352; the iPhone app sends both).
`GET /api/runs` takes `before`, a time in epoch seconds, beside `limit` and `thread_id`: only the runs that began before it, newest first (item 1360). With `before_cursor`, the opaque token the daemon gave the oldest run a client holds (that run's `cursor`, sent back as it was given, never built by the client), the page ends before that run in the list's own order (when it began, then the order it was made in), so runs that began at the same instant as it are read too and none is read twice (item 3636); `before` is then not read, and `before` alone keeps the older reading. A token that is not one the daemon could have given, or one that names no run of the chat or a run that began at another time than it says, is refused with 422, never read as the newest page; a request without either is the newest page, as before. The iPhone app and the web read a long chat back a page at a time with both.
The page keeps what it reads of the chats and the lists the shell draws in IndexedDB (`dot-cache`, item 1520) and draws a
chat it read before from that copy at once, the daemon being asked only for what changed since (the stream goes on after
the last event of the copy): see [On a bad link: the web app](phone.md). The daemon is not changed by it, nor by the
outbox that keeps what the page did with no link (item 1523): it sends a message with the key the daemon already
dedupes by (`send_once`, a day), as the iPhone app does.
On a phone, a page back in view after two seconds or more away makes its streams again at once, from the last event it
saw (a Mac keeps the 20 seconds of silence, as a tab switched from keeps its network): a phone put away for a moment can come back to a connection that stays open and passes nothing (a VPN that woke anew), and a
question to you showed only once the 45 seconds had passed (item 1152).
Every stream opens with a comment line at once, as Safari, the iPhone and Dot.app hand the page a stream only once its
body begins: a quiet one read as not connected until its first keepalive (item 709). What a run's stream replays of
what is stored goes in one write, as WebKit took the first frames of a burst of writes and then nothing until the next
keepalive: a chat at work opened without its steps (item 716). For the same reason a stream writes a keepalive a
quarter of a second after its own last write (item 859; another run's events, which it hears too, do not put it off): a run that asks writes its policy line and its card a moment
apart and then waits, and WebKit handed the page the line and held the card until the keepalive 15 s on. A run's
stream that fell so far behind that the daemon dropped its events reads the store again for them, each run from the newest
event it sent of that run (a few ids earlier, for events stored at once; not one id for all the runs, as a run a `dotx`
command drives reaches the bus late), not from the id the page asked from, so that a long run's whole history is not read
and passed over at each drop; a run that joined meanwhile, or has sent nothing yet, is read from the start (item 1313).
The words being written are not stored: a run whose words were lost has them dropped by a `delta` of `kind` `reset`, so
that the page does not write on past the hole (item 3640).
The daemon finds runs driven by other processes in an index of occupied runs, in creation order, so the history of
finished runs does not slow down its polling (item 2511).
A run's stream hears the events of its own runs (the run and the helpers it queued, which join as their queuing is
published) and no other run's, and writes what came together in one piece (item 2197): with six runs streaming,
each stream had woken for every run's words, its queue overflowed and each loss read the store again. What a model
streams reaches the screens at most ten times a second (item 2198): its first words at once, then what came within
a tenth of a second masked and told as one delta, in order, a step's words before what its calls do. The deltas are never
stored, so a crash loses nothing stored by it: the step's stored message is the whole reply, and what a step streamed
before a crash is lost with the step, as before. The Activity view reads the channel of its rows' newest tool results in
one query that reads that field alone (item 2199), not a whole result for each of up to 60 rows.
Between tries the page waits half a second, then longer, up to 8 seconds, and from half a second again once a stream is
made; a page that comes back into view, or a browser back on the network, tries at once. The rules page reads its rules
again when one is added, switched or deleted on another page. A page loaded before Dot was updated says so in a banner,
with **Load again**: the daemon's status tells what the pages it serves are (`pages`, a digest of their files), and the
page compares it with the build the daemon wrote in the page as it served it (its `dot-pages` meta, item 328). The
banner floats under the bar, so nothing on the page moves, and a page left out of date loads again by itself once it is
out of sight. The daemon serves the pages as it read them when it started, hidden files
left out (item 309): files changed on disk while it runs (a merge, a batch of work ported in) wait for its next start,
so that a page never asks the daemon's API for a field or a route only a newer daemon has. A run delegated by another
run stands in the sidebar in the name, for a screen reader, of the row of the run that delegated it, which says how many
there are (item 507; a count in the row's last line until item 2872, before it small faces, three at most). In the chat, the delegated run has no line of the conversation while it
asks you nothing (item 2677): the helpers' part of the bar over the composer counts it and opens the Lineage, which
leads to the run's own page.

The home, **Chat** in the tab's title (it read New chat before item 1279), goes on in Dot's main chat (item 2609, the
owner's "one chat per bot"): the chat the daemon keeps as Dot's one chat (item 2608), not the chat of the latest
activity, which item 1350 found could be any old chat left over while the box looked new. Under the box **Open your
chat with Dot** says where the message goes and leads there, and **Start fresh** beside it leaves that chat for an
empty one (it stays in the sidebar, the search and its link); a message with no main chat (the first, or after Start
fresh) starts a chat, Dot's new main chat. The run takes the model picked in the box, which its record keeps. A chat's
row menu in the sidebar has **Start fresh** too when the chat is a bot's main chat (`main_of`); pressed on the open
chat, the bot's empty chat opens in its place (the home for Dot, the bot's page for an agent). Each of them wears the
phone's mark and sits where the phone's entry does (item 2667): the new chat's mark (`plus.bubble` on Dot Next), and the
last of a menu's actions, just above its Delete's group. With an agent picked the message goes on in
that agent's one chat (item 1233), to the run at work there while there is one, as a steer (item 2772; a run a `dotx` command
drives takes none, and the message waits in its chat's queue), and that chat opens. Keep going and a `/loop` start a chat of their own too. A message sent to a run
that works keeps the model that run works on, and says so when the box named another: a steer cannot change it.

A message whose model cannot answer at all (its provider has no key, the program it runs on is not installed, or the
service retired the model) is refused before anything starts, from the home, a chat's box, the queue and a phone's: the
words name the model and why, the words stay in the box, and a button sends the message on the default model, when that
can answer. No chat, run or queued message is made by a refusal (`ModelUnavailableError`, HTTP 422, with `model`,
`problem` and `fallback`); a model its provider merely does not list is not refused. The Share sheet's message starts as
before, on the default model, and gets the same refusal when that cannot answer.

The home is a new chat. Before its first message, **What I can do for you** offers four to six drafts above the
composer (item 3003). The bot's tools and signed-in accounts determine the examples. Picking one fills the box without
sending. No model is called for these suggestions. The suggestions and composer stand in the middle under the top bar;
there is no face, greeting or first-steps card. The
box is as wide as the page's lane (768 px) and rests as a normal input does (item 2857; item 2733 had made it 152 px
high): one line of words and the row of controls under it, about 100 px, growing as the text wraps, the words over the
controls whatever it holds, on the page's own surface with no border. What else shows is only what
sending needs: the card that leads to a model while the default one cannot answer, and, once the bot has a chat, the
way back into it and **Start fresh**. Dot's name and yours are still yours to give in
Settings › General, and the daemon keeps them for every browser and phone (`[assistant] name` and `owner`, `GET` and
`PUT /api/assistant`, item 420); your name is the first name of your account on this Mac until you give one, and the
model is told both. The same route keeps developer mode (`[assistant] developer_mode`, item 3020; see
[The Dot interface](dot-ui.md)). An open home takes a new name as soon as it is saved, also one saved on another page, in the box's
**Message Dot**. One line says what is going on ("Working on 2 runs · 1 waits for
you · 3 ended today · 2 things due today"; a quiet day says so), when Settings › General › Chat › **Show the day in a new chat** is on (kept
in that browser; off as it starts, since the owner asked for a new chat to be its composer alone on 2026-10-25, and
then While you were away is not even read); the sidebar still lists the chats that wait and work. With it on, the line
stands over the composer and, under it, the **Today** strip
lists it: what waits for you, what works, what is due later today (the schedules that fire) and what ended, each row opening what it is
about; two rows a section (a run without the runs it delegated), then **Show N more**, which shows the section's others
in place (item 364), and the page scrolls to what does not fit. A section folds on a click of
its title, which counts its rows, and the folds are kept in that browser. The line and the strip follow the lifecycle
stream, so an answer or a run's end moves them at once; `GET /api/activity` carries the list of what is due as `due`. The composer works as the iPhone app's does, on every width (item 2015). It is one rounded box (item 1330): its corner
is the token's (`--radius-composer`, 26 px, a pill again in the chat look of item 2997, after the small 8 px corner of item 2782; the phone's composer keeps its round 27 pt corner, item 2855), its edge a hairline that grows stronger under the pointer and in focus, on the
page's own surface (the new chat's box, item 2733, has no edge and is always in the second shape below, the words over the controls). While the words are short (32 characters at most, on one line, with no file or pick) and the box itself is at least 340 px wide (an iPhone SE's box, 320 px across, keeps the words on a line of their own whatever their length) it is one row:
the **+**, the words, the model as its provider's mark and a chevron, the size of the chat (a ring, once a run has one),
the microphone and the round send (in the ink in the Neutral look, as the phone's; a look of its own paints it in its
action colour), on one centre line. Longer words, a line break or a file open it: the words on top,
and under them the **+**, the model's mark with its name and, in grey, the mode when one is named, the reasoning's level
and **Fast** (fast mode), the chevron, the ring, the microphone and the send. The empty box says **Message Dot** (by the
name you call Dot), **Ask Scout** in an agent's chat, **Queue a message** only while a task works that another process
drives and a message can only queue (item 2950: for a task of the daemon's own the box keeps its words, and the send, once there are words, steers the task; the box's tooltip says what the marks open: / the commands and
the skills, @ the agents, the teams, the chats, the accounts and the apps, and, in a chat, # the chat's files). Under
@ the chats are every chat by its title, a bot's tasks and the group chats among them, newest first, each with the
face and name of its bot or group; typing narrows them by title (item 2755). The files attached and the picks stand above the line. A file uploads as it is attached; a picture past a megabyte and
2048 pixels on its longer side goes as a JPEG of 2048 (its clear parts white), as a model
reads it at about that size (one the browser cannot read fails on its chip, with the browser's words); a send pressed
while files upload says to wait, once however often it is pressed (item 990). A photo shows itself at a thumbnail's
size, its name its tooltip and its × at its corner, where another file keeps its icon, its name and its size. A tap on
a photo, in the box or in a message, opens it full screen at its own size, fitted at first, and it zooms; Close or
Escape closes it (item 2752; the iPhone app too, where a pull down closes it). The
send is quiet while the box is empty, and a Stop while a task works and the box is empty.

The model's pill is the one choice in the bar: it opens **Chat settings**, a sheet from the foot of a phone's screen and
over the middle of a wider window (item 1202): the default's row with **Change** (item 209: the list then chooses the
model new chats start on, a bar says so, and the model picked becomes the default; a chat that
has a model of its own keeps it, and one that follows the default moves with it; Cancel goes back without a change), the
favourites, a section per provider (the chosen model's open, the others saying how many they hold), a tick and a star
per model (the star keeps it among the favourites in this browser), and a search at the foot that makes one list across
the providers; then the Options as rows that say their value and open in place: **Reasoning** (the level, kept in the
browser per model, the choices for one message, and fast mode where the model has it), **Mode** and **Approvals**; and
**How Dot works** with its switches (Keep going, goal mode, Plan first). A pick keeps the sheet open; Done, Close,
Escape, a tap on the dim or a drag of a phone's sheet head down puts it away. The mode, the reasoning and the approvals
have no pill in the bar; the open lock of **Ask only to pay** alone stays there, since the run then asks next
to nothing (items 2069 and 2140: a payment) and the box must say so. The agent's pill (its face and name,
once an agent exists) stays at the left of the model, with its menu of the agents and their roles.

A message is on **Auto** (item 495), which names no mode: its words settle its mode, research, which only reads, when
they ask only to look ("stay read-only", "don't change anything", "just research", "salt okunur kal", "hiçbir şeyi
değiştirme", "sadece araştır"; "read-only" or "salt okunur" opening a sentence counts, "stay", "remain", "work",
"operate", "run", "go" or "keep things read-only" where a sentence or a clause starts (after a comma, a semicolon, a
colon, a dash, a bracket, "and", "then" or "but"), and "keep it read-only" opening the message, none of them followed by
a noun; but "make config.toml read-only", "copy prod.db. Keep it read-only", "run read-only checks", "the DB must stay
read-only" and "dosyayı salt okunur yap" name a thing and are a task, item 691; "change nothing" followed by a word that
limits it ("don't change anything else", "touch nothing in src/", "anything other than the title") or after "başka" or
"dışında" ("başka hiçbir şeyi değiştirme") limits a task to a part and leaves it a task, while "don't change anything
at all" is still research, item 2517; "just research" or "only research" counts where "research" is the verb ("just
research it", "just research the market", "just research first", "just research, then report"), and a noun it describes
right after it ("papers", "articles", "studies", "results", "data", "reports", "findings", "surveys", "sources",
"publications", "notes", "documents") makes the goal a task about that noun ("collect only research papers", "send
only research articles"); any other word there leaves it an ask, the side a doubt takes, item 2561), and a task
otherwise, which ends at
once when it answers without a tool, as a chat does (`agent/mode_words.py`). A mode named with `/task`, `/chat` or
`/research`, or picked in the Mode row, is said in grey after the model's name (Task, Chat or Research);
`POST /api/runs` takes `mode: "auto"`. The approval modes are Supervised, Auto-accept edits, Auto and **Ask only to pay
or send** (stored as `yolo`; it was named YOLO, which said nothing of what it still asks), each with what it does, the
last in the warning ink while it is chosen (item 398, see
[Autonomy](autonomy.md#autonomy-approvals-goal-mode-and-the-end-of-a-run)). On a phone the bar's buttons are 36 px and
answer a finger's 44 px around them (item 787), and the box's text is the size chosen for it, at least 16 px on a touch
screen other than an iPhone's or an iPad's, which would zoom the page into a smaller one (item 311). While Keep going
is on, one line under the frame says so. What you typed and attached
and did not send is kept in this browser and is there again when you come back (so is the box of each run), and so are
the mode, the model, the agent, Keep going and a choice for one message picked for it (item 397), until a message goes:
a new chat after that starts on Auto, the default model, Dot and Keep going off. Enter starts the run, Shift+Enter adds a line, or
⌘Enter (Ctrl+Enter) starts it and Enter adds a line, as Settings › General › Messages chooses for every composer of this
browser (item 230); on a touch screen Return always adds a line and the round send button sends (item 440). Settings ›
General › Messages › **Language** chooses the language of Dot's own words in the chats, the sidebar and the sign-in
screen (English or Türkçe, kept in this browser, English until chosen; it never follows the browser, the model or a
chat's words, and what you and Dot write stays as it was written; a change draws the page again): the words are in
`js/lang/en*.js` and `js/lang/tr*.js` (the core in `en.js` and `tr.js`, the pages of Settings and the other screens of
`views/` in `en-views.js` and `tr-views.js`, every other module's in `en-app.js` and `tr-app.js`), whose keys `tsc` and
`tests/js/i18n.test.js` hold together, and the dates follow
the language too. Item 1172 brought the rest of a chat's flow into it: the steps and their group titles, the
thoughts, the notes and resume lines between them, the tool words of a step's row and the model, mode and Options
menus; item 1173 the run page's own words (its foot, plan, rewind and live-update notes), the sidebar's,
the reasoning levels' names (the level ids the daemon and the models take are unchanged), the side panel's Set up and
the tooltips and limit of a message's picks, and the toast a page shows when it could not read again what it shows;
item 1187 the dialogs' own Cancel, Close and question before dropping what was typed, the rows of a phone's message
sheet and the buttons of a block of code and of a table. Item 1977 brought the rest: every page of Settings, the first
conversation, the cards that ask (an approval, a question, a secret), the composer and the notes between steps are in
Turkish too, and `tests/js/i18n-literals.test.js` fails for a line of English that a module writes in its code and that
reaches the screen (`tests/js/i18n-exempt.json` names the few lines only the program reads, each with its reason). A word
the daemon sends as a bare name the page says in the language of its own catalogue (item 2901, issue 1931): a run's status
(`done`, `running`, `cancelled`) on its badge, a schedule's last status, the scheduler and Chrome rows, a reasoning level,
`granted` and a one-time schedule's "Once, Mon 2026-12-07 03:43", whose weekday takes the language. What
the daemon writes itself and sends as data (the descriptions of the agent templates, of the search engines, of the
connectors and of the plugins in the gallery, a macOS tool's message) is English still. The markdown
in the box shows as it reads (item 207):
its marks (a heading's hashes, a list's mark, the stars of bold, the backticks of code, a link's brackets, a
table's pipes) quieter than its words, bold words, headings and a table's head heavier, code tinted, quotes softer and
links in the colour of links; the box is still a text field, with its caret, selection, spelling and undo, and what is
sent is the text as typed. A **microphone** by the send (item 574) turns the box's controls into a recorder while it
listens (item 605), as a phone's apps do. It listens one of two ways, which the page chooses as it starts (items 626,
969):

- by recording the voice and streaming it to the Mac, which writes it down as it is said: on every device whose Mac can
  (a Mac's browser, the desktop app, an iPhone, an iPad, a browser with no speech recognition, Firefox, which then shows
  a microphone it never had). The microphone hears from the moment it opens, where a browser's recognition lost the
  first second or two while its engine started, the words come a moment after the tick, and the voice stays on the Mac
  (item 969, the owner's choice). Below, the recording;
- with the browser's own speech recognition (`SpeechRecognition` or Safari's `webkitSpeechRecognition`: Safari, Chrome
  and the desktop app's web view), a dictation, where the Mac cannot write down.

The recorder holds:

- a cross that drops the dictation;
- a wave that moves while the engine hears a sound (drawn from the engine's own word that it hears one; for a
  recording, from how loud the microphone's sound is);
- the time since the browser began to listen;
- a tick that puts the words heard in the box, after what it holds, at once; the engine settles the words it may still
  change for up to three seconds after it, and the settled ones take their place while the box still holds them as they
  were put, never over what the owner wrote since (item 968; a recording: once the Mac has written it down).

Until the tick the box keeps what it held. The dictation also ends:

- after six seconds with no word (a recording: no sound at all), saying nothing was heard;
- after a pause of fifteen seconds once a word was (a recording: a sound), the words going into the box;
- when you type (it is dropped), when you send, and when the page goes out of sight.

A pause shorter than that loses no word: the words heard before it stay in the box and the next ones follow them, also
where a browser hands the words after a pause in a result list of its own (item 2048).

It listens in the page's language, given its region ("en" listens as "en-US", item 593), or the one chosen in Settings ›
General › Voice (English, Türkçe, Suomi, Svenska, Deutsch, Français or Español). The silence is counted from the moment
the browser begins to listen, not while it asks for the microphone and its speech recognition the first time (an iPhone
asks twice). A press while it still asks drops the dictation, and one the browser starts anyway once you allow it is
stopped at once, so the microphone is not left on (item 603). A
microphone that is refused says so and where to allow it: in a Mac's browser, the browser for the address and in System
Settings › Privacy & Security › Microphone; in the desktop app, which macOS gives the microphone and speech recognition
only once the app asks for them (a Dot.app built before item 594 cannot), Dot in System Settings, the toast naming macOS
and Dot, not a browser (item 593); and on a phone, the browser's and the device's settings, with no word of a Mac's. On
a Mac they name macOS Dictation (the Dictation key, or Fn twice), on a phone the keyboard's own microphone, which type
into the box meanwhile. In the desktop app the refusal does more than say where to look (item 636). The page asks the
daemon to show System Settings at the pane where Dot is switched on (`POST /api/voice/allow`): Microphone, or Speech
Recognition when the engine's message names speech recognition. It does so for a dictation macOS refuses (`not-allowed`,
`service-not-allowed`) and for a recording whose microphone it refuses (`NotAllowedError`, `PermissionDeniedError`,
`SecurityError`), and one toast says what came of it, calm, since it is help and not an error: "System Settings is open
at Microphone: switch Dot on there, and under Speech Recognition too." (or the same at Speech Recognition, naming
Microphone), with the sentence about macOS Dictation. A Dot.app built before item 594 cannot be helped that way: it
names no reason for the microphone and has no entitlement to it, so WebKit refuses it before macOS is asked, and System
Settings can list Dot as allowed all the same. For that Dot.app the daemon shows nothing, and the toast says it was
built before Dot asked macOS for the microphone, that macOS gives it none whatever System Settings shows, and that the
next Dot.app asks for it and is offered by the app's updater as soon as it is out. One toast comes for a press; when the
daemon cannot be asked, or fails, it is the words of item 593. A browser on the Mac and a phone keep their words and ask
for nothing: only the desktop app has a System Settings the daemon opens for it. A dictation that ends by itself having
heard nothing says so and what to check (the microphone's permission, on a Mac the input in System Settings › Sound, the
language), where it ended without a word before; one you stop says nothing. Safari's way of saying it, "aborted" where
Chrome says "no-speech", counts the same (item 616). On an iPhone or an iPad, Safari hears the first dictation after the
page loads, and at times a later one opens the microphone and hears nothing (WebKit bugs 317741 and 321436): the wave
stays flat. Such a dictation says that Safari heard nothing, whoever ended it, and its toast's **Reload** brings the
microphone back, the box's words kept as its draft; the keyboard's own microphone types meanwhile. A dictation stops a
reading aloud first, as Safari does not hear while it speaks.

**The recording** (items 626, 969) is how every device hears where the Mac can write down: from the moment the
microphone opens, and every time (Safari's recognition on an iPhone hears the first dictation of a page and at times
none after it, and nothing a page does brings it back, item 616). Pressing the microphone opens a stream to the Mac
(`POST /api/voice/streams`), which starts the program that writes down while the microphone opens, so that it is ready
by the first word, and opens the microphone itself, in the press, so that iOS lets the audio start: `getUserMedia` with
the browser's own echo cancelling and noise suppression, Web Audio and an audio worklet (`voicecapture.js`, a script of
the page's own address, which its content security policy allows). If iOS puts the audio context aside as it turns to
the microphone, the page asks it to run once more; one that still does not run says so and what to do. The page brings
the sound down to 16 kHz mono 16-bit samples and sends them to the Mac as it records, in numbered pieces, one at a time,
a quarter of a second at the least and two seconds at the most (what came while one was on its way goes in the next),
five minutes at the most; the Mac writes them down as they come. A block of the microphone's sound is a sound when it is
as loud as 0.01 (the root of its mean square, 0 to 1; measured with the speech of `say`: speech mostly 0.1 to 0.2, its
pauses 0, the soft ends of its words between), and it counts for 0.4 seconds after, so that the pause between two words
is no silence. The tick sends what is left and ends the stream (`POST /api/voice/streams/<id>/end`), a voice too quiet
to count as a sound included: the Mac says when it heard nothing, and only a tick before the first block of sound came
in has nothing to write down, and drops it. A pause of fifteen seconds after a sound and the five minutes end the stream
too; six seconds with no sound at all end it by themselves, saying nothing was heard, and drop it. The Mac wrote down
what was said while it was said, so its words come a moment after the tick (0.04 s to 0.11 s measured on this Mac after
a sentence of Turkish or English); the recorder says **Writing down what you said…** in the wave's place, quietly, until
they come, with the cross to give up waiting, and the words go into the box after what it holds then (item 976). Every
end (the tick, the cross, typing, a message sent, the page out of sight, an error) lets the microphone go at once: its
tracks end, which puts an iPhone's microphone light out, the audio context closes and what waited to be sent is dropped;
every end but the tick drops the stream at the Mac too (`DELETE /api/voice/streams/<id>`), and a press while the browser
still asks drops it. A piece that could not be sent loses the recording (the Mac would write down one with a hole in
it): the recording ends at once and says why, not at the tick. A failure says what to do in plain words, and the box
keeps its words: the Mac could not be reached, it cannot write down this language (choose another in Settings › General
› Voice), it is writing down two other recordings, nothing was heard.

The Mac writes it down with macOS 26's own dictation, on the device, through a small program the daemon builds with the
Swift compiler of Apple's developer tools the first time it is needed (`src/dotagent/voice`). `GET /api/voice` says
whether the Mac can: `transcribe`, and when it cannot `why`, in words (macOS 26 or later; Apple's developer tools,
`xcode-select --install`; a compiler and an SDK in them; or what the compiler complained of when a build failed, which
is not tried again for ten minutes). When it can, the daemon builds the program in the background then, so that the
first recording does not wait. The answer needs up to three programs of the Mac's (`xcode-select -p` and two of `xcrun`,
ten seconds each at the most), and a page asks at each load, so the daemon asks once and remembers: a compiler it found,
for its life; a Mac without the tools, for 30 seconds, so that installing them is seen without a restart; and once the
program is built it asks nothing at all. A build that fails forgets what the Mac said, and the callers at the same
moment wait for one question. The page reads the answer in the background as it starts, and nothing of its start waits
for it, a Mac browser's or Dot.app's included, which never needs it. A composer made before the answer listens the
browser's way; one that is not listening takes the way the answer gives at its next press, and Settings › General ›
Voice, which says which way the page listens, is written again when the answer comes in. In a browser with no speech
recognition (Firefox) a composer made before the answer has no microphone, and one made after it has one when the Mac
can write down. A Mac that could not be asked at all (the daemon failed, or could not be reached) leaves the page as it
was, and on an iPhone, an iPad or a browser with no speech recognition, where the Mac's answer decides how the page
listens, the card says so. Where the Mac cannot write down, an iPhone keeps Safari's recognition, and the toast of item
616 adds what the Mac lacks. `POST /api/voice/streams` takes `{"language": "tr-TR"}` (two or three letters and a
region, `en-US`, `tr-TR`), starts the program and answers `{"id": "…"}`; `POST /api/voice/streams/<id>/audio` takes
`{"piece": 0, "data_b64": "<samples>"}`, base64 of 16-bit little-endian samples at 16 kHz with no header, two seconds at
the most, numbered from 0 in the order they were recorded; `POST /api/voice/streams/<id>/end` answers `{"text": "…"}`,
empty when nothing was heard; `DELETE /api/voice/streams/<id>` drops one. They are behind the token like every route, so
the phone paired in Settings › Devices reaches them as it reaches the composer. A piece that is no base64 of whole
samples, one out of its turn (which drops the stream: a piece was lost on the way) and one past five minutes are a 422
that says what to do; a stream that is no longer open is a 404; a Mac that cannot is a 422 too, with `context.code`
`unavailable`, `unsupported-language`, `busy` (two streams are open, the most at once, as the model is large),
`too-long`, `timeout` (60 seconds after the tick; five minutes the first time a language is used, as macOS downloads
its model from Apple then) or `failed`; never a stack. A stream no piece came to for 20 seconds (a page that went away)
is dropped by itself, and so is one open longer than the longest recording; before its first piece it is given two
minutes, as the browser may ask you for the microphone first (an iPhone asks twice), for as long as you read.

The daemon hands the samples to the program through a pipe, never a file, and at the tick 0.8 seconds of silence after
them (the dictation model drops the last word of a recording that ends as the word does), then ends its input; only
those samples reach Apple's audio code. The sound and the words are never logged and never kept: the log has how long
the recording was and how long the words took after the tick. The program is built once in a daemon's life, in a folder
of mode 0700 under `<home>/voice`, from a copy of its source made there; a run's commands may read that folder and not
change it (it is among what Dot loads and runs, [Safety](safety.md)). The daemon keeps the SHA-256 of what it built in
memory and hashes the file again before each run, and builds anew when it is not the file it built. It starts the
program with an argument list (the language alone), a small environment and a time limit, never through a shell, and at
most two at once.

Nothing is sent by voice alone: you read the box and send as usual. A message whose answer was lost
on its way back (the page says the sending failed and keeps the message) is done once when it is sent again, here and in
the box of a run: the page sends each new message with a key of its own, and the daemon answers the same message sent
again with what its first sending made. `/`, `@` and `#` at the start of a word open the phone's pickers over the box (DotNext's, PLAN §22; the owner's word of
2026-11-28 that the desktop's work as the phone's): one panel, each section under its quiet uppercase header, a row its
line icon, its name and its words cut by an ellipsis, eight rows a section at most, filtered by the letters after the
mark (case and accents aside, by the name or the token). `/` offers Dot's commands, the phone's six in its order —
`/btw` (a side question the task at work does not see), `/side` (the same), `/loop` (ask again every so often), `/plan` (make a
plan first, then do it), `/model` (switch the chat's model), `/stop` (stop the task at work) — then the box's own (the
modes `/auto`, `/task`, `/chat`, `/research`, which the box of a run reaches only so, and `/teach` in a chat), then the
skills, as `GET /api/palette` lists them, then the prompts the connected MCP servers offer (the palette lists them too; a prompt
picked asks for its arguments and puts the text its server expands it to in the box as a draft, nothing sent,
`POST /api/mcp/prompts/expand`, item 2029). `@` offers the agents (`GET /api/agents`), the teams with their purpose (`GET /api/teams`), the
other chats by their titles, a bot's tasks and the group chats among them, newest first, each with whose it is
(`GET /api/threads/mentions`, item 2755), the Google and Microsoft accounts signed in, and then, the web's own,
the connected apps (the MCP servers with tools, by name and the number of their tools). `#` offers the files the chat's
runs changed (`GET /api/runs/{id}/changes`), with the lines added and removed. Letters filter, the arrows move, Enter or
Tab picks, Escape closes, a click picks; a panel with no row shows nothing. A pick puts the item's token and a space in
the words, as the phone's tap does (`/pdf`, `@Lead-Researcher`, `@"Dentist"`, `@me@example.com`, `#~/site/ci.yml`); a
mode or `/teach` acts at once and leaves no word. At the send the box reads the words as the phone does: a skill's, an
account's or a connected app's token becomes a pick of the message, a chip under it, and leaves the words; `/plan` as
the first word asks for a plan first; `/stop` and `/model` act in place of a message; an agent's, a team's, a chat's
and a file's tokens stay in the words. An `@` inside a word, as in an address, opens nothing. On a phone the panel
takes the room the keyboard leaves above the composer, 230 px at most, and scrolls inside it. A run that waits for your approval is listed under Waits for you, below the composer,
and leads to its chat. While it waits the card stands at the composer's place, in one panel headed "Your answer is
needed" (item 973, after another agent app's), on a phone and a computer alike: the panel takes the composer's place while it is
open (but for a run at work, whose composer holds its Stop and stays under it), counts its cards when there are several and scrolls inside itself, never taller than half the window, and its
chevron folds it to its head, which gives the composer back; a question the run left waits there too. A question Dot asks while it works, with options of which one is picked (`mid_run` in its args, item 2457), is the conversation's choice card instead, where it was asked, on a phone and a computer alike: its question and an ✕, its options lettered A, B, C, and "Or answer in the chat below" ("Ya da aşağıdaki sohbette yanıtla"). A tap answers it at once while the run goes on, and the card folds to its question and the option chosen, its letter filled; the ✕ dismisses it, the card folds to "Skipped", and the run is told to pick itself and go on (a run that waits on it is told it was not answered, as before; one that went on reads Dot's note, which vouches for nothing). A card ends in other ways too (item 2683; the states are one type, `agent/question_cards.py`, which the page mirrors in `static/js/cardstate.js`): a question asked while the run works (`mid_run`, a choice card or one in the panel) that you answer by writing in the chat instead, sent into the run at work or delivered from the queue when it reaches a run there, closes as answered if it was asked by the time the message came in and only when the message reaches a run (`approved`, decided by `chat`, your words its note), and the card folds to "Answered in the chat" ("Sohbette yanıtlandı"), one the run waits on as well, which wakes the run with your words instead of the approval timeout (item 3048); a message still waiting in the queue closes nothing, so deleting or moving it leaves the card open to press, and only a message you typed (the pages', the phone's, `dotx run`'s) closes one: a code review's own run or a spoken request does not (item 2697); an open card whose question the run asks again (case, spacing and the closing mark aside; only the run's own questions, `ask_user`'s and a `finish`'s, including questions an older version left at the end of a run; never a card the daemon leaves such as the hop limit's) folds to "Replaced by the same question below" ("Yerine yenisi soruldu", `expired` by `replaced`); and one the run closes itself with `close_question`, once it no longer needs the answer, folds to "No longer needed: " and its reason ("Artık gerekmiyor: ", `expired` by `agent`). The `approval_decided` of these says who decided (`decided_by`). The questions a `finish` leaves, one that takes several options and one with none stay in the panel. While it is
there the sheets of the chat's tasks and of its commands at work give way to it, and come back once nothing is asked
(item 989). In the chat the
card keeps its place (item 434), with no line above it that says the same (item 871), wherever that line stood, a
step's row between them too (item 891); a refusal, which comes with no card, keeps its line. Once you allow it, the
card leaves the chat, as the page opens again too; refused, it goes back to its place in the chat and says so, and a
question keeps its answer there. A step settled (refused, or not
answered in time; a question with its answer) is one quiet line, not a card (item 891, the owner's word on an expired card:
"this looks very ugly"): what it was ("Run"), its command on one line, cut at the width, and how it ended ("Expired",
"Denied"); its note under it; under **Details** the whole command, what the step does and a reason of its own,
and for one nobody answered "Nobody answered in time, so the step did not run.", never the fixed sentences of why Dot
asks again. A card whose run is gone (the daemon restarted, or the `dotx` command that drove it died) settles as
expired too, live and when the chat opens again (item 1049); and a run that asked two things at once, in a step of
read-only calls, stays waiting until both are answered (item 1050).
A run you stop keeps the words it had streamed, in its answer's place, with a quiet **Stopped** note under them instead
of the daemon's sentence ("The run was stopped.", the emergency stop's, or that of a run cut off when the daemon shut down
or its `dotx` command was told to end; item 1980; the words are the page's own while it is open, so a page that
reads the run again later shows the note alone). A run that ended for a fault of Dot's (an internal error, empty
replies, replies cut short, a stall, a limit, a restart, a start that failed, a model's refusal, or an end that carried an error of the
daemon's, whose words begin in lower case as a line of a log does) says in a sentence what happened and what to do, with
the program's own words under a closed **Details** (item 1981), as a run its model's service stopped already did; the
agent's own report of what it could not do is its answer and is not rewritten. Where the page has no error object (a
chat's row in the sidebar, a run read again), the line is told apart by its shape alone.
A waiting card says each thing once (item 872, after OpenMausBot's quiet approvals): the command or
what the step acts on in its box alone, not in the words above it again, which keep what the step does ("Runs vercel;
vercel puts a project's change live"); why Dot asks once: the line under the box says it for a chat of Dot's own
initiative and for what yolo asks you, and the words above leave out only that sentence; a preset's reason ("aggressive
preset still asks for: privilege") is one plain sentence under the words ("Dot asks because this needs administrator
rights."), and any other reason (a payment's amount and caps, a guard's why) and what the main model passed on to you
stay under the words as they are. The card's head has no badge of the step's risk (item 1979, after the 2026-11-26
review): what the step counts as (its chips, with no chip that the words say already, in whole words), its risk and the
policy's own words are folded under **Details**, closed until pressed, and the command stays in view. On a phone the
note has its row, and Not now and Allow share the next one. While a note is written, Allow says **Send note** (item
1140): the step waits until Dot read the note, and is taken only if the note still calls for it
([Safety](safety.md#safety)).

A step's answers are **Not now**, which refuses it, and **Allow**, which allows it once (the owner's look of 2026-11-28).
The iPhone app's dock offers the three choices in the open instead: **Allow once**, **Deny** and, where the step
may hold, **Always allow** (item 3620 slice C1); its arrow holds only **Allow all**. On a step that may hold for the chat (not money, a credential, a login from the
password manager, Dot's own files, a step of a chat Dot opened on its own initiative, a kept step) an arrow beside
Allow opens **Allow once** ("Asks again next time"), **Always allow in this chat** (item 866's yes for the step's kind)
and, while two or more such steps of the same run wait in the panel (the one in view among them), **Allow all**
("Approve N actions", N counting them all), which answers each of them by its own decision, recorded one by one as
yours; a step that may not hold has no arrow and is in no Allow all. The panel pages through every step first ("1 / 8"), each with its own words and what it acts on. A step on a page
of a service Dot knows by its address (X, GitHub, LinkedIn, Instagram: the services whose logo Dot carries) has the
service's mark and name at its head and asks "Allow Dot to post on X?" (to send a message, or to act, by the step's
flags), naming the agent the chat is with; the step's own words follow under it. A link Dot writes to an account's page
on one of those services (`x.com/<handle>`, `github.com/<user>`, `linkedin.com/in/<name>`, `instagram.com/<user>`) shows
the service's mark before the handle, or before the words it was written with; a post, a search or a page of the
service's own is a plain link, and a name in the words with no address stays words.

The **+** at the left of the box (item 318, after Codex's composer) adds to the message, on every pointer: it opens a
menu of **Add files**, which opens the file picker (documents, photos and screenshots alike; a phone opens its own
sheet), and **Teach a task** in a chat (item 423, [Teaching a task](browser-and-computer-use.md#teaching-a-task)); its
tooltip says so: "Add files or teach a task". On a phone a
finger's tap of the **+** opens the file picker at once, so the phone's own menu of the photos, the camera, a scan and
the files comes up with no second tap, and a finger's hold opens the menu (item 1089); **/teach** in the `/` panel
teaches a task too, on every pointer, so that no way in needs the hold. The `/` panel's skills and the `@` panel's connected apps and the Google and Microsoft accounts signed in are the
message's picks once it goes (items 447 and 496: an account picked starts the run with the mail and calendar tools and names the account to its
model; one that is no longer signed in is refused). The model is told first what the chips of the message are, each
account by its provider (the Google account …), and that the message's words mean them when they say "these" or speak
of a plugin, an app, an account or a skill without naming it (item 947). A plugin, an account or a skill picked stands under the box as its mark and its name in a
colour of its name, with no border (item 858), which its × takes away; the chip of a server wears its service's mark as its tile in Settings › Connect apps does (item 530: the
logo, the icon or the letters, in the chip's colour on no tile, item 946), Dot's own icon for a server of no service, and for any
server until the daemon's palette has named it (a draft kept, a message sent; the plug before item 581); the chip of an
account names its provider with the provider's mark (Google, Microsoft; item 946), its address in its title, once the
palette names it, and its address with the mail icon until then and for an account signed out since; Plan first is a
chip too, and a chat has neither it nor goal mode nor Keep going; all three switches stand in the **How Dot works** group of the Chat settings, under the Options rows (items 353 and 2015). The picks go with the message (`plugins`, `skills`, `accounts` and
`plan_first` of `POST /api/runs`, and of a message the queue holds), and once it is sent they stand at the head of its text as
words in their colours, with no border, as a skill stands in a line of text (the run's `picks` event; item 858); a message added to the run under way leaves them for the next one, which a note over the box says before the send,
and a queued message with picks is not steered into the run at work: it stays queued to start a run of its own. A run
sent with picks starts with each picked server's tool group on from its first step when its tools are grouped (with
every tool offered they are on anyway), and its first message is your words, then a line that names the servers to use,
Plan first's (write the plan with `update_plan`, then ask with `ask_user` and act once you agree: the run's questions
wait for your answer, item 508, and the prompt asks the rest; nothing holds the run's tools back), and each picked
skill's instructions as the `skill` tool gives them; the run's goal stays your words. Picks a run cannot start with are
refused, with why, and nothing starts: a server that is not connected, or none of whose tools a run of its mode may use
(a chat's, when the server's tools all act), each in its own words, a skill it is not offered, Plan first in a chat or
under `yolo` (a `yolo` run does not ask), any pick with Keep going, and any pick on one of OpenCode's models, whose run is
OpenCode's own agent. A server picked for a message is open to its run whatever the agent's tools are (item 415): the
owner's word for the message widens the agent's bounds, and a server picked for an earlier message of the chat stays
open to the agent's later runs in it (the runs' picks events say which; a server the model only called opens nothing);
before, a pick for an agent whose tools named no MCP tool was refused as if the server were not connected. A run that
goes on from another (Resume, or an answer that came after its run ended) starts without the picks: the first message,
with their lines and skills, stays in the chat, and with grouped tools `use_tools` turns a picked server's group on.
The API `POST /api/runs/{id}/skill` has the main model write the skill of a chat's
last run as a learned skill; it is refused for a run that did not end done or took no acting
step, a delegated run, an eval's, one of OpenCode's agent, a chat-mode run and a run that changed Dot itself (item
585; the main model is not asked whether the steps will recur: you chose). The box of a run held it as **Save
skill**, under a **More** button, until item 406.

A run opens as a conversation under the bar's breadcrumb: the agent's badge and name, a slash and the chat's title (item
1329). The badge is the state, in its tint alone: plain when the run rests or ended done, a step stronger while it works,
the warning's while it waits for you, the bad's once it failed (the face is not drawn in the bar; it was a breath, an amber
ring, a tick and red). The panel button sits on the
right; the run's facts (its state,
agent, model, approval mode, goal mode, work, time, mode, start and id) are under More on the side panel,
closed the first time (items 452 and 544). Your goal is the
first message, on the raised surface of your messages (items 832 and 1324). What you write reads there as markdown, as an
answer does: its headings, lists (nested as far as their items are indented, with a block of code or a quote under an
item, numbered on from the number they begin at, and task lists with their boxes), tables (their columns aligned as
the rule line says), code (whatever follows the fence's language, `title="x.py"` or `python:x.py`, is read, so the
blocks after it stand as blocks), quotes, strikethrough, line breaks and emphasis (items 206 and 537). Under each of your messages, once its
turn has its answer, stand the time it was sent (the day too when it was not today, the full date where the pointer
rests) and a copy of it as you wrote it (item 205); the files a message came with stand between it and that line, in the
earlier turns of the chat as under the latest message (item 403), the pictures among them as 96-pixel squares in one
row over the message, each the picture itself with its name where the pointer rests (item 431; item 2665, the phone's
tile), and the other files as chips stacked at the message's trailing edge, the name cut in the middle and the size
under it (a delegated run's goal has no bubble, so its files stand where the run starts, pictures first). A picture that cannot be read shows the mark of a
fault and why. A command or a script of a call's row shows as itself, cut in the middle past 4000 characters; only a
blob without words, a picture's base64, is shown as its length, and so is a long text with next to no spaces (one line
of minified code). Under your message and under an answer stands **Quote** (item 1972, item 2665): it puts the message in a chip above the box, the first line of up to 280 characters, which a press of its × takes away. The message sent still starts with that text as a `> quote`, which the run reads, and the sent message shows it as a bar beside those words rather than as the `>` marks. No daemon field carries it. Under a message that opened a turn stands **Edit from
here** too (item 282), which asks whether to "rewind chat to before this message". **Keep the file changes** takes
that turn and the ones after it out of the chat (they still count in what Dot spent, and a question they left for you
waits no more) and ends the history the model reads where it ended before the message, a summary made since included;
the message comes back into the box of the turn before it with its files, to be changed and sent again, or into a new
chat's box when it was the first. **Also undo the file changes** also takes back what those turns, and their helpers, changed with
the file tools, each file that is as they left it; a file changed since is left and named, and what a command changed
stays. A message sent before Dot kept the place of each message in its chat has no Edit from here, nor has one that
steered a turn at work, and a chat is not rewound while a run works on it or messages wait in its queue. Under the
answer on a chat's page (the answer of the run the page is of) to such a message stands **Retry** (item 1185): the
same rewind, asked the same way ("Retry" keeps the file
changes, "Undo the file changes and retry" takes them back), and then the message goes again at once with its files and
the choices the composer holds, as the chat's next run, or a new chat's first when it was the chat's first message;
the picks of the first send (an account, a skill, a plugin) are not sent again, as Edit from here does not
put them back in the box either. When that send fails, the
message waits in the box of the run the chat ends with now, as after Edit from here, and the failure is told. An answer
whose turn read pages on the web does not list them under itself (item 2665, as Dot Next draws an answer): the links
stand in the answer's words, and the fetches stand in the work log once it is opened. Once a run ended, the pictures
it made with `generate_image` (its helpers' too on the run's own page; an earlier turn of the chat shows the run's own
alone) stand in one strip of thumbnails under its answer, above its foot (item 2432,
[Making pictures](image-generation.md)): the size of a tool row's screenshot, in the order they were made, each once,
scrolled sideways, each opening full size; a picture the run only read or a screenshot is not in it.

Dot can place cards in the conversation with `show_cards`. The web UI displays charts with a data table, ordinary
tables, image galleries and choices, whose tap writes the chosen words into the message box for you to send, as a page's
choice does; while a message is half-written the tap is refused ("Finish the message in the composer first"), so your
draft is never lost. A channel's step line for the call says "showed cards in the web view": the channel draws none.
Social posts (item 2188) are post cards set as X or LinkedIn sets a post: the account's round face, its name (for your
own post **Posted** or **Draft**) and handle, the text as written, a copy button and the actions across the foot:
**Open on X** (or the post's platform) for a posted post; **Use this draft** for a draft, in the card's menu, which
writes its words into the message box and sends nothing, as a choice does. A reply draft shows the post it answers above it, the author's name, verified mark
and handle, the two faces joined by a thread line; a short note of the run's stands quietly under the text. Your own
account, when the run leaves the author out, is drawn with no handle. Posts next to each other scroll sideways
as one row, the cards as tall as each other. A card the run shows as posted, with the post's address on its platform's site, is the posted card. Posting goes through
the posting tools and their approval as before: a card posts nothing. Mail and iMessage drafts are sent through their
own cards.

A delegated run
is no line of the conversation (item 2677, the owner's shot of 2026-12-05: "Message from Research Desk" and "2 helpers ·
2 done · 3m 54s" stood among the messages): its row and the group it sits in are kept up to date out of sight, and
show only while a helper asks you something, with its card; the bar over the composer and the Lineage hold the helpers
otherwise (a bot's run that failed or was stopped is told by one line of the chat, "Scout failed" or "Scout was
stopped", item 2719). That row, while it shows, is drawn as a developer tool draws its helpers (item 1331): a small face with its state at the corner (turning
while it works, amber while it waits for you, a check in the text's ink when it is done, item 839, red when it
failed), the job as the title (an agent's run is named by the agent first, "Scout", any other is numbered "Helper
1" for a screen reader only; the goal's paths are cut to their last two parts, "…/housestory/brief.md", item 669), under
it in one quiet line what it does now ("Running swift test", "Reading README.md", "List folder: shelf-3"; item 1331;
the line over the composer says "Working…" for a command instead, item 3034) and, once it ended, the start of its answer as the result (item 245),
its state in a word beside the time it has taken ("Running 8m 15s": the word in blue while it works, amber while it
waits, red when it failed; the time counts on every second), the way to its own page (under the pointer, where there
is one; on a touch screen, on an open row, item 1281) and a chevron that opens its steps. In a group the rows share one
card with a hairline between them; one helper alone is a card of its own. A bot sent work more than once is one
helper, as its newest run stands (item 2259): each message starts a run, a child of the run that sent it, in a chat of its own (item 2718), and the head counts the bots, not the messages ("3 helpers", where 13 stood), on the web, the phone and the list. Rows that follow each other gather in one
group: its head shows their faces, how many they are ("3 helpers"), how they stand ("2 working", in blue while one
works; "2 done · 1 stopped" after) and the time from the first one's start to the last one's end, counting on while
one works, and a chevron that folds the rows away; while one works a quiet line in the card says how they work: side by
side while the chat waits, their answers coming back to it. Over the composer the status bar says **Waiting for 2
helpers** while the task waits for them, and its helpers' part ("2 working") opens the Lineage; its name says whether
the task waits on them or, once a message of yours released it (item 1351), that **2 helpers keep working in the
background**. The line that stood over the bar with the first helper's goal, **Details** and a second **Stop** is gone
(item 2251, the owner's word: it looked ugly): the composer's send, a Stop while the box is empty, is the one
Stop (items 2105 and 2982). A phone's capsule has
the same **2 helpers** segment (item 1383), whose sheet says it, with what each helper does now, **Details** and
**Stop**. An approval a helper asks for opens the group. The row is closed from the start;
an approval the run asks for opens it until you have decided, and a row you never opened or closed yourself closes
again. Its steps are put in the page the first time it opens, by you or by an approval, and stay (item 767): until then
the row is its line alone, which its events keep up to date, so a chat whose helpers took hundreds of steps opens light
(one of the owner's held 75,340 elements before, every step of every closed row among them), and the browser's find
does not reach into a row that never opened.
Resting the pointer on a row in sight, or moving the focus to it, shows its card (item 226): the whole goal, the model
with its reasoning level, how the run stands and for how long, counting on while it works, and what it does now or did
last; the pointer leaving, a click or Escape puts it away, and on a touch screen a tap opens the row as before. Its own
page names the parent in the top bar as a breadcrumb (the parent's goal, a link, then its own) and has a pill where the
box would be, which stays at the window's foot as the conversation scrolls (item 244): the model, how long it took
("Completed in 1m 46s", "Working for 2m"), whether its parent still works ("Works on its own" once not), "Open parent"
and, while it works, **Stop**. The work log groups two or more consecutive successful calls into one disclosure,
such as “Ran 2 commands and read 1 file.” A running, failed, refused or redirected call stands on its own, as does a
thought. Open a call to read its arguments and result, see its screenshots, or read **Why it ran** where a rule or
approval decided the call. Approvals, questions and policy notes stay in the open. The lines of how a run was set up (the notes
and skills it was handed and how they were found, its action groups (the tool groups), a step sent to
another model) are not in the conversation (item 365): the side panel lists them under **Set up**, in its More (item 452),
which counts a line that warns beside its title, the head of Set up naming them in short
and a kind a long run repeats (the goal repeated, a step sent to another model) once with its count, a line that warns
in amber (the embedding service failed, so the notes were found by their words alone); a delegated run's lines are on
its own page. Thinking stands in its own row with a brain icon. The label reads “Thinking” while text streams and
“Thought” when the step is stored. Open the row to read the thought. Its stored text is masked and holds up to 12,000
characters, keeping the start and end of longer thoughts. Earlier turns show the same disclosure. A thought and a message are masked as they stream too (item 551): a secret split between two
pieces of the stream is not shown, so the text trails a few words behind and is whole when the step ends. A step asked again from its start drops what its failed try streamed. A message streams as it will
stay (item 274): formatted as it comes, drawn at most once a frame with the parts already written left as they are, its
caret at the end of its text, so that its end moves nothing. The word a step still holds goes out
under the step's own number when it ends (item 660; OpenCode's run let it go under the next one, which drew it as a
message of its own). A message that loses its place still streaming (another step's words come, a
step's end comes for another step, or the run ends) ends as it stands, drawn whole without its caret; the next step's
words that end the step's own text are its tail and go, the step's end draws its message where it stands, and an answer that
repeats it leaves it out. An answer that ends a run while its page is open is drawn whole
at once, with its foot (its copy, its speaker, its reactions): its words were all there when it came, so typing them in
again (item 366 did, over two seconds, the foot waiting on the show) only held up the copy; a run opened after it
ended and a reply that streamed already draw it the same way. The page lands on it when the reader was at the end, and
leaves a reader of older messages where they are, with the way down offered. A chat whose run is over opens drawn whole (item 454): its
events, those of the runs it delegated to, and the work of the turn before it are read before the page is drawn, so
nothing fills in as the stream comes. A chat at work opens the same way with what is stored so far (item 734; the
stream's `stored=true` ends after it), and the run's record is put over it: the rows of its helpers (out of sight unless one asks you
something, item 2677) say how each stands and its steps as the store counts them, and the stream goes on from the last event read. Before, such a chat drew its
helpers' rows from their earlier events as they came and nothing set them right: on the iPhone, a helper that had ended
stood at work, steps hundreds behind. A message sent from a chat that is over starts the next run in the same chat
without a jump: the chat stands where it was, at its foot, inert, until the next run's page is drawn in its place,
never lifted to its top and dropped back. The answer of the run is the last message, with a copy button
(its icon turns to a check once the answer is on the clipboard) and, where the browser can speak, a speaker (item 574),
when it came and how the run ended under it; how long the run took shows where the pointer rests on it (on a screen
with no pointer to rest, in the sheet a hold of the message opens, item 1064). The answer holds no line of the files the run changed (item 841: Dot is a personal agent, not
an editor; the line stood under the answer since item 597): once the run of the page has ended, the side panel's
**Changes** tab opens on one line of what its file tools created and changed on this Mac ("Created a file and changed
1", from the undo journal, the run's own notes left out), the files by name, each a button to the file, and **Undo**,
which asks first, then deletes the files the run created and puts back the ones it changed that are as it left them;
the line then says its changes were taken back. The files and their diffs follow under it. A run that changed no file
has no line, and a command's own writes, which no journal holds, are not in it.
The speaker reads the answer aloud with the browser's own voice, in the language of Settings ›
General › Voice (with a voice kept on this Mac when the browser has one for the language, a network voice only when it
has not: [what leaves this Mac](safety.md#what-leaves-this-mac)), leaving out its code, its addresses and the marks of
its Markdown, and stops the reading at a second press. With **Read answers aloud** on in Settings › General › Voice
(off until you turn it on, in this browser alone), the answer of a run that ends while its page is open is read as it
appears, and one shown again by a chat opened later is not; one answer is read at a time, and the reading ends when you
leave the chat or send a message in it (item 612: it went on over the page you opened next, with no button on the screen
to stop it). Beside the speaker a
smiley with a plus (item 586) opens the palette of reactions (👍 ❤️ 👎 🔁 📌 ❓ ✋), and what Dot said in the middle of a
run has a quiet foot of its own with it; the chips of the reactions that stand follow the button, a press of one takes
it back, and they are there after a reload, in the turns before the run and on every other screen of the chat. What
each does while a run works and after it ended is told in
[Reactions on Dot's messages](runs.md#reactions-on-dots-messages); a ✋ holds the run, and while it does the box sends
what you write to the run at once, saying so in its words. Settings › General › Reactions says what each reaction does
once a run has ended. A message that only says the
answer again is not shown beside it, wherever it
stands in the turn (item 460): a task run that answers in a plain reply is told to call finish, thinks once more
and finishes with the same words, or nearly: its first line reworded
(item 567), a path cut short written out whole, a comma made a semicolon, a line added before or after (item 569). Such
a message goes when every line of it is held in a line of the answer, in order: its words are words of that line in
their order, the marks of a sentence at a word's ends aside (a sign, a unit or a currency is part of the word), and a
path cut short (`.../plan.md`) stands for a word of the line that ends as it does; its first line may instead be the
answer's first line reworded (at least half its words in it). It must hold twenty words and more after its first line
and most of the answer, so a note that is a small part of the answer stays. A message with a line the answer lacks, a
word changed or moved on one of its lines, a number or a "not" the answer lost, or a first line that only adds words to
the answer's or has a number of its own, stays; a first line that swaps a word for another ("No tests
pass:" for "All tests pass:") is taken for a rewording, and the answer, the run's last word, stands for it. A reply that
the finish wrote again in other words, each line reworded, goes too (item 620): the loop knows it, as the finish came
right after its note on that reply and nothing else did, and the run's end names it (the reply's step, in `restated` of
its `run_finished` event; a run on the Claude plan names it the same way, item 3503). It goes when the answer is at least half its length, each of its lines has at least half of
its words in the answer (a reworded line keeps its names and the words that carry it), and the answer holds each of its
numbers and each word that turns its sense ("not", "değil"). A finish that rewrites the reply and drops a line of it
(item 3557: the owner's phone showed the answer twice, two of the reply's six lines left out of the finish) keeps
that line: the answer is at least half the reply's length and holds at least half of its words, so the lines it left
out stand at the answer's end in their own words and the reply goes with the rest, the answer shown once and nothing
the reply said lost. A reply the run went on working after, or one the answer only points at ("see above"), stays. The last words a run
said go the same way when its answer holds them whole, in the same words in a row whatever the spacing and marks
(a text beside the finish, or a reply that ended a chat run and was sent back before the finish wrote it again), and the
end names that step in `restated` too. The goal check's note under a result is no part of the answer in any of these
comparisons, on the web and on the phone (the owner's chat of 2026-12-08: a cleanup's report stood as a step's text and
again as the answer). A copy out of the
conversation
keeps its markdown (item 206): a selection that starts in a message or an answer goes on the clipboard as the markdown
it was written in, a list as a list, a table as a table and code in its fence, with the formatted copy alongside for the
applications that read it; the line under a message or an answer stays out, and a copy within a block of code is its
code. A block of code, in an answer, in a message of yours, in a step's row or on an approval card, is a dark rounded box with a head
(item 537): at its left the language it was written for (the title its fence gave it, ` ```python title="x.py" `, in
its place; `text` when it named none; a step's boxes say Command, What Dot sent, Result or Error, an approval's Command or Target), at its right a switch
that wraps the long lines of this block (Settings › Appearance › Type › long lines of code wrapped says how every block
begins; a step's boxes begin wrapped) and the copy of its text as it was written (item 439), which, for a step's result
the page shows only the first part of, is all of it; Show all puts all of it in the box. On the web and in Dot Next,
approval targets show invisible formatting as code points such as `<U+202E>`. Copy keeps the original text.
A table has a copy that takes
it as
markdown (item 403) at its top right corner, over its head row, shown where the pointer rests on the table or the
keyboard is in it, and always on a touch screen (item 1186). Code shows its letters as
they are: no font turns `->`
or `!=` into one glyph.
The box stands at the foot of the window from the first message, the conversation filling the space above it from
the top, and is the same frame as the home's, with the attach button and the send in its bar; what you typed there and
did not send waits for you. While the end of the conversation, or its answer, is below the window, a round arrow just
above the composer leads there (on a phone a round button beside the capsule, never a layer over it); it stays away
while the page follows a working run down, as the page does until you scroll up. Right beside the conversation's left
edge, 12 px from it (item 2919; it stood at the window's edge, far from the text, in a wide window), a
column of short marks stands for your messages, one mark for each, top to
bottom (item 201): resting the pointer on it shows the message nearest to it and the start of its answer, a click goes
to that message, and from the keyboard the arrows walk the marks and Enter goes; the marks of the messages in sight are
darker. The column needs a pointer that rests, two messages or more, a conversation taller than the window (item 1186)
and a window wider than a phone's; there, the
conversation leaves it its room at the left, beside the side panel too (item 228). In the side panel (Task details),
the side panel opens with the **Recap** (item 536): a few short lines on what the run has done, what it is doing now and
what waits for you, written by the main model from the
run's record (its task, status, plan, the questions that wait for you and its conversation), with no tools and the
record taken for data, never for instructions. The run never sees it, the secrets Dot holds are masked in it, and it
is kept as a `recap` event of the run, its model call counted with the purpose `recap`. Under it stand the step it is
as of, its model and the time it was written (`Updated 17:27`); its button writes it again. One is due once the run
took `[recap] first_after_steps` steps (4), then every `every_steps` steps more (8), and once more when the run ended
after the last; a page asks for one only
while the section is in sight, and as the run takes steps at most every 20 seconds, never two at once for one run, and
after a write that failed it shows why and asks no more until its button is pressed or a recap arrives;
`[recap] enabled = false` writes none and hides the section. What came of the task stands over the recap, each
section only when it has something to say: **Results**, the files the run's answer names (its file chips and file
words), each by its name over its folder and its kind ("CSV", "MD"), opening beside the conversation, and **Outcome**,
how the run ended as its end says it (the task ended and Dot wrote its answer; ended without finishing; stopped; or
stopped for something only you can give, with what it needs), never more than that: a file that exists or a "done"
is not a check that the work holds. Under the recap stand the run's sources and then what it is made of, each section
only when it has a row (item 539): **Sources** (the pages it fetched and the searches it made, a page opening in a new
tab; a fetch that failed is not a page it read), **Changed files** (the files the chat wrote with their added and
removed lines, each opening the Changes section where the diff is), **Skills & connected apps** (the skills and MCP servers
the run used, with how many times it used each, with connected apps opening Settings › Connect apps; a skill is the `skill` tool's name, a server the one
in `mcp__server__tool`; the section stays out of sight until the run uses one, item 546) and **Memory updated** (the
notes it saved, corrected or forgot, each opening its note in Settings › Memory). These sections are the chat's,
from its start (item 650): a new message opens a new run, whose page shows what the chat's earlier turns used, read and
remembered (`GET /runs/{id}/chat-context`) under what this run does, and, until this run has a recap of its own, the
recap of the turn before, saying it is that turn's ("From the task before"). Sources keeps up to a hundred readings
and Memory updated forty notes, and each scrolls inside itself past about eight rows. Each row wears its mark on a
tile: a skill or a server its icon, a file its language's own logo (Simple Icons, version 16.35.0, CC0, under
`icons/languages/`, item 547), or the letters of its kind where the language has no mark. The side panel lists no files of the conversation and no
Details card since item 544: the files open from their chips and paths in the conversation, and the run's facts stand
under More. In the side panel (Task details), under More on the side panel, **Cost** lists the bill of the run, each value
beside its label as the facts are: where the minutes went (the model, the summaries, the tools, the time spent waiting
for you), the steps, the input tokens with the share the provider served from its cache, the output tokens, the
compactions (with their rate per
100 steps), the runs
it delegated and the web searches by engine, and a figure of none has no line (item 452). A run that is still at work
says first what it has used so far (**Used so far**: its time, the tokens in and out and its steps), and, when it runs on
your Claude plan, the window of the plan its newest step saw ("5-hour window: 62% used · resets in 1h 19m"), so that
a run with no limit of minutes or tokens shows what it has spent as it spends it (item 1403). It is
`GET /api/runs/{id}/stats` (the same numbers as `dotx stats --run
ID`, with `plan_window`), read again every ten seconds while the run works and once at its end. A strip under the head links the other runs
of the same thread, and the box at the bottom steers a run that is going on, or follows up on a
finished one. While the run works and the box is empty, the box's send is the run's **Stop** (a round button with a
square: in the ink in the Neutral look, the phone's, and in the danger colour in a look of its own) and cancels it; a word typed turns it back into the send, and while a queued message is edited the send saves it. That Stop is the only one (items
1174 and 1320; the loops of the chat have **Stop repeating** of their own, in the side panel's Automations, below). The box shows no choice of what a
send does (item 1320), and Settings › General › Messages has no choice of it: while the run works a message is a steer
(item 2772, the owner's decision of 2026-12-07) and goes into the run now, where an unrelated request starts a task of
its own instead (item 2441, see [How a run works](runs.md#how-a-run-works)); the send, its tooltip, its name to a
screen reader and the box's placeholder say so. What cannot steer waits in the chat's queue, **Queue** (a run a Terminal
command drives, a free task, a message that reached the run too late), where its **Send now** stops the run and starts it
in its place (item 2106; ⌘⇧Enter with the box empty steers it into the run instead). A message that starts the chat's next run (the run before it ended) is in the chat the moment it is sent (item 1999, as the iPhone app does it): its words leave the box, its bubble stands under the conversation with a quiet **Pending** at its right edge, and under it the agent's typing dots say **Starting…** until the page of the new run is open; a send Dot refuses takes the bubble away and gives the words back to the box. The run's choices (its model, reasoning and options) shown from the
button beside the "+" stand at the right, by the microphone and the send, on every page. A run a Terminal command drives takes no steer, so
the send names the queue there. A message queued waits above the box: a sheet whose head (Queued
and the count) folds it, with a row per message: an up and a down arrow that move it a place (32 px with a pointer, 44 px on a phone,
disabled at the ends of the queue, each a button a key presses too; there is no drag, item 1348, which on a phone took
the swipe that scrolls the chat), its text on one line (all of it in the tooltip), a pencil that edits it in the box (the send says Save; Escape or Cancel
gives the box its draft back; item 376: the message's files come into the box with its text, small, a photo as its own
picture and each file with its ×, its name the tooltip, and the files the box holds when it is saved are the message's),
**Send now**, which stops the run at work and starts the message in its place (item 2106), and × to take it out.
⌘⇧Enter with the box empty steers the queue's next message into the run. A held queue
says it is paused, with **Resume**, and a queue the page could not read says why, with **Read again**. A line over the
box (items 352 and 360, drawn since item 1335 as a plain bar on a hairline, no glass and no shadow) says in a few quiet words that the run waits to start, that it waits
for you, that it waits on its helpers or that it stops (once Stop was pressed, until it has); a run that simply works
has no part there (item 2105: the conversation's work line says it, and the composer's send, a Stop while the box is empty, is its Stop, item 2982),
how far its plan has come (**Plan 1/3**, while it works and has a plan, item 644), how its helpers stand
and how many messages are queued; each part opens what it tells of, and the line comes while one of its
parts has something to say and goes when none has. The plan's part opens the plan as a bubble over the
composer: a head with **2 of 6 done**, where the run stands (**Working on step 3**, or **Failed at step 2** /
**Stopped at step 2** once it failed or was stopped, its step then shown failed or stopped, never still in progress)
and a thin bar, its targets, its steps on a line that joins their marks (done steps quiet, the step at work in ink with
no pulse, later ones dimmed) as the Plan section draws them, and **Open in the side panel**; it follows the plan while it is open, and Escape, a click outside it or a second click on the
part closes it. It does not say what the run does now, which the conversation shows, nor count
the commands at work in the chat, which stand right under it. An interrupted chat stream is reported in the capsule
while Dot is reachable, **Chat updates interrupted**, on every width (item 2104, as the iPhone app's capsule says a
link's state): no note floats over the conversation. During a daemon outage the shared line under the bar shows *Mac asleep or unreachable
since HH:MM*. **On a phone** (a window up to 720 px wide) nothing is
stacked over the box (item 1383): the line that waits for helpers, the bar, the queue and the commands at
work are one capsule of glass, a single row just above the box with a round way down beside it (item 1991: it comes whenever the end of the conversation is away from the window, as on the iPhone, also in a chat that is over and past the start of its long answer; it leads to the answer while a finished chat's answer start is below the window, else to the end, and follows again), whose segments are
divided by hairlines and each at least 44 px tall: the run's status while it is more than work (**Waiting for you**,
**Waiting for 2 helpers** (only while the run has stopped for them), **Chat updates interrupted**, **Stopping…**), the plan, **2 helpers**, the chat's tasks (**2 tasks**, item 2013), **1 queued** (**1 paused** while a stop holds the queue) and **1 running**; a segment is there only while it
has something to say, and with none the capsule is not drawn. A run that simply works has no segment and the capsule
no Stop (item 2105, the owner's word that they said again what the conversation's work line and the composer's Stop
say): the composer's send, a Stop while the box is empty, is the one Stop (item 2982; the live status line has none). A row too narrow for its words says fewer, counts alone
for the secondary segments, then the same closer together, and at the narrowest a second line that keeps the status
in words, never a scroll or a cut. A tap on a segment opens what its pane showed in a sheet from the foot of the screen, one at a time,
closed by a tap outside it, by Escape, by its handle or by a swipe down: the queue with its up and down arrows (44 px,
never a drag), pencil, **Send now** and ×; the commands
with their words wrapped whole, how long they ran and **Stop**; the helpers with what the task waits on, what each does
now, **Details** and **Stop**; the chat's tasks, each with how it stands, **Stop** and **Open**; the plan. The status
opens the side panel. What Dot asks is its own card over the
capsule, never in it, and the capsule goes on saying the run waits for you; the Continue of a task that was cut off is a
card of its own over it too. A window wider than a phone's keeps the panes and draws no capsule. When the run ends
done, the next message starts and the
page follows it; every open page shows the queue as it changes, and only your messages wait in it: the end of a command
in the background is never queued (see [Runs and tools](runs.md#tools)). A message sent to the chat on another screen
(the phone, another window) starts its run there, and every page that shows the chat's newest run goes on at it at
once, as the screen it was sent from does: when the run is queued, once the page's stream is back after a break, and as
a phone's page that the browser loads again opens; what was typed there and not sent goes with it. A page of an earlier
run of the chat (opened from the sidebar's Activity, a link or its address) stays where it is, and so does a page while
a question its run left is open on it, until none is (item 451). The box holds the home's choices too, in its Chat settings (item 2015): the mode (Auto, which a chat keeps for its next messages, each settled by its own words), the model with its reasoning, and the approvals and goal mode of the chat, and a follow-up or a queued message starts its run with them on the same thread, for the same agent. The chat keeps them (item 199): those its first run started with, then each one chosen in the box, at once and
for every browser, so a reload, a restart of the daemon or a run moved to a standby model leaves them as they are (a
chat from before has the open run's model, level and approvals until its next run starts; a Task kept before Auto, item
495, reads as Auto, which settles a task unless a message's words ask only to look). They are not kept in the browser as the home's are, and
Keep going stays a new chat's choice. A chat starts on Auto (item 2881): the
mode a chat keeps from its first run is Auto when that message was sent on Auto, not the mode its words settled, and a
chat that keeps none shows Auto, not the mode of its newest run (a notice's Chat); only a mode picked in
the chat's own box stays. Dot Next starts a new chat and a chat with none kept on Auto the same way. A message to a chat that leaves a choice out of its request takes the chat's
(item 2071: the iPhone's follow-up names none, and a chat on Claude Haiku ran on the default model): `POST
/threads/{id}/queue`, and `POST /runs` with a `thread_id`; a choice the request names, `"model": null` (the daemon's
default) among them, stays its own, and a model it names brings its own level and speed. The chat's model then wins over
the agent's own; a resume starts on the chat's
model too when the chat names another one than the run it resumes (with the chat's level and speed). A chat whose model
cannot answer (no key for its provider) refuses the message by name and starts nothing. The run under way keeps its own: while it works, the model's pill steps back and says that the choices wait for the next follow-up. Beside the send, a ring (**Chat size**) shows how much of the context its last step filled (item 222): the
tokens that step sent the model against the 400 000 every model has (item 2729); it turns to the warning colour past 80 % and to the danger colour past the context, and a click shows
the figures and the point past which Dot summarizes the older part of the run (340 000). It reads the run's `scaffold` and `assistant` events and asks the model nothing. A run the daemon cut
off offers **Continue** on a line above the box. The run's facts stand under More on the side panel (items 452
and 544), closed the first time and as the browser last left it after: the status, the agent of a chat with one, the
model and its reasoning level, the approval mode, goal mode when it is on, the tool calls
(with the failed ones), the tokens (of every model call of the run: its steps and its side calls, such as compactions,
reviews and the goal check), the compactions once there is one, the duration, and the run's mode, its start and its id
(with a copy button); its other sections hold the files the chat changed (Changes), the
plan, the agents of the chat and the screen (Dot's computer and the latest screenshots, and the Mac's screen). The panel is drawn as an inspector (items 1332, 1345 and 2173) and stays closed until you open it: one rounded
card. Its head, which stays, holds the panel's name, **Show in details** and, as a drawer, Close (on a phone the
grabber stands over it), and under it the sections scroll, stacked one under the other with a hairline between two,
each titled by a quiet label with what sums it up (a count) and its buttons on one line; the rows are tight, on the
8 px scale. Show in details lists the sections with a check by each one shown: a click shows or hides one (the list
stays open), and Reset to default brings the page's order with every section but the Mac's screen. A section's grip,
at its top left under the pointer (faint on a touch screen), drags it to another place, and the arrow keys on the grip
move it; the order and the choice are kept in the browser (`dot.panelSections`). A hidden Automations, More and Changes
read nothing of their own (the Automations stop their reads, the cost and the coding worktree are read again as their
sections come back; the changed files are still read, as the Changed files section and the line of what the task
changed are drawn from them), and a section with nothing to show (the plan of a run without one, Dot's computer before a page) is not drawn. Beside the
conversation it is a column at the window's right; on a narrower window a drawer, and on a phone a sheet from the foot,
nine tenths of what is seen. The **Lineage** (item 1332), titled "Lineage · 2 running": the task that leads and, under
it, its helpers that work, each the one helper row the iPhone's Helpers sheet draws too (the bot's face with a ring for how it
stands, blue while it works, amber waiting for you, green done, red failed; its bot's name, or "Helper", with
"· Working", how long it has worked ("8m") and a chevron; its job under them, never its provider or model, item 2760;
and in the Lineage what it does now; the row
is the way to its page), and a **Previous agents** row with how many failed ("1 failed") and how many there are, which folds
open the rows of those that ended; the panel holds this one Lineage (item 2173). The side panel also holds the chat's **Automations** (item 1334): the schedules and loops that belong to it (a loop made with
`/loop`, a schedule a run made in the chat, a schedule that fires into it), each a calendar-clock mark with a green dot
while it is on, its title over how it repeats or when it runs and how it stands ("Every 6 hours · paused", "Once,
Thursday at 19:31", "Loops every day at 09:00 · next Mon 09:00") and, under that, how its last run ended and when (item 1355: "Last attempt succeeded · 09:00",
"Last attempt failed · 21 Nov 09:00" (in red while the schedule is on), "The last 3 attempts failed · most recent: 09:00" when several in a row did, "Last scheduled start was skipped"
with no time, as a skip writes none of its own, and "Skipped 5 in a row" when several firings were skipped one after the other (item 1401); none for a
schedule that never ran or works now), a pencil that opens its editor page in Settings
(`#/settings/schedules/<id>`, item 1337), a play that runs it now (a run as at its time; its next time and its switch stay) and a switch that
pauses it or puts it on again, which the scheduler reads at its next firing, and, on a loop made with `/loop`, a **Stop repeating** (an ✕ with that name, which asks first and deletes the schedule; the task at work goes on); the loops are listed only here, and nothing stands over the composer for them (item 2782: the owner's word that there is no point showing in the composer what the side panel already shows); the head's button opens all the schedules
(`#/settings/schedules`). A chat with none shows no section. The **Bot** section says who
the chat is with (item 846), as a messaging app's panel shows the contact: for one of your agents its face, name and
role, its approvals and actions, its notes and skills, **Edit**, which opens the agent's editor in
the panel and shows the agent as saved, and **Open its page**; for Dot its
model, its name and look, its rules and its memory, each a link to the settings that hold it.
The Previous agents fold lists, newest first, the runs
the chat's runs handed work to that ended: five at first and the rest on **Show N more**, each with its face, who worked
on it (the bot's name, or "Helper"; never its provider or model, item 2760), its job and state, what it did last (from the conversation on the page) and how long it
took, and a row opens its page (item 296); the pointer at rest on a row, or the focus on it, shows the helper's card, with its whole goal, and a phone has none (item 426). It stays closed until the panel button
in the head of the run opens it (the choice is kept in the browser); open, it sits beside the conversation from 960 px,
is a drawer below that, and on a phone a sheet that rises from the foot (item 296). The run's head is the top bar
itself: the breadcrumb on the left, the panel button on the right; the bar is solid with a hairline under it once the
page has scrolled (item 1329), so nothing scrolls under a blur, the panel stays in place under it, and the box stays at the bottom. Every other page names
itself in the same bar (Agents, Settings) and opens with one line of description. A run's page, live or over, opens at
its end, where its next words come or its newest message stands, whatever message it was left on, and stays there as
the earlier turns fill in above (items 403, 440 and 2748). The foot is held, finished chat or live, for as long as
it takes pictures, cards, tables and folded groups to settle in any row of the conversation, and ends only when the
reader's own wheel, finger, key or press moves the page (item 2770; before it, a timer of 2.5 seconds ended it, and in
Safari, which has no scroll anchoring, a picture that came later left the chat in its middle). What the last six earlier turns did is read before the page is drawn, side by side, so a long chat opens
whole at its foot; an older turn reads its work only as the reader scrolls up to it (item 708). The six runs opened
last are kept while the page lives, so that coming back to one (from a delegated run's page, say) draws it at once as it
stood and follows its stream on from the last message read, not from the first; what the questions and the
cost show is read again (item 426). It goes on after the last stored event read, not after a live piece of a thought
or a message, which has no id (item 568). A run that ended while its page was open is kept as ended: coming back to it
shows its face at rest, not the tick again. One that was still at work when its page was left has its state read again
before it is drawn, from the side menu or any other way back: if it ended meanwhile, its chat opens at its foot with its
answer drawn at once and its face at rest, as a run that was over when its page opened does, not on the top of its
answer written in again (item 447).

In the conversation each turn of the actor (Dot, or the agent the run belongs to, in its look), and the answer at the
end, opens with its still face; the run's state is the top bar's badge and the first fact under More, with no card for
it at the head of the conversation. Every row of a run reads down one edge (item 656): what it said, a group of steps
and each step in it, a quiet line (a change of the memory, a stall) and the answer start their words 36 px in, where a
message's do, and centre their mark on the 28 px column of the face. The panel is one surface on the composer's corner, one card of sections
(items 203 and 2173): the outcome and results, the **Recap** and the sections under it (item 539), the **Plan** (its
steps; its head says how many are done), the **Lineage** and the **Automations**, **Changes** (the files the chat's runs
wrote or created with `write_file` and `edit_file`, up to this run, which its head counts: each with what became of it
and the lines added and removed, opening on its unified diff from before the chat's first change to it;
`GET /api/runs/{id}/changes`, item 368), the agent of the chat, **Dot's computer** and its screenshots, **The Mac's
screen**, and under **More** the run's facts, how it was Set up and its Cost (items 452 and 544). The
sections are open, except More, closed the first time, and Screenshots, which folds away from its title and stays
folded in this browser (`dot.fold.panel.run-screen`, item 426); their order and which show are the viewer's
(`dot.panelSections`). Beside the conversation the panel slides in as it is shown and out before it hides, the conversation
taking its room back once the slide is over, at once under reduced motion (item 220). It stands at the window's right
edge, as far from it as from the top bar, and the conversation keeps its reading width in the room the panel leaves it
(item 238). It has a size: three buttons on Dot's computer make it **Compact** (its own 320 px), **Wide** (half of the
page) or **Full** (the conversation at its narrowest, 360 px, the rest for the panel), and the handle between the
conversation and the panel drags it to any width between (the arrow keys move it a step, a double click gives it back
its own width); the size is kept in the browser (`dot.computer.size`). While the panel is wider than its own width, the
computer's view grows with the panel in its warm frame. The drawer of a narrow page has one width. **Dot's computer**,
a section of the side panel, shows the page of the run's browser as Chrome paints it (`GET /api/runs/{id}/screencast`).
The cast is read while the web page follows the task and is in sight. A tab that does not change sends no frames.
A view whose stream breaks or goes silent is made again by itself after a short pause, and one put out of
sight (a phone that put the app away) starts again once it is back (item 276). The view starts by itself at the run's
first browser step. When a frame comes, Dot's computer opens beside the chat unless Settings › Browser turned that
off (item 354). The automatic preview closes when the task ends, the page closes, or five seconds pass without a
frame. New frames can open it again. When a view is opened by hand, it says why it is empty with a mark and title
(no page yet, waiting for the page, the view closed, the run ended, or a run in a `dotx` command, item 220).
A run that has had no page and took no screenshot has no Dot's computer in the panel (item 2173). Its screenshots
stand under it once a tool took one. **The Mac's screen**, a section of its own that Show in details
turns on, is live whether a task works or not (item 1322): the stream of Watch (`GET /api/screen/live`) starts when the
section comes into sight (shown, the panel open, scrolled to it) and stops when it leaves it or the page goes out of sight, **Pause** holds it until **Watch live** is pressed, and macOS shows its screen recording mark while it is on. **Watch** and **Close the view** open and
close it by hand. A view opened this way keeps its last frame after the run ends, and Watch goes. **Zoom** beside
the page's address, or a click on the page while it is only watched, opens the view in the full-screen viewer, live, to zoom it (item
1071, [Phone](phone.md)); the frames come at JPEG quality 80 (50 before), a little more to send for each. A pill under it says who has the
browser ("Dot has control", or the agent's name), on one line, beside Take over and Use it here; a panel too narrow for
the three puts the words on top and the buttons under them (item 512). Since that view shows the page, Dot's own Chrome stays in the
background while a run works (`[browser] raise_window`, off by default, items 97 and 118): the tabs Dot opens are opened
behind, the app you were in gets the focus back right after Chrome starts and after a page opens a tab of its own, and
switching tabs does not raise the window; Settings › Browser has the switch "Bring Chrome to the front while working"
for the other way round. **Take over** holds the run at its next tool call, brings its tab to the front either way, in
the Chrome the run works in, and the pill reads "You have control" (when the
tab cannot be brought up, the run is not held): the Chrome window is on your Mac, so sign in, pass a CAPTCHA or do a
step yourself; **Return control** lets the run go on, and the result of the tool call that waited tells the model how
long you had the browser and that the page may have changed, so it takes a snapshot first, which shows `[hidden]` for
what you typed in a password, one-time-code or card field outside `yolo` (item 467). The timeline keeps both moments
(`takeover`, `handback`), and `dotx run` prints them. A takeover is refused while `[browser] headless = true` (there is
no window to use), and the run page keeps the last frame once the run has ended. The page can also be used from the
screen that shows it, a phone's too (`POST /api/runs/{id}/takeover/screen`, then `POST /api/runs/{id}/input`, item 470):
the run is held the same way, but nothing comes to the front of the Mac, so a browser without a window is held as well.
In Auto and `yolo` a step that reads files on this Mac (a file read, listed or searched; item 809) goes on while you hold
the run, decided by the gate as ever; a step that reads the page or the screen, which could read what you type there, a
web search and a page fetch (which may open a tab of their own in the run's browser) and every step that acts wait for
you.
Your taps, scrolls and keys reach the page as fractions of its picture, which the page's own size turns into points, so
Chrome's zoom and the scaling of the picture do not move them; they wait a moment for a step that was under way and land
only while the run is held, so input sent before **Return control** never comes after it. The picture and the input come
from the browser the run works in. The `takeover` event then says `by: "screen"` and whether
the request came by a name of `[server] reach` rather than this Mac's own address (`via_reach_name`, a hint, never a
decision), and the `handback` event counts the clicks and scrolls and says whether anything was typed, never what, a
batch still being done included. Neither **Return control** nor the run's end waits on the page (item 479): the hold
ends, no batch begins after, and a button your input left down is let go before the run's next step has the page, by
the last batch under way as it ends, or else at once; the page is given a moment to take a batch (3 s, its measure
included) and to let go (1 s), and one that does not answer fails the batch and is logged, holding nothing up. A run
held on the Mac can be used from the screen as well. A tab a tap opens (a link to a new tab, a sign-in popup) is not the one the picture
shows: the run finds it at its next look at the page. `[browser] remote_input` switches it (Settings › Browser, on by
default). On the run page, **Use it here** does it (item 475): it sits beside Take over in the pill, first on a touch
screen, and on the card of a browser step handed to you; the view opens over the whole page, a tap clicks, two quick
taps double-click, a finger dragged scrolls the page, a finger held still a moment and then dragged drags on it (a
slider, a selection), two fingers zoom the picture itself, a mouse and a trackpad go as they are, and **Keyboard**
brings up the screen's keyboard for the page, a key with Control or Meta, or a named key with Alt, going as a chord and
a character the layout types with Option or AltGr as text. A step the run was taking when you held it keeps the page a
moment, which the view says, and **Return control** ends it all and closes the view, back to the run's page, as the
run's end does (item 491).

What a run did and what can be undone is `GET /api/runs/{id}/actions`, which the run's page no longer shows (item 364):
every acting step (a tool call that changed something: a file written, a command run, a click, a message sent; reads are
left out)
with the channel it went through, its target, the result the model got as its evidence, the flags its action raised
and what the policy decided of it, who answered and whether the run was tainted then (`decision`, items 468 and
474; none for a step recorded before item 468, no taint for one before item 474); every
approval and question
of the run with its decision, who decided and the note; and every file the run, or a run it delegated to, changed with
`write_file`, `edit_file` or `write_notes`, with its undo state as `dotx undo` reads it (can be taken back, changed
since, cannot be taken back, as before the run). `POST /api/runs/{id}/undo` takes one change back, a file as the run
left it, once the run has ended.

**Settings** (`#/settings`) is one page with tabs: **General** (Dot's name and yours, Dot's own look, desktop
notifications, the **Messages** card's keys, the Chat card's "Show what ran without asking", which is off until turned on: off, a
chat leaves out the lines of the decisions the reviewer made, while a refusal still shows; a step yolo let through
draws no line either way (items 346, 362 and 500, kept in this browser), and its "Show working time", off until turned
on: the line "Worked for 2m 14s" under a finished run's answer (item 2861, kept in this browser as `dot.workTime`), its "Show Dot in chats", on until turned off: Dot's mascot in the middle of the header of a chat with Dot, with a word of what it does (item 3009, kept in this browser as `dot.mascot`; see [Runs](runs.md)), and **Sign out of this browser**),
**Appearance** (the look
of this browser, below), **AI services** (the AI services Dot signs in to, one card: each on its tile with the tail of its key and a dot
that says whether it is signed in, and the one chosen with its key, the page where it is made and the models it brings
behind a filter; see [Models and providers](models.md#models-and-providers)), **Web search** (item 657: the engines
`web_search` asks in turn, moved up or down, turned off or added, a search API's key saved, and each tried with one
search; see [Runs](runs.md)), **Browser** (which Chrome Dot browses with
and what Chrome has to allow first; see [Browser
use](browser-and-computer-use.md#browser-use)), **Vault** (the logins, cards and contact details you give Dot; below),
**Rules**, **Memory**, **Phone** (the addresses a phone reaches Dot at and a sign-in code for its home-screen app; see
[Dot on the phone](phone.md#dot-on-the-phone)) and
**System** (item 564: three tiles say how Dot, the permissions and the health checks stand; its "What it works with"
lists **Phone notifications**: watching while the daemon's watches of web push and Apple push run, down when one of
them stopped, off when none was started; it says the watches run, not that a phone heard a push; the **Emergency
stop** is a card with **Stop everything**, or **Release** once it is engaged; the **Health checks** are what needs a
look first, then the checks that passed in their groups (setup, desktop control, providers and models, browser, memory,
tools and plugins), with a filter and **Run again**, a card that folds, shut until it is opened (item 625), and says how many checks
passed at its head (item 576), a finding of more than 180 characters shown in its first two lines with **Show all**; below them, in a fold named **Details**
that is shut until it is opened (item 625), the facts of Dot in four groups each named over its rows of a label and a
value (item 378: this Dot, how it acts, what it works with and its models), the permissions and the ways to **Diagnostics** and **Open source licences**, pages of
their own). Which folds are open is kept in the browser. A card that folds keeps its head on its ground, so that
folded it is a row of the page, as a group of the health checks is (item 576).
In a Mac's window the sidebar is the settings' nav while they are open (item 562): its first row holds the button that
hides the sidebar where the chats' head holds it (in the desktop app beside the traffic lights, item 577), under it a
search of the settings (item 1336: `/` takes the focus while the settings are open, Escape clears it, Enter opens the
first match; it reads each page's name, its line and its words), then the settings' groups of rows (item 999, the phone's
sheet), and at its foot **Back to chats**, to the chat last open (item 852). Every page that configures Dot is a row:
**Access** (item 2623, [what Dot can reach](phone.md#access-what-dot-can-reach-items-2622-and-2623)), **General**,
**Appearance** and **Snapshots**; under **Agents**
Bots, Web search and **Scheduled tasks** (item 1337: what was the Schedules page); under **Connections** Connectors, AI services and Channels; under
**Maintenance** System, Problems, Diagnostics and Speed; under **About** Open source licences. The pages Access holds
(Rules, Memory, Vault, Plugins, Phone and Browser, item 2649: one place per job) have no row of their own: Access's rows
open them, the search shows each as a row under Access while it matches, and on one of them Access is the marked row and
the breadcrumb reads **Settings / Access / Memory**. A row is a small mark and its
name, with what it holds at its right (on Access the notes about you that wait for a look, item 2297; how many
schedules are on; no model's name, item 852), and the rows scroll on their own in a short window;
whether the daemon answers and the emergency stop are the page's, as on every page. The page is the open page alone, in a
column of 800 px: its place in the top bar as a breadcrumb (**Settings / General**; a page of a page adds a part, **Settings
/ Scheduled tasks / Morning briefing**), the line that says what it is for, then its sections, each a name of 14 px over a
card with a hairline round it, whose rows are a title and the muted line under it at the left and the control at the
right, parted by hairlines; in a window too narrow for the docked sidebar the nav is in the drawer. On a phone they are the
same rows as one sheet with the same search (item 995), each with a line under its name, each opening its page as a page
of its own (item 330, under [Dot on the phone](phone.md#dot-on-the-phone)); a control that does not fit beside its title goes
under it at the full width, and the bar names the page alone. The addresses are `#/settings/<page>` (`#/settings/keys`
opens AI services); the pages that were top-level ones are rows of it now, and their old addresses lead to them with what they
carry: Memory, Rules and System (`#/memory`, `#/rules`, `#/system`), the page that was called Customize (`#/customize/plugins`, `/skills`,
`/connectors`, and a plugin's or a service's page under them) to Plugins and Connectors (the Skills addresses to Plugins), `#/connect` to Connectors,
`#/agents` (not an agent's own page, `#/agents/<id>`, which is its conversation) to Agents, `#/diagnostics` and `#/licences` to Diagnostics and Open source licences, and `#/schedules` to Scheduled
tasks. **Snapshots** (item 405) is the window captured into
the box by both Command keys pressed together: see below.

<a id="settings--vault"></a>

### Settings › Vault

**Vault** (item 621, `#/settings/vault`) is where you keep the logins, cards and contact details
you give Dot. It signs in with a login and types your contact details into pages where a form asks; a card is kept and
shown to you, and Dot fills it into no page. A login a run made for a new account (`browser_create_login`, item 740) is
kept here too, with the note "Made by Dot for a new account on …"; one that a sign-up failed on and was made again has its earlier passwords in that note, one line each (items 1290 and 1294). Passwords and cards are kept in your Mac's Keychain,
not in Dot's database; what Dot sees and what it cannot see is in [Safety](safety.md#safety). The page has the tabs
**All**, **Logins**, **Cards** and **Contacts**, each with its count (two by two on a phone, item 778), a search
(**Search the vault**: it looks in the labels, sites, usernames, nicknames, last four digits and the details of contacts
and billing addresses), and **New item**, a menu of **Login**, **Card**, **Contact** and **Import from CSV…**. An empty
vault says "Nothing saved yet. Add a login, a card or contact details with New item." Each item is a row with its mark,
its label (a login's site, a card's nickname or brand, a contact's label), the line under it (a login's username, a
card's brand and last four digits, a contact's details) and its **…**, which holds **Edit** and **Delete** (which asks
first; item 848: a row shows one action). The list scrolls in its card and draws more rows as it is scrolled (item
768).

- **Select** (beside New item, item 768) turns each row into a tick: a click on the row ticks it, a shift-click ticks
  every row from the one ticked last, and a bar over the list says how many are ticked, with **Select all** (every item
  the tab and the search show, also those not drawn yet) or **Clear**, **Delete** and a cross to stop choosing. A ticked
  row that a search or another tab hides is unticked, so that Delete removes only what you see ticked. Delete asks first
  ("Delete 12 items?") and removes the items and their Keychain items, 40 at a time; a Keychain that refuses part way
  leaves the rest as they were and says how many went.

While a dialog shows a secret, typed or saved, a run's screenshots and looks and the live screen leave Dot's windows
out, and a box that cannot tell the daemon stays hidden (item 3772, [Safety](safety.md#safety)).

- **New login** (a dialog, item 615): Website (the site's address alone: one with a user name or a password in it is
  refused), Username or email (optional), Password (dots until the eye is pressed), Notes (optional); **Save login**
  stays off until there are a site and a password. The foot says Dot can use the login to sign in for you.
- **New card**: **Upload a photo** reads the card on this Mac (Vision; the picture is kept nowhere and sent nowhere)
  and fills the number, the expiry and the name it found, for you to check; or type them. The number is grouped as it
  is typed, its brand is named beside it, and a number whose check digit does not fit says so; the expiry is month and
  year (a card that has expired is refused); the security code (optional, 3 or 4 digits) and the name on the card
  (optional) are dots until their eyes are pressed; then a nickname (optional; a run is told it, so it holds no card
  number), and **Add a billing address (optional)**, which opens the fields of an address. **Save card** stays off
  until the card is good. The foot says Dot never sees the number.
- **New contact**: Label, Full name, Address, Address line 2, City, State or region, Postal code, Country (a list),
  Phone and Email; **Save contact** stays off until there are a label, a detail and, if an email is given, one that
  can be one.
- **Edit** opens the same dialog. A secret is not shown: its box is empty and means "keep what is saved", and its eye
  asks the daemon for it (only from this Mac's own address), each time it shows it, and puts it in the box; the page
  hides it again after twenty seconds and takes the text out of the box, so that nothing that reads the page's
  accessibility tree finds it (the next show asks again; the saved notes take no text until their eye is pressed), and
  for thirty seconds after the eye a screenshot of the Mac that a run takes leaves Dot's windows out (see
  [Safety](safety.md#safety)). A box left alone keeps what is saved; a saved secret you showed and emptied (the
  security code, the name on the card, the notes) is removed.
- **Import from CSV…** reads the export of a password manager (Chrome, Edge, Safari, Firefox, 1Password, Bitwarden),
  known by its header row, in memory, and says how many logins went in, how many rows were left out and why (no site,
  no password, not a web address, an address with a user name or a password in it, not a login, already in the vault,
  a second and different password for a login already in the file, whose first is kept: item 786); a login already
  in the vault whose password the file has changed takes the new one, and the report says how many (item 791), so a
  file exported again from the browser brings the vault up to date: each is read again and changed under its own lock,
  as an edit is, after the new logins are kept, and one removed or changed in any way there meanwhile (an edit of yours)
  is left alone; its own notes stay, not the file's. A browser's
  file has no dates, so its password wins whatever its age: the one it replaces is kept in the login's notes
  ("Password before the import of …"), which the eye shows, and the report names the logins it changed; one whose
  notes have no room for it is left as it is and counted so; when the
  Keychain does not answer to compare one, the saved logins from there on are left as they are and counted as not
  compared
  and that the CSV file holds your passwords in plain text and is to be deleted. One-time-code seeds are left out;
  the vault keeps none.

The routes (all under `/api/vault`; the 1Password routes above share the prefix): `GET /vault/items` (the items by label
with `counts`) and `GET /vault/items/{id}` answer no secret; `POST
/vault/items` and `PUT /vault/items/{id}` take a `kind` (`login`, `card` or `contact`) and the values, a part left out
of a `PUT` being kept; `DELETE /vault/items/{id}` removes the Keychain item and the record; `POST
/vault/items/{id}/reveal` (`{"part": "password"}`) answers that one part, once, to a request that names this Mac's own
address (403 from a phone); `POST /vault/shown` (`{"answer_after_s": 3}`, item 3772) is that page's word that it shows
a value, never the value: it marks the screen for thirty seconds and answers 204 after at most that many seconds (3 at
the most; at once when sixteen answers are held already), and the page asks again as it answers; `POST
/vault/items/remove` (`{"ids": ["…"]}`, item 768) removes several items, their Keychain items and their records,
passing over an id the vault does not hold, and answers how many went and, when the Keychain refused part way, why it
stopped (`{"removed": 40, "stopped": "…"}`); `POST /vault/items/import` (`{"csv": "…"}`) and `POST /vault/card-photo`
(`{"image": "<base64>"}`) read what they are given in memory. An error names what failed and never a value.

**First steps** (item 811). While Dot is fresh (its first run is not 14 days old, or it has none) and a step is left,
Settings lists the first steps under its list on a phone and at the head of General in a wider window (the home no
longer does, item 2733; item 2751): tell Dot
your name (Settings › General), bring your passwords (Settings › Vault, Import from CSV), reach Dot from iMessage
(Settings › Channels), pair your phone (Settings › Devices), connect your apps (Settings › Connect apps) and introduce
yourself (a first chat), each a link to its page and a check once it is done, with how many are. **Hide** puts the
card away for good in that browser, and it goes by itself once every step is done; a Dot used for long never shows it
(`GET /api/assistant/first-steps`: `fresh` and each step's `done`, read from the store, the channels, the paired phones
and the Connectors page's servers).

**A chat that is gone** (items 810 and 2183). Dot opens at the chat screen you were on last, Dot.app (which opens at
its token) too; when that chat is gone by then (Dot started with an empty store, the chat was deleted), the home opens
in its place, saying so in a short toast, and the next open starts there too. Any other chat that is not there (an old
link, a chat deleted on another page or on the phone, even while it is open) opens New chat the same way, with *That
chat is no longer here*: no page stands at "not found".

**Diagnostics** (`#/diagnostics`, item 370) reads this Mac as it is: the daemon's process and the ones it started (MCP
servers, Dot's Chrome and its helpers, commands), each under the one that started it, with its share of the CPU, its
memory and how long it has run, read again every five seconds while the page is seen; the room each kind of file Dot
keeps takes on disk (the store, the workspace, the profiles of Dot's own Chrome, screenshots, downloads, the undo
journals, the eval reports, skills and plugins, the logs and the home in all); and the logs, the last 300 lines of the
one written last, or of another, with a filter. A process is named by its executable alone, as its arguments may carry a
key, a log's lines come with their secrets masked, and the owner's own Chrome is never measured
(`GET /api/diagnostics/processes`, `/disk`, `/logs` and `/logs/{name}?lines=`). Its **Pauses** list the last 20 times
Dot stopped answering for more than 2 s since it started (item 1672), newest first, how long each lasted and, under
Details, where Dot's work was at that moment: a thread of the daemon asks its event loop to answer every half second,
and when the loop has not answered for 2 s it reads the loop's stack and logs `loop_stalled` (then `loop_stall_ended`
with the seconds), which names the call that blocks every run, stream and page at once
(`GET /api/diagnostics/stalls`: `stall_s`, `stalls` with `began_at`, `seconds`, `ongoing`, `stack`). The provider
programs Dot starts, Claude Code and OpenCode, are read with their versions for the phone's Maintenance (item 1790):
where each is on the owner's PATH (or that it is not), the version its `--version` says, and how Dot fares on it, by
the versions Claude Code was measured on (item 1673: `supported`, `graceful`, `broken`, `unknown`) and for OpenCode
`broken` when it is older than Dot works with ([Models](models.md)), `supported` for the version Dot was measured on
and `unknown` for a newer one (item 3824) (`GET /api/diagnostics/programs`: `programs` with `name`, `command`, `path`,
`version`, `support`, `why`). Where the programs Dot updates and the packages it pins stand is `GET /api/updates`
alone (items 3406, 3495), and a restart that waits is `GET /api/status`'s `restart_pending`. **Speed** (`#/settings/speed`, item 2003) is the table `dotx perf` prints, for the last
24 hours or 7 days, read from what the runs recorded: per stage, each row's count (n), its 50th, 95th and 99th
percentiles, its longest and how many took over 3 s. The stages: a run's start to its first model call; each read of that
start (`start_reads`: the model's profile, the agent, the agents, the accounts, the skills, the notes, the last call of
the chat, the secrets); between two steps (a step's last tool result to the next step's model
call), and Dot's own part of it, less the model calls the loop makes there (a compaction, a goal check, a checkpoint),
which have their own rows; the model calls by model and purpose; the first word of a step's reply by model; and each
tool's running time (`ran_s`, without a wait at the gate). A gap in which you held the run with a ✋, and a call your
stop cut off, are left out; the API's own routes are not timed (`GET /api/diagnostics/speed?window=24h|7d`: `window`,
`since`, `until`, `runs`, `rows` with `stage`, `name`, `n`, `p50`, `p95`, `p99`, `max`, `over_3s`). Each start of
the daemon records how long it took to serve, from the start of Dot's code in the process (a `daemon_ready` event of
Dot itself, `{"seconds", "unclean"}`, item 2303). Its **Day by day** (item 2305) shows each day's numbers (item 2304, kept
as [Configuration](configuration.md) says) for the last 14 days in four groups (faster: until you see Dot's first words,
until a model writes its first word, a chat task from your message to its end, Dot's own wait between two steps, Dot's
start; smarter: the tasks the check found done, those you stopped, Retry, the times you stepped in, the questions tasks
left you; smoother: the times a task went round in circles, the steps that failed; cheaper: the model use per finished
task, the share the model reused from its earlier reading), each with today's value so far, its change since yesterday
in words (in the good or the bad colour by which way is better) and a bar a day, today's in the accent; the phone's
Speed shows the same (`dailyrules.js`, DotEngine's `DailyNumbers.swift`). They are read back with `GET /api/diagnostics/daily?days=N` (1 to 60): `days`, the
days asked for oldest first and today last, `today`, and `rows` with `day`, `name`, `dim`, `value` and `n`, the kept
rows of the days before today and today's as its events say so far. **Open source
licences** (`#/licences`,
item 371) shows the notices that come with the pages (the fonts, the icons, and the code taken from other projects,
whose copyright Dot keeps), the Python packages installed beside the daemon with the licence each one's metadata names
and a search, and the tools Dot uses (Google Chrome, Ollama, Node.js, Tailscale, OpenCode), each with where it is on
this Mac or that it is not, looked for on the PATH of the owner's shell (`GET /api/licences`).
Both pages, like the other pages under another (an agent's or a team's page, Handoffs, a service's page), have
their link back at their top in a wide window, with the sidebar beside them too (item 380): the sidebar names the list
they are under, not the page itself. On a phone the table of processes scrolls sideways in its box, its edge fading
while more lies to the right.

Settings › Appearance (⌥⌘A) holds the look of this browser. **Colour scheme** is three cards, each a miniature of Dot's
window drawn in the scheme it names: System (the default, split down the middle), Light and Dark; ⇧⌥⌘A steps through
them. **Themes** is one strip of cards that slides sideways (a mouse drags it, a touch and a trackpad scroll it, the
arrow keys, Home and End move from card to card; item 2325) with no scroll bar, running to the edges of its card: the
first card in sight lines up with the text above it, two and a half cards fit a phone, so the next one peeks past the
edge, and the strip opens with the theme in use second, the one before it first, as the phone's slider does. Each card
has a light and a dark orb, which share its width on a phone:
the card takes its theme for both schemes, an orb for its own scheme only (a sun or a moon marks the picks), so light
can wear one theme and dark another. Dot's two looks are **Neutral** (a plain, professional palette since item 1324: zinc greys, a true black page
in dark with the raised surfaces a hair lighter, a near-white page in light with white cards, one calm blue accent, the
same greys on a phone as on a Mac; the default)
and **Paper** (warm paper tones with a serif heading and a terracotta accent), whose serif voice follows the scheme it
is picked for; Dot's thirteen palettes are **Clean** (near-white, grey and a blue accent), **Rose** (blush whites and
a raspberry accent), **Grove**, **Ocean**, **Ember**, **Iris**, **Midnight**, **Nord**, **Solarized**, **Sepia**,
**Forest**, **Graphite** (Grok's neutral greys as OpenMausBot sampled them, white ink and a white action, item 870)
and **Contrast** (item 426; the names of all fifteen themes are taken, so a theme of your own cannot be saved under
one). A palette's colours are mapped onto Dot's tokens (the colour a palette paints its solid controls with
is Dot's accent) and held to the rule of the looks below: a text tier or an ink that would read under its ratio is moved
in lightness until it reads, and in dark a card lies a step above the page; a browser test measures every theme in both
schemes as the page paints it. The two picks are written on the page as `light-dark()` pairs (nothing when one look is
picked for both) and kept with the picks, so the first paint after a reload already wears them. Themes of your own join
the gallery: **Create theme** starts from the themes in use for light and dark, **Duplicate** (on a card, as Edit,
Export and Delete are on one of your own) copies any theme, **Export** saves one in the theme file format, and
**Delete** asks first and gives a scheme it was picked for back to Neutral. The editor takes a name and, for each scheme
the theme has, the **Background** and the **Accent** its palette is made from, as the theme generator makes one, and the
**Action** colour Dot paints its buttons, switches and send button with (the generator turns it away from the accent, so
Dot lets you set it); **Colour families** change one colour, and the ones made with it, at a time. The page wears the
palette while you change it. **Add theme** reads a file: a theme file (version 1, or the short form of a name, an
appearance, a canvas and an accent) or a VS Code colour theme, mapped onto a palette. The daemon keeps them, one theme
file each, in its home's `themes` folder (made with the first theme saved; 32 themes, 32 KB a file and 192 KB in all at
most), so every browser has them. A file put there by hand shows after a reload. Colour channels use ASCII digits.
If the daemon or the browser cannot read a theme, the gallery lists the file and the reason and the chat opens as
usual. A colour a theme leaves out is Rose's. **Interface**: **Contrast**, 50 to 200 % (100, the
theme's own, by default): under 100 the text tiers and the lines fade toward the page, over it they move toward black in
light and white in dark, the lines a quarter as far; **Chat width**, how wide the home and a conversation read
(Comfortable, 768 px, the default; Wide, 1152 px; Full). A conversation's column and the composer under it
share one width and stand exactly in the middle of the room, the same gap at the left and at the right: the space between
the sidebar and the window's right edge, or what the panel leaves when it is open (item 2903, which took back the right
offset of item 2860); a window narrower than the column gives it its full width. The Routine row and the new chat's box
stand on the same column. **Dot's messages** (items 2283 and 2997), In a bubble (the default), or Plain, on the chat's own ground
(`dot.messageStyle`); **Density**, how close the rows, cards and lists sit
(comfortable or compact); **Fold steps**, which starts groups collapsed by default; and the side panel, which follows
the theme picked for light until you set it yourself. **Motion**: **Panel animation**, how long the sidebar and
the side panel take to slide (0 to 400 ms, 200 by default; while the system reduces motion they never slide), and "Faces
that move" (below). **Type** (items 127, 331 and 1062): four faces, each with the same three settings, a family, a weight and a size, and a
line of preview, and the sidebar and the details panel with a family and a size. The families are the same for every face: its own (Default), System, Inter, Serif, Geist Mono, SF Mono, Menlo, or families typed, which go before the face's own so that no
glyph goes missing, and the answers and the message box may take the interface's or the code's; the weights are Light, Regular
(each face's own), Medium and Semibold. The **interface** (its own the system's, San Francisco on a Mac and an iPhone,
item 1057): its size is the body's on this device, every text size scaled with it, on a phone 12 to 20 px around 16 (item
347), as iOS's own, and elsewhere 13 to 17 px around 14; each device keeps its own. The **answers**, Dot's and your
messages (its own family the theme's, a serif in Paper): 12 to 24 px, a message's size scaled with the interface's until
set (a size kept stays when the interface's moves; set to the size it shows while it follows, it goes on following). The **message box** (its own the interface's): 12 to 24 px, the answers' size until set, whether the answers' is kept or follows the interface's (16 px at the interface's 14; item 2836, after item 2778 and 14 px of item 1324), so that the words typed and the words read are one size. The **sidebar** and the **details panel** (item 2778, each with a family and a size, kept per device, both following the interface's until set): the same families, and 12 to 20 px for the area's body, every size inside the area scaled with it by redeclaring the `--text-*` tokens and `--font` on `.sidebar` and `.inspector`. The type scale is one for the three areas, a role the same size wherever it is drawn: a message and the box it is typed in 16 px (`--message-size`), the first line of a row, in the sidebar and in the details panel, `--text-sm` (13), a section's label, the line under a row, an age and the foot of a message or an answer `--text-xs` (12), the interface's own text `--text-ui` (14); a phone's tokens are its own (13, 15, 16) and keep the roles. The **code** (its own Geist Mono): the
code blocks, files and changes, 10 to 18 px, 13 by default, and long lines of code wrapped (off: how a block of code
begins, its own switch wraps just that block). Then font smoothing (on), for every face. What a browser kept before item
1062 reads as what it is now: the answers' "Theme" is their own and "Interface" the interface's, and the message box's "The
code's" stays the code's. The choices are kept in the browser only, and
`boot.js` puts each of them on the page before the first paint, with the same rules (`appearance/rules.js`, a classic
script loaded before it) that put a choice on the page once it runs: one copy of each rule (item 1067). The palettes, the colour arithmetic, the orbs, the
contrast's mixing, the families typed, the theme generator, the theme file with its checks and the VS Code import are a
port of an MIT-licensed project to plain ES modules; its notice is `static/js/appearance/LICENSE`, and Dot is not
affiliated with that project. The looks are one visual system. Colour: every colour is a token of `themes.css` naming
its light and its dark value in one place; colour is for what waits for you (the warning's amber), what failed (red)
and what is unread (the dot), and a state that is fine (done, ready, connected, understood) wears the text's second
ink on a soft fill (`--fine` and `--fine-weak`, item 839: they were green), while green stays where it is a
convention of the data (a diff's additions, a string in code, a trade that rose); surfaces step up by lightness (page,
raised sidebar and cards, then the fills a hover and a selected row take) rather
than by shadow in dark; borders are white at 8% in dark and black at 9% in light so they sit on every surface; the text tiers are
measured against every surface by a unit test (4.5:1 for all four tiers, the muted and the faint ones too, item
1205; the sidebar's group labels are set in the muted one); the amber of Dot's
face stays on the face (`--brand`), and the owner's messages sit on a raised grey surface, not a yellow bubble. Type: the system's face for the interface and the answers (item 1057; Inter, served from Dot's own
origin with Geist Mono, a choice), Geist Mono for code and identifiers (`server/assets/fonts`, SIL Open Font License); on a
phone an answer's text is 16 on 22 px (item 1057, 17 on 26 before); a dense scale (item 1324): two sizes for
metadata (10/14 and 11/14, `--text-3xs` and `--text-2xs`: an age, a count, a shortcut) and seven sizes each with its
line-height (12/16 badges and chips, 13/18 meta and hints, 14/20 the interface, 14/22 prose and the composer, 16/24
section titles, 18/26 page titles, 24/30 the greeting), three weights (400 text, 500 labels and names, 600 titles), tabular numerals throughout; a unit
test refuses any size, weight, line-height or family in the sheets that is not one of these tokens. Surfaces: a box of the
pages (a card, a settings' group, a tile) has no frame of its own: in light a white card on the grey page, a step apart
as the phone groups them (item 2313), on a 24 px corner (`--radius-section`, the phone's, item 2314) with no line around
it and none between its rows, and the High contrast theme and the contrast setting draw the line again; a box within a box is a soft fill; a card holds 16 px of room (the compact density
keeps 12); only what floats casts a shadow (menus, dialogs, sheets and the panel of questions that takes the composer's place; the composer itself is a hairline box and casts none; a menu's rows are 28 px tall and its
icons of a 2 stroke against the interface's 2.25, item 2997); the radii are a 0.5 rem scale, one token for each kind of box
(`--radius-*` in `app.css`), and what is fully round takes `--radius-pill`, which is the one place that says what that is;
the open row of the sidebar and the open tab of Settings are a flat tint of the ink, the row's name a step bolder; a
chat's name in the sidebar is cut with an ellipsis where they run out of room; motion has one calm easing
(`cubic-bezier(0.4, 0, 0.2, 1)`, no overshoot): a menu opens from 98 %, a sheet rises 16 px in 200 ms and a message you just sent
180 ms, all still under reduced motion but for a fade; bold in an answer is 600 and its paragraphs wrap with no lone
last word (`text-wrap: pretty`); section labels are sentence case; the facts of a row are spans a gap apart rather than one dotted
string; an empty page or list stands a mark in a 36 px rounded square, a title and one line that says what brings something there,
in the middle of its place (item 407); a chat is drawn as a messaging app draws one (item 832): your messages on one raised
surface (`--msg-me`, one step off the page: lighter in dark, a shade darker in light, item 1324) on a 20 px corner (`--radius-bubble`, the phone's, item 2315) with 8 by 12 px
of room, two of yours in a row on a touch screen joined at a 4 px corner, and what Dot and its agents say, the
answer and the lines along the way, in a quiet bubble of their own beside the face (`--msg-agent`, the card tone since
item 2315, the same corner and room as yours, as wide as its words up to the column; a quiet note on the way, which reads as a note in a log, keeps no
fill), on every width and in the iPhone app alike (item 2122, the owner's ask of 2026-11-28; items 854 and 1335 had
these words on no fill before); the steps, the cards and the pages stand outside a bubble; a message a routine sent (a schedule's or a watcher's
run, item 2021) is the one box you did not write: one compact row on the same surface, a pill closed, with the
calendar-clock mark, "Routine", the routine's title cut at its end and a chevron that unfolds its whole message; the group of the steps of a turn is one quiet line, its words
in the muted ink with the small icon and the time, a chevron at its end; the
line under an answer that ended well and under your message shows where the pointer rests or the focus is (a reaction
that stands, a failure and a stop stay in sight; a screen with no pointer to rest shows only the reactions that stand,
and the rest in the sheet a hold of the message opens, item 1064), an answer that
ended well says no word for it ("Finished" went), a file a message names is a chip of its name (its path in the chip's
title and in a copy of the message), and what a run changed is in the side panel's Changes section, not under the answer
(item 841). Controls:
buttons, inputs and selects 32 px tall on an 8 px corner (28 for the small ones, 36 for the large:
`--control-h`, `--control-h-sm`, `--control-h-lg`; on a phone what is tapped takes `--touch-target`, 36 px, and an icon
button a ring that makes the 44 a finger hits; item 1325): a button is a hairline frame on a tint of the ink, a step
darker under the pointer (the first of a page in the accent blue, a quiet one with no fill and no frame, a destructive
one in red), and an input or a select keeps its hairline on a field ground a hair over its surface in dark; a field in
focus takes the accent's border and a ring of 3 px at a quarter of it, a button the 2 px ring; a switch is a plain
toggle, 32 by 18 px with a 14 px knob, on a phone too; checkboxes take the accent; scrollbars are thin (6 px), a thumb
of the ink at a small alpha on no track, wherever a pointer scrolls; badges sit on a 6 px corner; a toast is a raised
surface with a hairline, red on a tint when it is an error, no longer the inverted slab; a select with its
own drawn chevron, a range on a hairline track filled with the accent up to its value under the switch's knob, field
labels on the interface line and hints on the small one, the composer's menus (an icon, the value, a chevron;
no ground at rest, a tint under the pointer) that open a panel above them, the providers'
marks served from `static/icons/providers/` with their licences, table rows 40 px with their content on the middle;
`#/controls` shows every control on one page for checking a look. Faces: every actor is a character (below); an agent
wears the look you choose, Dot its own (Settings › General), and an actor without one (a delegated run, a
schedule) the shape and colour its id's hue gives it, one of eight, so it keeps its face in the sidebar, the lists, the
rows of a chat and the bar of its own page. Characters: the animated faces (`static/js/character/`) are a port of bloub
(github.com/jeremy-prt/bloub, MIT, Jérémy Perret) to plain ES modules, one filled shape with two eyes that are holes in
it, in eight shapes, sixteen expressions, twelve colours (the theme's `--character-*` tokens) and fourteen animations;
bloub recreates the behaviour of x.ai's bot avatar as an exercise and is affiliated with nobody, and neither is Dot: the
licence covers the code, not the design it imitates (`static/js/character/LICENSE`). One loop drives every moving
character on the page, each at 30 frames a second whatever the screen's rate (item 2321), and stops while the page is
away (its window not the one in front, or out of sight, item 662); a moving face out of sight on a page in front
(scrolled away, in a part not shown) is not drawn, nor its motion run, until it is back (item 2321);
under reduced motion, or with "Faces that move" off in Settings › Appearance, each shows one still frame (while the
system reduces motion the switch says so, and where that is turned off). A still character follows a change of its shape
or expression at once. Two characters move: an agent's face on its page and the look editor's preview; every other face is a still
frame. One moving face costs about a millisecond of main-thread time a frame (`tests/smoke/test_character_cost.py` reads
it from Chrome's performance metrics and caps it). `#/controls` shows every shape, expression, colour and animation.
Space: every gap, padding and margin sits on one rhythm of 8 px (4 for the smallest, a 2 px hairline token for what sits
a breath apart; a unit test checks it); the sidebar is a hair lighter than the page in dark and darker in light, with no line between them, has no
dividers between its groups, its labels are the lightest ink that reads, a chat's last activity sits at the right of its
row in figures of one width ("5m", "3h", "2d") and its open row is a flat tint of the ink (item 1205); the top bar's
pills show a border only when they count something; a card's head is lighter than its body; a folded step of the
timeline is one line whose duration shows on hover. Motion: three durations (120, 160 and 240 ms), the rise of a message
sent (180 ms) and of a sheet (200 ms), and one calm easing for what changes (`cubic-bezier(0.4, 0, 0.2, 1)`, no overshoot,
item 1324), and the rhythms of what repeats (the face's breath and pulse, a blink, a spin); a unit test holds every
transition and animation to them. The face breathes slowly at rest and pulses while a run works; cards, rows, the slash
menu and the toasts fade in, and a menu of actions opens from 98 %; a state badge cross-fades. Under the system's reduced-motion setting every transform goes
(the breath, the pulse, the spinners, the ring of a working run's dot, the drawer's slide) and the fades stay, so a
state change is still seen. What repeats without end stands still while Dot's window is not the one in front or is out
of sight, and moves again once it is (item 662: the page marks itself away, and every endless animation takes its play
state from `--endless`), and it changes only what the compositor draws, opacity and transform, so a page at rest costs
next to nothing (item 645): the loop mark's glow, a shadow that changed, was drawn again on every frame and kept a third
of a core at work in Dot.app with three loops in the sidebar. A unit test holds every endless animation to it, and names
the few that still redraw while something works in front of you: the ring of the microphone while it listens and of the
plan's step at work, and the light over the words of a thought being written (a chat being opened has three dots that
rise and fade, item 643). Dot's mark is a ball of black with the character's eyes in white and a faint white hairline
round it (item 1081: flat, as the phone's icon, the owner's ask that the new mark be everywhere; item 642's ball of
obsidian with eyes of gold before it), the o of the wordmark "dot" between a d and a t drawn in one line
(`static/index.html`); the menu bar's icons are drawn from it (`desktop/icons/render.py`), and the
wordmark heads the sign-in card. The icons of an app are the app icon of item 2970 (below), the web app's, the home
screen's, the iPhone app's and, on the macOS tile, the desktop app's alike. A window
that opens the UI plays the opening once: the d and the t hop up, the dot drops in with its eyes shut, bounces twice,
opens its eyes and blinks, and the page shows through, 1.3 s in all; a click or a key cuts it short, it takes no
pointer, and it plays neither on a reload nor under reduced motion. The look, the scheme and the density you chose are
put on the page by a small script in the document's head before the first paint, so a held dark scheme never flashes
light on the way in; a screenshot tour (`tests/smoke/test_tour.py`) photographs every page in both schemes at 1280 and
390 for reading by eye.

While you are elsewhere, the tab title counts the approvals that wait: `(2) Chat · Dot`. Settings › General ›
Notifications adds desktop notifications (off until you switch them on; the browser asks for its permission on that
click): Dot says when it asks for an approval, a question or your help, and when it leaves you a question that a run
could not wait for (a `yolo` or scheduled run goes on without the answer). Task end notices say when the task
succeeded, failed or the goal check found it blocked. A stopped task and sub-run ends stay quiet. Task notices use
fixed copy and open the chat for details. A schedule's run is told at its own notification level, as described in
[Memory and schedules](memory-and-schedules.md). Dot also tells when a schedule misses or skips a firing (skipped for
a task still going, the emergency stop or a paused bot, overdue, its run could not start or the firing itself failed;
told once while the reason stays the same); when a repeating schedule is switched off because its runs failed so many
times in a row (five by default, items 458 and 3522, once, naming it and how to switch it back on), neither of them at
the schedule's level "never" (item 3732); and when Dot has something to tell you on its own: the first line of the
morning brief (item 570) and what a watcher tells (item 571; see [Dot comes to you](proactive.md)). It says nothing
while you are looking at that run: its page open, the tab visible and the window active. On another page, in a
background tab or in an inactive window you are told; "Tell me even when I am looking" under the same setting turns
the rule off. Clicking a notification opens what it tells of. The tab's icon is the app icon chosen in Settings ›
Appearance (item 2970) with a spot for the state of the whole of Dot in its corner (Dot's own colour while something
waits for you, amber while a run is active, none otherwise), and a notification carries the same app icon.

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
full, would start a server that refuses every request, its own client's too: item 561). Every request must carry
a path without a `.` or `..` segment (`..%2F`, as a browser sends it, reads as one; item 419), a `Host` of the loopback
address or a name of `[server] reach` and, when it has one, an `Origin` of the server itself; every call under `/api`
except `/api/health`, `/api/proof` and `/api/phone/pair` needs the bearer token in `<home>/api-token` (mode 0600), or
the key of a paired phone that is still listed (item 670, [Dot on the phone](phone.md)), which pairing codes and the
paired phones' routes do not take (403). A request's body is read whole only within its limit, after the guard let it
through: 4 KB on what it lets through without a token (the three routes, the pages and the files), 32 MB on every route
that needs the token or a phone's key (an attachment of 20 MB in base64); a longer one, declared
or streamed, is answered 413 and read no further (item 942). A body read whole has 10 seconds, and one more for every
16 KB that has come (item 3680): a photo from a phone on a slow link arrives, while one that trickles in slower than that
is answered 408 with `Connection: close`, and no more of it is read. The
daemon serves at most 256 connections at once; a request past that is answered 503 (`Service Unavailable`) and its
connection closed, while a phone's long-lived event streams keep their place and are not cut. The one route that takes a
file as its raw body, `PUT /api/attachments/stream`, is not read whole: a declared length over 200 MiB is answered 413 at
once, and the route counts the rest as it writes it (item 1933). A page a run showed
(`/pages/<id>`) needs none: its id cannot be guessed, and it is served sandboxed (see [Tools](runs.md#tools)). `dotx url` puts
the token in the fragment of the address (`#token=…`), so it never reaches the server or a log; the page keeps it for its
tab at once, before its words load (item 2349), and in the browser's local storage once the daemon proves it (item 559),
and removes it from the address bar. A page that cannot sign in says why: a token the daemon
does not take is asked for again, a daemon that does not answer is to be started, and one that answered with an error is
running, and the page shows that error. Pages are served with a strict content security policy and no CORS headers.

The token goes only to the daemon. Before `dotx open`, `dotx url` and `dotx service permissions` hand it over, and
before each request of the page and each poll of the desktop shell that carries it, the client sends a fresh nonce to
`GET /api/proof` and checks the answer: an HMAC-SHA256 of the nonce keyed with the token, which only a holder of the
token can give. A program that took the port while the daemon was down cannot, so it is sent nothing: the command stops
and names the one that shows what listens on the port, the page asks for the token again, and the menu bar item says
that something else answers at the daemon's address. What the check cannot cover is a page that such a program served at
that address: it reads what the browser keeps for the address, the token among it.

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
  off, and the daemon's next start resumes them as `[agent] resume` says: with the default `safe`, a run of the pages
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
  (`POST /api/runs/{id}/stuck`: "A task makes no progress", with its page; `watchdog_run_stuck`). A run inside a call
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
  desktop, the messaging apps); a tap opens the line. It calls no model, and `dotx health` prints the same report
  without keeping or telling it. After an update, the first start of the service on new code (the commit of the checkout
  Dot runs from, or its version; a daemon started by hand or by a test is no service and checks nothing) runs the
  doctor's checks (those of Settings › Diagnostics: all of `dotx doctor` but its throwaway start of Chrome; checks that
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
  (item 815): a plugin scout check (scheduled or started with Look now) and an update of a program Dot runs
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
  once the daemon restarted (or the job ended); `GET /api/status` gives it as `restart_pending`, Settings › System shows
  it as one line, "Restart", and `dotx service status` names the run it waits for. The run that asked is counted as any
  other run: restarting under it would cut it off at its last step. After half an hour the daemon tells the owner once,
  as it tells them anything (the phone, the desktop, the messaging apps), which run holds the restart, by its goal
  and id, or that it waits for background work. When the 2 hours of runs at work (or 3 of background work)
  are over the job gives up as before, with its banner ("Dot was not restarted yet": Dot restarts by itself the next
  time it is idle), and keeps the flag (`gave_up`); it then goes on waiting, with no time limit but a week
  (`restart_when_idle_second_chance_ended`), for a moment in which no run works (a run blocked on the owner works) and no
  background work is under way, and restarts the daemon once then. Nothing is stopped meanwhile: schedules and
  channels start their runs as ever, and no run is ended for the restart. A flag older than the daemon that reads it
  (a restart by hand, the watchdog's) is none. The list is written to a new file made in Dot's home
  and put in place in one step, and the one that was there is read without following a link or waiting for a FIFO (a
  command of a run may leave either in Dot's home, and the upgrade of the desktop app, item 575, asks for this restart
  at every update). The phone asks the same way (item 3367): `POST /api/system/restart/when-idle` loads the same job through the same decision and answers whether one waits, whether one was on its way already, and what the command tells; `GET /api/system/restart/when-idle` reads back whether one waits. A daemon run by hand is refused as restart now is, and no service is the command's refusal. Asking while one is on its way changes nothing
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
  are missing) and signs it ad hoc; given a program built and signed already (`--launcher PATH`, or `DOT_APP_LAUNCHER`:
  the desktop app carries one, item 575) it copies that in place of the clang build, so that the Tools are not needed,
  and signs the app ad hoc the same, and `DOT_APP_TOOLS` names a folder (the app's `rg` and `uv`) that the job's `PATH`
  begins with. Only the desktop app's own steps set those two variables, so `dotx service install` (and `dotx setup`,
  which installs the service) typed in a terminal on an install of the app, as the README tells, finds both in Dot's
  home: the folder is `runtime/app-tools` when it is there, and the program is the one the app was made from, which
  Dot.app keeps (`Contents/Resources/launcher.program`, with its hash) and makes the app again from when its Info.plist
  has changed; so nothing asks for Homebrew's ripgrep or for Xcode's tools. A program that changed is the desktop app's
  to bring, with `--launcher`; an app that keeps none (one built with clang) is built with clang as before, and when
  clang is missing the error names the desktop app's program as the way. macOS knows such an app by the hash of its
  code, so the app is built again only when its source or its Info.plist change (an app made from a prebuilt program
  is not made from this package's source, so a change of it alone leaves that app as it is); otherwise it stays as it
  is, with what you granted it. A run's commands cannot
  change it: the sandbox closes `Dot.app` and the folder it is built in to their writes (item 561, see
  [Safety](safety.md#safety)). It is not the desktop
  shell's window app (`desktop/`, `dev.dot.desktop`), which also bears the name. Moving from the Python job, grant the
  permissions to Dot once; the `python3.13` rows in System Settings can go. Settings › System in the
  web UI reports what the daemon itself has, and `dotx desktop check` what your terminal has.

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
  recording. Settings › System › **Permissions** in the web UI does the same from the page (item 409): the three
  permissions as macOS reports them for the daemon (`GET /api/desktop/permissions`, no dialog), **Ask macOS** (`POST`,
  which also puts the program in the panes' lists), **Open** for the pane of each permission missing (`POST
  /api/desktop/permissions/open`), and, when the daemon is the service's own process (launchd's job runs Dot.app's
  launcher, the daemon's parent), **Restart Dot** (`POST /api/system/restart`): the daemon stops with an exit launchd
  does not count as clean, so the job starts it again, with what was granted meanwhile; a daemon run by hand is refused
  the restart, and so is one when launchd cannot be asked. The Snapshots page offers the Accessibility pane the same
  way. Each section of Settings › System folds (item 411), as the reader leaves it in this browser (the health checks and
  **Details** start shut, item 625); the Permissions fold
  says what is missing beside its title. Measured through the service with all three granted: the model opened the
  fixture app, typed a name, pressed a button twice and ticked a checkbox in 4 steps and 13 seconds.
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
| `GET /providers/custom`, `PUT\|DELETE /providers/custom/{name}`, `POST /providers/custom/test`, `POST /providers/custom/docs` (`{"url": …}`) | the custom providers (item 1949, [Models](models.md#custom-providers)): list them with whether each key is set; add or change one (`base_url`, `protocol`, `needs_key`, `headers`, `models`, `list_models`), kept in `config.toml` and served from the next call, its key named `DOT_CUSTOM_<NAME>_API_KEY` and saved through `POST /keys/{name}`; remove one no setting names a model of, and the key Settings saved for it; one small real call with a key typed and kept nowhere; fields proposed from a documentation page, nothing saved. A phone's key may only list them (403) |
| `PUT /agent/resume` (`{"resume": "safe"}`)                                     | whether the daemon's next start resumes the runs it cut off (`"safe"` or `"off"`), kept in `config.toml` |
| `GET\|PUT /shell/sandbox` (`{"sandbox": false}`)                                | whether the commands of a run you started outside yolo start in the macOS sandbox, from the next one on, kept in `config.toml` (422 when the sandbox does not start); a run nobody started keeps it whatever this says while `[shell] sandbox_unattended` holds (item 2016) |
| `GET /runs`, `POST /runs`, `GET /runs/{id}`, `GET /runs/{id}/events`            | list, start and read runs; `POST /runs` with `source: "cli"` is how `dotx run` hands its run to the daemon (`"review"` for `dotx run --review`, kept under Code reviews; a run of the pages has `"ui"`, the default), with `loop` (`"30m"`) makes the goal a loop of the run's chat too (item 400), with `team_id` opens a chat with one of your teams (item 610); `/events` and a run's stream leave out the loop's snapshots (`loop_state`), which only the loop reads back (item 1170) and of which a run keeps only its newest (item 2272: each write takes the older ones out of the store; kept, they were 78 % of all event bytes); `/events?tail=N` (1 to 2000) reads a run's newest N events instead of the ones after `after`, oldest first, and says it knew `tail` with the header `X-Dot-Events-Tail: N` (item 1370: a client that was away through a long run reads the end of it; one that finds no header is talking to a daemon that ignores `tail`) |
| `GET /runs/{id}/stream?after=N`, `GET /stream`                                  | live events of a run with its sub-runs. A stored read (`stored=true`, item 734) includes any draft outcomes recorded after the run ended. The global stream follows the lifecycle of all runs |
| `POST /runs/{id}/steer`, `POST /runs/{id}/cancel`                               | message a running run; stop it (a `dotx` command's run: the command is asked to stop it; a run still being launched is waited for first, item 2716) |
| `POST /runs/{id}/btw` (`{"text": …}`)                                           | a side question, answered without the run seeing it          |
| `GET\|POST /runs/{id}/messages/{message}/reactions`, `DELETE /runs/{id}/messages/{message}/reactions/{reaction}` | the reactions on a message of Dot's (item 586; `message` is `answer` or `step-<n>`, `n` written as the number it is, from 1: `step-01` and `step-0` are 422, so that a message has one key; item 612): list them; put one on (`{"reaction": "good"}`, one of `good`, `love`, `wrong`, `again`, `remember`, `explain`, `hold`) and do what it says, 201, or 200 when it was there (the reply has `reactions`, `effect`, `said` and `run_id`; 404 for no run or a step it did not say, 422 for a message with no words, for the answer of a run that works, or for a 📌 on a message that holds a secret); take one back |
| `GET /threads/{id}/reactions`                                                   | the reactions that stand on the messages of a chat's runs (404 for no chat) |
| `GET\|POST /reactions/settings` (`{"key": "wrong", "value": "feedback"}`)        | the switch of the follow-ups and what each reaction does after a run, as they stand; change one, live and kept in `config.toml` under `[reactions]` (`follow_ups` takes true or false, the others `follow_up` or `feedback`: 422 for a pair that does not fit) |
| `GET /runs/{id}/recap`, `POST /runs/{id}/recap` (`{"force": …}`)                | the run's recap and whether one is due; one written when it is due, or whether or not with `force` (item 536) |
| `GET /web/search`, `PUT /web/search/order` (`{"order": ["tavily", …]}`)         | the engines of `web_search` in their order, each ready or what it lacks; a new order, kept as `[web] search_order` (item 657) |
| `POST\|DELETE /web/search/keys/{engine}` (`{"value": …}`)                       | save or remove a search API's key in Dot's `.env`; the page sees its last characters only (item 657) |
| `POST /web/search/try/{engine}`                                                 | ask one engine one search, and say a few titles or why it failed (item 657) |
| `GET /system/stats` | the Mac's processor load (`cpu_percent`, tick delta since the previous reading, or over a fresh 100 ms window when there is none or it is older than 10 s; two readings with no processor time between them answer an error, never a repeated or invented figure), memory (`memory_used_bytes`, `memory_total_bytes`) and the disk Dot's home is on (`disk_free_bytes`, `disk_total_bytes`, `volume`: its name, never a path) for the details panel's Mac at a glance (item 2834, direct libSystem calls in item 2980); read only, directly via `libSystem.B.dylib` (`host_statistics`, `host_statistics64`, `host_page_size`, `sysctlbyname`) and `shutil.disk_usage`, kept for two seconds so that several viewers cost one reading; a paired phone's key reads it too |
| `GET /system/backups` | the Mac's copies of the database as `dotx backup list` lists them (item 3389): `state` (`ok`, `none` when no copy exists yet, or `unreadable` with a typed `problem` when the folder cannot be read, never a 500), `last_made_at` (when the last copy named before now was made, or `null`), `kept` (every copy kept, or `null` when unreadable), `copies` (each shown copy's `name`, `made_at` and `size`, newest first, at most ten) and `recovery` (the directions saying restoring is done on the Mac, with `dotx service uninstall` and `dotx service install`); names and times only, no path, no file contents and no environment; read only, nothing destructive, and a paired phone's key reads it too |
| `GET /updates`, `POST /updates/check` | where each program Dot updates and each package it pins stands (item 3406): `app_version` (Dot's own version), `checked_at` (when they were last checked, or `null`), `policy` (the updater's `[updates]` `auto`, `time` and `skip`, read only), `programs` (each one's `id`, `name`, `installed`, `newest`, check `state`, `pending`, the doctor row's `detail`, and its last update), `pinned` (each package's `name`, `used_by`, `pinned`, `newest`, `pending` and `why`), `rows` (the doctor's rows), `mac_handoff` (what the owner does on the Mac to install, as the doctor row words it, with `dotx updates`) and `problem` (a stored state that cannot be read, typed, never a 500); the program pins, the updater schedule and the app's version are separate fields, never one number. The GET reads the stored state and asks no registry; the POST makes the fresh check `dotx updates` makes, through the same code and in the environment of the programs Dot starts for itself (no secret of the login shell, item 3840), installs nothing and writes nothing, and answers the same view. No install, rollback or policy edit from the phone; a paired phone's key reads and checks too |
| `GET /system/service` | the Mac's service status as `dotx service status` reads launchd (item 3377): installed or not, the job's state and last exit, whether this daemon is the service's process, the watchdog's state, and whether a restart waits; names and states only, no path, environment or command line; a launchd that cannot be asked answers `unknown` with the reason; a paired phone's key reads it too |
| `GET /diagnostics/health` | the rolling 24-hour health summary read now from the store (read-only) and `dotx.log` as `dotx health` reads them (item 3395): `read_at`, task counts (`started`, `done`, `failed`), `tool_calls`, `tool_errors`, `schedule_failures`, `skipping_schedules`, `stalls`, `stuck`, `unclean_starts`, `watchdog_restarts`, `log_errors`, `outliers` and `worse_count` against the 24 hours before; counts only (all failed schedule runs and token outliers in the window; all enabled schedules currently skipping), no task goals or paths; `memory_store` gives note counts and logical text bytes by kind, correction-audit counts and logical key/value bytes, and a warning at 3,072 correction receipts or 2 MiB of audit data (item 3622); read only, and a paired phone's key reads it too |
| `GET /runs/{id}/chat-context`                                                   | the tool calls of the chat's turns before the run that succeeded, for the side panel's context (item 650) |
| `POST /teach`, `GET\|DELETE /teach/{thread_id}`, `POST /teach/{thread_id}/stop`, `/draft`, `/save`, `GET /teach/{thread_id}/screencast` | a task the owner shows Dot once: start the recording of the chat's tab, the steps as they come, stop it, the main model's draft of the skill, the saving of it (`{"skill": …}`), the discarding, and the tab's frames while it goes on (item 423) |
| `POST /runs/{id}/loop` (`{"every": "30m", "text": …}`)                         | a loop of the run's chat (item 281): a schedule of the chat, returned |
| `GET\|POST\|PUT /threads/{id}/queue`, `POST /threads/{id}/queue/resume`         | a chat's queue (`held`, `messages`); queue a message (`text` and the choices of `POST /runs`; 409 for a chat with no run yet or the thread of a delegated run; with `"steer": true`, item 2441, what the router leaves in the chat goes into its run at work, `steered_run_id` in the answer); reorder it (`{"ids": […]}`, each once); resume a held one, also in a chat with no run left |
| `PATCH\|DELETE /queue/{id}` (`{"text": …}`), `POST /queue/{id}/steer`            | edit or take out a queued message, its files too when `attachments` names them (item 376; left out, they stay); send it to the run at work now (409 with none); 409 while its run is starting; each answers with the queue, each message's `files` named |
| `POST /queue/{id}/now`                                                            | start a queued message as its chat's next run now (item 2106): the run at work there stops and the message starts in its place, the rest of the queue after it; with none at work it starts at once, a stop's or a crash's hold let go, also in a chat with no run left; 409 for a run a `dotx` command drives or one still starting; answers with the queue |
| `POST /attachments` (`{"name", "media_type", "data_b64"}`)                      | keep a file for a message; `POST /runs` and `steer` name it in `attachments` |
| `PUT /attachments/stream?name=…&media_type=…` (the file as the raw body)         | the same for a video, a sound or a large file (item 1933): the body is written to disk in chunks as it arrives, never held whole in memory, up to 200 MiB for a video or a sound and 20 MiB for any other file (422 past it); a body that is cut or refused leaves no file. Answers as `POST /attachments` does |
| `GET /attachments/{id}/image`                                                  | the picture of an image kept for a message (item 376), for its small chip in the box that edits a queued message |
| `GET /attachments/{id}/media`                                                  | a video or a sound kept for a message, served in ranges (`Range` → 206) as the type its name says, for the phone's chat to play it (item 1992); 422 for any other kind of file |
| `GET /attachments/{id}/download`                                               | any file kept for a message, whatever its kind, as a download (`application/octet-stream` with its name), for the phone's composer after Edit from here or a Retry that could not send (item 3535); 404 for an unknown id or a missing file, 422 for a kept path outside the folders the previews may read |
| `GET /threads?limit=N`, `DELETE /threads` (`{"ids": […]}`)                      | the chats, the pinned first, then newest activity first, each with the face it wears (`actor_id`), the team it is with (`team`, item 610), its last line (`last_message`, `last_role`) and its loop (`loop_cron`, `loop_next_at`, item 580); delete some with their runs (409 with the ids while one has a run under way) |
| `PATCH /threads/{id}` (`{"title": …, "pinned": …, "seen": …, "hidden": …, "choices": …}`)   | name a chat, pin it, mark it seen or unseen, hide it from the lists or bring it back (item 2465: `hidden_at` in the list, its revision moved; nothing else of it changes), or keep the choices its next follow-up starts with (`mode`, `model`, `effort`, `approvals`, `goal_mode`; `GET /runs/{id}` has them as `choices`); one at least (204; 404 for no chat); a chat's `unread` is in the list |
| `POST /threads/{id}/branch` (`{"run_id": …, "key": …}`)                        | **New chat from here** (item 2864): a chat of its own with the same bot or team and composer choices, seeded with this chat's turns up to and including the finished answer `run_id` (their words, files and the messages the owner sent into them, at no cost, and the history the model reads up to there). No step, page, ask, queued message, draft or reaction is copied, a provider's session starts afresh, and what the copied turns read from content third parties can author marks the new chat as a lane's is marked. The source is only read. 201 with `{"thread_id", "run_id" (the new chat's newest run, which the pages open it by), "title", "source_thread_id", "source_run_id", "runs", "created"}`; the same `key` (as `POST /runs`) for the same answer answers 200 with the chat it made; 404 for no chat or answer, 409 for an answer still being written, 422 for a lane or an unfinished answer. `GET /threads/{id}/view` names where such a chat came from in `branched_from` (`{"thread_id", "title", "run_id"}`), and `GET /threads/{id}/branched-from` answers the same alone (`null` for any other chat; 404 for no chat) |
| `GET /threads/{id}/helpers?limit=N`                                            | the runs a chat's runs delegated, newest first (the side panel's Lineage; 404 for no chat) |
| `GET /threads/view`, `GET /threads/{id}/view?tail=&before=`, `GET /threads/stream`, `GET /threads/{id}/stream?cursors=` | the chats and one chat at their revisions, and their event streams, for the phone (item 1686; the contract is in [Dot on the phone](phone.md#a-chat-kept-in-sync-views-revisions-and-streams-item-1686)) |
| `GET /threads/{id}/terminals`                                                  | the chat's terminal sessions: command, background or not, start, end and exit status (404 for no chat) |
| `DELETE /threads/{id}/terminals/{session}`                                     | ends a session's program and what it started; the chat is told nothing (404 for no such session) |
| `GET /approvals`, `GET /approvals/{id}`, `POST /approvals/{id}/decision`      | pending approvals; one as stored; answer one (`by`: `"ui"`, the default, or `"cli"` for the terminal of a `dotx run` whose run the daemon drives) |
| `POST /approvals/{id}/secret` (`{"value": …}` or `{"answers": [{"name", "value"}]}`) | give the secret a card of severity `secret` asks for (item 857), or every field of a card of several at once (item 2040: one write, all or none; a file's field takes a PEM key up to 16384 characters; `{"value"}` on a card of several is a 422 that says to update the app): held for its chat's commands for 24 hours, the card answered with no note; a value refused is a 422 whose `context.reason` says why (`empty`, `too_short` under 4 characters, `too_long`, `not_one_line`, `not_pem`; item 3782), the card stays open, and the run's `ask_secret` names the last refusal if the card ends without a value; `/decision` refuses to approve such a card (422), and this route refuses a card that is no secret's or no longer open |
| `GET\|POST /rules`, `PATCH\|DELETE /rules/{id}`                                 | custom policy rules; each of `GET`'s names in `never_decided_by` the earlier rule that fits every action it fits, or null (item 449) |
| `POST /rules/{id}/move` (`{"direction": "up"\|"down"}`)                        | moves a rule one place in the order and numbers the rules 1 to n; answers the list (422 past either end, 404 for no rule) |
| `POST /rules/draft` (`{"sentence": …}`)                                         | a rule drafted from your words, not kept (422 with the model's reason when the words make no rule) |
| `GET /rules/usage?days=` (1–90)                                                  | how each enabled rule was used on the steps of the last days, with today's rules: the steps it fits and decides, those in yolo runs or settled before any rule, the earlier rules that decide first; writes nothing (item 473; 422 without days or past 90) |
| `POST /rules/preview` (`{"behavior", "tool_glob", "match_regex", "days": 1–90}`) | what the rule would have done on the steps of the last days, before it is added; writes nothing (item 469; 422 for a pattern that is not one) |
| `GET /memories` (`order`: `changed`, `used`, `most_used` or `least_used`), `GET /memories/search`, `POST /memories`, `GET\|PATCH\|DELETE /memories/{id}` | notes; a page of them says since when each that rests does (`rested`); `DELETE` moves a note to the trash (item 584) |
| `GET\|PUT /memories/embeddings` (`{"embed_enabled": true\|false}`) | `[memory] embed_enabled` as `config.toml` holds it, whether this running daemon embeds notes now (`active`), and whether a restart is needed (`restart_needed`) (item 3398); stored notes and vectors stay untouched, and a paired phone's key reads and switches it |
| `PUT /memories/{id}/pin` (`{"pinned": true}`), `POST /memories/{id}/unmerge` | pin a note, so that it never rests (a resting one wakes), or take the pin off; take back the merge that made a note: its sources wake apart and it goes to the trash (422 for a note no merge made) (item 584) |
| `GET /memories/proposals`, `POST /memories/proposals/forget` and `/keep` (`{"ids": […]}`) | the notes that rested for `[memory] forget_after_days`, the longest first; forget or keep the notes of the ids the page showed, the ones not proposed any more left as they are and named in `skipped` (item 584) |
| `GET /memories/trash`, `POST /memories/trash/{id}/restore`, `DELETE /memories/trash/{id}` | the notes you forgot, the newest 200 first (`total` says how many there are), each with when it is deleted for good; bring one back awake; delete one for good (404 for one that is not in the trash) (item 584) |
| `GET /skills/learned`, `DELETE /skills/learned/{name}`, `PUT /skills/learned/{name}` (`{"shared": true}`) | the skills Dot learned, active first, each saying whether it rests and why, is pinned, taught or marked, its version and when a run last read it, with `rest_days`; drop one (the owner's alone); offer an agent's to every run (item 94) |
| `GET /skills/learned/{name}/versions`, `POST /skills/learned/{name}/restore` (`{"version": 2}`) | the versions of a skill, the oldest first, each with how it was made and what its file says; put one back as a new version of its own (404 for one with no file, 422 for the one the skill has now) (item 585) |
| `PUT /skills/learned/{name}/pin` (`{"pinned": true}`), `POST /skills/learned/{name}/rest`, `POST /skills/learned/{name}/wake` | pin a skill so that it never rests (one that rests wakes) or take the pin off; put one to rest by hand; wake one (item 585) |
| `GET /drafts/{id}`, `POST /drafts/{id}/send\|discard`                          | a draft a run wrote; send it with its words, or discard it (item 314) |
| `GET /drafts?limit=` | the drafts that wait for you, the newest first: none sent or discarded yet, or whose last send failed (`limit` 1-200, 50 by default; item 1825) |
| `GET\|POST /schedules`, `GET\|PATCH /schedules/{id}`, `POST /schedules/{id}/enable\|disable`, `DELETE /schedules/{id}` | schedules (`PATCH` takes the whole schedule; `POST` with `"enabled": false` adds one switched off, its time checked but not the room for one more switched on, which switching it on checks, item 464) |
| `GET /threads/{id}/automations` | the schedules of a chat, its own loop among them, as the side panel's Automations lists them (item 1333): `[{schedule, loop}]`, `schedule` as `GET /schedules/{id}` gives it, `loop` true for a loop made with `/loop`; switched-on ones first, soonest first; 404 for no chat. Switching one on or off and running it now are the schedule's routes below, read at the next firing |
| `GET /away` | what Dot did on its own since `since` (items 466 and 1424), clamped to the last week: counts, newest runs (each with its `source`), the approvals answered for you, the drafts waiting |
| `GET /away/read`, `POST /away/read` | when "While you were away" was last marked read on any device (`{read_at}`, `null` before any), and `{until}` that moves it on: never back, never past now (item 1356) |
| `POST /schedules/{id}/run`, `GET /schedules/{id}/firings?limit=` | a run of the schedule started by hand, 201 (409 while the emergency stop is engaged, while one of its runs is at work, or in a daemon that runs no scheduler); its last runs, at its time and by hand, newest first (item 455) |
| `GET\|PUT /brief` (`{"enabled": true, "time": "08:00", "days": "every"\|"weekdays", "lines": […]}`) | the morning brief (item 570, [Dot comes to you](proactive.md)): its settings and when it fires next and last fired; set it, which makes or changes its schedule (`research`, read-only), shown in `GET /schedules` with `brief: true` (422 for a time that is not `HH:MM`, a line over 300 characters, more than 20 lines, or what the scheduler refuses) |
| `GET\|POST /watchers`, `PATCH\|DELETE /watchers/{id}`, `POST /watchers/{id}/try`, `GET /watchers/options` | the watchers (item 571, [Dot comes to you](proactive.md#watchers)): each with its choices (`kind` `mail`, `calendar` or `github`, `account`, `words`, `minutes`, `action` `tell` or `run`, `goal`) and how its looks go; make one (201; 422 for what its kind lacks, `minutes` outside 1 to 1440 and past 20 watchers), change the whole of one, delete one; Check now, one look at once (409 for one switched off, while `[watchers] enabled` is false and while the emergency stop is engaged); what the form offers (the accounts signed in, whether GitHub's token is kept, the limits) |
| `GET\|POST\|DELETE /failsafe`, `GET /images/{name}`                             | emergency stop; screenshots of runs                          |
| `POST /runs/{id}/wait/end` | end the run's `wait_until` at work, 202: the wait comes back as held, telling the model to treat the condition as met and go on, and the run goes on (409 when the run waits on no condition in the daemon, item 2754) |
| `POST /runs/{id}/takeover/screen`, `POST /runs/{id}/input` (`{"events": [...]}`) | hold the run for its page to be used from the screen, which needs no window; your taps, scrolls and keys as fractions of the picture (409 when the run is not held, has no page, a step of it is still going, or `remote_input` is off); nothing typed is kept (item 470) |
| `POST /browser/remote-input` (`{"remote_input": true\|false}`)                | whether a held run's page can be used from the screen (item 470), kept in the config file |
| `GET /browser`, `POST /browser/mode` (`{"mode": "own"\|"attach"}`)              | which Chrome Dot browses with and what Chrome allows; switch it (409 while runs are active, 422 when Chrome refuses) |
| `POST /browser/debug-port` (`{"debug_port": 9222}`, 0 for none)                 | the DevTools port of Dot's own Chrome (409 while runs are active, 422 below 1024 or when another program holds the port) |
| `GET /connections`, `POST /connections/{id}`      | the applications of Settings › Connect apps, where each stands (`state`) and its step (`step`); take the step: ask macOS (a minute for your answer), show the Automation pane, open OneDrive, or open the sign-in page in Dot's browser (404 for no such application, 409 for a sign-in in My Chrome or in a browser without a window) |
| `GET\|POST /mcp/servers` (`secrets` by name for a service that takes a key, item 408), `POST /mcp/servers/{name}/connect`, `DELETE /mcp/servers/{name}` | the MCP servers Dot has (`origin`, `state`, `tools`, `error`, `link`, `mark`, `picks_tools`) and the services to add (`kind`, `secrets`, `logo`); add one (`{"service": "notion"}`, or `{"name", "address"}`, with the page's `origin`), tried first and answered once its sign-in page is known or within 20 s; connect one again (signing in again); remove one added there, or take back one added from another agent of this Mac and stop it now (item 497; 409 for one of a plugin, which goes with its plugin, for one of the config, and for one that comes with Dot, which is switched) |
| `POST /plugin-servers/{name}/approve` (`{"digest", "at", "signature"}`) (item 3735) | approve a plugin's MCP server that waits (`waiting` of `GET /mcp/servers`, which reads the plugins again first) as it was shown, and start it in the background; a paired phone signs `dot-plugin-server:v1:<at>:<digest>` with Face ID, `at` within five minutes and taken once: the same `at` and digest sent again get 403, so a client that retries signs anew (403 without a signature; the memory of what was taken ends with a restart of the daemon; 404 when none of that name waits; 409 when it changed since it was shown or an app you added has its name) |
| `PUT /mcp/servers/{name}/switch` (`{"on": true}`) (item 583) | switch a server that comes with Dot (`origin` `builtin`: `web-research`) on or off: on starts it and offers its tools to the runs that start after, off stops it now; the config file keeps it as `[builtin_mcp]`, written once the server answered when it is switched on and before it stops when it is switched off, so a server that cannot start (an error that says why) or a config file that cannot be changed (422) leaves the switch as it was; 409 for a server that does not come with Dot or is being tried, 404 for no such server. A server that comes with Dot is listed switched off too, and `POST /mcp/servers/{name}/connect` tries one that is on and was left out again (409 for one switched off) |
| `GET /mcp/servers/{name}/offered`, `PUT /mcp/servers/{name}/allow` (`{"tools": [...]}`) (items 426 and 524) | for a server added on the page (409 for one set up elsewhere, 404 for one that is not there): every tool it lists with what it says it does, and its allow list (`allow`, empty when it offers them all); then the tools to offer, at least one of the names it lists (422 otherwise, nothing changed), all of them keeping no list, connected first and kept with the server after, so a server that does not answer leaves the choice unwritten and a restart offers the same ones. The page offers the choice when `picks_tools` is true: the server runs, or it was left out with an allow list |
| `GET /plugin-gallery`, `POST /plugin-gallery/{id}` | the plugins of Settings › Plugins' gallery (item 542) and those installed from the scout's proposals (item 712), each with where it stands (`available`, `installed`, `outdated`, `updated`, `taken`) and whether an update can be reverted, its skills, its repository and pinned commit, and the plugins Dot reads that are not the gallery's (`others`); install one: its pinned commit downloaded from GitHub, its skills checked against the hash the gallery keeps and put in Dot's plugins, offered to the runs that start after (404 for no such plugin, 409 for a name taken, a download that fails or files that are not the ones pinned, which leave nothing behind) |
| `GET /plugin-scout`, `POST /plugin-scout/look` | the scout's proposals waiting for you, those its review refused, its last look and whether one is under way (items 710-712); start a look now (409 while the emergency stop is engaged; one under way is not started twice) |
| `POST /plugin-scout/{id}/install`, `POST /plugin-scout/{id}/skip` (`?kind=update` for an update) | install a proposed plugin, or take a proposed update, exactly at the commit and with the files that were checked, keeping the version an update replaces (409 when the files differ, the name is taken or the installed version moved); skip a proposal for good (404 for none waiting) |
| `POST /plugin-gallery/{id}/revert` | put back the version an update from a proposal replaced; the updated one goes to the Trash (409 when no earlier version is kept) |
| `DELETE /installed-plugins/{name}` | take a plugin out of Dot (item 497): its MCP servers stop, its skills leave the runs that start after (Dot reads its plugins again, item 542), and its folder in Dot's plugins goes to the Trash (409 for one of `[plugins] dirs`; of a plugin whose folder went without Dot, only the servers are stopped) |
| `GET /accounts`, `POST /accounts/{provider}/start`, `DELETE /accounts/{provider}/{address}` | the accounts of Google and Microsoft signed in through their own sign-ins and whether the client you registered with each is saved (item 422); start a sign-in, only from this Mac's own address with the installation's token (the provider's page to open; 422 when the client is not saved); sign an account out |
| `GET /vault/items`, `GET\|PUT\|DELETE /vault/items/{id}`, `POST /vault/items`, `POST /vault/items/{id}/reveal`, `POST /vault/shown`, `POST /vault/items/remove`, `POST /vault/items/import`, `POST /vault/card-photo` | Dot's own vault of logins, cards and contacts (item 621, Settings › Vault, [above](#settings--vault)): the list and one item with no secret in either; make, change and delete an item (its secrets in the Keychain, its record in the database; a delete takes both), or several at once (item 768); the eye, one secret part, once, only from this Mac's own address and with the installation's token, never a phone's key (403 otherwise, item 678); the page's note that it shows a value, held to the same (item 3772); an import of a CSV export and the reading of a card's photo, both in memory (422 with why for a file that is no list of logins, a card whose number or expiry is not good, a site that is no web address) |
| `GET /vault`, `POST /vault/connect`, `POST /vault/token` (`{"token": "ops_…"}`), `DELETE /vault` | the owner's 1Password (item 493): whether `op` is installed, whether 1Password's app is (`app`, item 791), and whether Dot holds a service account's token, and the vaults it reads with how many logins each; Connect, which makes the vault "Shared with Dot" and a service account that only reads it through the owner's `op` and the 1Password app, which asks first; a token of the owner's, kept once it reads a vault (422 for one that is no `ops_` token); both only from this Mac's own address with the installation's token; Disconnect, which forgets the token. No token and no value is ever answered |
| `GET /oauth/callback` (public, outside `/api`)                                  | where a service's sign-in page sends the browser back; hands the code to the sign-in that waits with its `state`, an account's of Google or Microsoft first, else an MCP server's, and answers a page of Dot's own look that names the account or service and says how it came out (item 437; 400 for a state nobody waits for, for an account's that failed, and for one that waited more than 10 minutes; what the address carries is shown only for a state that waits) |
| `GET /assistant/first-steps` | the first steps of a fresh Dot (item 811): `fresh`, and each step's `id` and `done` |
| `GET /assistant`, `PUT /assistant` (`{"name": "Miro", "owner": "Ada"}`, each optional) | the name the owner calls Dot by and the owner's name (the first name of their account on this Mac until they give one); a change, live and in the config file (422 for a blank name, a control character or a name too long) |
| `GET /phone`, `POST /phone/pairing` (the latter the token only)                 | the addresses a phone reaches Dot at (`[server] reach`), what Tailscale says of the Mac and whether the daemon keeps it awake (item 271); a new pairing code (item 267) |
| `POST /phone/tailnet`, `POST /phone/awake` (`{"on": true}`)                     | Tailscale set up for this daemon and its name written into `[server] reach` (422 with why when Tailscale is missing or not signed in); the Mac kept awake while it charges, or not (`[server] keep_awake`) (item 271) |
| `POST /phone/tailscale`, `GET /phone/qr/tailscale`, `GET /phone/qr/dot` | Tailscale's page in the Mac App Store while it is missing, else its app to sign in (item 421); a QR code (PNG) of Tailscale's download page, and of Dot's address on the tailnet once the daemon answers to it (422 before) |
| `POST /phone/pair` (public; `{"code": "7KQ2-M9XD"}`)                            | a key of the phone's own for a good pairing code, once (403 with one uniform refusal when it is wrong, used or out of date; 429 when wrong tries backed off the source or the daemon; 423 while a run holds the iPhone; 422 when twenty phones are paired; item 670, 3679) |
| `GET /iphone`                                                                   | the link to the owner's iPhone over WebDriverAgent as the keeper's last look left it: `enabled`, `state` (`up`, `locked`, `unclear`, `unreachable`), the address that answered, how long the state has lasted and when it was checked (item 1196, [Dot and your iPhone](phone-control.md)); not the addresses a phone reaches Dot at, which `GET /phone` gives |
| `GET /phone/phones`, `DELETE /phone/phones/{id}` (the token only, never a phone's key) | the phones that hold a key of their own, with their names and when they were paired and last used, never the key; a phone removed, its key refused from then on and its open streams ended, its payment keys and push registrations deleted (404 when nothing of it is left; 500 naming the steps that failed, and asking again runs every step) (items 670 and 3658) |
| `DELETE /phone/self` (a paired phone's key only)                                | the phone whose key asks is removed, as above, but its key last and only when every other step passed, so that it can ask again after a 500: Dot Next undoes a pairing it could not keep or check (item 3658) |
| `GET /channels`, `POST /channels/imessage/switch` (`{"on": true}`; the switch, the code, the confirmation and the removal take the token only, never a phone's key: item 670) | the channels of Settings › Channels (item 572, [Channels](channels.md)): iMessage's switch, paired numbers and addresses, a code that waits, what macOS granted (`database`, `automation`), what keeps it from working (`problem`, `needs`) and what the channel sees of Messages' database (`seen`, item 595: when it looked, the cursor, the newest row, the sizes and times of `chat.db` and `chat.db-wal`, the last command and error, a `warning` when the log changed for two minutes and nothing Dot reads did, and `cursor_reset`, item 611, when the cursor had to come down to the newest row of a database rebuilt or restored: `{"from_row", "to_row", "at"}`), and the address its links open at (`links`: the name `[server] reach` gives, `null` when it names none and no link is sent); the switch, at once and in `[channels] imessage` (422 when the config file cannot be changed, and the switch stays as it was); `POST /channels/progress` (`{"on": true}`) turns on or off the messages of progress of a run started from a channel (item 618; `progress` in `GET /channels`), at once and in `[channels] progress` (`"steps"` or `"off"`; 422 when the config file cannot be changed) |
| `POST /channels/imessage/code` (`{"handle": "+358401234567"}`), `POST /channels/imessage/confirm` (`{"code": "482 913"}`), `POST /channels/imessage/remove` (`{"handle": …}`), `POST /channels/imessage/check`, `POST /channels/imessage/poll` | send a pairing code to a number (with its country code) or an address through Messages; pair it when the code is typed back (422 for a wrong one, with the tries left, and for one out of date or used up); forget a paired one; show macOS's question whether Dot may control Messages, a minute for the answer; look at Messages' database now (Check now, item 595): a poll like the loop's, never reading a row twice with it, when the channel is on and a number paired, else a look that reads no message |
| `GET /snapshots`, `POST /snapshots/settings` (`{"key": "sound", "value": "pop"}`), `POST /snapshots/claim` | Snapshots (item 405): the settings as they stand, whether the Command key is watched and the captures waiting; a setting changed, live and in the config file; the captures a composer takes into its draft |
| `GET /desktop/permissions`, `POST /desktop/permissions`, `POST /desktop/permissions/open` (`{"pane": "screen_recording"}`), `POST /system/restart`, `GET /system/restart/when-idle`, `POST /system/restart/when-idle` | the desktop permissions as macOS reports them, make macOS ask for the missing ones, show a pane, start the service's daemon again (item 409), read back whether a restart waits for Dot to be idle, and ask for one (item 3367) |
| `POST /voice/allow` (`{"pane": "microphone"}` or `{"pane": "speech"}`)         | for the composer's microphone in the desktop app (item 636): show System Settings at the pane where Dot.app is allowed the microphone, or speech recognition, from this Mac's own address with the installation's token only (422 from any other address and for any other pane; a phone's key gets the Mac-only 403, item 3288). It reads the Dot.app that runs first and answers `{"opened", "app"}`: `ready`, it asks macOS for the microphone, and the pane is shown; `old`, it was built before it asked, so macOS gives it none whatever System Settings shows, and nothing is shown (`opened` false); `unknown`, none was found running, and the pane is shown all the same. A Dot.app or a `codesign` that cannot be read is an error (500), not an answer. It changes no setting: you switch Dot on |

`POST /runs`, `POST /runs/{id}/steer` and `POST /threads/{id}/queue` take a `key` of the caller's own (16 to 64 letters,
digits and dashes), which the pages send with each new message. The same message sent again with its key is not done
twice: it is answered with the run its first sending started or steered, or with the chat's queue; 409 while its first
sending is under way, for two minutes at most. A key is kept for a day.
A keyed run and its receipt commit together. If saving the chat's Auto choice or recording a retry then fails, the
error names the accepted run, not the message text. Sending the same key returns that run and does not repeat those
writes. If admission itself fails, the key can be used again.

Errors come as `{"message": …, "context": {…}}`, those of the web framework itself (a path that does not exist, a method
a path does not take) included; an error Dot did not expect is a 500 whose context names its kind and its words, and the
log keeps its traceback once (item 558: the answer is made inside the guard, so it carries the security headers and
`Cache-Control: no-store` of every other answer, and is not raised again for uvicorn to log a second time). Invalid
input is a 422 with the validation errors in the context, and so is what failed outside Dot or in a file you gave it
(item 879): an app's MCP server that ended or must be signed in to again, a skill or a plugin that is not one
(`McpError`, `SkillError`, `PluginError`; these were 500s logged as Dot's own fault).

**Snapshots** (item 405, after another coding agent's). In any application, both Command keys pressed together (⌘ ⌘,
the keys on both sides of the space bar; item 414, as another coding agent's shortcut is), and, with **Double tap of ⌘
too** on (`double_tap`, off by default: item 814, so that a Command key pressed twice for its shortcuts takes nothing),
the Command key tapped twice, captures the window in front and puts
it in the box of the open chat (or of the new chat) as a picture, without switching to Dot; a short sound says it was
taken, a soft white flash goes over the window (`flash`), and a card with the picture lifts off it and flies to Dot's
window as it comes to the front (`open_dot`): the desktop app, or the tab of a browser that shows Dot's pages, chosen
with AppleScript (Safari, Chrome and the browsers built on it, Arc; macOS asks once whether Dot may drive the browser,
and one it may not is brought to the front as it is), else Dot opened in the default browser; the browser of the page
that took the last capture is asked first. A helper process draws the flash and the flight (`python -m
dotagent.desktop.flight`, an application without a Dock icon that reads nothing of the screen), as the daemon has no
window of its own. The page takes the capture once it is seen, so the picture flies into its chip and the chip springs
into the box (`animations`); a capture taken while a page was still connecting to the daemon is taken once it is
connected (item 1030), as the event that told of it reached no page; a page of this Mac with no box that came to the
front goes to the new chat, whose box takes it. With **Include app text** the window's text and controls, as the application shows them to accessibility and as the
model reads a window, come as a Markdown file beside the picture. The keys are watched by the daemon through a
listen-only event tap once macOS has granted Accessibility to the app that runs Dot; it reads only whether a Command key
went down or up (the left and the right apart) and whether another key was pressed meanwhile (⌘C ⌘V is two shortcuts,
not a capture), never which key. Only the pages of this Mac take captures: a phone's page, reached through `[server]
reach`, does not take one away from the Mac's box. Dot's own window (the desktop app, or a browser showing Dot) and a
password manager's are never captured; what lies over the window shows in the picture, as on the screen. A box on screen
takes the capture as it comes; with none on screen (another page open) the daemon keeps it until a box is made. Settings
› Snapshots switches it (`[snapshots] enabled`), the text (`app_text`), the sound (`sound`: click, pop, glass or off),
the flight and the spring (`animations`), the flash (`flash`), Dot coming to the front (`open_dot`), and says whether
the key is watched and, when it is not, why; while the permission is missing the daemon tries the watch again every few
seconds, so granting it needs no restart. A capture past the ten files of a message is left out, and the box says so.
Left for later: a shortcut of your own.

### Programs kept up to date

Dot keeps the programs it runs up to date itself (item 2488, `[updates]`), as Claude Code itself would but with its
updater switched off in Dot's runs:

| Program | Updated to | How |
| --- | --- | --- |
| Claude Code (`claude`) | npm's `stable` tag: Claude Code's own channel, a week behind `latest`; never a version Dot knows not to work with | npm under the prefix it was installed in (Homebrew's `/opt/homebrew`, or any other), or Claude Code's own installer (`claude install <version>`) |
| OpenCode (`[providers.opencode] command`) | npm's `latest` of `@opencode/cli`, while it is below 3.0.0: another major version may change the API Dot speaks, so a 3.x is said to be held back and is never installed | npm under the prefix it was installed in |
| Firecrawl Local (`firecrawl-local`) | crates.io's newest stable version | `cargo install --locked --force --jobs 2` into the folder it was installed in |

Each runs as you, never with sudo. Every npm install and rollback uses `--ignore-scripts`. Dot checks the new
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
an install `--version` must say the new version, and Claude Code must also list the plan's models (no prompt, no model
called). When the install or that check fails the previous version is put back (npm installs it again from its cache,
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
day's check and shown beside the pins. Chrome updates itself, and Playwright and the programs the desktop app carries
(`desktop/tools.lock`, pinned by hash) come with a Dot release.

`[updates] auto = false` checks and reports only; `skip = ["opencode"]` leaves a program alone (`"claude_code"`,
`"opencode"`, `"firecrawl_local"`); `time = "off"` stops the checks too. `dotx doctor` shows a row for each program and
one for the pinned packages from the last check (it asks no registry); `dotx updates` checks now, with your terminal's
`PATH`, and prints the same rows, installing nothing and writing nothing.

## The desktop shell

`desktop/` is the Mac app, built with Tauri 2: a menu bar item, the web UI in a web view, and on macOS 26 and later a
SwiftUI window in front of it (**The native window**, below). The daemon stays owned by launchd (`dotx service install`); the shell connects to it and never runs
the agent itself. On a Mac that has no Dot, the shell installs one first (**Installing Dot**, below).

- **The native window** (item 3051). On macOS 26 and later the shell loads
  `Contents/Frameworks/libDotWorkspace.dylib` (`desktop/Sources/DotWorkspace`, a SwiftUI window on the iPhone app's
  engine, `ios/DotEngine`) and shows it in place of the web view. The web view stays loaded, hidden, as the full
  interface. Start a chat from the toolbar (⌘N) and search chats with ⌘F. The gear opens Settings (⌘,). The More
  menu opens connected apps, memory and the full interface (⇧⌘O). A run's full steps open there too.
  The window follows Dot's language
  (`[desktop_app] language`). On older macOS, or when the library cannot be loaded, the shell shows the web UI as before.
  `desktop/run-workspace.sh` builds and opens a development bundle, and `desktop/test-workspace.sh` runs the window's
  tests against a throwaway `ios/Next/scripts/e2e_daemon.py`. Its look (the mascot's clips, the still and the icon set)
  comes from `ios/DotLook`, the package the iPhone app shares (item 3056). Its resources ship
  as `Contents/Resources/DotLook_DotLook.bundle`, found by DotLook's `LookResources`, and `desktop/release.sh`
  refuses an app without them.
- **Installing Dot** (item 575). With no Dot on the Mac, the app has no daemon to connect to, and it makes one. Its
  window is the page **Set up Dot** (`desktop/ui/installer.html`, bundled with the app, in the look of the down page),
  in a window of its own, and it is shown only when nothing of Dot is here: no launchd job of Dot's, no daemon that
  answers, no `config.toml` and no token in Dot's home (but for an install of the app's own that stopped, items 4 and
  5). Where any is (the owner's checkout, a Dot installed by hand), the app shows what it always showed, the UI or
  the page that says Dot is down, and never the installer; each step asks again before it runs, so a Dot that
  appears while the page is open stops the install. The steps, from the shell
  (`desktop/src-tauri/src/installer.rs`), with the output of each kept in `installer.log` of Dot's log folder (the key
  masked) and listed on the page:
  1. **What the Mac has**: macOS 15.2 or later (older only warns: the desktop tools need it, nothing else does),
     Google Chrome (missing only warns, with a button to Chrome's download page: the browser tools need it) and that
     the app runs from where an app stays (not from its disk image, nor the place macOS runs a downloaded app from
     before it is moved).
  2. **The models**: what `dotx setup` offers, less OpenCode's own agent (the list is `providers.json`, which a test
     keeps equal to `CHOICES` of `cli_setup.py`): Ollama, when it answers on 127.0.0.1:11434 (its models are listed; a
     cloud model needs `ollama signin` once), or an API key of OpenAI, Anthropic, OpenRouter, Google (the Gemini models,
     free within their daily limits) or OpenCode Go, in a password field.
  3. **Install**, one button, four steps. `uv --no-config tool install --constraints <constraints.txt in the app's
     Resources> --python 3.13 dotagent-macos==<the app's version>`, with the `uv` the app carries (the constraints file
     pins every dependency of the package to the version of the `uv.lock` the release was built and tested with, so a
     Mac installs the same versions on any day; a development build that carries none installs as it did before the
     file existed) and `UV_TOOL_DIR`, `UV_TOOL_BIN_DIR`, `UV_PYTHON_INSTALL_DIR` and
     `UV_CACHE_DIR` under `runtime/` of Dot's home, only Pythons that uv downloads (`UV_PYTHON_PREFERENCE =
     only-managed`) and no `uv.toml` read; then `dotx setup --model provider:model --no-service` with the key on
     standard input (`--key-stdin`), never in an argument, an environment variable or a log; then `dotx service install
     --launcher <the launcher in the app's Resources>`, which copies the program of Dot.app, built and signed in the
     release, in place of the clang build (so Xcode's Command Line Tools are not needed); then the window waits for
     the daemon to prove itself and opens the UI as it always does. Dot's commands run with the Python of the package's
     environment (`python -P -m dotagent`), as the job runs the daemon. Each program is started with a short list of
     the app's environment (home, temporary folder, language, Dot's folders, and the proxy and certificate settings
     uv needs behind a company's network) and what the step sets, and nothing else. The job's `PATH` begins with
     `runtime/app-tools`, a folder of two links, to `rg` and `uv` of the tools in the app's Resources and to nothing
     else, which the app makes again at every start where the app is: Dot's search finds ripgrep with no Homebrew,
     moving the app does not lose it, and nothing else that lies in the app's tools folder is on the `PATH` of a
     daemon that holds the keys of your accounts.
  4. **A step that fails** says which, what it printed (the key masked) and what to do, and **Try again** goes on from
     it; the steps that are done are not run again, whichever step failed (the service step too, when launchd loaded the
     job and the daemon was slow to answer). Before the package is installed nothing is made, and a failed install
     leaves no marker. A package that PyPI does not have yet (a version reaches PyPI some minutes before its app is
     published, see [Releasing](operations.md#releasing)) is said as that.
  5. **The marker, and what makes the install complete.** `runtime/app-install.json` records each of the first three
     steps as it finishes: the package installed (written once `uv` succeeded, with its version), the models set up, and
     the service installed. The install is **complete when its service is installed**. The fourth step, the wait for the
     daemon's first answer, is shown to you and decides nothing: when it runs out (the first start can wait for macOS to
     ask whether Dot may use a folder) and the app is quit, the install is complete all the same, and nothing depends on
     the app having seen the daemon answer. At every start of the app, a complete install shows what the app always
     showed, the UI, or the page that says Dot is down where the daemon does not answer, and its package is kept in step
     (see Updates below). An install with a step missing shows the installer, which goes on from the first step that is
     not done, as long as no daemon answers and the job is not another program's; with the models done it asks for none
     and goes on at the service, and `dotx setup` is never run again over a config of yours (a choice of models that
     reaches it then is refused in words, and **Change the models** is not offered: change them in Settings once Dot is
     open). What is on the disk adds to what the marker records: a `config.toml` is the models done, a launchd job that
     is the app's own is the service installed, and the package counts only while its Python is there. A marker that an
     older build wrote recorded no steps, and what it said instead (that the daemon had answered) is not believed: it is
     read by the disk alone, each step done only where the disk shows it, so that a marker that claims everything over a
     package alone leaves the installer to go on and the package alone as it is.
     **The job is the app's own** when its property list, read as launchd reads it and not as text, is a dictionary with
     the label of Dot's service and no `Program` of its own, whose `ProgramArguments` begin with Dot.app's program in
     Dot's home and, exactly, the Python of the package's environment in the runtime folder, as `dotx service install`
     writes them when the app runs it. A job of a checkout on the same home, whose `PATH` names `runtime/app-tools`, a
     list that mentions the runtime folder in a comment or in another key, and a job of another program that has that
     Python for an argument are not it: they are another Dot's, which the installer never runs over and the upgrade
     never restarts. **A file that a command of a run may have put something else at is not trusted**: the marker, the
     job's property list and the installer's log are opened without following a link and without waiting for a FIFO (the
     open does not block, and what was opened is checked to be a plain file), and read only up to the few kilobytes they
     hold. What is not a plain file is read as no marker, as another program's job and as no log (the app says so of the
     log on its standard error); it holds nothing up.
  The page's commands are the shell's own (`installer_inspect`, `installer_status`, `installer_start`,
  `installer_retry`, `installer_open`), which only the page of that window may call (below). The runtime folder is Dot's
  own code to the sandbox, like Dot.app: a run's commands cannot change it.
- **One interface.** The window is the web UI, first at the size the screenshot tour reviews (1280 × 860, down to a
  phone's 390 wide), then where you left it: its place and size, and whether it was zoomed, are kept in
  `~/Library/Application Support/dev.dot.desktop/window.json` as it hides, loses the focus or the app quits, only when
  they changed, and a place no display shows any more (a display taken away) is not used. The system draws only the
  traffic lights over the page, on the centre line of the top bars with room above and below them; the page keeps room for them in the sidebar's head, as tall as the top bar so that its
  button stands on the same line (the settings' nav has the same head, item 577, and Back to chats at its foot, item
  852), or in
  the top bar while the sidebar is away, and the window drags by those bars.
  The themes, the colour scheme and the density are the web UI's own settings.
- **Signed in by itself.** The shell reads the daemon's address from `config.toml` (`[server]`, or the defaults without
  that file) and the token from the token file under the home directory, and opens the UI with the token in the
  fragment, never typed, once the daemon has proven that it holds that token (see the server above; each poll checks it
  again before it sends the token). A daemon listening on IPv6, such as `[server] host = "::1"`, keeps its exact
  address and port for the shell's commands. Only the address that is the daemon's now is granted those commands
  and the microphone, and the window navigates nowhere else but that address and the down page: a navigation
  anywhere else, the address the daemon used to be at among them, is refused where it stands, and only a link
  opened in a new window goes to the default browser, without its fragment (item 2963). While the daemon is
  down, the window shows Dot's wordmark and the command that starts it (`dotx service install`, written `uv run dotx service install` in a clone), and opens the UI by itself when
  the daemon answers. When the shell could not read one of those files, that page and the menu bar item's tip say which
  and why instead, and the shell guesses no address: a `config.toml` that is not valid TOML, with the line and column
  of the fault; a file it may not read, in the system's words; no token file yet, which the daemon makes the first time
  it starts. When something answers at the address without the proof (another program holds the port, or a daemon of
  another Dot home or of an older version), the page says "Something else answers at" that address and gives the `lsof`
  line that shows what (item 558), not the command that starts the daemon, which would be refused. The window leaves
  the UI for that page only after ten polls in a row go unanswered (item 200): a restart of the daemon, a few seconds,
  and one slow answer of a busy daemon leave the open page, which says that it reconnects and reads again what changed
  once the daemon is back.
- **The menu bar item** is Dot's mark in the state of the whole of Dot (looking at you at rest, glancing up while a
run works, a blue pastille while something waits for you) with the count of what waits for you beside it, read from
`GET /api/activity/count` every second, and set again only when what it shows changes. That answer counts the live
runs and the open asks alone, never the rest of the Activity view (item 2172), so a busy daemon answers it in
milliseconds and the window does not leave the UI over a daemon that runs. A click opens the window;
the menu has Open Dot, Message Dot (New chat until item 2609), Check for Updates… and Quit. Closing the window keeps the shell in the menu bar.
- **At login.** Settings › General › Desktop app › Open Dot.app at login (`[desktop_app] start_at_login`, on by
  default) gives the shell a login item: `~/Library/LaunchAgents/dev.dot.desktop.plist`, which opens the app at each
  login with `--at-login`, in the menu bar with its window hidden, so that the count, the menu and ⌘⇧Space are there
  after a restart of the Mac without opening Dot. The shell reads the setting from `config.toml` at each poll and writes
  or removes the file when it changes; writing it starts nothing at once. Only an app run from its bundle where it
  stays has a login item: not one run from its disk image or the copy macOS makes of a downloaded app, nor a build run
  from `target/`.
- **Its own words** (the menu, the tip, the page shown while the daemon is down, the update dialogs) are in the language
  of the web UI in its window, English or Turkish (Settings › General › Language): the page writes that language into
  `[desktop_app] language` when it opens in the shell and the config holds another, and the shell redraws its menu and
  its page within a second. The words of the system and of the TOML parser it quotes stay as they are.
- **⌘⇧Space** anywhere brings the window up on the home, Dot's chat, with the cursor in the box. When another app
  holds the shortcut, the shell starts without it and its menu says so; Message Dot stays in the menu. While the window
  shows the page of a daemon that is down, Message Dot brings it up as it is, and what the page says stays.
- **Links** that a page opens in a new window, such as the links of a model's answer, open in the default browser;
  the shell opens no window of its own for them, and only web addresses (`http`, `https`).
- **Notifications** are the system's: the web UI sends them through the shell (Settings › General › Notifications,
  the same switch). A click brings Dot to the front, where Waiting for you leads to the run.
- **Only Dot's pages call the shell.** The shell's own pages and the pages of the daemon's address may call the shell,
  to send a notification or drag the window (by its bars, and zoom it with a double click there): the address it reads
  from `config.toml`, and any it read there before since it started. They get no other command of Tauri's core (item
  561): not the image commands, which read a file from disk, nor the menu bar item's and the app menu's, nor events. A
  page of any other address, another port of the Mac among them, gets nothing from it. The commands of the installer
  (item 575) are named in the app's manifest (`build.rs`), so each needs a permission of its own, and only
  `capabilities/installer.json` grants them: to the window `installer` and to local pages, with no remote entry. The
  window `main` (the UI, the down page), the daemon's pages and any other address are refused, which a test asks of
  the app built with its real capabilities. The installer window shows its own page and nothing else: it refuses any
  other address and any new window, and gives its page nothing it asks of the web view (the microphone, the camera,
  where the Mac is), since wry grants every request no one answers (item 594).
- **Files** drop into the composer as in the browser.
- **The microphone** (item 594). The composer's microphone records the voice and streams it to the Mac where the Mac can
  write down (item 969), as in a browser, and is WebKit's speech recognition where it cannot (item 574); either macOS
  gives an app only once it says why it asks (its `Info.plist`: the microphone and speech recognition) and, under the
  hardened runtime, is entitled to the microphone (`Dot.entitlements`, the runtime's one exception the app asks for).
  macOS asks you the first time the microphone is pressed, and System Settings › Privacy & Security › Microphone and
  Speech Recognition list Dot after. The shell gives the microphone to a page of the daemon's own address alone, and
  nothing else a page asks of the web view, to any page. It is told what is asked, not by which frame, and judges the
  window's page; the UI's frames (a page a run showed, a drawing of a file) are sandboxed, which WebKit refuses before
  the shell is asked. The page given the microphone records sound with it (`getUserMedia`) for the Mac to write down,
  and the voice stays on the Mac; where the Mac cannot write down, what you say may go to Apple to be recognized, as in
  Safari ([Safety](safety.md)). A Dot.app built before it can do neither: its composer says so and names macOS Dictation
  (item 593), and does not send you to System Settings, which would fix nothing (item 636). For a Dot.app that does ask,
  a refused microphone has the daemon show System Settings at the pane where Dot is switched on. The daemon tells the
  two apart by reading the Dot.app that runs, found by its bundle identifier (`dev.dot.desktop`) with
  `NSRunningApplication`: its `Info.plist` must give both reasons in words, and its signature (`codesign -dv` and
  `codesign -d --entitlements - --xml`) must have no hardened runtime or carry `com.apple.security.device.audio-input`.
  What it read is kept while the app's `Info.plist` and the seal of its signature stay as they were, so an update is
  seen at the next press.
- **Updates** (item 432). As it starts, once a day after while it runs (by the wall clock, so a day the Mac slept
  counts), and from **Check for Updates…**, the shell reads `latest.json` of the latest
  release on GitHub (`plugins.updater` in `desktop/src-tauri/tauri.conf.json`). A newer version is offered in a dialog:
  **Install and Restart** downloads it, checks that it is signed with the updater's key and that the signature names the
  version offered, puts it in place of the app and starts the shell again; **Later** leaves it for the next look.
  While it downloads, the menu bar item shows how far it is beside the count (`↓ 45%`, or the megabytes when the release
  gives no size) and its tip says it downloads, then installs. The look at start and the daily one say something only
  when they find a newer Dot; the one from the menu also says when this Dot is the newest, or why it could not look, and
  that Dot is looking already (or downloading, and how far) while a look is under way, so that an update is never
  installed twice. The dialogs are the system's, shown by the shell itself: no page can show one. The daemon stays
  as it was installed, from its checkout or from PyPI, with one exception (item 575): in an install the app made, its
  package follows the app. At its start, when the package installed (read from its metadata folder) is older than the
  app, which has just updated itself, the shell runs `uv --no-config tool install --reinstall --constraints <the
  app's constraints.txt> dotagent-macos==<the app's version>` and then `dotx service restart --when-idle`, so that the
  daemon starts again
  with it once no run works. Only an install the app made and finished (its marker, with the service installed: item 5
  above) is ever upgraded, whether or not the daemon answers at that start, never a checkout or a Dot installed by
  hand, and a package newer than the app is left alone. Nothing is done, and `installer.log` says why, while the app
  runs from where it does not stay (the disk image it came on, or the copy macOS makes of a downloaded app): the links
  to its tools would point into it, and into nothing once it is ejected, and the daemon would lose `rg`. Nothing is
  done either while the service's job is another Dot's (a checkout's `dotx service install` took its place: its
  daemon is not the app's to restart). A failure is told in a dialog with the log's place (`installer.log`). `uv`
  replaces the environment in place, so a failure part way (a download that stopped) can leave one that does not start:
  after a failed upgrade the shell starts the environment once (`python -P -c "import dotagent.server.daemon"`, which
  imports what the daemon is made of), and when it does not start, installs the version that was there before, under the
  same constraints (without them only when uv says that older version cannot be installed under these, which the log
  says; a version it cannot read is not installed), and starts it again. The dialog says what is left: the package as it
  was, put back, left as it is for the next start (it still starts, but uv had begun to replace it), or, when even that failed,
  that Dot will not start until it is installed again. The marker says the
  older version throughout, so that the next start of the app tries the upgrade again. The marker's version is the
  upgrade that finished: it is written once `uv` ended well, and the daemon is asked to restart only after it is
  written. A marker that cannot be written is said in the dialog: no restart is asked, and the next start installs the
  engine again. An upgrade cut part way (item 2394) is done again, whole, at the next start. That holds where the
  package's metadata folder already names the app's version (uv names it before it has installed the rest), and where
  no folder names one (uv removed the old packages and had not installed the new ones). The package is upgraded when
  it is older than the app, or when the marker is behind the app and the package is not newer or names no version. A
  redo that fails puts back the marker's version, never the app's own. Quitting the app ends the upgrade's `uv` and
  the put back after a failed one (the app waits up to three seconds for them, as for an install). A cut upgrade runs
  no further command, shows no dialog, and `installer.log` says it was cut. The restart, asked once the marker says the
  new version, is not ended by the quit: the app waits up to the same three seconds for it, and a restart that fails
  while the app quits is said in `installer.log`, not in a dialog.

Build it on your Mac with the Rust toolchain, Node and Xcode 26 (Swift tools 6.2) installed: the shell's build script
(`desktop/src-tauri/build.rs`) compiles the native window with `desktop/build-workspace.sh`, so `npm run build`,
`npm run dev`, `cargo test` and `cargo clippy` all need it, though the app it makes still runs on macOS 13:

```sh
cd desktop
npm install
npm run build      # desktop/src-tauri/target/release/bundle/macos/Dot.app (and a .dmg)
npm run dev        # a debug window with live reload of the shell
```

That build is signed ad hoc, for this Mac, and carries none of the tools the installer needs (`uv`, `rg` and the launcher
of Dot.app, which `desktop/fetch-tools.sh` puts in `desktop/src-tauri/resources/tools`): it never shows the installer,
and shows what it always showed. The app other Macs install, signed with a Developer ID, notarized and
updating itself, with those tools in its Resources, signed too, is a release's, which `desktop/release.sh` builds (see
[Releasing](operations.md#releasing)). The
app icon (item 2970) is a picture, a cream hexagon face on graphite, whose 1024 px master is the iPhone app's
(`ios/Next/Resources/Assets.xcassets/AppIcon.appiconset`), beside a second one, the plush face on brown
(`AppIcon-Plush.appiconset`): `uv run python desktop/icons/render.py` scales them with `sips` to the tab's icon, the web
app's icons and its maskable one (the same 512 px picture: the face reaches 0.76 of the half width from the middle,
inside the 0.8 circle a phone may cut it to), the home screen's touch icons (the
second's under `static/icons/plush`) and the desktop app's icon (the default on the macOS tile), cuts each to a palette
so it stays small, and draws the three menu bar icons, which keep Dot's character (their hairline wider, so the ball
holds on a dark bar); `npm run icons` makes the bundle's set from the app icon. Settings › Appearance › App icon
chooses the icon of a browser (kept in it, as the other looks are): the tab wears it, with an amber spot in its corner
while Dot works and a spot in Dot's own colour (the colour of its look, Settings › Dot's look; item 2983) while something waits for you, and so do the page's notifications, the service worker's
pushes (the page names the choice in the worker's address) and the home screen's icon of a phone that adds Dot next. The manifest names only PNGs, the 180 px touch icon among them (item 661): iOS 26 opens what is
added to the Home Screen as a web app and takes its icon from the manifest, where an SVG of any size outranked every
picture and was not drawn, so an iPhone added Dot with the letter D. A phone that had Dot on its Home Screen keeps the
icon it took then: remove Dot from the Home Screen and add it again for the new one. The app's own icon changes with the next build of Dot.app.
