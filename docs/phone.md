# Dot on the phone

In the native iPhone app, floating controls such as search and the chat composer use system glass. Turn on
**Accessibility › Display & Text Size › Reduce Transparency** in the iPhone's own Settings to give those controls a solid
background. Questions over the chat use the floating treatment; the same question opened in Watch stays on a solid card.
In the iPhone chat queue, **Add to task** steers the active task; **Run separately** starts a second task.

Without Tailscale, Dot can also be reached from the phone's own Messages, in the conversation you have with yourself:
see [Channels](channels.md). By voice: **Dictate** in the composer writes down what you say (below), and **Read aloud**
in an answer's sheet (hold the answer, item 1064) reads it in the language chosen under **Reading aloud** in Settings ›
Voice (item 574).

A message shows no buttons under it on the phone (item 1064; since 2026-12-24 a video's card is the one exception,
item 4057), only the reactions that stand on it: hold a message (about
half a second) and the chat dims and blurs behind it while the message stands sharp where it was (item 2449): over a
message of Dot's float its six reactions in a round bar, a thumb's size each, with a "…" that lists what each does in
the menu's place; under the message a round menu says when it was sent and how long its work took, then what the message
can do, a row each: copy it, select its text (a hold no longer selects it; the words selected so take the phone's own
Copy menu), quote it, read it aloud, show its steps, edit from here (your own), open its task. The group moves only as
far as the screen needs, and a message taller than the room left shows its start. Every message can be copied there:
what Dot said between steps, and your message while its run works, whose controls are kept back, have Copy the text
(item 1226). A press on the dim closes it. A reaction does on the phone what it does elsewhere: a 👎 on a run at work
reaches it, a ✋ holds it until you write, a 📌 keeps the message as a note (item 586; see
[Reactions](runs.md#reactions-on-dots-messages)). A drag of the chat to the left (item 2450) slides its rows a little to
the left and shows the time each message of yours and of Dot's was written (18:43) in a column at the right; letting go
springs them back. A scroll, a pinch, a drag to the right and a drag that begins in a table or a block of code that
scrolls across stay theirs.

The phone reaches the Dot on your Mac through your own Tailscale network. Setting it up is done on the Mac, in [Dot
Pair](#dot-pair-the-macs-pairing-window-item-3137), which says the one step left (Tailscale, **Set up**, a restart),
shows the pairing QR code and lists the paired phones. **Set up** has `tailscale serve --bg <port>` present Dot over
HTTPS and writes the Mac's name into `[server] reach` (`POST /api/phone/tailnet`, 422 with why when Tailscale is missing
or not signed in, or when the daemon on that port does not prove it holds this Dot's key. The check never sends the key
to the port); the daemon answers to the name from its next start. A pairing code (`POST /api/phone/pairing`) is good for
ten minutes and for one use. Its QR code is of `dotnext://pair?host=https://<Dot's name>&code=<the code>` (`GET
/api/phone/pair-qr`: only the code that is good now, never words of the caller's, and only for the Mac's own key, as a
phone makes no code): the iPhone's camera opens Dot Next with the address and the code filled, and one tap pairs it.
**Keep the Mac awake while it charges**, in the phone's Settings › Devices (`[server] keep_awake`, `POST
/api/phone/awake`), has the daemon hold macOS's `/usr/bin/caffeinate -s`, which keeps the Mac from sleeping on power
while the daemon runs; a closed lid still puts a MacBook to sleep, and when that stops a task the phone is told *Your Mac
is going to sleep* (item 3934).

Dot Next's Settings are to hold every setting of the
Mac's (the owner's decision of 2026-11-29, items 2205 on, which replaced "what you need away from the Mac"; the table of
every setting and where it stands is in [roadmap/2205.md](https://github.com/senoldogann/Dot/blob/main/roadmap/2205.md)); what the daemon refuses to a phone's key
is shown read only, with the place on the Mac where it is set. Developer mode (item 3020, Settings › General) leaves the
technical pages and rows out until it is on. Until the last of them is there the Settings list ends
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

On iPhone and iPad, **Settings › Scheduled tasks** leads to **Unscheduled**, which Settings search finds too; Back from
that result takes you to Scheduled tasks. A bot's own routines still show only its tasks. The row of a schedule whose last attempt failed, could not start or was cut off says so,
and its **History** says above the list why one that could not start did not, or that one was cut off (item 3720).
Opening or pulling down **History** reads the schedule itself with its runs, so what it says is current (item 4202).
The list follows a change made on another device or by Dot at once. A form that was opened before such a change is not
saved over it: it says so, and shows the newer state once opened again (item 3662).

**Connect apps** (items 1861, 1862 and 2998) is the place to find and manage connections. It is available from Settings,
from Access, from home's **First steps** card and from an action card in a chat. It brings the service catalogue and
custom connections together with a **Manage plugins** link and an **iPhone apps** section. Calendar, Contacts and
Location still use iOS permissions, which only Dot Next or iPhone Settings can change. For a service, tap its row for
the connection details or to disconnect where Dot can take the access back. Custom connection addresses or commands
appear only in **Details**. Device pairing is still separate. There a Mac application's step is started from the phone
and answered on the Mac, and a connected app, 1Password's token or an official sign-in is taken back with Disconnect,
after which Connect is there again. A service of the list reached at its address that moves no money (payment and
banking services are added on the Mac, item 2483) is connected on the phone (items 2459 and 4010). One that signs in
with Dot's own client signs in in the system's sign-in sheet, whose code comes back to the Mac's daemon, which keeps the
sign-in, and is authorized again there once its sign-in ran out. One that takes a key (GitHub) or a client of your own
(Gmail, Google Drive, Google Calendar) asks for it in a sheet of one thing per step: the page that makes it (for Google
one page, where the address the sheet shows is pasted), a secure field per value, and Connect. When the Mac holds them
all, as it does Google's client after you gave it once (item 4041), the sheet shows Connect alone and folds the rest
away. When Google says that client lacks the address this phone's sign-in comes back to, its page does not open: the row
says **Needs setup** (item 4147), and the service's page shows the address to copy, opens the clients you made and has
**Try again**. When Dot cannot tell, Google's page opens, and the same stands under **Google shows an error?** while the
sign-in waits (item 4135). The values go to the Mac, which keeps them in Dot's `.env`; the phone keeps none, and you are
told of each app a phone adds. A new key that is refused does not take the place of one the Mac had
([what a phone may add](extending.md#connect-from-the-phone)). A service that runs on the Mac, moves money or signs in
only there gives the steps for Dot Pair under **How to set up on the Mac**, with **Copy steps**. A row's pill says what
its tap comes to (item 4136): **Connect** where the phone finishes it, **Start setup** where the phone starts a step
that the Mac finishes, **How to set up on the Mac** where only the Mac can, else Connecting, Needs setup, Connected
or Authorize. A
service's details name it once. The search lists apps, skills and installed plugins (items 2460 and 2473), a skill by a
readable name ("Weekly summary" for `weekly-summary`, which the search also finds). A service connected there is offered to the
next task without a restart of Dot. A plugin's server that is not approved yet stands above the services under
**Waiting for your approval** (item 3735): its sheet shows what it runs or calls, what it is given and the secrets it
asks for, with **Approve with Face ID** and **Not now**; approving starts it at once
([what the approval covers](extending.md#plugin-server-approval)). Its **Built in** section switches **Web research** (`PUT /api/mcp/servers/{name}/switch`, item 3397), which writes `[builtin_mcp] web_research`: turning it off stops `web-research` at once, removes its page-reading and site-crawling tools from tasks that start after, and skips its search rung in `web_search`. To add an app by address, tap **Add an app by address**, give it a name and its https address, and confirm with Face ID (item 3511): the daemon issues a one-use challenge for that name and address (`POST /api/mcp/servers/challenge`, a paired phone only) and adds the server only with that phone's Face ID signature over it, then tries and signs in to it as for a catalogue service. A server Dot starts as a local command, a key or client typed into this form, and a non-https or local/private address are refused with the reason shown, and stay on the Mac, as does an official sign-in of an account. Its **Maintenance** shows, with developer mode on,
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
**Channels** (item 2208, under Connections) shows the iMessage channel as it stands (on or off, the numbers and addresses
paired, what keeps it from working) with **Check now** (`POST /api/channels/imessage/poll`), switches **Progress
messages** (`POST /api/channels/progress`); switching iMessage and pairing a number are ways into
Dot, which the Mac's own token alone opens (item 670), so the phone shows them read only. **This Mac** (Access ›
Devices) switches **Keep
the Mac awake while it charges** (item 2209, `POST /api/phone/awake`); making a pairing code and removing a phone
stay on the Mac. **Web search** (item 2210) lists the engines web_search asks in their order and the ones that
are off; an engine's menu moves it, turns it on or off and tries one search, and a search API's key is saved or
removed, write-only as AI services' keys are.
**Memory** (item 4132) has its title with **New note**, and the search right below. **Waiting for your yes** is one row,
there only when something waits, with how many. Then **About you**, and then what Dot learned, by heading (facts,
preferences, commitments, resting, item 2996), 30 notes at a time: each note a row of at most two lines with a pin on a
pinned one, and a tap opens it whole with when it last changed, **Edit**, **Pin** and **Forget**. **Trash** and
**Search by meaning** stand last. The waiting page holds the **Proposed notes** that scheduled tasks, watchers' tasks
and helpers held back instead of saving (items 1865 and 3856, `GET /api/memories/waiting`): each note whole, which kind
of task proposed it and when, its goal, a mark when the task had read outside content, and **Save** or **Dismiss**; the
notes about you that a task saved from a page; and the changes a task proposes to a note you wrote, with **Use** or
**Drop**. The About you page holds **What Dot knows about you** (item 2211, `GET` and `PUT /api/memories/owner`): your
own lines, added (**Tell Dot something about you**), changed or deleted here and kept as you write them; then **Notes
about you** (item 2297, as on the Mac) as short rows. A note a task saved from a page stands whole there too and asks
"Saved from a page Dot read — is it right?": **Right** vouches for it in one tap, **Edit** opens its editor and
**Forget** sends it to the trash. Settings › Access's row and its Memory row say how many of these wait ("1 to check").
**Skills** first lists what Dot and its bots learned from their own work, when there is any (item 3858,
`GET /api/skills/learned`): a bot's skill is shared with every bot or kept to its own, a resting one is used again, and
one is deleted after a yes. Below it (item 2212, `PUT /api/skills/elsewhere`; renamed from From other AI apps in
item 3271) it lists each skill
of the Mac's other agents as a row folded shut; tapping it opens its details and the switch that adds or takes it back.
The fold's chevron sits inside the row's trailing gutter, in the glyph ink; it turns down when the fold opens, and
stays still under Reduce Motion (item 3564).
Their connected apps are listed below, and one is added on the Mac alone (Dot runs its command outside the sandbox,
item 678), though one added can be taken back here. **Maintenance › Speed** and **Open source licences** (item 2214) show the Mac's Speed table for the last day or week and the licences of
what Dot uses, read only; Speed's **Day by day** (item 2305) shows each day's numbers of the last 14 days (`GET
/api/diagnostics/daily`): a section a group, a row a number with today's value, its change since yesterday
and a bar a day.
**Health and version** (Developer mode) shows the Mac’s **Health checks**. When Dot runs as a Mac service,
**Restart Dot** confirms and shows its connection status as it starts again. **Restart when idle** asks first, then waits
for current tasks and background work to finish. If one already waits, the app shows that instead of asking again.
A waiting request is not confirmation of a restart. **Mac service** reads the service owner, job, last exit, watchdog
and pending restart on open and pull to refresh. An unknown reading shows the Mac’s reason; older versions without
the route omit this section. Install or fix the service on the Mac with `dotx service install`.
In **Health checks**, confirm **Run full check** to include the Mac’s browser launch. Opening the page reads the last full result and its time; it does not start a full check. If the reply is lost, the phone reads back without starting a second check; the Mac forgets this result when Dot restarts.
With **Developer mode** on, **Settings › Problems** shows Dot’s problem book: open problems first, with
counts, dates and notes. Tap a row for its evidence. **Look now** checks the Mac’s record without repairing anything.
If the check is refused or fails, the page keeps the last book it loaded and explains why. **Access › Plugins** lists the gallery's plugins by popularity, with a search
button and Featured, All and Installed chips (item 3614). Each row has the plugin's logo or initial,
its publisher and its state in words, with Install, or a menu with Revert and Remove, at its end (item 3967),
and opens the plugin's own page: who made it, stars, category, skills, installed and gallery versions, its actions and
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
Its **Vault** (item 2118, Access › Passwords) holds the logins, cards and contact details grouped by kind with their
counts, a search that finds an item by any of its words, **New item** (a login, a card or a contact), and a row that
opens its form to change it or to delete it, after a confirmation (`GET`, `POST`, `PUT` and `DELETE /api/vault/items`).
A secret goes one way: a password, a login's notes, a card's number, expiry, security code and name typed on the phone
go to the Mac's Keychain and are never read back (`POST /api/vault/items/<id>/reveal` answers this Mac alone), so
a saved one's box stands empty and keeps it unless something is written in it; a card's number is checked as it is typed
and grouped in fours (an expiry takes its slash) as each key lands, however fast
they come (item 2279); VoiceOver hears the brand with the box's name ("Card number, Visa"). Importing a CSV export
stays on the Mac, as reading a saved password does: both are in Dot Pair.
A secret card has one switch, **Keep for later**, off (item 4079): on, the answer says `keep`, and the Mac keeps the
value in its Keychain for later chats. A card shows it only when the Mac says how long a value may be
(`keep_max_chars`); it says so when one of its names is kept already, and a longer value turns it off. A value the Mac
did not keep (`not_kept`: `too_short`, `too_long`, `taken`, `keychain` or `vault`) is still the chat's for 24 hours, which the
chat says once with why. The kept keys stand under the
vault's groups, in **Keys**: the label, the name and when a chat was last given it; a tap or a swipe offers **Delete
key**, after a confirmation. They are listed and deleted through `GET /api/vault/keys` and
`DELETE /api/vault/keys/{id}`, which give no value; a Mac before the item has no such route, and the section is left out.
A card for a website's login (item 4378, `args.sign_in`) is drawn as a sign-in card of its own: its title names the
site, the username shows as typed and the password does not, no field has a command's name, the line under them says
that Dot types them into the site itself, and it has no **Send as a message**. **Keep for later** puts it in the vault's
passwords, not in **Keys**.
Its **AI services** (item 2054) starts with **Default model**, the model a task takes when it names none, chosen with
the chats' picker (item 3856, `POST /api/models/main`), then lists each model provider with
the state of its key (connected with its last four characters, none, refused at its last check) and adds, replaces,
checks and removes a key, write-only: the key goes to the Mac and never comes back ([Models](models.md)). Dot Next's composer records your voice (item 1802): the
microphone turns it into a recorder (✕, a live waveform, a clock, ✓) and ✓ puts the words in the box; they are written
down on the iPhone (Apple's Speech, on the device: no audio leaves the phone) or, when you choose it in its Settings ›
Voice, on your Mac (`/api/voice/streams`). For Turkish on the Mac, the phone shows the first words immediately.
When the Mac has its Turkish model, it sends both readings and workspace project names to the spelling model,
even before you send. The sound stays on your devices. The corrected words replace the dictation only while the
box is untouched and the chat still open. Sending never waits (item 4424). A pause while you speak loses nothing: Apple's
recognizer closes what was said before it and starts the next words from empty, and the composer keeps both, in
order (item 2048). Settings › Voice also orders the microphones voice input
takes (a wired or Bluetooth one is named the first time it is used). **Talk to Dot** (item 2739) is in Dot Next
too, as the call button beside ⋯ in the chat's header (**Call <name>**, items 2744 and 3802; a new chat the Mac has not
named yet has none, since Talk needs the chat's ticket). Until the owner picks Gemini Live, the call is the iPhone's own
(item 3952, `Data/PhoneCall.swift`, its rules in `Data/PhoneCallRules.swift`): the phone's recognizer writes the words
down, a pause of 0.7 s after a sentence, or of 1.1 s else, counted from your last sound where the microphone tells it (item
4345), sends them as a message of the chat, and the phone's best voice of the answer's language reads the answer sentence by
sentence while it is written, before it is checked against the goal (item 4337; an end that changed it is read too). What the
run says before its first step is read as well. Nothing goes to a voice service ([Voice](voice.md)). For a Gemini Live call
([Talk to Dot](voice.md#talk-to-dot)) the app asks the Mac whether Talk can start (`GET /api/voice/talk`) and says why
not (that line, and dictation's, stand over the box with an ✕; credit used up at the
voice service is said plainly, item 3809, and so is a limit reached, item 3816), asks for the
chat's ticket (`POST /api/voice/sessions`), and opens `/api/voice/live` with the phone's own key, which the guard takes
there with no `Origin`; the microphone goes to the Mac as 16 kHz samples and the voice comes back as 24 kHz samples
(`DotEngine/Voice/Talk.swift`, `Data/TalkSession.swift`). While it is on, a call screen covers the chat
(`Components/CallScreen.swift`): the mascot (a bot's or a team's faces in their calls) on the background itself, listening,
thinking or talking as the call does and swelling a little with the sound, the voice's state, the call's clock, Mute (the
microphone sends the Mac silence) and End. What is said is not on that screen (item 4345). What you and Dot say is written
into the chat as it happens (item 2886; the daemon's runs of the source `voice`, [Talk to Dot](voice.md#talk-to-dot)):
the chat's stream carries them as it carries a typed chat's, and your line is drawn as your message as the Mac writes it
down (the live `heard` events, `ChatProjection.heard`, in place of the run's goal until the run ends; the work line says
nothing while the line is not settled), so the chat under the call screen is whole when the call ends. A gear at its top right
(`gearshape`) opens *Voice settings* (item 2767, `Components/CallSettingsSheet.swift`): the voice (eight, labelled
female or male), the speaking speed (Slow to Very fast, told to the voice model, no audio sped up) and the background
(Plain, Aurora, Polar night, Midnight sun, Nebula, Sea, Dark), kept on the phone (`Data/TalkSettings.swift`). The
voice and the speed go to the Mac in the socket's address (`?voice=Kore:fast`); a change during the call opens a second
socket in the new voice, with a ticket that joins the call, and the first closes once the new one's session stands; one
the Mac refuses or does not confirm in 90 seconds leaves the call as it was (item 4331). The living backgrounds
are drawn with `MeshGradient` and a `TimelineView` (`Components/CallBackdrop.swift`), pause when the app leaves the
screen and stand still under Reduce Motion; over any but Plain the screen is dark and its words use the call's own light
inks. **Show Dot** (item 2844) is the third button of the call screen, a camera labelled *Show Dot* between Mute and End
(`Components/ShowDotView.swift`, `Components/ShowDotCamera.swift`, `Data/ShowDot.swift`): it asks for the camera on the
first tap only (`NSCameraUsageDescription` says that the photo goes to the Mac and to the AI model of the chat's run), opens a
capture view on the rear camera, and one photo is taken at the shutter. The photo goes at the size of any photo of a
message (about 1,600 px) through the one upload route of attachments, and the app names it on the Talk socket
(`talkShowMessage`, a few dozen bytes), so that the Mac puts it in the chat and tells the voice; the owner's spoken
question about it is then the only owner instruction, and the run that reads it is read-only and tainted ([Talk to
Dot](voice.md#talk-to-dot)). The capture session sets
`automaticallyConfiguresApplicationAudioSession = false` and has no audio input, so the call's `.playAndRecord` /
`.voiceChat` session and its echo cancellation are untouched, and capture stops when the photo is taken, when the app
leaves the screen (the background, the lock, a sheet), when the call ends, and when the camera is interrupted. The
states are a pure machine (`ShowDotMachine`) that `ShowDotTests` holds. The audio session is a voice chat's
(the system's echo cancellation, the speaker unless a headset is in); a call or Siri, the app leaving the screen or a
removed phone ends the session with a line that says so, and a task it started goes on, its answer in the chat. A
microphone that sent the Mac no frame in the first 3 s, or an audio engine that does not run, ends it too, naming the
microphone's format (item 2743). What the app saw of its own audio goes to `POST /api/voice/report` at the start and the
end, with the microphone's rate and channels, the frames sent and its loudest level
(`input_rate`, `input_channels`, `frames_sent`, `mic_level` in `talk_page_report`). `ios/Next/scripts/e2e_daemon.py
--talk` serves Talk with a stand-in for Gemini Live that logs what it heard each second (`talk_stand_in_heard`), for a
check from the simulator with no Google key. Reaching Dot from the phone, by hand:

1. The daemon stays on the loopback address. With Tailscale on the Mac and the phone, `tailscale serve --bg 8765`
   presents it as `https://<mac>.<tailnet>.ts.net`, with a certificate of its own, to your tailnet only.
2. Put that name in `[server] reach = ["<mac>.<tailnet>.ts.net"]` and restart the daemon: a request with that `Host`,
   and a page from `https://` that name, is served like a local one.
3. Pair the phone with Dot Pair's code and let Dot send notifications: they come through Apple's push service (APNs, below).
   The phone also hears that the daemon started again after it did not stop cleanly (it was killed, crashed or ended with
   an error; it leaves `<home>/daemon.running` while it runs), with how many runs that cut off.

4. [Dot Next](https://github.com/senoldogann/Dot/blob/main/ios/README.md) is the native SwiftUI app for iPhone and iPad on iOS 26 or later. Two roots
   and the way to the Mac's screen stand under a floating glass bar at the foot (items 3615 and 4131): **Chats**, **See
   and use the Mac** and **Settings**, as icons
   without words (item 3804; VoiceOver says each name, and a long press shows it large at the accessibility text
   sizes), the chosen root filled on a darker pill, with the round write button beside the bar; there is no Bots root. The
   middle place is no root and is never chosen: it opens the Mac's screen full screen (below), and closing it returns
   to the page and the place in it you came from. Opening it only watches; taking the mouse stays a step of its own. Chats opens
   under the word **Dot** at the left with one round glass search button at the right (items 3616 and
   4405), which opens the search field at the foot and focuses it; no field stands there until then, and its ✕ closes
   it (item 3804). Settings has its large title at the same place, at the left of the navigation bar's
   own row, with no empty row above it (item 3810). **Stop everything** stands under the chats of the **Working** filter,
   and at the foot of Settings at all times; it asks once and engages the Mac's emergency stop (items 3905 and 4131).
   While the stop holds, the top of Chats and the foot of Settings say so and offer **Release the stop**. It is never kept
   for later: with the Mac out of reach it says so. One chat's own Stop is in that chat, and the scheduled tasks are in
   **Settings › Scheduled tasks**. The bar hides
   over a pushed chat and while the keyboard is up. Settings is a root of its own, no sheet and no close button
   (a card in a chat that names a setting still opens its page as a sheet). A notification, a push or a link
   opens its chat over Chats; from Settings on an iPhone, Back returns to Settings.
   On a cold launch, the app opens on the start screen the owner picked
   (item 3619; Chats by default, or Dot's chat pushed over Chats; the Mac's screen never opens by itself), the
   owner's bots (items 1881-1885): Dot as an ordinary plain chat row pinned at the top of **All** for good
   (item 3625; no swipe to hide it, and its menu offers no pin, hide or delete) and one row
   per agent with its face and its latest line (a swipe to the left on a bot's row, or Hide in its menu, hides it, item
   2465: it stands in the one **Hidden (N)** row at the end of the list, which opens them with Unhide and a tap that
   opens the bot; its schedules, watchers and runs go on, as the toast says, with Undo, and while one of its chats waits
   on the owner it stays in sight; the flag is the Mac's, `POST /api/agents/{id}/hide|unhide`; a group chat's row hides
   the same way (a swipe, or Hide in its menu), with the flag on its team, `POST
   /api/teams/{id}/hide|unhide`, item 2882, and stands in the same Hidden list; a
   chat list's rows swipe the same way, to the left for Hide where they offered Delete, which stays in the row's menu
   with its confirmation, the hidden chats behind the list's own **Hidden (N)** row, `PATCH /api/threads/{id}`
   `hidden`, sent through the outbox and shown at once), the write picker's **New bot** row (below) making a new agent that greets in its chat (from its name, what it
   should do and its instructions, which **Write instructions**, or Create with them left empty, has the Mac's main
   model write to be read and edited before a second Create saves the bot, item 2150, or
   from a template, item 2061: `GET /api/agent-templates`, its questions answered and its suggested schedule added
   switched off; Dot's own first, then the catalogue's by category with a search, item 2286,
   `GET /api/agent-templates/catalogue`, a catalogue bot's page saying where it comes from and the actions it starts
   with; at their head **Describe what you need** takes a sentence and shows the two or three bots that fit it, each
   with a line on why, or makes one for just that job after three questions at most (`POST /api/agent-templates/match`,
   item 2688: the questions say never to type a password, a code, a card or account number, and the answers fill the new
   bot's form, which Create alone makes); or from a profile pasted or the address of its file, item 2287,
   `POST /api/agent-templates/import`, which fills
   the form with its actions shown and **Give it every action** to lift them) or a group chat (a team of the owner's bots, or a ready team, item 2061:
   `POST /api/teams`, `/api/agent-teams/{id}/use`; Home puts bots and group chats in one list after Dot, with no separate headings.
   Pinned rows come first, in pin order. Rows that need you, are working or have an unread chat come next, then the
   rest. Within each unpinned tier, the latest activity comes first. Hidden bots and group chats stand behind one **Hidden (N)** row at the very foot of the page, under every filter and also when nothing stands over it (item 4166).
   Each section, the pinned rows and the rest, shows its first three rows (item 3572): rows that run, wait on you or
   hold something unread count first and never fold, and a quiet **Show more (N)** row under them shows the other N;
   when open it reads **Show less**. Each section keeps its own choice on the phone, across launches.
   A bot that exists only as a member of a team (no chat of its own with the owner, however the bot and the team were made; the
   Mac's `team_only`, items 2892 and 3808) has no row of its own on Home: it is reached inside the team, and Settings › Agents
   still lists it. One you pinned, and one with something unread or waiting on you, does show.
   At the end of a root list, and of a page pushed from Settings (item 3893), the last row clears the visible floating
   bar; a hidden bar reserves no gap. The bar and the write button hide over any chat pushed from a root, a chat opened from Settings' own pages (Agents, a group profile, a schedule's history) included, and come back when the last chat goes (item 3669). On pages pushed from Settings and on a bot's profile, the back button keeps its glass without shading the full width of the page (item 3630).
   Connect apps is a row of Settings (Connections), not a button at the foot of Chats (item 3804). Beside the bar the
   round write button, as high as the bar (item 3948), opens **New chat** (items 3951 and 3966): two tiles side by
   side, **New bot** and **New group chat**, each with faces of the bots' own family, then the bots, Dot first, each with
   its face, its name and what it is for. A tap opens an empty new chat with the bot, every time (item 4410): it makes
   nothing until a message is sent there, and the bot's main chat stays its row on Chats. From six bots on,
   a search field finds one by its name or its purpose. A long press on the button
   opens Dot at once, as its row does (item 3573). There is no "+" on
   Chats.
   A row opens the chat it describes (item 2840): the unread chat of the bot, or of the group, else its main chat (the chat
   that moved last on a Mac that names none, and an empty chat after Start fresh). The row's last line, its time and its Done
   mark are that same chat's. A muted row points at no unread chat; VoiceOver says of a row that it is pinned or muted
   (item 4204). In **All** the live chats stand as branches under the row (below), which then says and opens its main chat
   alone; in the search and on the Hidden page, which draw no branches, the row says **Needs you** and opens that chat
   (item 3907). The **Unread** chip opens the one unread list, the chats that need
   you or hold something unread (item 3127). No filter sticks: the home goes back to every chat when nothing is
   unread any more and whenever the app returns to the foreground, while opening a chat and coming back within
   one stay keeps the filter.
   A group keeps its bots' faces and is read again when you return to Home or pull to refresh. A chat a team leads is the team's, not Dot's, item 2277: the team's row says where it stands as a
   bot's does (Needs you, Working…, else the last line of its latest chat, else who is in it), with the time, always shown, and the unread dot, and opens its main chat (item 2650) under the team's own header, the pill its bots' faces and its
   name; Dot's row and Dot's chats no longer carry it. The pill's menu (item 4374, below) opens the group chat's profile, the one a bot has (below; its chats open
   in place); **Chats** in its ⋯ menu lists the team's chats (item 2722, below). A chat opened from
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
   own header and menu, whose first line is **Chats** (items 2722 and 4163): it is there when the bot has another chat,
   shows the number of its other chats that work, wait on the owner or are unread, and opens a bottom sheet with the one chats list of the bot (item 2983; "All chats" is gone, and the profile's Chats row opens the
   same page): the chat list of the app (`ChatListView`: the Pinned and Needs you heads, the other chats flowing with no head, Dot's own work and Hidden, a search, a
   swipe and a menu per chat; each section shows its first three rows with **Show more (N)** and **Show less**, remembered
   per section, and its chats at work, waiting or unread count first and never fold, item 3572) with every chat of the bot, the open one included; **Select**, on the bar's trailing edge so the
   sheet's ✕ stands alone on the leading one (item 3518), turns the rows into checks, with **Select all** beside the ✓, **Pin** and **Delete…** (one confirmation for all the chats ticked, one `DELETE /api/threads`
   for them, which the Mac refuses whole while one of them has a run under way), and **Show more chats** at its end reads the
   next hundred older ones from the Mac (`GET /api/threads/view?limit=`, up to its 500); it stands during a search too, as
   at the end of **Hidden**, whose rows fold to three with **Show more (N)** and **Show less** like a section's, remembered
   on the phone. A search's **Hidden (N)** row counts the hidden chats it matches and opens those alone, with **Unhide**;
   a full window at the Mac's 500 ends with **Showing your latest 500 chats.** instead (item 3583). A tap shows that chat in place, as a chip did.
   The same line stands in the menu of a task pushed over a bot's or a group chat and of a helper's sheet over it (item 3596),
   counting the owner's other chats exactly as the owner's screen counts them, and a tap there opens the same list;
   choosing the open chat returns to it without reopening it. From a helper over a pushed task, choosing any chat
   in that list or following its origin link closes both the helper and the task; Back alone still retraces the way
   in (item 4089). A task's sheet has no such line (item 4046).
   A group chat has the same line, listing the team's chats (item 2758): its team's bots working for a run
   are its helpers. Any chat's helpers at work stand under it (item 4407), and the Helpers line of the ⋯ menu, which says
   how many work now, opens the list of them all: each with its face and how it
   stands, and a row opens the helper's chat in the sheet; no strip of chips stands under the header (item 3954).
   The chats with something unread or waiting on you are reached from the home
   narrowed to them, a chat's row each with its face, title, last line and time (items 2731, 2756 and 3127: the one
   **Unread** list, the **All** word bringing every bot back; a home row whose newest chat ended done and is unread says **Done** in the
   accent, with a larger dot for any other unread). A chat whose task (a lane) ended unseen counts as unread (item
   2756), and a tap on its row opens the chat, never the task, where the task stands among the messages and is marked
   seen (item 4046). On a Mac from before item 4043 **This chat's tasks** in the ⋯ menu counts that task, the ⋯ wears its
   dot and the sheet marks it, until the task is opened; each row of that sheet, and each helper of the Helpers sheet, wears the face of the bot
   at work on it and says its name (a plain helper is headed by its job), never its provider or model, and a work order's hand-back
   is one line with the bot's face whose words open as Markdown (item 2760), its profile (avatar, name and Edit for its name, role, instructions and avatar (item 3515), Library, Computer with what it does on the Mac,
   a ⋯ menu with Pause bot and Resume bot for an agent (`POST /api/agents/{id}/pause|resume`, item 465), then
   Routines, Manager review, Activity, an agent's approvals, reasoning effort, actions and instructions, and a Notifications switch that is the phone's own count of its unread chats and what waits
   on the owner on the home: the Mac has no push setting per bot; the bot and group profiles share a layout,
   `ProfileLayout` in `ios/Next/App/Profile.swift`, item 2289: the header (the face, a group's overlapping faces, the
   name, a bot's role or a group's purpose (three lines at most for a bot, whole at the accessibility text sizes) or
   "Group chat · N bots", and Edit), Chats (Start fresh and Chats,
   at the top, items 2730 and 2983: every chat is behind its Chats row, the same list as **Chats** in the chat's ⋯ menu;
   no recent chats are listed on a profile, item 3505), the notices,
   Library and Computer, Configure and Notifications, in that order, with the
   same rows; what is one's alone stands among them (Chat with a bot, an agent's settings and Dot's Mac below Configure); Library lists every chat's media, shown pages and files (item 4118), and Changes and files still opens the run inspector; a group's Library is the same global list,
   its Computer follows its chats' runs (Dot's, leading the team, on the Mac), its Set up the group holds Bots (each opening its own profile),
   Routines (the schedules whose chat is one of the team's, by their `thread_id`; one is made by asking in a chat of
   it) and Activity (the runs of its chats and what its bots did for them,
   by the rows' `thread_id` and `root_thread_id`), its Notifications switch counts by the team's id, its notice says
   when no bot is left, and its Edit renames it, says again what it is for and names its bots in their order, dragged,
   taken out or put in (`PUT /api/teams/{id}`); Pause and the manager review (of all the bots, made
   from one of them) are a bot's alone; no profile has a model row or a Work section, items 2734 and 3505: a bot's runs take the
   chat's model, else Dot's main one, and the work orders waiting on you are in Settings › Agents), and Settings as its
   own root under the floating bar (item 3615); a bot's unread mark counts the
   chats held with it, not Dot's own work (its schedules', its initiative's, what it sends the agents; the pre-push
   hook's code reviews, the helpers' chats and the work sent to a bot are in no list, items 2464 and 2718, but a helper's or a bot's work while it waits on the owner; a code review asks nobody, item 2761), which marks it only while it waits on the owner, and a tap on a bot opens its main chat
   (item 2609: `home` of `GET /api/agents`, the chat the Mac keeps as the bot's one chat, item 2608; before the agents
   are read, its latest such chat, item 1912), and holds it: a newer chat of the bot shows only in the list, Dot's own
   work in a section of its own at the end, item 1923. The chat of a bot on a Mac that keeps main chats offers no New chat: **Start
   fresh** in its chat's ⋯ menu and in its profile's Chats (`POST /api/agents/{id}/fresh`) leaves its main chat for an
   empty chat in place, whose first message starts the bot's new main chat; the old chat stays in its chats, the search
   and its link, and nothing is deleted. A Mac from before item 2608, which names no main chat, opens its latest chat as
   before and offers **New chat** in its ⋯ menu instead (issue 1861: that Mac has no Start fresh route), which pushes the
   new chat screen as before. A bot with no main chat on a Mac that keeps them (none yet, or after Start fresh) opens on
   that empty chat.
   One rule decides what needs you and what counts as unread (item 2843, `Sync/Bots.swift`,
   `tests/fixtures/needs_owner.json`): a chat needs you when an ask waits in it (a helper's or a task's among them) or its
   run is blocked on one, and it is always counted and listed, in a hidden chat, a muted bot's or a bot's own work; the
   chats you hid and the chats of a muted bot or group add no unread count. The Chats sheet of a bot or a group and its
   **Chats** line count by the same rule (item 3125, `tests/fixtures/bot_chat_rows.json`). A bot's or a group's row in
   the home's search and in Hidden opens the chat it describes, as its home row does (item 3080).
   A bot's chats list has no pencil. The app keeps a new chat's
   half-written words per bot (item 1914), and its choices (item 3582): the mode, model,
   choice for one message and plan first ride with that bot's or team's draft and are put away once a message goes,
   while the reasoning level per model, fast mode, approvals and goal mode stand on the phone until changed, so a
   new chat opens on what was last kept. They are the phone's alone, never sent to the Mac as settings, and unpairing
   clears them with the drafts. Each row says where it stands, strongest first: Needs you in the accent while
   an approval, a question or a secret waits, Working… shimmering while a run works, its time always shown (item 3519),
   Waiting for N helpers while the run waits on them, Waiting · what works in the background (a helper let go, a
   background command, its loop), else its last line. A chat with
   something unread, a task's among it, has a heavier title and the unread dot under its time, and stands before the read
   ones at rest: what the mark on the way to the list counted is met first (item 4323). Dot's own work is not counted
   and not marked; a group's chats are all its conversations, a schedule's among them, so they are marked and stand
   together, none under **Dot's own work**. A bot's face lives while a chat
   of it works, in its row, its profile, its chat's header and the live line, and every chat row wears its
   face, Dot's, its bot's or a team's avatar, living while that chat works (items 2129, 3519 and 4323; Dot's portrait
   holds still, item 4108) (a short bob, a glance to one side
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
   item 1966. Settings › General's **Start screen** picks where Dot Next opens on a cold start: **Chats** (default) or **Dot's chat** (Dot's main chat, or the chats list while Dot has none); a stored Tasks or Today choice, from before item 4131, opens Chats; the choice stays on the phone (`PrefKey.startScreen`), never sent to the Mac, and a pending link or notification, or a last chat left open, still opens first (item 3619).
   The last chat can still open when the bots list is empty or the Mac cannot be reached. Where the phone holds the chats
   list, the first thing the app draws is that chat, from the phone's own copy; the home is made under it for the way back
   (item 4483). With the list it keeps the names and faces of the bots and groups, so that the chat's head and the home's
   rows stand in that picture too; a bot's instructions and actions stay on the Mac (item 4485). If you have already
   switched tabs, opened a sheet or group profile, or started a search, a late answer will not take you back.
   If the bots and groups cannot be checked, the phone opens the saved thread without changing its owner (item 3670).
   The owner card in Settings opens Profile, where you can edit your name and Dot's name and see the paired Mac. A save
   sends only the name you changed, so a name changed on another device meanwhile stays (item 4200).

On the iPhone's Chats root the filters are glass capsule chips under the head, **All**, **Needs you**, **Working** and
**Unread** (items 3616 and 4065, replacing item 3519's underlined words): the chosen chip is filled, each narrower chip's
count stands inside it when there is one (**All** lists bots and groups, so it carries none), and nowhere else on
the page (item 3907: no pill floats over the list with the unread count), each chip is a 44 pt target, and the chips
stand on one line that scrolls sideways when they do not all fit, never wrapping one chip onto a row of its own.
While the search is open its own chips stand there instead, over every chat, and the filter is back once it closes (item
4405).
**All** keeps the usual pinned chats, bots and groups. A filtered row names and opens the exact chat, and stands
as the home's own rows stand (item 3272): its owner's face — Dot's, the bot's in its colour, or the group chat's
bots — at the same size, spacing and pitch as in **All**, never the neutral person glyph.
A filter with no chats shows one empty state in the list's place, centred under the chips: an icon from the app's
own set in the quiet ink, a short title and one calm sentence; it follows the chosen text size, and VoiceOver reads
it as one element (item 3562).

Under the row of a bot, of Dot or of a group, **All** draws its live chats as branches (item 4373): those that wait on
you first, then those at work, those that wait for something in the background and those that ended unseen, three at
most but for those that wait on you, which all stand, each with its owner's small face, its title and its state, a tap
away. The row above them opens the main chat. When that is the only live chat the row shows its state, unless it
waits on you, or works beside other chats: it is then a branch too, so that you see which one works (item 4414). A chat
that waits on you always has a branch, which VoiceOver reads with what it wants. At the accessibility text sizes a
branch shows its whole title (item 4453).

Hold a branch to get the same menu as in **Chats** (item 4390). **Select** opens that bot's or group's list with
the chat checked. **N more chats** unfolds the other conversations under the same row, even when none is live.
**Show less** folds them again. A muted bot's unread chats stay folded unless they wait on you. **Show more chats**
at the foot of **All** reads older chats from the Mac. `homeBranches` (`Sync/HomeBranches.swift`) sets the order
and `ChatBranches` draws it.

The name in the middle of a bot's or a group's chat header opens a menu under it (item 4374): the live chats, then the
latest, six at most and the open one checked, then **New chat**, **All chats** and **View profile** (a group's **Bots and
chats**). A chat opens in place, with no way back to the home between. With no other chat to go to, the name opens the
profile at once. The back button, the call and ⋯ stay as they were.

In **Needs you** and **Unread**, each waiting chat is an ordinary chat row — its owner's face and its title, its second line in
the warning tone naming what it wants (**Approval needed**, or **Question** and the question's short topic from the Mac,
such as **Question · Pick a day**, item 3895; VoiceOver reads the same after the title), and a small accent dot under
its time — and a tap opens that chat on its ask. With no preview (an older Mac) the second line shows only the kind
and ask count. The rows come one per waiting chat, the one that moved last
first; **Needs you** keeps its count, and the **Unread** filter puts them before ordinary unread chats. `homeRowsWaitingFirst` orders the rows with the waiting
ones first (`ios/Next/App/Home.swift`, unit-tested); `waitingCount` (`Sync/Bots.swift`) counts the **Needs you** word,
the Chats badge and Needs-you section (`ListProjection.needsYou`) by one `needsOwner` rule; the **Unread**
chip counts `unreadCount`. The rows read `ask` from the list response already read: no new route or launch request.
At accessibility text sizes, Home's names, what a chat waits for, and its state or preview wrap in full, with the time
on its own line; a draft of yours shows its first two lines. At other sizes each keeps its one line.

Below Dot's row and its branches, **All** shows the **First steps** card while Dot is fresh (item 3595):
titles only, a check on a done step, the count done, and **Hide** to put it away for good on this phone. A step
opens its page (Profile, Access › Passwords, Channels, Devices, Connect apps; the last opens Dot's chat). Home reads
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
   controls as it streams from the Mac in ranges (item 2671), a text by its format (Markdown as a document with
   headings in a page's sizes and its tables as grids, a text its editor wrapped at a width wrapped anew, lines that
   each name a field, such as `Post: …`, apart with the name bold, and its source in the ⋯ menu, item 4143; JSON laid
   out; code coloured, numbered and never wrapped; plain text that wraps), a CSV or TSV file as a grid whose header stays in sight, or a file's facts (for a kind
   neither shows, "Files of this kind are not shown here." in the phone's language), each drawn as it
   scrolls into sight so a file of 200 KB or 5,000 rows opens at once. The file's name stands at the top with Share and
   the ⋯ menu of every other action, so nothing floats over what is read (items 2098 and 4143); every file a chat names opens in that sheet (item 2781), a bare name first matched against where that chat's own runs wrote or read it and then looked for in the folders its commands ran in or named, so a file made outside the workspace opens too, under the same place rules (items 3307 and 4037); a name is drawn as a file to tap only once the Mac said it can show it, asked for the answers and messages drawn and again once a run ends, and stands as the words or the code it was written as until then and when it cannot (item 4037; a Mac from before it draws every name as before): a path in any form in an answer or in the owner's own message (backticks, lists, a link's label, a bare or bold name, a name with spaces, a `#` tag; found by the web's rules, `fileParts` in DotEngine's `AnswerReferences.swift`, both held to `tests/fixtures/file_recognition.json`, item 2847), the document, voice note or clip the owner attached, and a file a work-log step wrote, each from a tap, and a changed sound or video plays in the sheet where a diff stays in the change sheet; the ⋯ menu stands under the file's whole path and copies the full path, the path inside the chat's own folder (only for a file in it; a Mac from before item 4056 tells none) or the contents, wraps a source's lines, saves the file to Files (a sound or a video is written to disk as it arrives, one copy at a time, at most 200 MB whatever the Mac says its size is; item 2849). A video's bottom bar offers Save video to Photos and Share, a sound offers Share; each copies the file with a progress sign and Cancel while the copy runs. The copy is removed when cancelled, after Photos finishes or when the share or Files sheet closes, never the original on the Mac. When Photos cannot take the format the same copy can go to Files instead; when Dot may not add to Photos the notice opens iOS Settings. A failed video or sound in the preview or the chat's full-screen player says it could not load and offers Try again; ordinary buffering is not a failure (item 4055). The facts the Mac answers for a file carry its path, its path inside the chat's own folder when it is there (else none, never one that climbs out), and its size, read only once the file is found where the panel shows files, so a refusal tells none of them; a copy Dot keeps of an attachment keeps its path and tells no path inside a folder (item 4056). The ⋯ menu also shows a file in the Finder on the Mac and opens it there; a link is its site's own icon before the words it was written with, a bare address
   shortened to its site or, for a GitHub pull request, `#1012` after the GitHub mark, or, for an account's page on X,
   GitHub, LinkedIn or Instagram, the handle after the service's mark, and opens in Safari's in-app
   view, the icons asked of a site only once the answer is whole; a task a message names by its run's id (`run_…`, in the words or alone in a code span) is drawn as the small face of the bot whose chat it is and then the chat's title, underlined, and a tap opens that task's chat; the id stands as written until the Mac says the name and where it cannot (the task deleted, no connection, a Mac from before item 4372), and Copy and Share keep the id (item 4372); nothing is listed under the answer, items 1935 and 1961, but the videos and pictures it names (item 4057,
   2026-12-24): under the bubble of an answer that is written out, at most three cards stand for the mp4, mov and m4v
   videos and the png, jpg, jpeg, gif and webp pictures the Mac can show (mkv and webm stay names, as iOS does not
   play them, and heic, of which the Mac gives no picture; a picture the strip of made pictures shows gets none), each the video's first frame or the picture inside
   a frame of one height, so nothing moves when it comes. A video's card has its length in a corner, plays full screen
   on a tap and has Save video, Share and ⋯ (the preview sheet's menu) under it; while a copy is made Save video shows
   it and a tap cancels, and the copy goes on when the card scrolls out of sight. A picture's card opens the picture
   viewer. A file the answer names in several ways (its whole path, its path from the home folder, its name) has one card,
   and one of the same name in another folder has its own (item 4157). A file that cannot be read says why on the card, with Try again; a
   table's long cells wrap inside their rows and its columns fit the screen. Changing the chat's text size or typeface
   makes the table fit its columns again (item 3453). The chat shows what Dot needs from you
   above the composer. What the chat says about itself has two shapes (items 3783, 3806 and 3807), both from the left edge
   of the messages' words (item 4269), with no icon, no fill and no warning colour, in quiet inks that stand back behind the messages (item 3854): a **notice** is a title
   with the lines that say why and small text buttons under them, for a run that failed, was stopped, was cut off, met a
   limit, ended partly done or not verified, or that waits on you (what it needs alone, item 4269), for a
   refused card and for hosts a run added to a program's scope; an **event** is one quiet line, for a changed model (by its name in the model list), a bot that was
   stopped or a permission given. A scheduled command that worked shows what it printed; one that failed says
   "The command ended with exit code 1." with its output behind **Details**, never the raw `[exit 1 in 5.3s]`. The small marks that say
   something waits for you (a memory note from outside content) wear a trace of the theme's warning tone, never a fixed amber (item 2890); the
   Experimental badge is grey, as it asks nothing of you. It supports queued messages, drafts, attachments and dictation. Held, a message stands sharp over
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
   If its source dimensions exceed the preview's pixel limit, the viewer suggests opening the file on the Mac.
   Unreadable image data instead shows a read error.
   A byte-verified picture can still be shared or saved when it is too large to draw. A PDF's pages show as they
   arrive; Share and Save to Files appear once the last one has. The copy uses every page at the resolution sent by the
   Mac; the phone never offers a lower-resolution or partial PDF as the file.
   Site icons are read up to 512 KiB and drawn at up to 96 pixels (item 3664).

   With a hardware keyboard, Settings › General › Messages chooses what sends: **Return** sends and Shift+Return adds a
   line, or **⌘Return** sends and Return adds a line (the default). An open command list takes a plain Return first;
   Shift+Return always adds a line, and ⌘Return keeps sending in both choices. On a touch screen Return always adds a
   line and the round send button sends (item 3542).

   A hardware keyboard also has four shortcuts (item 3556): **⌘K** goes Home and puts the cursor in its
   search (on an iPad the sidebar stays beside the chat), **⇧⌘O** opens Dot's empty new chat from anywhere (a sheet
   closes first), its composer focused, and creates nothing until a message is sent there — **⌥⌘A** opens Settings ›
   Appearance, and **⇧⌥⌘A** moves to the next colour scheme (System, Light, Dark) and says which. **/** searches too, but only on Home while its search field is not
   focused, so it never takes the composer's slash. Holding ⌘ on an iPad lists the four with their names. Touch is
   unchanged.

   **On a bad link**, the app opens from its local cache and catches up with the daemon when it can reach it again.
   The chat (over its composer) and the chat list say *Mac asleep or unreachable since HH:MM* after five seconds without contact,
   using the time of the last successful contact. Home says it once under its head in every
   filter state (item 3593): the same unreachable words, then what still works and one next step — *Saved chats
   open, and what you write waits here. Check that your Mac is awake and Dot is running.* It waits the same five
   seconds and goes at once when the link is back. While the app is on the screen it waits at most 2 seconds between
   tries for the first two minutes of an outage, so a Mac that restarted or woke is back within seconds; after that
   the wait is about 15 seconds at most, as beside a Mac that is off (item 4258). While the link is offline or
   reconnecting and a read failed because the Mac could not be reached (or something else answered at its address),
   the line takes Home's failure banner's place at once, keeping one small **Try again**; Diagnose stays in
   Settings › Devices. Any other failure (a refused key, a server error) keeps the banner and the line stands back, so
   the two never pile up. Messages and supported queue changes go into a durable outbox and
   send in order when the link returns. A message keeps the same idempotency key across retries. If the Mac says it is
   already sending a message, the phone checks for a receipt instead of posting it again. When a message got no answer,
   one that could not be read or an error, its receipt is asked before it is called not sent; with none to be had, the
   phone says that it could not confirm it. A message sent again that the Mac has taken is answered as taken, though its
   files are gone since (item 3708). Stops and answers to cards
   do not wait behind any of this (item 3889): they are sent beside the messages, at once, also while a file is still
   going up, and nothing made after one of them reaches the Mac before it. An answer with files (item 4423) goes in turn
   instead, as a message does, so a Stop or another answer can reach the Mac before it. A message of the same chat that
   has not left the phone when **Stop** is pressed is not sent after it: it stays under its words as not sent, with
   **Try again**. The **Stop** names the messages that had left before it and have no answer yet, so that one which
   reaches the Mac after it is held in the chat's queue and starts nothing (item 3918). A press on **Send now**, **Send into the task** or **Resume queue** that still waited on the phone is
   dropped by the **Stop**, and the chat says so. Other messages stay in order. What the Mac refuses
   of a stop, a reaction or a queue change is said once in the chat, and a message it did not remove shows again in the
   queue (item 3639). If there is still no receipt after two minutes, the phone
   makes a final check when connected and offers **Try again** if it cannot confirm delivery. See
   [the engine](https://github.com/senoldogann/Dot/blob/main/ios/Next/README.md#the-engine-iosdotengine) for the cache and outbox, and
   [push and Live Activities](#dotnext-push-and-live-activities) for notifications.

   **Library** (items 4118 and 4149): a profile's **Library** holds the files of every
   chat and task, newest first under the day each was made: **All**, **Media**, **Links** (pages shown in a chat) and
   **Files**, with a search by name (case, accents and the Turkish dotted and dotless i do not matter, item 4215) and **Load more**. The button at the top sorts them oldest first or by name. A tap on
   a picture opens the pictures full screen, to swipe through; a page opens as a page; any other file opens as in
   Gallery. A row names its chat and size, and its menu is Gallery's: **Show in chat** closes the Library and opens that
   chat at the message. A file that is gone is not listed; when none of the whole Library's files can be opened, it says so instead of showing empty (item 4215). A helper's or a sent bot's own chat is not listed: its
   pictures show under the chat that asked, its other files do not.

   **Gallery** (items 2960 and 3781): open the chat's **⋯** menu and choose **Gallery**, or choose **Gallery** on
   the agent's profile beside **Library**, to see its **Photos** and **Files**. A file opens in the sheet a file named in
   an answer opens in; a PDF, an office file or a web page opens in Quick Look (item 4143), and an office file named
   in an answer opens there too, with Share and Save to Files (item 4246). A Word document and a PowerPoint file show the
   pages the Mac prints of them when LibreOffice is installed there (item 4271): iOS alone loses their borders, column
   widths, colours and fonts. Share and Save to Files still give the file itself.
   Tap a photo and swipe to see another; a filmstrip under the picture follows the swipe and a tap on a thumb
   selects that picture. Copy, save and share apply to the picture on screen. An item's menu can **Show in chat**, **Save** it to **Saved**, or keep a
   copy on your iPhone: **Save to Photos** for pictures and **Share** for other files. You can also hold a photo or
   file in the chat to save it without opening Gallery. Gallery shows the list it last read at once and reads the
   newest items again every time it opens; pull down to refresh it while it is open. When none of the chat's files can
   be opened any more, it says so instead of showing an empty gallery (item 4215).
   In a task shown inside its parent chat, **Save** takes the picture or attachment from that task. A file named
   in its words opens from the task too, even if the parent chat names a different file with the same name (item 4191).
   **Show in chat** reads earlier pages up to the file's message; when a page cannot be read it says so, and the same
   tap works once the Mac is reachable.
   Settings › **Web search** orders the engines Dot asks, and holds the switch of Exa's free search, which a card under
   the first search of a chat turns on too (item 4349).
   Settings › **Saved** opens the collection. A page Dot shows in a chat carries a bookmark at the
   top once it is open: a tap saves it to **Saved** and fills the bookmark, and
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
   (`AppTheme.hasChatLook`).

   **Bubbles as a messenger's** (item 3801, the owner's ask of 2026-12-21): the bubbles of one side that follow each
   other stand close together, and the last of them has a small tail at the bottom corner of its side (`BubbleShape`,
   `bubblePlaces`); a step or a card between two bubbles ends the run. No bubble shows when it was written (item 4454):
   the drag to the left does, and with VoiceOver on the time is read with the message. Your own message has ticks at the
   bottom right inside its bubble, on the last line when they fit there
   (`messageTicks`): a clock while it is on the phone, one tick once the Mac has it, two once the task at work was
   handed it, and two blue ones once the task has read it. A message that arrives after the chat has opened rises
   into the stream; Reduce Motion shows it at once (item 4127). A reply comes in once: it takes the place of the words it
   was written in, and the end of its task does not bring its last words in again (item 4457). Opening a chat and Load
   earlier do not animate the rows already held.

   **Icons** (items 4361 and 4364): every icon is drawn with one bold round pen and stands a little larger than the words
   beside it.
   They are Lucide's shapes (ISC licence, named in Open source licences), drawn by `ios/DotLook/scripts/icons.py` into
   `Icons.xcassets` as symbols that take the font and colour of where they stand, in a menu too; `DotIcon` names them.
   The app calls an icon by the name of the system symbol it stands for, and `AppSymbol.table` says which drawing that
   is. A filled one is a thing that is on: a saved page, a pinned chat, a favourite. Gallery › Symbols shows the whole
   set.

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
   in `ios/Next/scripts/themes/` (item 3404), every one held to the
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

While a run writes, the conversation follows its new words only while the reader is at its end (item 2110, DotNext's
`followsAfterScroll`): their own move up stops it at once, and only the end itself or the way down starts it again. A
step, a thought or a fold they open stays where it is (item 4375): the chat follows nothing until they scroll to the end,
take the way down or close it, a step they opened keeps its own row as others end beside it, and the steps of a run that
ends meanwhile fold only then. A
chat opens at its newest message, whatever message it was left on (item 2748), also when its messages reach the screen
after it was first drawn, a slow phone or a chat not yet on the phone (item 2618). Its last 20 messages and steps are
laid out whatever height the rows above them are estimated at, so a scroll to its end lands on drawn rows, and a tap on
a notification or a link opens the chat anew, also the one already open and read further up, with the words half typed
kept (item 4038). A row measured after the opening (a picture, a card, a work log group) brings a chat that follows back
to its end, once the height has stopped moving for 120 ms, at most 24 times for a chat (`EndHold`, item 2770), never
while a finger is on it. While the chat follows its end, the end also stays put as the height of the rows above changes
(item 4129): that height is an estimate, which moved by some 20,000 pt seconds after a long chat opened. Under your finger,
and as you read further up, what you read stays where it is through that, as older messages join above it (items 4468
and 4469) and as you turn the phone on its side and back (item 4476). A long chat
draws its newest messages and steps first; scrolling up to Load earlier activity draws the older ones the phone holds,
then reads older turns from the Mac, and Find in chat looks through all of them.
The phone holds the steps of a chat's newest 20 tasks and of the 40 before them that it has shown (item 4261): an
older one leaves it as newer ones come, and Load earlier activity reads it from the Mac again, as your message and its
answer, without its steps.
Typing in a chat redraws the composer alone, never the conversation (item 2633). The first chat opened after the app
starts opens as fast as the ones after it: half a second after launch the app makes the chat screen once, unseen (item
2637), unless a chat has opened by then (item 4335).

A side question (`/btw` or `/side`) that cannot be asked says why and stands in the box again (item 4176), also when you left the chat or began editing a queued message meanwhile.
An answered one opens a sheet (item 4068): the question, the answer as the chat draws an
answer, Copy and Close, half height first and the whole screen on a drag. Until your next message, or until you leave
the chat, a line over the composer (**Side answer** and its first words) opens the latest one again. The Mac keeps each
question and answer in the run's events.

Nothing stands over the composer at rest (item 4163). Over it come only a **Side answer** line, dictation's or Talk's
notice, a link to the Mac lost for longer than a moment, whose words open the run inspector, and the round way down
while you read further up. What went on around the chat stands in the first lines of its ⋯ menu, each only while it
leads somewhere: **Chats** for a bot with another chat (the number of its other chats that work, wait for you or are
unread), **Watch live** while the run drives a screen, **Queued** with the number of waiting messages, and **This
chat's tasks** (item 2013, only on a Mac from before item 4043). The ⋯ wears a small dot while another chat, or on a
Mac from before item 4043 another task of this one, waits for you or ended unseen, not while one only works. The note
under a queued message opens the queue too. That the run waits for you is said by its card, the header and the chat's
live line. The run's Stop is the composer's send while its box is empty (item 2982). What Dot asks, and the Continue
of a task that was cut off, are cards of their own directly over the box.

A task stands in the chat it was asked in (items 4045, 4046 and 4389). Your message keeps its place, with its files.
While the task works, its bot's face and current activity stand on the left below your message. The line says
**Working** until the task's stream has more to tell. Tap to read the full line, see the task's title if different
from your message, stop just that task or open **Details**. Tap again to fold the line. You can type throughout.
A task that waits or has ended says **Waits for you**, **Done**, **Stopped** or **Failed** under your message,
after its title where the message does not say the same. Its answer comes as an ordinary bubble at the time it came.
Words sent on to a task, or waiting for it, are your bubbles too; those whose queue is held say so, and the queue sheet lists them
after the chat's own, where **Resume queue** lets both go on and **Add to task** puts one into its task at work. There a
task's title wraps whole at the accessibility text sizes, and VoiceOver says it in the row's name and in its buttons'
(item 4204). A task's rows in the chat take no reaction, Edit from here, New chat from here or Retry. **Details**, or a tap
on the line of a waiting or ended task, opens its sheet: what it did and what it asks, its cards answered there, and no
message box, since answers go into the chat, which sends them to the waiting task. **Stop the task** stands where the box would (the dock's
**Stop** while a question is open) and stops that task alone; ✕ closes the sheet. A quote taken there, and the words a
page's or a post's card hands back, close the sheet and stand in the chat's box. While only a task works, the chat's own
Stop is there, the composer's over an empty box and the ⋯ menu's, and stops everything. No toast says where a message
went; only a stop is said (**Stopped every task**, **Stopped** and the task's title). A notification, a link or a row of
Activity of a task's run opens the chat at the task's line. A task with a card that waits, its own or a
helper's, says **Waits for you** and opens its sheet at arrival, where the card is; the chat's head says the wait too
(item 4213). A question in a task's final answer stays in the chat. The sheet also opens when the chat holds no line of
that run. A chat that follows its end also goes to its end as its run at work writes above a
task's rows. A Mac from before item 4043 tells no rows of tasks: the chat has them behind **This chat's tasks** in
its ⋯ menu. A row of `tasks` says such a wait as `waiting_for_owner` and keeps `state: "working"`, by which an older
phone says that Send now stops the task.

Your message is drawn once when its work goes on (item 4044). A run that goes on from an earlier one with its goal, after
**Continue**, a secret you save on a card its run left, or a kept step you answer without words, draws no message of yours;
its steps and answer follow what stands before. The run's record says so (`goes_on`). From a Mac that does not say, only a
continued run (source `resume`) draws none. Such a run has no message to edit or retry.

The plan and the helpers are lines of the chat's ⋯ menu and stand nowhere over the box (item 3999): **Plan**, once the
newest task made one, with how many steps are done of all, and **Helpers**, with how many work now, whichever task asked
for them. The Plan line adds the task’s known state.
It names a step only if one step was marked in progress; it does not guess from the next unchecked step.
A failed task that needs the owner has the same waiting state here as at the end of the chat (item 4022).

A helper at work stands as a row at the chat's end, under the live line, and stays there after the task that asked for
it has ended (item 4407): its face, its name and how it stands, a running clock, its job and what it does now. A plain
helper has no name, so its job is its headline. A tap opens its chat, and **Stop** beside it stops that helper alone. The
row leaves when the helper ends. While two or more work, a line over the rows says how many ("3 helpers at work") and
opens the Helpers sheet. At most three rows stand, so that a group chat with many members at work stays a chat: the
helpers at work before those being stopped, and of them those that began first. The line counts every helper at work, and
none being stopped.

In Dot Next, Hide all and Zen hide failed steps while the task works. A tap on the live line opens the work in the chat,
also with **Show steps** off (item 3999); a second tap, or the end of the task, folds it back. Steps one after another
read as one line ("Ran 3 commands and read 1 file"). A thought is its first words until it is opened. A command goes by the few words its model
gave it; opened, it is a card with the command in colour, its first four lines until **Show more**, and its output. The
line of work handed to a helper or another bot says who has it (a plain helper by its job) and how the helper itself
stands, with its time: **Working** while it works, also when the task did not wait for it; a ✓ and the first words of its
answer once it is done; **Handed over** when the phone no longer has its state. While the helper stands as a row at the
chat's end, its line is not drawn a second time among the steps (item 4407). A picture a step made, took or read stands in
the chat whether the steps show or not. The live line says what the task is doing, as one quiet row of the face and the current activity (item 4127),
with no arrow and no time beside it (item 4138), and normally has no Stop: the composer's button is the **Stop** while a task works and the box is empty, and the Send as soon as there are words (items 2946 and 2982: the box says "Message Dot", and a message sent then steers the task). In a bot's chat the box names that bot the same way — "Message Scout", in Turkish "Scout'a yaz" with the dative suffix the name takes (`a`/`e` by its last vowel, `ya`/`ye` after a vowel; a number by its last spoken word, "T3'e"; a name with no vowel by its letters' names, "Brr'ye"), in the open chat and the new chat alike (item 3620).
When the model cannot answer, the line instead shows why it is waiting, when the next attempt is scheduled if known,
and **Stop** for that run. It stays visible with steps hidden. New words from the retry replace the waiting label.
While Dot summarises the older part of a long chat before its next step, the line says "Summarising earlier messages"
(item 3762). A message you send then, or a hold, is read at once, and the summary is written after it. A line in the
chat says when no model could write the summary, or when its check found something missing or wrong in it.
While a task works, the chat's ⋯ menu holds **Stop the task** (item 3591), so stopping never means deleting a draft
first; the draft stays in the box. A Stop the Mac refused, or gave no answer to until Dot Next gave up, is offered
again (item 4199); one still waiting for the connection stays as asked.
When a task answered more than once, its last answer stands and the ones before it are one line over it, **2 previous
versions**, which opens them (item 4416): the same with Show steps off and in every way of showing the steps but Zen, so a
chat reads the same on every device. Words under 200 characters are no answer of their own and are told as before. Words
more than three times as long as the answer after them, such as a letter it asks to send, are no version of it and stay
a message.
The rest of this paragraph is the chat without developer mode, whose own telling comes below. Hide successful keeps
failed steps visible. Once a task ended, Hide all draws no "Worked for" line either (item 2572): the task keeps what it
showed while it worked, its words and its answer; Show all and Hide successful fold its steps under that line, drawn
open when one failed. Settings › Chat has two switches, each off until turned on and kept on the phone (item 3541):
under **Steps**, **Show working time** keeps the "Worked for" line, as a closed fold of the hidden steps, on a finished
task in Hide all (Zen and Show steps off never draw it, and the Show all and Hide successful fold keeps its header
either way), and under **Messages**, **Show what ran without asking** draws a line for each action the reviewer
approved, in every way of showing the steps, as a refusal already shows; a step let through without asking draws none,
nor does one you allowed on its card (item 4370). One you denied, or that nobody answered in time, keeps its line.
There too, **Say a first line at once** (item 4411) is the Mac's switch of the quick line a task says before its own
words; a Mac before it shows no such row.
Beside **Show steps** stands **Fold steps** (item 3575), on until turned off and kept on the phone: a finished task's
steps start folded under their "Worked for …" line; off, they start open. A stretch with a failed step starts open
either way in Show all and Hide successful, the chat's own Show steps still says whether steps show at all, and the
owner's own tap on a fold or group stays until the row is made again. A group of steps that went through starts folded
whatever Fold steps says, while the task works and after, and the rows it opens stand at its own line's left edge (item
4075); a call at work, one that failed and a helper's stand alone, so none of them needs the group opened. Under
**Today** stands **Show the day in a new chat** (item 3553), off until turned on and kept on the phone: in a new chat
with Dot alone, where the mascot greeting stands, one line of now over the composer and, under it in their own scroll,
While you were away over the Today strip (what waits, works, is due and ended today, two rows a section until Show
more), read as Activity already reads them, the away card whole with its Mark as read. Off, nothing is built, read or
marked. With **Developer mode** on (item 4096) the chat tells a task's work as a coding agent's app does, and off it
nothing changes. The steps between two other rows are one folded line, whatever they are: one call says its row's words,
one thought its newest heading or first sentence, several say what was done, at most two kinds with the changes first
("Ran 5 commands, edited 2 files and 4 other steps"), with a ✕ when one failed. A call that hands work to a helper
keeps its own row and ends the stretch before it, as does one that waits for your yes, and a message the task has not
read yet stands below the line without cutting it. While the task works, the stretch with a call at work is the one
live line and says that call, with no ✕ beside it; otherwise the line under the chat says "Thinking" with the newest
heading, or what the task waits on. A line under your message counts "Working for 1m 20s"; once the task ended it
reads "Worked for 1m 20s" and holds its steps, its words on the way and every summary but the newest. It starts closed
also when a step failed, which the ✕ of its stretch then says; with Hide successful, which leaves the failed steps
alone in it, it starts open, and so it does with **Fold steps** off, but not in Hide all; a stretch always starts
closed. A task you stopped reads "You stopped after …" and stays open until the next one starts; its end row then
keeps only its ways to go on. A task that Dot's own shutdown ended keeps the end row that says so. A message the task
read on its way starts a second line, "Continued for …". A clean summary of the older messages is the line "Context
compacted · 182k → 24k tokens". The ways of showing steps keep their meaning. In Hide all a tap on the live line or on
the line under your message opens the steps of a task at work, and a second tap on the latter folds them back; once
the task ended its line holds them, closed. In Zen, and with **Show steps** off until you open the work, the chat
reads as it does without developer mode. Until you pick one in Settings › Appearance › Steps in chat, developer mode
starts with Show all, and a plain chat with Hide all.

If the task itself fails, its end line still says so. The chat shows the plain line first — the Mac's
`failure_reason` under "The task failed", in the phone's language when it is one of the Mac's fixed sentences (item
3806) — and keeps the raw record text behind one **Details** fold, closed by default (item 3594): a 44 pt button with a
chevron that turns, VoiceOver reading Expanded or Collapsed and what it shows or hides, the record wrapped and
selectable when open. An older Mac sends no reason: the chat shows "The task failed" alone and still folds its raw
detail. A result nothing verified is one quiet line, never a success mark (item 4040): **Not verified ·
Continue · Details**, one under the other at the accessibility sizes. Behind **Details** stand which check it was
("Not verified: …"), the check's reason without the Mac's English openings, "Check what already exists before you try
again." and Retry. The failed run's Activity row shows the
reason the Mac sends; an older Mac's Activity keeps its status.

In Dot Next what the chat waits on stands on one quiet line at its end: a step that waits (a `wait_until`, a watch), in the
live line's place (item 1909), and each command left to run in the background (item 4413), which stays there after its
task has ended. The line is the terminal's mark and **Waiting ·** what it waits on; of several things it says how many
("Waiting on 2 commands") and names them after. A background command goes by the few words its model gave it, else by
itself. A step's own words stand when they
say what it waits on; a generic line such as "Working" is ignored and what the wait checks names it — the command,
address or file, cut to 90 characters from the middle — or **Waiting for a condition** when it names none (item 3559).
**Details**, or a tap on the line, opens a card for each thing under it, hung from the line: its name, that it runs and
for how long, and its command in colour, with **Show more** past four lines; **Hide** folds them back. **Stop** closes
the background commands and ends a `wait_until` at work, whose task goes on (item 2754); of several things each card has
a Stop of its own. A Stop the Mac refused says why under the line. The mark, the words, Details and Stop stand centred
on one row at usual text sizes (item 3559); at accessibility text sizes one thing's words wrap in full, and several
stand on at most four lines, each name cut to 60 characters, with Details and Stop on a row beneath them. When the cards
open, the chat scrolls its end above the composer and what floats over it, so the last of them stays clear of both at
every text size (item 3569).

In the middle of Dot's header stands Dot's mascot (item 3009, [Runs](runs.md)): the character at
64 pt, standing 28 pt lower so its whole animation shows clear of the status bar and the Dynamic Island (the **Size**
row under **Show Dot in chats** in Settings › Chat makes it Small, 48 pt, or Large, 88 pt, and the empty chat's mascot
with it, 56, 72 or 104 pt; a larger one stands lower, so its top stays where it was; item 4064), on a
transparent ground, with no glass circle under it, and the bot's name and status word under it on their own
capsule, filled as the composer is, so they read over the transcript scrolling under the header (items 3504, 3605,
3629 and 3699). The
header itself has no background colour of its own, scrolled or unscrolled, in light
and dark alike; only the back button, the ⋯ menu and the name's capsule sit in their own glass over the chat,
and the mascot stands on the chat itself. Dot's own chat draws no scroll-edge band over it either — no lighter bar and no hairline
(item 3605): nothing is painted there. The transcript itself fades out under the clock, the mascot, its name and its
status word, so no words or pictures run through them, and stays in sight beside them (items 3904, 4039 and 4074). The
head stays in the middle whatever the chat does: the bar holds only Back, the call and ⋯ beside it, and the name and
status word are at most 150 pt wide (item 4039). A chat without that head
keeps the band: a task's chat opened
from another chat and a helper's, the chats of other bots and of groups, and
Dot's own with **Show Dot in chats** off. It is the system's hard scroll-edge effect at the top (item 3570), where the scrolled text stops at a clear band
under the title instead of mixing with it, the band covering the whole header and the chips under it. A page
opened inside a tab (Settings' pages, a bot's profile) has no such band: its bar is filled with the page's own colour,
so that nothing scrolls behind the title and the clock (item 3700). In a truly empty chat with Dot —
nothing sent, nothing pending, no run starting — the mascot appears above the composer instead, with no
"Syncing…" over it once the chat has loaded (item 3645; the spinner stands only while it loads); in every other
state it stands in the header, so a chat that holds a message never shows no mascot anywhere (item 3605). Tap the header for Dot's
other chats and its profile (item 4374). The profile and call screen also show the mascot (item 3067), and so do the Live Activity and Dot's notifications
(items 4343 and 4344).
Dot is one character everywhere (item 4108). Wherever it stands as someone else than in those clips — its row in the
chats list and in search, the pill of a chat, the `@` list and a mention's tag, a helper's or hand-off's line, the
pairing screen, and the profile and the call with **Show Dot in chats** off — it is the mascot's round portrait: its head
on a quiet ground, cut ahead of time from the mascot's still at each size, the face alone under 32 pt. It holds still,
and the row's own words say that Dot works. The flat disc with two eyes is only Dot's sign: the mark of the chats
list's head, the small mark beside a tool's row and the app icon. A shape and colour saved for Dot on the web, before
item 3853, change that sign alone.
The fifteen clips follow the connection,
live microphone, approvals, scheduled work and current task. Typing keeps an idle mascot at rest. Saving a memory,
finishing a run, reaching a goal or getting blocked plays a reaction once. Opening an old chat does not replay its
history. With nothing going on, the header's mascot moves for one round as the chat opens and at each message, then rests
(item 4305); the empty chat's, the profile's and the call's go on moving. Reduce Motion and Low Power Mode show a still. VoiceOver reads the mascot's state in the empty chat and the
name and state in the header. While a task works, a word under the name says what it does ("🔎 Searching",
"✍️ Writing"); while a question of its waits for you, no word there says so, as the question or the task's own line
does in the chat (item 4236), and nor does the live line or a line where the question was asked (item 4269). When the live line says what the task is doing, Dot Next leaves out the typing bubble
and the header's “Thinking” caption (item 3139). Another bot's or a group chat's header is its face and name with one line under it: what
it is at, in the same words, else the bot's role or the group's bots (item 3802). At an accessibility text size the face,
the name and its line stand under the bar, two lines each (item 4268). A task's chat and a helper's have the same header (item 3909): the
face of who works in it, the chat's title and one line, and a tap opens **This chat**. In every chat the call and ⋯
follow, and ⋯ holds the task's **Plan** (item 3999), **Helpers**, **Gallery** and **Changes and files**. Opening the steps can replace the live line with **Hide steps**; then the dots can
show again, but not while a call or a helper is at work, whose own row moves, nor in developer mode's telling, which
keeps its live line. With **Response streaming** off, the live line goes on saying that Dot thinks with the steps open
(item 4268). Settings › Chat › **Show Dot in chats** turns off the mascot and its typing bubble, brings the pill back,
and leaves the live line in place. Settings › Chat › **Moving faces** (item 3548, on until turned off, kept on this
phone alone and never sent to the Mac) holds the mascot and every bot's face still while it is off, as Reduce Motion
does; Reduce Motion holds them still whatever the switch says.

An answer stands in the chat as soon as Dot has finished it, while the check of it against what you asked (goal mode)
still goes on behind it (item 4300); its time comes, and a reaction can be put on it, when the task has ended. Where the
check sends the task back to work, that answer stays until the new one takes its place. Where Dot's own words stand
right before it, it waits for the task's end, which tells whether it only says them again (item 4312).

A question card's whole life is on it in Dot Next too (item 2689): answered by writing in
the chat, it folds to **Answered in the chat**; asked again by its run, to **Replaced by the same question below**;
closed by Dot, to **No longer needed** and its reason; ended any other way, to **No longer open**; a folded card has no
buttons, and the card leaves the asks dock the moment it ends. A stopped run waits for nobody (item 3580): its open
cards fold to **No longer open** with no buttons and leave the dock as soon as the run's stopped event arrives, also
after a relaunch.
Tapping an option or dismissing the question does not mark it answered while the phone waits for the Mac
(item 4190): the option picked stands alone with its letter unfilled, and offline a line says that the Mac's
confirmation is awaited. If the Mac says the question already ended, the card keeps its actual ending and says
**Your response came too late. The question had already ended.** If the Mac still has the question open
after refusing the response, you can choose again.

With several questions in the asks dock, a tap on an answer leads to the next question without one (item 4269); the
arrows go back, and what was picked stays. Where several options may be picked or words are written, and with
VoiceOver, **Next** goes on instead. Once each question has its answer the button is **Submit answers**, which sends
them all.

**Add a photo or a file**, the last row of a question, sends up to ten with the answer (item 4423): from the camera, the
photo library or Files. They go with what was picked or written, or alone. Dot reads them with the answer, and they stand
in the chat as your own files do. An answer given offline keeps them on the phone until the Mac is reachable; **Stop**
takes back one that still waits there, with its files, and a card that is still open asks for the answer again. When the
question was closed meanwhile, the answer and its files are not sent and the card says so. A video too long to send whole
is refused here; the message box can trim one.

The asks dock of Dot Next offers a waiting step's three choices in the open (item 3620 slice C1): **Allow once**,
**Deny**, which refuses the step, and **Always allow** — in Turkish **Bir kez izin ver**, **Reddet** and **Her zaman
izin ver**. Always allow stands on the card only where policy lets the step hold (never for a payment, a credential,
a vault fill, a self-change, a typed shell command or a kept step), and its spoken label keeps the scope: steps of
this kind go without asking in this chat, those of a task started by voice too when it is given on such a
task's card, which has it for all but a deletion (item 4368). On a step on a page the button opens a
menu (item 4371): **Steps like this, in this chat**, where policy lets the step hold, and **Everything on** the site,
which asks Face ID. Both are listed, with **Ask again**, under Settings › Access › How Dot asks (item 4385). Folded, the dock keeps the
mark of the service the step is on before its words (item 4369).
**Allow all** stays in the arrow menu beside Allow once when other steps of
the run wait. An open card has one heading, in the card
and never again in the dock's head: an approval, secret or hand-off names itself, and a question is its own heading.
While the card is open the waiting words stay back in the header and the chat's live line;
folding the dock brings them back. A question that comes while you write waits folded in one line over the box, with
**Answer** to open it, so your words and the keyboard stay (item 3645). While one step alone waits, writing just
**evet** or **yes** in the box allows it once, as the button does (item 3620). A payment, a login, a secret and a
change of Dot's own files take a tap, and so does a card you have not had open; with a question open too, the word is
sent as a message. **Stop** in the dock and **Stop** over an empty
composer box both say in their VoiceOver hint that they stop the whole task.

Once a run ended, the pictures it made (`generate_image`, its helpers' too) stand under its
answer (item 2432): a finished run folded its steps under "Worked for", and the
pictures stood only in those rows. One picture stays the tool rows' own thumbnail; two or more stand as one compact
stack of up to three overlapping thumbs with the count underneath (item 4126). A tap opens the photo browser at that
picture. The stack stays hidden while the run works, shows in every way of showing the steps, and leaves out what the
run only read and its screenshots. What a run saw as it worked, its screenshots and the pictures it opened, stands
between its messages: one alone, two or more as the same stack with the newest in front (item 4362). The thumbs of a
stack and of the filmstrip are drawn from the Mac's small pictures, of at most 320 pixels; a picture you open, and one
that stands alone, is sent whole (item 4450).

Two or more photos of one owner message stand as the same stack; one photo keeps its own tile. Videos, sounds and
documents of that message stay beside the stack. A tap opens one fullscreen dark photo browser at the selected
picture: fitted pictures swipe, a zoomed picture pans, a lazy filmstrip follows the swipe, and the × or a pull down
closes it. A tap on a picture of a stack opens that one, the front one where they overlap. Holding a stack, a made one
too, offers **Save all**, which saves every picture of it (item 4176); one of what a run saw as it worked does not, as the
gallery holds none of those. VoiceOver says of each picture of a stack, and of
each thumb of the filmstrip, which of how many it is, then its name (item 4204).

In the work log, the small mark beside Dot's own tools is Dot's sign (item 4108): its saved shape and colour, or an ink
circle if no look was set. Its two eyes scale with the mark. It keeps the small mark's shape and colour at every text size, in
light and dark alike (item 3970). The tool name still identifies the row to
VoiceOver (item 3627).
The rows of the work log — a step, its group, a thought — stand 30 pt apart, each answering a tap over its whole
line (item 4036). The live line and Hide steps take the same room and answer over 44 pt, and a file or reaction chip
keeps its small pill inside 44 pt (item 3646).

**The work orders' card** (item 4095). A chat whose runs gave work orders shows one quiet card for them while any is
open, at the chat's end above the live line: **2 of 5 done**, then a row for each order with the bot's face, the order's
title on one line and how it stands (**At work**, **Being checked**, **Sent back**, **Done**, **Waiting for you**,
**Stopped**). An order that waits for you stands first and opens Settings › Agents, where you answer it; another row
opens the chat of its newest try. Once all of them ended, the card is one folded line, **Work orders: 4 of 5 done**,
where the last of them ended, and a tap unfolds its rows. Orders handed out while others are open, or by the same run,
are one card. An order that read outside content is named by its bot (**Work order for Scout**), not by its title.

The composer's model chip stands for the run's choices (item 1121): after the model's name the mode when one is named
and the reasoning level. In DotNext, the composer's model chip opens a sheet whose models stand on one panel: a star and
one brand-coloured mark per provider down a rail on the left, a hairline, then the lane's models under its name, on the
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
tool name stays on its row's one line, cut by an ellipsis (items 512 and 513). A helper's row cuts a bot's job
and what it does now with an ellipsis; a job that is the row's headline takes two lines, and at the accessibility text
sizes all of it is whole (item 4101). The details rise from the foot
as a sheet with a grabber, and a drag of its head down closes it, one card of sections (item 2173); its Lineage (item
1332: the task and its helpers, each with how long it has worked and a dot for how it stands) and says of each agent its
state, its model and what it does now, or did last for one that ended. Dot's computer stands in it
once a run opened a page or took a screenshot. In DotNext, This chat's **Show in This chat** lists its sections: a tap
shows or hides one, a row's handle moves it, Reset to default brings them all back (item 2174). Its last section, **Mac at a glance** (item 2834), shows the paired Mac's CPU, memory and disk as three rows of a label, a thin bar and a value (`GET /api/system/stats`), read every five seconds only while the section is open and the app is in front. Dot's computer opens over the whole screen, with the page's address and who has control (Take
over), and goes back to where it was opened from when it closes. **Zoom** beside the address, or a tap on the page while
it is only watched, opens the view in the full-screen viewer, live (item 1071): two fingers, a double tap or − and +
zoom it, to read a page's small print; the frames come at JPEG quality 80 (50 before), so the print holds when zoomed.
**See and use the Mac** (Settings and Activity) shows the Mac's whole screen live, at any moment, with no task needed
([Watch](browser-and-computer-use.md#watch-the-macs-screen-live), item 1264); turn the phone sideways for a
larger picture. **Use the Mac** under it makes the phone the Mac's mouse and keyboard after one Face ID (item 4028):

| On the phone | On the Mac |
| ------------ | ---------- |
| Tap the picture, twice for a double click | Clicks there |
| Tap with two fingers, or hold a finger still and lift it | Right click |
| Hold a finger still, then move it | Drags |
| Move one finger over the picture | Scrolls what is under it, and lets it run out |
| Two fingers on the picture | Zoom and move the picture; the Mac is not touched |
| Slide on the trackpad under the picture | Moves the pointer: finely when slow, across the screen when quick |
| Tap, two-finger slide and two-finger tap on the trackpad | Click, scroll and right click at the pointer |

The row of keys has the keyboard and the keys a phone lacks (esc, tab, the arrows). ⌘, ⌥, ⌃ and ⇧ stay down for the
next key or click, and until tapped again after a double tap. **⋯** has Spotlight, Mission Control and turning the
screen. **Finish**, closing the screen or locking the phone gives the Mac back; so does a touch of the Mac's own mouse
or keyboard. **Finish** waits until the Mac has answered what was typed and tapped before it (item 4330); closing and
locking do not. A locked phone gives it back about ten seconds later, when iOS tells the app, and at the latest after the
minute that the Mac waits while the app is away.
**Take over** holds the run and uses its page from the phone (items 475 and 4090), on the same screen as the Mac's: the
page stands over the row of keys and the trackpad, or between two rails with the phone on its side, and a ring shows the
phone's pointer on it, as a page shows none. On the picture a tap clicks, a tap with two fingers right clicks, a drag
scrolls the page, a finger held still and then dragged drags on it, and two fingers zoom the picture. The trackpad moves
the pointer and clicks, scrolls and drags there. ⌘, ⌥, ⌃ and ⇧ go with the next key or click, and **⋯** has Back,
Forward, Reload, turning the screen and, when a chat has more than one run at work, which one to watch. The card of a
browser step handed to you offers it too, and **Hand back** gives the run back (item 491), after what was typed and
tapped before it has reached the page (item 4330). A tab a tap opens is not the
one the picture shows.

What the phone's keyboard types goes out key by key. What it dictates, composes with an input method or pastes goes as
one text once it is final or has stood still for 0.7 seconds, and is written as it is: a modifier of the row makes no
shortcut of it, and a line break in it is a space. Return presses Return, after the words that still waited, and so
does a line break that arrives alone while they wait, as a spoken "new line" may. What the phone corrects afterwards
is corrected on the Mac too, with Delete, but only where its words went: when a dialog, a notification or a tap of
yours has put the keyboard in another app, window or field meanwhile, nothing is erased or written, the screen says
so, and what you say next is typed where the keyboard is (item 4175; how far a field can be told from another is
[below](#live-mac-control-routes-item-3501)). A key of the row, a click, tap, drag or scroll, and hiding the
keyboard send what waits and start anew; what has not gone when the Mac is given back, the screen is closed or the link
is lost is dropped. A run's page takes the keyboard the same way (item 4123); so does the sign-in window, but it does
not guard a correction yet: its Delete keys go wherever that window's keyboard is.

Under the Mac's name the screen says that you are using it only over a live picture; otherwise it says what is wrong,
and VoiceOver hears that once, and once that the picture is back. VoiceOver reads the trackpad's gestures, or, while
the Mac's picture stands still or is black, that touches do nothing until it is live again (item 4204), and whether a
modifier is off, down for one key or locked, and Voice Control finds **Finish** by its name. At the accessibility text
sizes the name and status stand on a row of their own, and with Reduce Motion the pointer flashes instead of shrinking
and the picture zooms at once (item 4124).

Dot Pair's whole link pasted in the address field fills the address and the code, and one tap pairs; on a Mac, which
cannot scan its own screen, the fields stand at once with no scan button (item 4412).
A pairing code, which Dot Pair shows with its QR code, is eight characters in two groups (Crockford's base32, typed in
any case, with or without the dash), good for ten minutes and for one use; a
new code takes the place of the one before; wrong tries leave a live code good, and after five from one source (or ten
from everyone together) pairing backs off for a minute and tells the owner. The app trades it for a key of the
phone's own (`POST /api/phone/pair`, one of the routes that take no token, beside the health check and the proof;
the Host and Origin checks hold for it as for any other; item 670): `phone.<id>.<secret>`, which the daemon keeps nowhere: it
keeps the key's SHA-256, the phone's name (iPhone, iPad or Android phone), and when it was paired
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
the key it was handed after the proof: it does not ask for the proof again by itself, though the app proves the address
before it hands it the key. The daemon is not proven before a code goes, so the screen sends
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
command at each start of the daemon), with two exceptions: a service of the list reached at its address (items 2459 and
4010: its server runs nothing on the Mac, what it takes is that service's key or your own client for it and nothing
else, the Mac tells you it was added, and Disconnect on either side takes it back), unless it moves money, signs in only
on the Mac or would replace a server set up otherwise (item 2483), and an app added by its address with Face ID (item
3511). Nor can it switch Dot's safe box for commands off
(the extra checker, the typed judge, may be switched off from the phone: the owner's decision of 2026-12-17, item
3191), add or switch on a rule that lets steps through
(allow, pre-approved), delete or
switch off a rule that asks, delete or switch off an allow rule that a pre-approved rule after it would stand in for
(an allow rule asks of a run that read outside content where a pre-approved one does not; item 981), or move any rule; what narrows (a rule that asks, the safe box on) it still does. Free mode (item 922) is yours to switch
on from the phone, as you asked (item 2125): the daemon takes the switch from a phone's key only with `confirmed`
(403 without it), which the phone's app sends once you said yes to what free mode means: Dot Next's Settings › Access ›
How Dot asks opens a sheet that says it (no task asks you anything but a payment, which still waits for your yes; a
mail or message sent for you, a post or a release included, in every chat and every mode until you switch it off, but
in a task started by voice, which waits for your tap before them, item 2652, unless an **Always allow** of yours holds, item 4368) and asks Face ID or the passcode (item
2126). The Mac shows a notification naming the phone before free mode is on, which says that a payment is still asked
(item 2496) (one `osascript` cannot show leaves free mode off; a banner macOS keeps back,
under a Focus or with notifications off, Dot cannot know of), and the daemon log keeps every switch with who made it
(`free_mode_set`). Switches are taken one at a time, so the last one asked holds, and a phone removed meanwhile
switches nothing. The daemon cannot check how the phone confirmed: a key taken from the phone can send the
confirmation too, so the notification is what tells you; off is one tap from anywhere. What is shown or connected on the
Mac alone (a saved password, 1Password, a sign-in of Google or Microsoft, the microphone's
pane of System Settings) answers the installation's token alone, never a phone's key, whatever address a phone's request
names. A phone's key may save, replace, check and remove the API keys of the AI services (item 2054), never read one: a phone
that is taken could put a key of someone else's account in place of yours, so every such change is told to you on the
Mac and your other ways at once, naming the provider and the phone, and is limited to 5 in 10 minutes; remove the phone
(the tell names it by its id) and put your own key back. The tell goes to your Messages channel if it is on and into the
Mac's list of tells; the push goes to the phones too, the one that made the change among them. The keys of the web
search services (Settings › Web search) are not among these: a phone saves them untold, as before. `yolo`, which asks
nothing but a payment (items 2069 and 2140; and the outward steps of a run started by voice, item 2652), is
yours to use from the phone as from the Mac: a phone's key can start a run or a chat
in `yolo`, make a schedule, a loop of a chat (`/loop`) or an agent kept in `yolo`, switch one on or let
one go on, and what such a run does is not held by these limits (it may do whatever your account may). Removing a phone
does not undo what it did: a phone that may have been used against you is removed, the installation's key made new as
well (below), and what it may have changed looked over (schedules, agents, Settings). On the phone, Settings › Devices
and Settings › Channels say that this is done in Dot Pair. The paired phones' file is one of Dot's own files, which a
run's commands and file tools can neither read nor change in every mode but `yolo` ([Safety](safety.md)).

On the Mac, **Dot Pair** lists the paired phones. **Remove** signs it out at once (`DELETE
/api/phone/phones/{id}`): its key is refused from its next request, the streams it has open end, and it needs a new code
to pair again. Its Face ID key and the passkeys it confirmed answer no payment, and its
APNs device is deleted with it, as is a web push subscription an older Dot kept for it (item 1311). Every step runs even when one
before it failed; the answer is then an error that names the failed steps, and asking again for the same phone runs all
of them (item 3658). A 404 says nothing of the phone is left. A phone paired before item 670 holds the installation's
own token, which does not expire, and is not in the list. Take such a phone off your tailnet in Tailscale's admin
console, which cuts it off at once. To make the token it holds worthless too, delete `<home>/api-token` and run `dotx
service restart`: the daemon makes a new token, and every phone pairs again. `tailscale serve reset` stops presenting
Dot on the tailnet, and taking the name out of `[server] reach`, then restarting the daemon, stops it answering to that
name.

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

In Dot Next, every banner that says the Mac refused the phone's key (the home, Settings, Settings › Devices) has **Pair
again**, which forgets the key, the address and the saved chats and opens the pairing screen at once, whether or not the
Mac answers. A pairing QR code scanned while the key is refused opens the pairing screen with its code, with no question
first; with a key that works, Dot Next asks before it forgets it (item 2187).

The daemon answers with gzip what a client asks for that way (item 381): the API's answers past 1 KiB, and an event
stream asked for with `X-Dot-Stream-Encoding: gzip`, as Dot Next asks for a chat's and the list's (item 4255): one gzip
stream for the whole connection, flushed after every write, so that no frame waits for the next. Every other event
stream goes as it is written: a browser's, a screencast's, and that of an app build from before. A request the daemon turns away is logged
(`request_refused`, with its path, status, reason, Host and Origin, never the token).

A read that brings nothing new is not sent to the iPhone again (item 4256). Ten reads Dot Next makes each time it opens
or a chat is opened (the chats, a chat's view, mentions, tasks run, schedules, memories, bots, teams, models and the
commands) carry a weak `ETag` of their body and `Cache-Control: private, no-cache` when a phone's key made them: the app
keeps them in memory alone, up to 8 MB a connection, and asks the Mac each time with `If-None-Match`. The Mac makes the
answer again and, when it is the same, replies 304 with no body. A picture a run stored is named by the hash of its
bytes, so the app does not ask for one it holds in that memory (`private, max-age=31536000, immutable`, item 4450). It
shows your screen, so it is never written to the phone's disk: after the app was closed, it is sent again. Every other
answer, and every answer to the Mac's own token, stays `Cache-Control: no-store` (`KEPT` in
`src/dotagent/server/unchanged.py`).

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
The window asks the engine every third second while it is open; for how the phone reaches the Mac and for the grants it
asks every half a minute once nothing is missing of them (item 4449).
**Paired**, with the phone's name, shows for a few seconds after a phone pairs. The grants only the Mac can give
(Accessibility, Screen Recording; `GET` and `POST /api/desktop/permissions`) are shown with **Allow** while one is
missing, under a count of how many are needed (**1 permission needed**, **2 permissions needed**). The paired phones are
listed with **Remove** (`DELETE /api/phone/phones/<id>`). Under the header, **Stop all** is always there, even while
pairing or the phone's connection is unavailable: it asks first (**Stop every running task and pause schedules and
desktop control until the stop is released?**), shows **Stopping…** while it sends, then **Dot confirmed the stop at**
the time it was confirmed, or the error under the button when the stop could not be sent. While a phone's Face ID key
waits and none is registered, or it is registered under the id that phone had before, a card above shows the key's code
and offers **Trust its Face ID** after Touch ID or the Mac's password; trust it only when Settings › Devices on the phone shows the same code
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
- **Connected apps** (item 3881; **On**, **Needs you**, **Off**): a search over the apps added and the services
  not added by their name alone (they take a key or a client of yours, or the Mac alone adds them). A service's view has
  the fields it asks for and **Connect**; an added app has its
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

## Attachments on Dot Next

In a new or existing Dot Next chat, tap **+** to open the menu of attach actions: take a photo or record a video with
Camera, open the photo library for photos and videos, or choose a document with Files (items 3620 and 4310). The phone re-encodes video for a target size, not a preset
(item 1933): H.264 at 1.8 Mbps with 80 kbps AAC sound, its longest side at most 1280 pixels, at most 30 frames a
second, so a minute is about 14 MB and a quarter of an hour fits the limit. It shows the video's thumbnail, duration and
upload size. Every file goes to the daemon as the raw body of `PUT /api/attachments/stream` with the phone's key, written
to the Mac's disk as it arrives: a video or a sound is read from a file as it is sent, up to 200 MiB; a photo or a
document is held in memory, up to 20 MiB. Only a video over 200 MiB (about 15 minutes) gets
**Trim video** on its chip, to choose a shorter part. Files show their name, type and size. Up to 10 attachments go
with a message.

**Secret**, the last action of the menu, adds a key, a token or a password to the message (item 4421). You paste its value
and give it the name commands read it by; a pasted line `API_KEY=value` and a key of a well-known shape name themselves.
**Add to message** sends the value to the Mac, once, and the message, its draft and the phone keep its name alone, on a
chip with a lock. What the Mac does with it is in [Safety](safety.md#safety). An API key of a well-known service that you
paste into the words is asked about (item 4422): **Add as a secret** takes it out of them and adds it the same way.
It is not asked while a queued message is edited or while files are being prepared.

The composer is a messenger's (item 3802): a round **+**, the box, and one round button beside it. The button is the
microphone while there is nothing to send, **Send** as soon as there is, and **Stop** while a task works and the box is
empty; the microphone then stands in the box. Nothing in the box takes a photo: the camera is in the menu.
The **+** opens the system's own menu, whose glass grows out of the button (item 4310), with what this phone can do:
**Camera**, **Photos and videos**, **Files**, **Scan a document**, and **Paste image** when the clipboard holds a
picture. The menu opens upwards, with Camera nearest to the button.

In the composer a photo or a video stands as a tile: the picture (a video's first frame), its length at the foot, a play
glyph over a video and a × at the corner; while a video is re-encoded its tile is already there with a ring that fills
(item 1992). In the chat the owner's message shows what it carried above its words: a photo as its picture, a video as a
tile with its length that plays full screen on a tap, a sound or any other file as a chip with its name and size. A tap
on the empty room beside a tile, or beside a video's or a picture's card, does nothing (item 4130). The
files come from the run's `attachments` event (the first message) and the `steer` event (a message sent into a run),
and a video is played from `GET /api/attachments/{id}/media`, which serves it in ranges so that it starts at once and
can be moved through. The chat of a run older than the newest the phone holds shows no tiles until it is opened. The
model button in the composer wears the provider's mark; a model of OpenCode or OpenCode Go always wears OpenCode's mark,
and a DeepSeek, Kimi, GLM, Qwen or MiniMax model that OpenRouter or Ollama hosts wears a neutral symbol instead of the
gateway's. A message sent while a task works has two grey ticks in its bubble, and two blue ones once the task has read
it at its next step (items 2947 and 3801): the phone reads the run's `steer_seen` event, which stands right after that
message's `steer` event, so each message of several keeps its own, and blue is never guessed. The message a task
begins with turns blue as the task starts. VoiceOver says the same in words (*Seen*, *Sent to the running task*) with
the time. A line under the bubble stands only for what the ticks cannot say: that the phone waits for the link, the
message's place in the queue, or why it was not sent. A note of Dot's or an answer to a question has no ticks.

After Send, the message's photos and videos stand in its bubble at once, from the phone's own previews, each with a
quiet ring of its share sent while it uploads (item 2109); under the bubble *Pending* and **Cancel upload** (no line
of its own says "uploading"; a message with no files to send has the clock alone), and the message goes the moment
its last file is on the Mac. **Cancel upload** beside *Pending* stops it and puts the words and the files back in the
box, as a file that failed does, its chip saying why. A message the Mac refuses or does not answer is never left
*Pending* (item 2108): 507 (the Mac's disk is below the floor Dot keeps free, `[store] min_free_gb`) and 413 make it
*Not sent* at once, with the reason and **Try again**; another 5xx, 408 or 429 after three tries, no answer while the
link is up after five. If the link drops, the outbox resumes when it returns. When you leave Dot or lock the phone right
after Send, the message still goes, within the 22 seconds the app asks of iOS for it; if it could not, a notification
says **Not sent yet**. Open Dot, and it goes, or says
why the Mac refused it (item 3901). The outbox keeps a video as a file of its own beside its record, so a message waiting
for the link does not hold it in memory. After cancellation, tap **Try again** to retry the message; a transfer that
was cut leaves no part of the file on the Mac. Dot keeps uploaded videos in the run's workspace, where `watch_video` can
open them.

On the iPhone, **Edit** under a message that was *Not sent* claims it in one step (a second tap gets nothing, and **Try
again** waits while the composer takes it), puts its words and every file it holds (typed attachments and the photos of
an older build alike) back after what you had already typed, and lets the message leave the outbox only once the phone has written the
draft to a protected file in Application Support (item 4189). The phone keeps later changes to that draft there too.
If the write fails it leaves everything in the outbox so you can tap Edit again.
If you are editing a queued message, its words stay in the edit. **Cancel** or **✓** brings back your draft with
the refused message in it. If the queued message started in the meantime, its edited words stay there too. It is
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
them, and the Turkish alerts, is not yet on record.

DotNext registers APNs and Live Activity tokens using its paired key and the existing phone routes. Its lock-screen
card is about one task at a time (item 4336, `ios/Shared/LiveCard.swift`): one that waits for you, else the newest at
work, else how the last one ended. It shows the mascot, the task's name, what it does now in the phone's language with
that step's icon and its clock, or a mark that it waits, is done or failed; two other tasks have a line each below, and the
rest are counted. The closed Dynamic Island shows the mascot, and beside it the step's icon, amber when the task waits for
you, and how many work when more than one does; once the Mac has not been heard for hours, nothing stands beside the mascot.
Tapping it opens that task's chat.

The mascot moves there as the task does (item 4343, `ios/Shared/LiveMascot.swift`): it thinks, looks through a glass, writes,
jumps, juggles, waves for you. iOS plays no video in a Live Activity and runs no animation of an app's in one, but lets a
timer's digits run on. So the mascot is nine pictures of each act, shown there and back eight a second, each cut out by two
timers set in the font `DotBlink`, whose even digits are full squares and whose odd ones are empty. It holds still while the
screen is dimmed (Always-On), under Reduce Motion, and once the Mac has not been heard for hours.
`ios/Next/scripts/island_frames.swift` cuts the pictures from the mascot's clips and `ios/Next/scripts/blink_font.py` writes
the font. The daemon
updates the card and ends it when the last run ends. An end that APNs did not take (out of reach, busy, or its own
fault) goes again every 30 seconds until it does; an end APNs refuses for good, such as a gone token, is not sent again.
When the app is open and its live list shows no task at work, it ends a card none of whose rows started in the last
minute itself, so a lost end cannot leave the card saying "Working". A long task on the Mac can start a card by push, with
the silent announcement Apple requires for remote starts.

A notification wears the face of the app icon you chose where iOS shows who writes, with the icon itself small beside it
(items 4344 and 4361; Settings › Appearance › App icon: the hexagon, the mascot or the plush one): the notification
service extension, which `mutable-content` in the payload wakes, makes it a message of Dot's (`ios/Shared/NoticeFace.swift`),
its words unchanged. The app needs the Communication Notifications capability for it. Where iOS does not take it so, or the
extension runs out of time, the notification shows as it came.

DotNext shows an alert for a question or approval, a stored successful or failed end, an end the goal check
found blocked, and what Dot tells on its own (item 3930): the end of a scheduled task, a draft, the morning brief, a
watcher's find, a schedule that did not run, a warning. A low- or medium-risk approval can be answered from its notification (items 3603 and 3726): **Refuse this
step**, and **Allow once** only where the notification shows the step's summary, which takes **Private task previews**
(below). Both work only with the device unlocked, send the decision to the daemon and a local notification
says how it ended; without **Allow once** a tap opens the chat, where the card shows the step. A question, a secret, a
hand-off and a high-risk step have neither action and open the chat so the owner reads the ask before answering. The
phone's language selects the English or Turkish task notice. In the clear the alert contains fixed copy and a route, and
an answerable approval's id: a watcher's name, a draft's receiver and the words of a brief stay in Dot. A task you
stopped stays quiet.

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
on its own, the notice that the Mac goes to sleep among them, use **Ready for you**. An alert naming a run of the
open chat shows only its badge, unless **Tell me even in the open chat** is on: that switch
(item 3540, off until turned on) belongs to this phone alone and never goes to the Mac, and with it on the alert
shows, with its sound, like any other run's. A notification leaves Notification Centre once its chat was opened, and
an approval's also when Dot Next comes to the front and the Mac says that step waits no more (item 3744). Leaving the
Mac takes its notifications and the number on the app's icon with it. While the app is connected, that number is how
many chats wait for you, so it goes once none does. Settings › Notifications also says when iOS hides
Dot Next's banners, or its previews while private previews are on. A bot profile's Notifications switch controls counts on the
phone's home. When Dot checks for useful work on its own and finds nothing to add to its list, the check
still appears in its chat but doesn't send a Done notification. Checks you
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
| `GET /api/screen/live?quality=hd\|light\|sharp&notices=1` | any token; not a phone's while another phone holds the Mac | 1264, 1837, 3770, 3779, 4125 | the Mac's screen, H.264 frames and black notices |
| `GET /api/runs/{id}/screencast` | any token | 1838 | the run's browser tab, JPEG frames, and where Dot's pointer goes in it |
| `POST /api/runs/{id}/takeover/screen` | any token | 470, 1840 | 202, the run held for this screen |
| `POST /api/runs/{id}/input` | any token | 470, 1840 | 200, what the page took |
| `POST /api/runs/{id}/handback` | any token | 1840 | 202, the run goes on |
| `POST /api/runs/{id}/wait/end` | any token | 2754 | 202, the run's wait ends as held and the run goes on |
| `GET /api/threads/search?q=&limit=` | any token | 1882 | 200, finds in what the chats say |
| `GET /api/threads/search/files?q=&limit=` | any token | 2032 | 200, the files of the chats, by their names |
| `GET /api/threads/mentions?limit=` | any token | 2755 | 200, the chats the composer's `@` offers, whose each is |
| `POST /api/phone/metrics` | the phone's key | 1926 | 204, the phone's performance record kept |
| `GET /api/phone/metrics` | the phone's key | 1926 | 200, its summary of the last seven days |
| `POST /api/desktop/remote-input` | the phone's key; turning on also Face ID | 3501 | control of the Mac from this phone on or off; see below |
| `POST /api/desktop/hold/challenge` | the phone's key, once it turned control on | 3501 | a one-use hold challenge |
| `POST /api/desktop/hold` | the phone's key + Face ID | 3501 | the Mac held by this phone |
| `GET /api/desktop/hold` | the phone's key | 3567 | `{"warning": …}`: the managed shell restart warning, nothing else; starts no hold |
| `WS /api/desktop/control` | the phone's key, within its signed hold | 4027 | the mouse and the keyboard; see below |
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
phone removed while its `PUT` was on its way.

Dot Next's Settings › Notifications has a switch for each ([its alerts](#dotnext-push-and-live-activities)).

### POST /api/phone/metrics and GET /api/phone/metrics

The phone's own performance record (item 1926), which Dot Next shows in Settings › Maintenance under **This
phone's performance**. The app sends what iOS's MetricKit measured of it (about once a day: CPU and GPU time, the time on
screen and in the background, hang time, the median launch, the memory's peak, disk writes, cellular and Wi-Fi data, the
scroll hitches; and with a diagnostics delivery the count of its crash, hang, CPU and disk-write reports) and its own
counters of each time it was open (the seconds, the bytes it read from and sent to the Mac, an answer it held already and
the Mac did not send again counted whole among them, its requests, the streams it opened and those that broke, how often
it redrew a chat). Only numbers come: no chat's words, no path, no stack of a crash. The reports wait on the phone and go
when the app is open; nothing is sent from the background, and nothing goes anywhere but the paired Mac. Launch can draw
while the key, saved chats and waiting messages are read away from the screen's work (item 2991). The performance report
file is also read and saved separately.

**How long a message waited** (item 3890). Dot Next measures, from the tap on Send, when the first words of Dot's
answer are drawn in the chat (once whole, or word by word when **Response streaming** is on), and apart from that
when Dot's line before the answer is drawn. A message is timed when the link is up and it goes into a new chat, or into
a chat that is current with nothing at work, queued or still to be sent. It is counted but not timed when it is sent
with no link, into or behind a run at work, or when its answer was not in front of the owner: the chat left, the app
gone to the background, the link lost, the owner scrolled away from the end before it came or already at the tap, a
sheet or a call over the chat, the run ending or asking without words, a refused message, or one the chat's router sent
elsewhere. A message sent from the share sheet, Siri, a notification or by voice is neither. These numbers go in a
report of their own with the app's, when the app leaves the screen, and reach the Mac the next time it opens; a Mac
from before item 3890 refuses that report alone, which is then dropped.

**How long the app took to start** (item 4482). When the owner opens Dot Next and iOS has to start it from nothing, the
app measures how long it took from the start of its process until the system had loaded and called it, until its first
picture was given to the screen, and until the first messages of the chat it opened at (the one last open, or Dot's) or
the chat list were. iOS starts a process ahead of the tap when it expects one: the clock then begins as iOS calls the
app, and the report says so. Not measured: an app iOS had started for a push or a live card, which the owner opened
later; the rows of a start from a notification or a link, whose chat the Mac is asked for first (its first picture is);
and rows that come more than half a minute after the start, when the Mac was not there and the owner has long done
something else. The numbers go in a report of their own, as the messages' times do; a Mac from before item 4482 refuses
that report alone.

**Where the app hung** (item 4486). iOS looks into an app whose screen answers nothing for a second or more, and gives the
app the calls it was in. Of each such hang (the ten longest, when iOS tells of more at once) Dot Next tells how long it
was and the way most of the looks found it on: the calls of its own code and the last twelve of all, each as how far into
which binary it stood and how many looks found it there, at most 60. Those are numbers, which only the symbols of that
very build turn into names; no words of a chat are in them. Each hang is a report of its own; a Mac from before item 4486
refuses that report alone.

`POST` takes `{"reports": [...]}`, 1 to 50 reports, each with `source` (`metrickit` or `app`), `begins_at` and `ends_at`
(Unix seconds), `app_version` and `os_version` (at most 40 characters each) and the measures it has, each optional and
not below zero: `foreground_s`, `background_s`, `cpu_s`, `gpu_s`, `hang_s`, `launch_ms`, `peak_memory_mb`,
`disk_writes_mb`, `cellular_mb`, `wifi_mb`, `scroll_hitch_ms_per_s`, `crashes`, `hang_reports`, `cpu_exceptions`,
`disk_write_exceptions`, `open_s`, `bytes_in`, `bytes_out`, `requests`, `stream_opens`, `stream_breaks`, `redraws`,
`answer_ms` and `early_line_ms` (at most 100 whole milliseconds each, one for each message), `untimed_messages`, and of
a start `launch_load_ms`, `launch_frame_ms`, `launch_chat_ms`, `launch_list_ms` (whole milliseconds) and
`launch_prepared` (true or false), and of a hang `hang_ms` (whole milliseconds) and `hang_places` (at most 60, each
`binary`, `at` and `samples`). `launch_ms` is iOS's own number, the day's median to the first picture. The daemon keeps
the newest 600 reports of the last 30 days for the phone whose key sent them and answers 204. Any other key, a value of
another type or a report too many is a 422 and nothing of the request is kept.

`GET` answers the last seven days summed: `days`, `reports`, `last_at`, `app_version` (the newest report's), from
MetricKit's `foreground_min`, `cpu_s`, `hang_s`, `launch_ms` (the newest), `peak_memory_mb` (the highest),
`disk_writes_mb`, `cellular_mb`, `wifi_mb`, `crashes`, `hang_reports`, `cpu_exceptions`, `disk_write_exceptions`, and
from the app's own `open_min`, `dot_in_mb`, `dot_out_mb`, `requests`, `reconnects` (the streams that broke) and
`redraws_per_min`, and `messages_timed`, `messages_untimed`, `answer_p50_ms`, `answer_p95_ms`, `early_line_p50_ms` and
`early_line_p95_ms` (the median and the 95th percentile by nearest rank, over every time of the seven days; `null` with
none), and of its starts `launches`, `launches_prepared` and the same two numbers of `launch_load`, `launch_frame`,
`launch_chat` and `launch_list` (`launch_chat_p50_ms`). Before the first report `reports` is 0.

Errors: 403 for the Mac's token (a record is a phone's own; one phone never reads another's); 404 for a phone removed
while its `POST` was on its way. Removing a phone drops its record.

### A payment's yes (item 2339)

Dot Next keeps a Secure Enclave key that iOS uses only after Face ID (`PaymentFace`), and registers its public key at
each start (`POST /api/phone/payment-key`, the phone's own key only), and at each return from the background until the
Mac answered (item 3741). Allow on a payment's card asks Face ID, signs
`dot-payment:<id>` and sends the yes at once with the proof (`proof` of `POST /api/approvals/{id}/decision`), never
through the outbox; a cancelled Face ID sends nothing. When the Mac refuses the yes with a conflict and the card is
still open (a kept payment's yes it could not deliver, item 3724), the card keeps its buttons and says the answer could
not be sent; a card someone else decided says so. Only the first Face ID key ever is trusted on first use (item
2342): a later one, from a new device or after a change of Face ID, answers `"sent": "pending"` and waits; This Mac's page of a phone that approves payments lists it,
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
no flag, offered in every mode, research included. A chat's work log names each call (*iPhone calendar*, *iPhone
location*, *iPhone contacts*). A message the run then sends to a contact is judged where it is sent, as a message sent
for the owner, as ever.

### Access: what Dot can reach (items 2622 and 2623)

**Access** (Turkish *Erişim*, the owner's ask of 2026-12-04) is the first row of Settings, under the owner's card, "What
Dot can reach on your Mac and iPhone". Three groups of rows: Plugins, Memory and How Dot asks; Mail, Calendar, Contacts
and Passwords; Devices, Browser and Location. Each row has its name and where it stands on one line, the state at the
right (under the name when the two do not fit, as at the accessibility text sizes, so neither is cut), and what Dot does
with it in a line under them, cut with an ellipsis and whole at the accessibility text sizes. The state is in grey for how it stands ("25 added", "Connected",
"Limited access", "While open", "Dot's own Chrome", the approval mode's own title or "Free
mode"), in the accent a step the owner can take ("Connect", "Off in iPhone Settings", "Set up on your Mac"). A tap does
that step. Access is the one place of those pages (item 2649, the owner's ask of 2026-12-05: one place per job):
Settings' list has no Permissions, Dot's computer, Memory, Installed plugins or Vault row, and Maintenance no Browser
row; Access's row counts the notes about you to check. In phone search, Access is still a search word for the pages it
contains, and a result opens over Access so Back leads there. A Mac row opens its page (Installed plugins, Memory,
Permissions, Vault, Dot's computer, Browser; Mail says its accounts are signed in on the Mac, in Dot Pair, since iOS
lets no app read the Mail app), and the three iPhone rows are read live from iOS: "Connect" asks iOS's own question then
and there (the calendars', the contacts' or the location's while in use), "Off in iPhone Settings" opens Dot Next's page
of iOS Settings, and a given one says what Dot does with it and where to turn it off. The words are roadmap item 2623's
catalogue, in English and in the app's formal Turkish.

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
| `approval` | `POST /api/approvals/{id}/decision` with `{"approve": true}` or `{"approve": false}`; `"note"` (text, optional), `"remember": true` (with a yes: do not ask again in this chat), `"site": true` (with a yes alone: a free hand on the site of the step, item 4371), `"by": "ui"` or `"cli"` are the other keys. `"attachments"` (ids of uploaded files, item 4423) go with the answer to a question that has a `note`; on any other card they are refused with 422. 200, the approval as it is stored; 409 when it was answered already. |
| `question` | The same route; `"note"` carries the answer: the label of the option chosen (several joined with `"; "` when the question takes several), then what was written on a line of its own. `{"approve": false}` skips it. |
| `secret` | `POST /api/approvals/{id}/secret` with `{"value": "<the secret>"}` (1 to 8192 characters) for a card of one field, or `{"answers": [{"name": "<NAME>", "value": "…"}]}` with every field of a card of several (item 2040; a file's field takes a key in PEM, up to 16384 characters; `{"value"}` on such a card is a 422 that says to update the app), which the daemon holds for the chat's commands for 24 hours and writes nowhere else; `{"approve": false}` on the decision route skips it (a yes there is a 422). Saving on a card a run left and went on without goes on with the work (item 4040). A card whose `args` carry `keep_max_chars` (the most characters of plain text that can be kept) also takes `"keep": true` (item 4079; a client that sees no `keep_max_chars` sends no `keep`, which an older daemon refuses): each value is then kept as the saved key of its name, and a field with `"saved": true` replaces the one saved. The answer is the approval with `not_kept`, the fields held and not kept, each `{"name", "reason": "too_long" \| "keychain"}`. |
| `handoff` | The decision route: `{"approve": true}` says you did it and the run goes on, `{"approve": false}` skips it. |

**Hand-offs** (item 1423). A step only you can do is a hand-off: the policy hands a credential (a password or a code the
run was not given, a login) and a payment to you in every mode that asks, and the run parks at it: it waits for your
answer and, unanswered in time, the step is refused or, with `[policy] unanswered = "park"`, kept for you while the run
goes on without it. It is **told as `needs_you` and pushed as such** ("Dot needs your help", the run's route and the fixed
line, nothing more), and it closes with the card: when you say you did it or skip it, when the run's wait ends, when the
step's time kept for you is over, or when the run ends. The badge counts **one hand-off for a chat**: the newest (the
ones kept before it wait behind it, and count once it is answered). Activity lists the card in the run's own chat.
Answer it as before with `POST /api/approvals/{id}/decision`. A **human check** Dot could not pass (a CAPTCHA, "Press &
Hold", Turnstile, a challenge page; item 4080) is a hand-off nothing waits for: the run went on, and the card, one for
each site in a chat, has `human_check` in its `args`, `{"url": "…", "challenge": "<the page's title>" | null}`. A yes
says that you are ready, not that you did it: the page then opens in a Chrome window on the Mac, where you pass the
check ([Captcha](captcha.md)). What is **not** a hand-off here: a login page that Dot meets without a step the policy
hands over (it asks you with `ask_user`, a `question`, or with
`ask_secret`, a `secret`): the browser tools give the daemon no sure sign that a page is one only you can pass, so none
is recorded.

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
  **Watchers** (`GET /api/watchers`, each with how its looks go and its switch). The switch sends only `enabled` to `PATCH /api/watchers/{id}`. An edit saves
  against the choices the form opened on. If those choices changed elsewhere, the form stays open without saving;
  reopen it from a refreshed list to edit the latest choices. A Mac from before item 4195 tells no
  revision: the phone changes nothing there and asks for the Mac to be updated. The form of a watcher names under it what Add or Save still waits for. Without a signed-in
  account, or without GitHub, it offers **Connect apps**, which opens over it and leaves what was typed (item 3696).

### A chat kept in sync: views, revisions and streams (item 1686)

Four calls keep a client's picture of the chats the same as the daemon's, after any break, on any link. They are new
beside the old calls, which stay as they were. Their shapes are frozen in
[`docs/schemas/thread-sync.schema.json`](schemas/thread-sync.schema.json) (JSON Schema, made from the daemon's models by
`scripts/thread_sync_schema.py`; a test fails when the two differ, and the app's tests read the same file).

**The revision.** Each chat has a `revision`, an integer that grows whenever something its view shows changes: its name,
pin, seen mark or choices; a run of it or of one of its helpers starts, ends or is rewound; its queue, the queue's hold
or claim; a reaction; a schedule whose runs go on in it; an ask of its runs or their helpers that waits for the owner,
and that ask's end; a draft of theirs; a helper let go to the background or its report handed; its terminal sessions; a
message steered into a run, a hold of the owner's, its end, or a task started beside the chat (items 4043 and 4188: the
chat draws its task's, hold and all, from the view); a page or a card that a task of the chat shows (item 4451). Any
other step of a run (its tokens, its events, the words being written, `approval_auto` for a step the gate decided by
itself) moves nothing: that comes on the stream. Nor does `updated_at`, which every message moves: a row keeps the time
it was last read with. SQLite triggers on those tables move the revision, in the transaction of the write, whichever
process writes (a `dotx` command too), and the terminal sessions, which live in the daemon, move it with the same
statement. Revisions come from one counter for every chat: a chat's revision only grows, not by one, so a client
compares it for equality, never counts gaps. `tests/unit/test_thread_revision.py` lists every table that names a chat or
a run and fails for one that neither has the triggers nor says why it is not a chat's state.

**`GET /api/threads/{id}/view`** answers the chat's small state (`ThreadView`): `revision` (read first, so a change made
while the rest is read moves the chat past it and is told), `thread`, `summary` (the list's row, `null` for a helper's
chat), `runs` (its newest `tail` runs, 20 by default and 50 at most, oldest first; `older` says more are left, read with
`before=<run id>`), `newest` (the newest run's page, as `GET /api/runs/{id}` but for a file in the arguments of its `questions`, which stands as in `asks` below, its `account` among it, item 1746: a step moves no revision,
so a view kept by revision holds the account of its last move until the run ends; `null` with no events for a page read
with `before`) and
`newest_events` (the tail of its
events, 200 at most, `newest_events_cut` when older ones were left out), `shown_events` (the page references
and the `cards_shown` events that hold a chart, products or a social post (item 2188), of the returned runs, with their original event ids for placement in
the transcript), `queue` (as `GET /api/threads/{id}/queue`),
`asks` (the approvals and questions waiting, its helpers' among them, and the questions, secrets' cards and kept steps a run left and went on without, item 2223; a file in an ask's arguments stands there as its size, `<5000000 bytes>`, and `GET /api/approvals/{id}` gives it whole, item 4216), `helpers` (the runs its runs started in chats of
their own, newest first, the newest 50 at most (`background` is drawn from them), each with `run_id`, `thread_id` (the helper's own chat, which a row opens), `title` (the first
sentence of its goal with no ids in it, 80 characters at most), `status`, `started_at`, `finished_at`, `provider`,
`model`, `effort`, `step` while it works (`tool`, a short `target` from its arguments, the plain `line` such as "Running
a command", and `at`), `blocking` (whether the run that started it still waits for it, false once let go to the
background) and `stop`, the path to `POST` to stop it), `background` (what works for the chat with no run of it waiting:
`kind` `helper` (let go to the background), `command` (a terminal session's background command) or `loop` (its
switched-on loop), with `id`, `title`, `started_at` and, of a command, `command`: its `title` is the few words its model
gave it, else the command itself, item 4413), `schedules` (as the chat's Automations), `reactions`, `drafts`
(those that wait and those whose send failed, which still take Send or Discard; its helpers' among them), `terminals`
and `orders` (item 4095: the work orders the chat's runs handed out, the newest 50, oldest first, each with `id`,
`title` (`null` for one that read outside content), `status`, `agent_id`, `agent_name`, `run_id` (the run that handed
it out), `try_thread_id` (the newest try's chat, `null` before the first), `handed_at` and `changed_at`; each move of an
order moves the chat's revision). The stream keeps the helpers live: their events come on it, and
each change of their status moves the chat's revision. 404 for no chat. A cold
open is this one call, made beside the stream's.

**A chat's tasks in its view (item 4043).** `lane_runs` are the top-level runs of the chat's tasks (its lanes) that
were at work within the page's time: made before the run `before` names, and not ended before the oldest run of
`runs` when `older` says more are left, oldest first. A long one is on two pages, so keep one per run id; one made
between a rewound message and its rewind is left out, so a chat goes back to before a message only once the tasks begun
since have ended (409, item 4213); an older one works on and stays. A page holds 200 of them at most: one that would hold more
starts at a later run of the chat's own and says `older`, so the rest is a page back (a page with a single run of
the chat holds them all). Their `shown_events` also hold the files their message carried (`attachments`), the owner's
words steered into them (`steer`, never a note of Dot's), their pictures (`generate_image`'s `tool_result`) and
their end (`run_finished`). `lane_queue` holds the owner's messages waiting in the tasks' queues, as `queue` holds
its own, and `lane_queue_held` the threads of those tasks whose queue waits for the owner's **Resume** (one held for a
free place starts by itself and is not named). A task's asks and drafts are not in the chat's: its own view answers
them. In a task's view the three are empty. A client of an older contract reads none of them. Do not put a task's run in
the chat stream's cursors: it is refused (404).

**`GET /api/threads/view`** answers the chats as the list shows them (`ThreadsView`): `revision`, the shared counter every
chat's revision is taken from (it moves on a deleted chat too, so it may be above every chat's), and for each chat its `summary`, `revision` and `asks` (how many wait in it, those a run left among them, a helper's counted in its
parent's chat and a task's in its chat). The `summary`'s words and time are of the newest run of the chat and its
tasks (item 4043: `last_message`, `last_role`, `updated_at`, `latest_created_at`), its status and unread mark of the
chat's own (`unread_tasks` names the tasks unseen, `working_tasks` counts the tasks at work, item 4244: one that
waits for the owner is not counted, as its ask already counts in the chat's `asks`); plus `ask` when one waits (item 3590): `kind` `question` or `approval`, and for a question its short `topic` from the newest ask's header, empty when it has none. The list reads it in one query beside the counts. The page reads helper counts and switched-on loops together, without loading each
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
joined in one `delta`, so a phone wakes for a few tokens at a time, not one; any other event sends the words held first.
A phone with **Response streaming** off draws no words and says so with `X-Dot-Live-Words: off` (item 4254). It is sent
the `delta`s that change what it shows all the same (that thinking or words are there, which of the two came last, that
the words are past 40 characters) and the first one after any other event of the run; every other frame goes as ever.
Words in a script past U+0300 (Cyrillic, Arabic, Chinese) are not counted and all go. A Mac from before ignores the
header (it would refuse an unknown query field). When the owner turns the switch, Dot Next opens the open chat's stream
again, so a step half written then shows from that moment on.

A phone that says `X-Dot-Newest-First: on` (item 4445; Dot Next does) is not kept waiting by a long task. Of a run with
more than 100 events after its cursor (read 64 ids behind it, as ever) the stream sends the newest 100, then
`synchronized`, then the older ones, 200 at a time from the cursor on, whenever nothing new waits to go out. How far
they came is told in `history_sent` (`{run_id, sent_to}`, id 0): before the first event of such a run, with the cursor
itself, after each page, and with `null` once nothing is missing. Until that `null` an event of the run says nothing of
what is missing before it: keep `sent_to` as the run's cursor, and a connection that drops goes on from there. The chat
is live from `synchronized` on, as its newest steps are here; what counts all the steps of a run (its plan) waits for
the `null`. A Mac from before ignores the header and sends each run in order, and a client that does not send it is
served as ever. Dot Next opens such a chat at the run's newest steps, with the run's message and what came before it
behind **Load earlier activity**; the older steps join them there once all have come, so what the owner reads does not
move.

`thread_changed` (`{thread_id,
revision, deleted}`, id 0) says the chat's revision moved: read the view again. `deleted: true` ends the stream.
Cursors are per run because event ids are one order for all runs but not told in that order: a run of a `dotx` command
reaches the daemon half a second late, and two runs stored at once may be told the other way round. A stream that falls
behind, and a stream opened again from the cursors, read each run a little behind its cursor (64 ids), so an event may
come again: keep one per id. A stream opened again sends, of the events below a cursor, only those that may have been
told late: stored within two seconds of the cursor's own event or of now, or all of them while a run of the chat goes on
and for a minute after its end (item 4225). Traffic in unrelated chats does not fill this stream’s queue (item 2987). The private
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

Dot Next shows the Mac's screen and a run's browser live, and lets the owner take a run's page over, with these routes:

- **See and use the Mac** (Settings and Activity, and the Computer row of a bot's profile, which opens a run's live picture with Take over when one of its chats follows one, and follows that chat as the chat's
  own full screen does, with its asks over the picture, item 4203): `GET /api/screen/live?quality=&notices=1` read as long as the viewer is open, in the format of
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
  came more than a second behind the Mac in `hd`; HD and Low data are the owner's to choose. Where `hd` would be read, a
  picture drawn at more than 1.15 times its 1920 pixels (zoomed in, or on a large screen) for 0.3 s is read in `sharp`
  (item 4125), the Mac's own pixels, and back in `hd` below 1920. The running picture stays until the new stream's first
  key frame, then the old stream ends; zoom, place and the hold of the Mac stay, and the status still says HD. A link
  that falls behind in `sharp`, or a Mac that answers 422 to it, keeps `hd` while the viewer is open. So does a Mac that
  sends no picture of it: a stream that has not drawn after 10 s is ended, the next is opened after a rest of 1, 2, then
  4 s, and after four in a row none is (item 4146). Nothing is read while the
  viewer is closed or the app is away; a stream that breaks is read again after 1, 2, 4, then every 8 s; a refusal is
  said in the daemon's words with Try again, and the refusal for no Screen Recording on the Mac (403 with
  `context.reason` `permission`, item 3799) in the black notice's words. The status is shown once: in the header
  while a frame is live, otherwise in the centre placeholder with the full reason; an ended run's centre says
  "Task ended.", and a browser whose last tab closed, "No page is open." with no "Live" (the daemon's `cast_idle`; a
  page that only stands still sends keep-alives and stays live). The rotate button offers the other way round from the
  window as it is now, turned by hand or by the button. The run viewer's menu is announced as Choose run while watched and More while its page is held, the Mac
  viewer's as Quality, and the picture
  itself is VoiceOver's element (item 3969): it reads the title, the status and the zoom as a percentage, so
  VoiceOver can hear the status on the picture as well as in the header, its hint names the zoom only while watching
  and says "You control this page." while the page is held, and Zoom in and Zoom out actions zoom it. The sign-in
  sheet's picture reads the host the same way once the host is known; before its first frame it reads its label
  alone, with no bare percentage. No VoiceOver tap or scroll reaches the picture of a held page itself; the trackpad
  under it takes them. Turning VoiceOver on in the watched run viewer brings its top controls back immediately and
  keeps them available. Turning it off gives a live picture its usual three seconds before the controls hide again.
- **Following a run** (a chat): a mini player floats at the top of the chat after a frame arrives from the run's
  browser (`GET /api/runs/{id}/screencast`) or from the Mac's screen during a desktop call. It closes when the task
  ends, the browser loses its page, the desktop call ends, the run waits for you or is queued, or five seconds pass
  without a frame. It comes back when live use resumes. The player shows what the run does now, read from the run's newest unanswered call with the mark and
  the words of that call's row in the chat's work log (item 1996: a page's call wears the globe and reads "Browsed
  example.com", as in the chat); while the run makes another call (a command, a file), that call's row the same way;
  between calls, Thinking or Writing. A tap opens it full screen (zoom with two fingers or a double tap, landscape), and **Watch live** in
  the chat's ⋯ menu does too (items 4039 and 4163). A helper of the chat that drives its browser or the desktop (a part Dot handed out, a team's bot) is followed the
  same way (item 2288): the chat's own run first, else its newest helper at work, and the full screen's menu switches
  between every run of the chat that can be followed now. Choosing a different run shows that run's picture fitted to
  the screen, with its helper's name in the title. Only the chat on screen is
  followed. The browser subscription stays open while the chat is on screen so that fresh frames can bring back the
  player or its folded Live pill. Dot's pointer is drawn on its browser's picture (item 4418): it glides to what a step
  will use, rings where it presses and dims after a few seconds; it is gone while you hold the page. Under Reduce Motion
  it stands at its new place at once.
- **A question while you watch** (full screen, item 2936): while the full screen is open, a question, approval,
  hand-off or secret of the chat that waits on you shows a banner over the picture ("Dot needs you", its first line,
  "+N more" when others wait) and the phone gives a tap of feedback once for each one that comes while the picture is
  open, not for one already waiting when it was opened. A tap opens the chat's own card in a sheet over the picture,
  which stays open behind it; the banner goes when the card is answered, and a step that needs nothing from you shows
  none.
- **Taking over** (full screen, a run's browser): Take over is `POST /takeover/screen` (nothing comes to the front of
  the Mac), and the viewer then becomes the screen used by hand (item 4090), the Mac's own: header with the page's host,
  picture, row of keys and trackpad upright; two rails on its side. The owner's taps on the picture click (a second tap
  within 0.35 s is a double click, two fingers right click), a one-finger drag scrolls the page on its own scale, a press
  held drags, two fingers move the picture. The trackpad moves a pointer of the phone's own, as far as the Mac's would on
  the page's CSS size, and clicks, double clicks, right clicks, drags and scrolls there. A latched modifier goes with the
  next key as a chord ("Meta+a"), and with a click or a drag as the press's `modifiers`, held down from the press until
  its release and let go at once if a batch fails, else at the hold's end. A link pressed with one opens in a tab of its
  own, which is the chat's as any tab its pages open is. ⋯ has Back, Forward and Reload (`go` events:
  where there is nowhere to go nothing happens, and the answer of a form is reloaded by its address, never sent again),
  turning the screen and the chat's other runs. Back is one step from where the tab stands, and what is typed or
  tapped behind it waits until the page gone back to has begun. When that has not come in 3 seconds, or the tab stays
  where it is because the earlier page answers with nothing to show or a download (item 4285), it is left out: the
  answer says `"left_out": true`, and the phone drops what it still has waiting (item 4205). All of it goes as `POST /input` batches. Hand back is `POST /handback`; a
  Mac older than the phone refuses a `go` or a modifier with its 422. A
  correction of words is one `{"kind": "correct", "erased", "text"}` event, sent once the Mac's answers say
  `"corrects": true` (to a Mac before item 4175, Backspaces and text as before): the page takes it only in the field
  that took the words and for no more characters than went there, else it is answered 409 "nothing was corrected" and
  what is typed after it is left out until a press in a later batch (item 4210); moves, scrolls and releases go on. A
  field is the element with the keyboard, through frames and open shadow roots; the fields inside a closed shadow root
  are one to it. The sign-in window still sends Backspaces and text. A
  409 is said as the daemon means it: `remote_input` off (with where to switch it on), a step still going ("Dot is
  finishing a step; try again in a moment."), or a hold that ended elsewhere (the controls go back to Take over). While
  the Mac is held from a phone, this one too, `POST /takeover/screen` answers 422 with "Desktop input paused" and leaves
  the run and its page as they were (item 3544). A run held from the Mac shows Hand back on the phone too.

### Live Mac control routes (item 3501)

While your phone holds the Mac, its finger is the Mac's mouse and keyboard, and Dot's own work on the Mac waits. Each
call needs the phone's own key; the main token is 403. Two take a Face ID signature from a registered key (a pending
key or passkey is refused): turning control on and starting a hold. **That signature and the lease it gives are the
lock**: a phone's key alone watches the screen and moves nothing. A challenge needs control turned on, and input needs
the phone's own signed hold; turning off and the stop need only the key, so stopping stays easy. A start is 409 when
the screen is locked or cannot be read, when the login window is in front and while the failsafe is on; a display that
sleeps is switched on for a signed start, and for no other call. No phone unlocks a Mac.

**The input (item 4027)** goes over one socket, `WS /api/desktop/control`, opened by the app with its key and never by a
page. The first message, within five seconds, is `{"hold_id": "…"}`; the answer is `{"kind": "ready", "width", "height",
"applied_seq", "corrects": true}` (the main display in points, the last message begun, and that this Mac takes
`correct` events) or `{"kind": "not_ready", "reason"}`. From then
on the phone sends `{"seq", "at_ms", "events": […]}`: `seq` grows by one with each message, `at_ms` is the phone's own
clock, one and the same for all the sockets of a hold, and an event is one of

| `kind` | Fields |
| ------ | ------ |
| `move` | `x`, `y`: a place as fractions of the main display, 0 to 1 |
| `down`, `up` | `x`, `y`, `button` (`left`, `right`), `clicks` (2 for a double click), `modifiers` |
| `wheel` | `x`, `y`, `dx`, `dy` in points, `modifiers`; a positive `dy` shows what is above |
| `fling` | `x`, `y`, `vx`, `vy` in points a second, `modifiers`: a scroll the Mac lets run out by itself |
| `key` | `chord`, as `cmd+c` or `left` |
| `text` | `text`, typed as it is whatever the Mac's keyboard layout |
| `correct` | `erased`, `text`: so many characters back with Delete, then `text`, taken only where those characters went (item 4175) |

and hears `{"kind": "done", "seq"}`, `{"kind": "refused", "seq", "reason"}` or `{"kind": "ended", "reason"}`, after
which the socket closes. A `reason` is one word (`RefusalReason` and `EndReason` in the code), which the app has its own
sentence for, and `seq` is the message, or the last of those done together. A message of no events says that the phone is still
there, and is when the Mac looks whether it was locked meanwhile. Messages that pile up are caught
up with: the moves among them become one. A press, a scroll, a key or text that comes a second later than the others
did is not done and answered `late`, so that nothing clicks in a picture the owner no longer sees. A button let go of
by nobody (the phone was silent for 2.5 s, the socket broke, the hold ended) is let go by the Mac. A broken socket
leaves the hold its 60 seconds, within which the phone may open another; what the first had pressed is let go, and a
message that was done is not done again. A message Dot cannot read closes the socket, and is neither logged nor
repeated, as it may hold what you typed.

**A correction goes only where its words went** (item 4175). The Mac keeps, for the characters it typed last, the
application, its window and its field with the keyboard (as Accessibility names them) and how many there were. A
`correct` event is typed only while those three are the same and `erased` is no more than that many; else nothing of
it is typed and it is answered `words_elsewhere`. A click, a key other than Delete, a text that came too late, one the
Mac refused, and an application that names no window or does not say in time where its keyboard is all make the Mac
forget what it typed.
The first piece of a long text carries `erased`, the further ones `erased: 0`, so that none of them is typed where the
first was refused. Plain `text` goes wherever the keyboard is. An application that names no focused field (Chrome and an
Electron app named none when this was measured) is told apart by its windows only, so there a correction can still land
in another field of the same window. The phone sends `correct` only to a Mac whose `ready` says `corrects`, else
Delete keys and text.

**After refused words nothing is typed until a press** (item 4210). Once the Mac refuses a correction or a text, or the
keyboard moves while it types, it leaves out every key, text and correction of that hold, on a new connection too, until
it does a press from a later message: one already on its way in the same message was no answer to the refusal. The phone
lets go of what waited to be typed and says where to click; what is typed behind that click goes after it. An older
phone's typing stops the same way. An older Mac may have typed the rest of a message it already had.

**What is refused is what the event would reach**, not what stands somewhere on the screen: a click or a scroll goes
by the window under it, a key by the application that has the keyboard. A password manager and Dot's own windows take
nothing from a phone. These refusals keep you from an accident; they are no second lock, as whoever holds the Mac can use
everything else on it. A drag that comes over such a window is given up.

**What macOS asks is answered from the phone** (item 4298): a permission, an administrator's password, whether to open
a downloaded program. Such a window comes up by itself, so it takes a press only once it has stood on the screen for half
a second, and a key only after a press in it; before that the answer is `system_prompt` or `password_prompt`, and while a
password is asked for no key goes to any other window either. Touch ID needs your finger at the Mac: tap the button
for the password, where the window has one. Only a phone's signed hold answers these windows; a run's own desktop steps are judged as before. The
hold ends when the Mac locks, the login window has the keyboard, the main display changes, the phone is removed or the
failsafe is engaged; after five minutes without a press, a scroll or a key; and an hour after it began at the latest.
The log keeps how many events of each kind there were, for how long, which phone and why it ended, never the input. A
daemon that is killed outright while a button is down cannot let go of it: a click at the Mac does.

**The app's side (item 4028).** One Face ID signs both messages. The socket takes at most one message a frame and
twelve unanswered at a time; on a slower link moves and scrolls wait in the app and become one. A message goes each
second, and a link that leaves one unanswered for four seconds, or for as long as a long text takes to type, is opened again
within the hold's minute; nothing of before is sent again, and `at_ms` is a clock that goes on while the phone sleeps.
Touches do nothing while the picture is black, stopped or not there yet, and a button held down is let go when it
stops.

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
(`run_id` the run whose work the message is of; `null` for a chat with no run): `kind`
`m` is a message of the chat's history (`ref` the role that said it, `seq` its place), `r` the answer of a run (`ref`
the run's id, `seq` -1); `snippet` holds the words around the match with the matched words in `[...]`, and a secret
Dot holds is masked in it where the snippet holds it whole (a match inside a value, or a snippet cut through one, can
leave a part unmasked, as the chat's own view shows the words unmasked to the same key). Words are folded as the index folds them (case, accents, the Turkish dotted and dotless i);
words that fold to nothing find nothing, and an empty `q` is a 422. A tool's output is not in the index.

### GET /api/threads/search/files

The Files chip of the search on the phone finds the files of the chats by their names: `q` and `limit` as
above. The answer is a list, newest first, of `{"thread_id", "run_id", "kind", "name", "path", "attachment_id", "at"}`,
each file once per chat: `kind` `attachment` is a file the owner attached to a message (`attachment_id` its upload,
`path` its name), `made` one a run wrote or edited with a tool that writes files, Dot's own or the other engine's, in a
call that did its job (`path` as the call named it, `~/` for the home folder; a path the call gave
relative to its folder stays relative; a call that named no path, a patch of several files, holds each path its
result names, but for those the patch says it deleted or moved away). A helper's file stands under the chat and the run that started its line, the chat the owner sees (`run_id`). Every word of `q`,
folded, must be in the file's name (an attachment) or its path (a file made). The search
reads the newest 5,000 calls that write or edit a file and the newest 5,000 messages of each kind that carry
attachments, no further back, so its cost does not grow with the store (items 2039 and 4226); a file older than that is
not found.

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
- `#/runs/<run id>` and `#/runs` in push `route` fields and `/api/activity` row `href`s are a phone wire contract (item
  3396): `DotEngine` decodes `#/runs/<run id>` directly (`PhoneRunLink` and
  `runOpened(by:)`) and opens the chat at the top of the run's delegations (`#/runs` without an id opens no run), so
  queued notifications and activity rows keep opening the right chat.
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
  allowed. Each of these alerts has `mutable-content: 1` in `aps` (item 4344), with a sealed preview or without: a phone with
  previews off gets Dot's face by it and nothing that allows. An action answers through
  `POST /api/approvals/{id}/decision` with `remember` off, retrying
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
priority 5; a start, a wait and an end go at once at priority 10. iOS counts only priority 10 toward its hourly budget;
**More Frequent Updates**, on Dot's Live Activities page in iOS's own settings, allows the app more of them (item 4391).

**Which pushes a phone is told.** Each event is one of three kinds, switched by `PUT /api/phone/push-settings`: `needs_you`
(`approval_requested`, `question_left`, the end of a run that is blocked or waits on you, a schedule that did not run or was switched off, a restart
after an unexpected stop), `ready` (a draft written for you, what Dot tells you on its own) and `done` (a run's
successful or failed end that does not wait on you, or a schedule's run at its notice level). A kind that is off is not sent to that phone. A key or a connected app
that a phone changed is told to every phone, whatever is off. A phone that is removed is sent nothing. Dot Next writes
the switches one change at a time, the last choice of each counting; a change the Mac did not take shows as it kept it
(item 4200).
