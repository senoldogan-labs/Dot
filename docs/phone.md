# Dot on the phone

In the native iPhone app, floating controls such as search and the chat composer use system glass. Turn on
**Settings › Accessibility › Display & Text Size › Reduce Transparency** on the phone to give those controls a solid
background. Questions over the chat use the floating treatment; the same question opened in Watch stays on a solid card.
In the iPhone chat queue, **Add to current task** steers the active task; **Run separately** starts a second task.

Without Tailscale, Dot can also be reached from the phone's own Messages, in the conversation you have with yourself:
see [Channels](channels.md). By voice, where the phone's browser offers it (Safari does; an app added to the home
screen may not, and the page says when the browser refuses): the composer's microphone dictates a message, and Read
the answer aloud in an answer's sheet (hold the answer, item 1064) reads it with the browser's own voice, in the language chosen in Settings › General ›
Voice (item 574; see [the daemon page](daemon.md#the-daemon-the-web-ui-and-the-service)). Safari's own speech
recognition hears the first dictation of a page and at times none after it, so on an iPhone or an iPad the microphone
records your voice itself and your Mac writes it down, on the device, every time (item 626): the Mac needs macOS 26 or
later and Apple's developer tools (`xcode-select --install`), which the page asks it once as it starts. The first time a
language is used the Mac downloads its dictation model from Apple, so that first one takes longer; the voice goes to
your Mac and nowhere else ([Safety](safety.md)). A Mac that cannot leaves the microphone Safari's own, where a later
dictation Safari does not hear says so, names what the Mac lacks, and Reload brings the microphone back (item 616).
A message shows no buttons under it on the phone (item 1064), only the reactions that stand on it: hold a message (about
half a second) and the chat dims and blurs behind it while the message stands sharp where it was (item 2449, as the
iPhone app does): over a message of Dot's float its seven reactions in a round bar, a thumb's size each, with a "…" that
lists what each does in the menu's place; under the message a round menu says when it was sent and how long its work
took, then what the message can do, a row each: copy it, select its text (a hold no longer selects it; the words
selected so take the phone's own Copy menu), quote it, read it aloud, show its steps, edit from here (your own), open
its task. The group moves only as far as the screen needs, and a message taller than the room left shows its start.
Every message can be copied there: what Dot said between steps, and your message while its run works, whose controls
are kept back, have Copy the text (item 1226). A press on the dim or Escape closes it. A reaction does on the phone what
it does elsewhere: a 👎 on a run at work reaches it, a ✋ holds it until you write, a 📌 keeps the message as a note
(item 586; see [Reactions](runs.md#reactions-on-dots-messages)). A drag of the chat to the left (item 2450) slides its
rows a little to the left and shows the time each message of yours and of Dot's was written (18:43) in a column at the
right; letting go springs them back. A scroll, a pinch, a drag to the right and a drag that begins in a table or a block
of code that scrolls across stay theirs. Where a pointer can rest, the time is in a message's foot, which shows as the
pointer rests on it: with no hold there, the foot is the way to a message's copy and reactions, so it stays (item 2571
took the row away in Dot Next).

The web UI is a progressive web app: open it on the phone, add it to the home screen, and it opens on the chat you
were in last (the home the first time, and when that chat is gone; items 286 and 810), with the sidebar's sections, the
chats and the run pages at a phone width. Back from the background, it follows the daemon again at once, and says it is reconnecting only when that takes
more than two seconds. Its colours follow the light or dark appearance
through CSS `light-dark()`, so it needs iOS 17.5 or later (Safari 17.5; Chrome 123 and Firefox 120 on a computer). It
needs to reach the Mac, and a push needs a secure address, so the way there is your own network:

Settings › Devices (items 271, 421 and 565) guides you there a step at a time. Its first card says whether the phone
reaches Dot, **Ready: your phone reaches Dot** with the name it reaches Dot by, or, while a step is left, how many
of the three steps on this Mac are done (*2 of 3 steps done on this Mac*, in words and in a track of three), and holds
those steps side by side, each saying where it stands and offering what does it; it reads Tailscale again every few
seconds while a step is left, so that it follows an install or a sign-in. A step done has a tick, and the one to do now
has its number marked (item 527).
**Tailscale on this Mac**: while it is not installed, **Get Tailscale** opens its
page in the Mac App Store, where a click installs it; while it is installed but not running signed in, **Open
Tailscale** opens its app, which shows its sign-in (`POST /api/phone/tailscale`); when Tailscale cannot be asked, its
app closed or a call that failed, the step says what it said. **Dot on your Tailscale network**: **Set up** has `tailscale serve
--bg <port>` present Dot over HTTPS and writes the Mac's name into `[server] reach` (`POST /api/phone/tailnet`, 422 with
why when Tailscale is missing or not signed in, or when the daemon on that port does not prove it holds this Dot's
key. The check never sends the key to the port); when the tailnet has HTTPS off, Tailscale names the page that turns it
on, and the step offers it as **Turn on secure connections**, then Set up again. **Dot answers to the name**: the
daemon answers to it from its next start, and **Restart Dot** starts it again once you say yes, and says when runs
going on would stop with it (`GET /api/phone` reads the state). The card's switch **Keep this Mac awake while it
charges** (`[server] keep_awake`, `POST /api/phone/awake`) has the daemon hold macOS's `/usr/bin/caffeinate -s`, which
keeps the Mac from sleeping on power while the daemon runs; a closed lid still puts a MacBook to sleep, and when that
stops a task the phone is told *Your Mac is going to sleep* (item 3934). Under it, **Set
up a phone** has the phone's four steps (install Tailscale on it, open Dot in Safari, add it to the home screen, sign in
with a code) beside one QR code that a choice, **Tailscale app** or **Open Dot**, sets to Tailscale's download page for
the phone or, once Dot answers to its name, to its address (also there to type, or to **Copy**), both made by macOS's
own generator (`GET /api/phone/qr/tailscale` and `/dot`); the step marked is the one whose code is shown, and the last
once a pairing code is. **Sign-in code** keeps a row of dots in the code's place until **Show code** makes one (`POST
/api/phone/pairing`): good for ten minutes and for one use, it signs in the app on one phone's home screen, and **New
code** takes its place. Beside a shown code stands a QR code for the iPhone app Dot Next, of
`dotnext://pair?host=https://<Dot's name>&code=<the code>` (`GET /api/phone/pair-qr`: only the code that is good now,
never words of the caller's, and only for the Mac's own key, as a phone makes no code): the iPhone's camera opens Dot
Next with the address and the code filled, and one tap pairs it. Dot Next's Settings are to hold every setting of the
Mac's (the owner's decision of 2026-11-29, items 2205 on, which replaced "what you need away from the Mac"; the table of
every setting and where it stands is in [roadmap/2205.md](https://github.com/senoldogann/Dot/blob/main/roadmap/2205.md)); what the daemon refuses to a phone's key
is shown read only, with the place on the Mac where it is set. Developer mode (item 3020, Settings › General, the
same setting as the web's; [The Dot interface](dot-ui.md) says what it shows) leaves the technical pages and rows out
until it is on. Until the last of them is there the Settings list ends
with "More settings are in Dot Pair on your Mac"; its pages are native (item 1791). The list itself (item 3617) opens with a
headerless group — you, **Access**, **Usage** (how much of the Claude plan's windows is used, item 3765, and the
week's tokens), **Saved** — then **General** (the preference pages), **Connections**
(Connect apps, Channels, AI services, Web search), **Bots** (Scheduled tasks, Skills, Agents), **Devices** and
**System** (Maintenance, Backups, and developer mode's rows), the headers small, secondary and sentence case as
written, as every grouped section's header now is. Every row is one line: an outline symbol, the title, a short
value where the list already has one (the Mac's name by yours, the notes to check on Access) and a chevron.
A search result names its root section under the title: Channels and AI services say **Connections**, for example.
The headerless group has no section label; searching for Access still finds the pages it contains, and Back from
one of those results still opens Access.
The preference pages follow the list (item 3618, slice 1: **Chat**; slice 2: **General**): small titled groups of
one to three short rows — Chat's are **Feel**, **Steps**, **Messages**, **Today** and **Reactions**, General's
**Language**, **Start screen**, **Messages**, **Timestamps**, **Confirmations**, **Problems**, **Voice** and
**Advanced** — with a switch's long explanation as a footnote under its row in secondary ink instead of squeezed
beside the switch, and a choice's explanation as the footnote under its card, so no explanation is lost and the row
stays short: on General, **Ask before deleting a chat**, **Shake to report a problem** and **Developer mode** carry
their explanations that way, and every group ends with its footnote. The list's bell, paintbrush, gear and clock (**Notifications**, **Appearance**,
**General**, **Scheduled tasks**) draw as outline system symbols, as those names do wherever they stand in the
app, and **Channels** wears an envelope, so no two rows share a glyph and none reads filled beside the rest.

A connected app's page in Connect apps has **Choose its actions** (item 3858, `GET /api/mcp/servers/{name}/offered`,
`PUT …/allow`): the actions left on are the only ones offered to the tasks that start after. At least one stays on.

On iPhone and iPad, open **Settings › Scheduled tasks** for **Standing orders**, **Next 7 days** and **Unscheduled**.
Each view is also in Settings search. Back from a search result takes you to Scheduled tasks. A bot's own routines
still show only its tasks. The row of a schedule whose last attempt failed, could not start or was cut off says so,
and its **History** says above the list why one that could not start did not, or that one was cut off (item 3720).
The list follows a change made on another device or by Dot at once. A form that was opened before such a change is not
saved over it: it says so, and shows the newer state once opened again (item 3662).

**Connect apps** (items 1861, 1862 and 2998) is the place to find and manage connections. On the web,
it is the former **Connectors** page; existing bookmarks still open it. In Dot Next it is available from Settings, the
home and the composer. It brings the service catalogue and custom connections together with a **Manage plugins**
link and an **iPhone apps** section. Calendar, Contacts and Location still use iOS permissions. The web shows the
last report from the iPhone, but only Dot Next or iPhone Settings can change those permissions. For a service, tap its
row for the connection details or to disconnect where Dot can take the access back. Custom connection addresses or
commands appear only in **Details**. Device pairing is still separate. There a Mac application's step is started from the phone and answered
on the Mac, and a connected app, 1Password's token or an official sign-in is taken back with Disconnect. A service of
the list that signs in with Dot's own client and moves no money (payment and banking services are added on the Mac,
item 2483) is added and signed in to on the phone, in the system's sign-in sheet,
whose code comes back to the Mac's daemon, which keeps the sign-in, and is authorized again there once its sign-in ran
out (item 2459); its row's pill says Connect, Connecting, Connected or Authorize, and the search lists apps, skills and
installed plugins (items 2460 and 2473), as the web's Connect apps page does. A service connected there is offered to the
next task without a restart of Dot. A plugin's server that is not approved yet stands above the services under
**Waiting for your approval** (item 3735): its sheet shows what it runs or calls, what it is given and the secrets it
asks for, with **Approve with Face ID** and **Not now**; approving starts it at once
([what the approval covers](extending.md#plugin-server-approval)). Its **Built in** section switches **Web research** (`PUT /api/mcp/servers/{name}/switch`, item 3397), which writes `[builtin_mcp] web_research`: turning it off stops `web-research` at once, removes its page-reading and site-crawling tools from tasks that start after, and skips its search rung in `web_search`. To add an app by address, tap **Add an app by address**, give it a name and its https address, and confirm with Face ID (item 3511): the daemon issues a one-use challenge for that name and address (`POST /api/mcp/servers/challenge`, a paired phone only) and adds the server only with that phone's Face ID signature over it, then tries and signs in to it as for a catalogue service. A server Dot starts as a local command, a key or client typed in, and a non-https or local/private address are refused with the reason shown, and stay on the Mac, as does adding any other connected app, an official sign-in or a key. Its **Maintenance** shows, with developer mode on,
Dot's version (with whether a deferred restart waits on the Mac) and Dot Next's version; with it off the restart note
moves to the updater row. It always shows the daily **Program updater** schedule and last
check with any newer program waiting, **Pinned packages**, the provider programs' compatibility (Claude Code, OpenCode),
a note that updates are installed on the Mac only (items 3394, 3495: the updater and pin rows read `GET /api/updates`, the restart note `GET /api/status`), and **Continue after restart**,
which is `[agent] resume` (item 1790; `PUT /api/agent/resume`). Under **Access › How Dot asks** (the Permissions page), read rules in the order Dot checks
them. Open a rule to see what it matches and how often it decided a step in the last 30 days. To add a rule, describe
the action and choose **Ask me first** or **Leave it to me**. Dot shows the draft and checks it against past steps before
you can save it. An open rule has its switch and, for a rule that lets steps through, **Delete**, which asks once
(item 3856; `PATCH` and `DELETE /api/rules/{id}`). The phone changes a rule only so that Dot asks more (below): a rule
that asks is switched on only, one that lets steps through is switched off or deleted only, and one that holds back a
later pre-approved rule not at all; the page says which. The phone neither moves rules nor adds one that lets steps
through.
Its **Safety** section (item 2205) switches on the sandbox of Dot's commands (`PUT /api/shell/sandbox`) and switches
the extra checker on and off (`PUT /api/judge`, which needs the Google key to go on); the sandbox stands greyed once
on, as switching it off is done on the Mac (the daemon refuses a phone's off, item 678), while a phone may switch the
extra checker off as well as on (the owner's decision, item 3191). Switching the checker off asks once, in plain
words, what stops happening: the second look at the clicks and steps no rule knows and at what a task in goal mode
claims, and that steps the checker would have asked about may go ahead without asking (item 3195).
**Settings › Backups** shows when the Mac last backed up its database, how many copies it keeps, and the names, dates
and sizes of the newest ten. The page shows the Mac's recovery directions, not a restore button. If the Mac cannot
read the folder, the page says so rather than showing an empty list.
**Channels** (item 2208, under Bot) shows the iMessage channel as it stands (on or off, the numbers and addresses
paired, what keeps it from working) with **Check now** (`POST /api/channels/imessage/poll`), switches **Progress
messages** (`POST /api/channels/progress`); switching iMessage and pairing a number are ways into
Dot, which the Mac's own token alone opens (item 670), so the phone shows them read only. **This Mac** (Access ›
Devices) switches **Keep
the Mac awake while it charges** (item 2209, `POST /api/phone/awake`); making a pairing code and removing a phone
stay on the Mac. **Web search** (item 2210) lists the engines web_search asks in their order and the ones that
are off; an engine's menu moves it, turns it on or off and tries one search, and a search API's key is saved or
removed, write-only as AI services' keys are.
**Memory** shows first, only when there are any, the **Proposed notes** that scheduled tasks, watchers' tasks and helpers
held back instead of saving (items 1865 and 3856, `GET /api/memories/waiting`): each note whole, which kind of task
proposed it and when, its goal, a mark when the task had read outside content, and **Save** or **Dismiss**. Then come
the notes by heading (facts, preferences, commitments, item 2996), then **What Dot knows about you** (item 2211, `GET` and `PUT /api/memories/owner`): Dot's lines, which
the night rewrites, read only, and your own lines, added (**Tell Dot something about you**), changed or deleted here and
kept as you write them; then **Notes about you** (item 2297, as on the Mac): a note a task saved from a page asks
"Saved from a page Dot read — is it right?", and **Right** vouches for it in one tap, **Edit** opens its editor and
**Forget** sends it to the trash. Settings › Access's row and its Memory row say how many wait ("1 to check").
**Skills** first lists what Dot and its bots learned from their own work, when there is any (item 3858,
`GET /api/skills/learned`): a bot's skill is shared with every bot or kept to its own, a resting one is used again, and
one is deleted after a yes. Below it (item 2212, `PUT /api/skills/elsewhere`; renamed from From other AI apps in
item 3271) it lists each skill
of the Mac's other agents as a row folded shut; tapping it opens its details and the switch that adds or takes it back.
The fold's chevron sits inside the row's trailing gutter, in the glyph ink; it turns down when the fold opens, and
stays still under Reduce Motion (item 3564).
Their connected apps are listed below, and one is added on the Mac alone (Dot runs its command outside the sandbox,
item 678), though one added can be taken back here. **Maintenance › Snapshots** switches
the Mac's window captures and their capture and feedback settings (`POST /api/snapshots/settings`). **Maintenance ›
Speed** and **Open source licences** (item 2214) show the Mac's Speed table for the last day or week and the licences of
what Dot uses, read only; Speed's **Day by day** (item 2305) shows each day's numbers of the last 14 days as the web's
does (`GET /api/diagnostics/daily`): a section a group, a row a number with today's value, its change since yesterday
and a bar a day.
**Health and version** (Developer mode) shows the Mac’s **Health checks**. When Dot runs as a Mac service,
**Restart Dot** confirms and shows its connection status as it starts again. **Restart when idle** asks first, then waits
for current tasks and background work to finish. If one already waits, the app shows that instead of asking again.
A waiting request is not confirmation of a restart. **Mac service** reads the service owner, job, last exit, watchdog
and pending restart on open and pull to refresh. An unknown reading shows the Mac’s reason; older versions without
the route omit this section. Install or fix the service on the Mac with `dotx service install`.
In **Health checks**, confirm **Run full check** to include the Mac’s browser launch. Opening the page reads the last full result and its time; it does not start a full check. If the reply is lost, the phone reads back without starting a second check; the Mac forgets this result when Dot restarts.
With **Developer mode** on, **Settings › System › Problems** shows Dot’s problem book: open problems first, with
counts, dates and notes. Tap a row for its evidence. **Look now** checks the Mac’s record without repairing anything.
If the check is refused or fails, the page keeps the last book it loaded and explains why. **Access › Plugins** lists the gallery's plugins by popularity under a large title, with a search
button and Featured, All and Installed chips (item 3614). Each row names the publisher and marks the plugin's state,
and opens the plugin's own page: its marks, stars, category, skills, installed and gallery versions, its actions and
its homepage; the list reads the gallery again when the page closes.
Installed also lists the plugins Dot reads that are not the gallery's, under "Not from the gallery". Install asks first,
naming what the plugin adds and its repository @ short commit (item 3449). Remove and Revert ask first and move the
removed plugin, or the version a revert replaced, to the Mac's Trash.
**Maintenance › Diagnostics** leads with a rolling 24-hour health summary (`GET /api/diagnostics/health`, item 3395) — tasks, tool and log errors, when it was read, and one concrete next step for the worst finding — above Dot's processes, disk use,
pauses and the last 300 lines of a selected log with secrets masked on the Mac. Filter or copy the shown lines.
**Access › Browser** chooses the Chrome and profile Dot uses, the window and page settings, and whether tasks can
use the browser. Sign in opens the sign-in window cast to the phone, where taps, scrolls and typing finish it; Done closes it. The cast stands on black in either appearance, so the sheet's bar, address field and keyboard button draw in the dark look over it, each a 44 pt target (item 3646). Clear and Delete ask before removing a profile's sign-ins and site data. A phone's key is not held back from these settings, as it is not from yolo (item 678).
In **Agents**, Dot stays first and your bots and group chats share one list, in the same order as Home. Bots keep their
faces and roles; group chats keep their bots' faces, the group's name and purpose. A row opens its profile, Dot's row
Dot's.
**Ready-made bots** and **Handoffs** are below the list. Handoffs (item 3857, `GET /api/team`) are what Dot and your
bots asked each other today, the newest first, each with its answer; a row opens the chat the work belongs to. A bot's
Edit page also holds what it never does, a line each.
Its **Vault** (item 2118, Access › Passwords) is the web's
Settings › Vault on the phone: the logins, cards and contact details grouped by kind with their counts, a search that
finds an item by any of its words, **New item** (a login, a card or a contact), and a row that opens its form to change
it or to delete it, after a confirmation (`GET`, `POST`, `PUT` and `DELETE /api/vault/items`). A secret goes one way:
a password, a login's notes, a card's number, expiry, security code and name typed on the phone go to the Mac's
Keychain and are never read back (`POST /api/vault/items/<id>/reveal` answers this Mac alone), so
a saved one's box stands empty and keeps it unless something is written in it; a card's number is checked as it is
typed, as the web's form checks it, and grouped in fours (an expiry takes its slash) as each key lands, however fast
they come (item 2279); VoiceOver hears the brand with the box's name ("Card number, Visa"). Importing a CSV export
stays on the Mac, as reading a saved password does: both are in Dot Pair.
Its **AI services** (item 2054) starts with **Default model**, the model a task takes when it names none, chosen with
the chats' picker (item 3856, `POST /api/models/main`), then lists each model provider with
the state of its key (connected with its last four characters, none, refused at its last check) and adds, replaces,
checks and removes a key, write-only: the key goes to the Mac and never comes back ([Models](models.md)). Dot Next's composer records your voice (item 1802): the
microphone turns it into a recorder (✕, a live waveform, a clock, ✓) and ✓ puts the words in the box; they are written
down on the iPhone (Apple's Speech, on the device: no audio leaves the phone) or, when you choose it in its Settings ›
Voice, on your Mac (`/api/voice/streams`, as the web page does). A pause while you speak loses nothing: Apple's
recognizer closes what was said before it and starts the next words from empty, and the composer keeps both, in
order (item 2048). Settings › Voice also orders the microphones voice input
takes (a wired or Bluetooth one is named the first time it is used). **Talk to Dot** (item 2739) is in Dot Next
too, as the call button beside ⋯ in the chat's header (**Call <name>**, items 2744 and 3802; a new chat the Mac has not
named yet has none, since Talk needs the chat's ticket). Until the owner picks Gemini Live, the call is the iPhone's own
(item 3952, `Data/PhoneCall.swift`, its rules in `Data/PhoneCallRules.swift`): the phone's recognizer writes the words
down, a pause of 1.3 s sends them as a message of the chat, the phone's best voice of the answer's language reads the
answer, and nothing goes to a voice service ([Voice](voice.md)). A Gemini Live call is as on the web
([Talk to Dot](dot-ui.md#talk-to-dot-item-2652)): the app asks the Mac whether Talk can start (`GET /api/voice/talk`) and says why not in the web's words (that line, and dictation's, stand over
the capsule with an ✕, never between it and the box; credit used up at the voice service is said plainly, item 3809, and so is a limit reached, item 3816), asks for the
chat's ticket (`POST /api/voice/sessions`), and opens `/api/voice/live` with the phone's own key, which the guard takes
there with no `Origin`; the microphone goes to the Mac as 16 kHz samples and the voice comes back as 24 kHz samples
(`DotEngine/Voice/Talk.swift`, `Data/TalkSession.swift`). While it is on, a call screen covers the chat
(`Components/CallScreen.swift`): the bot's face in rings that move with the sound, the voice's state, the call's clock,
what Dot heard and what it says, Mute (the microphone sends the Mac silence) and End. What you and Dot say is also written
into the chat as it happens (item 2886; the daemon's runs of the source `voice`, [Talk to Dot](dot-ui.md#talk-to-dot-item-2652)):
the chat's stream carries them as it carries a typed chat's, and your line is drawn as your message as the Mac writes it
down (the live `heard` events, `ChatProjection.heard`, in place of the run's goal until the run ends; the work line says
nothing while the line is not settled), so the chat under the call screen is whole when the call ends. A gear at its top right
(`gearshape`) opens *Voice settings* (item 2767, `Components/CallSettingsSheet.swift`), the same as the web's
([Talk to Dot](dot-ui.md#talk-to-dot-item-2652)): the voice (eight, labelled female or male), the speaking speed (Slow to
Very fast, told to the voice model, no audio sped up) and the background (Plain, Aurora, Polar night, Midnight sun,
Nebula, Sea, Dark), each in the same words and order as the web and kept on the phone (`Data/TalkSettings.swift`). The
voice and the speed go to the Mac in the socket's address (`?voice=Kore:fast`); a change during the call opens a second
socket in the new voice, with a ticket that joins the call, and the first closes once it is up. The living backgrounds
are drawn with `MeshGradient` and a `TimelineView` (`Components/CallBackdrop.swift`), pause when the app leaves the
screen and stand still under Reduce Motion; over any but Plain the screen is dark and its words use the call's own light
inks, with the state ring in the same ink. **Show Dot** (item 2844) is the third button of the call screen, a camera labelled *Show Dot* between Mute and End
(`Components/ShowDotView.swift`, `Components/ShowDotCamera.swift`, `Data/ShowDot.swift`): it asks for the camera on the
first tap only (`NSCameraUsageDescription` says that the photo goes to the Mac and to the AI model of the chat's run), opens a
capture view on the rear camera, and one photo is taken at the shutter. The photo goes at the size of any photo of a
message (about 1,600 px) through the one upload route of attachments, and the app names it on the Talk socket
(`talkShowMessage`, a few dozen bytes), so that the Mac puts it in the chat and tells the voice; the owner's spoken
question about it is then the only owner instruction, and the run that reads it is read-only and tainted
([Talk to Dot](dot-ui.md#talk-to-dot-item-2652)). The capture session sets
`automaticallyConfiguresApplicationAudioSession = false` and has no audio input, so the call's `.playAndRecord` /
`.voiceChat` session and its echo cancellation are untouched, and capture stops when the photo is taken, when the app
leaves the screen (the background, the lock, a sheet), when the call ends, and when the camera is interrupted. The
states are a pure machine (`ShowDotMachine`) that `ShowDotTests` holds. The audio session is a voice chat's
(the system's echo cancellation, the speaker unless a headset is in); a call or Siri, the app leaving the screen or a
removed phone ends the session with a line that says so, and a task it started goes on, its answer in the chat. A
microphone that sent the Mac no frame in the first 3 s, or an audio engine that does not run, ends it too, naming the
microphone's format (item 2743). What the app saw of its own audio goes to `POST /api/voice/report` at the start and
the end, as the web page's does, with the microphone's rate and channels, the frames sent and its loudest level
(`input_rate`, `input_channels`, `frames_sent`, `mic_level` in `talk_page_report`). `ios/Next/scripts/e2e_daemon.py
--talk` serves Talk with a stand-in for Gemini Live that logs what it heard each second (`talk_stand_in_heard`), for a
check from the simulator with no Google key. The same by hand:

1. The daemon stays on the loopback address. With Tailscale on the Mac and the phone, `tailscale serve --bg 8765`
   presents it as `https://<mac>.<tailnet>.ts.net`, with a certificate of its own, to your tailnet only.
2. Put that name in `[server] reach = ["<mac>.<tailnet>.ts.net"]` and restart the daemon: a request with that `Host`,
   and a page from `https://` that name, is served like a local one. `dotx url` then prints the signed-in address for
   the phone too (the token stays in the fragment). Settings › Devices lists the address (item 267).
3. On the phone, Settings › General › Notifications on (on an iPhone in Dot added to the Home Screen and opened from
   there, where alone iOS lets a page take notifications; its Safari tab says so, item 501): the browser subscribes to
   the daemon's web push, its subscription taken as the browser sends it (`expirationTime` is iOS's to send and Dot
   keeps nothing of it, item 548), and from then
   on the daemon tells the phone what the desktop notifications say, in the same words, page open or closed, and while
   you look at that run on the phone too: the rule that keeps a notification quiet while you look at its run holds for
   the notifications of a page, not for a push; a tap opens what it tells of (item 1070: Dot comes to the front and opens the chat that asks, or the page the
   notification is about, itself; with no window of Dot open, Dot opens there). The phone also hears what no page can, as
   it happens before a page is back: the daemon started again after it did not stop cleanly (it was killed, crashed or
   ended with an error; it leaves `<home>/daemon.running` while it runs), with how many runs that cut off. The daemon
   signs the pushes with a key pair it makes on first start (`<home>/vapid-key.pem`), naming the project's page as
   who sends them (Apple refuses an address it cannot reach, item 992; the signing library's own check, narrower
   than RFC 8292, is off so that it takes a page's address, item 1019), and logs what a push service that refuses one
   answers, naming the subscription by its address's host alone (item 3727: the rest of the address is its secret, and a
   paired phone reads the logs); subscriptions live in the store
   and go when their push service says they are gone; a service that is busy or failing (429, 5xx) is asked once
   more a second later. A subscription whose keys cannot encrypt a message is refused
   (422), and one stored before that check is dropped with a warning while the others still get theirs. A subscription
   is taken only at a push service of a browser's maker (item 1311): `[notify] push_hosts` lists them, by default
   Apple's (`web.push.apple.com`, `*.push.apple.com`), Google's (`fcm.googleapis.com` and `android.googleapis.com`, by name: a `*.googleapis.com` entry would take Cloud
   Storage buckets, which the caller names),
   Firefox's (`updates.push.services.mozilla.com`, `*.push.services.mozilla.com`) and Windows' (`*.notify.windows.com`);
   an address anywhere else is refused (422) with the host and this setting named, for a phone's key as for the Mac's
   token, because Dot posts each push, signed, to that address. A browser on a push service that is not listed is one
   more line in `[notify] push_hosts` (your list replaces the packaged one, so keep the defaults you still use). A
   subscription stored at a host that is not on the list (before this check, or a host taken off) is not sent to, and
   is kept, with a warning in the log. A subscription made with a phone's own key belongs to that phone and goes when
   the phone is removed, as its APNs device does; one made with the Mac's token belongs to none and stays. Settings ›
   General › Notifications off drops the subscription. Only the key that registered a subscription changes it (item
   3727): another's `DELETE` is answered 404, as for an address nothing holds, and its `POST` of that address 409, and
   the subscription stays as it was; the Mac's token changes those of no phone. A browser keeps its subscription when it
   signs out, so one that signed in with another key meets that: switching notifications on then gives up the address and
   subscribes anew, and switching them off ends the browser's own subscription, while what Dot keeps of the old address
   goes when its push service says it is gone, or with the phone that registered it.

4. [Dot Next](https://github.com/senoldogann/Dot/blob/main/ios/README.md) is the native SwiftUI app for iPhone and iPad on iOS 26 or later. Three roots
   stand under a floating glass bar at the foot (item 3615): **Chats**, **Tasks** and **Settings**, as icons
   without words (item 3804; VoiceOver says each name, and a long press shows it large at the accessibility text
   sizes), the chosen one filled on a darker pill, with the round write button beside the bar; there is no Bots root. Chats opens
   under a large **Chats** title at the left with one round glass search button at the right (item 3616), which
   opens the search field at the foot and focuses it; no field stands there until then, and its ✕ closes it (item
   3804). The three roots share one head: the root's large title at the left of the navigation bar's own row, with no
   empty row above it (item 3810). Tasks lists the chats at work now, each with **Stop**, which ends what the chat's own
   Stop ends without opening it, then the scheduled tasks, the next to start first, each with its next start, or that its
   last tasks failed, and its switch (item 3626; a tap opens its edit, **Manage scheduled tasks** the page of all), then the newest chats
   (item 3905). At its foot, while something works, **Stop everything**
   asks once and engages the Mac's emergency stop; Tasks and Settings then offer **Release the stop**. It is never kept
   for later: with the Mac out of reach it says so. The bar hides
   over a pushed chat and while the keyboard is up. Settings is a root of its own, no sheet and no close button
   (a card in a chat that names a setting still opens its page as a sheet). A notification, a push or a link
   opens its chat over Tasks if you're on Tasks, so Back returns there. From Chats or Settings it opens over Chats.
   On a cold launch, the app opens on the start screen the owner picked
   (item 3619; Chats by default, Tasks standing on the Tasks root, Dot's chat pushed over Chats), the
   owner's bots (items 1881-1885): Dot as an ordinary plain chat row pinned at the top of **All** for good
   (item 3625; no swipe to hide it, and its menu offers no pin, hide or delete) and one row
   per agent with its face and its latest line (a swipe to the left on a bot's row, or Hide in its menu, hides it, item
   2465: it stands in the one **Hidden (N)** row at the end of the list, which opens them with Unhide and a tap that
   opens the bot; its schedules, watchers and runs go on, as the toast says, with Undo, and while one of its chats waits
   on the owner it stays in sight; the flag is the Mac's, `POST /api/agents/{id}/hide|unhide`, the same on the web; a
   group chat's row hides the same way (a swipe, or Hide in its menu), with the flag on its team, `POST
   /api/teams/{id}/hide|unhide`, item 2882, and stands in the same Hidden list; a
   chat list's rows swipe the same way, to the left for Hide where they offered Delete, which stays in the row's menu
   with its confirmation, the hidden chats behind the list's own **Hidden (N)** row, `PATCH /api/threads/{id}`
   `hidden`, sent through the outbox and shown at once), the write picker's **New bot** row (below) making a new agent that greets in its chat (from its name, what it
   should do and its instructions, which **Write instructions**, or Create with them left empty, has the Mac's main
   model write to be read and edited before a second Create saves the bot, item 2150, or
   from a template, item 2061: `GET /api/agent-templates`, its questions answered and its suggested schedule added switched
   off, as the web's Agents page makes one; Dot's own first, then the catalogue's by category with a search, item 2286,
   `GET /api/agent-templates/catalogue`, a catalogue bot's page saying where it comes from and the actions it starts
   with; at their head **Describe what you need** takes a sentence and shows the two or three bots that fit it, each
   with a line on why, or makes one for just that job after three questions at most (`POST /api/agent-templates/match`,
   item 2688: the questions say never to type a password, a code, a card or account number, and the answers fill the new
   bot's form, which Create alone makes); or from a profile pasted or the address of its file, item 2287,
   `POST /api/agent-templates/import`, which fills
   the form with its actions shown and **Give it every action** to lift them) or a group chat (a team of the owner's bots, or a ready team, item 2061:
   `POST /api/teams`, `/api/agent-teams/{id}/use`; Home puts bots and group chats in one list after Dot, with no separate headings.
   Pinned rows come first, in pin order. Rows that need you, are working or have an unread chat come next, then the
   rest. Within each unpinned tier, the latest activity comes first. Hidden bots still have their **Hidden** section at the foot.
   Each section, the pinned rows and the rest, shows its first three rows (item 3572): rows that run, wait on you or
   hold something unread count first and never fold, and a quiet **Show more (N)** row under them shows the other N;
   when open it reads **Show less**. Each section keeps its own choice on the phone, across launches.
   A bot that exists only as a member of a team (no chat of its own with the owner, however the bot and the team were made; the
   Mac's `team_only`, items 2892 and 3808) has no row of its own on Home: it is reached inside the team, and Settings › Agents
   still lists it. One you pinned, and one with something unread or waiting on you, does show.
   At the end of a root list, and of a page pushed from Settings (item 3893), the last row clears the visible floating
   bar; a hidden bar reserves no gap. The bar and the write button hide over any chat pushed from a root, a chat opened from Settings' own pages (Agents, a group profile, a schedule's history) included, and come back when the last chat goes (item 3669). On pages pushed from Settings and on a bot's profile, the back button keeps its glass without shading the full width of the page (item 3630).
   Connect apps is a row of Settings (Connections), not a button at the foot of Chats (item 3804). Beside the bar the
   round write button, as high as the bar (item 3948), opens **New chat** (item 3951): **New group chat** and **New bot**,
   then the bots — Dot first, then the others, each with how many of its
   chats are unread and how many are working — to open a bot's **Main chat** (or its empty chat when it has none) or a
   **New chat**, the empty chat above it that makes nothing until a message is sent there. A long press on the button
   opens Dot at once, as its row does (item 3573). There is no "+" on
   Chats or Tasks, and no Tasks | Chats switch or Settings switch for Tasks — Tasks is the bar's middle root.
   A row opens the chat it describes (item 2840): the unread chat of the bot, or of the group, else its main chat (the chat
   that moved last on a Mac that names none, and an empty chat after Start fresh). The row's last line, its time and its Done
   mark are that same chat's. A muted row points at no unread chat. A chat that waits on you has a row of its own in **All**
   (below), so its bot's or group's row says nothing of the wait there; in the search and on the Hidden page, where no such
   row stands, the row says **Needs you** and opens that chat (item 3907). The **Unread** chip opens the one unread list, the chats that need
   you or hold something unread (item 3127). No filter sticks: the home goes back to every chat when nothing is
   unread any more and whenever the app returns to the foreground, while opening a chat and coming back within
   one stay keeps the filter.
   A group keeps its bots' faces and is read again when you return to Home or pull to refresh. A chat a team leads is the team's, not Dot's, item 2277: the team's row says where it stands as a
   bot's does (Needs you, Working…, else the last line of its latest chat, else who is in it), with the time, always shown, and the unread dot, and opens its main chat (item 2650) under the team's own header, the pill its bots' faces and its
   name; Dot's row and Dot's chats no longer carry it. The pill opens the group chat's profile, the one a bot has (below; its chats open
   in place); the Chats button on its composer lists the team's chats (item 2722, below). A chat opened from
   Settings › Agents, from Activity, from a team's Bots, from a schedule's history or from the new chat's day
   strip opens under the same header of its bot or team, pill and ⋯ menu included (item 3647); a chat no bot's
   or team's list holds (a task's, a deleted bot's) opens as Dot's, as it does from the home. A group chat opens on the team's main chat
   and has no New chat, as a bot (item 2650): **Start fresh** in its ⋯ menu and its profile's Chats
   (`POST /api/teams/{id}/fresh`) leaves the main chat for the team's empty chat in place, whose first message starts
   the team's new main chat; a Mac from before item 2650, which names no main chat, opens the team's latest chat, and
   its ⋯ menu offers **New chat** instead (issue 1861: that Mac has no route for it), which shows the team's empty chat
   in place, its first message starting the team's next chat. A group chat's row held has a bot's menu (item 2326):
   Pin and Unpin (pins share the same order as bots) and Mute, kept on the phone by the team's id; Mark as read
   while one of its chats is unread; Group settings, its profile; and Remove…, which asks first and removes the team
   alone (`DELETE /api/teams/{id}`: its bots and its chats stay). A team with no chat yet, and one just made, opens as a
   new chat does, item 2225: the team's faces over the composer, with photos, files, the model chip and the chat's
   settings, its first message starting the chat with the team, `team_id`, on the same screen;
   a team is removed on the Mac), a bot's chat under its
   own header and menu, with a **Chats** button in the capsule over its composer (item 2722, which replaced the strip of
   chips under the header that item 2241 drew): it is there when the bot has another chat, shows the number of its other
   chats that work, wait on the owner or are unread, and opens a bottom sheet with the one chats list of the bot (item 2983; "All chats" is gone, and the profile's Chats row opens the
   same page): the chat list of the app (`ChatListView`: the Pinned and Needs you heads, the other chats flowing with no head, Dot's own work and Hidden, a search, a
   swipe and a menu per chat; each section shows its first three rows with **Show more (N)** and **Show less**, remembered
   per section, and its chats at work, waiting or unread count first and never fold, item 3572) with every chat of the bot, the open one included; **Select**, on the bar's trailing edge so the
   sheet's ✕ stands alone on the leading one (item 3518), turns the rows into checks, with **Select all** beside the ✓, **Pin** and **Delete…** (one confirmation for all the chats ticked, one `DELETE /api/threads`
   for them, which the Mac refuses whole while one of them has a run under way), and **Show more chats** at its end reads the
   next hundred older ones from the Mac (`GET /api/threads/view?limit=`, up to its 500); it stands during a search too, as
   at the end of **Hidden**, whose rows fold to three with **Show more (N)** and **Show less** like a section's, remembered
   on the phone. A search's **Hidden (N)** row counts the hidden chats it matches and opens those alone, with **Unhide**;
   a full window at the Mac's 500 ends with **Showing your latest 500 chats.** instead (item 3583). A tap shows that chat in place, as a chip did.
   The same button stands on a task pushed over a bot's or a group chat and in a helper's sheet over it (item 3596),
   counting the owner's other chats exactly as the owner's screen counts them, and a tap there opens the same list;
   choosing a chat goes back to the owner's screen and opens it there, never pushed on the pushed chat.
   A group chat has the same button, listing the team's chats (item 2758): its team's bots working for a run
   are the capsule's Helpers: its people segment is the icon and the done/total count alone, even while the run waits
   on them — no "Waiting for N helpers" words beside it (item 3780); VoiceOver hears the wait in that segment's label.
   Any chat's helpers are reached from that segment alone (item 3954): its list names each with its face and how it
   stands, and a row opens the helper's chat in the sheet; no strip of chips stands under the header.
   The chats with something unread or waiting on you are reached from the home
   narrowed to them, a chat's row each with its face, title, last line and time (items 2731, 2756 and 3127: the one
   **Unread** list, the **All** word bringing every bot back; a home row whose newest chat ended done and is unread says **Done** in the
   accent, with a larger dot for any other unread). A chat whose task (a lane) ended unseen counts as unread, its
   capsule's tasks segment counts that task with the unread dot and its **This chat's tasks** sheet marks it, until the task is opened
   (item 2756); when that one lane is the chat's only unseen thing, the home row and the unread list open the lane
   itself instead of its parent chat (item 3126), while several unseen lanes, or the chat's own unseen end, still
   open the parent; when the owner opens that parent from its Home row or a row of the Unread list with several
   unseen lanes, or with the chat's own unseen end and at least one unseen lane, its **This chat's tasks** sheet is already open on
   arrival (item 3602); any other way into the chat (search, notification, a waiting row on All, a link, going back; a waiting row on the Unread list counts as a row of that list)
   opens no sheet, and a lane waiting on the owner opens nothing by itself (its band and notice say so); each row of the This chat's tasks sheet, and each helper of the Helpers sheet, wears the face of the bot
   at work on it and says its name (a plain helper "Helper"), never its provider or model, and a work order's hand-back
   is one line with the bot's face whose words open as Markdown (item 2760), its profile (avatar, name and Edit for its name, role, instructions and avatar (item 3515), Library, Computer with what it does on the Mac,
   a ⋯ menu with Pause bot and Resume bot for an agent (`POST /api/agents/{id}/pause|resume`, item 465), then
   Routines, Manager review, Activity, an agent's approvals, reasoning effort, actions and instructions, and a Notifications switch that is the phone's own count of its unread chats and what waits
   on the owner on the home: the Mac has no push setting per bot; the bot and group profiles share a layout,
   `ProfileLayout` in `ios/Next/App/Profile.swift`, item 2289: the header (the face, a group's overlapping faces, the
   name, one line, a bot's role or a group's purpose or "Group chat · N bots", and Edit), Chats (Start fresh and Chats,
   at the top, items 2730 and 2983: every chat is behind its Chats row, the same list as the Chats button's sheet;
   no recent chats are listed on a profile, item 3505), the notices,
   Library and Computer, Configure and Notifications, in that order, with the
   same rows; what is one's alone stands among them (Chat with a bot, an agent's settings and Dot's Mac below Configure); a group's Library is its latest chat's,
   its Computer follows its chats' runs (Dot's, leading the team, on the Mac), its Set up the group holds Bots (each opening its own profile),
   Routines (the schedules whose chat is one of the team's, by their `thread_id`; one is made by asking in a chat of
   it) and Activity (the runs of its chats and what its bots did for them,
   by the rows' `thread_id` and `root_thread_id`), its Notifications switch counts by the team's id, its notice says
   when no bot is left, and its Edit renames it, says again what it is for and names its bots in their order, dragged,
   taken out or put in (`PUT /api/teams/{id}`); Pause and the manager review (of all the bots, made
   from one of them) are a bot's alone; no profile has a model row or a Work section, items 2734 and 3505: a bot's runs take the
   chat's model, else Dot's main one, and the work orders are read on the web's Orders part), and Settings as its own root under the floating bar (item 3615); a bot's unread mark counts the
   chats held with it, not Dot's own work (its schedules', its initiative's, what it sends the agents; the pre-push
   hook's code reviews, the helpers' chats and the work sent to a bot are in no list, items 2464 and 2718, but a helper's or a bot's work while it waits on the owner; a code review asks nobody, item 2761), which marks it only while it waits on the owner, and a tap on a bot opens its main chat
   (item 2609: `home` of `GET /api/agents`, the chat the Mac keeps as the bot's one chat, item 2608; before the agents
   are read, its latest such chat, item 1912), and holds it: a newer chat of the bot shows only in the list, Dot's own
   work in a section of its own at the end, item 1923. A bot on a Mac that keeps main chats has no New chat: **Start
   fresh** in its chat's ⋯ menu and in its profile's Chats (`POST /api/agents/{id}/fresh`) leaves its main chat for an
   empty chat in place, whose first message starts the bot's new main chat; the old chat stays in its chats, the search
   and its link, and nothing is deleted. A Mac from before item 2608, which names no main chat, opens its latest chat as
   before and offers **New chat** in its ⋯ menu instead (issue 1861: that Mac has no Start fresh route), which pushes the
   new chat screen as before. A bot with no main chat on a Mac that keeps them (none yet, or after Start fresh) opens on
   that empty chat.
   One rule decides what needs you and what counts as unread, here and on the web (item 2843, `Sync/Bots.swift`,
   `tests/fixtures/needs_owner.json`): a chat needs you when an ask waits in it (a helper's or a task's among them) or its
   run is blocked on one, and it is always counted and listed, in a hidden chat, a muted bot's or a bot's own work; the
   chats you hid and the chats of a muted bot or group add no unread count. The Chats sheet of a bot or a group and its
   Chats button count by the same rule, here and on the web (item 3125, `tests/fixtures/bot_chat_rows.json`). A bot's or a group's row in
   the home's search and in Hidden opens the chat it describes, as its home row does (item 3080).
   A bot's chats list has no pencil. The app keeps a new chat's
   half-written words per bot (item 1914), and its choices as the web keeps its home's (item 3582): the mode, model,
   choice for one message and plan first ride with that bot's or team's draft and are put away once a message goes,
   while the reasoning level per model, fast mode, approvals and goal mode stand on the phone until changed, so a
   new chat opens on what was last kept. They are the phone's alone, never sent to the Mac as settings, and unpairing
   clears them with the drafts. Each row says where it stands, strongest first: Needs you in the accent while
   an approval, a question or a secret waits, Working… shimmering while a run works, its time always shown (item 3519),
   Waiting for N helpers while the run waits on them, Waiting · what works in the background (a helper let go, a
   background command, its loop), else its last line, with the unread
   dot; Dot's face wears a ring while one of its chats works or waits on the owner, and a bot's face lives while a chat
   of it works, in its row, its profile, its chat's header and the live line, and a chat row of the whole list wears its
   face, Dot's, its bot's or a team's avatar, living while that chat works (items 2129 and 3519; a bot's or a group's own list wears none) (a short bob, a glance to one side
   and back every few seconds, a blink, a flip about every 16 s, each face at its own moment; still at rest, waiting on
   the owner or failed; a slow glow instead under Reduce Motion; drawn only on screen and while the app is in front, all
   faces on one clock, at most 30 frames a second, which stops when no face moves); the home's search opens with chips over it (All, Messages, Bots, Files: the bots, and under their own heading
   the group chats found by their names, item 2277, the chats by their
   titles and what they say, and the files attached to them or written by their runs, three of each under All with See
   all), a message opening its chat at that message with Find in chat on its words, scrolled to it and briefly ringed; a file
   opening the chat at the message carrying it, also ringed; a result whose message is no longer loaded opening the chat
   with a calm sentence (item 3577); all from the list's rows, which carry
   `helpers` and `background` and are read again when a chat's revision moves, item 1920; chats selected together are deleted
   in one request and leave every screen at once, coming back if the Mac refuses, and the list refills with older chats
   after a deletion, item 1964-1965; Settings › General › Language chooses English or Türkçe whatever the iPhone's,
   item 1966. Settings › General's **Start screen** picks where Dot Next opens on a cold start: **Chats** (default), **Dot's chat** (Dot's main chat, or the chats list while Dot has none) or **Tasks** (the Tasks root of the floating bar, items 3615 and 3626; a stored Today choice opens it too); the choice stays on the phone (`PrefKey.startScreen`), never sent to the Mac, and a pending link or notification, or a last chat left open, still opens first (item 3619).
   The last chat can still open when the bots list is empty or the Mac cannot be reached. If you have already
   switched tabs, opened a sheet or group profile, or started a search, a late answer will not take you back.
   If the bots and groups cannot be checked, the phone opens the saved thread without changing its owner (item 3670).
   The owner card in Settings opens Profile, where you can edit your name and Dot's name and see the paired Mac.

On the iPhone's Chats root the filters are capsule chips under the title, **All**, **Needs you**, **Working**
and **Unread** (item 3616, replacing item 3519's underlined words): the chosen chip is filled, each narrower
chip's count stands inside it when there is one (**All** lists bots and groups, so it carries none), and nowhere else on
the page (item 3907: no pill floats over the list with the unread count), each chip is a 44 pt target, and the chips
stand on one line that scrolls sideways when they do not all fit, never wrapping one chip onto a row of its own. The web sidebar keeps its own.
**All** keeps the usual pinned chats, bots and groups. A filtered row names and opens the exact chat, and stands
as the home's own rows stand (item 3272): its owner's face — Dot's, the bot's in its colour, or the group chat's
bots — at the same size, spacing and pitch as in **All**, never the neutral person glyph.
A filter with no chats shows one empty state in the list's place, centred under the chips: an icon from the app's
own set in the quiet ink, a short title and one calm sentence; it follows the chosen text size, and VoiceOver reads
it as one element (item 3562).

While chats wait on the owner, **All** lists them directly under Dot's row (items 3624 and 3625): no band
stands there any more. Each waiting chat is an ordinary chat row — its owner's face and its title, its second line in
the warning tone naming what it wants (**Approval needed**, or **Question** and the question's short topic from the Mac,
such as **Question · Pick a day**, item 3895; VoiceOver reads the same after the title), and a small accent dot where the
time stands — and a tap opens that chat on its ask. With no preview (an older Mac) the second line shows only the kind
and ask count. The rows come one per waiting chat, the one that moved last
first, under Dot's row and above the bot and group rows; **Needs you** keeps its count and lists the same waiting rows, and the
**Unread** filter puts them before ordinary unread chats. `homeRowsWaitingFirst` orders the rows with the waiting
ones first (`ios/Next/App/Home.swift`, unit-tested); `waitingCount` (`Sync/Bots.swift`) counts the **Needs you** word,
the Chats badge and Needs-you section (`ListProjection.needsYou`) by one `needsOwner` rule; the **Unread**
chip counts `unreadCount`. The rows read `ask` from the list response already read: no new route or launch request.

Below Dot's row and the waiting rows, **All** shows the **First steps** card while Dot is fresh (item 3595, the web's item 811):
titles only, a check on a done step, the count done, and **Hide** to put it away for good on this phone. A step
opens its page (General, Access › Vault, Channels, Devices, Connect apps; the last opens Dot's chat). Home reads
`GET /api/assistant/first-steps` once when it appears and once on the return from Settings; no polling.

A bot has one profile, the same from its chat's header, from Settings › Agents and from a team's Bots (item 3647).
It shows its face, role and status, and no recent chats, model, connected apps or skills (item 3505): its chats are
behind its Chats row. **Chat with** and the bot's name, the first row of Chats, opens its main chat; an agent that has
no chat at all greets you in its first one, and after Start fresh the row waits for the next main chat. An agent's
role and instructions are edited from **Edit**; below **Advanced** its approvals and reasoning effort are picked
(item 3613), its **Actions** row opens the actions it may use, All actions over a switch a row (item 3628), and long
instructions stand folded to their first four lines behind **Show all** (item 3565). Dot's profile has none of these
settings and no Edit. A chat opened from a profile reached through Settings › Agents or a team's Bots stands under
the bot's header.

   A chat opens from what the phone holds and catches up from its last event. Answers stream in. A file named in
   an answer opens in a preview sheet, an image zoomable, a PDF's pages, a video or a sound playing with the system's
   controls as it streams from the Mac in ranges (item 2671), a text by its format (Markdown drawn as an
   answer is, its tables as grids and its source a tap away; JSON laid out; code coloured, numbered and never wrapped;
   plain text that wraps), a CSV or TSV file as a grid whose header stays in sight, or a file's facts (for a kind
   neither shows, "Files of this kind are not shown here." in the phone's language), each drawn as it
   scrolls into sight so a file of 200 KB or 5,000 rows opens at once, its end scrolling clear of the floating Open on
   Mac, Share and Save to Files, item 2098; every file a chat names opens in that sheet (item 2781), a bare name first matched against where that chat's own runs wrote or read it, so a file made outside the workspace opens too, under the same place rules (item 3307): a path in any form in an answer or in the owner's own message (backticks, lists, a link's label, a bare or bold name, a name with spaces, a `#` tag; found by the web's rules, `fileParts` in DotEngine's `AnswerReferences.swift`, both held to `tests/fixtures/file_recognition.json`, item 2847), the document, voice note or clip the owner attached, and a file a work-log step wrote, each from a tap, and a changed sound or video plays in the sheet where a diff stays in the change sheet; the ⋯ menu copies the path or the contents, wraps a source's lines, saves a picture, sound or video to Files (a sound or a video is written to disk as it arrives, one copy at a time, at most 200 MB whatever the Mac says its size is, and stopped and removed when it fails or the sheet closes; item 2849) and shows a file in the Finder on the Mac; a link is its site's own icon before the words it was written with, a bare address
   shortened to its site or, for a GitHub pull request, `#1012` after the GitHub mark, or, for an account's page on X,
   GitHub, LinkedIn or Instagram, the handle after the service's mark, and opens in Safari's in-app
   view, the icons asked of a site only once the answer is whole; nothing is listed under the answer, items 1935 and 1961; a
   table's long cells wrap inside their rows and its columns fit the screen. Changing the chat's text size or typeface
   makes the table fit its columns again (item 3453). The chat shows what Dot needs from you
   above the composer. What the chat says about itself has two shapes (items 3783, 3806 and 3807), both centred, with no icon,
   no fill and no warning colour, in quiet inks that stand back behind the messages (item 3854): a **notice** is a title
   with the lines that say why and small text buttons under them, for a run that failed, was stopped, was cut off, met a
   limit, waits on you, ended partly done or not verified, for a
   refused card and for hosts a run added to a program's scope; an **event** is one quiet line, for a changed model (by its name in the model list), a bot that was
   stopped, a routine's replayed steps or a permission given. A scheduled command that worked shows what it printed; one that failed says
   "The command ended with exit code 1." with its output behind **Details**, never the raw `[exit 1 in 5.3s]`. The small marks that say
   something waits for you (the Experimental badge, a memory note from outside content) wear a trace of the theme's warning tone, never a fixed
   amber (item 2890). It supports queued messages, drafts, attachments and dictation. Held, a message stands sharp over
   the dimmed, blurred chat (item 2449): Dot's answer with its six reactions over it, a "…" listing what each does, and
   both with their menu under them (Quote, Copy, Select text, Read aloud, for yours when it was sent and Edit from
   here, and for a finished answer **New chat from here**, item 2866: a chat of its own with the same bot, holding this chat up to
   and including that answer, opened in place with a line at its top, "From" and the first chat's name, that leads back; the first
   chat stays as it was, and a tap sent again after a failure makes one chat); a hold no longer selects an answer's words, Select text does, and its sheet shows the answer as the chat draws it (bold, code, lists, links, no Markdown marker) with every part of it selectable and copied as plain words (item 2891); VoiceOver reaches it as the message's "Message
   actions", and a press on the dim or VoiceOver's escape closes it. With VoiceOver on, an open chat says when
   an answer has finished (its start, as plain words) and when a card asks something (its title and what it asks);
   words still being written, older messages and what the chat held as it was opened are not said (item 3903).
   No row stands under a message (item 2571): its copy,
   its reactions and its time are the hold and the drag; under Dot's answer only the reactions that stand on it show, a
   tap taking one back. A drag of the chat to the left (item 2450) slides
   its rows and shows when each message was written in a column at the right, springing back as the finger lifts; the
   scroll, the swipe to the right that quotes and the edge swipe back stay theirs. A quoted message stands in a card of its
   own over the writing row (item 3863): a bar and the sender's name in the sender's colour (blue for you, a bot's own),
   the first two lines of its words and a round cross that drops it; the box keeps its size. In the sent message it
   stands inside the bubble, over your words, with no name when the phone no longer holds the message it was taken from. Live Activity taps and task
   notifications open the linked run's chat. The latest link or notification tap wins, including during launch
   and when both name the same run. If a notification's chat cannot open, the current chat stays on screen. The chat
   opens under who has it now (a deleted bot's chats are Dot's), a sheet of the home closes for it, and an answer of the
   Mac that comes after you opened another chat takes you nowhere (item 3743). A tap is
   never carried to another pairing (item 3739): one made while not paired is not opened, and the pairing screen says so;
   one that waited more than ten minutes for the key to be read is let go.
   Type `/` to see the commands and skills you can use. Type `@` to find bots, groups and signed-in accounts; in an existing chat,
   it also finds other chats. Each bot's row wears its own coloured face, Dot's row Dot's face and a group's row its
   bots' faces, as a chat's row wears its owner's (item 3508). Bots and groups show what they do when a role or
   purpose is available.
   Type more letters to filter the list. Tap a row, or use the arrow keys and Return on a hardware keyboard. Escape closes
   the list. Picking a command or mention puts its words in the message box without sending it. A mentioned bot or
   team wears its small face and its colour as a tag over the box while typing and at the head of the sent
   message's bubble; a name nobody has stays plain words (item 3778). Where a new chat has no
   task to stop or ask aside, `/` offers `/plan` and the skills and starters already available there. The lists are read
   when a composer opens, not on each letter (item 2999).

   When a file preview shows a photo, the phone limits the bytes as they arrive, even if the file changed on the Mac.
   The full-screen attachment shows up to 4096 pixels on its long side; sharing the original file preserves its detail.
   A byte-verified picture can still be shared or saved when it is too large to draw. A PDF copy uses every page
   at the resolution sent by the Mac; the phone never offers a lower-resolution or partial PDF as the file.
   Site icons are read up to 512 KiB and drawn at up to 96 pixels (item 3664).

   With a hardware keyboard, Settings › General › Messages chooses what sends: **Return** sends and Shift+Return adds a
   line, or **⌘Return** sends and Return adds a line (the default). An open command list takes a plain Return first;
   Shift+Return always adds a line, and ⌘Return keeps sending in both choices. On a touch screen Return always adds a
   line and the round send button sends (item 3542).

   A hardware keyboard also has the web's four shortcuts (item 3556): **⌘K** goes Home and puts the cursor in its
   search (on an iPad the sidebar stays beside the chat), **⇧⌘O** opens Dot's empty new chat from anywhere (a sheet
   closes first), its composer focused, and creates nothing until a message is sent there — **⌥⌘A** opens Settings ›
   Appearance, and **⇧⌥⌘A** moves to the next colour scheme (System, Light, Dark) and says which. **/** searches too, but only on Home while its search field is not
   focused, so it never takes the composer's slash. Holding ⌘ on an iPad lists the four with their names. Touch is
   unchanged.

   **On a bad link**, the app opens from its local cache and catches up with the daemon when it can reach it again.
   The chat capsule and chat list say *Mac asleep or unreachable since HH:MM* after five seconds without contact,
   using the time of the last successful contact. Home says it once under the Chats title in every
   filter state (item 3593): the same unreachable words, then what still works and one next step — *Saved chats
   open, and what you write waits here. Check that your Mac is awake and Dot is running.* It waits the same five
   seconds and goes at once when the link is back. While the link is offline or reconnecting and a read failed
   because the Mac could not be reached (or something else answered at its address), the line takes Home's failure
   banner's place at once, keeping one small **Try again**; Diagnose stays in Settings › Mac. Any other failure
   (a refused key, a server error) keeps the banner and the line stands back, so the two never pile up. Messages and supported queue changes go into a durable outbox and
   send in order when the link returns. A message keeps the same idempotency key across retries. If the Mac says it is
   already sending a message, the phone checks for a receipt instead of posting it again. When a message got no answer,
   one that could not be read or an error, its receipt is asked before it is called not sent; with none to be had, the
   phone says that it could not confirm it. A message sent again that the Mac has taken is answered as taken, though its
   files are gone since (item 3708). Stops and answers to cards
   do not wait behind any of this (item 3889): they are sent beside the messages, at once, also while a file is still
   going up, and nothing made after one of them reaches the Mac before it. A message of the same chat that
   has not left the phone when **Stop** is pressed is not sent after it: it stays under its words as not sent, with
   **Try again**. The **Stop** names the messages that had left before it and have no answer yet, so that one which
   reaches the Mac after it is held in the chat's queue and starts nothing (item 3918). A press on **Send now**, **Send into the task** or **Resume queue** that still waited on the phone is
   dropped by the **Stop**, and the chat says so. Other messages stay in order. What the Mac refuses
   of a stop, a reaction or a queue change is said once in the chat, and a message it did not remove shows again in the
   queue (item 3639). If there is still no receipt after two minutes, the phone
   makes a final check when connected and offers **Try again** if it cannot confirm delivery. See
   [the engine](https://github.com/senoldogann/Dot/blob/main/ios/Next/README.md#the-engine-iosdotengine) for the cache and outbox, and
   [push and Live Activities](#dotnext-push-and-live-activities) for notifications.

   **Gallery** (items 2960 and 3781): open the chat's **⋯** menu and choose **Gallery**, or choose **Gallery** on
   the agent's profile beside **Library**, to see its **Photos** and **Files**.
   Tap a photo and swipe to see another. An item's menu can **Show in chat**, **Save** it to **Saved**, or keep a
   copy on your iPhone: **Save to Photos** for pictures and **Share** for other files. You can also hold a photo or
   file in the chat to save it without opening Gallery. Gallery shows the list it last read at once and reads the
   newest items again every time it opens; pull down to refresh it while it is open.
   Settings › **Saved** opens the same collection as the web. A page Dot shows in a chat carries a bookmark on its
   card and at the top of its full screen: a tap saves it to **Saved** and fills the bookmark, and
   a second tap on the filled bookmark removes it from **Saved** again. In the Saved list, swipe left or hold a
   row, choose **Remove from Saved**, then confirm. Swiping alone never removes anything. Its saved revisions
   are removed with it; the original page or file, its chat and other saved items stay.

   **The chat look** (items 2997 and 3506, the owner's asks of 2026-12-09 and 2026-12-19): in Graphite and Neutral, a
   chat is drawn on white in light and the page's near black in dark (`Palette.chatGround`: the card's tone in
   light, the ground's in dark), with the owner's message in a solid bubble of the ink itself and the ground's
   colour for words (`Tone.ownerBubble`, `Tone.onOwnerBubble`), Dot's in a grey bubble (`Tone.chatCard`: the grey
   the pages stand on in light, the card's tone in dark) and the cards of a chat (an ask, a choice, a shown card,
   the picker) on the same grey. Dot's answer bubble hugs its words up to `answerBubbleFraction` (92 % of the
   row), and the height follows the text; code blocks, tables and pictures may keep the full width. At the top of a
   chat with one speaker its face is centred, round, with its name under it (`ChatHero`); a group chat has none. The
   toolbar's and composer's symbols are semibold. The other themes keep their ground and bubbles
   (`AppTheme.hasChatLook`). The web draws the same in its default theme (`docs/dot-ui.md`).

   **Bubbles as a messenger's** (item 3801, the owner's ask of 2026-12-21): in every theme a message's time stands small
   at the bottom right inside its bubble, on the last line when it fits there. The bubbles of one side that follow each
   other stand close together, and the last of them has a small tail at the bottom corner of its side (`BubbleShape`,
   `bubblePlaces`); a step or a card between two bubbles ends the run. Your own message has ticks beside the time
   (`messageTicks`): a clock while it is on the phone, one tick once the Mac has it, two once the task at work was
   handed it, and two blue ones once the task has read it.

   **Icons** (items 3269, 3341 and 3500): Dot Next carries Dot's own solid-duotone monochrome SVG icon set in
   `ios/DotLook/Sources/DotLook/Resources/Icons.xcassets` as template images that preserve their vectors; `DotIcon`
   names every icon. Each is a 24 pt `currentColor` template taking the ink of its control: most are solid shapes
   with rounded corners and at most one lighter tone; simple glyphs (the chevrons, check, plus, x, search, share and a
   few more) are 2.4 pt strokes, all redrawn as Dot's own shapes (item 3500), so no earlier outline set's licence ships
   in DotLook's bundle. Gallery › Symbols shows the whole set; SF Symbols stay only where the set has no
   match.

   **Its look** (items 2282, 2283 and 3338): the phone starts in Obsidian, near black with a warm pearl action in dark
   appearance and a porcelain ground with a darker warm action in light. It follows the system unless you chose Light or Dark.
   A theme you already picked stays selected. Settings › Appearance › Theme in light mode offers Obsidian and the
   fifteen shared themes in one sideways slider of cards (item 2325), the cards of Color scheme above it, and Theme
   in dark mode under it offers the same cards in their dark look, led by Same as light (item 3552): until a dark
   theme is picked there, a dark screen draws the light pick, and picking the light theme for dark, or the dark theme
   for light, goes back to Same as light. Each card is a small phone in the theme, in its slider's look, its send
   button in the theme's action colour, the name under it and the chosen card ringed; the Color scheme cards show the
   light pick in light, the dark pick in dark, and System split between them. Both picks stay on this phone, never
   sent to the Mac, and the app draws the dark pick whenever the screen is dark, following the system while it is
   open. The sliders run to the screen's edges and snap each card to the page's gutter; two and a half cards are in
   sight, so the third peeks past the edge, and the page opens with the chosen theme second, its neighbour before it.
   VoiceOver reads
   a button per card, its name and "selected"; a name wraps between words and grows with the text size up to AX1 (a long
   press shows it large). A theme brings its page,
   cards, inks and its action's colour, made by `ios/Next/scripts/theme_palettes.mjs` from the phone's own seed colours
   in `ios/Next/scripts/themes/` (item 3404; it reads no web file, and while the web ships
   `tests/js/phonethemes.test.js` fails when the two sets of seeds part), every one held to the
   same contrast as Graphite's in light, dark and Increase Contrast; the choice takes at once, with no relaunch, and stays
   on this phone (the share sheet keeps Graphite). Settings › Appearance › Dot's messages draws Dot's words in a bubble
   (the default) or plain on the page at the full width. Settings › Appearance › Lists chooses how close the rows of the
   home, the chat lists and the grouped lists stand (item 3554): **Comfortable** (the default, room around every row) or
   **Compact** (rows sit closer, for more on one screen). Every row stays at least 44 pt tall, so it stays easy to tap,
   and the choice stays on this phone: it never goes to the Mac.

   **Send to Dot** (item 2143): from X, LinkedIn, Safari or any
   app, a post's or a page's address, a text or up to four pictures go with the words you add, to a new chat with Dot
   or one of your agents, or into one of your eight most recent chats (the list Dot Next keeps, read again from the Mac
   when it answers). The message is kept first in Dot Next's app group (`v2/share-inbox/`), then sent at once with the
   phone's key (`POST /api/runs`, or `POST /api/threads/{id}/queue` for a chat, its pictures through the attachment
   upload) under a key of its own. If the sheet never got as far as sending, Dot Next sends it once connected, even
   days later. If an answer was lost, Dot Next retries with the original key for up to 23 hours from the sheet's
   attempt. After that it keeps the words and files and shows delivery as uncertain. Check your chat first; choose
   **Try again** only to send a new copy. Older saved shares use the time the sheet kept them. A refusal
   (the key no longer taken, a message too long) is said in the sheet, and nothing is kept. A kept message belongs to
   the pairing it was made under, the Mac's address and this phone's id there (item 3739): under another pairing it is
   dropped, not sent. One an earlier version kept goes to the Mac paired when it is first read. A record that cannot be
   read, and a file no record names, are removed after a day.

   **Ask Dot** (item 3607): "Ask Dot Next" or "Dot Next'e sor" from Siri, Spotlight, the Action button or a Shortcut asks for
   your words and starts a new chat with Dot from them, without opening the app; the phone must be unlocked, since
   the words start work on the Mac. It rides the share sheet's route: kept in the share inbox first, then sent
   (`POST /api/runs`) under its key, so offline the words wait and Dot Next sends them once connected, once however
   often they go. Unpaired, nothing is kept and it says so. A refusal for good is kept marked refused and shows as
   **Not sent** with the words, with **Try again** and **Discard**. The words are never repeated back or logged.

On a phone Dot works as an iPhone app does (item 1079): a menu (a chat's "…", a row's "…") is a sheet from the foot
of the screen, its choices in groups and Cancel at the foot; a finger's hold of a chat's row in the sidebar opens the
same sheet, as a right-click does with a mouse; a swipe from the screen's left edge does what the button at the top
left does (back, or the list of chats). In Safari, the system's swipe goes back in the browser's history. A sidebar
link, a notification tap, a toast's Open button and the return home after deleting the open chat replace the current
history entry on a touch screen (item 1321). Links from within a page keep their place, so Back returns to it. A row
of a list and a chat's row darken while pressed, with no grey box of the
browser, and nothing stays tinted after a tap (item 1086: every style of a pointer resting on something applies only
where a pointer can rest, `@media (hover: hover)`, which `tests/unit/test_touch_hover.py` holds), and a sheet takes
the focus itself, so that its first choice is not drawn ringed; a queued message moves a place up or down from its own two 44 px arrows (item 1348: a drag on a row took the swipe
that scrolls the chat, and is gone). Settings ›
General › Notifications reads again what the iPhone's Settings allow when you come back to Dot: before, a switch
turned off by iOS stayed off until the page was loaded again, which a Home Screen app cannot be, and it said to reload.

On a phone the page holds still (item 275). Every page fits the screen's width: a long link, path or word breaks, and
code and tables scroll in their own frame. No page lets the phone zoom into the field that gets the focus: on an iPhone
and an iPad the viewport allows no scale past the first, so a field has the size it has on the Mac (item 311), and on
another touch screen no text field is under 16 px. A double tap does not zoom, and the page does not stretch past its
ends. The app added to the home screen runs to the screen's edges, and
the bar, the sidebar, the composer and the side panel keep out of the rounded corners, the notch and the home
indicator. The bar stays at the top of what is seen, also while the keyboard is up, and the composer, the drawers and
the dialogs stand on what is seen too: iOS 26 can leave the page panned once the keyboard has gone, which left a band
under the composer and the tops of the drawers under the status bar (item 293). On a touch screen a page leaves the
caret for a tap as it opens, so the keyboard comes only when you ask for it, and a message sent by touch puts it away
again, so the answer has the screen; the iPhone app does the same (item 2133).

A phone that comes back to Dot finds it as it left it (item 328). Back from the background, the page makes its
connections again without a word for 8 seconds, as long as a phone's network (a VPN such as Tailscale) takes to wake,
counted from the return even for a connection that broke while the page was away (item 709);
only a connection still not there then shows the bar's pill and, on a chat's page, the capsule over the composer says so
(item 2104), with no note over the conversation, so that nothing read moves as it comes and goes. What changed meanwhile is read again, and only
what changed is drawn again: the sidebar and the helpers keep the rows that did not. Opened again after iOS let it go,
Dot does not wait for the network either: the service worker answers from its copy (below), and while the page waits
for the daemon a curtain shows the chat it opens on, its bar and its composer with the draft, where the chat's page has
them; a chat with Dot keeps its mascot in the middle of that bar while **Show Dot in chats** is on (item 3025). The
curtain lifts once the chat is there, or at once when another page opens, and says that Dot connects only after those 8 seconds. Opened with no link at all
before the phone has kept the code of the page it opens, Dot waits for the link and loads that page then, instead of
saying the page could not open (item 3025). The browser's bar (the status bar of an app on the home screen, Safari's tab
bar) takes the colour of the chat's bar where the chat gives its bar a ground of its own, and of the page's ground
otherwise, in the theme and the scheme on screen.

On a phone Dot reads at a phone's size and takes a finger (item 329). On a touch screen of a phone's width (720 px and
under, or under 500 px high on its side) the body is 16 px, as iOS's own text, a hint 15 px, and only the times, badges
and the like are 13 px; Settings › Appearance's Interface size still scales them all, and code keeps the size chosen
for it. A phone's buttons and fields are 36 px tall and the small ones 32. An icon button answers a finger's 44 px
around it. Work-log rows take at least 32 px, delegated-run rows keep 40 px, and controls such as chips take 32 px.
Links in text sit inline. A switch's 32 by 18 px track (the same as on a Mac, item 1325) sits in a 48 px box (item 337).
A tap anywhere on most settings rows turns the switch. In **Settings › Rules**, tap the Free mode or command sandbox
switch itself. Where a page names a setting
of the config file, it says what it is in words, the key after it in faint type.

Every screen was looked at on a phone, shot a screen at a time at 390 by 844 (item 606): what is tapped without being a
button is 32 px or more (the buttons of the details' head, the name of a file a run changed, the star of a model, a licence's
notice); a toast stands under the bar, across the page, and never over the composer, its send button or the stop button
of a run at work; a sentence with a button beside it (the browser's sign-in notice or Appearance's layout defaults) gives the button a line of its own; a note the owner decides on (a forgotten one) has its buttons under its
words; the
file's panel keeps the room for the file's name, and Open on the Mac is its icon; a file open over the whole screen
keeps its head (its name, Close and its views) under the status bar and the Dynamic Island (item 1006); Add and Cancel in a service's key form
have space between them; a ready team the owner has already says so under its words, which have the card's width; and
the name of a plugin is not cut by an ellipsis while there is room for it, which WebKit did to every name of two words.

On a phone the settings open on one sheet (item 995, the owner's ask of 2026-11-05 for one plain sheet; before, a list
of seven sections, items 330 and 845), which Settings at the foot of the sidebar leads to (item 1328; before, your initials at the top of the home): Access
(item 2623), General, Appearance and Snapshots, then the groups Agents (Agents, Web search, Scheduled tasks;
the sidebar has no Schedules icon, so its page is a row here), Connections (Connect apps,
AI services, Channels), Maintenance (System, Problems, Diagnostics, Speed) and About (Open source licences), and under them the first
steps while one is left (item 996: over the rows they came late and pushed a row from under a finger). The pages Access
holds (Rules, Memory, Vault, Plugins, Phone and Browser, item 2649) are opened from Access's rows; the sheet's search
shows each as a row while it matches, and a phone's Back from one opened by its address leads to Access.
A row is one tab, its name over a line that says what it holds, with what it holds at its right (the theme on screen,
the notes about you to check on Access). A row opens its tab on its
own, the bar naming the tab, with no row of the section's tabs over it, and a card's name stands over the
card, as a section's title does on the redrawn tabs (item 576); a card that folds keeps its name on its ground. In a
Mac's window the sidebar is the settings' nav while they are open, the same rows by their names (items 562 and 999); see
[the daemon, the web UI and the service](daemon.md#the-daemon-the-web-ui-and-the-service). On a phone
Appearance draws the colour schemes as phones and puts the themes two a row, and its Interface size starts at a phone's 16 px
(item 331). A service's page of Settings › Connect apps and an agent's editor name their cards the same way, a row of the
home's Today strip keeps its facts to one line that fades where it runs out of room, and Handoffs' empty page says what
brings messages there (item 332).

At a phone's width (720 px and under) Dot is laid out like a phone app (items 294 to 298). The sidebar is the
list of chats over the whole screen, the phone's home (item 991), and the same component as a Mac's, a finger's room
larger (item 1328, after the reference app's): the search at the top with three small buttons at its right (the agents'
menu, a new agent (item 1259: its face, its name, what it should do and its instructions, item 2150, then its
conversation) and a message to Dot), the chats as rows of three
lines (the agent's badge and name, the title, the last line; item 1327), and, at the foot under the thumb, three small buttons: Settings, Connect apps (item 492) and Watch the Mac. The agents
are the menu behind the first button, not rows of faces (until item 1328, the agents you worked with last stood as rows of
44 px faces, item 1265): each its badge, its name and how many chats it has, to its conversation (its page while it has
none), then All agents and New agent. A conversation with an agent is a row of the list like any chat
(until item 1328 the agents' conversations were left out of it), and a search finds it there. A chat's bar is the Mac's (item 1329): 52 px (76 px at least with Dot's mascot in the middle of it, item 3009), on the page's own ground, sticky, with a hairline under it only once the
conversation has scrolled; at its left the way back (items 338, 1079 and 1321: the rules of Back and the edge swipe are
unchanged), then the breadcrumb, the agent's badge and name, a slash and the chat's title (the model is in the panel's
Details); at its right the panel's switch, Dot's computer once the run has had a page and the helpers with their count. The
conversation begins under the bar, which no longer floats over it as three panes of glass (item 1119). A new chat and an
agent's page wear the same bar (item 1123). An agent's page
is its conversation (item 1272): it loads as a chat does, Dot's three dots in the middle, its face, name and box stand
in the middle of the room under the bar, and its way back is the list of chats, or the agents' page it was opened from.
Over the composer there is one row and nothing stacked (item 1383, which ended the bar of item 401, the line that waited
on the helpers, the queue, the loops and the commands at work, five panes one upon the other at different widths; the
loops left it with item 2782, the side panel lists them): a
capsule of glass (a blurred translucent surface with a solid one where the browser draws no blur), its segments divided
by hairlines and each at least 44 px tall, in the middle of the dock, with the way down a round button beside it and
never a layer over it. Its segments are the run's status while it is more than work (**Waiting for you**,
**Waiting for 2 helpers** while the run has stopped for them, or **Chat updates interrupted** if only the chat stream
drops; a run that simply works has none, and the capsule no Stop, item 2105: the run's Stop is the composer's send while its box is empty, item 2982), its
plan (on the iPhone app only until the run is done or its last step is, item 3805), **2 helpers**, the chat's tasks (**2 tasks**, item 2013), **1 queued**,
**1 running** and, for a bot with another chat, **Chats** (item 2722: the number of its other chats that work, wait for you or
are unread), each there only while it has something to say, and with none the capsule is not drawn at all. A
daemon outage appears in the shared line under the bar. A row too narrow says
fewer words (the counts alone for the secondary segments, then the same closer together) and at 320 px, with
everything to say, takes a second line that keeps the status in words, never a scroll or a cut. A tap on a segment opens its detail as a sheet from the foot of the screen, one
at a time, which closes by a tap outside, by Escape, by its handle or by a swipe down: the queue's rows with their
arrows, the commands with their words wrapped and **Stop**, the helpers
with **Details** and **Stop**, the chat's tasks with how each stands, **Stop** and **Open**, the plan, and the bot's chats, each a row with the
bot's face and how it stands, a tap on one going to it in place (the iPhone app's Chats sheet says the same words, from `GET /api/threads/view` on the web). What Dot asks, and the Continue of a task that was cut off, are cards of their
own directly over the capsule, never folded into it.
It respects reduced motion and its segments have focus rings, names and `aria-expanded`. A window wider than 720 px
keeps the bar of item 401 and the panes over the composer.
A list row (Scheduled tasks, agents, notes) is its face or switch, its title and its buttons on one line, and
what else it says (chips, text, times) under them across the row's whole width; a card's head with a line beside its
name puts the line under the name (item 436). The conversation keeps a chat's rhythm (item 401):
a turn after a turn keeps 8 px and the rows of what a run did 4, what you wrote sits in a box that holds its words in 8 px above and
below and 12 at the sides and is rounded 20 px, one of a line and a longer one alike, as the iPhone app draws it (items 1101, 1205,
1324 and 2315; what Dot says stands in a quiet bubble of its own, item 2122, which item 1335 had taken away; on the phone Settings › Appearance › Dot's messages › Plain draws it with no bubble at the column's full width, item 2283), a step's head is 32 px tall with a call's row 34 px from the next and no empty line under it (item 438), so a
phone shows more of what the run did without shrinking the prose. A chat is one screen (item 352): the bar
and the composer stay where they are and only the conversation scrolls, so a scroll, its bounce at either end and the
keyboard move nothing else. The conversation is that one scroller and it is as wide as the screen (item 1349): the page's
12 px at its sides and its 16 px under the bar, which scroll nothing, are the conversation's own padding now, so the
system's scroll bar stands at the screen's edge and a swipe that begins at the edge scrolls; the dock lets a touch through
where nothing of it is drawn, so the gaps beside the capsule scroll the conversation too (item 1383), and the way down,
a round button beside the capsule, covers nothing of the dock while it shows. While a run writes, the conversation
follows its new words only while the reader is at its end (item 2110, `js/followrules.js`, DotNext's `followsAfterScroll`):
their own move up (a wheel, a finger, a key) stops it at once, even a few pixels from the end (a scroll bar dragged stops it past 140 pixels), and the
next word no longer pulls them down; only the end itself (within 8 px) or the way down starts it again. A chat opens at
its newest message, whatever message it was left on (item 2748), on the iPhone app also when its messages reach the
screen after it was first drawn, a slow phone or a chat not yet on the phone (item 2618); and a row measured after
the opening (a picture, a card, a work log group) brings a chat that follows back to its end, once the height has
stopped moving for 120 ms, at most 24 times for a chat (`EndHold`, item 2770), never while a finger is on it. A long chat on the iPhone app
draws its newest messages and steps first; scrolling up to Load earlier activity draws the older ones the phone holds,
then reads older turns from the Mac, and Find in chat looks through all of them. Typing in a chat redraws the composer
alone, never the conversation (item 2633). The first chat opened after the iPhone app starts opens as fast as the
ones after it: half a second after launch the app makes the chat screen once, unseen (item 2637).
The window never scrolls and does not stretch past its ends;
on the pages that scroll (the chats, Settings, Memory) the window alone scrolls, with no box of the page beside it
(`tests/smoke/test_chat_one_scroller.py`). The composer stands at the conversation's foot on the page's own surface, a rounded box with a hairline edge (item 1330: the
pane of glass of items 374 and 401 and the quiet resting box of item 1120 are gone), with no band of the page's colour
behind it, and the conversation scrolls under the dock, its last line kept clear of the bar however tall the composer grows.

In Dot Next, Hide all and Zen hide failed steps while the task works. The live line says what the task is doing —
with **Show steps** off, how long it has worked in whole minutes only, nothing in the first minute, never counted
seconds (item 3629) — and normally has no Stop: the composer's button is the **Stop** while a task works and the box is empty, and the Send as soon as there are words (items 2946 and 2982: the box says "Message Dot", and a message sent then steers the task). In a bot's chat the box names that bot the same way — "Message Scout", in Turkish "Scout'a yaz" with the dative suffix the name takes (`a`/`e` by its last vowel, `ya`/`ye` after a vowel; a number by its last spoken word, "T3'e"; a name with no vowel by its letters' names, "Brr'ye"), in the open chat and the new chat alike (item 3620).
When the model cannot answer, the line instead shows why it is waiting, when the next attempt is scheduled if known,
and **Stop** for that run. It stays visible with steps hidden. New words from the retry replace the waiting label.
While Dot summarises the older part of a long chat before its next step, the line says "Summarising earlier messages"
(item 3762). A message you send then, or a hold, is read at once, and the summary is written after it. A line in the
chat says when no model could write the summary, or when its check found something missing or wrong in it.
While a task works, the chat's ⋯ menu holds **Stop the task** (item 3591), so stopping never means deleting a draft
first; the draft stays in the box.
Hide successful keeps failed steps visible. Once a task ended, Hide all draws no "Worked for" line either (item 2572):
the task keeps what it showed while it worked, its words and its answer; Show all and Hide successful fold its steps
under that line, drawn open when one failed. Settings › Chat › Messages has the web's two switches, each off until
turned on and kept on the phone (item 3541): **Show working time** keeps the "Worked for" line, as a closed fold of
the hidden steps, on a finished task in Hide all (Zen and Show steps off never draw it, and the Show all and Hide
successful fold keeps its header either way), and **Show what ran without asking** draws a line for each action the
reviewer approved, in every way of showing the steps, as a refusal already shows; a step let through without asking
draws none. Beside **Show steps** stands **Fold steps** (item 3575), the web's `dot.foldSteps`, on until turned off
and kept on the phone: a finished task's steps start folded under their "Worked for …" line, and a group of steps
that went through starts folded too; off, both start open. A stretch with a failed step starts open either way in
Show all and Hide successful, the chat's own Show steps still says whether steps show at all, and the owner's own
tap on a fold or group stays until the row is made again. After **Show working time** stands **Show the day in a
new chat** (item 3553), the web's `dot.homeDay`, off until turned on and kept on the phone: in a new chat with Dot
alone, where the mascot greeting stands, one line of now over the composer and, under it in their own scroll, While
you were away over the Today strip (what waits, works, is due and ended today, two rows a section until Show
more), read as Activity already reads them, the away card whole with its Mark as read. Off, nothing is built, read
or marked.
If the task itself fails, its end line still says so. The chat shows the plain line first — the Mac's
`failure_reason` under "The task failed", in the phone's language when it is one of the Mac's fixed sentences (item 3806) — and keeps the raw record text behind one **Details** fold, closed by
default (item 3594; the web chat does the same): a 44 pt button with a chevron that turns, VoiceOver reading
Expanded or Collapsed and what it shows or hides, the record wrapped and selectable when open. An older Mac sends no
reason: the chat shows "The task failed" alone and still folds its raw detail. A result nothing verified says "Not
verified: …" and advises "Check what already exists before you try again.", with its raw
record behind Details when there is one and never a success mark. The failed run's Activity row shows the reason the
Mac sends; an older Mac's Activity keeps its status.

In Dot Next a step that waits on something (a `wait_until`, a watch) stands on a quiet line of its own in the live
line's place (item 1909): the terminal's mark and **Waiting ·** what it waits on. The step's own words stand when they
say what it waits on; a generic line such as "Working" is ignored and what the wait checks names it — the command,
address or file, cut to 90 characters from the middle — or **Waiting for a condition** when it names none (item 3559).
A tap on that line opens what the wait was asked under the line (its command, checks and window, as its row shows it);
**Details** opens the run inspector, and the X ends a `wait_until` at work (item 2754). The mark, the words, Details and
the X stand centred on one row (item 3559; the X floated above the line before, issue #2881). When the box opens, the
chat scrolls its end above the floating capsule and the composer, so the whole box stays clear of them at every text
size (item 3569).

In the middle of Dot's header stands Dot's mascot, as on the web (item 3009, [Runs](runs.md)): the character at
64 pt, standing 28 pt lower so its whole animation shows clear of the status bar and the Dynamic Island, on a
transparent ground, with no glass circle under it, and the bot's name and status word under it on their own
capsule, filled as the composer is, so they read over the transcript scrolling under the header (items 3504, 3605,
3629 and 3699). The
header itself has no background colour of its own, scrolled or unscrolled, in light
and dark alike; only the back button, the ⋯ menu and the name's capsule sit in their own glass over the chat,
and the mascot stands on the chat itself. Dot's own chat draws no scroll-edge band over it either — no lighter bar and no hairline
(item 3605) — so scrolled text passes under the mascot and its name; the room the transcript keeps under the
header keeps the row of chat chips clear of the head. At the accessibility text sizes the large words would run
through the name, so there the transcript fades out under the head instead (item 3904). A chat without that head
keeps the band: a task's chat opened
from another chat and a helper's, the chats of other bots and of groups, and
Dot's own with **Show Dot in chats** off. So do the pages of Settings. It is the system's hard scroll-edge effect at the top (item 3570), where the scrolled text stops at a clear band
under the title instead of mixing with it, the band covering the whole header and the chips under it. The pages opened
inside Settings and the bot profile keep it too, with no background of their own on the bar (item 3700). In a truly empty chat with Dot —
nothing sent, nothing pending, no run starting — the mascot appears above the composer instead, with no
"Syncing…" over it once the chat has loaded (item 3645; the spinner stands only while it loads); in every other
state it stands in the header, so a chat that holds a message never shows no mascot anywhere (item 3605). Tap the header to open Dot's
profile. The profile and call screen also show the mascot (item 3067). The fifteen clips follow the connection,
live microphone, approvals, scheduled work and current task. Typing keeps an idle mascot at rest. Saving a memory,
finishing a run, reaching a goal or getting blocked plays a reaction once. Opening an old chat does not replay its
history. Reduce Motion and Low Power Mode show a still. VoiceOver reads the mascot's state in the empty chat and the
name and state in the header. While a task works, a word under the name says what it does ("🔎 Searching",
"✍️ Writing"). When the live line says what the task is doing, Dot Next leaves out the typing bubble and the header's
“Thinking” caption (item 3139). Another bot's or a group chat's header is its face and name with one line under it: what
it is at, in the same words, else the bot's role or the group's bots (item 3802). A task's chat and a helper's have the same header (item 3909): the
face of who works in it, the chat's title and one line, and a tap opens **This chat**. In every chat the call and ⋯
follow, and ⋯ holds **Gallery**, **Changes and files** and **Helpers**. Opening the steps can replace the live line with **Hide steps**; then the dots can
show again. Settings › Chat › **Show Dot in chats** turns off the mascot and its typing bubble, brings the pill back,
and leaves the live line in place. Settings › Chat › **Moving faces** (item 3548, on until turned off, kept on this
phone alone and never sent to the Mac) holds the mascot and every bot's face still while it is off, as Reduce Motion
does; Reduce Motion holds them still whatever the switch says.

A question card's whole life is on it in Dot Next too (item 2689, as on the web's item 2683): answered by writing in
the chat, it folds to **Answered in the chat**; asked again by its run, to **Replaced by the same question below**;
closed by Dot, to **No longer needed** and its reason; ended any other way, to **No longer open**; a folded card has no
buttons, and the card leaves the asks dock the moment it ends. A stopped run waits for nobody (item 3580): its open
cards fold to **No longer open** with no buttons and leave the dock, and the capsule drops **Waiting for you** as soon
as the run's stopped event arrives, also after a relaunch.

The asks dock of Dot Next offers a waiting step's three choices in the open (item 3620 slice C1): **Allow once**,
**Deny**, which refuses the step, and **Always allow** — in Turkish **Bir kez izin ver**, **Reddet** and **Her zaman
izin ver**. Always allow stands on the card only where policy lets the step hold (never for a payment, a credential,
a vault fill, a self-change, a typed shell command or a kept step), and its spoken label keeps the scope: steps of
this kind go without asking in this chat. **Allow all** stays in the arrow menu beside Allow once when other steps of
the run wait. An open card has one heading: an approval,
secret or hand-off titles itself in the card, never again in the dock's head, and a question shows its title there.
While the card is open the waiting words stay back in the header, the chat's live line and the capsule's clock;
folding the dock brings them back. A question that comes while you write waits folded in one line over the box, with
**Answer** to open it, so your words and the keyboard stay (item 3645). While one step alone waits, writing just
**evet** or **yes** in the box allows it once, as the button does (item 3620). A payment, a login, a secret and a
change of Dot's own files take a tap, and so does a card you have not had open; with a question open too, the word is
sent as a message. **Stop** in the dock and **Stop** over an empty
composer box both say in their VoiceOver hint that they stop the whole task.

Once a run ended, the pictures it made (`generate_image`, its helpers' too in Dot Next and on the web run's own page;
an earlier turn on the web shows the run's own alone) stand in one strip of thumbnails under its answer, in the web UI
and in Dot Next alike (item 2432): a finished run folded its steps under "Worked for", and the
pictures stood only in those rows. The strip is the tool rows' own thumbnails (120 × 76 pt in Dot Next) in the order
they were made, each once, swiped sideways and drawn only as they come into it; a tap opens one full size. It stays
hidden while the run works, shows in every way of showing the steps, and leaves out what the run only read and its
screenshots.

In the work log, the small mark beside Dot's own tools uses its saved shape and colour, or an ink circle if no
look was set. Its two eyes scale with the mark. The tool name still identifies the row to VoiceOver (item 3627).
Every work-log row that answers a tap — a step, its group, a thought — is a 44 pt target, and a file or reaction
chip keeps its small pill inside one (item 3646).

The words always take their whole line, and the line under them holds the "+", the model, the context meter, the microphone
and the send, each 36 px, from the start: nothing waits for a touch and no touch elsewhere puts the line away. The model's
pill stands for every choice of the run (item 1121): after the name it says the mode when one is named and the
reasoning level in small words, not the approvals, which the owner read as a part of the model's name (item 1163); a
long name gives way to an ellipsis and the level stays whole. A tap on it opens the chat's settings (item 1202), a
sheet from the foot of the screen with Close, the title and Done at its head: the default's row with Change, the
favourites, then a section per provider that opens and folds (the chosen model's open, the others saying how many
models they hold), each model with a tick and a star; under them the Options as one card in the iPhone app's order and
words: Reasoning (the model's own levels in full words, opening in place), Fast mode as a switch only for a model that
has it, Approvals, and Plan first as a switch; then Mode, and How Dot works with its switches; the search of the models stays at the
sheet's foot. A pick keeps the sheet open; Done, Close, a tap on the dim above it or a drag of its head down puts it
away. In DotNext, the composer's model chip opens a sheet whose models stand on one panel: a star and one
brand-coloured mark per provider down a rail on the left, a hairline, then the lane's models under its name, on the
sheet's own ground. Tap the star for favourites or a provider for its models. Each row is one line — the mark in its
brand colour, the name, a **Default** chip on the Mac's main model, the tick on the chat's pick, whose row alone is
filled, and a star; tap the star to save the model on this phone without changing the selection. A row names its route
only where the lane's heading does not: in favourites, recent, free and the search results, not in a provider's own
lane. The search at the foot searches across providers while retaining a favourites or free filter. Its menu also
opens recent picks.
The app reads the models and the Mac's defaults again when this sheet opens and when it comes back to the front.
The panel fills the sheet's height above one Options card and the search at the foot; the sheet's head keeps its
grabber, Cancel, title and Done, and a pick is kept only when Done is tapped. Below the list, the Options card offers
Reasoning and Approvals as inline menu rows (a tap opens the menu in place; Approvals names the Mac's own mode under
**Dot's setting** and says what each mode does), **This message only** (Ultrathink or Ultracode, when the model has
their level; the word ultrathink or ultracode in the message arms it too), supported Fast mode, Mode (Auto, Task, Chat
or Research), Goal mode and Plan first (except in Chat mode), and **Manage hidden models** as the card's last row.
Free mode is switched for all of Dot in Settings › Access › How Dot asks, said under the card. The developer controls require
developer mode; Approvals and hidden models do not. Done keeps the mode, model, level, speed, approvals and goal
mode for the chat's next follow-up, and the chip names the mode when one is chosen. A chat with none kept starts
from what its own last run ran on, in a helper's own chat the helper's run (item 2290). In Chat mode the list also offers
models without tools, marked "Chat only, no actions". The conversation scrolls up and down only
(item 360): a table or a block of code wider than the screen scrolls sideways in its own box, and a step's command or
tool name stays on its row's one line, cut by an ellipsis (items 512 and 513). A helper's row, shown in the conversation only while it asks you something (item 2677), is two lines at this width, as
on a wide window (items 1281 and 1331; item 401 made it one, which left the name the line and the goal three letters):
its face, the job as its title, then what it does now, each cut by an ellipsis rather than wrapped, with the word of its
state over its time at the right and the chevron; the way to its own page shows on the row once it is open, not as a
second icon on every closed one. The group's own head is one line. The details rise from the foot
as a sheet with a grabber, and a drag of its head down closes it, one card of sections as on a wide window (item 2173); its Lineage (item 1332: the
task and its helpers, each with how long it has worked and a dot for how it stands) and says of each agent its state,
its model and what it does now, or did last for one that ended (on a wide window too). Dot's computer stands in it
once a run opened a page or took a screenshot. In DotNext, This chat's **Show in This chat** lists its sections: a tap
shows or hides one, a row's handle moves it, Reset to default brings them all back (item 2174). Its last section, **Mac at a glance** (item 2834), shows the paired Mac's CPU, memory and disk as three rows of a label, a thin bar and a value (`GET /api/system/stats`), read every five seconds only while the section is open and the app is in front. Dot's computer opens over the whole screen, with the page's address and who has control (Take
over), and goes back to the side panel when it closes. **Zoom** beside the address, or a tap on the page while it is
only watched (in a Mac's window too), opens the view in the full-screen viewer, live (item 1071): two fingers, a double tap or − and + zoom it,
to read a page's small print; the frames come at JPEG quality 80 (50 before), so the print holds when zoomed.
**Watch** in the sidebar's head shows the Mac's whole screen live, at any moment, with no task needed
([Watch](browser-and-computer-use.md#watch-the-macs-screen-live), item 1264); turn the phone sideways for a
larger picture.
**Use it here** holds the run and uses its page from the phone
(item 475): a tap clicks, a drag scrolls the page, a finger held still and then dragged drags on it, two fingers zoom
the picture, and **Keyboard** types into the page; the card of a browser step handed to you offers it too, and **Return
control** gives the run back and closes the view (item 491). A tab a tap opens is not the one the picture shows.

The button at the top left is the one way back (item 338): a chevron on the page's own ground, no circle around it
(item 373), in a 36 px box. On a chat's page, wherever it was opened from, it opens the list of chats in place, as the
sidebar comes over the page: the address stays the run's, and no page of chats stands between them (item 401). On a
delegated run's page it says Back and leads to the run that started it. On any other page opened by a link of another
page (a service from Connectors, a tab from the settings' list) it says Back and returns to that page; on a page opened
directly that has one above it (a settings tab, a service's page, a team's page, Handoffs) it
leads there; an agent's page is its conversation and opens the list of chats, as a chat's does (item 1272); on a page opened from the sidebar it is the way back to the list of chats. The browser's own Back and
Forward and a reload keep it as it was, and it is reckoned again when the phone turns. A chat that goes on at another of
its runs (a follow-up, the queue's next message, Continue, an answer, a rewind) stays the same page: it keeps its way to
the chats, and the browser's Back skips the run it went on from (item 345). The pages' own links back show in a wider
window only.

An app added to the home screen keeps storage of its own, apart from Safari's (iOS does so), so it has none of the token
that the signed-in address gave Safari, and its sign-in screen asks for a sign-in code instead (item 267; the same
screen opened on the Mac itself, at a loopback address, says to open the Dot app or to sign in from Terminal, and that
the code is for pairing a phone, which it takes too): Settings ›
Phone, on the Mac or in Safari where Dot is open with the Mac's own key, shows one with **Show code**, eight characters
in two groups (Crockford's base32, typed in any case, with or without the dash), good for ten minutes and for one use; a
new code takes the place of the one before; wrong tries leave a live code good, and after five from one source (or ten
from everyone together) pairing backs off for a minute and tells the owner. The app trades it for a key of the
phone's own (`POST /api/phone/pair`, one of the routes that take no token, beside the health check and the proof;
the Host and Origin checks hold for it as for any other; item 670): `phone.<id>.<secret>`, which the daemon keeps nowhere: it
keeps the key's SHA-256, the phone's name (iPhone, iPad, Android phone, read from its browser), and when it was paired
and last used, in `<home>/phones.json`, readable by you only. The phone proves the daemon with its key as with any token
(the proof is keyed with the key's hash, the one thing the daemon holds of it): before the first request of a connection
that carries the key, Dot Next asks what answers at the saved address to prove it holds the key (`GET /api/proof`, item
2957, as Dot Pair asks), and sends the key only when the proof matches, so a tailnet name that moved to another
device is never sent it. The proof is kept for the connection until a request or a stream of it fails for want of an
answer or the app leaves the screen; a new address proves again. An address that answers with the proof of another key
says "This address did not prove it holds this phone's key. Pair again if this phone was removed." and offers Pair
again, as for a refused key: the daemon answers a phone it does not list with a proof under a random secret, so a moved
address and a removed phone look the same. Pair again is not the only way on: the app asks the address again with the
streams' growing wait (about 15 s at most) and goes on by itself once it proves; pairing again forgets the key and, with it,
what waits to be sent. A Dot too old to have the proof says "Update Dot on your Mac". No answer, a transient status
(5xx, 408, 429), any other status or words that do not read stay a retryable failure without sending the key. What the
outbox holds is not refused for the proof, and the proof's 404 is never a doing's own "already gone": it waits, and goes
once the address proves itself. A video or a sound is played by the system's player, which reads the Mac in ranges with
the key it was handed after the proof, and a page of the web app inside the app follows its own links within the Mac's
origin: neither asks for the proof again by itself, though the app proves the address before it hands either the key,
and tears the page down when a later proof fails. The daemon is not proven before a code goes, so the screen sends
nothing that cannot be a code: a token pasted into the code's field stays on the phone. A
code is as good as a key while it lasts: whoever reads it and reaches the port first is let in, so it is asked for when
the phone is at hand, and a phone that the code then refuses means that someone else used it. `POST /api/phone/pairing`
gives a code, `GET /api/phone` the addresses. Neither the code nor a key is logged. A wrong code gets one refusal
whether or not a code is on screen (no `tries_left`), which can mean wrong, used or out of date; the phone does not
claim it was used up. Repeated wrong tries leave the code good, back off the source for a minute, then the whole
daemon after ten tries, and tell the owner on the Mac; 429 says to wait. The trade: whoever reaches the pair route
can keep pairing at 429 by repeating ten wrong tries a minute, but can never burn the owner's code. The source is the
last `X-Forwarded-For` hop, the one `tailscale serve` writes, so the per-source limit is sound only behind it; a
client on the loopback address picks its own source, and the daemon-wide limit still holds it. When pairing fails, Dot Next says which way it failed (item 3123): a wrong or no-longer-good
code, too many tries, no network on this iPhone, a fault in Dot on the Mac, a
Mac that cannot be reached, or a Dot too old for the app. Pairing finishes or leaves nothing behind (item 3658): Dot
Next keeps the key and the address as soon as it has them, then reads the chats once. When the key cannot be kept, or
that read fails, it asks the Mac to remove the phone (`DELETE /api/phone/self`), up to three times, and says what
failed; the code is used up, so the next try needs a new one. When that read failed and the Mac does not take the
removal either, the pairing stands: the app opens and shows what is wrong, as with a Dot too old to know either call
("Update Dot on your Mac"). A phone can still be left on the Mac's list
when the answer to the code is lost on the way, when the app is ended before it kept the key, or when the Keychain
refuses the key and the Mac cannot be reached: **Remove** it on the Mac. A key that cannot be read at launch (a wake
before the first unlock) does not mean the phone is not paired: the app stays on its loading screen and reads it again
when it comes to the front or the phone is unlocked. A phone that is already paired is not refused: pairing again
gives it a new key. Twenty phones at most hold a key; the twenty-first pairing is refused until one is removed, and
its code stays good. A `phones.json` the daemon cannot read keeps it from starting, and says so: a fault is never
taken for no phones, which would pass for a removal; deleting the file unpairs every phone. The phone reaches Dot
while the Mac is on and awake.

Each daemon route expressly declares whether a paired phone can use it; an undeclared route refuses the phone's key.
The declaration is one of: public (no phone credential), paired, Mac-only at the
guard, Mac-only in the handler (so its own words answer after the request is read), or conditional. A conditional
route carries the condition its handler enforces (item 3467): the narrowing half of a switch, a rule that asks, a
skill rather than a connected app, free mode on only with `confirmed`. The extra checker is paired, not
conditional: a phone may switch it on or off (the owner's decision, item 3191).
Every such refusal, at the guard or in a handler, answers 403 in one shape (item 3288): `detail` and `message` carry
the same sentence, `code` is `mac_only`, and `where` names the place on the Mac it is done (`your Mac` where no
narrower place is known); `context` carries `phone`, `code` and `where` as well, as older clients read it.
This does not change what an already-paired phone can do. A phone's key cannot make a
sign-in code, nor see the paired phones or remove any but its own (`DELETE /api/phone/self`, item 3658), nor switch
the iMessage channel or pair or remove a number of it, so a phone that is taken cannot open another way in, nor close
yours. Nor can it widen for good what runs do without asking, which would outlast its removal (item 678, 403): add a
connected app (a server Dot starts runs its
command at each start of the daemon), but a service of the list that signs in with Dot's own client and takes no key,
no client and no address (item 2459: its server runs nothing on the Mac, the sign-in is yours to give in the sheet, and
Disconnect on either side takes it back), unless it moves money or would replace a server you added on the Mac (item
2483), or one another agent of the Mac set up, switch Dot's safe box for commands off
(the extra checker, the typed judge, may be switched off from the phone: the owner's decision of 2026-12-17, item
3191), add or switch on a rule that lets steps through
(allow, pre-approved), delete or
switch off a rule that asks, delete or switch off an allow rule that a pre-approved rule after it would stand in for
(an allow rule asks of a run that read outside content where a pre-approved one does not; item 981), or move any rule; what narrows (a rule that asks, the safe box on) it still does. Free mode (item 922) is yours to switch
on from the phone, as you asked (item 2125): the daemon takes the switch from a phone's key only with `confirmed`
(403 without it), which the phone's app sends once you said yes to what free mode means: Dot Next's Settings ›
Permissions opens a sheet that says it (no task asks you anything but a payment, which still waits for your yes; a
mail or message sent for you, a post or a release included, in every chat and every mode until you switch it off, but
in a task started by voice, which waits for your tap before them, item 2652) and asks Face ID or the passcode (item
2126), and the web UI on a phone shows the same words in a dialog. The Mac shows a notification
naming the phone before free mode is on, which says that a payment is still asked (item 2496) (one `osascript` cannot show leaves free mode off; a banner macOS keeps back,
under a Focus or with notifications off, Dot cannot know of), and the daemon log keeps every switch with who made it
(`free_mode_set`). Switches are taken one at a time, so the last one asked holds, and a phone removed meanwhile
switches nothing. The daemon cannot check how the phone confirmed: a key taken from the phone can send the
confirmation too, so the notification is what tells you; off is one tap from anywhere. What is
shown or connected on the Mac alone (the eye of the vault, 1Password, a sign-in of Google or Microsoft, the microphone's
pane of System Settings) answers the installation's token alone, never a phone's key, whatever address a phone's request
names. A phone's key may save, replace, check and remove the API keys of the AI services (item 2054), never read one: a phone
that is taken could put a key of someone else's account in place of yours, so every such change is told to you on the
Mac and your other ways at once, naming the provider and the phone, and is limited to 5 in 10 minutes; remove the phone
(the tell names it by its id, as Settings › Devices lists it) and put your own key back. The tell reaches the Mac as a
desktop notification while Dot's window is open, your Messages channel if it is on, and the Mac's list of tells; the
push goes to the phones too, the one that made the change among them. The keys of the web search services (Settings ›
Web search) are not among these: a phone saves them untold, as before. `yolo`, which asks nothing but a payment (items 2069 and 2140; and the outward steps of a run started by voice, item 2652), is
yours to use from the phone as from the Mac: a phone's key can start a run or a chat
in `yolo`, make a schedule, a loop of a chat (`/loop`) or an agent kept in `yolo`, switch one on or let
one go on, and what such a run does is not held by these limits (it may do whatever your account may). Removing a phone
does not undo what it did: a phone that may have been used against you is removed, the installation's key made new as
well (below), and what it may have changed looked over (schedules, agents, Settings). On a phone, Settings
› Devices says so and has no Show code, and Settings › Channels says where to pair a number. The paired phones' file is one of Dot's own files, which a run's commands and file
tools can neither read nor change in every mode but `yolo` ([Safety](safety.md)).

On the Mac, **Settings › Devices** shows this Mac and the paired phones. It is listed directly in Settings;
Access still shows the connection's state and links to the same page. A phone that signed in with a code shows
when it paired and last used Dot; a last-used time does not mean that phone is online. **Remove** asks for confirmation
and signs it out at once (`DELETE
/api/phone/phones/{id}`): its key is refused from its next request, the streams it has open end, and it is back at the
sign-in screen, where a new code is needed. Its Face ID key and the passkeys it confirmed answer no payment, and its
APNs device and the web push subscriptions it registered are deleted with it (item 1311). Every step runs even when one
before it failed; the answer is then an error that names the failed steps, and asking again for the same phone runs all
of them (item 3658). This page keeps the phone's row until it is loaded again, so **Remove** can be pressed once more; a
404 says nothing of the phone is left. A phone paired before item 670 holds the installation's own token, which
does not expire, and is not in the list. Take such a phone off your tailnet in Tailscale's admin console, which cuts it
off at once. To make the token it holds worthless too, delete `<home>/api-token` and run `dotx service restart`: the
daemon makes a new token, every browser and phone signs in or pairs again (`dotx open` opens the web UI signed
in). `tailscale serve reset` stops presenting Dot on the tailnet, and taking
the name out of `[server] reach`, then restarting the daemon, stops it answering to that name.

In Dot Next, open **Settings › Devices** to see this iPhone, the Mac's connection, **Setup checks** (any failing or
warning rows from `GET /api/doctor`, when they were checked, and **Recheck**, or an all-pass or unreachable state;
these quick checks do not launch the browser) and the number of paired
phones when the count is available. The list of other phones and revoking their access remain Mac-only.
**Disconnect this iPhone** asks for confirmation, then forgets the address and key on this iPhone and returns to
pairing. It asks the Mac to push nothing more to it, and the Mac still lists this phone. To revoke access, choose
**Remove** in Dot Pair on the Mac. A Mac that was off then may still push: a tap on such a notification says that it is
for a different Mac, an answer to its approval is not sent, and its Live Activity is taken down (item 3657). What the
app kept of that Mac goes too (items 3738 and 3739): the bots and teams, pinned and muted bots, Show steps choices,
developer mode, the models and their defaults, drafts, unsent messages and what the share sheet kept. Pairing again
starts from nothing, and a list the new Mac cannot give yet is empty with what is wrong, never the old Mac's.
The old web Phone address opens the same Devices page.

In Dot Next, every banner that says the Mac refused the phone's key (the home, Settings, Settings › Devices) has **Pair
again**, which forgets the key, the address and the saved chats and opens the pairing screen at once, whether or not the
Mac answers. A pairing QR code scanned while the key is refused opens the pairing screen with its code, with no question
first; with a key that works, Dot Next asks before it forgets it (item 2187).

Added to the home screen, the app carries its manifest: `id` `/`, so that a phone that adds it again keeps one app and
not two, and the light scheme's own ground, `#f8f7f4`, as its `theme_color` and `background_color` (the bar and the
screen between the tap and the first frame, the colour the page gives the browser in the light scheme), so that no white
flash or strip of amber shows while it opens. Beside the plain icons it carries a 512 px `maskable` one, its artwork at
four fifths of the square on that ground, which a launcher that rounds or crops an icon draws whole; a long press on it
offers **Chat** (`/#/runs`, which read New chat before item 1279) and **Settings** (`/#/settings`). Since iOS 26, which opens what is added to the Home
Screen as a web app, iOS takes the added app's icon from the manifest, which therefore names only PNGs of a size each,
the 180 px touch icon among them (item 661): an SVG of any size there outranked every picture and is not drawn, so an
iPhone added Dot with the letter D. Before, iOS drew it with one of the page's `apple-touch-icon` files (items 410 and
550), which the page still names: 180, 167, 152 and 120 px under the icons folder (`/icons/touch-icon-180.png` and its
siblings), which the page names at absolute paths, so that a path or a cache of an older icon cannot leave it with the
letter iOS draws for an address that has none. A web clip added before an icon changed keeps the icon it first drew
until it is removed and added again; iOS keeps that drawing of the app itself. The 180 px files at the root
(`/apple-touch-icon.png`, its `-precomposed` twin and the `180x180` names) stay for the names iOS tries by itself when a
page names none. The icon chosen in Settings › Appearance › App icon (item 2970, kept per browser) is the one the page
names next, so a phone that adds Dot after choosing the plush face gets it (`/icons/plush/`); the manifest names the
default. A phone's own process fetches the icon outside the page, so those files, the manifest and
the icons folder are served with a resource policy that lets another origin read them, and a name of `[server] reach`
written with HTTPS's own port (`:443`) names this server too. A request the daemon turns away is logged
(`request_refused`, with its path, status, reason, Host and Origin, never the token), so that an icon that does not come
says why in `dotx.log`.

The daemon answers with gzip what a browser asks it for that way (item 381): the pages' scripts and sheets and the API's
answers, past 1 KiB; the event streams go as they are written, and the fonts and the images, compressed already, as they
are. The packaged home asks for a small bundle and names its immediate parts so a phone can fetch them together.
The selected language and views such as Chat, Settings and Agents load when needed. The browser does not open those
views in the background. The service worker keeps the files fetched for each page by their build, so a view that
was not loaded before going offline may need a connection (item 2992): opened with no link at all, the page waits for the
link and loads that view then, unless you have left it meanwhile (item 3025).
Each page of the settings loads its own script only when it is opened, and none is fetched ahead (item 2974): fetching
them all at the first idle moment held the first settings page back several times over.

The service worker (`sw.js`) keeps the shell files as a fallback for when the Mac is out of reach and caches nothing
under `/api`. It keeps them by the build of the pages they are of, which the daemon names in the `X-Dot-Pages` header of
every file, one build at a time (item 328): a page opened while the network has not answered within 200 ms is answered
from that copy, every file of it from the same copy. When the network's answer, once it comes, names another build, the
next opening waits up to 5 seconds for the network, and keeps that build whole (item 359), so that a phone whose network
is always slower than 200 ms takes an update all the same; the copy answers until then, and when the network fails or
does not answer within those 5 seconds. A page of another build than the daemon's loads again before it shows anything,
so that it never meets an API it does not know. A page loaded from them while the daemon is out of reach says so and
tries again by itself (item 200): after 2 seconds, then twice as long each time up to 30, and at once when the browser
is back on the network or the page back in view, until the daemon answers. A page opened when the network fails and no
copy was kept of it (the first opening from the home screen after the app is added, say) is answered with
`offline.html`, which the service worker keeps as it installs: it says that the Mac cannot be reached, and to check that
it is on and that Dot runs on it, then to try again. A script or a font that cannot be had is still an error. Without
Tailscale, the same works on the Mac itself (`localhost` counts as secure) and on nothing else.

**On a bad link: the web app (items 1520 to 1524).** The web app on the Home Screen does what the iPhone app does on a bad
link (above, items 1370, 1371 and 1391), with the same numbers and the same rules; its layout of files is its own. The
service worker caches the shell. The page keeps chat copies and the outbox on touch screens. Desktop and phone
browsers both show the outage line when they lose contact with the Mac. A desktop browser can still reach Dot
on the same Mac when the browser reports that the network is down.

- **What it keeps (item 1520).** The list of chats, the agents, the status and the other lists the shell draws, and for
  each chat it opened the record of every run before the one it was opened at, the last 400 events of that run and of the
  newest 11 before it, and its queue, in IndexedDB (`dot-cache`, with a version
  in its layout). A chat is one record written in one transaction with the index of what is kept, so it is whole or not
  there; the cache holds 24 MB at most (the chats read longest ago go first, the chat on screen never), one chat never
  takes more than 2 MB (its oldest events go first), and a record that does not read, of another layout or cut short, is
  dropped and read from Dot again. Everything is dropped when the phone's key is forgotten and when the key or the
  address is not the one it was kept for, and no part of the key is kept (only a fingerprint of it, to tell whose cache
  it is). A page that cannot use IndexedDB (a private window, a store that is full) goes on as it was, reading from Dot, and so
  does one whose IndexedDB does not answer: what the page waits for from it (a copy of a chat or a list, the claim of
  the cache, the outbox it sends by) is a copy that is not there after two seconds, so that a chat opens and a message
  goes on a browser whose database hangs. A chat is kept as the page draws it (item 3086), not only once its events
  pause, so a phone that goes at once (a locked screen, another app) still finds it offline; the service worker hands
  each copy it writes to the fetch event (`event.waitUntil`) and keeps a file fetched for a page answered from its copy
  with that page, when it is of the same build.
- **What it draws first.** A chat read before is drawn from its copy at once, before Dot is asked anything, with its
  queue; the page then asks only for what changed: the stream goes on after the last event the copy holds, and the run's
  record and its questions are read again. The lists answer from their copy while Dot cannot be reached, so
  a phone with no link opens on its chats instead of on "Dot cannot be reached"; with a link, Dot is asked at once and
  the copy is looked for beside it, so that the cache is never on the way of an answer. A refusal of the daemon's (a key
  it does not accept, a run it no longer has) is never answered from a copy, and a run Dot no longer has is dropped from
  the cache. A copy is dated by when Dot last said that this is how the chat stands: one that was only drawn again never
  looks fresher than it is. What the page needs to open is Dot's status; the agents' looks, the owner's themes and Dot's
  name are read beside it, and one of them that cannot be reached, with no copy to answer it, leaves the page with its
  defaults, not without its chats (any other failure, a key that is refused or an error of Dot's, fails the opening as it
  always did). A chat whose events were cut to the newest (400 at most, fewer when it passes the 2 MB a chat may take)
  says *Some steps are not shown* when it is drawn from that copy, as one that was away through a long run does.
- **Reads that try again (item 1521).** On a phone's touch screen, once Dot has answered the page, one wrapper makes the
  reads (`js/api.js`, the rules in `js/retryrules.js`): a try gives up after 10 seconds, a read is tried three times
  with a wait that grows from 0.4 s to 3 s and has chance in it (half fixed, half random), within 20 seconds in all; a
  refusal (a 4xx but 408 and 429), an answer that cannot be read and a read that was cancelled are never asked again;
  while the phone has no link at all (`navigator.onLine`) or the page is out of view, a read waits for the link and the
  view instead of spending its tries; the same read asked while it is on its way is one request, each caller having an
  answer of its own to change; and a read ends when its page leaves (the chat's reads end when the chat is left). A
  list the phone holds a copy of is answered from it at once when there is no link, and after three seconds when Dot is
  slow to answer, Dot's own answer replacing it when it comes. A chat drawn from a copy that was at work when it was
  kept, and that missed 500 events or more of its run, reads the newest 400 (`GET /api/runs/{id}/events?tail=400`,
  header `X-Dot-Events-Tail`, item 1370; a daemon without it is ignored and the stream replays what was missed), says
  *Some steps are not shown*, and its stream goes on after the last event it read. Before Dot has answered the page once,
  a phone's reads, and the proof Dot gives before the first of them, are tried once and give up after the same 10 seconds,
  so that a link that carries nothing as Dot opens ends in the screen of a Dot out of reach, which tries again by itself,
  instead of waiting for the browser's own timeout (a list the phone holds a copy of is drawn from it after three seconds,
  as above).
- **Fewer reads as the web app opens (item 2986).** The sidebar reads the chat list and its background-work markers
  together, but a phone's offline copy still keeps only the chat summaries. The sidebar and home share an activity
  read on its way. A quick connection to the live stream serves the shell's opening read without repeating it; a
  slow connection still lets the shell draw before it catches up. Opening a chat reads its queue, tasks, reactions
  and source link together, without rereading the conversation. These reads still wait for Dot's proof before
  carrying the access key.
- **A stream that is never silent without being noticed (item 1522).** The page reads its streams with `fetch` and a
  stream reader, not with `EventSource`, which cannot see the comment lines that are Dot's `: open` and its `: keepalive`
  every 15 seconds, and so could tell a quiet stream from a dead socket by nothing. A small parser (`js/sseframes.js`)
  reads them: chunks cut anywhere, `\n`, `\r\n` and `\r` line ends, comments, `data` over several lines, ids, a frame cut by
  a drop (it is no event) and a frame whose data is not JSON (told of and skipped). A connection that has answered
  nothing in 8 seconds, and a stream that has said nothing, a keepalive included, for 35 seconds (it was 45), are dropped
  and made again; a drop is not shown as a failure, the note and the pill come after their usual quiet time. The stream
  goes on after the last event read, in the address (`after`) and in the standard header `Last-Event-ID`, so that no
  history is read again; it is made again at once when the page comes back into view and when the phone is back on the
  network, and otherwise after 0.5, 1, 2, 4, 8 and then every 15 seconds. A chat's stored steps, read once when it
  opens, keep the 45 seconds they had.
- **What is done with no link is kept and sent once (item 1523).** A message, an answer to an approval or a question, a
  Stop and a change of a chat's queue (a message edited, taken out, moved, the queue resumed) made while the phone has no
  link, or Dot cannot be reached, go into the outbox, in IndexedDB (the store `outbox` of `dot-cache`), with their key and
  their place in the order, before anything is asked of the network; they survive the page being killed, and the cache
  being dropped with a key that is forgotten does not take them. A message shows under the chat as *Waiting to send*
  with **Retry now** and **Edit** (Edit takes it back into the composer), once it is written, so that the row is never
  shown before its entry is safe and the box that made it is cleared in the same turn: an Edit pressed on the row cannot
  be answered by a box that is cleared after it; an answer, a Stop and a change of the queue are a line that says they
  wait. They are sent when the phone is online and the page in view (`online`, the page coming
  back, the stream coming back, and a wait that grows from 0.5 to 15 seconds while Dot cannot be reached), one chat's
  things in the order they were made, the one that waits holding the ones behind it; these writes give up after 30
  seconds, and any other write (a voice, a file, a side answer) takes as long as it takes.
  A message goes with the key Dot starts a message once by (`POST /api/threads/{id}/queue`, `POST /api/runs/{id}/steer`
  and `POST /api/runs`, item 189: the daemon keeps a key for a day, answers a repeat with what the first made, and refuses
  a second send with 409 while the first is under way, which is waited out), so an answer that was lost after Dot took the
  message, a page killed while it sent and a link that came back twice send it once; the daemon is not changed. A failure
  never waits unseen (item 2108): 507 (the Mac's disk below the floor Dot keeps free) and 413 make the message *Not sent*
  with Dot's words at once, another 5xx, 408 or 429 does after three tries, and no answer while the browser is online after
  five; each with **Send again**. A message
  that waited more than a day is *Not sent*: Dot has forgotten its key, so it is the owner's to **Send again** (under a
  new key), **Edit** or **Discard**; a message Dot refuses stays with Dot's words and does not hold the next (a 409 on a
  message is waited out only when it says that the message is being sent already, the first sending still under way,
  `server/sending.py`; any other, a run that has ended or a chat with a run at work, is Dot's refusal). An answer to a
  question that had expired when it arrived says so (*That question had expired when your answer reached Dot, so it was
  not used.*), and so does one answered already, on the Mac, on another screen or by its own first send whose reply was
  lost; a Stop or a queue change that finds nothing to do is done, and an answer, a Stop or a change that Dot refuses is
  told and let go, since no row holds it. An answer made with no link is kept under the chat it was made in (its thread,
  not its run), so that it goes in order with what else was done there. A new chat started with no link is not kept (a chat that does not exist has nowhere to be shown): it says it
  could not reach Dot and the words stay in the box.
- **The connection line (item 1524).** A lasting daemon outage shows *Mac asleep or unreachable since HH:MM*,
  using the last successful contact in the browser's time zone. Before the first contact the line has no time.
  It floats under the bar without moving the conversation. A phone without a network link shows *Offline* with
  the number of waiting messages or the age of the saved chats. A refused key shows **Pair again** beside its
  message on the sign-in screen.

## Reporting a problem from the iPhone

Shake the iPhone anywhere in Dot Next and **Report a problem** opens with a picture of the screen you were on (item 3138).
Write what happened in the box. To show more than one screen, close the sheet (the report is kept), go to the other
screen and shake again: its picture is added. **Add from Photos** adds screenshots from the library. Up to five pictures go
with one report; each has a remove button. **Send** uploads the pictures as attachments and then sends the report to
`POST /api/reports` with the words, the titles of the screens the pictures were taken on, the app's version and build,
iOS and the phone model. The sheet then thanks you on a card that shows the report's id and says it stays on your Mac
and nothing else is needed from you (item 3560); its **Close** (or the toolbar's) puts the sheet away. Before sending,
**Discard** throws the draft away.

The Mac keeps each report in its own folder, `<dot home>/problem-reports/<id>/`, as `report.json` beside `picture-1.jpg`
and the rest. The id starts with the time (`20261217-0412-3fa9`), so the folders sort by when they came. The pictures can
show your chats, so Dot never sends a report anywhere; it stays on the Mac. Turn the shake off in Settings › General ›
Problems › **Shake to report a problem**.

## Dot Pair, the Mac's pairing window (item 3137)

The owner decided on 2026-12-17 that Dot has no desktop app: everything is driven from the phone, and the work runs on
the Mac. The one window Dot keeps on the Mac is **Dot Pair** (`pair/`, a Swift package of its own; `pair/install.sh`
builds `Dot Pair.app` and puts it in /Applications). It shows the engine's state, and when the engine does not answer
it says why: not running, offered **Start Dot** (`launchctl kickstart` without `-k`, which never stops a running
engine), or answering badly, with the error and **Restart Dot**. It then shows the one step missing before a phone can
reach the Mac (install or open Tailscale, **Set up** with `POST /api/phone/tailnet`, or a restart so that the engine
takes up its new name). What a step could not do stays under it until the next press; when Tailscale first needs HTTPS
turned on for the tailnet, the window says so and **Turn on HTTPS** opens Tailscale's own page for it (item 3900).
Once the phone can reach the Mac, it shows a QR code of the same `dotnext://pair?host=…&code=…` link as `GET
/api/phone/pair-qr`, drawn on the Mac from `POST /api/phone/pairing` and the address of `GET /api/phone`. Scan it in
Dot Next to fill in both the address and the code. Beside the QR code are the code, its countdown, **New code** and
**Copy link**. A code that the engine no longer holds (used, out of tries, or replaced) is replaced at once.
**Paired**, with the phone's name, shows for a few seconds after a phone pairs. The grants only the Mac can give
(Accessibility, Screen Recording; `GET` and `POST /api/desktop/permissions`) are shown with **Allow** while one is
missing. The paired phones are listed with **Remove** (`DELETE /api/phone/phones/<id>`). While a phone's Face ID key
waits and none is registered, or it is registered under the id that phone had before, a card above shows the key's code and offers **Trust its Face ID** after Touch ID or the
Mac's password; trust it only when Settings › Devices on the phone shows the same code
([Security and safety](safety.md#safety), item 3947).

Under the pairing part, **Set up on this Mac** (item 3859) opens what only the Mac can set up, each on a view of its own
with its state (**Signed in**, **Needs you**, **Off**):

- **Mail**: sign in to Google or Microsoft, add an account, **Sign in again** and **Allow drafts and sending**
  (`GET /api/accounts`, `POST …/start` and `…/{address}/drafts`). The provider's page opens in your browser and the view
  follows. The engine does not record that a sign-in ran out, so an account always says **Signed in**.
- **1Password**: **Connect 1Password**, or paste a service account key (`GET /api/vault`, `POST /api/vault/connect` and
  `/api/vault/token`). A key that reads nothing, or no longer reads, says **Needs you**.
- **iMessage** (**On**, **Needs you**, **Off**): the channel's switch, the paired numbers and addresses, a code sent to
  a new one and typed back, and the two macOS grants: **Full Disk Access** (**Open Settings**, then **Restart Dot**) and
  **Automation** (**Ask macOS**, or **Open Settings** after a no) (`GET /api/channels`,
  `POST /api/channels/imessage/…`, `POST /api/desktop/permissions/open`, [Channels](channels.md#set-up)). An engine run
  by hand cannot restart itself, and the view says so.
- **Talk to Dot** (**Experimental**): the switch, with where the sound goes and what is missing, a Google AI Studio key
  or a Mac that can run it (`GET` and `PUT /api/voice/talk`).
- **Connected apps** (item 3881; **On**, **Needs you**, **Off**): a search over the apps added and the services only the
  Mac can add (those a phone may not). A service's view has the fields it asks for and **Connect**; an added app has its
  state, the engine's words when it failed, **Open the sign-in page**, **Try again** or **Connect again**, and
  **Remove** with a question. **Add another** takes a name with a web address or a command line, shown whole before
  **Add** as it runs on the Mac outside the sandbox, and your own OAuth client for a server that registers none
  (`GET` and `POST /api/mcp/servers`, `POST …/{name}/connect`, `DELETE …/{name}`,
  [Connect apps](extending.md#settings--connectors)). Choosing which tools of a server Dot gets is not here.
- **Saved passwords** (item 3881): **Choose a CSV file…** imports a password export (`POST /api/vault/items/import`),
  says what was taken and what was left out and why, and offers to move the file to the Trash. Below it the saved
  logins, searched by site, name or account (`GET /api/vault/items`). **Show** asks for Touch ID or the Mac's password
  and reads that one password (`POST …/{id}/reveal`); it is hidden again after 30 seconds or when the window loses
  focus. **Copy** marks it concealed on the clipboard and takes it off after 60 seconds, or as Dot Pair quits, unless
  something else was copied. What is done with a shown password:
  [Security and safety](safety.md#safety).

A pasted secret or a code goes into one request and is not kept, shown or logged. The sign-ins, the channel's changes
and Talk's switch are the Mac's: Dot Pair holds the installation's token for them, and no phone's key makes them. A
refusal is shown in the engine's own words, which are English.

The window reads the installation's token from `api-token` for every
call and never shows it. Before each call that carries the token, and before it shows the engine as running, it asks
what answers at the engine's address to prove it holds that token (`GET /api/proof` with a fresh challenge, item 3656),
and sends the token only when the proof matches. No proof is kept between calls; a redirect, or a malformed,
mismatched, refused or oversized proof, stops the call, and a health check that answers without a matching proof shows
as failing. The proof shows who held the token when it was asked; it does not bind the later request's connection.
It speaks Turkish or English, following the Mac's language.

## Attachments on Dot Next and the web

In a new or existing Dot Next chat, tap **+** to take a photo or record a video with Camera, open the photo library
for photos and videos, or choose a document with Files — in that order (item 3620). The phone re-encodes video for a target size, not a preset
(item 1933): H.264 at 1.8 Mbps with 80 kbps AAC sound, its longest side at most 1280 pixels, at most 30 frames a
second, so a minute is about 14 MB and a quarter of an hour fits the limit. It shows the video's thumbnail, duration and
upload size. Every file goes to the daemon as the raw body of `PUT /api/attachments/stream` with the phone's key, written
to the Mac's disk as it arrives: a video or a sound is read from a file as it is sent, up to 200 MiB; a photo or a
document is held in memory, up to 20 MiB. Only a video over 200 MiB (about 15 minutes) gets
**Trim video** on its chip, to choose a shorter part. Files show their name, type and size. Up to 10 attachments go
with a message.

The composer is a messenger's (item 3802): a round **+**, the box, and one round button beside it. The button is the
microphone while there is nothing to send, **Send** as soon as there is, and **Stop** while a task works and the box is
empty; the microphone then stands in the box. While nothing works, the empty box has the camera there, one tap away.

In the composer a photo or a video stands as a tile: the picture (a video's first frame), its length at the foot, a play
glyph over a video and a × at the corner; while a video is re-encoded its tile is already there with a ring that fills
(item 1992). In the chat the owner's message shows what it carried above its words: a photo as its picture, a video as a
tile with its length that plays full screen on a tap, a sound or any other file as a chip with its name and size. The
files come from the run's `attachments` event (the first message) and the `steer` event (a message sent into a run),
and a video is played from `GET /api/attachments/{id}/media`, which serves it in ranges so that it starts at once and
can be moved through. The chat of a run older than the newest the phone holds shows no tiles until it is opened. The
web page shows the same tiles in its box and over a sent message ([Runs](runs.md#tools)). The model button in the
composer wears the provider's mark; a model of OpenCode or OpenCode Go always wears OpenCode's mark, and a DeepSeek,
Kimi, GLM, Qwen or MiniMax model that OpenRouter or Ollama hosts wears a neutral symbol instead of the gateway's.
A message sent while a task works has two grey ticks in its bubble, and two blue ones once the task has read it at
its next step (items 2947 and 3801): the phone reads the run's `steer_seen` event, which stands right after that
message's `steer` event, so each message of several keeps its own, and blue is never guessed. The message a task
begins with turns blue as the task starts. VoiceOver says the same in words (*Seen*, *Sent to the running task*) with
the time. A line under the bubble stands only for what the ticks cannot say: that the phone waits for the link, the
message's place in the queue, or why it was not sent. A note of Dot's or an answer to a question has no ticks. The
web draws the same as a 👋 chip on the bubble ([Runs](runs.md#dots-reactions-on-your-messages)).

After Send, the message's photos and videos stand in its bubble at once, from the phone's own previews, each with a
quiet ring of its share sent while it uploads (item 2109); under the bubble *Pending* and **Cancel upload** (no line
of its own says "uploading"; a message with no files to send has the clock alone), and the message goes the moment
its last file is on the Mac. The web does the same for a message that starts the chat's next run: Send no longer
waits for its files, they leave the box for the bubble, and the message goes when they are there; **Cancel upload**
beside *Pending* stops it and puts the words and the files back in the box, as a file that failed does, its chip
saying why. A message the Mac refuses or does not answer is never left *Pending* (item 2108): 507 (the Mac's disk is
below the floor Dot keeps free, `[store] min_free_gb`) and 413 make it *Not sent* at once, with the reason and **Try
again**; another 5xx, 408 or 429 after three tries, no answer while the link is up after five. If the link drops, the
outbox resumes when it returns. When you leave Dot or lock the phone right after Send, the message still goes, within
the 22 seconds the app asks of iOS for it; if it could not, a notification says **Not sent yet**. Open Dot, and it goes, or says
why the Mac refused it (item 3901). The outbox keeps a video as a file of its own beside its record, so a message waiting
for the link does not hold it in memory. After cancellation, tap **Try again** to retry the message; a transfer that
was cut leaves no part of the file on the Mac. On the Mac, choose **+ › Add files** in the web composer or drop the
video onto it. Dot keeps uploaded videos in the run's workspace, where `watch_video` can open them.

On the iPhone, **Edit** under a message that was *Not sent* claims it in one step (a second tap gets nothing, and **Try
again** waits while the composer takes it), puts its words and every file it holds (typed attachments and the photos of
an older build alike) back in the composer, and lets the message leave the outbox only once the composer has them. It is
all or nothing: a file that cannot be read or copied leaves the composer untouched and the message whole under *Not
sent*, with a notice, so that half of it is never in the composer and the whole of it queued (item 3075). **Edit from
here** and a **Retry** that could not send put the message's words and files back in the composer the same way (item
3535): the words at once, the files fetched from the Mac (`GET /api/attachments/{id}/download`, a video or a sound
streamed to a file of the phone's) and joining when they arrive, kept with the draft as any pick is. A file that
cannot be fetched, is past its kind's limit or finds no room in the box is left out and named in the toast, never
dropped in silence; sent again, the files go as new attachments. On launch and on return to the front the phone
settles every held rewind note, not only the open chat's (item 3578): words that never reached the Mac go back
into their chat's draft, kept for when it opens — a new chat's draft when the chat is gone or the rewind emptied
it — marked "Draft · …" on the chat's row, and nothing is sent without the owner. `/loop` leaves the draft and its
files in the composer until its first message is kept: a loop that is not made leaves them as they are,
and after a loop that was made while its first send could not be kept, the same command sends again and makes no second
loop, also after the owner left the chat and came back (the app model remembers it; closing the app forgets it, and the
composer's text changing away from the command forgets it too). When the connection or the model is replaced, the old
outbox is cancelled and waited for before the new one reads the file (`Outbox.quiesce`, which refuses a `start()` while
it waits), so a late answer cannot write an older picture of the file over a newer message; what was on the wire goes
again under its own key, which the Mac answers once.
An outbox file the phone cannot read is never emptied in silence (item 3461). A file whose words do not decode, or one
an older build wrote, is kept beside it as `outbox.unreadable*.json` (never over an earlier one), the queue goes on
empty, and the phone says "This phone could not read your unsent items. You may need to send those messages again."
until the owner dismisses it; forgetting the Mac or a reset of its Dot removes those files. A file a newer build wrote,
or one that could not be kept aside, stays where it is and the outbox takes no new message until it can be read again,
as that build can still send what it holds.

## DotNext push and Live Activities

**Experimental (Deneysel)**, as Dot Next itself is until it passes its parity list on the owner's iPhone
([Maturity](maturity.md)): Apple accepts its Live Activity starts on the owner's Dot, and whether the lock screen shows
them, and the Turkish alerts, is not yet on record. Settings › Devices on the web wears an Experimental badge beside
Dot Next's QR code.

DotNext registers APNs and Live Activity tokens using its paired key and the existing phone routes. Its lock-screen
card shows running tasks, each task's live line and its elapsed time. Tapping it opens the task's chat. The daemon
updates the card and ends it when the last run ends. An end that APNs did not take (out of reach, busy, or its own
fault) goes again every 30 seconds until it does; an end APNs refuses for good, such as a gone token, is not sent again.
When the app is open and its live list shows no task at work, it ends a card none of whose rows started in the last
minute itself, so a lost end cannot leave the card saying "Working". A long task on the Mac can start a card by push, with
the silent announcement Apple requires for remote starts.

DotNext shows an alert for a question or approval, a stored successful or failed end, an end the goal check
found blocked, and what Dot tells on its own (item 3930): the end of a scheduled task, a draft, the morning brief, a
watcher's find, a schedule that did not run, a warning. A low- or medium-risk approval can be answered from its notification (items 3603 and 3726): **Refuse this
step**, and **Allow once** only where the notification shows the step's summary, which takes **Private task previews**
(below). Both work only with the device unlocked, send the decision to the daemon and a local notification
says how it ended; without **Allow once** a tap opens the chat, where the card shows the step. A question, a secret, a
hand-off and a high-risk step have neither action and open the chat so the owner reads the ask before answering. The
phone's language selects the English or Turkish task notice. The web uses Settings › General's language for the same task
notices. In the clear the alert contains fixed copy and a route, and an answerable approval's id: a watcher's name, a
draft's receiver and the words of a brief stay in Dot. A task you stopped stays quiet.

An alert that surely did not go (no connection to APNs was made, or it answered 429, 500 or 503) is tried three more
times, the first 10 seconds later, then within 40 seconds of the one before, each phone on its own (item 3880). One that
may have reached APNs is not sent again, so that it does not come twice. A restart drops the tries left.
Any push APNs refuses because Dot's sending token has expired, of a Live Activity too, is sent once more at once with a
new token (item 3663).

A tap opens what the notice is about: the chat, or the page of Settings its route names (schedules, AI services,
Devices, Maintenance, Problems, Memory, Plugins, Agents), or the chats.

The daemon defaults to `[apns].topic = "dev.dotagent.phone.next"` (item 2307). If your config explicitly sets the
retired app's topic (`dev.dotagent.phone`), update it and restart the daemon. Pair and open Dot Next to register its
tokens. Remove the retired app's phone registration in Dot Pair. Dot Next has its own Keychain and app group, so
the retired app's pairing and local drafts do not transfer.

On a paired iPhone, Dot Next asks iOS for notification permission and registers with APNs when it comes to the
foreground. Allow notifications in iOS Settings › Notifications › Dot Next. Dot Next's own Settings › Notifications
controls which alerts the Mac sends to this phone. A task that ends waiting on you or blocked uses
**Dot needs you**, a regular success or failure uses **Done, failed or blocked**, and drafts, briefs and what Dot tells
on its own use **Ready for you**. An alert naming a run of the
open chat shows only its badge, unless **Tell me even in the open chat** is on: that switch
(item 3540, off until turned on) belongs to this phone alone and never goes to the Mac, and with it on the alert
shows, with its sound, like any other run's. A notification leaves Notification Centre once its chat was opened, and
an approval's also when Dot Next comes to the front and the Mac says that step waits no more (item 3744). Leaving the
Mac takes its notifications and the number on the app's icon with it. While the app is connected, that number is how
many chats wait for you, so it goes once none does. Settings › Notifications also says when iOS hides
Dot Next's banners, or its previews while private previews are on. A bot profile's Notifications switch controls counts on the
phone's home. When Dot checks for useful work on its own and finds nothing to add to its list, the check
still appears in its chat but doesn't send a Done notification on the web or the phone. Checks you
steer, checks that ask a helper for work, new work, questions and failures keep their usual notifications.

If the daemon logs `400 DeviceTokenNotForTopic`, check that `[apns].topic` is `dev.dotagent.phone.next`. APNs refused
the push for that topic, so Dot drops the rejected token. Open Dot Next after correcting the topic so it can register
again.

DotNext signs for team `79DZ4AA4DW` and embeds `dev.dotagent.phone.next.liveactivity`. If signing reports that the
profile lacks `aps-environment`, enable **Push Notifications** on App ID `dev.dotagent.phone.next` in Apple Developer
› Certificates, Identifiers & Profiles and refresh or regenerate the app's provisioning profile. Automatic signing
also needs an App ID and profile for the widget extension. A topic-restricted APNs key must allow
`dev.dotagent.phone.next`. The build's `APS_ENVIRONMENT` must match its signing profile. Use `development`
for a development profile (including a cable install built in Release) and `production` for a distribution profile.

Away from the Mac, Dot Next comes through TestFlight (item 3532): `ios/Next/scripts/testflight.sh` archives a Release
build with `APS_ENVIRONMENT=production`, signs it for App Store distribution and uploads it to the app "Dot Next
Agent", whose internal group "Owner" takes every build automatically. The app tells the daemon its environment, so
pushes to a TestFlight install go to Apple's production host with the same key. A tester's invitation goes to the
email of that tester's App Store Connect account, so a phone signed in to another Apple ID never sees it: add the
phone's Apple ID as a tester, or join an external group's public link, which needs no email.

At the Mac, `ios/Next/scripts/install_phone.sh` builds Release with
`APS_ENVIRONMENT=development`, signs it for development and installs it with `devicectl` on the paired iPhone, by
cable or over the same Wi-Fi. The phone is picked from `devicectl`'s JSON listing as the one paired physical
iPhone in reach (item 3078); with more than one, the script names them and installs nothing until one is passed
by its identifier, `ios/Next/scripts/install_phone.sh <device-id>`. Installing over a build signed the same way keeps the saved Mac address and key;
installing over a differently signed build drops them, and the phone is paired again. App Store Connect refuses a build whose App Intent
words name Apple's products or Siri (error 90626); `tests/unit/test_ios_intent_words.py` catches that first.

## The iPhone app's calls

What the native iPhone app asks of the daemon, as a contract the app can be written to (`ios/`). Every path is under
`/api` of the tailnet address the app was given (`https://<mac>.<tailnet>.ts.net`); bodies and answers are JSON.

**Auth.** `Authorization: Bearer phone.<id>.<secret>`: the phone's own key, from pairing with the code in Dot Pair
(`POST /api/phone/pair`). The key is sent only after the host has proved it holds it
(`GET /api/proof?nonce=...&phone=<id>`, no key on that call, item 2957), once per connection. A call that belongs to one
phone (its switches, its tokens) answers **403** to the Mac's own token, which belongs to none; `GET /api/away` and
`GET` and `POST /api/away/read` are read with either. With no valid token every call is a **401** (`a valid bearer token
is required`), also with the key of a phone that was removed. A request from another origin is a 403 and one to a host
that is not Dot's a 421, before that.

**Errors.** Every error is `{"message": "...", "context": {...}}`. A body with a key that is not named, a value of another
shape or a query that is not valid is a **422** whose `context.errors` names each field (`type`, `loc`, `msg`; never the
value refused), and nothing was changed. A phone removed while its call was on its way is a **404** (`that phone is not
paired`) and nothing is kept for it.

**The calls at a glance** (the sections below have the bodies, the replies and what each changes):

| Call | Auth | Item | Answer |
| ---- | ---- | ---- | ------ |
| `GET /api/phone/push-settings` | the phone's key | 1421 | 200, the three switches |
| `PUT /api/phone/push-settings` | the phone's key | 1421 | 200, the switches kept |
| `POST /api/phone/live-start-token` | the phone's key | 1425 | 204 |
| `DELETE /api/phone/live-start-token` | the phone's key | 1425 | 204 |
| `DELETE /api/phone/self` | the phone's key | 3658 | 204, that phone removed |
| `GET /api/away?since=<seconds>` | any token | 1424 | 200, what Dot did on its own |
| `GET /api/away/read` | any token | 1356 | 200, `{read_at}` |
| `POST /api/away/read` | any token | 1356 | 200, `{read_at}` |
| `GET /api/drafts?limit=` | any token | 1825 | 200, the drafts that wait for you, newest first |
| `GET /api/threads/view?limit=` | any token | 1686 | 200, the chats with their revisions |
| `GET /api/threads/stream` | any token | 1686 | the list's event stream |
| `GET /api/threads/{id}/view?tail=&before=` | any token | 1686 | 200, the chat at its revision |
| `GET /api/threads/{id}/stream?cursors=` | any token | 1686 | the chat's event stream |
| `GET /api/screen/live?quality=hd\|light&notices=1` | any token; not a phone's while another phone holds the Mac | 1264, 1837, 3770, 3779 | the Mac's screen, H.264 frames and black notices |
| `GET /api/runs/{id}/screencast` | any token | 1838 | the run's browser tab, JPEG frames |
| `POST /api/runs/{id}/takeover/screen` | any token | 470, 1840 | 202, the run held for this screen |
| `POST /api/runs/{id}/input` | any token | 470, 1840 | 200, what the page took |
| `POST /api/runs/{id}/handback` | any token | 1840 | 202, the run goes on |
| `POST /api/runs/{id}/wait/end` | any token | 2754 | 202, the run's wait ends as held and the run goes on |
| `GET /api/threads/search?q=&limit=` | any token | 1882 | 200, finds in what the chats say |
| `GET /api/threads/search/files?q=&limit=` | any token | 2032 | 200, the files of the chats, by their names |
| `GET /api/threads/mentions?limit=` | any token | 2755 | 200, the chats the composer's `@` offers, whose each is |
| `POST /api/phone/metrics` | the phone's key | 1926 | 204, the phone's performance record kept |
| `GET /api/phone/metrics` | the phone's key | 1926 | 200, its summary of the last seven days |
| `POST /api/desktop/remote-input` | the phone's key; turning on also Face ID | 3501 | inert; see below |
| `POST /api/desktop/hold/challenge` | the phone's key, once it turned control on | 3501 | a one-use hold challenge |
| `POST /api/desktop/hold` | the phone's key + Face ID | 3501 | the inert hold lease |
| `GET /api/desktop/hold` | the phone's key | 3567 | `{"warning": …}`: the managed shell restart warning, nothing else; starts no hold |
| `POST /api/desktop/hold/{hold_id}/input` | the phone's key, within its signed hold | 3501 | an inert receipt; nothing is posted |
| `DELETE /api/desktop/hold/{hold_id}` | the phone's key | 3501 | the hold ended (stop) |

What changed in calls and replies that were there before: **every alert push carries `aps.badge`**, how many things
wait on you (item 1422; [below](#what-the-daemon-pushes-to-the-app)); `GET /api/away` lists more runs and says each run's
`source` (item 1424); and removing a phone (`DELETE /api/phone/phones/{id}`, the Mac's token alone) also drops its switches
and its push-to-start token. The registrations the app made before are as they were: `POST
/api/phone/apns` (`{"device_token", "start_token", "environment"}`: the device token in lowercase hex; `start_token`,
a key that must be there, `null` (a token in it is kept and never read: the token that starts a Live Activity goes by
`POST /api/phone/live-start-token`); and `"sandbox"` or `"production"`), `POST /api/phone/apns/activity` (`{"run_id":
"fleet", "token"}`) and `DELETE /api/phone/apns/activity` (with `?token=` to forget one activity's token), each 204.
`DELETE /api/phone/apns` forgets the device, its start token and its Live Activity (item 3657): Dot Next calls it as it
lets go of the Mac, with a place of its own in `x-dot-post-order`. A device token is one iPhone, so registering it takes
the row of another pairing that held it, and a post whose place is no later than the last one for the same token is
refused (409), whichever pairing made it and after the `DELETE` too.

### GET /api/phone/push-settings and PUT /api/phone/push-settings

Which of the three kinds of push the phone is told (item 1421). The switches are kept for the phone whose key asks
(a phone has its own; a removed phone loses them) and the daemon reads them for every alert it sends to that phone's
app through APNs; the Live Activity is not a kind of push and goes as before. A phone that never set them is told all
three.

- `needs_you`: something waits for your answer: an approval, a question (also one a run left), a secret, a hand-off,
  the end of a run that is blocked or waits on you; and Dot's own failures that you are to look at (a schedule that did not run or was switched off, a restart
  after an unexpected stop), so that switching the ends of tasks off does not silence them.
- `ready`: something is ready for you to look over: a draft written for you to send, and what Dot tells you on its own
  (the morning brief, what a watcher found).
- `done`: a run's successful or failed end that does not wait on you, or the notice of a schedule's run.
  A schedule's level of notices decides first what is told of it (nothing at "Never notify", item 3732); this switch
  decides whether the phone hears what was told.

`GET` answers 200 with the switches as they stand:

```json
{"needs_you": true, "ready": true, "done": true}
```

`PUT` takes all three switches together (a missing one, one that is not `true` or `false`, or any other key is a 422)
and answers 200 with what it kept:

```json
{"needs_you": true, "ready": false, "done": false}
```

Errors: 403 for the Mac's token; 422 for a `PUT` that is not the three booleans (the switches are as they were); 404 for a
phone removed while its `PUT` was on its way. Web push to a browser has its own switch (Settings › General ›
Notifications) and is not changed by these.

Dot Next's Settings › Notifications has a switch for each ([its alerts](#dotnext-push-and-live-activities)).

### POST /api/phone/metrics and GET /api/phone/metrics

The phone's own performance record (item 1926), which Dot Next shows in Settings › System › Maintenance under **This
phone's performance**. The app sends what iOS's MetricKit measured of it (about once a day: CPU and GPU time, the time on
screen and in the background, hang time, the median launch, the memory's peak, disk writes, cellular and Wi-Fi data, the
scroll hitches; and with a diagnostics delivery the count of its crash, hang, CPU and disk-write reports, never their
contents) and its own counters of each time it was open (the seconds, the bytes it read from and sent to the Mac, its
requests, the streams it opened and those that broke, how often it redrew a chat). Only numbers come: no chat's words,
no path, no stack. The reports wait on the phone and go when the app is open; nothing is sent from the background, and
nothing goes anywhere but the paired Mac. Launch can draw while the key, saved chats and waiting messages are read
away from the screen's work (item 2991). The performance report file is also read and saved separately.

**How long a message waited** (item 3890). Dot Next measures, from the tap on Send, when the first words of Dot's
answer are drawn in the chat (written word by word or whole, as **Response streaming** shows it), and apart from that
when Dot's line before the answer is drawn. A message is timed when the link is up and it goes into a new chat, or into
a chat that is current with nothing at work, queued or still to be sent. It is counted but not timed when it is sent
with no link, into or behind a run at work, or when its answer was not in front of the owner: the chat left, the app
gone to the background, the link lost, the owner scrolled away from the end before it came or already at the tap, a
sheet or a call over the chat, the run ending or asking without words, a refused message, or one the chat's router sent
elsewhere. A message sent from the share sheet, Siri, a notification or by voice is neither. These numbers go in a
report of their own with the app's, when the app leaves the screen, and reach the Mac the next time it opens; a Mac
from before item 3890 refuses that report alone, which is then dropped.

`POST` takes `{"reports": [...]}`, 1 to 50 reports, each with `source` (`metrickit` or `app`), `begins_at` and `ends_at`
(Unix seconds), `app_version` and `os_version` (at most 40 characters each) and the measures it has, each optional and
not below zero: `foreground_s`, `background_s`, `cpu_s`, `gpu_s`, `hang_s`, `launch_ms`, `peak_memory_mb`,
`disk_writes_mb`, `cellular_mb`, `wifi_mb`, `scroll_hitch_ms_per_s`, `crashes`, `hang_reports`, `cpu_exceptions`,
`disk_write_exceptions`, `open_s`, `bytes_in`, `bytes_out`, `requests`, `stream_opens`, `stream_breaks`, `redraws`,
`answer_ms` and `early_line_ms` (at most 100 whole milliseconds each, one for each message) and `untimed_messages`. The
daemon keeps the newest 600 reports of the last 30 days for the phone whose key sent them and answers 204. Any other key,
a value of another type or a report too many is a 422 and nothing of the request is kept.

`GET` answers the last seven days summed: `days`, `reports`, `last_at`, `app_version` (the newest report's), from
MetricKit's `foreground_min`, `cpu_s`, `hang_s`, `launch_ms` (the newest), `peak_memory_mb` (the highest),
`disk_writes_mb`, `cellular_mb`, `wifi_mb`, `crashes`, `hang_reports`, `cpu_exceptions`, `disk_write_exceptions`, and from
the app's own `open_min`, `dot_in_mb`, `dot_out_mb`, `requests`, `reconnects` (the streams that broke) and
`redraws_per_min`, and `messages_timed`, `messages_untimed`, `answer_p50_ms`, `answer_p95_ms`, `early_line_p50_ms`
and `early_line_p95_ms` (the median and the 95th percentile by nearest rank, over every time of the seven days; `null`
with none). Before the first report `reports` is 0.

Errors: 403 for the Mac's token (a record is a phone's own; one phone never reads another's); 404 for a phone removed
while its `POST` was on its way. Removing a phone drops its record.

### A payment's yes (item 2339)

Dot Next keeps a Secure Enclave key that iOS uses only after Face ID (`PaymentFace`), and registers its public key at
each start (`POST /api/phone/payment-key`, the phone's own key only), and at each return from the background until the
Mac answered (item 3741). Allow on a payment's card asks Face ID, signs
`dot-payment:<id>` and sends the yes at once with the proof (`proof` of `POST /api/approvals/{id}/decision`), never
through the outbox; a cancelled Face ID sends nothing. When the Mac refuses the yes with a conflict and the card is
still open (a kept payment's yes it could not deliver, item 3724), the card keeps its buttons and says the answer could
not be sent; a card someone else decided says so. This Mac's page lists the web UI's passkeys that wait for a phone,
each confirmed with Face ID (`POST /api/payments/passkeys/{id}/confirm`), and shows where each was made, its name and
when. Only the first Face ID key ever is trusted on first use (item 2342): a later one, from a new device or after a
change of Face ID, answers `"sent": "pending"` and waits; This Mac's page of a phone that approves payments lists it,
and Face ID approves it there (`POST /api/payments/phone-keys/{id}/approve`, a signature over
`dot-payment-key:<id>:<sha256 of the key>`). See [Safety](safety.md).

### Dot's asks to the phone (item 2051)

A run reads the calendars of the owner's iPhone, asks where the phone is and finds people in its contacts, with
three tools in the group `phone_app`: `phone_calendar_events`, `phone_location` and `phone_contacts_search` (item 2621).
It writes nothing on the phone: adding an event or a reminder there was removed in item 2713. Dot Next does them on the phone, through
EventKit, Core Location (when in use) and the Contacts framework. A run has these tools
only when Dot Next is open on a paired phone as it starts, its request waiting on the link below (item 2127): a run
started while the phone is away is not offered tools that could only say it cannot be reached. Where the daemon sends
APNs pushes (item 2335), the calendars are offered with Dot Next closed too: an ask that finds no phone
waiting sends every paired phone a background push (`apns-push-type: background`, priority 5, `{"aps":
{"content-available": 1}, "dot": "asks", "phone": "<the phone's id>"}`, nothing of the ask), iOS wakes Dot Next for about 30 seconds, and it takes
and answers the asks that wait (`PhoneAskLoop.answerWaiting`), the phone locked or not: its key and EventKit's store are
readable after the first unlock. When no push was taken and a refusal was only for the moment, the phones it surely did
not reach get one more within ten seconds (item 3663). The ask waits 25 s for the woken phone, then says it cannot be reached; iOS sends a few
such pushes an hour, later in Low Power Mode, and none to an app swiped away. The location is never asked of a woken
phone: served unseen it would be the owner's live location given silently (roadmap item 2333, O5), so it stays an ask
of Dot Next on the screen. Nor are the contacts (item 2621): Dot Next answers a contacts search only while it is in
front, and refuses one it is handed while it is not, so a locked phone gives no contact silently. The group is off at a
run's first step, as every group but core, and is turned on with `use_tools`.

For the owner's events a run reads one source, the first it has (item 2127, the run's instructions under Calendars):
`phone_calendar_events`, which holds every calendar the iPhone syncs (iCloud, Google, Exchange and the rest), then
`calendar_events` for the accounts signed in to Dot, then the Mac's Calendar through `apple_script`; a calendar's
website in the browser comes last.

The daemon cannot open a connection to the phone, so the phone holds one open to the daemon: while Dot Next is on the
screen its chat-list stream sends an empty `phone_ask_ready` notice only to the phone assigned the ask (item 2990).
Dot Next checks for waiting asks when the list stream opens, after a notice, or if it has to catch up, with
`GET /api/phone/asks/next?now=1`. That request returns the next ask (200) or nothing at once (204); it stays off the
network while idle. Older versions and background wakes still use the 20-second long poll.
The answer goes to `POST /api/phone/asks/{id}` as `{"answer": ...}` (204). Only a paired phone's own key reaches either
route (403 for the Mac's token); another phone's ask or one whose run stopped waiting is 404, and an unreadable
answer is 422. When the app goes to the background it closes its live streams, after up to 22 seconds in which it sends
what still waits; in that time it says neither the phone's place nor a contact (item 3901). An ask the phone does not take within
6 seconds, or does not answer within 75 (the first time, the owner answers iOS's permission question first), fails
with words that say so. The asks live in the daemon's memory: a restart drops them, and the runs that waited are told.

The asks, each with an `id` and a `kind`; a moment is ISO 8601 with its offset (the Mac's time zone, as a run gives it),
a day is `yyyy-MM-dd`:

- `calendar_events`: `start`, `end` (moments), `query` (words of the title, place or notes; empty for every event),
  `limit` (1 to 100).
- `location`: nothing more.
- `contacts_search` (item 2621): `query` (at least 2 characters), `fields` (one or more of `phones`, `emails`,
  `addresses`, `organization`), `limit` (1 to 25). An email (it has `@`) matches a contact's email exactly, case aside.
  A phone number (only digits, spaces and `+ - ( ) .`, at least 4 digits) matches a number whose digits are the same,
  or, leading zeros aside, end with the other's when the shorter has 7 or more (a country code, a trunk 0). Anything
  else is words, each of which must start a word of the contact's name, nickname or organization, case and accents
  aside (Turkish's ı as i); each word of the query has 2 characters or more. So no single search lists the address
  book, and `@gmail.com`, `a b` or `05` finds nobody; many searches together could still read much of it.

The answers, by `kind`:

- `events`: `events`, each with `id`, `title`, `start`, `end`, `all_day`, `location`, `notes`, `calendar`,
  `organizer`, and `more` (the time holds more than were listed). The run reads them fenced as content others wrote, as
  the calendars of the signed-in accounts, so it is tainted by them.
- `location`: `latitude`, `longitude`, `accuracy_m`, `at` (a moment).
- `contacts`: `contacts`, each with `id`, `name`, `organization`, `job_title`, `phones`, `emails`, `addresses` (each a
  list of `{label, value}`, an address on one line), the fields the ask did not name empty, at most 25 and 10 values of
  each; and `more` (more matched). The run reads the name, the id and the fields it asked for alone, whatever else the
  phone sent, fenced as content others wrote (a card comes from synced accounts and from vCards others sent), so it is
  tainted by them. Never a contact's note (iOS keeps it behind an entitlement Dot does not ask for), image, birthday,
  relations or social profiles.
- `refused`: `reason` (`denied`: the owner said no, or took it back in iOS Settings › Apps › Dot Next; `restricted`:
  the phone's restrictions forbid it; `failed`: it tried and could not, such as no calendar of that name; `not_asked`:
  the owner has not connected the contacts yet, item 2621) and `message`. A permission refused or restricted is said to the run in Dot's own words, with where the owner gives it
  back; a failure's `message` reaches it fenced, and taints it, since it may list calendars' names.

A time the run could not read (an all-day event whose `start` or `end` is not a day, a moment with no offset, an event
that ends before it starts, a location's `at` that is not a moment), or an answer of another kind than the ask, makes
the answer a 422 and ends the run's wait at once: it reads, in Dot's own words, that the answer could not be read and
that Dot Next and Dot may be of different versions.

Each permission is asked by iOS the first time an ask needs it, never when the app starts: full access to the calendars
and the location while the app is in use. The
contacts are the exception (item 2621): their question is asked only when the owner taps Connect on Dot Next's Settings
› Access, and a task that finds them not connected is told so (`not_asked`) without raising it. With iOS's limited
access the owner picks the contacts Dot Next may read, and a search reads only those. The words iOS shows are in
Info.plist in English and in `tr.lproj/InfoPlist.strings` in Turkish.

To the policy each (`phone_calendar_events`, `phone_location`, `phone_contacts_search`) is a `read` of low risk with
no flag, offered in every mode, research included. The web and the phone name each call in the same words in a chat's
work log (*iPhone calendar*, *iPhone location*, *iPhone contacts*).
A message the run then sends to a contact is judged where it is sent, as a message sent for the owner, as ever.

### Access: what Dot can reach (items 2622 and 2623)

**Access** (Turkish *Erişim*, the owner's ask of 2026-12-04) is the first row of Settings, on Dot Next under the
owner's card and on the web at the top of the list, "What Dot can reach on your Mac and iPhone". Three groups of rows,
the same on both: Plugins, Memory and How Dot asks; Mail, Calendar, Contacts and Passwords; Devices, Browser
and Location. Each row has its name and where it stands on one line, the state at the right (on Dot Next under the
name when the two do not fit, as at the accessibility text sizes, so neither is cut), and what Dot does with it in a
line under them, cut with an ellipsis. The state is in grey for how it stands ("25 added", "Connected", "Limited access", "While open", "Dot's own Chrome", the approval mode's own title or "Free
mode"), in the accent a step the owner can take ("Connect", "Off in iPhone Settings", "Set up on your Mac"). A tap does
that step. Access is the one place of those pages (item 2649, the owner's ask of 2026-12-05: one place per job):
Settings' list on Dot Next has no Permissions, Dot's computer, Memory, Installed plugins or Vault row, Maintenance no
Browser row, and the web's list no Rules, Memory, Vault, Plugins, Phone or Browser row; Access's row counts the notes
about you to check. In phone search, Access is still a search word for the pages it contains, and a result opens
over Access so Back leads there. On Dot Next a Mac row opens its page (Installed plugins, Memory, Permissions, Vault, Dot's computer, Browser;
Mail says its accounts are signed in on the Mac, in Dot Pair, since iOS lets no app read the Mail app), and
the three iPhone rows are read live from iOS: "Connect" asks iOS's own question then and there (the calendars', the
contacts' or the location's while in use), "Off in iPhone Settings" opens Dot Next's page of iOS
Settings, and a given one says what Dot does with it and where to turn it off. On the web the Mac rows open their
settings pages; the iPhone rows are what the phone last told, not links (the web cannot show iOS's question), with a
line under them that says when, and with no phone paired they read "No iPhone paired" and open Settings › Devices. The
words are roadmap item 2623's catalogue, in English and in the app's formal Turkish.

`GET /api/access` says where every row of Access stands: `rows` in the page's order, each `{id, state, count, mode}` (`id` one of
`plugins`, `memory`, `asks`, `mail`, `calendar`, `contacts`, `passwords`, `devices`, `browser`,
`location`; `state` a key the clients word; `count` the number it words; `mode` the approval mode when `state` is
`mode`), `to_check` (Memory's notes about the owner to check) and `phone` (`{name, at, stale}`: which paired phone's
report the iPhone rows show, when it came, and whether it is older than 7 days). It carries states and counts: no
account, address, contact or phone id. It is never cached (`Cache-Control: no-store`); the Mac's token and a phone's
key read it alike.

Dot Next tells what iOS lets it reach at `PUT /api/phone/access` when it comes to the front, when Access opens and after
the owner answers a permission question: `{"calendars", "contacts", "location"}`, each `allowed`,
`not_asked`, `denied` or `restricted`, besides `write_only` for the calendars (EventKit's write-only access), `limited`
for the contacts (the owner picked some) and `approximate` for the location (reduced accuracy). 204; 403 for the Mac's
token (a report is one phone's); 422 for a state a thing does not have. The body names no phone and no
time: the phone is the key's, the time the daemon's. The daemon keeps each phone's newest report in
`<home>/phone_access.json` (nothing of the owner's in it), shows the newest of a phone still paired, and drops a removed
phone's at the next report. A Dot Next of before item 2713 also tells `reminders`: it is taken and never kept, and a
`phone_access.json` written then, which holds it, loads as before. A report is words for the page and nothing else: no tool and no decision reads it, and each
ask to the phone reads the real permission from iOS. A row of the iPhone reads `no_phone` with no phone paired, and
`unknown` while no paired phone has told, or the newest report is more than 7 days old.

### Answering cards

The card’s approval ID is the `id` in the decision routes:

| `kind` | Answer |
| ------ | ------ |
| `approval` | `POST /api/approvals/{id}/decision` with `{"approve": true}` or `{"approve": false}`; `"note"` (text, optional), `"remember": true` (with a yes: do not ask again in this chat), `"by": "ui"` or `"cli"` are the other keys. 200, the approval as it is stored; 409 when it was answered already. |
| `question` | The same route; `"note"` carries the answer: the label of the option chosen (several joined with `"; "` when the question takes several), then what was written on a line of its own. `{"approve": false}` skips it. |
| `secret` | `POST /api/approvals/{id}/secret` with `{"value": "<the secret>"}` (1 to 8192 characters) for a card of one field, or `{"answers": [{"name": "<NAME>", "value": "…"}]}` with every field of a card of several (item 2040; a file's field takes a key in PEM, up to 16384 characters; `{"value"}` on such a card is a 422 that says to update the app), which the daemon holds for the chat's commands for 24 hours and writes nowhere else; `{"approve": false}` on the decision route skips it (a yes there is a 422). |
| `handoff` | The decision route: `{"approve": true}` says you did it and the run goes on, `{"approve": false}` skips it. |

**Hand-offs** (item 1423). A step only you can do is a hand-off: the policy hands a credential (a password or a code the
run was not given, a login) and a payment to you in every mode that asks, and the run parks at it: it waits for your
answer and, unanswered in time, the step is refused or, with `[policy] unanswered = "park"`, kept for you while the run
goes on without it. It is **told as `needs_you` and pushed as such** ("Dot needs your help", the run's route and the fixed
line, nothing more), and it closes with the card: when you say you did it or skip it, when the run's wait ends, when the
step's time kept for you is over, or when the run ends. The badge counts **one hand-off for a chat**: the newest (the
ones kept before it wait behind it, and count once it is answered). Activity lists the card in the run's own chat.
Answer it as before with `POST /api/approvals/{id}/decision`. What is **not** a hand-off here: a human check (a CAPTCHA,
"Press & Hold", Turnstile), which Dot passes itself as a standing instruction ([Captcha](captcha.md)), and a login page
that Dot meets without a step the policy hands over (it asks you with `ask_user`, a `question`, or with `ask_secret`, a
`secret`): the browser tools give the daemon no sure sign that a page is one only you can pass, so none is recorded.

### POST /api/phone/live-start-token and DELETE /api/phone/live-start-token

The token that starts the phone's Live Activity by push (item 1425; `Activity<DotFleetAttributes>.pushToStartTokenUpdates`,
iOS 17.2 and later). The app sends it as iOS gives it, and again whenever it changes, with the phone's own key; it need
not have registered its device (`POST /api/phone/apns`) first, and registering the device never erases it. The Mac's
token is refused (403).

Body of the `POST`, the token in lowercase hex (64 to 512 characters; any other key or shape is a 422):

```json
{"token": "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718"}
```

Reply, 204, with no body. `DELETE` (204, no body) forgets the phone's token: the app says it has none (Live Activities
switched off). A token APNs calls gone, and a removed phone, are forgotten too. Errors: 403 for the Mac's token; 422 for
a token that is not lowercase hex of 64 to 512 characters or a body with another key; 404 for a phone removed while the
call was on its way (nothing is kept).

Dot Next sends the token it holds at startup and again when ActivityKit changes it. The device's registration still
carries `start_token: null`. Switching Live Activities off sends `DELETE`; switching them on sends the current token.
A card's own token is posted to `/api/phone/apns/activity`. For both tokens, while the app can run and is still paired,
a temporary failure retries after 1, 2, 4 and more seconds, up to 60 seconds between tries. A return to the network
or to the front wakes an unanswered post at once. A refusal that would repeat waits for such a return or a new value.
When a card ends, the phone waits for its current post, then asks the Mac to forget the values that might be registered
for that card. Each removal matches the token: it cannot remove another card's different token. A replacement card
waits for retirement before registering its own token. Leaving the Mac stops registration retries. Cleanup uses the key
the phone held; if the phone is offline, removing its pairing on the Mac forgets its tokens there.

What the daemon does with it: when a row of the Live Activity is at work (a command that ended in the background at once,
any other row after 30 seconds of work: a run of the owner's, or the run that goes on in their chat when an agent's order
came back or a run was resumed), the phone has no activity registered (`POST
/api/phone/apns/activity`), and no start was sent to it in the
last ten minutes for the runs at work, it posts this to APNs, to the phone's token, with `apns-push-type: liveactivity`,
`apns-topic: <bundle id>.push-type.liveactivity` and `apns-priority: 10`:

```json
{
  "aps": {
    "timestamp": 1764000000,
    "event": "start",
    "content-state": {"active": 1, "rows": [{"runId": "run_mf3k2w9z_a1b2c3", "title": "Deploy the site", "agent": "Dot",
      "status": "working", "kind": "thinking", "line": "Thinking", "startedAt": 1763999970.0}]},
    "attributes-type": "DotFleetAttributes",
    "attributes": {"fleetId": "fleet", "phone": "0123456789ab"},
    "input-push-token": 1,
    "alert": {"title": "Dot is working", "body": "Open Dot to see it."},
    "stale-date": 1764014400
  }
}
```

`content-state` and `attributes` are `DotFleetAttributes.ContentState` and `DotFleetAttributes` of `ios/Shared`, exactly as
the updates of an open activity carry them; the alert is the lock-screen text of the start and is fixed: no run's
title, command, address or answer goes in it (the chat's short title is in the first row, as in every update). The app
that gets it starts the activity, is woken, and sends the activity's own token (`POST /api/phone/apns/activity`), after
which every change goes to that token as before. This follows Apple's "Starting and updating Live Activities with
ActivityKit push notifications": the push-to-start token comes from `pushToStartTokenUpdates` and goes to the server; a
start is `event: start` with `attributes-type`, `attributes`, `content-state`, `timestamp` and an `alert`, which is
required, and, for iOS 18 and later, `input-push-token: 1` "to start a Live Activity and receive a new push token" (the
daemon needs the started activity's own token, which the app sends it; iOS 17.2 does not read the key; not tried on a
phone); the headers are `apns-push-type: liveactivity`, `apns-topic: <bundle id>.push-type.liveactivity` and
`apns-priority` 5 or 10, 10 counting toward the hourly budget, so a start, rare by its rate, goes at 10. A phone whose
token APNs refuses as gone loses the token and not its device; the app gives a new one when iOS changes it.

### GET /api/away, GET /api/away/read and POST /api/away/read

What Dot did on its own while you were away (item 1424), and the moment you last looked, which Dot keeps for every device
(item 1356: the iPhone, the Mac and a browser agree on what is news). Any token reads and moves them, a phone's key too.

`GET /api/away?since=<seconds since the epoch>`. `since` is required and a number of 0 or more (a missing or negative one
is a 422); the daemon takes it within the last seven days and never after now. Reply, 200 (`until` is now):

```json
{
  "since": 1764000000.0, "until": 1764003600.0,
  "done": 3, "failed": 1, "cancelled": 0, "working": 1,
  "runs": [
    {"run_id": "run_mf3k2x1a_1c04d1", "title": "Deploy the site", "source": "background",
     "agent_id": null, "status": "done", "steps": 4, "created_at": 1764000100.0, "finished_at": 1764000160.0,
     "answer": "The deploy finished."}
  ],
  "decisions": {"reviewer_approved": 0, "reviewer_denied": 0, "yolo_approved": 2, "yolo_denied": 0},
  "decision_runs": [{"run_id": "run_mf3k2x1a_1c04d1", "title": "Deploy the site", "reviewer": 0, "yolo": 2, "denied": 0}],
  "drafts": 1
}
```

- The runs are those of every source Dot starts by itself and nobody watches (a schedule, a watcher's run,
  Dot's own initiative, a reply to a mail), an agent's work (`team`: a run sent it, so it has a parent; not one with a run
  of the owner's above it, which they wait for with the work in it) and a command that ended in the background
  (`background`), and what ran in an agent's own chat under a source that is not the owner's (`ui`, `cli`, a review, an
  eval, an agent's welcome and a run resumed after one the owner started are theirs: they wait for them, and are not
  listed). Dot keeps no record of who was looking while a run worked, so a run the owner started and walked away from is
  not listed either; the chat's unread dot says it ended.
- `title` is the name of the schedule, else of the chat (for a reply, an agent's work or a command in the
  background), else the first line of the goal; `source` says what started the run; `status` is `done`, `failed`,
  `cancelled`, or a state of a run that works (`queued`, `running`, `blocked`, `ending`); `answer` is the first line of its
  answer with its secrets masked (200 characters at most). The counts are of every such run since the moment, `runs` is
  the newest fifty, and the view carries no summary and no arguments of an approval.
- `decisions` and `decision_runs` count the approvals the main model and `yolo` answered for you in those runs and
  their helpers (the ten runs with the most); `drafts` is how many drafts they wrote that still wait for you.

`GET /api/away/read` answers 200 `{"read_at": 1764003000.0}` (`null` before any device marked it). `POST
/api/away/read` takes `{"until": 1764003600.0}` (the `until` of the card that was shown: a number of 0 or more, no other
key, or a 422) and answers 200 with the same shape, where the mark stands now: it never moves back and never past now. The
first visit from any device marks it and shows nothing, so the card never pours out history.

### The Activity screen of Dot Next (item 1826)

The iPhone app's Activity screen (Dot's profile › Activity, item 3601; there is no tab) shows what the owner needs
away from the Mac to watch, answer or direct Dot's own work;
the model that looks for work stays on the Mac; a watcher is added and changed in Activity › Watchers (item 3443). The screen shows all of Dot's, and so does Dot's profile › Activity. An agent's profile › Activity opens the screen
limited to that agent (`ActivityScreen(agent:)`, item 2022): it then lists that agent's runs and rows alone (by the
row's `actor_id` and the run's `agent_id`), leaves out what belongs to Dot as a whole and Mark as read, never marks the
moment, and counts that agent's runs among the fifty newest the daemon lists, so in a busy week the counts can be lower
than what it did. Each part is
read from its own route. A section that could not be read is a row with its name, the reason and a Retry for it alone;
the others stay usable. A Mac that cannot be reached, or that refuses this phone's key, is said once over the page.
Pull down to refresh all sections. Activity also refreshes on lifecycle events and when the connection returns.

- **While you were away**: the card of `GET /api/away` against the moment of `GET /api/away/read` (the first visit from
  any device marks it and shows nothing), its two newest runs and the two runs with the most decisions until Show more,
  each opening its chat; Mark as read posts the card's `until`.
- **Ready**: the drafts that wait (`GET /api/drafts`, a failed send among them, in red with the application's words). A
  draft opens as its card: to whom, the subject and the words, which may be changed; Send (with Mail or Messages) and
  Discard each ask first (`POST /api/drafts/{id}/send` and `/discard`); one answered on another screen (409) leaves the
  list. While it is sent or discarded the card stands still and says so; a refusal gives it back with your words.
- **Plugins** (item 2062): the plugins the scout proposes (`GET /api/plugin-scout`), each with what it
  does, why it fits, what it needs, its publisher and its review's risk; Install (asking first when its review rates it
  medium or high risk) and Skip (`POST /api/plugin-scout/{id}/install|skip?kind=`). Above them, **Waiting for your
  approval** lists the servers of installed plugins that wait, as Connect apps does (item 3735). Settings › Access › Plugins lists installed plugins and offers Revert or Remove, and installs a gallery plugin that is not installed (item 3449).
- **Needs you, Working, Later today, Earlier today**: the sections of `GET /api/activity`; a row of a run
  opens its chat (a delegated run the chat at the top of its chain), where an ask is answered with its whole card.
  A notification's tap, a `dotnext://run/<run id>` link and a row of Activity open a run through one resolver (item 2845):
  a row that names the chat at the top of the run's delegations opens it with no read, else the phone reads the run, and
  the runs that delegated it, from the Mac (`GET /api/runs/{id}`) and opens the chat of the one no run started, under its
  bot's or its team's header; an older notification or link that carries only a run's id is enough. When the Mac cannot be
  reached a toast says so with **Retry**, which opens the run again, and it no longer only writes a line to the log.
- **Dot comes to you**: the morning brief and the evening check-in with their switches, **Time and days** (`PUT
  /api/brief`, `PUT /api/checkin`; the brief's own lines too, item 3857), the brief's Write one now (`POST
  /api/schedules/{id}/run`) and the last one's chat; **On its own** (`/api/initiative`: the switch, the list with Remove and Again, a thing added);
  **Watchers** (`GET /api/watchers`, each with how its looks go and its switch, sent whole with `PATCH
  /api/watchers/{id}`). The form of a watcher names under it what Add or Save still waits for. Without a signed-in
  account, or without GitHub, it offers **Connect apps**, which opens over it and leaves what was typed (item 3696).

### A chat kept in sync: views, revisions and streams (item 1686)

Four calls keep a client's picture of the chats the same as the daemon's, after any break, on any link. They are new
beside the old calls, which stay as they were. Their shapes are frozen in
[`docs/schemas/thread-sync.schema.json`](schemas/thread-sync.schema.json) (JSON Schema, made from the daemon's models by
`scripts/thread_sync_schema.py`; a test fails when the two differ, and the app's tests read the same file).

**The revision.** Each chat has a `revision`, an integer that grows whenever something its view shows changes: its name,
pin, seen mark or choices; a run of it or of one of its helpers starts, ends or is rewound; its queue, the queue's hold
or claim; a reaction; a schedule whose runs go on in it; an ask or a draft of its runs
or their helpers; a helper let go to the background or its report handed; its terminal sessions. A step of a run (its tokens, its events, the words being written) moves
nothing: that comes on the stream. SQLite triggers on those tables move it, in the transaction of the write, whichever
process writes (a `dotx` command too), and the terminal sessions, which live in the daemon, move it with the same
statement. Revisions come from one counter for every chat: a chat's revision only grows, not by one, so a client
compares it for equality, never counts gaps. `tests/unit/test_thread_revision.py` lists every table that names a chat or
a run and fails for one that neither has the triggers nor says why it is not a chat's state.

**`GET /api/threads/{id}/view`** answers the chat's small state (`ThreadView`): `revision` (read first, so a change made
while the rest is read moves the chat past it and is told), `thread`, `summary` (the list's row, `null` for a helper's
chat), `runs` (its newest `tail` runs, 20 by default and 50 at most, oldest first; `older` says more are left, read with
`before=<run id>`), `newest` (the newest run's page, as `GET /api/runs/{id}`, its `account` among it, item 1746: a step moves no revision,
so a view kept by revision holds the account of its last move until the run ends; `null` with no events for a page read
with `before`) and
`newest_events` (the tail of its
events, 200 at most, `newest_events_cut` when older ones were left out), `shown_events` (the page references
and the `cards_shown` events that hold a chart, products or a social post (item 2188), of the returned runs, with their original event ids for placement in
the transcript), `queue` (as `GET /api/threads/{id}/queue`),
`asks` (the approvals and questions waiting, its helpers' among them, and the questions, secrets' cards and kept steps a run left and went on without, item 2223), `helpers` (the runs its runs started in chats of
their own, newest first, the newest 50 at most (`background` is drawn from them), each with `run_id`, `thread_id` (the helper's own chat, which a row opens), `title` (the first
sentence of its goal with no ids in it, 80 characters at most), `status`, `started_at`, `finished_at`, `provider`,
`model`, `effort`, `step` while it works (`tool`, a short `target` from its arguments, the plain `line` such as "Running
a command", and `at`), `blocking` (whether the run that started it still waits for it, false once let go to the
background) and `stop`, the path to `POST` to stop it), `background` (what works for the chat with no run of it waiting:
`kind` `helper` (let go to the background), `command` (a terminal session's background command) or `loop` (its
switched-on loop), with `id`, `title` and `started_at`), `schedules` (as the chat's Automations), `reactions`, `drafts`
(those that wait and those whose send failed, which still take Send or Discard; its helpers' among them) and `terminals`. The stream keeps the helpers live: their events come on it, and
each change of their status moves the chat's revision. 404 for no chat. A cold
open is this one call, made beside the stream's.

**`GET /api/threads/view`** answers the chats as the list shows them (`ThreadsView`): `revision`, the shared counter every
chat's revision is taken from (it moves on a deleted chat too, so it may be above every chat's), and for each chat its `summary`, `revision` and `asks` (how many wait in it, those a run left among them, a helper's counted in its
parent's chat), plus `ask` when one waits (item 3590): `kind` `question` or `approval`, and for a question its short `topic` from the newest ask's header, empty when it has none. The list reads it in one query beside the counts. The page reads helper counts and switched-on loops together, without loading each
helper's latest event or each chat's schedule panel. To show the latest run and exact turn count, it looks up the
newest visible top-level run for each eligible chat and reads its stored count, instead of ranking the entire run
history on every read. Opening an individual chat still shows the full details.

**`GET /api/threads/{id}/stream?cursors=<run id>:<event id>,...`** is the chat's event stream. `cursors` names, for
each run the client shows, the newest event id it holds of that run (take it from `newest_events` for the newest run);
a run named that is neither the chat's nor one of its helpers is a 404, a malformed list a 422. The stream sends each
named run's stored events after its cursor, then the events of the chat's runs and helpers at work from their start,
then `synchronized` (`{revision, runs: {run id: newest event id sent}}`), and goes on live: a run that starts later in
the chat (its `run_queued` first) and every helper a followed run starts come on the same stream, which no run's end
closes. Each frame is an event as `/api/runs/{id}/stream` sends it (`id:` for a stored one, `event:` its kind, `data:`
the event); the words being written (`delta`) have id 0 and only add to the step being written, which a client that
connected mid-step shows as being written until the step's stored event comes. The words go out at most about twelve
times a second (item 1926): the tokens a model writes within 80 ms of each other, of the same run, step and kind, come
joined in one `delta`, so a phone wakes for a few tokens at a time, not one; any other event sends the words held first. `thread_changed` (`{thread_id,
revision, deleted}`, id 0) says the chat's revision moved: read the view again. `deleted: true` ends the stream.
Cursors are per run because event ids are one order for all runs but not told in that order: a run of a `dotx` command
reaches the daemon half a second late, and two runs stored at once may be told the other way round. A stream that falls
behind, and a stream opened again from the cursors, read each run a little behind its cursor (64 ids), so an event may
come again: keep one per id. Traffic in unrelated chats does not fill this stream’s queue (item 2987). The private
snapshots a run needs to resume are kept in the store, not sent to clients.

**`GET /api/threads/stream`** is the list's: first `synchronized` with the newest revision of any chat (`runs` is
empty), told once the stream hears every change, so a list read at an older `revision` is read again; then the kinds
of `/api/stream` (a run queued, started or ended, an approval asked or decided, a queue changed...) and
`thread_changed` of every chat, a deleted one with `deleted: true`; never a run's own steps; `resync` when it fell
behind (read the list again).

A run's stream and a chat's stream that fell so far behind that words being written were lost send a `delta` of `kind`
`reset` for each run that lost some before they write on, so a client never joins words across a hole; the step's stored
event brings them whole.

**Freshness.** The two thread streams keep their 5 s keepalive by default. A paired phone can send `X-Dot-Heartbeat: 30`; a
daemon that echoes `X-Dot-Heartbeat: 30` sends idle keepalives every 30 s, and Dot Next reconnects after 45 s
of silence (12 s without the header). Failed connections and a return to the foreground still read a fresh view.
A client is live once it read the view after its stream opened and the stream said
`synchronized`; any break, a `resync` or a `revision` other than the one it holds means reading the view again. The
daemon tells a moved revision within half a second of the write (it reads the moved revisions every 0.5 s, as it relays
`dotx` runs). A daemon from before these calls answers them 404: the app says to update Dot on the Mac, and needs no
relaunch once that is done. It asks the Mac again each time it comes back to the front or back online, and every minute
while it stays on the screen. A refused key is asked again only on coming to the front or back online, never by a
clock.

### Watching from the phone (items 1837-1840)

Dot Next shows the Mac's screen and a run's browser live, and lets the owner take a run's page over, with the routes the
web uses:

- **Watch the Mac** (Activity, and the Computer row of a bot's profile, which opens a run's live picture with Take over when one of its chats follows one): `GET /api/screen/live?quality=&notices=1` read as long as the viewer is open, in the format of
  `dotagent/desktop/live.py`, decoded by the phone's own H.264 decoder. `notices=1` (item 3779) adds frames of kind 3
  on the same 13-byte header, never decoded or metered: a black notice whose payload names why the picture is black
  (`locked`, `display_asleep`, `screensaver`, `permission`, `hidden`, `black_unknown`), which the viewer shows instead
  of "Live", or `clear` once a real frame came back. A stream that breaks drops the notice it told: the next one hears
  it again at once if the picture is still black, and no stale reason stands over a picture that came back. A phone with
  this build needs the daemon deployed first: an older daemon answers the unknown `notices` query with 422. `hd` is the
  page's (1920 pixels on the longest
  side, 60 frames a second, a key frame every 4 s); `light` (item 1837) is a capture of its own at 1280 pixels, 30
  frames a second, a fifth of the bit rate and a key frame every 2 s, for a weak link. The viewer's Automatic
  reads `light` on a link iOS calls expensive or constrained (cellular, Low Data Mode) and after twelve frames in a row
  came more than a second behind the Mac in `hd`; HD and Low data are the owner's to choose. Nothing is read while the
  viewer is closed or the app is away; a stream that breaks is read again after 1, 2, 4, then every 8 s; a refusal is
  said in the daemon's words with Try again, and the refusal for no Screen Recording on the Mac (403 with
  `context.reason` `permission`, item 3799) in the black notice's words. The status is said once: in the header
  while a frame is live, otherwise in the centre placeholder with the full reason; an ended run's centre says
  "Task ended." The run viewer's menu is announced as Choose run, the Mac viewer's as Quality, and the picture's
  VoiceOver hint names the zoom only while watching and says "You control this page." while the page is held.
- **Following a run** (a chat): a mini player floats at the top of the chat after a frame arrives from the run's
  browser (`GET /api/runs/{id}/screencast`) or from the Mac's screen during a desktop call. It closes when the task
  ends, the browser loses its page, the desktop call ends, the run waits for you or is queued, or five seconds pass
  without a frame. It comes back when live use resumes. The player shows what the run does now, read from the run's newest unanswered call with the mark and
  the words of that call's row in the chat's work log (item 1996: a page's call wears the globe and reads "Browsed
  example.com", as in the chat); while the run makes another call (a command, a file), that call's row the same way;
  between calls, Thinking or Writing. A tap opens it full screen (zoom with two fingers or a double tap, landscape), and the header's Watch live does
  too. A helper of the chat that drives its browser or the desktop (a part Dot handed out, a team's bot) is followed the
  same way (item 2288): the chat's own run first, else its newest helper at work, and the full screen's menu switches
  between every run of the chat that can be followed now, the title naming the helper. Only the chat on screen is
  followed. The browser subscription stays open while the chat is on screen so that fresh frames can bring back the
  player or its folded Live pill. No click point is drawn: a step names its element by a ref, whose place
  on the picture the phone does not know.
- **A question while you watch** (full screen, item 2936): while the full screen is open, a question, approval,
  hand-off or secret of the chat that waits on you shows a banner over the picture ("Dot needs you", its first line,
  "+N more" when others wait) and the phone gives a tap of feedback once for each one that comes while the picture is
  open, not for one already waiting when it was opened. A tap opens the chat's own card in a sheet over the picture,
  which stays open behind it; the banner goes when the card is answered, and a step that needs nothing from you shows
  none.
- **Taking over** (full screen, a run's browser): Take over is `POST /takeover/screen` (nothing comes to the front of
  the Mac); the owner's taps click (a second tap within 0.35 s is a double click), a one-finger drag scrolls the page on
  its own scale, a press held drags, two fingers move the picture, and the keyboard button types on the page (Return is
  Enter, ⌫ Backspace), sent as `POST /input` batches as the web's `control.js` does. Hand back is `POST /handback`. A
  409 is said as the daemon means it: `remote_input` off (with where to switch it on), a step still going ("Dot is
  finishing a step; try again in a moment."), or a hold that ended elsewhere (the controls go back to Take over). While
  the Mac is held from a phone, this one too, `POST /takeover/screen` answers 422 with "Desktop input paused" and leaves
  the run and its page as they were (item 3544). A run held from the Mac or the web shows Hand back on the phone too.

### Live Mac control routes (item 3501)

The five `/api/desktop/…` routes in the table are inert: item 3499's guard checks and records, but nothing posts
input yet. Each call needs the phone's own key; the main token is 403. Two take a Face ID signature from a registered
key (a pending key or passkey is refused): turning control on and starting a hold. A challenge needs control turned
on and input needs the phone's own signed hold; turning off and the stop need only the key, so stopping stays easy. A
refused target is 409, and so are a start and an input while macOS asks for a permission, a password, Touch ID or
whether to open a downloaded program on the screen, while an application takes keys in secret (secure event input, as a
password field does), and when Dot cannot read either (item 3771); all but the first also end a hold that is live. A
lease ends on unpair or the failsafe, and the audit keeps counts, phone, duration and end reason, never the input.

A hold's minute and hard cap, a challenge's minute and a waiting hold's two minutes are measured on a clock that a
change of the Mac's date or time does not move and that goes on while the Mac sleeps, so none lasts longer than the
phone was told: one that ran out during a sleep is over at the wake (item 3544). The wall time is only what the phone is
told and signs. The log has one line each time a hold starts to wait, is given, has work quarantined, ends or is refused,
with the reason and never a signature, a challenge's nonce or a key.

**Your own hand ends a hold (item 3774).** While a hold is live, Dot listens to the Mac's input: a key, a button, a
pointer move or a scroll of the Mac's own keyboard, mouse or trackpad ends it at once, and the phone's next call of it is
404. Dot reads of an event only which process posted it (the Mac's own devices are no process), never which key or
where, and keeps nothing. So nothing Dot posts, itself or through a program it runs, ends a hold, and nor does anything
another program posts, a screen-sharing viewer's input among it. Not seen: the media and brightness keys, and keys while a
password field has secure input on (the pointer still is). Watching needs **Input Monitoring** for the app that runs Dot;
without it, or if macOS makes no event tap, a start is 409 and says so, and a watch that
macOS switches off ends the hold.
A sandboxed run cannot reach the daemon's own port (`[server] port`), in free mode too, so a command holding a phone
key cannot call these routes (item 3514).

### GET /api/threads/search

The home's search of the iPhone app (item 1882) looks in what the chats say: `q` (1 to 200 characters) and `limit` (1 to
50, 20 when left out). The answer is a list, best first, of `{"thread_id", "seq", "kind", "ref", "snippet", "run_id"}`
(`run_id` the run whose work the message is of, which the web opens the chat on; `null` for a chat with no run, a
find the web leaves out): `kind`
`m` is a message of the chat's history (`ref` the role that said it, `seq` its place), `r` the answer of a run (`ref`
the run's id, `seq` -1); `snippet` holds the words around the match with the matched words in `[...]`, and a secret
Dot holds is masked in it where the snippet holds it whole (a match inside a value, or a snippet cut through one, can
leave a part unmasked, as the chat's own view shows the words unmasked to the same key). Words are folded as the index folds them (case, accents, the Turkish dotted and dotless i);
words that fold to nothing find nothing, and an empty `q` is a 422. A tool's output is not in the index.

### GET /api/threads/search/files

The Files chip of the search on the phone and the web finds the files of the chats by their names: `q` and `limit` as
above. The answer is a list, newest first, of `{"thread_id", "run_id", "kind", "name", "path", "attachment_id", "at"}`,
each file once per chat: `kind` `attachment` is a file the owner attached to a message (`attachment_id` its upload,
`path` its name), `made` one a run wrote or edited with `write_file` or `edit_file` in a call that did its job (`path`
as the call named it, `~/` for the home folder; a path the call gave relative to its folder stays relative). A helper's
file stands under the chat and the run that started its line, the chat the owner sees (`run_id`, the page the web
opens). Every word of `q`, folded, must be in the file's name (an attachment) or its path (a file made). The search
reads the newest 50,000 calls and the newest 5,000 messages of each kind that carry attachments, no further back, so it
answers in about a tenth of a second whatever the store's size (item 2039); a file older than that is not found.

**Which daemon.** A client keeps its copies with the daemon they came from: `GET /api/status` says `version` and
`store_id`, the id the daemon's database was given the first time it was asked, which a restart and an update keep and
a reset of Dot (a new, empty home) changes. Revisions are the database's, so a reset one starts them again below what a
kept copy holds: a client that hears another `store_id` drops its copies, and what it had not sent yet for the old
chats can reach nothing. DotNext then keeps the unsent messages for the owner, drops its outbox's doings for those
chats (their photos too), keeps a new chat's first message to send to the new daemon, treats what the share sheet kept
the same way, puts the unsent words (and the old chats' drafts) into the new chat's draft, and says once, on the chat
list, "Your Mac's Dot was reset; the old chats are gone from this phone.", with where the words wait and whether photos
were let go. Its outbox sends nothing before it has heard the daemon's status in the session, whatever starts the
sending; a reset while the app runs is found at the next connection, and what was sent to the new daemon meanwhile is
refused there, its words kept the same way.

### What the daemon pushes to the app

Pushes go through APNs to every phone that registered a device (`POST /api/phone/apns`), signed with the key of `[apns]`,
as `POST https://api.push.apple.com/3/device/<device token>` (`api.sandbox.push.apple.com` for a phone that said
`"sandbox"`); nothing is pushed while `[apns]` is empty. Headers: `apns-topic: <bundle id>` and `apns-push-type: alert` for
an alert, `apns-topic: <bundle id>.push-type.liveactivity` and `apns-push-type: liveactivity` for the Live Activity, and
`apns-priority: 10`, or `5` for a step of a run at work.

**What a payload may carry.** Apple reads what APNs carries, so what a push holds in the clear is a title that is one of
Dot's fixed lines, the fixed line "Open Dot to see it.", a route, an id, the id of the phone's pairing (`phone`, the
public part of its key, by which Dot Next knows a push of the Mac it is paired with, item 3657) and a number, and
nothing a person did or was asked: **never a command, an address, page text, a file name, a credential, a question or an
answer in plain text.** The sealed private preview below is read on the phone alone. What a thing asks is read in the
app, over the phone's own key, after Face ID (the `/api/activity` list, the run's page).

**Private task previews (Dot Next).** This is off by default. In **Settings › Notifications**, turn on **Private task
previews** and set iPhone notification previews to **When Unlocked**. A task alert can then show a redacted label from a bot you named and a
fixed line such as “Made an image.”, “The task failed.” or “Waiting for you”. Use names that do not contain sensitive
information. Apart from an approval's step (below), the alert does not use a prompt, question, chat title, file name or
tool output as text. The private part
travels encrypted and is read on the phone, not by Apple. The encrypted alert keeps the app icon badge count in its
visible payload, as a count is nothing private. The key can be read only while the phone is unlocked, so **a
notification that arrives while the phone is locked stays generic**; the same holds for a missing key, an old Mac or an
expired alert.

For an approval of a step of low or medium risk, the private part also holds that step's summary, which the notification
shows in place of the fixed line (item 3726). It can name a command, an address, a file or a button of a page, with its
secrets masked as the approval card's are. The Mac leaves it out when the summary shows only the step's start, was cut short or is longer than
400 characters, and when it cannot read the secrets to mask. **Allow once** is offered only on a notification that shows
it, so with previews off, on a notification that arrived while the phone was locked, or without the summary, you allow the
step in the chat.

Turning previews off or forgetting
the paired Mac tries to remove the phone's preview key, after which **Allow once** on a notification already shown sends
nothing. If removal failed as you turned previews off, the notification setting shows a warning and
stops renewing the key. Retry while the phone is unlocked, or set **Show Previews** to **Never** in iPhone Settings.
Dot rechecks the key just before handing the preview to iOS. A preview racing that last handoff can still appear.
Dot cannot take back one already handed off, including one queued to appear or mirrored by iOS. Forgetting the Mac
keeps your choice, so the next Mac you pair starts with the words off the lock screen (item 3725). If its key could not
be removed then, no warning is shown: Dot tries again each time you come back to the app, and when you pair a Mac.

Dot Next's Live Activity keeps its text (the chat's title, the agent's name and the step) on a phone that has not
turned Private task previews on. A phone that has turned it on is sent the generic rows instead: the title "Dot", no
agent name and a fixed line ("Working", "Waiting for you", "Done", "Failed"), with the timer, because a Live Activity
shows on a locked phone and the preview key cannot be read there. Rich private Live Activity text is not enabled
yet; the widget's protected rendering needs verification on a signed phone.

The phone does not wait for the Mac to keep those words off (item 3725). With the switch on, the card the app starts is
generic, a card it already holds is made generic, and the widget draws every card generic, whatever the Mac pushed: it
reads the app group, and draws generic too until the app has said it may do otherwise. The device registration that
carries the choice is posted until the Mac answers it: again after 1, 2, 4 seconds and so on up to a minute while the
app runs, at once when a changed network is reported or you come back to the app, one request at a time, the last choice
winning. A refusal that the same request would get again waits for a return to the app or to the network. Until the Mac
has answered, the switch says **Still being sent to your Mac.**, and Apple still carries the rows' text to the phone.
Nothing is posted while the switch shows on and the key cannot be had (a locked phone, or a removal that failed), as a
post without the key would tell the Mac that previews are off; unlocking the phone tries again. If the unlocked phone
cannot make its key, the page says so. The Mac tells a card its generic rows as soon as the phone turns previews on. Turning the switch off waits for the Mac's next push to show a card's text again.

The opt-in key is enrolled on the same proved HTTPS link as the app's device registration and kept only in the Mac
daemon's memory. The fact that the phone opted in, which holds no key and no text, is kept in the daemon's database and
survives a restart (item 3024): until the phone enrolls its key again, its Live Activity stays generic and a task alert
goes with its generic text and no sealed preview. A registration without the key (the setting turned off) or the phone's
removal forgets it.

Each device post carries its place among those of its phone in the header `X-Dot-Post-Order`, a number that only grows
(item 3725). The Mac answers 409 to one that comes after a later one and keeps nothing of it, so a post the phone gave up
on, delivered late, does not undo the choice made since. A post without the header, from an older app, is taken as it comes.

An **alert** (`alert_payload`):

```json
{
  "aps": {"alert": {"title": "A task is done", "body": "Open Dot to see it."}, "sound": "default", "badge": 2},
  "route": "#/runs/run_mf3k2w9z_a1b2c3"
}
```

- `aps.badge` (item 1422) is how many things wait on you at that moment, a number and nothing of what they are.
  It is left out when the daemon cannot count: an alert is not held back for its badge.
- `title` is one of: "Dot asks for approval", "Dot has a question", "Dot needs your help" (a hand-off, item 1423), "A task
  is done", "A task failed", "A task is blocked", "Dot is waiting for you" (a run that ended waiting on you, item 2070, or failed having said what it needs), "Dot drafted an email",
  "Dot drafted a message", "A schedule did not run", "A schedule was switched off", "Dot
  restarted after an unexpected stop" and, for what Dot tells you on its own, a fixed title of
  `src/dotagent/notify/phone_titles.py` ("Your morning brief", "A watcher has news for you"), or "Dot has a message for
  you" where it has none (never the words themselves). Schedule notices can also say that a scheduled task stopped or ended. The tap follows `route` to one of
  Dot's pages, always starting `#/`: `#/runs/<run id>`, `#/settings/schedules`,
  `#/settings/keys`, `#/memory`, `#/` or another that `PlaceRequest.place(inRoute:)` knows. DotNext's alerts use `title-loc-key` and `loc-key` so iOS resolves the
  title and body in the app's language.
- `#/runs/<run id>` and `#/runs` in push `route` fields and `/api/activity` row `href`s are a phone wire contract
  independent of the web interface (item 3396): `DotEngine` decodes `#/runs/<run id>` directly (`PhoneRunLink` and
  `runOpened(by:)`) and opens the chat at the top of the run's delegations (`#/runs` without an id opens no run), so
  queued notifications and activity rows keep opening the right chat when the web interface is removed.
- A low- or medium-risk approval carries `"category": "DOT_APPROVAL_REFUSE"` in `aps` and `"approval_id"` beside `route`
  (items 3603 and 3726); Dot Next's copy resolves its title and body by `title-loc-key` and `loc-key` like its other task
  alerts, and it is the one push that approval sends to the phone: the answerable alert replaces the plain task
  alert for the same event, sealed preview and badge included. Dot Next registers two categories at launch:
  `DOT_APPROVAL_REFUSE` with **Refuse this step** (`.authenticationRequired` and `.destructive`) alone, and
  `DOT_APPROVAL_SHOWN` with **Allow once** (`.authenticationRequired`) as well. Its notification service extension
  gives a notification the second only as it writes on it the step's summary from the opened preview, for the same
  `approval_id`; when the extension does not run or cannot open the preview, the notification stays as the Mac sent it.
  An app that registers neither category shows no action. An allow is sent only when the notification has the second
  category and its body is the summary its sealed preview holds; otherwise a local notification says the step was not
  allowed. An action answers through `POST /api/approvals/{id}/decision` with `remember` off, retrying
  only a retryable error after 1, 2 and 4 seconds, and a local notification then says the step was allowed,
  refused, no longer waiting (a first attempt's 409 or any 404, answered already or expired), or that the
  answer could not be sent. A 409 on a retry is read back once through `GET /api/approvals/{id}` inside the
  same 20-second budget (item 3608), as the earlier attempt may have counted before its reply was lost: a
  matching stored decision says allowed or refused, any other or none says no longer waiting, and a read that
  fails says the answer could not be confirmed. A tap still opens the chat, as a question alert does.

The **Live Activity** (`DotFleetAttributes` of `ios/Shared`) is told with `live_update_payload` (`"event": "update"`,
`content-state`, `stale-date`), ended with `live_end_payload` (`"event": "end"`, the last `content-state`,
`dismissal-date`), and started, on a phone that gave its push-to-start token, with the payload under `POST
/api/phone/live-start-token` above (`"event": "start"`, `attributes-type`, `attributes`, `input-push-token`, an `alert` of
the fixed title "Dot is working" and the fixed line). The phone keeps one card, the newest. It asks the Mac about a card
whose runs its list does not show at work and ends it when they are over, offers a new one when iOS ended a card after
eight hours with its runs still at work, and draws a stale one with "Not up to date. Open Dot." and no clock (item
3745). A change goes at most every four seconds, the latest kept, at
priority 5; a start, a wait and an end go at once at priority 10.

**Which pushes a phone is told.** Each event is one of three kinds, switched by `PUT /api/phone/push-settings`: `needs_you`
(`approval_requested`, `question_left`, the end of a run that is blocked or waits on you, a schedule that did not run or was switched off, a restart
after an unexpected stop), `ready` (a draft written for you, what Dot tells you on its own) and `done` (a run's
successful or failed end that does not wait on you, or a schedule's run at its notice level). A kind that is off is not sent to that phone. A phone that is removed is sent nothing.
