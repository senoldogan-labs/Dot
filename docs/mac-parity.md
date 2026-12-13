# What the Mac app still opens in the web interface

The native Mac app is a Tauri shell with the SwiftUI workspace on top
(`desktop/Sources/DotWorkspace`, 1,833 lines of Swift, `desktop/Package.swift`). It draws chats, the
chat list, Activity, Routines and Agents itself. Every other page it opens is the old web interface,
in the shell's own web view (`desktop/Sources/DotWorkspace/App/WindowHost.swift:138`, `openFull`).

This page is an inventory of what the web offers, what the iPhone app (ios/Next) already does
natively, and what the Mac does. It is a plan: it changes no product code. It says what to build and in
what order.

Read at `origin/main` c72dfdb (2026-12-13). The code was read, not run: every line number below was
taken from that commit. Batch #2318 (#2300, #2297, #2306, #2302, #2317, #2299, #2292, #2281, #2276)
lands after it and moves some of these lines: it touches `BotProfileOverview.swift` and the Mac
mascot's workspace tests. The anchors stay right for the features; only the numbers can move.

## How to read the tables

- **Web**: the file and line in `src/dotagent/server/static/`.
- **iPhone**: the file and line in `ios/Next/`. This is the source to port from: the phone shares
  `DotEngine` and `DotLook` with the Mac app.
- **Mac**: `none`, `partial` or `done`, with the file and line in `desktop/Sources/DotWorkspace/`.
- **Size**: S is under 150 new lines in one file; M is 150–600 lines or several files; L is over 600
  lines, or needs a view moved into `DotLook` first.
- **Order**: the step of the build order at the foot of this page that builds it.

## The Mac app today

What the workspace draws itself:

| Part | Where | Notes |
| --- | --- | --- |
| Chat list, search, pin, rename, hide, delete | `Views/Sidebar.swift:32`, `:85`, `:96` | Needs you, Pinned and Chats. No Working or Hidden section, no unread filter. |
| New chat | `Views/Composer.swift:7` | Three sample prompts. |
| Composer | `Views/Composer.swift:74` | Files, mode, Plan first, model picker, Stop, Queue. No voice, no reasoning level, no fast mode. |
| Chat screen, work log, queue menu, inspector | `Views/ChatView.swift:10` | A run's steps are not drawn: they open the web. |
| Ask cards (questions, approvals) | `Views/AskPanel.swift:22` | A secret or a payment always opens the web (`AskPanel.swift:6`). |
| Activity | `Views/Collections.swift:44` | Five sections. A row without a chat opens the web (`:65`). |
| Routines | `Views/Collections.swift:76` | List, on/off, open chat. Edit opens the web (`:108`). |
| Agents | `Views/Collections.swift:98` | Names with system symbols. No faces. |

The workspace has six destinations (`Store/Workspace.swift:18`): compose, pending, thread, activity,
routines, agents. There is no settings window.

## Every place the workspace opens the web interface

`model.present(path)` hands a fragment to `WindowHost.openFull`
(`App/WindowHost.swift:57`, `:138`). An empty fragment opens the web interface at its last page.

| Call site | Opens | What the owner wanted there |
| --- | --- | --- |
| `Views/WorkspaceView.swift:24` | `""` | The whole web interface ("Open full interface"). |
| `Views/Sidebar.swift:61` | `""` | The same, from the sidebar's foot. |
| `Views/WorkspaceView.swift:27` | `#/settings/connectors` | Connect apps. |
| `Views/WorkspaceView.swift:28` | `#/settings/memory` | Memory. |
| `Views/WorkspaceView.swift:29` | `#/settings/general` | Settings (⌘,). |
| `Views/Sidebar.swift:63` | `#/settings/general` | Settings, from the sidebar's foot. |
| `Views/ChatView.swift:40` | `#/runs/<run>` | Show steps, while a task works. |
| `Views/ChatView.swift:81` | `#/runs/<latest>` | Open full chat, else `""` (`:82`). |
| `Views/ChatView.swift:112` | `#/runs/<run>` | A step or a run's end card. |
| `Views/ChatView.swift:187` | `#/runs/<run>` | Open full chat, from the inspector. |
| `Views/ChatView.swift:213` | `#/runs/<run>` | An earlier run, from the inspector's History. |
| `Views/AskPanel.swift:36` | `#/runs/<run>` | Review in full chat. |
| `Views/Collections.swift:65` | `row.href` | An Activity row with no chat of its own. |
| `Views/Collections.swift:108` | `#/settings/schedules?schedule=<id>` | Edit a routine. |
| `Views/Collections.swift:118` | `#/settings/schedules` | Manage routines. |
| `Views/Collections.swift:168` | `#/settings/agents` | Manage agents. |
| `App/WindowHost.swift:128` | `""` | A disconnected workspace's way out. |

So the Mac opens the web for three reasons: the run page (`#/runs/<id>`, six call sites), the settings
(seven call sites), and one Activity row whose kind has no native page.

## Chats

| What | Web | iPhone | Mac | Size | Order |
| --- | --- | --- | --- | --- | --- |
| Chat list with Needs you, Working, Pinned, Hidden, and the unread filter bar | `js/sidebar.js:64`, `:617`, `:635` | `App/Home.swift:203`, `:927` | partial `Views/Sidebar.swift:32` | S | 3 |
| Chat actions: pin, rename, copy link, start fresh, select, hide, delete | `js/sidebar.js:1643`–`:1659` | `App/Home.swift:504`–`:614` | partial `Views/Sidebar.swift:96` | S | 4 |
| Chat search across chats, bots and messages | `js/sidebar.js:471` | `App/Home.swift:669`, `:883` | partial: titles and last message only `Views/Sidebar.swift:10` | M | 9 |
| Chat screen, work log, end cards | `js/timeline.js`, `js/views/run.js:2992` | `App/ChatScreen.swift:128` | partial `Views/ChatView.swift:10` | L | 10 |
| Composer: files, mode, Plan first, model picker, Stop, Queue | `js/views/run.js:716`, `js/choices.js:25`, `js/composer.js` | `Components/Composer.swift:98` | done `Views/Composer.swift:74` | S | — |
| Voice: dictation, recorder, live transcript | `js/voice.js`, `js/voicecapture.js`, `js/voicestream.js` | `Components/Composer.swift:160`, `Components/VoiceRecorder.swift:6` | none | L | 17 |
| Chat settings: reasoning level, fast mode, approvals, providers, favourites, hidden models | `js/views/run.js:161`, `:207`, `:259`, `:400`, `:515` | `App/ChatSettingsSheet.swift:6`, `Settings/ModelPicker.swift:50` | partial: mode, plan first, model `Views/Composer.swift:124` | M | 8 |
| Run page: steps, costs, context, details, notes | `js/views/run.js:2992`, `js/inspector.js:64`, `js/cost.js`, `js/contextpanelview.js` | `App/RunInspector.swift:27` | none: six web call sites above | L | 10 |
| Queue: send to current task, edit, remove, resume | `js/queue.js:40` | `App/ChatSheets.swift:8` | partial `Views/ChatView.swift:196` | S | 9 |
| Sent files, images, gallery, page and product cards | `js/filepanel.js:744`, `js/gallery.js`, `js/chatcards.js` | `Components/ComposerMedia.swift:17`, `Components/PhotoViewer.swift` | partial: chart only `Views/ChartCard.swift` | M | 11 |
| Ask and approval cards, choice cards | `js/approvals.js:366`, `js/choicecard.js`, `js/asksdock.js` | `Components/ChoiceCard.swift`, `Components/AskDock.swift` | partial `Views/AskPanel.swift:22` | M | 11 |
| Chat details: tasks, hops, files, records | `js/details.js`, `js/contextpanel.js` | `App/RunInspector.swift:27` | partial `Views/ChatView.swift:219` | M | 12 |
| Find in a chat, pinned messages, quote reply | `js/chatfind.js`, `js/chatpins.js`, `js/quotebutton.js` | `Components/MessageFocus.swift` | none | S | 12 |
| Kept drafts in a chat | `js/drafts.js` | `Components/DraftCard.swift:55` | partial: one draft per destination `Store/Workspace.swift` | S | 12 |
| Rewind to an earlier message | `js/rewind.js` | not verified | none | M | 13 |
| Chat switcher and hops between agents | `js/views/run.js` | `Components/ChatSwitcher.swift:66` | none | S | 13 |
| Group chat with a team | `js/views/teams.js:248` | `App/GroupChat.swift:30` | none | L | 15 |
| Voice call with Dot | `js/callsettings.js`, `js/voice.js` | `Components/CallScreen.swift:29`, `Components/CallSettingsSheet.swift:8` | none | L | 17 |
| The Mac's screen and computer control inside a chat | `js/macscreen.js`, `js/computer.js` | not verified | none | L | 16 |

## Bots

| What | Web | iPhone | Mac | Size | Order |
| --- | --- | --- | --- | --- | --- |
| A bot's face: Dot's mascot and a bot's own look | `js/character/face.js`, `js/character/states.js`, `js/actors.js` | `App/BotFace.swift:220`, `:263`; `ios/DotLook/Sources/DotLook/MascotView.swift:12` | none | L | 1 |
| Faces in the agents list, with each bot's state | `js/views/agents.js:902` | `Agents/AgentsHome.swift:167` | partial: symbols `Views/Collections.swift:98` | S | 2 |
| Faces in the chat list's rows | `js/sidebar.js:823` | `App/Home.swift:203` | partial: symbols `Views/Sidebar.swift:32` | S | 3 |
| Dot's mascot in the sidebar and a new chat | `js/face.js`, `js/views/runs.js:400` | `Components/ChatHero.swift:7` | none | S | 4 |
| A bot's face beside its message in a chat | `js/actors.js:1` | `App/BotChat.swift:320` | none | S | 5 |
| A bot's profile: instructions, advanced, abilities, import, its chats | `js/views/agents.js:707`, `:780`, `:1707`, `:1286`, `:1948` | `App/BotProfile.swift:9`, `App/BotProfileOverview.swift:22`, `BotChatsPage:222` | none: opens the web `Views/Collections.swift:168` | L | 14 |
| A bot's avatar: shape and colour | `js/character/profiles.js`, `js/lookpicker.js` | `App/BotProfile.swift:330`, `:341`, `:360` | none | M | 14 |
| New bot, from a template or from scratch | `js/newbot.js`, `js/views/agents.js:1059` | `App/Teams.swift:382`, `:444`, `App/BotProfile.swift:257` | none | M | 14 |
| A team's page: faces, a box to message it, its routines and chats | `js/views/teams.js:248` | `App/Teams.swift:28`, `App/GroupChat.swift:30` | none | L | 15 |
| Handoffs between agents | `js/views/team.js:66` | partial `App/TeamReviewPage.swift:86` | none | M | 15 |
| A bot's live activity, its manager review, its Mac | `js/views/agents.js:124` | `App/BotProfile.swift:112`, `:117`, `:134` | none | M | 14 |

## Activity

| What | Web | iPhone | Mac | Size | Order |
| --- | --- | --- | --- | --- | --- |
| Today's activity, in grouped rows that lead to their chat | `js/activityrow.js`, `js/attention.js` | `Activity/ActivityHome.swift:135`, `:214` | partial `Views/Collections.swift:44` | S | 6 |
| Drafts waiting for a look | `js/drafts.js` | `Activity/ActivityHome.swift:197`, `Activity/DraftSheet.swift:8` | none | S | 16 |
| Brief and check-in cards, and writing one now | `js/briefcard.js`, `js/checkincard.js` | `Activity/ActivityHome.swift:245`, `:268` | none | M | 16 |
| Dot's own initiative | `js/initiativecard.js` | `Activity/InitiativePage.swift:7` | none | M | 16 |
| Watchers | `js/watcherspanel.js` | `Activity/InitiativePage.swift:175` | none | M | 16 |
| Watching the Mac | `js/views/watch.js:16` | `Activity/ActivityHome.swift:308` | none | M | 16 |
| Waiting until the owner steps away | `js/away.js`, `js/awaywords.js` | `Activity/AwayCard.swift:7` | none | S | 16 |
| Plugin proposals from a page | `js/views/plugins.js:140` | `Activity/PluginProposals.swift:13` | none | S | 16 |

## Routines

| What | Web | iPhone | Mac | Size | Order |
| --- | --- | --- | --- | --- | --- |
| The list, with when each runs and its next run | `js/views/schedules.js:974` | `Settings/SchedulesPages.swift:169`, `Components/RoutineRow.swift` | partial `Views/Collections.swift:76` | S | 6 |
| Turn a routine on or off | `js/views/schedules.js:1322` | `Settings/SchedulesPages.swift:169` | done `Views/Collections.swift:76` | — | — |
| Create and edit a routine: repeats, mode as a bot, failure back-off | `js/views/schedules.js:1200`, `:42`, `:180`, `:110` | `Settings/ScheduleCreatePages.swift:49`, `Settings/SchedulesPages.swift:425` | none: opens the web `Views/Collections.swift:108` | L | 7 |
| The next seven days | `js/views/schedules.js:154` | `Settings/RoutineAgendaPage.swift:93` | none | M | 7 |
| Routines that were not scheduled | not verified | `Settings/UnscheduledPage.swift:39` | none | S | 7 |
| Standing orders: everything Dot does later or on an event | `js/views/schedules.js` | `Settings/StandingOrdersPage.swift:79` | none | M | 7 |
| A routine's history | `js/views/schedules.js` | `Settings/ScheduleCreatePages.swift:269` | none | S | 7 |

## Settings

The web's settings are a nav and one page (`js/views/settings.js:186`), a catalogue of 22 tabs
(`js/settingstabs.js:12`) and a search over each tab's words (`js/settingsnav.js:126`). The phone has
the same as a sheet that opens one page (`ios/Next/Settings/SettingsRoot.swift:7`), its pages listed
at `:206` and its search at `:295`. The Mac has no settings page: every settings row below is reached
through the web interface, in five places (see the call-site table above).

| Tab | Web | iPhone | Mac | Size | Order |
| --- | --- | --- | --- | --- | --- |
| The settings themselves: nav, groups, search, breadcrumb | `js/views/settings.js:186`, `js/settingsnav.js:126`, `js/settingstabs.js:60` | `Settings/SettingsRoot.swift:7`, `:206`, `:295` | none | M | 6 |
| Access: what Dot can reach on the Mac, the iPhone and the browser | `js/views/access.js:135`, `:17` | `Settings/AccessPage.swift:8` | none | M | 6 |
| General: names, notifications, voice, message language, send key | `js/views/system.js:1821`, `:1122` | `Settings/PreferencePages.swift:86` | none | M | 6 |
| Appearance: scheme, icon, themes, fonts, the theme editor | `js/views/appearance.js:979`, `:131`, `:250`, `js/views/themeEditor.js` | `Settings/PreferencePages.swift:175`, `Settings/AppIconSection.swift:43`, `Design/ThemePalettes.swift` | none | L | 6 |
| Rules: ordered rules and the always-on safety ones | `js/views/rules.js:367`, `:130`, `:182` | `Settings/RulesPages.swift:36` | none | M | 8 |
| Memory: notes, their provenance, merge and forget, trash | `js/views/memory.js:334`, `:146` | `Settings/MemoryPages.swift:26`, `:484` | none: opens the web `Views/WorkspaceView.swift:28` | L | 8 |
| Vault: logins, cards, contacts, import, bulk delete | `js/views/vault.js:76`, `:342` | `Settings/VaultPages.swift:74`, `:406` | none | L | 8 |
| Snapshots: the switch, the shortcut, sound, flash | `js/views/snapshots.js:19` | `Settings/SnapshotsPage.swift:7` | none | S | 6 |
| Bots | `js/views/agents.js:2048` | `Agents/AgentsHome.swift:12` | none | L | 14 |
| Browser: where Dot browses, how pages look, its own Chrome | `js/views/system.js:1846`, `:1697` | `Settings/BrowserSettingsPage.swift:11` | none | M | 8 |
| Web search: engines in order, keys, a trial search | `js/views/websearch.js:19` | `Settings/WebSearchPage.swift:9` | none | S | 7 |
| Scheduled tasks | `js/views/schedules.js:1322` | `Settings/SchedulesPages.swift:169` | none | L | 7 |
| Connect apps: the catalogue, a service, its actions, sign-in | `js/views/connectors.js:328`, `:572` | `Settings/ConnectAppsSheet.swift:16` | none: opens the web `Views/WorkspaceView.swift:27` | L | 9 |
| Plugins: the gallery, filters, a plugin's proposals | `js/views/plugins.js:73`, `:99`, `:140` | partial `Settings/InstalledPluginsPage.swift:22` | none | M | 13 |
| AI services: a page per provider, its key, its models, a custom provider | `js/views/keys.js:607`, `:288`, `js/views/customProvider.js:224` | `Settings/KeysPages.swift:144`, `:173`, `:343` | none | M | 7 |
| Devices: pairing code, QR, Tailscale, paired phones, passkeys | `js/views/phone.js:247`, `:265`, `:406`, `:630` | `Settings/ConnectionPages.swift:104`, `Settings/PairingView.swift`, `Settings/PhoneHandover.swift:8` | none | M | 6 |
| Channels: iMessage pairing, access checks, what Dot sees | `js/views/channels.js:43`, `:112`, `:205` | `Settings/ChannelsPage.swift:9` | none | M | 9 |
| Hooks: new hook, its address, its secret, its calls, on/off | `js/views/hooks.js:32`, `:71`, `:130` | none: a hook is changed on the Mac `Settings/StandingOrdersPage.swift:73` | none | S | 10 |
| System: health, version, restart, emergency stop, models | `js/views/system.js:1882`, `:80`, `:142` | `Settings/SystemPages.swift:23`, `:91` | none | M | 10 |
| Problems: what needs a look, with its evidence | `js/views/repair.js:94`, `:65` | partial `Settings/SystemChecks.swift:8` | none | M | 10 |
| Diagnostics: programs, disk, pauses, the log | `js/views/diagnostics.js:77`, `:96`, `:156` | `Settings/DiagnosticsPage.swift:7`, `:24`, `:118` | none | M | 10 |
| Speed: percentiles over 24 hours, 7 days or a day | `js/views/speed.js:163`, `:238` | `Settings/AboutPages.swift:22` | none | S | 10 |
| Open source licences | `js/views/licences.js:66`, `:88` | `Settings/AboutPages.swift:231` | none | S | 10 |

## Pages outside the settings

| What | Web | iPhone | Mac | Size | Order |
| --- | --- | --- | --- | --- | --- |
| Saved outputs, with their revisions | `js/views/saved.js:23`, `js/savedviewer.js` | `Settings/SavedPages.swift:43`, `:152` | none | M | 12 |
| Every control on one page, for checking a look | `js/views/controls.js:116` | none: `App/Gallery.swift:32` is debug-only | none | S | — |

## What must move first: the faces

The bots' faces are the owner's first ask, and they are nearly ready to share. `BotFace` and
`LivingBotFace` live in the iPhone app target (`ios/Next/App/BotFace.swift:220`, `:263`), not in
`DotLook`, and they build their colours with `UIColor` (`:188`). Dot's mascot already is shared and
platform-neutral: `ios/DotLook/Sources/DotLook/MascotView.swift:12`, which the Mac package already
depends on (`desktop/Package.swift:6`).

So step 1 is: move `BotFace` and `LivingBotFace` into `DotLook`, with a platform-neutral colour in
place of `UIColor`. The Mac then has faces to draw, and the iPhone loses a duplicate of what it
already draws (`ios/Next/Components/MascotView.swift:154` is a second copy of the mascot).

## The order to build it in

1. **Move the faces into `DotLook`.** `BotFace` and `LivingBotFace` join `MascotView` there, with a
   colour type both platforms have. L.
2. **Faces in the agents list.** The Mac's agents list draws each bot's face and state, as the phone's
   does. S.
3. **Faces in the chat list.** A row's face takes the place of its symbol; the four sections and the
   unread filter bar come with it. S, then S.
4. **Dot's mascot in the workspace.** In the sidebar's foot and on a new chat, from `DotLook`. S.
5. **A face beside a bot's message.** S.
6. **A settings window, and the five tabs to open first.** The nav, groups and search of
   `SettingsRoot.swift`, then General, Access, Appearance, Snapshots and Devices. This removes six of
   the seven settings call sites. M.
7. **What Dot does by itself.** Scheduled tasks with its editor, standing orders, the agenda, web
   search and AI services. L.
8. **What Dot may do, and what it knows.** Rules, Memory, Vault and the browser's own settings. L.
9. **Connections.** Connect apps, channels, and the queue and chat search beside them. L.
10. **Maintenance.** System with its emergency stop, Problems, Diagnostics, Speed and the licences.
    M.
11. **The run page.** Steps, costs, context and details drawn natively, which closes the six
    `#/runs/<id>` call sites. Attachments, approvals and the chat's own details come with it. L.
12. **The rest of a chat.** Details, find, pins, drafts, saved outputs. M.
13. **Rarer pages.** Rewind, the chat switcher, plugins, hooks. M.
14. **Bots as pages.** The profile, the avatar and the new-bot flow. L.
15. **Teams.** A team's page, group chat and handoffs. L.
16. **Activity's own pages.** Briefs, initiative, watchers, the Mac's screen, away. M.
17. **Voice and calls.** Dictation, the recorder, a call with Dot. L.

The two call sites that stay the longest are honest ones: `#/runs/<id>` (step 11) and
`""` — the whole web interface, which the owner keeps as a way in until the last page is native.

## What this report does not cover

- The daemon's routes. Each page is backed by an API in `src/dotagent/server/routes*.py`; this page
  names none of them.
- Three rows are marked "not verified": the routines that were not scheduled, rewind's iPhone page,
  and the Mac's screen inside a chat. The code they port from was not found in the time this report
  was read for.
- Channels: the web draws iMessage only, whatever its search words say about other services.
