# Phone-only readiness: what still needs the Mac

Inventory only: the iPhone drives Dot, the Mac runs the work and keeps one small owner-local pairing and grants app.
Only the full Mac workspace and web app are retirement candidates, not the daemon or local repair.

Checked source at `387a5d8080398b8709e7fdcd6ffe19be5d97450d`; issues #1961 (web) and #1958 (phone) are historical
comparisons. Paths below refer to that revision, with `W = src/dotagent/server/static/js/` and `N = ios/Next/`.
“Exists” means a reachable equivalent purpose; “partial” includes deliberately restricted controls. “Missing” means no reachable counterpart found. This is static evidence, not a native build or device run.

A failed run can be read on the phone: the chat's end line and its Activity row show the same short reason from the Mac,
when it sends one.

Each gap below is its own entry: the status word sits on the entry's heading line and the evidence on the
line under it, with a blank line between entries, so a phone item edits only its own lines and parallel
items do not conflict in this file. The configuration census and the cross-check sweep stay tables: they
are reference lists, not per-gap status rows.

## What must come first

The frequency labels below are estimates, not measured usage. A one-time setup step is P0 if it blocks all use.

- **P0: Cold start, local pairing and recovery.** The current installer, the local code issuer, and paths to Mac privacy
  settings still need the Mac. The phone can scan or enter its address and single-use code and confirm the pairing
  (`N/Settings/PairingView.swift:30–32,77–103,127`), but [the guide](guide.md#your-first-chat-on-the-iphone) still
  starts on the Mac (`docs/guide.md:60–75`); pairing issuance/QR/list/revoke are Mac-local
  (`src/dotagent/server/phone_routes.py:38–66`). Before hiding the desktop window or removing its installer, provide a
  signed side-by-side way to install, upgrade, pair through the small Mac app, roll back and recover the engine. Keep the existing daemon,
  service, auth/device approval and local data; check the stable launcher identity on upgrades. The current artifacts
  include signed tools and the launcher, pinned requirements and wheel, and an updater with rollback
  (`docs/operations.md:41–68,83–102`; `src/dotagent/dot_app.c`). A phone cannot grant the Mac's
  [Accessibility](https://support.apple.com/en-ie/guide/mac-help/mh43185/mac) or
  [Screen Recording](https://support.apple.com/en-euro/guide/mac-help/mchld6aa7d23/mac) permission. The backend reports Mac status and missing panes
  (`src/dotagent/server/routes_system.py:835–864`); the phone’s response type decodes only service state and problem
  (`ios/DotEngine/Sources/DotEngine/Wire/DaemonAPI+System.swift:10–16`). Explain why a permission is needed and guide the
  owner to the Mac. Do not broaden access or promise existing grants will carry over.
- **P0: Ordinary use wherever it starts.** Preserve chat, live watching, owner approval, stopping and recovery on the
  phone, and keep the selected chat and its work when the link drops. A phone key deliberately limited by the daemon
  should show the limit rather than silently claim success: the daemon now answers every such refusal 403 with
  `code` `mac_only`, the sentence in `detail` and `message`, and `where` on the Mac it is done (item 3288); the phone
  showing that limit is the later Swift slice. These are exit checks.
- **P1: Daily or repeated friction.** Review Mac-only queue steering, navigation to cross-chat work, and incomplete settings
  that the owner actually needs. Treat power-user/developer settings separately from expected daily actions.
- **P2: Occasional administration or developer tools.** Keep reachable fallback or a local documented path while deciding
  whether the workflow earns a native screen. A different gesture or Mac-only window control is not a parity defect.

## Web routes

- **/runs, main.js:94** — Partial / adapted
  Next: App/Home.swift:203 HomeList; App/BotChat.swift:106 BotChatScreen gives native bot-led new/open-chat flow, not simply web composer home.

- **/runs/:id, main.js:95** — Exists
  Next: App/ChatScreen.swift:129 concrete chat; Activity/ActivityHome.swift:56 opens a run via native routing.

- **/agents and /agents/:id, main.js:96–106** — Partial profile administration
  Next: /agents redirects before rendering to /settings/agents (main.js:55–56,669–675). Native list Agents/AgentsHome.swift:12, whose rows open the bot's one profile, App/BotProfile.swift:41 (item 3647); chat App/BotChat.swift:106. App/BotProfile.swift:356–452 writes name, role, instructions and look in the one update request (item 3515), carrying effort, approvals and tools as saved. The profile's Advanced section (Agents/BotSettingsRows.swift:10) picks approvals and reasoning effort (item 3613), sending the whole record back with only that field changed; its Actions row opens the picks (Agents/BotActionsPage.swift, item 3628), All actions over a switch a row, Save always enabled with a ticked name no longer offered standing beside the daemon's refusal. The phone's bot profile no longer shows recent chats, a model row, connected apps or skills (item 3505).

- **/team (all Handoffs), main.js:107** — Web only
  Next has no standalone daily handoffs list. Settings › Agents still opens bot and group profiles.

- **/teams/:id and /teams/:id/edit, main.js:109** — Exists, platform adapted
  Next: App/GroupChat.swift:30 group chat and :175 profile load; App/Teams.swift:28 group profile, :115 members, :148 editing.

- **/watch, main.js:111** — Exists as viewer
  Next: Watch/LiveViews.swift:296,315. Browser takeover (Watch/RunLive.swift:488–534) is distinct from general Mac input.

- **/settings[/page[/id]], main.js:112–122** — Exists
  Next: Settings/SettingsRoot.swift:7,34 settings stack, :206–245 native destinations. See 22 entries below.

- **/saved, main.js:124** — Exists
  Next: Settings/SavedPages.swift:43 list, :152 viewer; reachable from SettingsRoot.swift:93,223–224.

- **/controls, main.js:125–126** — Partial (internal only)
  Next: native #if DEBUG settings row SettingsRoot.swift:135–140 -> GalleryIndex; not a production route for owners.

Nine regex records, split above at aliases and optional edit. Redirects main.js:46–65: memory, rules, system, connect,
customize, agents, diagnostics, licences, activity; schedules[/id]; customize/(plugins|connectors)[/id]; customize or
settings /skills[/id]. Queries are preserved by redirect design; /activity becomes /runs, not an active standalone
Activity web screen. Legacy /agents/:id/{orders,objectives,handoffs} and /teams/:id/{orders,objectives,handoffs} from
#1961 are no longer router patterns; don't count them. Web SettingsRoot list and id-bearing page dispatch are separate
from regular route records.

## Web settings and Dot Next

Both registries enumerate 22, not the historic 25 (#1961): W/settingstabs.js:12–40 and W/views/settings.js:24–62.

- **Access — settingstabs.js:13, views/access.js:135** — Exists / hub topology differs
  Next: Settings/AccessPage.swift:18–70; memory, rules, passwords, browser and devices, plus Apps/phone controls/status.

- **General — settingstabs.js:14, views/system.js:1821** — Partial / split
  Next: Settings/PreferencePages.swift:8 Profile, :86 General, :550 Chat with the follow-up switch and each of the six reaction choices at :581–596; Settings/VoicePage.swift / ConnectionPages.swift:291 Notifications. The old audit's monolithic card bundle is not parity evidence.

- **Appearance — settingstabs.js:15, views/settings.js:32** — Exists core theme/appearance
  Next: knobs differ, Settings/PreferencePages.swift:175. Compare actual switches; no guarantee of advanced theme editor parity.

- **Rules — settingstabs.js:16, views/settings.js:42** — Exists
  Next: Settings/RulesPages.swift:36–89 rules, free mode, saved rules.

- **Memory — settingstabs.js:17, views/settings.js:43** — Exists
  Next: Settings/MemoryPages.swift:26–112, :345/437 edit/new, :484 trash.

- **Vault — settingstabs.js:18, views/settings.js:41** — Partial by design
  Next: Settings/VaultPages.swift:74–116,161–182 reads metadata and writes forms; revealing/importing existing secrets stays on the Mac (:116).

- **Snapshots — settingstabs.js:19, views/settings.js:47** — Exists
  Next: Settings/SnapshotsPage.swift:7–18, :70; MaintenancePage.swift:114 entry.

- **Bots — settingstabs.js:20, views/settings.js:57** — Partial
  Next: Agents/AgentsHome.swift:12 + App/BotProfile.swift:41, the one profile (item 3647); native BotEditPage :356–452 edits name, role, instructions and look (item 3515), preserving effort, approvals and tools; the profile's Advanced menus (Agents/BotSettingsRows.swift:10) edit approvals and reasoning effort (item 3613), preserving everything else, and its Actions row opens the action picks (Agents/BotActionsPage.swift, item 3628).

- **Browser — settingstabs.js:21, views/system.js:1846** — Exists
  Next: Settings/BrowserSettingsPage.swift:11–25, :164; access entry AccessPage.swift:64. Sign-in opens Chrome and explicitly says to finish on the Mac (:109–114).

- **Web search — settingstabs.js:22, views/settings.js:34** — Exists
  Next: Settings/WebSearchPage.swift:9–25, :137–141.

- **Scheduled tasks — settingstabs.js:23, views/settings.js:54** — Partial / split
  Next: across Settings/SchedulesPages.swift:169/425 and SettingsRoot.swift:107–110 Standing orders, Next 7 days, etc.; every web form field is mapped against the phone below (item 3407).

- **Connect apps — settingstabs.js:25–29, views/connectors.js:328,711** — Exists / distinct control boundaries
  Next: Settings/ConnectAppsSheet.swift:16, :71–88, :567 MCP read-only, :824+ details; SettingsRoot.swift:98 and :390. Phone permissions native AccessPage.swift:114–154.

- **Plugins — settingstabs.js:30, views/plugins.js:499–507,536–564** — Partial
  Next: Settings/InstalledPluginsPage.swift opens the gallery with a large title, a round glass search button and the text field it opens, capsule filter chips (Featured, All, Installed), and one row per plugin: its name, publisher, state marks and its install, revert or remove action, which asks before installing from the pinned source and shows the Mac’s reason when it refuses. Installed lists the plugins Dot reads that are not the gallery’s under its own heading (`galleryOthers`); `galleryPlugins` and `galleryOthers` do the search and filter. Item 3614 slice 1 widened the engine's gallery read and pure rules; slice 2 built the list; slice 3 adds the plugin page pushed from its row (logo, name, publisher, marks, stars, category, description, skills, versions, actions and homepage); this is not the full web gallery or its scouting controls.

- **AI services — settingstabs.js:31, views/settings.js:33** — Exists
  Next: Settings/KeysPages.swift:144,173; SettingsRoot.swift:234–235.

- **Devices / internal id phone — settingstabs.js:32,53, views/settings.js:45** — Partial by design
  Next: Settings/ConnectionPages.swift:104,146–156 displays count/disconnects this phone locally; listing and revoking paired phones remains Mac-only. SettingsRoot.swift:102 and AccessPage.swift:59 both link it.

- **Channels — settingstabs.js:33, views/settings.js:46** — Exists core UI
  Next: Settings/ChannelsPage.swift:9–22,68.

- **System — settingstabs.js:35, views/system.js:1882–1933** — Partial / split
  Next: Settings/SystemPages.swift:23 and MaintenancePage.swift:79–120 (restart/diagnostics/programs); Mac grants are read-only in Settings/MacGrantsSection.swift; permission changes (views/system.js:637–740) stay on the Mac. AccessPage.swift:114–154 is for iPhone permissions.

- **Problems / repair — R/routes_repair, I/ProblemsPage** — Native
  Next: Settings › System › Problems in Developer mode. The book shows open problems first, with counts, dates, notes and evidence. Look now checks the record; nothing is repaired.

- **Diagnostics — settingstabs.js:37,91, views/settings.js:58** — Exists
  Next: Settings/DiagnosticsPage.swift:7 under developer MaintenancePage.swift:110–112.

- **Speed — settingstabs.js:38,91, views/settings.js:59** — Exists
  Next: Settings/AboutPages.swift:22, MaintenancePage.swift:115–117; developer nav.

- **Open source licences — settingstabs.js:39, views/settings.js:61** — Exists
  Next: Settings/AboutPages.swift:231 and MaintenancePage.swift:118.

Historical Models, Skills and Self-improvement/Harness are absent from both registries and have no dedicated web view file.
Skill URLs redirect to Plugins (main.js:64); unknown settings fall back to General and `/settings/agents/:id` opens
`/agents/:id` (views/settings.js:190–202). This does not remove all model selectors, native Usage or Skills elsewhere
(N/Settings/SettingsRoot.swift:92,111,232,238). There are 17 top-level rows, four Access children (memory, rules,
vault, browser), and Plugins under Connect apps. Repair, diagnostics and speed hide from normal navigation
and search, not direct addresses (settingstabs.js:89–96). System stays. Native Access also links Devices and Plugins.

### Scheduled tasks, field by field (item 3407)

Mapped at `6db8324e`: the web form (`W/views/schedules.js` submit) against the phone's create sheet
(`N/Settings/ScheduleCreatePages.swift`), edit sheet (`N/Settings/SchedulesPages.swift:425`) and wire models
(`E/Contract/ScheduleCreateModels.swift`, `E/Contract/SettingsModels.swift` `ScheduleCreate`/`ScheduleEdit`/
`ScheduleOptions`). The engine refuses no schedule field from a paired phone key (`POST`/`PATCH /api/schedules` are
paired routes) and `GET /api/schedules` returns the whole record, every option included; the gaps below are the
phone screen and its wire models, not the engine, except the one fixed in item 3407.

- **`name`, `goal`** — none
  Web form: create + edit · Phone: create + edit

- **`cron` / `at`** — command schedule timing stays on the Mac
  Web form: presets, custom cron, once · Phone: create + edit for task and research: presets, custom cron, once; the original instant is kept at full precision when neither date nor zone changes (item 3446)

- **`mode` (`task`/`research`)** — a legacy `chat` schedule is read-only
  Web form: create + edit · Phone: create + edit for model runs

- **`model`, `effort`** — none for model runs
  Web form: create + edit · Phone: create + edit for model runs, using one model and reasoning picker

- **`approvals`, `goal_mode`** — none (create sends `goal_mode` only as true or left out)
  Web form: create + edit · Phone: create + edit

- **`timezone`** — no override on create; edit offers a short list
  Web form: create + edit, free text with suggestions · Phone: edit: Mac default, phone zone, UTC, or the schedule’s existing zone; a zone-only edit keeps the raw cron or saved one-time input

- **`agent_id`** — none for model runs
  Web form: create + edit · Phone: create + edit for model runs; edit leaves an untouched agent ID out even if its catalog entry is missing; explicitly choosing Dot clears it

- **`watch`** — none
  Web form: create + edit, repeating only · Phone: create + edit (repeating, non-command; create sends none when none are picked, edit sends it when changed, and turning a repeat into a one-off clears it) (item 3516)

- **`enabled`** — none for switching; no create-switched-off
  Web form: edit switch, sent only when touched · Phone: list toggle (`enable`/`disable`); create always on

- **`history_runs`, `same_chat`, `stop_after_failures`, `notify`** — none
  Web form: create + edit, `null` is the configured choice · Phone: edit: shows configured values from `GET /api/status` or reports a read failure; sends only changes, `null` to inherit the Mac's setting (item 3412); create: the same four rows starting at Default, a picked choice sent and Default left out, for a once too as on the web (item 3436)

- **`speed`** — none once the engine keeps a left-out `speed` (item 3407); a phone control is not wanted, as on the web
  Web form: no control; the form resends the schedule's own · Phone: not decoded, not sent

- **`precheck`** — none
  Web form: create + edit, repeating non-command only · Phone: create + edit (repeating, non-command, one plain row as on the web; edit sends it only when changed and `null` clears it, and turning a repeat into a one-off clears it) (item 3516)

- **`command` (`command`, `cwd`, `timeout_s`)** — phone half or deliberately Mac-only: the engine accepts it from a phone key today, so this is a screen and safety decision, not an engine refusal
  Web form: edit of a command schedule (a new one is a goal's) · Phone: edit shows it read-only with its last result; an edit leaves it out and the engine keeps it

`skills`, `from_outside` and `made_by_run` are not web form fields; an edit keeps all three.

## Sidebar actions

Read the pinned web tree (511 files, including 315 JavaScript sources, seven direct Web Storage modules and 33
imports of the preference helper). The footer now has Saved, not Models; chats are one recency list, not date
buckets; unread filters rather than merely scrolling. Queue/steer is derived, not a local preference
(`W/views/run.js:823–824`; `N/App/ChatScreen.swift:975–981`).
`E/ = ios/DotEngine/Sources/DotEngine/`. Status abbreviations: E = exists, P = partial, M = missing.
Web and Next columns are relative to W and N unless otherwise indicated.

- **Open/close, swipe dismissal, resize by drag or keys, reset width** — P
  Web: shell.js:237–267; sidebar.js:395,491,2147; sidebarresize.js:72,106–119 · Next: App/Tabs.swift:16–28; App/Home.swift:45 · Remaining: back stack on phone, split on wide screens; retire docking/width, not navigation.

- **Search, clear, filter by title, message, bot or file, see all, open hit** — E
  Web: sidebar.js:468–489,2059; searchfinds.js:52,77,86–129 · Next: App/Home.swift; App/BotChat.swift (ChatFind); App/ChatScreen.swift (placeFind) · Remaining: none on the phone (item 3577): a message opens with Find in chat on its words, scrolled to it and briefly ringed; a file opens the chat at the message carrying it; a message no longer loaded opens its chat with a calm sentence.

- **Keyboard focus, arrows, Enter, Escape, compose, appearance, cycle scheme** — E
  Web: sidebar.js:2047–2108; shortcuts.js:24–57 · Next: App/KeyboardShortcuts.swift; App/Home.swift (the shell's key actions, Home's search focus and "/"); Settings/PreferencePages.swift:193–201 · Treatment: the same four keys adapted to phone navigation (item 3556): ⌘K closes the shell's sheets, goes Home (the iPad's sidebar stays) and focuses its search; ⇧⌘O opens Dot's empty new chat from anywhere (sheets closed first, selection to Dot, the empty chat pushed above Dot's chat with its composer focused; nothing created and no main chat moved until a send); ⌥⌘A opens Settings › Appearance, retargeting an open sheet; ⇧⌥⌘A cycles System → Light → Dark into `PrefKey.colorScheme` with a toast. "/" searches only on Home while its search field is unfocused, so it never steals the composer's slash; no Ctrl variants (text-editing keys on iOS); holding ⌘ on an iPad lists the four with their names. Touch is unchanged.

- **All / needs you / working / unread; sole unread jump vs list** — E
  Web: sidebar.js:605–618,2174–2182 · Next: App/Home.swift:48–55,398–413,440,634–635 · Remaining: none on the phone — the one Unread list includes asks with ordinary unread (item 3127); the web chip is ordinary-only.

- **Write to Dot; bots picker, per-bot counts, open main or empty** — E
  Web: sidebar.js:690–704 · Next: App/Home.swift (the write button, `WritePickerSheet`), App/BotChat.swift (`NewChatRequest`); E/Sync/HomeRow.swift · Treatment: Home's write button (item 3573) opens Dot on a tap, as its row does (an ask or an unread chat before its main chat); a long press (or its VoiceOver action) opens the picker: Dot first, then Home's other bots, each with its unread and working counts from the list Home already has, and **Main chat** (the main chat named outright, or the empty chat when there is none) and **New chat** (the empty chat pushed above it, as ⇧⌘O does for Dot; nothing made until a send).

- **All bots, New bot (both entries), ready-made templates** — E
  Web: sidebar.js:680–688,823–826 · Next: App/Home.swift:297,453–477,1098,1151–1153; App/Teams.swift:382 · Remaining: Home, then create from a template.

- **Open a group, group settings, start fresh (bot or group)** — E
  Web: sidebots.js:85; sidebar.js:1019–1024,1651 · Next: App/Home.swift:500,612; App/Profile.swift:134; App/BotProfile.swift:42; App/Teams.swift:52 · Remaining: profile, not a second chat; check older Mac support.

- **Open row, waiting or working item, completed delegation; retry and load older** — E
  Web: sidebar.js:289,310,331,1217,1267,1318 · Next: App/Home.swift:238–242,440; App/Live.swift:336–356,444; Activity/ActivityHome.swift:220–235 · Remaining: split across Home, scoped Chats and Activity.

- **Show more/less per section; fold working, message channel and hidden** — P
  Web: sidebar.js:85–97,520–547,561–563,599,1406,1447–1463 · Next: remembered three-row caps with Show more (N) / Show less per section on Home and the chats list (item 3572): App/Home.swift:383–460,808–835; App/Live.swift:580–635. The hidden chats fold the same way, Show more chats stands during a search and at Hidden's end, a search's Hidden row counts and opens its matches, and a full window at the Mac's 500 says only the latest stand here (item 3583): App/Live.swift:202–225,411–428,654–758 · Remaining: not a dedicated channel group.

- **Bot/group pin or unpin, hide by swipe/menu, undo, unhide, delete bot/remove group** — E
  Web: sidebar.js:935–953,988–1044 · Next: App/Home.swift:503–510,524–531,559–621,700–723,751–781 · Remaining: Dot itself is protected. Pins are local, unlike chat pins.

- **Mark bot/group read, including task-only unread** — E
  Web: sidebar.js:990,1014,1047–1060 · Next: App/Home.swift:575,608; App/BotsModel.swift (`markRead`); E/Sync/Bots.swift (`threadsToMarkRead`) · Remaining: marks each counted unread task by its own ID, even when its parent is read. An unread parent is marked separately.

- **Auto-seen while open (chat and task)** — E
  Web: sidebar.js:1146–1179 · Next: E/Sync/ListProjection.swift:203; E/Sync/ChatTasks.swift:49 · Remaining: separate open-row and open-task paths.

- **Single chat mark read/unread; copy link** — E
  Web: sidebar.js:1645–1647,1666–1686,1784–1786 · Next: App/Live.swift (ChatListView); E/Store/Supervisor.swift (applyChatReadMark); E/Wire/DaemonAPI+Push.swift (PhoneRunLink.route) · Remaining: the chat menu marks an ended chat unread, or reads its unread chat and task ends (Home and Chats use the refreshed list), and copies the web's own link (`https://<Mac>/#/runs/<latest run id>`). The phone opens a link the system gives it — that link when it reaches `open(url:)`, and the older run links (`dotnext://run/<id>`, a query after the id) — into the chat on the paired Mac; another Mac's link lands on Home saying it is for another Mac, a chat that is gone lands on Home with the resolver's failure words, and a web link read before the paired Mac is known waits for it. iOS cannot hand an https tailnet link to the app, so tapping one elsewhere opens the web app, not Dot Next.

- **Open context menu, rename, chat pin/unpin, hide/swipe, undo, unhide, delete** — E
  Web: sidebar.js:1594–1659,1715–1729,1834 · Next: App/Live.swift:195–212,224–227,288–294,480–506,555–567 · Remaining: scoped Chats. Single delete follows confirmation preference.

- **Select, select all/clear, cancel, delete selected** — E
  Web: sidebar.js:568–580,1798–1844,2047 · Next: App/Live.swift:214–223,256–261,391–423 · Remaining: protects active chats; selection limited to list scope.

- **Settings, Connect apps, Saved, watch Mac** — E for entry points
  Web: sidebar.js:707–723 · Next: App/Home.swift:291,656–665; Settings/SettingsRoot.swift:93,223; App/Profile.swift:181–202; Watch/LiveViews.swift:315 · Remaining: do not infer every subpage works.

- **Settings sidebar replaces chat list: search, group links, back** — E
  Web: sidebar.js:2148–2152; settingsnav.js:26–51,76,160–161 · Next: Settings/SettingsRoot.swift:34–43,175; App/Home.swift:66 · Remaining: searchable sheet and close.

## Browser state to review before retirement

All key names below omit the common `dot.` prefix. Counts: 79 local key families including one cleanup-only key, 5 session key families (per-run and fold suffixes count as families). Storage unavailable means page memory only (prefs.js:45–73). Also inspect the separate indexed store. E means a native equivalent, not import. Preserve unsent work first, offer preference review or reselection per browser; do not copy credentials, silently broaden permissions or resend requests with an unknown outcome.

- **Indexed outbox: pending messages, approvals, answers, stop, queue edits** — P
  Web: datacache.js:28–32; outbox.js:1–13,337 · Next: E/Outbox/Outbox.swift:19–22,88; App/Home.swift:459–463 · Treatment: distinct stores. Reconcile each pending item by identity and outcome before disabling the old client. No blind replay; an unknown outcome is not “unsent.”

- **draft.*: words, quote, ready files, picks, new chat or run** — E
  Web: composer.js:49,548–567; views/runs.js:133; views/run.js:712,2024 · Next: App/PhoneDraft.swift; App/ChatScreen.swift; App/Live.swift · Treatment: For phone words, quoted words and ready picks by chat, including a new chat’s ready files. The phone recovers them locally without sending and omits unavailable files, including those evicted from its cache. This is not an import of a browser draft or a copy of an unfinished video export.

- **rewinds: edit/retry recovery** — P
  Web: rewind.js:133–176; main.js:893 · Next: App/RewindNotes.swift; App/AppModel+Actions.swift (editFromHere,
  recoverRewinds, recoverAllRewinds); E/Sync/RewindRecovery.swift · Treatment: item 3531 slices 1-3 keep a note
  before the ask and recover its words into the chat's draft on open, by the daemon's receipt, shown by the
  `n2-recovered` fixture scene; item 3539 brings the answer's files back too, fetched as a restore fetches them
  (item 3535) and named when one cannot come back, and the note ends only once words and files are kept for good.
  Item 3578 settles every held note on launch and on return to the front, not only the open chat's: into its
  chat's draft, or a new chat's when the chat is gone or emptied, marked "Draft · …" on the chat's row, shown by
  `n2-recovered-all`. Partial only in that the web's files are kept references that cannot fail to fetch, while
  a file the phone cannot fetch or fit is left out, named once, and its note kept for a later pass.

- **home.choices (mode, model, agent, once); approvals, goalMode, speed, effort.*** — E
  Web: views/runs.js:48–68,97–99; runmodes.js:84–87; efforts.js:63–82 · Next: App/ChatSettingsRules.swift (`StandingChoices`); App/PhoneDraft.swift; App/Live.swift (`BotNewChat`) · Treatment: item 3582 keeps them as the web does — a level per model, fast mode, approvals and goal mode standing on the phone until changed, the new chat's own mode, model, choice for one message and plan first with its draft and put away once a message goes. One deviation: the web's one new chat keeps its own choices once, the phone keeps them per bot or team on the draft keys it already has, so a half-written chat with one bot never opens another bot's. The agent is the bot whose new chat it is, not a pick. Kept on the phone alone, never sent to the Mac as settings, and cleared on unpair with the drafts, as they hold a permission choice.

- **pinnedBots, models.favourites** — E
  Web: chatpins.js:5–20; modelpicker.js:17–40 · Next: App/AppModel.swift:384–385; App/ChatSettingsRules.swift:142–150 · Treatment: independent local lists. Offer an owner-controlled way to preserve ordered IDs; chat pins already live on daemon (sidebar.js:1725; E/Wire/DaemonAPI.swift:625).

- **lastChat** — E
  Web: prefs.js:7; main.js:158,681 · Next: App/LastChat.swift; App/Home.swift:139–171 · Treatment: the chat last open is kept per paired Mac as metadata and reopened on a cold launch (item 3444); a push or link wins, Home, deletion and unpairing forget it.

- **name, owner, owner.mac, names.moved, developerMode; away.read** — E
  Web: assistant.js:32–37,45–69; away.js:73–82 · Next: Settings/PreferencePages.swift:55–72,148–158; App/AppModel.swift:364–366; Activity/ActivityHome.swift:180 · Treatment: daemon truth and local mirrors; verify old names and read time transferred, not just migration marker.

- **uiLanguage, scheme, appIcon, messageStyle, mascot** — E
  Web: i18n.js:14,31; theme.js:68; appicon.js:11,152; appearance/rules.js:205; appearance/settings.js:77 · Next: Settings/PreferencePages.swift:94–107,193–211,573–577 · Treatment: reselect locally.

- **theme, themeDark, contrast, chatWidth** — P
  Web: theme.js:64–65,220–224; appearance/rules.js:129,142 · Next: Settings/PreferencePages.swift:186–224,275–291; Settings/SettingsPrefs.swift:34–39,58–72,271–299 · Treatment: a light pick and an independent dark pick (item 3552: Same as light until one is picked, kept on the phone, drawn whenever the screen is dark), system contrast, width for wide screens. No percent contrast control, so the row stays P.

- **density** — E
  Web: layout.js:11,27–31,72–95; views/appearance.js:677–683; app.css:343–349 · Next: Settings/PreferencePages.swift:207,242–252; Settings/SettingsPrefs.swift:59–61,88–104,293–313; Design/Tokens.swift:57–82; Components/Rows.swift:24,55–56,166,185–186,202,222–225,319,344–345; App/Home.swift:286,545,895,926,1416,1447; App/Live.swift:798,838; Activity/ActivityHome.swift:473,489–490,508,534–535; Agents/AgentsHome.swift:179,196–197; E/Settings/ListDensity.swift:5–43 · Treatment: the same two choices, **Comfortable** (the default, today's rows) or **Compact** (rows sit closer), kept per phone in UserDefaults and never sent to the Mac; every row stays at least 44 pt tall, and the home, the chat lists and the grouped lists follow.

- **font/size for Interface, Answers, Composer, Sidebar, Details and Code; weight for Interface, Answers, Composer and Code; smoothing, wrapCode** — P
  Web: appearance/rules.js:118,155–201 · Next: Design/TextAreas.swift:49–62; Settings/PreferencePages.swift:213–223,298–312,324–341 · Treatment: type scale, chat/list/details and code size/wrap. Combined chat and composer; no separate weights, smoothing or code font selector.

- **panelMotion, characters** — P
  Web: appearance/rules.js:149; actors.js:76–82 · Next: Design/Motion.swift:33–35; App/BotFace.swift:332–355; Components/MascotView.swift:163; Settings/PreferencePages.swift:588–593 · Treatment: the phone has its own **Moving faces** switch (item 3548, Settings › Chat, on until turned off, kept on this phone and never sent to the Mac): off holds the mascot and every bot face still, and Reduce Motion always wins. Panel motion still follows system motion with no duration switch, so the row stays P.

- **work, foldSteps, chatSteps, autoLines, workTime** — P
  Web: layout.js:8–22,43–49,102–140; appearance/settings.js:56,66 · Next: Settings/PreferencePages.swift:656–703; App/RunInspector.swift:166–178; App/AppModel.swift:447–470; Components/WorkLog.swift:90–115,341–355 · Treatment: per-chat step override exists; global modes differ. The automatic-approval and elapsed-line switches exist here since item 3541 (Settings › Chat › Messages, off by default, kept on the phone): approved lines follow theirs in every mode, as refusals already did, and a yolo step draws none. The phone differs from the web on the elapsed line: the Show all and Hide successful fold keeps its "Worked for …" header whatever the switch says, because the header reads how long the work took (item 1904) and a switch that starts off must not take it away; the switch only adds the line to a finished run in Hide all, and Zen and Show steps off never draw it. The initial-fold switch exists here since item 3575 (**Fold steps**, Settings › Chat › Messages, on until turned off as on the web, kept on the phone and never sent to the Mac): a finished run's fold and a group of steps that went through start folded while it is on and open once it is off, in every mode that shows steps; the per-chat Show steps choice still says whether steps show at all, and the owner's own tap on a fold or group stays. A stretch with a failed step still starts open in Show all and Hide successful, as before the switch. What remains is `work`: the web's steps/status/messages choice is not the phone's tool modes plus Show steps, so the row stays P.

- **notify, notify.always, push** — P
  Web: attention.js:16–20,85–116,149 · Next: Settings/ConnectionPages.swift:435–526; Push/PhonePush.swift:59–73,105–120 · Treatment: per-phone alerts; the current run is suppressed unless this phone's Tell me even in the open chat switch is on (item 3540, off by default, kept on the phone and never sent to the Mac). The web switch also covers its page and desktop tells, so the row stays P. Check delivery before retiring web subscriptions.

- **talkSettings (voice/pace/background); voiceLanguage, readAloud** — E for call settings
  Web: talksettings.js:79,95; appearance/settings.js:95–119 · Next: Data/TalkSettings.swift:90–107; Components/CallSettingsSheet.swift:21–23; Settings/SettingsPrefs.swift:203–211; Components/MessageSheet.swift:163–170 · Treatment: P for voice: app/English/Turkish dictation and manual speech, not all languages or auto-read.

- **sendKey** — E
  Web: appearance/settings.js:42–49 · Next: Settings/PreferencePages.swift:97,117–131; Settings/SettingsPrefs.swift:47–49,76–92; Components/Composer.swift:125,286,567–590; E/Sync/ChatRules.swift:413–458 · Treatment: the same two choices, **Return** or **⌘Return**, kept per phone in UserDefaults (default ⌘Return, never sent to the Mac); hardware keyboard only, so on-screen Return still breaks the line and the round button sends (items 230 and 440).

- **firstSteps, homeDay** — E
  Web: firststepslist.js:7,15–21; firststeps.js:45; appearance/settings.js:88 · Next: App/FirstSteps.swift; App/Home.swift (HomeList, FirstStepsCard); Activity/ActivityHome.swift:180,220–221; Activity/HomeDay.swift; App/Live.swift (BotNewChat); Settings/PreferencePages.swift (Chat › Messages) · Treatment: welcome and Activity, and the setup checklist on Home. The new-chat day is whole here since item 3553 (Show the day in a new chat, off by default, kept on the phone, Dot alone under the mascot greeting's gate): the now line over the composer and, under it, While you were away over the capped Today strip, read as Activity reads them. Home shows the setup checklist since item 3595 (App/FirstSteps.swift): titles only, a check on a done step, Hide kept on this phone, each step opening its page, read from `/api/assistant/first-steps` when Home appears and on the return from Settings.

- **panelSections, inspector, autoComputer, computer.size** — P
  Web: inspector.js:97,149; layout.js:52–58; appearance/settings.js:128; stagesize.js:12,111 · Next: App/RunInspector.swift:49,99–110; Watch/RunLive.swift:120–121,148 · Treatment: section order exists; mini-player, not a docked auto-open/width setting.

- **sidebar, sidebarWidth, sideFolds, sideOpened; homeFolds, agentFolds, agents.part, fold.* (including panel.*, initiative)** — M
  Web: layout.js:155–160; sidebarresize.js:5,69; sidebar.js:75,79; presence.js:94–101; views/agents.js:1356,1634; panels.js:243–251,319; initiativecard.js:108 · Next: App/Tabs.swift:16–28; App/Live.swift:336–356; App/Profile.swift:121–154 · Treatment: no same browser layout or fold map. Retire presentation state only.

Not portable: re-pair rather than transfer token (api.js:12,66; Settings/PairingView.swift:176–179). Rebuild cached chatLook, unreadChats, pageHeights, themeTokens and indexed snapshots (waiting.js:19,57; pageframe.js:28; theme.js:67; datacache.js:28–32; E/Cache/SyncCache.swift:59–80). Ignore layoutReset and old composer.choices cleanup (boot.js:20–26). Session-only opened, tokenTrying, reloadedFor, chatShown.*, panelFile.* (boot.js:96; main.js:132–135; views/run.js:1998,2178,2966) are transient, not drafts.

## Mac app: shell, installation and native workspace

`SW = desktop/Sources/DotWorkspace/`, `TA = desktop/src-tauri/`, and `UI = desktop/ui/`. The native workspace
requires macOS 26, whereas the shell supports macOS 13; a link to the web is not a native Mac implementation.
An unprefixed filename in a cell is relative to the preceding file’s directory.

- **Launch, show, focus, web fallback**
  Mac: TA/src/lib.rs:990–1031,1513–1558; TA/src/workspace.rs:37–49,115–135; TA/tauri.conf.json:37–45 · Next: N/App/DotNextApp.swift:17–25,167–171; native launch exists, no second shell needed.

- **Window lifecycle, placement and title bar**
  Mac: SW/App/WindowHost.swift:74–106; TA/src/lib.rs:710–859,1578–1607; TA/src/window_place.rs:39–104 · Next: OS-specific; N/App/Tabs.swift:8–36 adapts to phone navigation, not AppKit window geometry.

- **Tray state, count and update progress**
  Mac: TA/src/lib.rs:575–600,661–707,1113–1150 · Next: Platform substitutes: N/App/Home.swift:48–57,388–422; N/Push/PhonePush.swift:59–72,133–145,320–350 and ios/NextLiveActivity/NextLiveActivity.swift:7–33.

- **Tray commands, global new-chat hotkey**
  Mac: TA/src/lib.rs:1009–1031,1383–1469,1561–1570 · Next: N/App/Live.swift:720–770,820–889 in-app New; no matching system-wide shortcut in native app (N/App/TakePhoneBackIntent.swift:24–55 is a different action).

- **In-window keyboard commands**
  Mac: SW/Views/WorkspaceView.swift:17–42; SW/Views/Composer.swift:75–106 · Next: Partial: N/Components/Composer.swift:53 supports the send shortcut and N/App/KeyboardShortcuts.swift the web's four keys (item 3556); the Mac window's other shortcuts stay Mac-only.

- **Start at Mac login, desktop language**
  Mac: TA/src/lib.rs:1086–1138,1418–1424; TA/src/login_item.rs:33–85 · Next: N/Settings/MaintenancePage.swift:101–108 and DesktopAppSection.swift:22–69 manage Mac preferences; N/Settings/PreferencePages.swift:94–110 controls phone language.

- **Down screen, reconnect, draft transfer**
  Mac: TA/src/lib.rs:432–462,515–555,1113–1193; UI/down.js:5–43; SW/App/WindowHost.swift:50–71,108–115 · Next: N/Settings/ConnectionPages.swift:18–65,201–240 diagnostics; N/App/Live.swift:49–85 cached/reconnecting; N/App/AppModel.swift:1223–1231 persists local draft. Does not install a stopped daemon.

- **Routing to run/chat/settings**
  Mac: SW/App/WindowHost.swift:120–134; SW/Views/WorkspaceView.swift:23–30; TA/src/lib.rs:1011–1027 · Next: N/Info.plist:26–36, N/App/AppModel.swift:569–600, N/App/Home.swift:90–114; phone takes real incoming links. Mac's internal hash handoff is not an external scheme.

- **Link opener and dictation permissions**
  Mac: TA/src/lib.rs:710–717,763–804,886–953; SW/Views/Answer.swift:70–77 · Next: N/Components/AnswerLinks.swift:15–34,111–124; N/Components/ShownPageCard.swift:114,150–170; N/Data/VoiceInput.swift:76–102,115–188. Phone opens links and displayed pages natively; browser choices differ.

- **Notifications**
  Mac: TA/src/lib.rs:73–81,1513–1516; TA/capabilities/default.json:6–10 · Next: N/Push/PhonePush.swift:13–72,133–158; N/Settings/ConnectionPages.swift:289 onward. Phone uses native notifications.

- **First-run Mac installer and provider setup**
  Mac: UI/installer.html:22–70; UI/installer.js:83–318; TA/src/installer.rs:540–592,1988–2045,2328–2352 · Next: Host-only local installation. N/Settings/PairingView.swift:30–51,77–121,132–147 and KeysPages.swift:144–173,298–331 offer pairing and post-pair choices, not installation.

- **Signed updater and engine rollback**
  Mac: TA/src/lib.rs:1113–1204,1253–1377,1478–1493; TA/src/installer.rs:2354–2370,2456–2516 · Next: No in-app twin in N/Settings/MaintenancePage.swift:87–108,187–210 or N/README.md:110; let the host retain supported updates and recovery.

- **Workspace sidebar, search and pagination**
  Mac: SW/Views/Sidebar.swift:10–16,27–65,117–139; SW/Store/Workspace.swift:93–135 · Next: N/App/Live.swift:302–312,335–385,618–627; N/App/Home.swift:398–422; N/App/AppModel.swift:764–772. Exists, grouping differs.

- **Pin, rename, hide, delete, reopen chat**
  Mac: SW/Views/Sidebar.swift:76–108 · Next: N/App/Live.swift:195–228,256–295. Exists with bulk actions and undo.

- **New chat with Dot, bot or group; model, mode, plan, starter prompts**
  Mac: SW/Views/Composer.swift:10–49,132–150,203–229; SW/Views/Collections.swift:134–180 · Next: N/App/Live.swift:720–774,820–889; GroupChat.swift:145–167; ChatSettingsSheet.swift:110–132; Welcome.swift:65–83,114–134. Platform adapted.

- **Composer, attach/remove, stop/queue/steer**
  Mac: SW/Views/Composer.swift:72–129,165–201; SW/Store/Files.swift:21–35, Workspace.swift:143–169 · Next: N/Components/Composer.swift:182–196,415–424; ComposerMedia.swift:277–317; N/App/ChatScreen.swift:956–994,1018–1028. Picker, share, camera, scan and paste replace Finder drag/drop.

- **Resume/remove or steer an already queued message into current task**
  Mac: SW/Views/ChatView.swift:151–170 · Next: N/App/ChatSheets.swift. While the chat is live and a task is working there, **Add to current task** sends to the task at work when the Mac handles the request. The phone never saves this action for later or retries it. If the Mac refuses it because no task is at work, the message stays queued. **Stop task and send now** stops any task at work and starts the queued message next; resume and remove are still available.

- **Working line, steps, previous messages, latest jump**
  Mac: SW/Views/ChatView.swift:14–47,53–91,135–146 · Next: N/App/ChatScreen.swift:138,233–239,453–465,514–527,646–681; N/Components/WorkLineView.swift:123–178. Exists.

- **Task details, Stop all, own-run history**
  Mac: SW/Views/ChatView.swift:65–72,173–225 · Next: Stop all stays in ChatScreen. In **This chat**, **Task history** shows the chat’s own loaded runs, newest first; older pages use the existing history read. Earlier selections show their own task, cost and recap, and any recorded helpers in the phone’s view. Changes compare against the Mac’s current files. Undo, writing a recap and stopping background work stay on the newest selection.

- **Approvals, questions, handoff; protected actions via full view**
  Mac: SW/Views/AskPanel.swift:4–7,28–63,69–96; SW/Views/ChatView.swift:31–47 · Next: N/Components/AskDock.swift:180,287–356,415–425,568–585; N/App/ChatScreen.swift:300–315. Exists; protected Mac actions are web handoffs.

- **Transcript, work and rich cards**
  Mac: SW/Views/Answer.swift:25–77; MessageRow.swift:15–99; ChartCard.swift:14–41 · Next: N/App/ChatScreen.swift:701–781; N/Components/Transcript.swift:115–167,312–407, AnswerFiles.swift:62–113, ChatGallery.swift:341–389. Rich types often run natively on phone; some Mac types hand off.

- **Activity / work list**
  Mac: SW/Views/Collections.swift:7–27,35–76; SW/Views/Sidebar.swift:33–37 · Next: N/App/BotProfile.swift:111–129; N/Activity/ActivityHome.swift:29–61,135–188,329–345. Exists under the bot rather than a fixed top-level tab.

- **Routines list, toggle, open chat; edit in full view**
  Mac: SW/Views/Collections.swift:83–128 · Next: N/Settings/RoutineAgendaPage.swift:93–147, SchedulesPages.swift:230–246,281–302,383–406, ScheduleCreatePages.swift:49–112,269–312. Native editing exists; agenda itself is read-only.

- **Bot/group list, open/start/manage**
  Mac: SW/Views/Collections.swift:134–180 · Next: N/Agents/AgentsHome.swift:29–59; N/App/BotProfile.swift:41; N/App/Teams.swift:148–246,257–335. Exists; Mac Manage hands off.

- **Open full view, Settings, Connect apps, Memory**
  Mac: SW/Views/WorkspaceView.swift:23–30; SW/App/WindowHost.swift:120–134 · Next: N/Settings/SettingsRoot.swift:98–122,216–230; ConnectAppsSheet.swift:16–69; MemoryPages.swift:26–52. WebSettingsPage.swift is declared but has no shipped call site; do not rely on it as fallback.

- **Draft retention, recovery, retry/take back**
  Mac: SW/Store/Workspace.swift:79–91,93–129,183–185; SW/Views/WorkspaceView.swift:74–116 · Next: N/App/AppModel.swift:303–332,860–878,1223–1231; ChatScreen.swift:385–397,1498–1512. Exists through a different recovery flow.

## Local setup, operations and configuration

Paths: `P = src/dotagent/`, `R = src/dotagent/server/`, `I = ios/Next/Settings/`, `A = ios/Next/App/`, `D = ios/DotEngine/Sources/DotEngine/`; `FW/X` is `D/Wire/DaemonAPI+X.swift`. P/R files are `.py` and I/A files are `.swift` unless stated.

### Setup and operations

- **Mac installation** — Missing first-install flow by design
  Operation: packaged app on macOS 15.2+, source checkout with prerequisites and uv run dotx setup, or package then dotx setup (docs/index.md:3–25, docs/operations.md:214). P/cli:257–277 and P/cli_setup:238–277 cover model selection, key input, embedding readiness, optional service install and checks. · Evidence: A/DotNextApp:286–296, I/PairingView:30–36 start with a Mac to pair. **Exists after pairing:** I/KeysPages:144,302,316,330, FW/Keys:10–24, R/routes_keys:145–198; FW/Settings:43–44, R/routes_system:473–490 support provider management and default model on the Mac; the phone's bot profile shows no model row (item 3505). · Recommendation: P0: a brief unpaired checklist explains installing on Mac, model, service and network. No remote install or unauthenticated configuration.

- **First connection** — Exists
  Operation: docs/index.md:40–44. R/routes_phone:68–145 distinguishes private network setup, pending server.reach at next restart, ordinary address QR and **existing pairing QR**. R/phone_routes:33,38–55,347–348 distinguishes pair exchange, Mac-issued codes and paired-only setup. · Evidence: I/PairingView:32–150,158–206 manual host/code, QR and URL entry plus connection errors; A/AppModel:581–630; D/Pairing/Pairing.swift:114–140; D/Wire/DaemonAPI.swift:645–647. I/ConnectionPages:182–188 reads setup; no pre-pair setup mutations. No standalone CLI pairing command identified. · Recommendation: P0: reuse existing Mac QR/code, distinguish an expired code from an unreachable host or a pending restart. Preserve local owner issuance. Item 3123 gives each pairing failure its own sentence on the phone and keeps issuance in the small Mac pairing app; a CLI may remain a recovery tool.

- **Paired phone list and revocation** — Partial, intentional boundary
  Operation: R/routes_phone:189–218; R/phone_routes:38–41. · Evidence: I/ConnectionPages:145–157 and A/AppModel:633–676 forget local credentials and local data; this is not server-side removal. · Recommendation: P0: name local disconnect clearly and point to Devices on Mac for revocation.

- **Foreground daemon, signed-in opening, URL** — Missing install/remove, Mac-only
  Operation: P/cli_daemon:270,281,287. Service install with optional launcher, status, restart, permissions, uninstall: P/cli:791–819; P/cli_daemon:442–475,645 installs service plus watchdog and removes locally. · Evidence: I/DesktopAppSection:26–37, FW/Safety:34–43, R/routes_desktop_app:35–38 are login and menu settings only. I/SettingsRoot:212–244 exposes no equivalent install/uninstall. · Recommendation: P0: guide to the Mac if service is missing or not responsible. A disconnected phone cannot start a dead daemon via that daemon.

- **Service status** — Native, read-only
  Operation: **Health and version › Mac service** (item 3425) reads `GET /api/system/service` (item 3377) on open
  and refresh: installation, whether the service owns this Dot, job and last exit, watchdog and pending restart.
  Unknown shows the Mac’s reason; an older Mac without the route omits only this section. Install or repair on the Mac.

- **Restart now vs when idle** — Native
  Operation: the CLI and the paired phone can ask for either. · Evidence: I/SystemChecks and I/SystemDeferredRestart in Health and version (Developer mode). Restart Dot confirms and checks uptime. Restart when idle confirms, calls the existing item 3367 route, and shows a pending request without asking again. · Recommendation: Waiting is not proof of a restart. No generic command runner, and no restart from a disconnected phone. Resume after interruption is separate.

- **Mac grants** — Read-only on the phone
  Operation: P/cli:306–307, P/cli_desktop:54–85 desktop check/setup applies to foreground program; P/cli_daemon:605–643 service permissions applies to service. P/desktop/perms:48–56,101–134 checks Accessibility, posting inputs and Screen Recording, with two settings panes. R/routes_system:835–864 GET/POST /desktop/permissions and POST /desktop/permissions/open; R/phone_routes:138,310–311. · Evidence: Health and version › Health checks shares the existing paired GET with the restart row. It shows Accessibility, posting input events and Screen Recording, the responsible program’s name and when this iPhone read them. Recheck reads again. Fields the Mac did not report are unknown, not missing. · Recommendation: Switch on missing grants in System Settings on the Mac. The phone neither prompts for access nor opens a settings pane.

- **Program/pin freshness** — Read-only freshness on the phone (item 3394); engine read and fresh check exist (item 3406), their phone screen pending
  Operation: P/cli_doctor dotx updates checks, does not install. P/updates/service check_all; P/defaults.toml [updates] auto, time, skip. Separately, docs/daemon.md covers app-managed update, idle restart, ownership limits and conditional rollback. · Evidence: I/MaintenancePage, D/Contract/MaintenanceModels.swift and R/routes_updates (`GET /api/updates`; the restart note reads `GET /api/status`'s `restart_pending`, item 3495) label Dot version (with pending restart) and Dot Next version with developer mode on (off, the restart note moves to the updater row), Program updater (schedule, last check age and waiting newer programs) and Pinned packages separately, and state that updates are installed on the Mac only. `GET /api/updates` (paired-phone read) answers, from the stored updater state, each program's and pinned package's installed/pinned and newest known version, when they were last checked, whether a change is pending, the doctor's rows, and the updater's policy (auto, its time, skipped ones) read only, with the program pins, the updater schedule and the app's own version as separate fields and the Mac handoff naming what the owner does on the Mac; no check yet or an unreadable state is answered typed. `POST /api/updates/check` (paired) runs the same fresh check `dotx updates` runs, through shared code, installs nothing and writes nothing, and answers the same view. The phone reads `GET /api/updates` for Maintenance's updater and pin rows (item 3495); it does not call the check yet. No package installer, rollback or updater policy editor on the phone. · Recommendation: P1: show the item 3406 read and its fresh check on the phone (the lead's iPhone part): version, check age, pending change, supported update path and Mac handoff. Do not equate program pins, updater schedule or app version. Keep install, rollback and updater policy edits Mac-local: none from the phone in this item.

- **Doctor** — Quick failures on Devices (item 3393); quick and full on the phone (items 3402, 3431)
  Operation: P/cli_doctor:46–61, P/doctor:1034–1056,1060–1147. R/routes_system:814–822 GET /doctor runs quick checks plus omitted tool rows. · Evidence: Devices (I/ConnectionPages) shows only quick failures and warnings, with their check time, Recheck and all-pass or unreachable states. Health checks reads quick rows and the last full result separately. A confirmed full check opens a browser on the Mac; a lost reply reads back without starting it again. The Mac forgets the result after a daemon restart. Older engines keep the quick checklist. · Recommendation: Done for the quick failures near setup (item 3393) and the full check (items 3402, 3431).

- **Health and repair** — Exists for read-only summary (item 3395)
  Operation: P/cli_health:20–26 rolling 24-hour report vs a liveness probe; docs/daemon.md nightly reporting and canary. · Evidence: `GET /api/diagnostics/health` (paired-phone read, reusing the 24-hour `dotx health` computation) and I/DiagnosticsPage lead with the rolling 24-hour health summary, when it was read and one concrete next step for the worst finding, above Processes, Disk, Pauses and Logs. I/ProblemsPage shows the problem book and runs a manual check through R/routes_repair; it explains refusals and keeps the displayed book on failure. Emergency stop release is separate. · Recommendation: Done for the read-only 24-hour summary and next step (item 3395). No automatic repair.

- **Backup and recovery** — Settings › Backups (item 3414)
  Operation: P/cli_backup:37,54, P/cli_prune:180–185, docs/configuration.md:152–158. Backup now/list, prune preview/apply and manual restoration; no dotx restore observed. · Evidence: Settings › Backups reads `GET /api/system/backups` (item 3389). The paired phone shows the last confirmed backup time, total kept, up to ten copies newest first (name, time and size) and the Mac's recovery directions. No copies yet and an unreadable folder are separate answers. · Recommendation: Read-only on the phone. Making a copy, pruning and restoring stay on the Mac.


### Config coverage

Source census: 397 explicit default assignments in P/defaults.toml, cross-checked against the typed model including P/config.py:1593–1632,1854–1863. 45 names match typed edits in P/config_edit.py:57–86; the remaining 352 are grouped below. The two empty tables, policy.spend and providers.custom, are not extra assignments. Provider numbers below refer to the sections at the cited lines. These are configuration slots, **not 352 missing features**. A raw TOML-only override may also have a per-task or in-memory counterpart, or a separately stored UI setting. Retired/ignored compatibility keys (P/config.py:1721–1820) excluded. Use a typed allowlist for a few useful settings, not a phone TOML or secret editor.

#### Typed edit surface: all 45 names

| Group | P/config_edit.py line | Typed keys |
|---|---:|---|
| agent | 57 | resume |
| assistant | 58 | name, owner, developer_mode |
| channels | 59 | imessage, progress |
| browser | 60 | mode, raise_window, remote_input, debug_port, enabled, profile, fit_window, viewport_width, viewport_height, appearance, zoom |
| builtin_mcp | 73 | web_research |
| desktop_app | 74 | start_at_login, language |
| judge | 75 | provider |
| voice | 76 | live |
| memory | 77 | embed_enabled |
| models | 78 | main |
| phone | 79 | take |
| policy | 80 | free |
| recon | 81 | runs_add_scopes |
| reactions | 82 | follow_ups, good, love, wrong, again, explain, hold |
| server | 83 | reach, keep_awake |
| shell | 84 | sandbox |
| snapshots | 85 | enabled, app_text, sound, animations, flash, open_dot, double_tap |
| web | 86 | search_order |

#### Phone coverage of typed edits

| Setting groups | Evidence and limits |
|---|---|
| models.main, server.reach, desktop_app | See setup rows above. Reach is a specific Mac network setup write, not a phone host allowlist editor. |
| server.keep_awake | R/routes_phone:147–156 and I/ConnectionPages:171,265–267: while charging, distinct from daemon.keep_awake and desktop.keep_awake. |
| agent.resume, assistant | R/routes_system:492–499, I/MaintenancePage:166–173 safe/off. R/routes_assistant:44–51, I/PreferencePages:68,138–153 names and developer mode. |
| browser, snapshots | R/routes_browser:151–162,185–262, FW/BrowserSettings:82–111, I/BrowserSettingsPage:71–85,127,150–157 profile, browser choice, port and appearance. R/routes_snapshots:56, I/SnapshotsPage:25–36,56. |
| web.search_order, phone.take | R/routes_websearch:188, I/WebSearchPage:142. R/routes_phone_lease:145–166, I/PhoneHandover:131; respect existing proof checks. |
| policy.free, recon.runs_add_scopes, shell.sandbox, judge.provider | R/routes_system:535–585,604–610,513–525,629–640; I/FreeModeSheet:83 and I/RulesPages:157,166,176,187. Some changes are directional; sandbox or judge off is not equivalent to turning it on from the phone. |
| channels | R/routes_channels:49–60, I/ChannelsPage:73,78: progress; R/phone_routes:42–45 restricts setup/switch of imessage to Mac. |
| reactions | I/PreferencePages:581–596, FW/Settings:107–115, R/phone_routes:197,361: the phone can change the follow-up switch and all six after-task choices. The choices are disabled while follow-ups are off. Limits and active task behavior are unchanged. |
| memory.embed_enabled | R/routes_data (`GET\|PUT /api/memories/embeddings`), FW/SettingsDetail, I/MemoryPages: switch with words-only fallback and restart notice (item 3398); P/cli_setup:178–190 also disables at setup when local Ollama lacks the model. |
| voice.live, builtin_mcp.web_research | R/routes_talk:91–96, R/phone_routes:66 Mac-only; I/VoicePage:9–32 preference is different. Item 3397 adds the built-in `web-research` toggle in I/ConnectAppsSheet and FW/Connect (`PUT /api/mcp/servers/{name}/switch`, R/routes_mcp:905–943). |

#### File-configured default keys without a matching typed single-setting editor

| Group | P/defaults.toml lines | Exact keys |
|---|---:|---|
| (root) | 24 | mcp |
| server | 40–49 | host, port |
| daemon | 58–59 | keep_awake, keep_awake_after_s |
| store | 65–79 | retention_days, backup_every_hours, backup_dir, backup_keep_hourly, backup_keep_days, min_free_gb |
| models | 91–104 | search, effort, helpers, standby, helper_cooldown_s |
| provider 1 | 107–117 | base_url, api_key_env, num_ctx, num_ctx_cloud, keep_alive, connect_timeout_s, read_timeout_s, attempts, max_concurrent |
| provider 2 | 120–128 | base_url, api_key_env, organization_env, project_env, wire, connect_timeout_s, read_timeout_s, attempts, max_concurrent |
| provider 3 | 134–143 | base_url, api_key_env, image_model, image_base_url, connect_timeout_s, read_timeout_s, attempts, max_concurrent |
| provider 4 | 152–159 | base_url, credentials_file, project, user_agent, connect_timeout_s, read_timeout_s, attempts, max_concurrent |
| provider 5 | 165–173 | command, start_timeout_s, idle_stop_s, models_ttl_s, silence_s |
| provider 6 | 180–200 | command, silence_s, continue_cut, renew_tokens, seed_tail_tokens, seed_owner_tokens, summary_rewrite_tokens, run_ceiling_tokens |
| provider 7 | 203–210 | base_url, api_key_env, route_overrides, connect_timeout_s, read_timeout_s, attempts, max_concurrent |
| provider 8 | 214–219 | base_url, api_key_env, connect_timeout_s, read_timeout_s, attempts, max_concurrent |
| provider 9 | 224–237 | base_url, api_key_env, routing, models_ttl_s, connect_timeout_s, read_timeout_s, attempts, max_concurrent |
| judge | 278–285 | api_key_env, base_url, model, timeout_s, public_action_threshold, target_threshold, second_opinion, items_per_request |
| agent | 294–492 | goal_mode, goal_patience, run_max_minutes, run_max_tokens, consult_max_per_run, max_hops, fan_out, tool_output_chars, context_elide_share, context_summarise_share, plan_each_turn, keep_recent_tool_results, keep_recent_screenshots, stall_escalation, stall_limit, failure_streak, revisit_window, checkpoint_steps, busy_parallel, first_words, work_words, chat_titles, pinned_instructions, chat_tasks, finish_nudges, questions, parallel_tools, model_call_timeout_s, connection_check_s, model_wait_s, quota_wait_s, max_concurrent_runs, scaffold, tiers, profile_min_calls, weak_refusal_share, reminder_every, steer_single_actions, tool_surface, prompt, mcp_purposes, verify_answer_paths, resume_within_s, skill_rest_days, undo_max_file_bytes, undo_max_run_bytes, undo_keep_days, step_router, step_router_threshold, work_order_review_timeout_hours |
| policy | 499–631 | preset, approvals, yolo_taint_check, approval_timeout_s, unanswered, parked_hours, permit_hours, protected_paths, sealed_paths, code_sources |
| policy.pace | 649–653 | public_per_hour, public_per_day, social_per_hour, social_per_day, public_spacing_s |
| shell | 658–683 | pass_env, login_env_timeout_s, default_timeout_s, max_timeout_s, terminal_sessions, terminal_idle_s, sandbox_unattended |
| web | 694–721 | search_backend, searxng_url, provider-specific search switch (exact key at line 707), search_spacing_s, fetch_timeout_s, fetch_max_bytes, fetch_chars, pdf_max_bytes, allow_private_hosts, user_agent |
| web.crawl | 726–738 | max_pages, max_depth, concurrency, per_host_spacing_s, render, robots, page_max_chars |
| browser | 749–838 | attach_timeout_s, channel, headless, navigation_timeout_s, action_timeout_s, snapshot_max_chars, viewport_margin_px, settle_quiet_ms, settle_max_ms, navigation_attempts, navigation_backoff_ms, max_tabs, tab_idle_s, keep_tabs_after_run_s, background_tab_idle_s, idle_close_s, download_max_mb, download_quota_mb, screenshot_quality, max_batch_steps, job_replay, read_text_chars, allowed_hosts, blocked_hosts, decline_cookie_banners |
| desktop | 841–903 | enabled, screenshot_max_edge, jpeg_quality, settle_quiet_ms, settle_ms, failsafe_corner, ax_timeout_s, ax_budget_s, ax_max_nodes, ax_max_depth, snapshot_max_chars, capture_timeout_s, paste_settle_ms, paste_threshold_chars, keep_awake, keep_awake_s, max_batch_steps, read_screen_text, give_front_back, show_pointer, input_only_when_away, away_after_s, away_wait_s, background_driver, background_driver_path, launch_timeout_s, activate_timeout_s, osascript_timeout_s |
| snapshots | 943 | double_tap_ms |
| channels | 964–972 | language, answer_words, links |
| reactions | 983–985 | follow_ups_per_hour, hold_minutes |
| recap | 1002–1004 | enabled, first_after_steps, every_steps |
| memory | 1011–1059 | embed_provider, embed_model, start_recall_s, inject_tokens, candidate_pool, min_similarity, inject_min_similarity, similar_threshold, max_chars, rest_days, use_half_life_days, score_days, score_min_uses, forget_after_days, trash_days |
| eval.weekly_token_cap | 1063–1064 | one specific provider entry and default |
| scheduler | 1069–1105 | timezone, tick_s, min_interval_s, misfire_grace_s, catch_up_s, max_schedules, history_runs, history_chars, same_chat, stop_after_failures, notify, watch_look_every |
| watchers | 1110–1120 | enabled, tick_s, tells_per_hour, runs_per_hour, judged_per_look |
| initiative | 1126–1156 | idle_minutes, gap_minutes, look_every_hours, attempts, runs_per_day, approvals, peak_hours_utc, retry_under_tokens, review_every_days |
| skills | 1163–1172 | dirs, elsewhere, listed, builtin, min_similarity |
| plugins | 1179 | dirs |
| repair | 1187–1188 | time, least_seen |
| health | 1198–1199 | report_time, canary |
| pr_review | 1211–1220 | enabled, repo, interval_minutes, provider launcher selector (:1214), model, effort, session_minutes, full_rounds, max_rounds, max_failed_tries |
| apns | 1227–1230 | key_path, key_id, team_id, topic |
| notify | 1239 | push_hosts |
| scout | 1253–1257 | time, leads_per_night, updates_per_night, minutes, review_timeout_s |
| recon | 1265–1284 | owned_hosts, scopes, scope_platforms |
| voice | 1304–1307 | language, model, idle_minutes, most_minutes |
| phone | 1316–1334 | enabled, wda_urls, udid, runner_bundle, check_every_s, notify_after_s, request_timeout_s, take_wait_s, idle_s, lease_minutes, max_batch_steps, settle_ms |
| code | 1342–1355 | enabled, max_seconds, max_mb, output_chars, max_calls, result_chars |
| code_review | 1367–1374 | model, effort, fallback, fallback_effort, high_risk, small_model, small_max_lines, max_minutes |
| updates | 1384–1386 | auto, time, skip |

#### Dynamic tables and nested records

| Path | P/config.py lines | Nested fields |
|---|---:|---|
| `policy.spend.<site>` | 615–620 | per_purchase, per_day |
| `provider 9 routing.<model>` | 305–315 | sort, order, only, ignore, allow_fallbacks, quantizations, max_price |
| `provider 9 routing.<model>.max_price` | 298–302 | prompt, completion |
| `mcp[]` | 1094–1129 | name, command, args, env, url, headers, transport, oauth, allow, enabled, startup_timeout_s, call_timeout_s, cwd, description, owner_client, client_metadata_url |
| `mcp[].owner_client` | 1068–1082 | client_id, client_secret, scopes, authorize_params, issuer |
| `recon.scopes[]` | 1358–1370 | program, hosts, url, note, source_run |
| `providers.custom.<name>` | 390–408 | base_url, protocol, api_key_env, headers, models, list_models, connect_timeout_s, read_timeout_s, attempts, max_concurrent |
| `providers.custom.<name>.models[]` | 368–379 | id, tools, vision, thinking, efforts, max_output |

Open maps: provider 7 route overrides by model (P/config.py:209), provider 9 routing by model (:325), agent.tiers by model (:579), policy.spend by site (:652), eval.weekly_token_cap by provider (:1570; the file ships one explicit provider entry and default). Headers, env and authorize_params are user-keyed maps. Only schema names were read.

Exceptions: providers.custom has a special editor P/config_edit.py:543–575; R/routes_providers:60–78,192,221 and R/phone_routes:53–66 place creation/removal on Mac, covering base_url, protocol, headers, models, list_models, not arbitrary api_key_env or timeout/retry/concurrency tuning. Manual mcp entries are distinct from connected entries: R/routes_mcp:649,780,819–854, I/ConnectAppsSheet:542,569, FW/Connect:85–113. A connected catalog action is not a general file editor.

## Dot Next cross-check

The independent phone sweep searched 309 non-test Swift files, then read 86 pinned files including selected tests.

| Phone journey | Current evidence and boundary |
|---|---|
| First run and self-service | N/App/DotNextApp.swift:116–122,167–171,287–297 and N/Settings/PairingView.swift:30–59,77–150: ordinary release uses the pairing flow, not debug scenes. N/Settings/ConnectionPages.swift:18–64,117–188,213–238 shows diagnosis. N/App/AppModel.swift:633–676 clears local pairing, cache and outbox on forget; it is not host revocation. |
| Stop the whole daemon | Dot Pair’s **Stop all** calls the engine on this Mac after one confirmation and a fresh check that the local service holds this installation’s key, without a phone or the web shell (item 3473). A failed or unconfirmed call displays an error. The phone’s stop status/release and per-run Stop are separate. Verify the local control on an installed Mac before retiring the web shell. |
| Switch chats and find work | N/App/Home.swift:397–481,495–537,631–648 and E/Sync/HomeRow.swift:45–65: native All is still bot-led, filters show threads, and a bot opens an ask/unread before main or empty. N/App/Profile.swift:139–156 and N/Components/ChatSwitcher.swift:235–257 share the chat list, the Chats entry standing on a pushed task and a helper's chat too and choosing there going back to the owner's screen (item 3596). Helpers, Tasks and Chats remain separate (N/Components/Composer.swift:1014–1030; N/App/ChatScreen.swift:1251–1283). |
| Push, links, Activity | N/App/Home.swift:90–115 and N/App/AppModel+Activity.swift:8–30 share root-first run routing and display failure/retry. N/App/BotProfile.swift:111–129 opens Activity in normal use; N/App/DotNextApp.swift:48–55,167–171 declares and opens Activity separately from the normal release shell. |
| Send, attachments and journal | N/App/ChatScreen.swift:820–862,926–981,1026 and N/Components/ChatGallery.swift:241–320 cover keyboard/voice-assisted chat and file actions. N/App/RunInspector.swift:269–301 enables undo only when the journal entry is ready. Library in a profile points at the latest chat (N/App/Profile.swift:105–117), not a whole-Mac file manager. |
| Browser, Mac watch and sign-in | N/App/Profile.swift:178–202 and N/Watch/RunLive.swift:488–534: watch the Mac, or take control of an active live browser, not general remote desktop input. Browser sign-in finishes on the phone (item 3496): Settings › Browser casts the sign-in window full-screen. |
| Accounts and safety | N/Settings/ConnectAppsSheet.swift supports catalogue authorization, disconnect and tighter read-only limits, and adding a remote https server by address behind Face ID (item 3511: one-use daemon challenge bound to the name and address, signed by the phone's registered key; commands, typed keys/clients and non-https or local/private addresses stay Mac-only). N/Settings/RulesPages.swift:96–124 does not loosen sandbox/checker; N/Settings/VaultPages.swift:70–74,162–185 edits without revealing existing secrets. |
| Schedules and watchers | N/Settings/SchedulesPages.swift:236–261,384–403 supports schedules; :446,524–533 leaves some command/chat editing Mac-bound. N/Activity/InitiativePage.swift:176–341 and N/Activity/WatcherForm.swift:7–196 add, edit and delete (after a confirmation) a watcher with every field (item 3443). |
| No general web fallback | N/Settings/WebSettingsPage.swift:14,46 has no reachable caller in the Swift scan. Shown actions resolve native SettingsSheet (N/Components/ShownActionCard.swift:106–117). Replace stale “on your Mac” guidance where the destination will go away (N/Settings/SettingsKit.swift:134–139; N/Activity/ActivityHome.swift:70). |

Existing starting points for fixture checks, not run: `ios/DotEngine/Tests/DotEngineTests/{HomeRow,RunOpening,UnreadLanes}Tests.swift`
and `N/UITests/{Settings,ReachSettings,WatchLive,BotsLive,FilePreview}UITests.swift`. Later verify fresh install, upgrade,
Mac sleep/wake, denial and retry, outage recovery, outbox safety, and rollback on a clean test Mac and iPhone.

## Which Mac pairing app to keep

These are current source measurements, not bundle size or startup benchmarks. The three options share 36,354 tracked
bytes in `src/dotagent/server/{pairing,phone_routes,routes_phone}.py`.

| Option | Current evidence and startup prerequisite | Recommendation |
|---|---|---|
| Trim the signed shell to one pairing/grants window | Seven shipped Rust files: 229,418 tracked bytes (installer embedded: 108,510); current local installer/down web UI: seven files, 768 lines. TA/src/lib.rs:1520–1558 has local startup; UI/down.html:27–32 has start guidance. Serve only the narrow authenticated pairing surface, not the existing full app. | **Start here for 3123.** Reuse signed distribution, packaged installer and recovery. Remove normal chat/settings and tray UI after the replacement is proven. |
| Trim to one daemon-served local page | Current web Devices view: 33,379 tracked bytes (W/views/phone.js). Avoids a second long-lived UI, but needs a running, reachable daemon to serve the page and cannot guide a failed start without a separate launcher. | Reuse the pairing contract, not this as the only Mac app. |
| Write a standalone native AppKit helper | Current native workspace: 15 Swift files, 79,318 tracked bytes / 1,833 physical lines. desktop/Package.swift:1,6–10 builds a macOS 26 library with workspace dependencies; TA/src/workspace.rs:37–49,115–135 and SW/App/WindowHost.swift:74–96 need the bridge/bootstrap. | Possible smaller end state, but not a proven trim. Reconsider after standalone build, supported OS floor, distribution and upgrade checks. |

Do not create a code while the engine is down. Offer local start/retry or honest steps, then verify private reach before
pairing (`src/dotagent/server/routes_phone.py:83–103,130–145,161–187`). Keep the local/auth/proof checks
(`src/dotagent/server/guard.py:375–402`; `TA/src/lib.rs:463–493`); loopback alone is not authorization. The current
shell uses `dev.dot.desktop` (`TA/tauri.conf.json:3–5`); macOS grants belong to the responsible launcher
`dev.dotagent.dot` (`src/dotagent/dot_app.py:1–14,31–32`; `src/dotagent/server/routes_system.py:835–864`), not the
pairing window. Check grant continuity on a real signed upgrade. No new bundle was built or measured.

## Recommended sequence

1. **Item 3123: pairing says what went wrong, and the phone can forget its Mac** (roadmap/3123.md); pairing itself stays in the small Mac app. Give the owner a local pairing surface that uses the existing
   short-lived, single-use code/QR and local device list/revoke. Keep the validation, approval and token rules. The
   iPhone explains the Mac step and scans or enters the address and code. Verify fresh install, manual and QR paths,
   expiry, reuse, wrong host, recovery and an unavailable engine. Keep the signed installer and CLI recovery; neither
   the phone nor a CLI-only flow replaces the Mac pairing app.
2. **Item 3285: guide owner-local grants** (3124 stays unused). Put local grant guidance in the small Mac app; give the paired phone narrow read-only status
   with a recheck, and useful states for denied, stale, offline and not installed. Explain exactly where the owner
   approves each permission on the Mac. Do not send a remote grant or conflate a connected daemon's diagnostics and
   restart control with recovering a daemon that will not start. Verify on a fresh and upgraded Mac with the owner
   granting or declining each prompt locally.
3. **Then cover daily parity and recovery, then consider removal.** Keep a supported signed install/update/rollback
   path and local repair tools. Verify chat, files, reconnect, approvals and Stop on both paths before removing one.
   Prefer completing everyday journeys to copying every control. Some privileged settings
   may stay deliberately local; name how to reach them, test the boundary, and obtain owner approval before deciding
   to remove the full workspace and web shell. Do not remove the owner-local pairing app.
4. **Before retiring the web interface, keep required HTTP and handle unsent work.** The phone still opens saved or shown HTML
   (`ios/DotEngine/Sources/DotEngine/Contract/ShownPage.swift:25`; `N/Components/ShownPageCard.swift:114,150–170`;
   `N/Settings/SavedPages.swift:228–230`) and account sign-in callbacks (`N/Settings/ConnectAppsSheet.swift:452–525`).
   Keep the daemon API, rendered content and callbacks separate from the SPA mount
   (`src/dotagent/server/app.py:307–326,386–387`). Since item 3399 the mount is optional: with the interface's
   files gone the daemon still serves the API, shown pages and callbacks, and `/` answers a plain 404
   (`tests/unit/test_daemon_without_web.py`). Treat pending sends, drafts, their picks and files, and
   delivery/rewind receipts separately from caches (`W/datacache.js:28–32`). Keep exactly-once behavior on retry
   and reconnect. Offer owner-controlled drain, retention or discard; never copy credentials or replay ambiguous work.
   Verify interrupted sends and web-only drafts before removing a route or storage reader.
5. **Move shared resources before deleting the SPA.** Phone theme generation now owns its inputs in
   `ios/Next/scripts/themes/` (item 3404); its generator needs no web files and the share extension uses the same palette
   (`ios/project.yml:199–203`). Account callbacks inline their own stylesheet (item 3392). The default favicon,
   service SVGs and the callback's two font files now live in `src/dotagent/server/assets/` (item 3400).
   Both the callback and iPhone logo sync use those packaged assets. Their existing URLs, including
   `/icons/plugins/<name>` and the two `/fonts/*.woff2` addresses, stay available without the web index.
   Preserve the accompanying font and logo notices before later deleting their current copies under `static/`.
   Shown pages have an independent route (`src/dotagent/server/routes_pages.py:316–323`). Preserve `#/runs` decoding for old links and payloads
   (`ios/DotEngine/Sources/DotEngine/Wire/DaemonAPI+Push.swift:102`, `N/Activity/ActivityWords.swift:220`), even if the SPA shell disappears.
