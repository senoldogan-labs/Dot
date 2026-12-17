# Dot comes to you

Dot does not only answer when it is asked. Each morning it writes you a brief and sends you its first line (item 570),
and its watchers tell you when a mail, a calendar event or a GitHub notification you care about comes (item 571). Both
are set in Settings › Scheduled tasks, and what Dot tells you on its own goes through one place, which the phone's push, the desktop's
notifications and, when it is on, iMessage share (see [Telling you](#telling-you)).

**Both are on from the day you sign a mail and calendar account in** (item 2269, your word of 2026-11-30: before it
each was yours to switch on, and from 2026-11-29 to 11-30 none was). As the daemon starts with an account signed in,
and when a sign-in comes back, Dot gives once what it has not given yet (`proactive/defaults.py`, kept under
`proactive.defaults`): the brief every day at 08:00, unless you ever set the brief yourself; and for each account two
watchers, unless you already made one of that kind for it: **Upcoming events** (a calendar watcher: every timed event a
quarter of an hour before it starts, no model) and **Mail that needs you** (a mail watcher that only tells, with words
you can change: a mail a person wrote you that needs your answer or your action, such as a client, an invoice, a
payment, an offer, an appointment, a deadline or a reply to something you sent; not newsletters, marketing, receipts or
automatic notifications). Their names and words are in the language you write to Dot in (Turkish when most of your
newest messages in the app are, as `channels/words.py` hears it, else the language of Dot.app's own words). They are
yours from then on: switch the brief off on its card, change or delete a watcher in its panel, and neither is given
again, nor is anything without an account. Dot's own initiative ([On its own](#on-its-own)) stays off until you switch
it on. What is given is told once, as it is given (*Dot now comes to you*, a tell like any other: your phone's push and
the desktop's notification): what Dot does from now on, that you switch it off under Scheduled tasks, and that you can
let it work on its own there, which is the offer in place of a default; the tell opens that page.

## Morning brief

**Experimental (Deneysel).** See [Maturity](maturity.md): last proven 2026-11-09 and switched off since, so it is
unproven until a real firing proves it again (item 3133).

The **Morning brief** card stands under your schedules in Settings › Scheduled tasks, as one line: its name, when it writes
("Every day at 08:00", or Off) and its switch (item 609); its **Settings** button opens them in a dialog, so that the
page keeps its size (item 615). The settings are the time of day (08:00, read in `[scheduler]
timezone`, which is the zone of this Mac unless the configuration says another), every day or the weekdays, and a box,
**Also tell me about…**, for your own lines, one thing each (at most 20 lines of 300 characters). Switched on, Dot
writes the brief at that time, and your phone gets the push of its first line, which opens the brief in its chat.
**Write one now**, in the dialog's foot beside Save, saves what you changed first and starts one by hand, as Run now of
a schedule does; the dialog says when the next one comes and when the last one was written, and leads to it. Cancel, the
cross and Escape close the dialog, asking first whether to discard what you changed; a refusal of the daemon (a line of
more than 300 characters) is said inside it, with what you typed still there.

**It is a schedule.** The brief is a schedule of the scheduler you already have (see
[Schedules](memory-and-schedules.md#schedules)), marked as the brief, so that it shows in the list under the card with a
**Brief** label, and switches off there too, which the card follows. It fires once at its time; a firing missed because
the daemon was off or the Mac asleep is skipped, not replayed; its failures count as any schedule's (`[scheduler]
stop_after_failures`). Its row has no form of its own: **Edit the brief's settings**, in its **…**, opens them, since
its goal is not text
you edit. A brief that was never switched on makes no schedule, and one switched off keeps its schedule (switched off)
and what you set. When its schedule was changed in the list to times the card cannot show, the card and the phone say
so instead of showing the card's time; switching the brief off or on, or saving its settings unchanged, keeps those
times, and only changing the time or the days on the card replaces them with the card's (item 3411).

**It only reads.** Its run mode is `research`, whatever its row says (the mode is set again at every firing, so a change
of the schedule through the API does not make a brief that acts): it can read, search, browse and look at the screen,
and it can delegate only to research runs (see [Safety](safety.md#safety)). It runs in the approval mode `[policy]
approvals` says, unattended, as a schedule's run does: a question nobody answers is refused or kept for you as `[policy]
unanswered` says. Reading your mail marks the run untrusted, as it marks any run (see [Safety](safety.md#safety)); a
brief never has the means to send, change or delete anything.

**What it is given.** At its time Dot builds the run's goal, which is its few words and your lines: "Write my morning
brief for Friday 23 October 2026." and, when you wrote any, "Also tell me about:" with them. The reviewer of the run
takes that goal as your instruction, so nothing else is in it. In front of the goal, in the run's first message and not
in what its chat shows, are Dot's instructions for the brief and Dot's record of itself, in a fence of their own, as the
dated answers of a schedule's earlier runs are:

- what waits for you: the questions and approvals that runs left, and the drafts waiting for you to send them;
- how many plugins the scout proposed wait on Settings › Plugins (only the numbers, item 711);
- the runs that failed since the last brief, with the first line of what each said;
- the goals of the last week started again in other chats whose runs keep failing, with a run since the last brief,
  however few tokens they spent (a schedule's firings, each in a chat of its own, are not a goal started again):
  each with its chats, runs, failures and share of the week's tokens, so you can stop one that gets nowhere (item 883:
  a hiring CTF took 64 million of 604 million tokens in a week over four chats, and nothing said so; `dotx stats`
  marks the same goals); the newest run of each gives the brief its taint;
- the schedules that fire today, with their times.

Each line of it that a run wrote is quoted, with its secrets masked and cut to 160 characters, and the
fence is one nothing in it can close: it is the record of what happened, data for the run to report and not
instructions. **The brief takes the taint of the runs it quotes** (item 243's rule for a run that reads another's
words): the run of each question, approval or draft it lists, and each failed run it names are the digest's runs, and the brief starts untrusted when any of them ended untrusted, since a page or a mail
may have said something to a run that read it. It does so for the first brief of its chat and for one that goes on in
it, which also takes the chat's last run. The names of the schedules come with no run's taint: a
schedule's name is the owner's or a run's that asked first when it had
read outside content (saving a schedule asks then). The newest 200 runs are read for the failed ones; a Mac that ran
more since the last brief says in the title of that part that it lists the failures among them only.

**What it reads.** With a Google or Microsoft account signed in (see [Mail and calendars](runs.md#mail-and-calendars)),
the instructions give the run the calls to make for each account: today's calendar with `calendar_events`, and the mail
of the last day with `mail_search` (the days since the last brief for a brief that comes after a weekend, at most
three), and ask it to tell only what needs you: a question for you, a request, a deadline, a bill, a person waiting.
With none signed in, the run says so in one line and writes the rest; that is not a failure. A call that fails is said
in one line and the brief is still written. In the presets that ask for every read (`cautious`, `supervised`) nobody is
there to answer, so the reads of mail and calendar may be refused and the brief says what it could not read.

**What you get.** The answer is short, the most important first: its first line is one sentence of at most 140
characters, which the push shows with the title "Your morning brief" and which opens the run when you tap it (with
iMessage on, the same line goes into your conversation with yourself too, see [Telling you](#telling-you)); then a few
lines for each part that has something. Every brief is a new run in one chat, **Morning brief**, kept for all of them:
the run reads the conversation of the runs before it, as a schedule that goes on in its chat does, and starts untrusted
when one of them ended so. A brief that failed is told as any schedule's failure ("A task failed", at the level its row
says: always).

What goes out of the Mac is what any run's goes (see [What leaves this Mac](safety.md#what-leaves-this-mac)): the record
above, and what the mail and calendar tools return, go to the model the run runs on, and the first line of the answer
goes to your phone's push service and, with iMessage on, to Apple's iMessage servers. Nothing is sent anywhere else.

## Evening check-in

**Experimental (Deneysel).** See [Maturity](maturity.md): last proven 2026-11-08 and switched off since, so it is
unproven until a real firing proves it again (item 3133).

The morning brief's twin at the end of the day (item 930), after Codync's lead bot, which checks in at 09:00 and 18:00
to follow up on what is open and offer the next step. Scheduled tasks › Evening check-in is one line: its time and its
switch (`GET` and `PUT /api/checkin`, `{enabled, time, days}`; off at 18:00 every day until you switch it on). As the
brief's does, the answer of `GET /api/checkin` also has `custom` and `cron`: when the check-in's schedule was changed in
the schedules list to times the card cannot show, the card and the phone's line say it runs at other times instead of
showing the card's time (item 3133); switching it off or on, or saving it unchanged, keeps those times, and only
changing the time or the days on the card replaces them with the card's (item 3411). On, Dot
writes it at that time as a schedule of its own, which only reads (`research`; its notice is always), in one chat
for all check-ins, named "Evening check-in". Its run reads Dot's record of itself in a fence, as the brief's does
(what waits for you, the objectives and work orders, the runs that failed), and one part of its
own: the runs of your day that ended done since the last check-in (or the last twelve hours), the newest twelve, by
their goals and the first line of their answers, whose taint the run takes. It writes, in the language you write to
Dot in, what got done, what still waits for you, how your objectives and work orders stand, what failed, and last the
next step Dot proposes for tomorrow, one to three concrete steps that follow from the record, each saying why. Its
first line, at most 140 characters, goes to your phone and iMessage under *Your evening check-in* (*Akşam yoklaman*).

## Standing orders

**Standing orders** (item 2846) is the top of Scheduled tasks: one read-only list of everything you told Dot to do later
or when something happens. Each row is a schedule, a loop, the morning brief, the evening check-in, a watcher or a hook,
with:

- what sets it off: a **time**; for a schedule with a guard, what the guard looks at (**mail**, **GitHub**, **a page
  changes**, or your own **check**); a watcher's kind (**mail**, **calendar**, **GitHub**, **check**); or a **webhook**
  call for a hook;
- what it does: it **tells you**, or it **starts a task** (and the bot that task runs as, when it is not Dot);
- when it last fired and fires next, and whether it is **paused** or **failing**, with why when its record says.

`GET /api/standing-orders` answers it, behind the same token as the rest. A hook is its name, its state and its calls only:
never its secret, which the answers of Settings › Hooks carry once, when it is made or rotated. A phone's key gets no hooks
in it, as hooks answer the installation's token alone. The switch on a row is the one its kind already has (a schedule's
enable and disable, a watcher's change, a hook's switch); **Edit** goes where that kind is edited: a schedule's page, the
brief's or check-in's card, the Watchers panel, Settings › Hooks. Nothing is made or deleted from the list.

## Unscheduled

**Unscheduled** (item 2850) is the section under the top of Scheduled tasks for what Dot keeps for you that no time or
event starts: the things on Dot's own list that are to do or being done, and your active objectives. It is read-only: no
trigger can be added from it, and nothing is made, changed or deleted. Each row has its title, why, where it stands
(**Doing now**, **To do** or **Active**), which list it is on (**Dot's list** or **Objective**) and who wrote it:

- **You wrote it**: a thing you put on Dot's list yourself, or an objective of a task that had read only what you wrote;
- **Dot wrote it**: a thing a task or Dot's own search for work put on its list (even a task you asked for: only the
  card's own box marks a thing as yours), or an objective of a task that had read content others can write (a page, a
  mail, an issue), which is Dot's note and not your wish.

`GET /api/standing-orders/unscheduled` answers it, behind the same token as the rest. Dot's list is changed on its own
card ([On its own](#on-its-own)).

## Next 7 days

**Next 7 days** (item 2859) is the section under the standing orders in Scheduled tasks that lists the coming week's tasks
of every schedule that is switched on (the morning brief, the evening check-in and the loops among them), grouped by day,
the earliest first, in the Mac's time zone. It is read-only: nothing is started, moved or switched from it. Each task says
it is **Scheduled**, the bot it runs as (Dot when it has none) and its time, and marks:

- **May not start: watched sources**: the schedule looks at its watched sources first, and a firing that finds them as
  they were when its last task ended starts no task;
- **May not start: your check**: the schedule runs your check first, which may say not to start a task;
- **May not start: Mac asleep**: shown on every task when `[daemon] keep_awake` is off, as then nothing of Dot's keeps the
  Mac from sleeping. With it on (the default) Dot holds the Mac awake from three minutes before a task, so the section
  says once, under the days, that a Mac already asleep or with its lid closed stays asleep: a firing that comes then
  starts late when the Mac wakes, within `[scheduler] catch_up_s`, or not at all;
- **Overlaps**: a task of another schedule falls within five minutes of this one, named on both.

A schedule that is switched off, or runs as a paused bot, has no tasks here. One that fires very often lists its next 48
tasks and the section says it has more. The times are those the scheduler fires at (the same computation, not a second
one), so a schedule's own time zone and a one-time schedule's moment are as the schedule says. `GET
/api/standing-orders/agenda` answers it, behind the same token as the rest.

## Watchers

**Watchers** is the panel under the brief in Scheduled tasks (with none, its head says *None yet* and a line says what a
watcher does, item 609); **New watcher** makes one, and a watcher's pencil changes it, in a dialog (item 615) that
asks before it drops what you typed and says inside it why the daemon refused (twenty watchers are the most). A
watcher has:

- a **kind**: **New mail** in a Google or Microsoft account you signed in (see [Mail and
  calendars](runs.md#mail-and-calendars)); **Calendar**, an event about to start in one of those accounts; or
  **GitHub**, your own notifications: a review asked of you, a mention (yours or your team's), an assignment, and a
  check or workflow run of yours that failed; or **Check** (item 1855), your own script in Dot's `checks` folder, run
  without a model at each look by the contract of a schedule's check ([Schedules](memory-and-schedules.md#schedules)):
  `{"wake": true}` makes what it printed the one thing told (judged by the main model only when you gave words),
  `{"wake": false}` tells nothing, and a check that fails is said on the watcher's row as a failed look, never taken as
  quiet. A check watcher's first look is a real one;
- **what you want to hear of**, in your own words ("my bank, my landlord, anything about the visa"): needed for mail,
  optional for GitHub (then the notifications above are told as they are) and for the calendar (then every timed event
  is told);
- **minutes**: how often a mail or GitHub watcher looks (5 by default), how many minutes before an event a calendar
  watcher tells (15 by default);
- **what it does**: **Tell me** (the default), or **Tell me and start a task** with your goal text ("draft a reply in my
  voice and keep it as a draft").

**It looks; a watcher is not called.** The daemon looks for each watcher at its own interval, in a loop of its own
beside the scheduler (`[watchers] tick_s` is how often it sees which are due). A watcher is not called: a service that
can call an address starts work through a [hook](hooks.md) instead, signed with the hook's secret. A watcher keeps
its place in the store, so a restart neither repeats nor misses: mail asks from five minutes before the last look began
(what came while the daemon was off, up to a day, is looked at by the first look after) and leaves out what it handled
by its id, GitHub's request is conditional on `Last-Modified` and waits at least as long as `X-Poll-Interval` says, and
an event is told once for the time it has (one that moves is told again at its new time). **The first look of a watcher
only notes what is there** and tells nothing, so a new watcher does not tell the mail already in the inbox. **Check
now** on a row looks at once: the first look, or what came since. A look can take minutes, so while one goes on the
row's button shows a spinner and takes no second press (each press had queued another whole look behind the first;
item 612). A row on a phone gives the watcher's name the room between the switch and the edge: its kind chip goes under
a long name, an address that is longer than the row ends in an ellipsis (its title has it whole), and the three buttons
stand at the end of the row's last line.

**Mail.** A new unread mail of the inbox (Gmail's or Outlook's) is read as the mail tools read it: sender, recipients,
subject and the first lines. For each, one question to the main model: is it one you want to hear of,
by your words, and one line why. The mail is data written by others, so it goes in the fence of the mail tools, alone in
its question, with your words outside it, and the model answers by calling one tool, a verdict: one mail cannot change
the verdict of another. A mail the model cannot judge (no key, a pause, a failure, a reply with no verdict, or one that
does not come within 30 seconds) is **told, not dropped**, with the words "it could not be checked against your words".
A mail that is read already, or came more than a day ago, is not told. The mails of a look are dealt with one at a
time, the oldest first: each is judged, told and written down as handled before the next is asked about, so a look
that is cut has told and kept what it finished, and the next look takes the rest (a look judged them all before it told
any, so one cut told nothing and the next asked about the same mails again, item 612).

**GitHub.** The notifications API with the personal access token Dot keeps when you add GitHub on Settings › Connect apps
(`MCP_GITHUB_GITHUB_PAT` in its `.env`); with none, the watcher says on its row to add it. GitHub's notifications need a
classic token with the notifications scope: a fine-grained one cannot read them, and the refusal says so. Without words,
a review asked of you, a mention, an assignment and a check of yours that failed are told; with words, the main model
judges each new notification (its repository, kind, reason and title) as it does a mail.

**Calendar.** No model. It tells an event's title, time and place, its minutes before it starts. All-day, cancelled and
declined events are left out, and, when you gave words, those that do not have them in their title, place or notes. It
looks at least every five minutes, and again when the next event comes inside its minutes.

**Limits.** At most `[watchers] tells_per_hour` (20) tells from one watcher in an hour; what comes past it that hour is
said in one line ("and 7 more"). A mail or notification handled is never told twice. One look judges at most the oldest
`judged_per_look` (25) of them, and reads at most 50 mails: the rest of a flood is left unjudged, is
not written down as handled and does not move the look's place, so the next look judges and tells it; the row says how
many were left (item 3130). A look ends at 180 seconds, between two mails or in the question it waits for, and
says so on the row with how far it came ("it had dealt with 3 of the 7 new ones (2 told)"); an item it was telling is
told and written down first. One question of the main model has 30 seconds of its own, under the look's and not the 420
of `[agent] model_call_timeout_s`, which is for a run's step and which one stalled answer could outlast the look with:
a question that is not answered is a mail the model could not judge. A watcher that fails (no account, a refused token,
a provider that cannot be reached) says so on its row, with the error, tells you once when the failure starts and once
when it clears, and tries again no sooner than five minutes later; a look cut by its time limit is on the row only,
since the next look takes the rest on its own. The others look on (item 3130).
Nothing looks while the emergency stop is engaged. A watcher switches on and off on its row, and at most 20 can be made.

**What a tell is.** A push to your phone (title: the watcher's name; text: the mail's sender and subject with the
model's line, the notification, the event), the same in your conversation with yourself when iMessage is on (see
[Telling you](#telling-you)), and a line kept in the chat **Watchers**, which the tap opens: the chat shows
in the sidebar, unread, with the newest tell as its last line. The line is a run that no model made (its goal says which
watcher and what kind, its result is the tell), kept by `RunManager.keep_notice` and marked untrusted: what a third
party wrote is in its result only, never in its goal, which a later run in that chat would take as yours. A tell that
could not be kept (a run is at work in that chat, one of the daemon's own too, item 2522) goes out all the same and
opens Scheduled tasks.

**The run a watcher starts.** With **Tell me and start a task**, each item told starts a run, in a chat of its own named
for the watcher and the item, at most `[watchers] runs_per_hour` (5) an hour from one watcher: a tell past that goes out
with "no run", and a run that cannot start is said in the tell, not lost. The run's goal is your goal text and nothing
else. Its first message holds the item in the fence of the mail tools, with where it came from and how to read more of
it (a message's id, for `mail_read`), and your goal after it. It is a task nobody watches (its questions are left, as a
schedule's are), in the default approval mode (`[policy] approvals`), and **it is marked untrusted from its start**:
what a stranger wrote set it off, so what reaches other people or lasts asks first, whatever the preset. In `yolo`
nothing asks, but a yolo run marked untrusted has the main model check what it does (see [Safety](safety.md#safety));
keep the default approvals for a watcher that starts runs unless you want it to act alone. Its end is told as any run's.

The watchers' settings are in `[watchers]` of `defaults.toml`: `enabled`, `tick_s`, `tells_per_hour`, `runs_per_hour`
and `judged_per_look`.

## On its own

**Dot works for you on its own while the Mac is idle** (item 715, an idea of makecindy/cindy's companions). The **On its
own** card under the watchers in Scheduled tasks has its switch (off until you switch it on) and Dot's own list: the things it
means to do for you, each with why it helps you, where it stands (to do, doing now, done, let go) and how many runs
tried it; a row opens the chat of the run that did it. A run puts a thing on the list with the tool `todo_add` (a
follow-up its work calls for, something you asked to be done later, a chore it noticed), and takes back with `todo_drop`
one it put on it itself by mistake, or lets go of the one it works on that you said not to do (item 878), with why (item 821: the look of 2026-10-29 listed an empty "placeholder" it could
not take off, and the run that was then given it changed Dot's database to close it). A run's `todo_add` refuses a title
of one word (words counted by their spaces, so a task in a script written without them is refused too), or the same as
its reason: it says no work; your own box takes what you write. A run given a thing ends as it is done; Dot marks it
done, or to try again when the run failed, and the run is told never to change the list or Dot's database itself. You
put one on it with the box at the card's foot; **Remove** takes a thing to do off it, **Again** puts back one that was
let go. The card's title folds the rest of it away, its switch and its count (**On · 2 to do**) still in sight, and
opens it again; the browser keeps the choice (item 929).
A thing moves only from where it stood when it was read (item 1048): one let go while its try was being weighed stays
let go, and one let go before its run started is not started.

**When it works.** The scheduler looks at every tick. Switched on, it starts one of its runs when none of the Mac's runs
works, nobody touched the keyboard, the mouse or the trackpad for `idle_minutes` (10), `gap_minutes` (15) have passed
since its last run ended, the emergency stop is not engaged and fewer than `runs_per_day` of its runs started in the
last day (0, the default, sets no limit; counted from the runs the database holds, so a restart of the daemon does not
count from none). One of its runs works at a time. When macOS cannot say how long the Mac has been idle, nothing starts,
and the card says so. In `peak_hours_utc` (two hours of a weekday in UTC, such as `[12, 18]`, a provider's dearer hours;
none by default) nothing starts but an urgent thing of yours, as while you use the Mac, and the card says the hours in
the Mac's time (item 826: Ollama Cloud's price outside 12 to 18 UTC on weekdays, and all weekend, is half); a run under
way goes on, and the schedules keep their times. A thing you put on the list yourself with `[URGENT]` in its title or
why (in any case) goes before the older ones and may start while another run works or you use the Mac (item 809); a
thing a run put on the list, or one that came of content third parties can author (a page, a mail), is never urgent,
however it is marked. It does the oldest thing to do, in a chat of its own named after it (in no list of the sidebar, item 2763, unless it waits for you or works; a thing of the same name goes on in the chat of the last, once no
run works there, and starts marked when that chat's last run read outside content, item 952); with nothing to do, it looks for work every `look_every_hours` (6) with a research run (in
one chat, *Looking for work to do for you*, which each look continues, starting marked when the look before read
outside content; item 952), which reads what it remembers of you, the record the morning brief reads (what waits for you, the
runs
that failed since the last look), the titles of your newest chats and the list (a thing let go with why, so that it is not listed again in
other words; why is quoted only when the run that wrote it read nothing third parties can author, else it says so), and puts at most three things on it: none you said not to do, which it searches its memory for first. That run is a research run: it writes nothing but its list, its notes and Dot's memory, as any
research run may. The look runs on the default model, `[models] main` (item 2725: one model of every task; before it, `look_model`
named another one, and an old setting of that name is ignored): it judges what is worth doing, and is a small share of
what this work spends (8% on the owner's Mac, 2026-10-29 to 11-01); the things are done on the default model too. Each thing done is listed to it with its day and what
came of it (the first line of its run's answer, quoted only when that run read nothing third parties can author, item
911), and it reads the last count of this work (below). A thing a run puts on the list that is like one done or let go
in the last 14 days, by meaning with the embedder of the memory (a cosine of 0.73 or more between the titles) or by
words without it (0.6 of the shorter title's words), is refused with what that one was and what came of it: the run
puts it on the list only with `again_because`, what is new since, which the thing's why keeps (on 2026-10-30 to 11-01
the look listed the CV's summary four times in other words, and each run rewrote it again). Its record quotes no words a
third party wrote unless it starts untrusted: the chats it names are the
ones a person started (a watcher's, whose title carries a mail's subject, and Dot's own are left out), and a thing on
the list that came from such content is counted, not quoted; the runs whose words the record does quote give it their
taint, as the brief's do.

**How it does a thing.** The run first checks, on the thing itself (the file, the page, the mail), that the work is
still to do, as the note it came from may be out of date, and once it is done it brings that note or plan up to date, in
the copy the others are made from (item 912). Its list's tools are on from its first step, so that a thing you said not
to do is let go at once rather than asked about. The run is a task in `[initiative] approvals`, `yolo` by default
whatever your own mode is (item 756: in `ask`, a run of its own asked to put a thing on its own list and waited on
nobody), nobody watches it (a question it has is left for you, as a schedule's is), and its goal is Dot's words, "On my
own initiative: …": the main model takes none of it as your instruction, in that run or in a later one of its chat, a
resume too (`auto` asks you what reaches others), and a thing that a run put on the list after reading content third
parties can author (a mail, a page) is done by a run that starts untrusted, so that in `yolo` too the main model
refuses a message, a post, a payment or an upload that no word of yours calls for (item 525). A run that read nothing of
the kind (a thing from your own chats) is checked by nobody in `yolo`, and a message, a post or a release it decides on
goes out as it decides, which is what `yolo` means (item 443); a payment waits for you (item 2069, your word of
2026-11-28: "Yolo modda hiçbir şey sormasın, sadece ödeme işlerinde sorsun"): it is handed to you, free mode on or off
(item 2140). `[initiative] approvals` set to `auto` or `ask` has such a run ask you first.

In a chat Dot opened on its own initiative, three steps wait for you in every mode but `yolo`, `auto` too (item 850,
your word of 2026-10-30), unless free mode is on (item 922, [Safety](safety.md#safety)). In `yolo` they go unasked since
item 2069, and a run of Dot's own initiative, `yolo` by default, sends, posts and puts a change live by itself:
- a message sent for you: an email, a chat or text message, a reply;
- a post in your name;
- a project's change put live: a deploy to production, a pull request merged, a push that names the main branch
  (see [Safety](safety.md#safety)).

This holds for every run of that chat, as the owner's answers in it start runs too, and for the runs they delegate.
- The question is yours alone: the main model never answers it, and a rule of yours that allows the step does not
  answer it either.
- Its card shows the step as the policy reads it, and your yes is for that step.
- Nobody watches Dot's own run, so it does not wait (item 922): the step is kept for you as a card in its chat, for 30
  days, and the run is told to keep its draft as it is to go out (a mail saved in Drafts, a post or a release left
  ready), to go on with the rest and to say where the draft is. The same step again is that card (one step of a kind
  waits in a chat at a time but for a command or a script, as its references change). Your yes on the card starts a run
  in that chat, or reaches the one at work there, which then asks you before such a step rather than keep it. That run
  may do the step exactly as the card showed it, once and in that run only, for a command of the shell or an
  application's script. Any other step (a Send button of a page, a terminal's line, an MCP call) is never met again as
  the card showed it, so there your yes has the run open the draft, and the step itself asks you once more; so does any
  other send. The yes binds the command as the card showed it, not the files it reads: a command that sends a file of
  the workspace sends it as it is when you say yes. Skip refuses it until you write there. Past 20 cards waiting in a
  chat (or the chats of one schedule) and 50 in all, a send is not kept but refused, its draft kept, and the run says
  so. A run of yours in that chat (your answer to it) asks you, and a send of it you do not answer in time is kept as a
  card too.

In `yolo` every chat asks you before a payment alone, which is handed to you: your own chats, a schedule's or a
watcher's chat and one nobody watches (items 2069 and 2140).

A thing is not put on the list twice: not while it is to do or being done, nor for 30 days after it was done or let go.
Done, it is marked so with the first line of the run's answer and you are told ("Dot did on its own", the push, the
desktop, iMessage when it is on). A run that failed leaves it to do, up to `attempts` (3) runs; then it is let go and
you are told. A run that finds you said not to do the work (a rule of yours it remembers or read in a chat) does none of
it and lets the thing go itself, with `todo_drop` and your words as the reason; it is not tried again, and you are told
once. ("Dot let go of a thing you said not to do", item 878: on 2026-10-31 a look listed a chapter of a thesis its owner
had said never to touch, and three runs each refused it before it was let go). A try that gets its thing done is never
stopped for what it spends (13 of 55 done on the owner's Mac spent more than 5 million tokens, one 14.3). A failed try
that spent more than `retry_under_tokens` (5 million, every model call of the run counted) is a costly one: its note
says what it spent, and a second costly try in a row lets the thing go and you are told, before its `attempts` are used
up (items 913 and 916: three tries of one application spent 31.6 million tokens on a puzzle its form asked for, each
finding what the one before had); a try the daemon's stop or the emergency stop cut off neither counts as costly nor
breaks the row, as it was not let finish; a try that left you a question stays to do. Each try after the first is told how the
one before ended (quoted only when that run read nothing third parties can author) and goes on from what it found
rather than doing it again. A thing let go while its run worked, by that run or by you,
stays let go however the run ends. A run you stopped lets it go at once; one the daemon's stop or the emergency stop
ended (the stop of every run, or the STOP file the run saw as it worked, item 790) leaves it to do; one the daemon was
doing when it shut down is to do again when it starts, and one it was doing when it stopped without shutting down (a
crash) counts that try, so a thing that brings Dot down is let go after `attempts` tries. A thing tried as often as
`attempts` allows, after the limit was lowered, is let go, and you are told. A thing whose run the owner resumed is left
to that resume while it works, and done once it ended done; another message in its chat is no sign it was done. A thing
whose chat holds a question or a step left for you, unanswered, or a run at work, is not started again in another chat
(item 868), the urgent ones too; its tries are not used up while a question waits. A run of its chat that goes on from
its last one takes it over: a resume, the run your answer to its question started, or the one your answer to a step it
kept started (each carries the goal of the run it goes on from; a message you write is a goal of its own). Its end is
the thing's, as one of its own runs' is: done, the thing is done and you are told; failed, that is a try; stopped by
you, the thing is let go. A question you skip, or a step whose time ran out, ends the wait, and the try that left it
stays counted: a thing whose last try it was is let go then, and you are told.

**What it came to.** Every `review_every_days` (7; 0 never), once a thing was done or let go since, Dot puts on its list
"Count what my own work since … came to" and does it as a thing (item 914). Its run is given what was done and let go
since the last count and what that cost (the runs, the failed ones, the tokens), looks where an answer would be for what
was sent or put live (the mail, the page, the account), and writes `own-work-review.md` in the workspace: each thing and
what came of it, the counts, and what is worth more of its time and what to stop. It sends nothing; you are told as of
any thing done, and the next look reads the file.

The settings are in `[initiative]` of `defaults.toml`: `idle_minutes`, `gap_minutes`, `look_every_hours`, `attempts`,
`runs_per_day`, `approvals` (`yolo`; `ask`, `auto` or `supervised` make its runs ask as yours do), `peak_hours_utc`,
`retry_under_tokens` and `review_every_days`; the switch and the time of the last look are kept in the
database.

### Objectives

**Experimental (Deneysel).** See [Maturity](maturity.md).

**Dot keeps what you want moved forward over time** (item 908): an objective is a title, why it matters and how
progress is judged, with dated lines of progress that only grow, and it is active, done or dropped. Dot's own runs keep
them with `objective_add`, `objective_update` (a line of progress, and the status) and `objectives`, in the tool group
`todos`; a run of an agent, and one another run handed its work to, has none of them, as it has no list of its own. A
run writes one down for what you asked for or plainly want, up to twelve active at once.

The look for work and the morning brief read the active objectives, each with how it is judged, its newest line of
progress and the work orders that serve it (see [Work orders](agents-and-campaigns.md#work-orders)), and the orders
waiting for review or for you; the look is told to prefer work that moves an objective forward, and the brief says how
they stand. What a run wrote after it read content third parties can author (a page, a mail) is marked: it is Dot's note
and not your wish, the look and the brief count it and do not quote it, a run that reads it back gets it fenced and is
marked as having read outside content, and such a run may add a line of progress but never change where an objective
stands (done, dropped); a run that read nothing of the kind does that, when you ask. The Agents page shows the active
objectives at the top of its **Work orders** part, read only.

**Continuing work** (item 1227). An objective that is continuing work (a client pipeline, a weekly report) also says
how it is done, each part optional: `sources` (where its facts come from), `rules` (what its decisions follow),
`evidence` (what shows a step done), `exceptions` (what is handled otherwise or brought to you), `next_step`, and
`record`, the workspace file that is the one record of its items. `objective_add` and `objective_update` set them (an
empty text clears one); a run reads them with the objective, and the look for work and the brief read its next step and
record. A run that read outside content may set the next step, never the rules, sources, evidence, exceptions or
record, and the next step it set is marked: the look and the brief count it and do not quote it, until a run that read
nothing of the kind sets it again. The run that sets one up takes these from what you said and from two or three of your real cases (a mail you
sent, a reply you got, a lead you skipped), and asks only for a part none of them shows; a one-off task gets none of
this.

The ledger tools an earlier version had for that record (`pipeline_*`, item 1227) were removed (item 2771): no real run
had used them, and a model carried five more schemas for them. A record file that still holds their block (between `<!--
dot:pipeline:start ... -->` and `<!-- dot:pipeline:end -->`) is left as it is; nothing reads or changes it, and a run
keeps the record with the file tools.

## Telling you

What Dot tells you on its own, the brief, the watchers, a model whose account ran out of money ([Models](models.md),
item 1207) and Dot's own health (the nightly report and the check after an update, items 2486 and 2487: see
[The daemon](daemon.md), "Health in use"), goes through one function, `tell_owner(bus, title, text,
url, kind, subject)` in `dotagent/notify/owner.py`: a title, a line or two of text, the route of Dot's own pages that a tap opens
(`#/runs/<id>`; an address of anything else is refused, so that nobody whose words are in a tell can send you
elsewhere) and which kind of tell it is (`brief`, `checkin`, `watcher` with the watcher's id, `initiative`, `system`). It is an event of Dot itself, `owner_told`, live only like the other notices (see [The
daemon](daemon.md#the-daemon-the-web-ui-and-the-service)): the web push sends it to every subscribed phone, the page
shows it as a desktop notification where those are on, and the channel router of [Channels](channels.md) (item 582)
sends it into your conversation with yourself while iMessage is on and a number is paired; any way to reach you added
later listens for the same event. The event is not stored: what is kept is the run it opens, and a line of the ledger
below.

**What you do with a tell** (item 1743). Each tell that goes out, and the end of a run or of a schedule's run that the
phone is told of, is kept as a `tell_sent` line (its kind, its subject and its route, nothing of its words; the events
table under the pseudo-run `_tells`, no table of its own), and what you do with it as `tell_response` lines. Within half an hour
(`TELL_WINDOW_S`) of the tell, it is **acted on** when you wrote in the chat its route opens or put a reaction there, **opened**
when you opened that chat (the page marks it seen, from any device, which is what the daemon watches), **dismissed** when you
closed its notification unopened (the page reports a desktop notification closed without a click; a push closed on a phone
is reported through a window of Dot that is open, and is otherwise counted as ignored), **ignored** when the half hour ended
with none of these, and **pending** while it runs. A tell whose route is not a chat (the schedules page, the phone's
settings) cannot be seen opened: it is counted apart (`unmeasured`) and left out of the share. *Precision* is the share of the
tells opened or acted on among those whose half hour has ended. `GET /api/tells` answers the last 30 days per kind and subject
(a watcher's id), and Scheduled tasks shows it: a line in each watcher's row and the panel **What you do with its tells**
under Dot's own initiative. It only counts; nothing Dot tells, and no cap of a watcher, changes by it.

**On iMessage** a tell is one message, marked with a zero-width space, of the title (a title Dot gives in your
language, item 918), a colon, the text and the link to the page it opens
(`#/runs/<id>` or `#/settings/schedules`, at the address of the links of the channel, the name `[server] reach` gives and never
one that carries the access token; with no such name there is no link, item 611):
*Your morning brief: Nothing needs you today. https://…/#/runs/…*. It is masked of the secrets Dot holds and sent as
plain text, and it is never read back as a command, since every message of Dot's in that conversation starts with the
mark
(and the link that Messages may split off its end is Dot's own too, see
[Channels](channels.md#what-dot-reads-and-what-it-does-not)). A channel gets at most one such message in twenty
seconds (`ASKS_APART_S`, the pace of its other lines): a watcher that tells several things in a row is told as its
first one, and the rest as one message when the twenty seconds are over, *Bank mail: and 3 more*, which links to the
newest. A tell that waited alone goes as itself. With iMessage off, or no number paired, nothing is sent there, and a
tell that was held when it was switched off is let go; the phone's push and the page's notification are not changed by
it.

## The API

| Route | Purpose |
| --- | --- |
| `GET /api/brief` | the brief as its card shows it: whether it is on (its schedule exists and is switched on), `time` and `days` (read from the schedule's cron; `custom` when that was changed in the list to a time the card cannot show), your `lines`, the `zone`, its `schedule_id`, when it fires next and last fired, how the last firing went, the run to open (`last_run_id`) and how many mail and calendar accounts are signed in |
| `GET /api/watchers` | the watchers, in the order they were made, each with its choices (`kind`, `account`, `words`, `minutes`, `action`, `goal`, `check`, `enabled`) and how its looks go: `primed` (its first look is made), `looked_at`, `next_look_at`, `last` (what the last look came to), `error` and `error_at` (why the last one failed), `told` (tells in the last hour); never the keys of what it handled |
| `GET /api/watchers/options` | what the form offers: the `accounts` signed in, whether GitHub's token is kept (`github`, never the token), the `minutes` each kind starts with, `tells_per_hour` and `runs_per_hour`, and whether the watchers look at all (`looking`) |
| `POST /api/watchers` | make one, 201: `{"name", "kind": "mail" \| "calendar" \| "github" \| "check", "enabled", "account", "words", "minutes", "action": "tell" \| "run", "goal", "check"}`; 422 for what its kind lacks (mail needs an account and words, the calendar an account, GitHub takes none, a check takes no account and needs `check`, the file name of an executable script in Dot's checks folder, which no other kind takes; a run needs its goal), for `minutes` outside 1 to 1440, and past 20 watchers |
| `PATCH /api/watchers/{id}` | change the whole of its choices, as for a new one; what it handled is kept unless its kind, its account or its check changed, and one switched on again looks at once (404 for none) |
| `DELETE /api/watchers/{id}` | delete it; answers what was deleted; the chats of the runs it started stay (404 for none) |
| `POST /api/watchers/{id}/try` | Check now: one look at once, whatever its time: `{"outcome": {"first", "found", "told", "summary", "error"}, "watcher": …}`; a look that fails answers 200 with the failure in `outcome.error`, and `found` and `told` say how far it came (404 for none; 409 for a watcher switched off, while `[watchers] enabled` is false and while the emergency stop is engaged) |
| `GET /api/tells` | what you did with the tells of the last 30 days (item 1743): `days`, `window_s` (1800), and `rows`, one per kind (`brief`, `checkin`, `watcher`, `initiative`, `run_end`, `schedule_end`, `system`) and subject (a watcher's id, else empty), each with `counts`: `sent`, `acted`, `opened`, `dismissed`, `ignored`, `pending`, `unmeasured` and `precision` (`null` with no tell answered) |
| `POST /api/tells/dismissed` | a notification of the newest tell of a route was closed unopened: `{"route", "via": "app" \| "desktop" \| "push"}`; answers `{"recorded"}`, false when no tell of that route went out in the last half hour or it already had an answer |
| `GET /api/initiative` | Dot's own initiative (item 715): `enabled`, `looked_at` (its last look for work), `idle_readable` (whether macOS says how long the Mac has been idle; without it nothing starts, and the card says so), `approvals` (the mode its runs start in, `[initiative] approvals`, which the card says: item 756), `peak_hours_utc`
(item 826) and `costly_tokens`
(`[initiative] retry_under_tokens`, item 916), and `todos`, what is being done and to do, then what was done or let go in the last two weeks, each with `id`, `title`, `why`, `source` (`owner` or `run`), `status`, `attempts`, `run_id`, `note` and `updated_at` |
| `PUT /api/initiative` | switch it: `{"enabled": true}`; a run of it under way goes on until its end or a stop |
| `POST /api/initiative/todos` | put a thing of yours on the list, 201: `{"title", "why"}`; 422 when it is on it, or was done or let go in the last 30 days |
| `GET /api/objectives` | Dot's objectives (item 908): the active ones, then those done or dropped, each with `id`, `title`, `why`, `measure`, `status`, `notes` (`at`, `text`, `tainted`), `tainted` and the times |
| `GET /api/work-orders` | the work orders (item 907, [Work orders](agents-and-campaigns.md#work-orders)): the open ones first, each as `order` (its record), `agent_name` and `objective_title` |
| `POST /api/initiative/todos/{id}/drop`, `.../again` | take a thing to do off the list; put one that was let go back, its tries from none (404 for none) |
| `PUT /api/brief` | set it: `{"enabled": true, "time": "08:00", "days": "every" \| "weekdays", "lines": [...]}`; 422 for a time that is not `HH:MM`, a line over 300 characters, more than 20 lines, and what the scheduler refuses (too many schedules switched on) |
