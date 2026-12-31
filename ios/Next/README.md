# Dot Next for iPhone and iPad

Dot Next is Dot's native app for iOS and iPadOS 26 or later. The Xcode target and scheme are `DotNext`.
Its bundle ID and APNs topic are `dev.dotagent.phone.next`, its app group is `group.dev.dotagent.phone.next`,
and its URL scheme is `dotnext://`. The app embeds the Live Activity and share extensions.
[Phone setup](../../docs/phone.md#dotnext-push-and-live-activities) describes signing and selecting that topic.

Wave N0 gave the design system, the components and the gallery; wave N1-client the engine (`ios/DotEngine`, below)
and the screens wired to it: pairing, the chat list, a chat, the helpers and background sheets, settings. Wave N2 made
the chat whole (`App/ChatScreen.swift`, `App/ChatSheets.swift`, `Components/WorkLog.swift`, `AskDock.swift`,
`Answer.swift`, `Composer.swift`): the work log with the four tool modes (the table is on `ToolCallMode` in
`DotEngine/Sync/Transcript.swift`) and the fold of a finished run, markdown answers, the ask dock in the composer's place
(approvals, questions, hand-offs, secrets typed in a secure field), the composer (+ sheet, model · effort chip, on-device
dictation, and one button: the Stop while a run works and the box is empty, the Send as soon as there are words
(items 2946 and 2982), when the draft steers the run and a long press offers no other way; a steer is routed first as a
queued message is, so an unrelated request starts a task of its own, said with Move, item 2441; a run stops from the
composer's Stop, or the ask dock's while an ask waits; the live line and the chat's header have none; a message that
goes puts the keyboard away, item 2133), the queue sheet
(a swipe's Remove takes a message out at once, item 2134; **Start as a separate task** under a message the Mac says may starts it
now as a task of its own of the chat, item 2131) and the edit of a queued message, the run inspector, reactions. A chat
opens at its end, its first frame drawn there (item 2132), also when its rows reach the phone after the screen was
first drawn (item 2618), whatever message it was left on (item 2748).
While a run works, its step's thinking and words stay hidden until they are whole, unless **Response streaming** is on
(the thinking in Show all and Hide successful, as a row of the stretch of work with its first sentence; the words at a
steady pace, the newest fading in); with streaming off the live line says Writing, and a whole message arrives as a bubble;
in Hide all (the default) and Zen one live line under the last message says what the run does now (`WorkLineView`,
`workNow`: typing, thinking, the command it runs, the file it reads, waiting for you), and a tap on it opens the steps in
the chat, also with Show steps off (item 3999);
while those steps draw the work themselves (the live "Thinking" row, a call at work), the line is a still "Hide steps"
and nothing more (`streamDrawsTheWork`, item 2240).
A bot's chat has Chats first in its ⋯ menu (`AroundMenuLines`, items 2722 and 4163): it counts the bot's other chats that work, wait on the owner or are unread
(`otherChatsAttention`) and opens `BotChatsSheet`, every conversation of the bot (`botChatRows`: at work first, then
unread, then the rest by latest move) with the bot's face, title, the bot's name and its state; a row shows that chat in
place on the bot's screen. A group chat has the same line for the team's chats, and the ⋯ wears a dot while another chat
waits on the owner or ended unseen (`chatsEntryMarked`). A run's plan, with how far it got, and the chat's
helpers, with how many work, are lines of the chat's ⋯ menu (`HeaderPanels`, item 3999); the helpers' list opens each
one's chat (item 3954). The helpers at work also stand under the live line, whether or not a run of the chat works
(`ChatHelpers` on the engine's `helpersAtWork`, item 4407): three rows at most, each with its Stop. Each open chat is
observed on its own (`AppModel.chatSlots`, item 2239): a chat streaming beside the one on screen does not draw it again.
Nothing stands over the composer at rest (`FloatingWorkingControl`, item 4163): the live line says what the run does or that
it waits for the owner, and the composer's button stops it. The link to the Mac is told only when
it is a lasting problem, and only there, over the composer: Offline, or Can't reach <the Mac> once it lasted five seconds (`linkLine`,
`linkLineDelay`); a reconnection that mends and a chat being brought up to date show nowhere, and a bot's header pill is
always its face and name. Dot's own tools
read as words with Dot's mark. A new chat opens as soon as its first message is sent, under the outbox's
key, and turns into the real chat in place once the Mac names it (item 1849). The transcript follows new words only
while the owner is at its end; their own scroll up stops it, a scroll back to the end starts it again, and it follows
once the words are laid out, so they are never left under the composer. The app's model publishes the store's snapshot by
part, at most 15 times a second (items 1848 and 1926). A streamed word draws its own row alone: `ChatSlot.written` holds
the words, which only `WrittenOn` reads. Any other change of the chat draws the chat screen, and of its rows those whose
`RowShows` is another (`Components/TranscriptRow.swift`, item 4457; `ChatRowsDrawnTests` counts them). `TranscriptRows`
compares them and hands a row out as the very value it was, since SwiftUI's own comparison is not there in the first seconds
(item 4470). A scroll draws nothing of the screen: where it stands is `ScrollsAsTold`'s alone.

What a run costs the phone (item 1926): the daemon sends a model's words joined, about twelve frames a second; the app
draws at most 15 pictures a second; a running tool's shimmer draws 30 frames a second while its band moves and none while
it rests; in the background nothing streams (the supervisor ends every stream and the outbox's sending, after what waits to be sent had 22 seconds, item 3901) and back in front
each stream opens again from its cursors, a chat catching up with one read of its view; Activity reads again when the
list's stream tells a run, an ask or a draft moved, not on a timer, and Connect apps reads every five seconds only while
a service waits on the Mac. A photo goes at most 1,600 px on its long side and a screenshot is decoded to that size
(`Data/ImageSizing.swift`). The app's own performance record (`Data/PerfReporter.swift`: MetricKit's daily measures and
diagnostics' counts, and the app's counters of each time it was open, `App/PerfCounters.swift`) goes to the paired Mac
alone (`POST /api/phone/metrics`, sent when the app opens) and Settings › Maintenance shows its last seven days. A step's thinking is
one folded line, its first words, that a tap opens. An opened call is one card (`Components/StepCard.swift`, item 3999): a
command in colour, four lines until Show more, over its output. The pictures of steps stand in the chat, their steps
drawn or not (`PictureStrip`, `keepingPictures`). The plan's sheet (`Components/PlanSheet.swift`: "2 of 6 done", where the
run stands, a bar, the steps on a line, sized to its content; a failed or stopped run's step says so, `PlanProgress`) and the
Helpers sheet open from the ⋯ menu; the stream keeps
no plan card (item 1880) and, among its messages, no row of a run's helpers nor a bot's "Message from" (item 2677), but
one note, "Scout failed" or "Scout was stopped", for a bot's run that ended so (item 2719, `agentEndedWords`). The step
that handed work over says how its helper stands, not how the call ended (`HandOver`, item 4407). The copy · reaction · time footer is on a run's final answer once it ended;
what the policy allowed with nobody asked is not drawn (the inspector keeps it). The line that ends a run which did not end done
(`Components/RunEndCards.swift`) says the daemon's own reason — the error that ended it, else what the goal check made of its
answer — in plain words, never cut; the answer a failed run wrote itself, its report, stands whole above it, as the web draws
it (item 2236).
Every such end is one `ChatNotice` (`Components/ChatNotices.swift`, items 3783 and 3806): centred, no icon, no fill, no
warning colour, its actions as small buttons under the words; a refused ask anchor is one too. What only happened (a
changed model, a stopped bot, a permission given) is a `ChatEvent`, one quiet centred line.
The inline
`Notice` of the warning tone takes the same surface.

Wave L1 (items 1800-1802): the chat list (`ChatListView`, `App/Live.swift`, self-contained so a bot's profile can show
it) selects several chats (Select in the bar or on a row's menu) and pins or deletes them together, with a Pinned
section on top. The composer's model chip, and a new chat before its first message, open the chat's settings
(`App/ChatSettingsSheet.swift`, rules in `ChatSettingsRules.swift`) on the app's one model catalog
(`Components/ModelCatalog.swift`), as inset groups the way iOS draws its settings: the recent models, Options (the
reasoning level as a menu of the model's own levels in full words, fast mode only for a model that has it, the approval
mode, plan first), the providers as folding groups, each model with its provider's mark, "Default" under the main one, ✓
on the chosen one and a quiet ★ on a favourite (a long press stars it), a search with a filter, and hidden models; the picks go to the chat's choices or with a new chat's first message (`POST /api/runs`). The
microphone turns the composer into a recorder (`Components/VoiceRecorder.swift`, `Data/VoiceInput.swift`): ✕, a live
waveform, a clock, ✓; written down on the phone (Speech, on the device, a long dictation going on across the recognizer's
pauses) or on the Mac (`/api/voice/streams`), as Settings › Voice says (`Settings/VoicePage.swift`, with the preferred
order of the microphones, `Data/VoiceRules.swift`). A call, Siri, the app leaving the screen or a microphone going away
end a recording with what was heard.

Wave N3 made Settings whole (`Settings/`): the reference's structure with Dot's pages. Devices (status, address, the
daemon's proof that it holds this phone's key, `GET /api/proof`, which since item 2957 every request with the key waits
for; the diagnosis hop by hop,
iPhone network → Tailscale → the Mac → Dot → the key, with Copy diagnostics and a trace id; Tailscale on the Mac;
Forget this phone's key), Notifications (the three kinds of `/api/phone/push-settings`), Profile (Dot's and the owner's names), General (the language, the clock, the confirmation of deleting a chat, dictation's language), Appearance
(light, dark or system, the text size with a live preview, a font (System, Rounded, Serif or Monospaced) and a size in
steps over the text size for the chat, the chat list and the details, as the web's Appearance has them for its answers and
message box, its sidebar and its details panel, items 2778 and 2779; Terminal and Code and diffs with a preview, a size of their
own and word break, the tool calls in chat, response streaming, the reading width), Chat (haptics, reactions'
follow-ups), Unscheduled (read-only: Dot's list and the objectives, each saying whether you or Dot wrote it, item 2851), Saved (the pages you saved from a chat, pinned first, searched by title; a row opens the page with a picker of its revisions and Restore, which publishes an earlier one as the new current one and says so when the page changed meanwhile, its context menu pins or removes it, item 2871; a page shown in a chat has a Save bookmark beside its full-screen mark, item 2870), Scheduled tasks (next or last run, paused, failed; a
switch on each row; edit when a task or research schedule runs, its agent, mode, model, reasoning level and time zone (item 3446); run now, delete; + makes a new one (item 1911), and History lists its runs,
each opening its chat), Access › How Dot asks (the Rules page: saved rules and their recent use, draft and preview a rule that asks or leaves the step
to you, the starting approval mode and the switch to turn free mode off), Memory (the runs' proposed rewrites with Use and Drop, search, a new note, every note to read, edit, pin or
forget, and the Trash to restore from; under Access), Agents (`Agents/`: the list, whose rows open each bot's one profile, `App/BotProfile.swift`, and the rows its Advanced section adds for an agent),
Health and version (health checks and restart), Usage,
Skills and Access › Plugins (Revert and Remove ask first),
Maintenance (Dot's and the provider programs' versions, Continue after restart, Diagnostics). Diagnostics
reads masked logs and the Mac's process, storage and pause information. Access › Browser manages Dot's window, browser and
profiles. Signing in to sites in those profiles and installing Dot updates are done on the Mac. Settings uses native
pages; Connect apps is described below. Stop everything (under the chats of the Working filter, and at the
foot of Settings), or the Mac, engages the emergency stop, and while it holds Chats and Settings say so with Release
the stop. A search with synonyms finds any page in English or
Turkish. Every read and write says its failure the same way (`SettingsFailure`: unreachable with Diagnose, key refused
with Pair again, refused to a phone with the Mac's place, Dot too old). Pairing is a first-run screen: scan the code
Dot Pair shows on the Mac (`dotnext://pair?host=…&code=…`, one tap pairs; the address code fills the address),
or enter the code; a pair link opened from elsewhere waits for the same tap; a failure says which hop failed.

Connect apps (`Settings/ConnectAppsSheet.swift`, items 1861 and 1862, PLAN §27) is one sheet over the Mac's service catalogue (`GET /api/plugins`, `/connections`, `/mcp/servers`, `/vault`, `/accounts`, read together): an "N connected"
pill that lists the connected services alone, the catalogue's sections as chips, Featured (the web's Popular, at most
eight), then each section; a row per service with its logo (the web's own files, `Resources/PluginLogos.xcassets`, made
by `scripts/sync_plugin_logos.py`, drawn in the theme's ink; else its glyph or its initial), its line and a Connect or
Connected pill; a floating search over the services and the skills (a skill that has an example prompt has Try, which puts it in the new chat's draft after what is typed there and closes the sheet; nothing is sent, item 2865). A row opens the service's detail: what each way
does and how it connects, who it is connected as, Disconnect with a confirmation for what Dot can take back (a
connected app added on the Mac or from another agent, 1Password's token, an official sign-in). Connect takes the
daemon's step: a Mac application's, a synced folder's and Dot's browser's sign-in (`POST /api/connections/{id}`) are
started from the phone and finished on the Mac, where macOS asks or the page opens; a service of the list that signs in
with Dot's own client (`phone` in `GET /api/mcp/servers`; never a service that moves money, nor in place of a server
added on the Mac, item 2483) is added and signed in to on the phone, in the system's
sign-in sheet, and authorized again there once its sign-in ran out (item 2459); any other connected app, an official
sign-in and 1Password's token are refused to a phone's key (item 678, `on_this_mac`), so their Connect says "Finish on
your Mac" on the row and names the Mac's page in the detail. A Disconnect of a sign-in the provider did not end shows
the daemon's notice of where to end it. While the daemon says a service waits, or a step started from the phone is not finished on the Mac yet, the sheet
reads again every five seconds, so "Finish on your Mac" turns into Connected with no pull to refresh; it stops with the
sheet.
Custom connections also appear in **Other connected apps**, and their redacted address or command is in **Details**.
**Manage plugins** opens the existing installed plugin controls. **iPhone apps** has the iOS permissions that used to
be managed from Access; Access still shows where they stand, and its rows open Connect apps.
No "For you" section: the daemon gives no suggestion for services.
The Activity screen (`Activity/`, item 1826; Dot's profile opens it, there is no tab) reads what Dot did on its own: "while you were away" with Mark as read for
every device, the drafts that wait (Send and Discard, each asked first), the plugins the scout proposes (Install, Skip), what
waits, works, is due or ended today (a row opens its chat), and the morning brief, the evening
check-in, Dot's own initiative and the watchers with their switches; a watcher is added and changed on its page
(item 3443), and the rest of their setup stays on the Mac (PLAN §26).
`scripts/e2e_activity.sh <simulator udid> <derived data> <shots dir>` runs `ActivityLiveUITests` against a throwaway
daemon seeded with `e2e_daemon.py --seed-activity`, exports its light and dark shots and reads on the daemon's side what
each tap wrote; it never sends a draft (a send goes through the Mac's own Mail or Messages).

## The engine: `ios/DotEngine`

A Swift package (iOS 26 and macOS 26; Foundation, Network, Security only: no UIKit, so the Mac app can use it):
`Contract/` (the daemon's sync contract, `docs/phone.md` "A chat kept in sync"), `Wire/` (HTTP, SSE parser, host,
retry policy), `Sync/` (the pure reducers of a chat and the list, frames, delivery states, the transcript filter, the
clock, the link), `Store/` (`SyncStore`, `Supervisor`, `Engine`), `Outbox/`, `Cache/`
(`v2/` of the app group, kept with the daemon it came from: a reset Dot, another `store_id`, drops it and the outbox's doings
for the old chats, their words kept in the new chat's draft; `docs/phone.md` "Which daemon"), `Pairing/` (typed code,
Keychain). `swift test` in `ios/DotEngine` runs its tests on the Mac;
the DotNext scheme runs them on the simulator too. The tests never sleep: `ManualClock` is moved by hand, and
`FakeDaemon` (a `URLProtocol`) speaks the contract and misbehaves as a test says.

## Layout

- `Design/`: the tokens. `Palette` (four palettes: light, dark and their Increase Contrast steps; `ContrastAudit`
  measures every ink on every surface), `Tokens` (the palette as SwiftUI colours, `Tone.*`; `Space`, `Radius`, `Metric`),
  `Typography` (type roles on the system font with Dynamic Type, body 16/23, in the face of the area a view is in; `ProseColumn`, the measured reading
  column), `TextAreas` (the chat, the chat list and the details each take a face, `TextFace`, and a size in steps over the text size, `TextAreaSize`; item 2779), `Motion` (120/200/150 ms, Reduce Motion; haptics; the stream-tick gate), `Glass` (glass on floating chrome
  only, opaque under Reduce Transparency). The home search and call controls share material groups. The ask dock uses
  floating chrome over chat and a solid card in a sheet; passive badges and content cards are solid, with no decorative
  hairlines. Chart grids and selection marks still communicate data and state. `Symbols` (SF Symbols, one weight per context).
- `Components/`: rows and grouped sections, radio and switch rows (`InkSwitchStyle`), buttons, chips, the status word,
  empty and loading states, notices, the toast with Undo, sheets (inspector: ✕ only; edit: ✕ and ✓), the composer shell,
  the floating working capsule with the scroll-to-bottom circle, the transcript pieces (bubble, answer, code block, tool
  call row and group, speaker line), the helper row and its sheet.
- `App/`: the shell (the home of bots, PLAN §27: `Home.swift`, a bot's chat `BotChat.swift`, its profile
  `BotProfile.swift`, faces `BotFace.swift`), the gallery, sample content. `scripts/e2e_bots.sh` runs `BotsLiveUITests`
  on a throwaway daemon.
- `Data/`: the phone's own adapters: dictation, image sizing, the performance record, and `PhoneAsks`, which does Dot's
  asks on the phone (item 2051, `docs/phone.md` "Dot's asks to the phone"): the calendars read
  (EventKit), and where the phone is (Core Location, when in use). iOS asks for each permission the
  first time an ask needs it (Info.plist's `NSCalendarsFullAccessUsageDescription`,
  `NSLocationWhenInUseUsageDescription`, Turkish in `tr.lproj/InfoPlist.strings`);
  the engine's `PhoneAskLoop` brings the asks while the app is in front.
- `Resources/`: the asset catalog (app icon, accent = the ink) and `Localizable.xcstrings`.
- `Tests/`: `DotNextTests`. `scripts/`: the icon, the strings check, the screenshot harness.

## Decisions taken in N0

- **No hue.** The ink is the only accent (send, switches, links underlined, selection, the unread dot); amber only for
  what waits on the owner, red only for a failure, blue (`live`) only for a helper at work on its row (item
  1957). No surface has a stroke.
- **The switch** is drawn (`InkSwitchStyle`): the system's white thumb disappears on a light ink track in the dark look.
- **iPad**: no tab bar (PLAN §27); a compact width is the home with a bot's chat pushed, a regular width a split view
  (the home as the sidebar, the chat as the detail) with the same selection, so collapsing keeps the open chat. Grouped pages are at most
  700 pt wide; prose in a chat is measured to 68 characters of the body font (`ProseColumn`, tested to stay in 60-75).
- **Density**: the work log's rows — a tool call, its group, a thought — stand 30 pt apart (`Metric.stepRow`, item
  4036), each a full-width target of that height; a line alone between messages takes the same room and answers on
  44 pt. A static line and a chip's pill keep the 28 pt visual pitch, the chip drawn inside a 44 pt target.

## Strings

Every user-visible string goes through `String(localized: "…", comment: "…")` and lives in
`Resources/Localizable.xcstrings` with a Turkish translation (the owner reads Turkish). `StringCatalogTests` fails on a
key without Turkish, without a comment, or stale; `scripts/check_strings.sh <derived data>` fails on a string of the code
that the catalog lacks, on raw literals in SwiftUI calls, and on an English unit (a key that is not its English,
`task.open`) not marked translated, which the build would leave out of `en.lproj`. To add strings: build, run the check, copy the synced
catalog it names over `Resources/Localizable.xcstrings`, add the Turkish to `scripts/translations_tr.py`, run
`python3 ios/Next/scripts/apply_translations.py`.
The explicit sync always reads extracted files in path order and sorts merged translator comments. In Xcode's
**Settings › Editing › Localized Strings**, leave **Automatically generate string catalog comments** off: the Swift
source already supplies the context. Keep the compiler's string extraction enabled so missing and stale keys are checked.

## Checks

```bash
cd ios && xcodegen generate
xcodebuild test -project Dot.xcodeproj -scheme DotNext -destination 'platform=iOS Simulator,name=iPhone 17 Pro' \
  -configuration Debug CODE_SIGNING_ALLOWED=NO -derivedDataPath /tmp/dotnext-dd
Next/scripts/check_strings.sh /tmp/dotnext-dd
(cd DotEngine && swift test)
```

## CI

`.github/workflows/ios.yml` runs the above on GitHub's macOS runners, so the Mac does not have to: `engine`
(`swift test`), `build` (XcodeGen, one `build-for-testing`, the String Catalog check, and the check that every
`ChatUITests` test is in one of the chat's shards, `scripts/ios_chat_shards.py`), `tests (chat1)`, `tests (chat2)`,
`tests (chat3)` (`ChatUITests` dealt three ways, item 2680; `chat1` also holds all of `ChatSettingsUITests`, item 4206),
`tests (settings)`, `tests (controls)` and `tests (rows)` (the unit and UI tests from that build: the two long walks of
`SettingsControlsUITests` each have a part of their own, and `settings` holds the unit tests with
`SettingsUITests`, `VaultUITests` and the two focused navigation checks), `tests (chat-detail)` and
`tests (settings-detail)` (the additional fixture UI suites), `e2e` (`scripts/e2e_settings.sh` against a
throwaway daemon of the same commit), and `ios`, which passes only when all of them did.

- A review-ready pull request to main from this repository that changes native files, the workflow or the chat shard
  checker gets the `DotNextCI` build without a product upload. The merge script waits for that build.
  On GitHub's Macs it goes on from the last build main kept in the Actions cache, so Xcode compiles what the change
  reaches and no more (item 4276): `scripts/settled_times.py` first gives the sources times made of what they hold, as
  a checkout makes every file look new. The night builds from nothing. A build that fails only from a kept one is told apart by
  `gh workflow run ios.yml --ref <branch> -f part=rows`, which starts from nothing too.
  For every ten PRs merged, an external queue service requests a fresh build of main and the two batch jobs, chat1 and settings.
  The latter includes the profile and device navigation checks. The two jobs share the same selectors as the night.
  A manual `part=settings` now omits the moved class; `part=chat1` runs it. Read the complete batch verdict
  separately from the night; timing just one of these parts does not time the batch.
  The push to `main` that changes `ios/`, this workflow, the sync contract's schema or the chat
  shards' list runs `engine` and `build` alone (item 2714), and skips the one the merged pull request's run already
  passed over exactly the same files (`scripts/built_tree.py`, item 4173; the `select` job's log says which run, or why
  none). The whole run (`engine`, `build`, every `tests` part and
  `e2e`) runs every night and when asked:
  `gh workflow run ios.yml --ref <branch>` runs it on a branch before its pull request merges, and with `-f
  part=chat-detail` that part alone, which gives no `ios` verdict.
- `-f part=owner` runs what the owner does on the phone every day (`OWNERS_WALK` in `scripts/ios_chat_shards.py`): a
  dozen tests the other parts hold too. The lead's own script, outside this repository, puts a
  build on the owner's phone only after they passed on its commit; `install_phone.sh` does not ask.
- A push or whole run failure on main opens the fix item "ios.yml is red on main" (`scripts/main_macos_green.py`) and holds no merge: only the
  gate blocks. It holds the deploy: `uv run python scripts/main_macos_green.py check` is not green while the newest
  completed night (or manual) run of `ios.yml` on `main` failed, so look at it before `scripts/install_phone.sh`.
- A test added to `ChatUITests` or one of its three extension files must be dealt to a shard in
  `scripts/ios_chat_shards.py`: `build` fails until it is, so a chat test cannot quietly stop running.
- The night's parts use at most two hosted slots. With `IOS_SPLIT_WALKS=true` on main, the Settings walks run in two
  additional slots: on Dot's Macs while `DOT_MACS` is `true`, hosted ones otherwise. See `docs/development.md`.
- A test that fails, unit or UI, runs once more (`-retry-tests-on-failure`; `e2e` runs its whole script once more): a
  fresh runner's simulator sometimes fails to launch the app or start the test runner. A test that fails twice fails
  the part; one that passed only on its retry is named in the job's summary as "passed on retry: <test>" and as a
  warning, so the retry hides no flaky test.

Run a test on the Mac only to reproduce a failure CI showed.

To look at a change, have GitHub's Mac photograph it (item 4144, `.github/workflows/screens.yml`): add a line
`Screens: n2-chat n2-file@-DotNextFile,C8.out.md settings-memory` to the pull request's description and give it the label
`screens` (again, for a new picture). Each scene is taken in Turkish, light and dark, at the normal and at an
accessibility text size. A line `Opens: n2-long 20` also says how often a chat came to rest at its end. Once the
workflow is on main it runs by hand too: `gh workflow run screens.yml --ref <branch> -f scenes="…"`.
`gh run download <run> -n screens -D shots` brings the pictures.

```bash
gh run list --workflow ios.yml --branch <branch>    # the runs, newest first
gh run view <run id> --log-failed                   # the lines of the step that failed
gh run download <run id> -n ios-tests-chat1 -D /tmp/ios-chat  # also ios-tests-chat2, ios-tests-chat3, ios-tests-controls, ios-tests-rows, ios-e2e
open /tmp/ios-chat/tests.xcresult                   # the whole result in Xcode; shots/ holds every screenshot as PNG
```

The artifacts are kept 7 days: `tests.xcresult` (or `e2e.xcresult`, with `e2e-logs/`: the daemon's and xcodebuild's
logs of each try, and the first try's result when it was retried) and `shots/`, its attachments exported with
`xcrun xcresulttool export attachments` (`shots/manifest.json` names the test of each file): the screenshot and
description XCTest keeps of a failure, and whatever a test attaches with `XCTAttachment` and `lifetime = .keepAlways`.
A passing test keeps no screenshot of its own; the owner's screenshots of every scene stay `scripts/shots.sh` on the
Mac.

## End to end against a throwaway daemon

```bash
t=$(mktemp -d)
DOT_HOME=$t/home DOT_LOG_DIR=$t/logs DOT_CHROME_DIR=$t/chrome uv run python ios/Next/scripts/e2e_daemon.py 18765
curl -X POST -H "Authorization: Bearer dotnext-e2e-token" http://127.0.0.1:18765/api/phone/pairing   # the code
```

Build DotNext for the simulator signed locally (`CODE_SIGN_IDENTITY=-`, so it has its app group), pair with
`http://127.0.0.1:18765` (debug builds only take a loopback address) and the code. The script's model replies by the
message: `helper: …` starts a helper, `wait: …` waits in `wait_until`, `slow: …` takes 8 s. For the clients' load check (item 2189): `heavy: …` streams a
thought of about 1,500 words and an answer of about 3,000 a word every 10 ms, `bigcmd: …` runs a command of 50,000 lines
(start the daemon with `--approvals yolo`), `helpers: …` starts six streaming helpers, and `quiet: …` keeps a run at
work for 15 minutes saying nothing, for a page fed a recorded stream of its own. A debug launch with
`-DotNextScene live-chat -DotNextProbe 20` sends 20 messages in the first chat and writes send → first event on screen
to `Library/Caches/dotnext-latency.txt`. `ios/Next/scripts/e2e_streaming.sh <udid> <derived data> [test] [video]`
runs `StreamingLiveUITests` on such a daemon: a new chat stays open when its first message is sent, and the
`stream:` script (four steps that think aloud and read a file, then a long answer, about 40 words a second) is measured
by the debug frame meter (`-DotNextFrameMeter 1`: frames, hitches, frames over 16.7 ms, hitch time per second, one line
per run in `Library/Caches/dotnext-frames.txt`), and by the phase meter (`App/PerfCounters.swift`): one line per stretch
of the chat open, the home and the background (`StreamingLiveUITests.testAStreamingRunCostsLittleUnseen`) with the
process's CPU milliseconds and wakeups a second (the kernel's `TASK_POWER_INFO`), the pictures published and the reveal's
steps a second and the bytes read and sent a minute, in `Library/Caches/dotnext-phases.txt`.

The scroll of a long chat is measured on the fixture `n2-long` (24 turns of tool rows and answers with a heading, a
list, a table, a code block, a quote and links). `ios/Next/scripts/scroll.sh <simulator or iPhone id> <derived data>`
builds Debug optimized like Release (`SWIFT_OPTIMIZATION_LEVEL=-O`) and runs `ChatScrollUITests`: 16 flicks up and down
in each tool mode, with the frame meter's line per flick (`-DotNextScrollMeter 1`: from the touch until the list stands
still) and the render meter's count of the chat screen's drawings, which must stay at most 2 (a scroll moves rows, it
does not build the chat again), and XCTest's scroll metric (`testScrollHitchesOfALongChat`; its hitch ratio only on a
device). An iPhone whose UI automation is off (Settings › Developer) is measured by `ios/Next/scripts/autoscroll.sh
<iPhone id> <derived data> [mode]`: `-DotNextAutoScroll 1` glides the transcript to its top and back twice at 3000 points a
second and the frame meter writes each pass. Attach Time Profiler (`xcrun xctrace record --template 'Time Profiler'
--attach <pid>`) to an autoscroll to see what the main thread does while rows come into sight.
A big chat (item 2633, the owner's Engineering team chat: 45 runs, 55 helpers, about 19,000 events) is drawn from what
was built of it: `App/ChatShown.swift` keeps each chat's transcript and blocks while the picture's version
(`ChatSlot.version`), the pending messages, the tool mode, streaming and the asks answered here are the same, and
DotEngine's `TranscriptMemo` keeps each run's rows while that run's own inputs are (its events, those of the runs it
delegated to, for their pictures, its live words), so a streamed word builds the working run alone. A chat of more than 120 blocks draws its newest 30
(`Components/TranscriptWindow.swift`), its first block held once the chat's view is in; "Load earlier activity" draws
40 older blocks the phone holds at a time before it reads a page of older runs from the Mac, and Find in chat draws every
block. The composer's words live in `ComposerDraft`, read by
the composer alone (`ChatComposerBar`): a key draws the composer, never the chat screen. The fixture `n2-team` is
that chat at its size (`App/TeamChatFixture.swift`); `ios/Next/scripts/open_check.sh <simulator udid> <derived data>`
builds Debug optimized, opens it five times at its end and five times at a message two runs up with the open meter
(`-DotNextOpenMeter N`, `App/OpenMeter.swift`: when the main thread was last busy, the blocks drawn, the row views
made, the memory footprint, one line per open in `Library/Caches/dotnext-open.txt`), then types 115 keys with the typing
meter (`-DotNextTypeMeter 1`: each key's time to the next frame and the frames while typing). `ChatUITests+Open.swift`
holds what does not depend on the machine's speed: at most 60 blocks drawn and 250 row views made per open, and no
drawing of the chat screen while typing. The first open after launch paid for the Swift runtime making the chat screen's
view types (their metadata, and their conformances, found by a walk of every conformance record): `App/ChatWarmUp.swift`
(item 2637) draws a small chat (`WarmChat`) with the real `ChatScreen`, unseen, from a model of its own with no engine
(`AppModel.drawing(_:)`), half a second after a launch on the home and in three stages a fifth of a second apart, then
lets it go. The open meter writes the launch to the root's first frame (`launch first_frame_ms`) and the warm-up as an
open (`warm-up open round=0`), and waits for the warm-up before its first open; `-DotNextWarmUp NO` skips it.
`ChatUITests+Open.swift` holds the first open at the end to at most twice the slowest open after it and 100 ms.
`-DotNextSlowSeconds N` runs the app at background priority for its first N seconds, as `taskpolicy -b` does: a slow
phone on the simulator, whose layout lags behind its scrolls; then at its own priority, so that XCUITest's queries are
answered (`ChatUITests.testALongChatOpenedOnASlowPhoneAtLargeTextShowsItsEnd`, item 2618).

## A chat's message actions and the inspector, end to end

`scripts/e2e_chat_actions.sh <udid> <derived data> <shots folder>` (inside the Xcode lock) makes six chats on a
throwaway daemon with the script words `write:` (a file the inspector can undo), `draft:` (a draft card), `bg:` (a
command in the background), `fail:`, `helper:` and a plain one, then `ChatActionsLiveUITests` walks them in the dark
look (shots only) and the light look (Edit from here, Retry and Continue, the draft's edit and Discard, Undo, Write a
recap, Stop, a helper's chat); the script reads on the daemon's side what each tap did. `e2e_daemon.py --model
claude_code:haiku` runs the same daemon on a real model.

## The chat's fixtures

Debug builds draw the real chat screen from a fixture with no daemon (`App/Fixtures.swift`, decoded from the contract's
JSON): `-DotNextScene n2-chat`, `n2-asks`, `n2-talk-refused` (Talk refused for used-up credit, its notice over the capsule, item 3809), `n2-secret`, `n2-handoff`, `n2-queue`, `n2-waiting` (a run waiting on a
background command with its detail opened at launch, item 3559 and 3569; `-DotNextWaitingOpen NO` keeps it folded), `n2-editing`, `n2-failed`,
`n2-offline`, `n2-deleted`, `n2-empty-chat` (a loaded empty chat's hero, no "Syncing…", item 3645), `n2-loading-chat` ("Syncing…" while the view arrives, item 3645), `n2-quote` (sent answers with the message they answer in the bubble, and one being written with its card, item 3863), `n2-recovered` (a recovered rewind's words in the composer, item 3531), `n2-recovered-all` (two recovered rewinds marking their chats' rows, item 3578), `n2-agents`, `n2-inspector`, `n2-model` (the chat's settings), `n2-task-lines` (tasks among the chat's messages: done, working, waiting, failed and words sent on, item 4046), `n2-task-sheet` (the same chat arrived at by the waiting task's notification, its sheet open), `n2-task-queue` (the same chat stopped, its queue sheet with a message of its own and one for a task, both held), `n2-team` (the big chat of the
open and typing checks). The UI tests (`UITests/ChatUITests.swift`, target
`DotNextUITests`) run on them. The e2e daemon's script words for the chat: `approve:`, `question:`, `secret:`, `tools:`,
`fail:`, `stream:`, besides `helper:`, `wait:` and `slow:` (the daemon's home asks in the supervised mode).

## Settings' fixtures and end to end

Debug builds draw Settings on a daemon served from memory through a `URLProtocol` (`Settings/SettingsFixture.swift`,
the routes' own JSON): `-DotNextScene settings-home`, `settings-search`, `settings-mac`, `settings-notifications`,
`settings-general`, `settings-appearance`, `settings-chat`, `settings-chat-reactions` (Chat scrolled to its
Reactions section), `settings-voice`,
`settings-schedules`, `settings-schedule-edit`, `settings-schedule-new` (New scheduled task scrolled to its run
choices), `settings-rules`, `settings-memory`, `settings-memory-trash`, `settings-system`, `settings-keys`, `settings-key`,
`settings-profile`, `settings-general`, `settings-appearance`, `settings-chat`, `settings-voice`,
`settings-schedules`, `settings-schedule-edit`, `settings-rules`, `settings-memory`, `settings-memory-trash`, `settings-system`,
`settings-stopped`, `settings-offline`, `settings-key-refused`, `settings-web`, `settings-browser` (the browser page; its Sign in row opens the sign-in sheet on the fixture's session, item 3646),
`settings-connect-apps`, `settings-connect-apps-detail`, `settings-connect-apps-offline`, `settings-connect-apps-waiting`
(a plugin's server waits for approval), `pairing`, `pairing-link`,
`bot-profile` (a bot's profile as Settings › Agents pushes it, on the same daemon), `library` (a profile's Library on the
same daemon). `UITests/SettingsUITests.swift` runs on them, and `SettingsControlsUITests.swift` taps every row of
Settings and every control of each native page and fails on one after which nothing changed.
`scripts/e2e_settings.sh <simulator udid> <derived data> [daemon checkout]` starts a throwaway daemon with a seeded
proposal, pairs a phone, makes a schedule, runs `SettingsLiveUITests` (every page that writes) and reads on the
daemon's side what each tap wrote. `ConnectAppsLiveUITests` reads Connect apps; `RealDaemonWalkUITests` walks
Settings and sends one message to the local scripted model.

`scripts/e2e_chats.sh <simulator udid> <derived data> [model ref]` starts a throwaway daemon on a free port, makes three
"[test]" chats and runs `ChatListLiveUITests` (a UI test or a check on the daemon's side that fails fails it): two
chats pinned and deleted together (the deletion read on the daemon), a task's chat that keeps the mode and goal mode
picked in its settings, a new chat on the model, level and approvals picked in its settings (a real model,
`claude_code:haiku` by default: the owner's Claude plan through the `claude` CLI), whose run record it reads, and
the recorder on the Mac's dictation. The tests find the
chats by the thread ids the script passes, since a chat is renamed after its first message.

## Screenshots

`scripts/shots.sh <DotNext.app> <out dir> "tr en" <booted simulator udid>...` captures every scene (the gallery pages,
the home, the chat and its sheets) in light and dark, at Large and AX3. The debug build opens a scene with
`-DotNextScene <name>` (`LaunchScene.names`) and writes `Library/Caches/dotnext-ready.txt` once it is drawn; the script
waits for that file before each capture. To look at one scene, the screen a change touches, an agent follows
`.claude/skills/run-dot-next/SKILL.md` (item 3517).

## The icon

`Resources/Assets.xcassets/AppIcon.appiconset` holds the default icon (item 2970): a cream hexagon face on graphite, one
1024 px picture that iOS draws in every look. `AppIcon-Mascot.appiconset` holds the mascot on cream and
`AppIcon-Plush.appiconset` a plush face on brown, compiled as alternate icons (`ASSETCATALOG_COMPILER_ALTERNATE_APPICON_NAMES` in `project.yml`); Settings › Appearance
› App icon switches between them with `setAlternateIconName`, and Dot's notifications wear the chosen one's face. The
1024 px pictures are the masters of every size of the icon: `uv run python scripts/render_icons.py` draws the web's
tab icon, the `AppIconPreview-*` pictures the Settings cards show and the `DotNotice-*` faces of the notifications.
