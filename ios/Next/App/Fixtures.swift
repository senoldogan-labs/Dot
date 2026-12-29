#if DEBUG
    import DotEngine
    import Foundation
    import UIKit

    /// One actual, never-started outbox and a separate draft shelf for the refused-edit scene.
    @MainActor
    struct RefusedEditFixture {
        let outbox: Outbox
        let shelf: PhoneDraftShelf

        init(outbox: Outbox, shelf: PhoneDraftShelf) {
            self.outbox = outbox
            self.shelf = shelf
        }

        init(_ items: [OutboxItem]) {
            let suite = "dev.dotagent.fixture.refused-edit"
            let folder = URL.temporaryDirectory.appending(path: suite)
            guard let defaults = UserDefaults(suiteName: suite) else { preconditionFailure("Missing fixture defaults") }
            defaults.removePersistentDomain(forName: suite)
            do {
                try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
                try JSONEncoder().encode(OutboxFile(items: items)).write(to: folder.appending(path: "outbox.json"), options: .atomic)
            } catch { preconditionFailure("Could not seed the refused-edit scene: \(error)") }
            outbox = Outbox(directory: folder, api: SettingsFixture.root.api(), link: LinkWatcher(initial: .down),
                            clock: SystemClock(), policy: .once, jitter: { 0 }, maySend: { _ in false })
            shelf = PhoneDraftShelf(defaults: defaults, folder: folder.appending(path: "draft-files"))
        }
    }

    /// The chat screen's fixtures (debug builds only): a chat as the daemon's contract would give it, decoded from JSON so
    /// it goes through the same types, for the screenshot harness and the UI tests (`-DotNextScene n2-…`). The shipped
    /// app shows real data only (§20).
    enum ChatFixture: String, CaseIterable {
        /// A finished turn folded, a working turn with tool rows and a screenshot, a plan, helpers, a table and code.
        case work = "n2-chat"
        /// Developer mode's run at work (item 4096; `-developerMode YES`): a failed step and a thought, a helper's row, and a
        /// command at work.
        case devflow = "n2-devflow"
        /// Developer mode's ended runs (item 4096): words on the way and two summaries, a message that continued a run,
        /// and a stopped run, the newest.
        case devflowDone = "n2-devflow-done"
        /// The working chat while its model's thinking is written (item 2240): with the steps opened from the live line, the
        /// stream's "Thinking" row stands alone and the line only folds them back.
        case thinking = "n2-thinking"
        /// The working chat while its model writes the next call (item 4008): "Preparing the next step".
        case preparing = "n2-preparing"
        /// Two asks: an approval with a long command and a question with options.
        case asks = "n2-asks"
        /// A stopped run whose last question card was left open (item 3580, the owner's report of 2026-12-20): the
        /// card folds to No longer open with no buttons, and the capsule has no Waiting for you.
        case stoppedAsk = "n2-stopped-ask"
        /// Seven posts on X of one run waiting and a payment of it (the owner's look of 2026-11-28): one card that pages,
        /// Allow once and Always allow on the card, Allow all in its arrow menu (item 3620 slice C1), and an answer that links accounts on X.
        case posts = "n2-posts"
        /// Two questions answered with one Submit (PLAN §21).
        case question = "n2-question"
        /// A secret ask.
        case secret = "n2-secret"
        /// A card of several secrets (item 2040): an App Store Connect key's issuer id, key id and .p8 file.
        case secrets = "n2-secrets"
        /// A secret card that offers Keep for later (item 4079); `-DotNextKeepOn YES` draws it with the switch on.
        case secretKeep = "n2-secret-keep"
        case signIn = "n2-sign-in"
        /// A card of two secrets, one kept already: the switch says that it replaces the saved one (item 4079).
        case secretSaved = "n2-secret-saved"
        /// A hand-off.
        case handoff = "n2-handoff"
        /// A human check left on its card by a run that went on (item 4080).
        case check = "n2-check"
        /// The asks a finished run left and went on without (item 2223), which the box over the composer holds and no line
        /// of the chat says again (item 4269): a question with options, one of free text, a secret, a card of several secrets and a kept step.
        case left = "n2-left"
        /// The queue sheet over a working chat.
        case queue = "n2-queue"
        /// A run waiting in `wait_until` for a background command (item 3559): the waiting line names the command, and a
        /// tap on it opens what the wait was asked under the line, beside Details and the X that ends it. The scene
        /// opens with the box shown (item 3569), so the screenshot shows it whole above the floating capsule and composer
        /// at every text size; `-DotNextWaitingOpen NO` keeps it folded until a tap.
        case waiting = "n2-waiting"
        case modelWait = "n2-model-wait"
        /// A long chat whose older part is being summarised, after a summary no model could write (item 3762).
        case compacting = "n2-compacting"
        case queueIdle = "n2-queue-idle"
        case queueOffline = "n2-queue-offline"
        /// A queued message being edited in the composer.
        case editing = "n2-editing"
        case refusedEdit = "n2-refused-edit"
        /// The composer after an edit: the message's words and its file back in the box (item 3535).
        case editedFile = "n2-edited-file"
        /// A sent answer to Dot's message with that message in its bubble, one to the owner's own, and a third being
        /// written, its quote over the writing row (item 3863).
        case quote = "n2-quote"
        /// A run that failed, then one the usage limit stopped.
        case failed = "n2-failed"
        /// A service failure and a result nothing verified side by side (item 3594): plain line + Details fold, and advice.
        case failedEnds = "n2-failed-ends"
        /// The phone offline with nothing saved of the chat.
        case offline = "n2-offline"
        /// No link, with a cached chat and a known last contact.
        case offlineSaved = "n2-offline-saved"
        case offlineList = "n2-offline-list"
        /// A chat deleted on the Mac while open.
        case deleted = "n2-deleted"
        /// The helpers sheet (§19's one-line titles).
        case agents = "n2-agents"
        /// The run inspector.
        case inspector = "n2-inspector"
        /// The chat's settings sheet: models, options, catalog (PLAN §24).
        case model = "n2-model"
        /// A working chat whose command rows return long output (a test run of 600 lines, a file of 400): the jank check of
        /// opening and closing a row (`UITests/WorkLogJankUITests.swift`).
        case jank = "n2-jank"
        /// A run that wrote its answer and finished with it in slightly other words (item 1996): the answer stands once.
        case restated = "n2-restated"
        /// A run that answered, was told to finish and answered twice more in other words (item 4416): the last answer
        /// stands under one line of the two before it.
        case versions = "n2-versions"
        /// A page in the transcript, loaded from the UI test's loopback server.
        case shownPage = "n2-shown-page"
        /// Three chart cards (line, bar, pie) and a page in one finished run: the chart check and the scroll-cost
        /// measure of charts and a 3D page on screen (`UITests/ChartScrollUITests.swift`, `scripts/chart_scroll.sh`).
        case charts = "n2-charts"
        /// A products card of five products in one finished run (item 2123): the row, its sheet and the question asked
        /// from it (`UITests/ChatUITests.swift`).
        case products = "n2-products"
        /// Two posted posts and two reply drafts, each row after Dot's line naming it (item 2188): the post cards' rows,
        /// the thread of a reply and "Use this draft" (`UITests/ChatUITests.swift`).
        case postCards = "n2-post-cards"
        /// Two helpers at work under a run that waits for one of them (item 4407): a bot, whose row has its name over its
        /// job, and a plain helper, headed by its job, which the live line says too. With `-showSteps YES -toolCallMode
        /// showAll` the steps that asked for them are not drawn beside their rows. Checked in Turkish, light and dark.
        case helpersWait = "n2-helpers"
        /// The same two helpers at work after the run that asked for them ended (item 4407): the chat has no live line and
        /// still shows who works for it.
        case helpersFree = "n2-helpers-free"
        /// Two commands left to run in the background after their run ended (item 4413): one with its model's words and a
        /// long command, one with none.
        case background = "n2-background"
        /// A refused secret card over a run that ended waiting on the owner (item 3783): both notices begin
        /// where the messages' words do (item 4269), plain, no filled bar and no icon, the question card still in the dock.
        case notices = "n2-notices"
        /// How runs end badly, one under the other (item 3806): a scheduled command that failed, a run whose model was
        /// changed and that was then stopped, and one the account's limit ended.
        case runEnds = "n2-run-ends"
        /// The first run a schedule fired (owner 2026-11-27): its message is the routine's compact row, not a bubble.
        case routine = "n2-routine"
        /// A long finished chat: 24 turns, each with tool rows, Dot's words between them and an answer of headings,
        /// lists, a table, a code block and links, the scroll check's chat (`UITests/ChatScrollUITests.swift`).
        case long = "n2-long"
        /// The owner's busiest chat at its size (`TeamChat`): 45 runs, 55 helpers, about 19,000 events; the open and
        /// typing checks' chat (`UITests/ChatUITests+Open.swift`).
        case team = "n2-team"
        /// A long chat whose view says older runs are left: the "Load earlier activity" pill stands above its first
        /// message (with no engine behind a fixture, a tap says the page could not be loaded).
        case earlier = "n2-earlier"
        /// The chat with a file's preview open over it (the owner's shot of 2026-11-28): the file `-DotNextFile <name>`
        /// names, from the fixture daemon (`FileFixture`).
        case file = "n2-file"
        /// A chat with several tasks (item 2013): the capsule's "N tasks" and the tasks sheet.
        case tasks = "n2-tasks"
        /// A `delegate` Dot's rule sent to the team (item 2452: no red ✕) and a work order that came back to the run (item
        /// 2451: one folded row, the agent's words under it), from the owner's run of 2026-12-02, trimmed; then what two
        /// agents of a group told the run (item 4342), a folded row each.
        case workReport = "n2-work-report"
        /// The working chat before Dot said anything of its own (item 2573): its newest step only thought, so Dot's first
        /// words stand alone under the owner's message, the one bubble the run's words later take the place of.
        case firstWords = "n2-first-words"
        /// A chat whose tasks stand among its messages (item 4046): one done, its answer under the later question; one at
        /// work, with words sent on to it and words waiting for it; one that waits for the owner; one that failed. No run
        /// of the chat's own works, so the composer's Stop is the tasks'.
        case taskLines = "n2-task-lines"
        /// A reopened chat with a split, a hold and its release; the split opens the other fixture chat (item 4183).
        case taskHistory = "n2-task-history"
        /// The same chat, arrived at as by the waiting task's notification: its line in the chat and its sheet open, with
        /// the question, no message box and the sheet's own Stop.
        case taskSheet = "n2-task-sheet"
        /// The same arrival while the task is still running but its card has already been committed (item 4213).
        case taskPendingSheet = "n2-task-pending-sheet"
        /// The same chat after its Stop, its queue sheet open: a message of its own and one for a task, both held.
        case taskQueue = "n2-task-queue"
        /// The working chat of `n2-chat`, with its two helpers, as a team's group chat with another chat of the team
        /// (the owner's shot of 2026-12-07): no strip of the helpers' chats under the header, the composer's Chats button
        /// and its sheet (`UITests/ChatUITests.swift`).
        case group = "n2-group"
        /// Dot's chat with its tasks sheet open and another chat of Dot's unread (item 3596): a task pushed from the
        /// sheet keeps the Chats segment, counting that other chat as Dot's screen does, and a tap opens the list
        /// (`UITests/ChatUITests.swift`).
        case taskChats = "n2-task-chats"
        /// The chat list with a row of every section and state (item 3519): pinned, needs you, working, starting,
        /// waiting on helpers, waiting in the background, each unseen outcome, at rest, and Dot's own work; the whole
        /// list, and (`n2-chat-rows-bot`) a bot's own list, every row in that bot's face (item 4323).
        case rows = "n2-chat-rows"
        case rowsBot = "n2-chat-rows-bot"
        /// The home over the same rows (item 3519 slice 2): its filter words with their counts — needs you,
        /// working and unread all stand above none.
        case homeFilters = "n2-home-filters"
        /// The home while the Mac is out of reach (item 3593): the one quiet line over the filter words, after the
        /// same five seconds the capsule waits, with the last contact known.
        case homeOffline = "n2-home-offline"
        /// The home of `n2-home-filters` with the rows in the compact density (item 3554): the same list with closer rows.
        case homeCompact = "n2-home-compact"
        /// The home with no chats at all, narrowed to Working (item 3562): the one empty state every filter shares, centred
        /// below the filter words; the All word shows the same state for every chat.
        case homeFilterEmpty = "n2-home-filters-empty"
        /// The home with nothing in it but Dot, every other bot hidden (item 4166): Hidden stands at the page's foot.
        case homeHidden = "n2-home-hidden"
        /// The chats list with eight chats in one section (item 3572): one working and one unread counted first, six at
        /// rest, so folded it shows three rows behind "Show more (5)".
        case chatsFold = "n2-chats-fold"
        /// The chats list at its end (item 3583): a full first window of a hundred chats, five of them hidden, open
        /// on a search only the hidden chats match, so Hidden (5) and Show more chats stand at its end.
        case chatsEnd = "n2-chats-end"
        /// The home's search open on "afternoons" (item 3577): one message find and one file find of the fixture chat.
        case searchFinds = "n2-search-finds"
        /// An edit cut off before its answer, recovered when the chat opened again (item 3531): the rewind had
        /// landed on the Mac, so its words stand in the composer and the toast says the chat went back. A fixture
        /// keeps no draft or rewind note, so the screen is handed the words as recovery would leave them.
        case recovered = "n2-recovered"
        /// Two held rewind notes for chats that are not open, recovered into their drafts at launch (item 3578):
        /// each row marks its recovered words, handed in as recovery would leave them (`recoveredAllDrafts`).
        case recoveredAll = "n2-recovered-all"
        /// A finished run the reviewer approved one step of, refused another and let a third through without asking
        /// (item 3541): with `-showAutoLines YES -showWorkTime YES` in Hide all, the approved line and the
        /// "Worked for" fold stand; the yolo step draws no line either way.
        case lines = "n2-lines"
        /// A new chat with Dot showing the day (item 3553): with `-showHomeDay YES`, the now line over the composer
        /// and, under it, the away card over the capped Today strip, from the samples handed to the view.
        case homeDay = "n2-home-day"
        /// Home with three bots and their counts (item 3573): Dot, Scout and Writer (the fixture agents), each with
        /// unread and working chats for the write picker's rows; Scout's new chat opens from it.
        case homeWrite = "n2-home-write"
        /// A new chat with Dot opening on the choices last kept (item 3582): Research on Opus, Ultrathink and fast
        /// mode on the chip, the sheet holding the kept approvals, goal mode and plan first.
        case newChatKept = "n2-new-chat-kept"
        /// Two chats wait on the owner (item 3590): one approval, one question with its topic; the band shows both,
        /// Needs you and Unread count two each.
        case homeWaiting = "n2-home-waiting"
        /// Home with work going on (items 3905 and 4131), under the Working filter: two chats wait, one works, and Stop
        /// everything stands under it.
        case homeAtWork = "n2-home-at-work"
        /// Home with the first steps card (item 3595): name and phone done, the rest left, under the filter words.
        case homeFirstSteps = "n2-home-first-steps"
        /// Dot's chat right after its first message and Dot's answer (item 3605, issue #2939): one sent message,
        /// one answer, nothing else. With `-DotNextBotChat YES` the header holds the mascot, larger and lower,
        /// over no bar background; the look is checked in dark (`-colorScheme dark`) and light.
        case firstMessage = "n2-first-message"
        /// The working chat of `n2-chat` as a named bot's chat (item 3620): Scout's face and name in the header pill,
        /// the box naming Scout — in Turkish "Scout'a yaz", with the suffix the name takes — and the call beside ⋯
        /// (item 3802). Checked in Turkish, light and dark.
        case botChat = "n2-bot-chat"
        /// The working chat of `n2-chat` after the voice service refused Talk (item 3809): the words stand over the
        /// capsule, not between it and the box. Checked in Turkish, light and dark.
        case talkRefused = "n2-talk-refused"
        /// A loaded chat with nothing in it yet (item 3645): the hero and the composer, no "Syncing…" over them.
        /// Checked in Turkish, light and dark.
        case emptyChat = "n2-empty-chat"
        /// A chat whose view has not arrived yet, the link up (item 3645): "Syncing…" stands until it loads.
        case loadingChat = "n2-loading-chat"
        /// A sent message mentioning two bots and a team beside an unknown `@word` (item 3778): Scout, Writer and
        /// Desk wear their faces and tag colours at the bubble's head, `@Nobody` stays plain; typing a mention in the
        /// box raises its tag over the composer. Checked in Turkish, light and dark.
        case mentions = "n2-mentions"
        /// How far your messages have come (item 3801): the one a run began with and one sent into it, read; one it has not
        /// read yet, in its place right after; and two short answers of Dot's that stand together.
        case ticks = "n2-ticks"
        /// A run in the middle of its work (item 3999): thoughts, words on the way, named commands with their output,
        /// pictures and a helper that came back. A tap on the live line opens it. Checked in Turkish, light and dark.
        case liveWork = "n2-live-work"
        /// A working chat whose run cut a big job into orders for its bots (item 4095): one waits for the owner, one is
        /// done, one is being checked and two are at work.
        case workOrders = "n2-work-orders"
        /// The answer of a side question in its sheet, over a working chat (item 4068).
        case sideAnswer = "n2-side-answer"
        /// A run at work that ends, then a second run at work (item 4019): the steps opened from the live line fold
        /// back as each run changes. The moments come in time (`AppModel.showStepsFoldFixture`); the UI test's
        /// scene alone, no screenshot (`UITests/ChatUITests.swift`).
        case stepsFold = "n2-steps-fold"
        /// Owner photos and pictures a run made (item 4126): one photo alone, two of the same name, six with a video
        /// and a document beside them, and three pictures the run made. The screenshot harness and the UI tests.
        case photos = "n2-photos"
        /// Two answers name row-note.md; the task also made a picture saved from its row.
        case taskFiles = "n2-task-files"

        /// The moments `n2-steps-fold` draws in turn (item 4019).
        enum StepsFoldPhase {
            case working
            case finished
            case secondRun
        }

        /// What `n2-new-chat-kept` was handed as kept (item 3582), over the fixture daemon's Opus.
        static let keptChoices: ChatSettingsDraft = ChatSettingsDraft(
            choices: ChatChoices(mode: "research", model: "claude_code:opus", effort: "high", speed: "fast", approvals: "ask", goalMode: false),
            planFirst: true, once: "ultrathink")

        /// The drafts `n2-recovered-all` shows, by chat (item 3578).
        static let recoveredAllDrafts: [String: String] = [
            "thr_rec_a": "Recovered words for the harbour chat",
            "thr_rec_b": "Recovered words for the tickets chat",
        ]

        static let thread: String = "thr_fixture"
        static let helperThread: String = "thr_h1"
        /// The task that waits in `n2-task-lines`, and the run a notification of it would name.
        static let waitingTask: TaskArrival = TaskArrival(thread: "thr_ask", run: "run_ask")

        var panel: ChatPanel? {
            switch self {
            case .queue, .queueIdle, .queueOffline, .taskQueue: .queue
            case .agents: .agents
            case .inspector: .inspector
            case .model: .model
            case .tasks, .taskChats: .tasks
            default: nil
            }
        }

        /// The Home filter a scene opens on (item 3562): Working for the empty home, nil for the default All.
        var homeFilter: HomeFilter? {
            self == .homeFilterEmpty || self == .homeAtWork ? .working : nil
        }

        /// The snapshot the scene draws.
        func snapshot(now: Double) -> EngineSnapshot { snapshot(now: now, stepsFold: .working) }

        /// The snapshot the scene draws; `stepsFold` is the moment `n2-steps-fold` has reached (item 4019).
        func snapshot(now: Double, stepsFold phase: StepsFoldPhase) -> EngineSnapshot {
            var snapshot: EngineSnapshot = .empty
            let linked: Bool = self != .offline && self != .offlineSaved && self != .offlineList && self != .queueOffline && self != .homeOffline
            snapshot.transport = linked ? .up : .offline
            snapshot.online = linked
            if self == .offlineSaved || self == .offlineList || self == .homeOffline {
                snapshot.savedAt[Self.thread] = now - 240
                snapshot.lastContact = Calendar.current.date(
                    bySettingHour: 14, minute: 5, second: 0, of: Date(timeIntervalSince1970: now)
                )?.timeIntervalSince1970
            }
            let freshness: Freshness = self == .deleted ? .deleted : self == .offline || self == .loadingChat ? .empty : self == .offlineSaved ? .cached : .live
            if self == .taskHistory {
                let shown: String = """
                    [{"id":10,"run_id":"run_trip","ts":\(now - 50),"kind":"started_beside","data":{"thread_id":"thr_hotel","run_id":"run_hotel"}},
                     {"id":11,"run_id":"run_trip","ts":\(now - 40),"kind":"reaction_hold","data":{"step":2}},
                     {"id":12,"run_id":"run_trip","ts":\(now - 20),"kind":"reaction_hold_ended","data":{"reason":"released","held_s":20}}]
                    """
                snapshot.chats[Self.thread] = historyChat(Self.thread, run: "run_trip", goal: "Find a train to Oulu", shown: shown, now: now)
                snapshot.chats["thr_hotel"] = historyChat("thr_hotel", run: "run_hotel", goal: "Compare hotels near the station", shown: "[]", now: now)
                return snapshot
            }
            if self == .team {
                snapshot.chats[Self.thread] = TeamChat.chat(now: now)
                snapshot.list = ListProjection.drawn(rows: decode(rowsJSON(now: now)))
                return snapshot
            }
            if self == .long {
                snapshot.chats[Self.thread] = ChatProjection.drawn(
                    view: decode(LongChat.viewJSON(now: now)), events: decode(LongChat.eventsJSON(now: now)), freshness: freshness)
                snapshot.list = ListProjection.drawn(rows: decode(rowsJSON(now: now)))
                return snapshot
            }
            if self != .offline && self != .loadingChat {
                let view: ThreadView = decode(viewJSON(now: now, stepsFold: phase))
                var chat: ChatProjection = ChatProjection.drawn(view: view, events: decode(eventsJSON(now: now, stepsFold: phase)), freshness: freshness)
                if self == .work { chat = chat.writing("Checking the second **calendar** now", run: "run_b") }
                if self == .thinking { chat = chat.thinking("Which of the two free afternoons suits the dentist's slots better?", step: 5, run: "run_b") }
                if self == .preparing { chat = chat.preparing(step: 5, run: "run_b") }
                if self == .liveWork { chat = chat.printing(Self.liveWorkPrinted, call: "c8", run: "run_b") }
                snapshot.chats[Self.thread] = chat
                // The task streams behind the live line and the waiting card.
                if drawsTasks {
                    snapshot.chats["thr_work"] = workingTask(now: now, freshness: freshness)
                    snapshot.chats[Self.waitingTask.thread] = ChatProjection.drawn(
                        view: decode(waitingTaskViewJSON(now: now)), events: decode(waitingTaskEventsJSON(now: now)), freshness: freshness)
                }
                // The first helper's own chat, which the Helpers sheet opens (item 1880): its run names a parent run of
                // another chat, and the chat shows that run's steps and answer.
                snapshot.chats[Self.helperThread] = ChatProjection.drawn(
                    view: decode(helperViewJSON(now: now)), events: decode(helperEventsJSON(now: now)), freshness: freshness)
                // The first task's own chat (`n2-task-chats`), pushed from the tasks sheet: it draws whole, its Chats
                // segment among it (item 3596).
                if self == .taskChats {
                    snapshot.chats["thr_lane1"] = ChatProjection.drawn(
                        view: decode(laneViewJSON(now: now)), events: decode(laneEventsJSON(now: now)), freshness: freshness)
                }
            } else {
                snapshot.chats[Self.thread] = ChatProjection(threadId: Self.thread)
            }
            if self == .refusedEdit {
                var refused = OutboxItem(id: "fixture-not-sent", action: .message(
                    thread: Self.thread, text: "Ask about parking", images: [], uploaded: [], picks: .none), createdAt: now)
                refused.phase = .failed
                refused.failure = .macDiskFull
                snapshot.outbox = [refused]
            }
            snapshot.list = ListProjection.drawn(rows: decode(rowsJSON(now: now)))
            return snapshot
        }

        private func decode<T: Decodable>(_ json: String) -> T {
            do {
                return try JSONDecoder().decode(T.self, from: Data(json.utf8))
            } catch {
                preconditionFailure("a fixture does not decode: \(error)")
            }
        }

        private var asks: String {
            switch self {
            case .stoppedAsk:
                #"""
                [{"id":"apr_s1","run_id":"run_b","created_at":1,"status":"left","tool":"ask_user","severity":"question","summary":"Which plan shall I buy?",
                  "args":{"question":"Which plan shall I buy?","multiple":false,"mid_run":true,
                    "options":[{"label":"Basic","description":"9 € a month","recommended":true},{"label":"Pro","description":"29 € a month"}]}}]
                """#
            case .asks, .homeWaiting, .homeOffline:
                #"""
                [{"id":"apr_1","run_id":"run_b","created_at":1,"status":"pending","tool":"shell","severity":"medium",
                  "summary":"Run a command that deletes the build folder and rebuilds the app",
                  "args":{"kind":"shell","target":"rm -rf ~/Projects/site/build -- --force && npm run build -- --mode=production"}},
                 {"id":"apr_2","run_id":"run_b","created_at":2,"status":"pending","tool":"ask_user","severity":"question","summary":"q",
                  "args":{"header":"Appointment","question":"Which day suits you for the dentist?","multiple":false,
                    "options":[{"label":"Tuesday afternoon","description":"14:00 or 15:30 are free","recommended":true},{"label":"Thursday morning"}]}}]
                """#
            case .posts:
                "["
                    + (1...7).map { number in
                        #"{"id":"apr_x\#(number)","run_id":"run_b","created_at":\#(number),"status":"pending","tool":"browser_act","severity":"high","summary":"click 'Post' (\#(number) of 7)","args":{"kind":"browser_click","target":"https://x.com/compose/post","flags":["public_post"],"site":"x.com"}}"#
                    }.joined(separator: ",")
                    + #",{"id":"apr_x8","run_id":"run_b","created_at":8,"status":"pending","tool":"browser_act","severity":"high","summary":"click 'Subscribe to Premium'","args":{"kind":"browser_click","target":"https://x.com/i/premium","flags":["financial"]}}]"#
            case .question:
                #"""
                [{"id":"apr_q1","run_id":"run_b","created_at":1,"status":"pending","tool":"ask_user","severity":"question","summary":"q",
                  "args":{"header":"MCP","question":"Playwright and chrome-devtools start with every launch of Dot and were not used in 14 days. Close them?","multiple":false,
                    "options":[{"label":"Keep them on","description":"Nothing changes."},{"label":"Close both","description":"Dot's own browser tools do the same; launches get faster. One tap in Settings › Connect apps turns them back on.","recommended":true}]}},
                 {"id":"apr_q2","run_id":"run_b","created_at":2,"status":"pending","tool":"ask_user","severity":"question","summary":"q",
                  "args":{"header":"Appointment","question":"Which day suits you for the dentist?","options":[{"label":"Tuesday afternoon","recommended":true},{"label":"Thursday morning"}]}},
                 {"id":"apr_q3","run_id":"run_b","created_at":3,"status":"pending","tool":"ask_user","severity":"question","summary":"q",
                  "args":{"header":"Approval","question":"Six pull requests passed the security review and the pre-push review. Which ones shall I merge?","multiple":true,
                    "options":[{"label":"#1199 Memory kinds","description":"Adds a note kind column to the database. A backup is taken first; the first start takes 36 s once."},{"label":"#1188 Webhook","description":"A signed outside trigger, reachable only from your network by default."},{"label":"#1204 Several tasks (part 1)","description":"Adds a chat lane column, off by default: nothing changes until it is turned on."}]}}]
                """#
            case .secret:
                #"""
                [{"id":"apr_3","run_id":"run_b","created_at":1,"status":"pending","tool":"ask_secret","severity":"secret","summary":"s",
                  "args":{"name":"CLOUDFLARE_API_TOKEN","label":"Cloudflare API token (DNS edit only)",
                    "why":"To add the TXT record that proves the domain is yours. Make one at dash.cloudflare.com › My Profile › API Tokens."}}]
                """#
            case .secretKeep:
                #"""
                [{"id":"apr_6","run_id":"run_b","created_at":1,"status":"pending","tool":"ask_secret","severity":"secret","summary":"s",
                  "args":{"name":"CLOUDFLARE_API_TOKEN","label":"Cloudflare API token (DNS edit only)",
                    "why":"To add the TXT record that proves the domain is yours.","keep_max_chars":2238,
                    "fields":[{"name":"CLOUDFLARE_API_TOKEN","label":"Cloudflare API token (DNS edit only)","kind":"secret","min_chars":4,"max_chars":8192}]}}]
                """#
            case .signIn:
                #"""
                [{"id":"apr_s","run_id":"run_b","created_at":1,"status":"pending","tool":"ask_secret","severity":"secret","summary":"s",
                  "args":{"name":"PASSWORD","label":"Sign in to shop.example.com as ada","why":"Dot types this.\n\nTo read the orders of this week.",
                    "dots_line":"Dot types this.","keep_max_chars":512,"sign_in":{"website":"https://shop.example.com","username":"ada"},
                    "fields":[{"name":"PASSWORD","label":"Password for shop.example.com","kind":"secret","min_chars":4,"max_chars":512}]}}]
                """#
            case .secretSaved:
                #"""
                [{"id":"apr_7","run_id":"run_b","created_at":1,"status":"pending","tool":"ask_secret","severity":"secret","summary":"s",
                  "args":{"label":"The hosting login","why":"To publish the site.","keep_max_chars":2238,
                    "fields":[{"name":"HOST_USER","label":"User name","kind":"text","min_chars":4,"max_chars":8192},
                              {"name":"HOST_PASS","label":"Password","kind":"secret","min_chars":4,"max_chars":8192,"saved":true}]}}]
                """#
            case .secrets:
                #"""
                [{"id":"apr_5","run_id":"run_b","created_at":1,"status":"pending","tool":"ask_secret","severity":"secret","summary":"s",
                  "args":{"label":"App Store Connect API key","why":"To upload the build. Users and Access › Integrations › App Store Connect API.",
                    "fields":[{"name":"ASC_ISSUER_ID","label":"Issuer ID","kind":"text","min_chars":8,"max_chars":8192},
                              {"name":"ASC_KEY_ID","label":"Key ID","kind":"secret","min_chars":8,"max_chars":8192},
                              {"name":"ASC_KEY","label":"Key file (.p8)","kind":"file","min_chars":8,"max_chars":16384}]}}]
                """#
            case .left:
                #"""
                [{"id":"apr_l1","run_id":"run_b","created_at":1,"status":"left","tool":"ask_user","severity":"question","summary":"Which plan shall I buy?",
                  "args":{"question":"Which plan shall I buy?","multiple":false,
                    "options":[{"label":"Basic","description":"9 € a month","recommended":true},{"label":"Pro","description":"29 € a month"}]}},
                 {"id":"apr_l2","run_id":"run_b","created_at":2,"status":"left","tool":"ask_user","severity":"question","summary":"What shall the site be called?",
                  "args":{"question":"What shall the site be called?","options":[],"multiple":false}},
                 {"id":"apr_l3","run_id":"run_b","created_at":3,"status":"left","tool":"ask_secret","severity":"secret","summary":"The code Stripe sent",
                  "args":{"name":"STRIPE_CODE","label":"The code Stripe sent to your phone","why":"To finish signing in to Stripe."}},
                 {"id":"apr_l4","run_id":"run_b","created_at":4,"status":"left","tool":"ask_secret","severity":"secret","summary":"The login",
                  "args":{"label":"The hosting login","why":"To publish the site.",
                    "fields":[{"name":"HOST_USER","label":"User name","kind":"text","min_chars":8,"max_chars":8192},
                              {"name":"HOST_PASS","label":"Password","kind":"secret","min_chars":8,"max_chars":8192}]}},
                 {"id":"apr_l5","run_id":"run_b","created_at":5,"status":"left","tool":"shell","severity":"high","summary":"Push the branch to GitHub",
                  "args":{"target":"git push origin main"},"kept_until":9999999999}]
                """#
            case .notices:
                #"""
                [{"id":"apr_n1","run_id":"run_b","created_at":1,"status":"pending","tool":"ask_user","severity":"question","summary":"q",
                  "args":{"header":"Appointment","question":"Which day suits you for the dentist?","multiple":false,
                    "options":[{"label":"Tuesday afternoon","recommended":true},{"label":"Thursday morning"}]}}]
                """#
            case .check:
                #"""
                [{"id":"apr_c","run_id":"run_b","created_at":1,"status":"left","tool":"browser_handoff","severity":"handoff",
                  "summary":"shop.example asks whether you are human","kept_until":9999999999,
                  "args":{"target":"https://shop.example/users/sign_in",
                    "human_check":{"url":"https://shop.example/users/sign_in","challenge":"Just a moment..."}}}]
                """#
            case .handoff:
                #"""
                [{"id":"apr_4","run_id":"run_b","created_at":1,"status":"pending","tool":"browser_click","severity":"handoff",
                  "summary":"Solve the captcha on the sign-in page of example.com","args":{}}]
                """#
            default: "[]"
            }
        }

        private var runB: String {
            switch self {
            case .failed, .failedEnds, .runEnds: "failed"
            case .stoppedAsk: "cancelled"
            case .deleted, .restated, .versions, .shownPage, .charts, .products, .postCards, .left, .check, .queueIdle, .editedFile, .recovered, .lines, .notices, .quote, .helpersFree, .background:
                "done"
            default: "running"
            }
        }

        /// `n2-failed-ends` (item 3594): a result nothing verified and a service failure, side by side.
        private func failedEndsViewJSON(now: Double) -> String {
            """
            {"revision":1,"thread":{"id":"thr_fixture","title":"Dentist and the website","source":"phone","created_at":\(now - 900),"updated_at":\(now),"agent_id":null},"summary":null,"runs":[{"id":"run_u","thread_id":"thr_fixture","goal":"Fill in the dentist's booking form for next week.","mode":"task","model":"claude_code:opus","status":"failed","created_at":\(now - 600),"finished_at":\(now - 540),"result":"","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":2100,"output_tokens":600,"approvals":"auto","end_reason":"unverified","failure_reason":"Not verified: Dot could not confirm all of it."},{"id":"run_b","thread_id":"thr_fixture","goal":"Book me the dentist for next week, afternoons if you can.","mode":"task","model":"claude_code:opus","status":"failed","created_at":\(now - 300),"finished_at":\(now - 240),"result":"","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":3212,"output_tokens":813,"approvals":"auto","failure_reason":"The service had a fault of its own. Send a message here in a while to go on."}],"older":false,"newest":null,"newest_events":[],"newest_events_cut":false,"queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},"asks":[],"helpers":[],"background":[],"reactions":[],"drafts":[]}
            """
        }

        /// The two events of `n2-failed-ends`: unverified adds no raw error; the service failure records the raw 529.
        private func failedEndsEventsJSON(now: Double) -> String {
            """
            [{"id":1,"run_id":"run_u","ts":\(now - 540),"kind":"run_finished","data":{"status":"failed","result":"","end_reason":"unverified"}},{"id":2,"run_id":"run_b","ts":\(now - 240),"kind":"run_finished","data":{"status":"failed","result":"","error":{"kind":"model","message":"The model answered HTTP 529: overloaded. Try again in a minute."}}}]
            """
        }

        /// `n2-run-ends` (items 3806 and 4048): the three runs, the newest last, which the Claude plan's limit stopped and
        /// which can go on.
        private func runEndsViewJSON(now: Double) -> String {
            let last: String =
                #"""
                {"id":"run_b","thread_id":"thr_fixture","goal":"Book me the dentist for next week, afternoons if you can.","mode":"task","model":"claude_code:opus","status":"failed","created_at":\#(now - 300),"finished_at":\#(now - 240),"result":"Your Claude plan's usage limit is reached (five hour window); it resets at 2026-12-24 15:00 EET. Dot does not move the task to another model on its own: continue it after the reset, or on another model","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":0,"output_tokens":0,"approvals":"auto","failure_reason":"Your Claude plan reached its limit for now. Continue here after it resets, or choose another model."}
                """#
            return #"""
            {"revision":1,"thread":{"id":"thr_fixture","title":"Dentist and the website","source":"phone","created_at":\#(now - 900),"updated_at":\#(now),"agent_id":null},"summary":null,"runs":[{"id":"run_c","thread_id":"thr_fixture","goal":"Run the command, killed after 900 s: sh ~/bin/watch.sh","mode":"task","model":"claude_code:opus","status":"failed","created_at":\#(now - 900),"finished_at":\#(now - 840),"result":"[exit 1 in 5.3s]\nWARN check=dns_health attempt=1\nsocks=true dns=true ok=false\nWATCH FAIL: availability check failed","parent_run_id":null,"source":"schedule","effort":"medium","input_tokens":0,"output_tokens":0,"approvals":"auto","failure_reason":"[exit 1 in 5.3s]"},{"id":"run_s","thread_id":"thr_fixture","goal":"Compare the three hotels near the harbour.","mode":"task","model":"claude_code:opus","status":"cancelled","created_at":\#(now - 600),"finished_at":\#(now - 540),"result":"The run was stopped.","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":0,"output_tokens":0,"approvals":"auto"},\#(last)],"older":false,"newest":{"run":\#(last),"title":"Dentist and the website","active":false,"held":false,"choices":null,"resumable":true,"auto_resume_at":\#(now + 4_500)},"newest_events":[],"newest_events_cut":false,"queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},"asks":[],"helpers":[],"background":[],"reactions":[],"drafts":[]}
            """#
        }

        private func runEndsEventsJSON(now: Double) -> String {
            #"""
            [{"id":1,"run_id":"run_c","ts":\#(now - 840),"kind":"run_finished","data":{"status":"failed","result":"[exit 1 in 5.3s]\nWARN check=dns_health attempt=1\nsocks=true dns=true ok=false\nWATCH FAIL: availability check failed"}},{"id":2,"run_id":"run_s","ts":\#(now - 580),"kind":"model_switched","data":{"from":"anthropic:claude-sonnet-5-6","to":"anthropic:claude-sonnet-5-5","reason":"rate limited"}},{"id":5,"run_id":"run_s","ts":\#(now - 560),"kind":"scope_added","data":{"program":"Harbour Hotels","hosts":["harbour.example","api.harbour.example"],"created":true}},{"id":3,"run_id":"run_s","ts":\#(now - 540),"kind":"run_finished","data":{"status":"cancelled","result":"The run was stopped."}},{"id":4,"run_id":"run_b","ts":\#(now - 240),"kind":"run_finished","data":{"status":"failed","result":"","error":{"kind":"plan_limit","message":"Your Claude plan's usage limit is reached (five hour window); it resets at 2026-12-24 15:00 EET. Dot does not move the task to another model on its own: continue it after the reset, or on another model","context":{"resets_at":\#(now + 5400)}}}}]
            """#
        }

        /// `n2-first-message` (item 3605): the one run of a chat that has just begun, done, its answer kept.
        private func firstMessageViewJSON(now: Double) -> String {
            """
            {"revision":1,"thread":{"id":"thr_fixture","title":"A first chat","source":"phone","created_at":\(now - 300),"updated_at":\(now),"agent_id":null},"summary":null,"runs":[{"id":"run_a","thread_id":"thr_fixture","goal":"Hello Dot, what can you do for me?","mode":"task","model":"claude_code:opus","status":"done","created_at":\(now - 240),"finished_at":\(now - 180),"result":"Hello! I can keep an eye on your Mac, run tasks while you are away, and answer here whenever you write.","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":1200,"output_tokens":240,"approvals":"auto"}],"older":false,"newest":null,"newest_events":[],"newest_events_cut":false,"queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},"asks":[],"helpers":[],"background":[],"reactions":[],"drafts":[]}
            """
        }

        /// The one event of `n2-first-message`: the answer, as the run finished with it.
        private func firstMessageEventsJSON(now: Double) -> String {
            """
            [{"id":1,"run_id":"run_a","ts":\(now - 180),"kind":"run_finished","data":{"status":"done","result":"Hello! I can keep an eye on your Mac, run tasks while you are away, and answer here whenever you write."}}]
            """
        }

        /// `n2-empty-chat` (item 3645): a loaded view with no runs, asks or helpers.
        private func emptyChatViewJSON(now: Double) -> String {
            """
            {"revision":1,"thread":{"id":"thr_fixture","title":"A new chat","source":"phone","created_at":\(now - 60),"updated_at":\(now),"agent_id":null},"summary":null,"runs":[],"older":false,"newest":null,"newest_events":[],"newest_events_cut":false,"queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},"asks":[],"helpers":[],"background":[],"reactions":[],"drafts":[]}
            """
        }

        /// `n2-mentions` (item 3778): one sent message mentioning the fixture bots Scout and Writer and the team
        /// Desk (`SettingsFixture`) beside an unknown `@Nobody`, done, its answer kept.
        private func mentionsViewJSON(now: Double) -> String {
            """
            {"revision":1,"thread":{"id":"thr_fixture","title":"Mentions","source":"phone","created_at":\(now - 300),"updated_at":\(now),"agent_id":null},"summary":null,"runs":[{"id":"run_a","thread_id":"thr_fixture","goal":"@Scout and @Writer check the leads with @Desk, and @Nobody stays plain","mode":"task","model":"claude_code:opus","status":"done","created_at":\(now - 240),"finished_at":\(now - 180),"result":"Scout and the Desk team are on it.","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":1200,"output_tokens":240,"approvals":"auto"}],"older":false,"newest":null,"newest_events":[],"newest_events_cut":false,"queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},"asks":[],"helpers":[],"background":[],"reactions":[],"drafts":[]}
            """
        }

        /// `n2-quote` (item 3863): two of the owner's messages that each answer one, a short and a long.
        private func quoteViewJSON(now: Double) -> String {
            #"""
            {"revision":1,"thread":{"id":"thr_fixture","title":"Oulu trip","source":"phone","created_at":\#(now - 900),"updated_at":\#(now),"agent_id":null},"summary":null,"runs":[{"id":"run_a","thread_id":"thr_fixture","goal":"Find a train to Oulu for Friday","mode":"task","model":"claude_code:opus","status":"done","created_at":\#(now - 840),"finished_at":\#(now - 780),"result":"","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":1200,"output_tokens":240,"approvals":"auto"},{"id":"run_b","thread_id":"thr_fixture","goal":"> There are **four trains** on Friday. The 13:22 is the fastest, with one change in Tampere; the 7:19 has none but takes an hour longer.\n\nThe 7:19","mode":"task","model":"claude_code:opus","status":"done","created_at":\#(now - 600),"finished_at":\#(now - 540),"result":"","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":1200,"output_tokens":240,"approvals":"auto"},{"id":"run_c","thread_id":"thr_fixture","goal":"> Find a train to Oulu for Friday\n\nAnd one back on Sunday evening, not after nine, with a seat by the window.","mode":"task","model":"claude_code:opus","status":"done","created_at":\#(now - 300),"finished_at":\#(now - 240),"result":"","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":1200,"output_tokens":240,"approvals":"auto"}],"older":false,"newest":null,"newest_events":[],"newest_events_cut":false,"queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},"asks":[],"helpers":[],"background":[],"reactions":[],"drafts":[]}
            """#
        }

        private func quoteEventsJSON(now: Double) -> String {
            #"""
            [{"id":1,"run_id":"run_a","ts":\#(now - 780),"kind":"run_finished","data":{"status":"done","result":"There are **four trains** on Friday. The 13:22 is the fastest, with one change in Tampere; the 7:19 has none but takes an hour longer."}},{"id":2,"run_id":"run_b","ts":\#(now - 540),"kind":"run_finished","data":{"status":"done","result":"The 7:19 it is: carriage 4, seat 21."}},{"id":3,"run_id":"run_c","ts":\#(now - 240),"kind":"run_finished","data":{"status":"done","result":"Sunday 18:05, home at 23:10. Shall I book both?"}}]
            """#
        }

        /// `n2-ticks` (item 3801): one run at work, begun with a message and sent three more.
        private func ticksViewJSON(now: Double) -> String {
            """
            {"revision":1,"thread":{"id":"thr_fixture","title":"Oulu trip","source":"phone","created_at":\(now - 900),"updated_at":\(now),"agent_id":null},"summary":null,"runs":[{"id":"run_a","thread_id":"thr_fixture","goal":"Find a train to Oulu for Friday","mode":"task","model":"claude_code:opus","status":"running","created_at":\(now - 600),"finished_at":null,"result":"","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":1200,"output_tokens":240,"approvals":"auto"}],"older":false,"newest":null,"newest_events":[],"newest_events_cut":false,"queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},"asks":[],"helpers":[],"background":[],"reactions":[],"drafts":[]}
            """
        }

        private func ticksEventsJSON(now: Double) -> String {
            let at: Double = now - 600
            return "["
                + [
                    #"{"id":1,"run_id":"run_a","ts":\#(at + 1),"kind":"run_started","data":{}}"#,
                    #"{"id":2,"run_id":"run_a","ts":\#(at + 20),"kind":"assistant","data":{"text":"On it.","step":1}}"#,
                    #"{"id":3,"run_id":"run_a","ts":\#(at + 60),"kind":"assistant","data":{"text":"There are four trains on Friday; the 13:22 is the fastest.","step":2}}"#,
                    #"{"id":4,"run_id":"run_a","ts":\#(at + 120),"kind":"steer","data":{"text":"Morning would be better"}}"#,
                    #"{"id":5,"run_id":"run_a","ts":\#(at + 120),"kind":"steer_seen","data":{"reaction":"👋"}}"#,
                    #"{"id":6,"run_id":"run_a","ts":\#(at + 180),"kind":"tool_call","data":{"call_id":"t1","tool":"browser_open","args":{"url":"https://trains.example"}}}"#,
                    #"{"id":7,"run_id":"run_a","ts":\#(at + 240),"kind":"steer","data":{"text":"And a window seat"}}"#,
                    #"{"id":8,"run_id":"run_a","ts":\#(at + 250),"kind":"steer","data":{"text":"In the quiet carriage if there is one left, please"}}"#,
                ].joined(separator: ",") + "]"
        }

        private func historyChat(_ thread: String, run: String, goal: String, shown: String, now: Double) -> ChatProjection {
            let record = taskRunJSON(run, thread, goal, now: now, started: 60, ended: 10, status: "done")
            let json = """
                {"revision":1,"thread":{"id":"\(thread)","title":"\(goal)","source":"phone","created_at":\(now - 60),"updated_at":\(now),"agent_id":null},
                 "summary":null,"runs":[\(record)],"older":false,"newest":null,"newest_events":[],"newest_events_cut":false,
                 "queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},
                 "asks":[],"helpers":[],"background":[],"reactions":[],"drafts":[],"shown_events":\(shown)}
                """
            return ChatProjection.drawn(view: decode(json), events: [], freshness: .live)
        }

        /// The view of `runs` as a chat with nothing waiting.
        private func devflowChatJSON(_ runs: [String], now: Double) -> String {
            """
            {"revision":1,"thread":{"id":"thr_fixture","title":"Site build","source":"phone","created_at":\(now - 4000),"updated_at":\(now),"agent_id":null},"summary":null,"runs":[\(runs.joined(separator: ","))],"older":false,"newest":null,"newest_events":[],"newest_events_cut":false,"queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},"asks":[],"helpers":[],"background":[],"reactions":[],"drafts":[]}
            """
        }

        private func devflowRunJSON(_ id: String, goal: String, status: String, start: Double, end: Double?) -> String {
            """
            {"id":"\(id)","thread_id":"thr_fixture","goal":"\(goal)","mode":"task","model":"claude_code:opus","status":"\(status)","created_at":\(start),"finished_at":\(end.map { String($0) } ?? "null"),"result":"","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":1200,"output_tokens":240,"approvals":"auto"}
            """
        }

        private func devflowViewJSON(now: Double) -> String {
            devflowChatJSON(
                [devflowRunJSON("run_b", goal: "Run the unit tests and fix what fails.", status: "running", start: now - 80, end: nil)], now: now)
        }

        private func devflowEventsJSON(now: Double) -> String {
            let at: Double = now - 80
            return "["
                + [
                    #"{"id":1,"run_id":"run_b","ts":\#(at + 2),"kind":"tool_call","data":{"call_id":"d1","tool":"read_file","args":{"path":"~/Projects/site/roadmap/4096.md"}}}"#,
                    #"{"id":2,"run_id":"run_b","ts":\#(at + 4),"kind":"tool_result","data":{"call_id":"d1","ok":true,"text":"Developer mode"}}"#,
                    #"{"id":3,"run_id":"run_b","ts":\#(at + 6),"kind":"tool_call","data":{"call_id":"d2","tool":"shell","args":{"command":"rg -n flaky Tests"}}}"#,
                    #"{"id":4,"run_id":"run_b","ts":\#(at + 8),"kind":"tool_result","data":{"call_id":"d2","ok":true,"text":"Tests/CalendarTests.swift:14"}}"#,
                    #"{"id":5,"run_id":"run_b","ts":\#(at + 12),"kind":"assistant","data":{"text":"One calendar test reads the clock; I will run the whole suite.","thinking":"**Finding the failing test**\nOne test reads the clock.","step":2}}"#,
                    #"{"id":6,"run_id":"run_b","ts":\#(at + 20),"kind":"tool_call","data":{"call_id":"d3","tool":"shell","args":{"command":"swift test --filter Calendar","description":"Run the calendar tests"}}}"#,
                    #"{"id":7,"run_id":"run_b","ts":\#(at + 40),"kind":"tool_result","data":{"call_id":"d3","ok":false,"text":"1 test failed"}}"#,
                    #"{"id":8,"run_id":"run_b","ts":\#(at + 42),"kind":"assistant","data":{"text":"","thinking":"The test compares today with a fixed date. A frozen clock fixes it.","step":3}}"#,
                    #"{"id":9,"run_id":"run_b","ts":\#(at + 44),"kind":"tool_call","data":{"call_id":"d4","tool":"delegate","args":{"goal":"Check the other date tests"}}}"#,
                    #"{"id":10,"run_id":"run_b","ts":\#(at + 46),"kind":"tool_result","data":{"call_id":"d4","ok":true,"text":"Delegated run run_d4 on claude_code:opus keeps working in the background.\nYou asked for no wait."}}"#,
                    #"{"id":11,"run_id":"run_b","ts":\#(at + 50),"kind":"tool_call","data":{"call_id":"d5","tool":"write_file","args":{"path":"~/Projects/site/Tests/CalendarTests.swift"}}}"#,
                    #"{"id":12,"run_id":"run_b","ts":\#(at + 52),"kind":"tool_result","data":{"call_id":"d5","ok":true,"text":"written"}}"#,
                    #"{"id":13,"run_id":"run_b","ts":\#(at + 60),"kind":"tool_call","data":{"call_id":"d6","tool":"shell","args":{"command":"swift test","description":"Running the unit tests"}}}"#,
                ].joined(separator: ",") + "]"
        }

        private func devflowDoneViewJSON(now: Double) -> String {
            devflowChatJSON(
                [
                    devflowRunJSON("run_a", goal: "Find out why the site's build fails on CI and fix it.", status: "done", start: now - 3000, end: now - 2920),
                    devflowRunJSON("run_c", goal: "Add the fix to the changelog.", status: "done", start: now - 2000, end: now - 1930),
                    devflowRunJSON("run_s", goal: "Check every page's links.", status: "cancelled", start: now - 600, end: now - 520),
                ], now: now)
        }

        private func devflowDoneEventsJSON(now: Double) -> String {
            var events: [String] = []
            func add(_ run: String, _ ts: Double, _ kind: String, _ data: String) {
                events.append(#"{"id":\#(events.count + 1),"run_id":"\#(run)","ts":\#(ts),"kind":"\#(kind)","data":\#(data)}"#)
            }
            func step(_ run: String, _ ts: Double, _ call: String, _ tool: String, _ args: String, ok: Bool) {
                add(run, ts, "tool_call", #"{"call_id":"\#(call)","tool":"\#(tool)","args":\#(args)}"#)
                add(run, ts + 4, "tool_result", #"{"call_id":"\#(call)","ok":\#(ok),"text":"done"}"#)
            }
            let summary: (Int, Int) -> String = { #"{"method":"model","check":{"ok":true},"tokens_before":\#($0),"tokens_after":\#($1)}"# }
            let a: Double = now - 3000
            step("run_a", a + 2, "a1", "read_file", #"{"path":"~/Projects/site/.github/workflows/ci.yml"}"#, ok: true)
            step("run_a", a + 8, "a2", "shell", #"{"command":"npm run build"}"#, ok: false)
            add("run_a", a + 14, "assistant", #"{"text":"CI pins Node 18; the lock file needs Node 22.","step":1}"#)
            add("run_a", a + 20, "compacted", summary(182_000, 24_000))
            step("run_a", a + 24, "a3", "write_file", #"{"path":"~/Projects/site/.github/workflows/ci.yml"}"#, ok: true)
            add("run_a", a + 30, "compacted", summary(150_000, 21_000))
            step("run_a", a + 40, "a4", "shell", #"{"command":"npm test"}"#, ok: true)
            add("run_a", a + 80, "run_finished", #"{"status":"done","result":"CI uses Node 22 now; the build and the tests pass."}"#)
            let c: Double = now - 2000
            step("run_c", c + 2, "c1", "read_file", #"{"path":"~/Projects/site/CHANGELOG.md"}"#, ok: true)
            step("run_c", c + 12, "c2", "write_file", #"{"path":"~/Projects/site/CHANGELOG.md"}"#, ok: true)
            add("run_c", c + 30, "steer", #"{"text":"Bump the version too."}"#)
            add("run_c", c + 30, "steer_seen", #"{"reaction":"👋"}"#)
            step("run_c", c + 40, "c3", "write_file", #"{"path":"~/Projects/site/package.json"}"#, ok: true)
            step("run_c", c + 50, "c4", "shell", #"{"command":"npm version patch"}"#, ok: true)
            add("run_c", c + 70, "run_finished", #"{"status":"done","result":"The changelog has the fix and the version is 1.4.1."}"#)
            let s: Double = now - 600
            step("run_s", s + 2, "s1", "shell", #"{"command":"ls pages"}"#, ok: true)
            step("run_s", s + 20, "s2", "browser_open", #"{"url":"https://example.com/page1"}"#, ok: false)
            add("run_s", s + 80, "run_finished", #"{"status":"cancelled","result":"The run was stopped."}"#)
            return "[" + events.joined(separator: ",") + "]"
        }

        /// `n2-steps-fold` (item 4019): one run at work, the same run done, then a second run at work.
        private func stepsFoldViewJSON(now: Double, phase: StepsFoldPhase) -> String {
            let first: String = phase == .working
                ? """
                {"id":"run_b","thread_id":"thr_fixture","goal":"Tidy the harbour notes for Friday.","mode":"task","model":"claude_code:opus","status":"running","created_at":\(now - 180),"finished_at":null,"result":"","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":1200,"output_tokens":240,"approvals":"auto"}
                """
                : """
                {"id":"run_b","thread_id":"thr_fixture","goal":"Tidy the harbour notes for Friday.","mode":"task","model":"claude_code:opus","status":"done","created_at":\(now - 240),"finished_at":\(now - 60),"result":"The harbour notes are tidy: forty-two lines, tides sorted.","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":1200,"output_tokens":240,"approvals":"auto"}
                """
            let second: String = phase == .secondRun
                ? """
                ,{"id":"run_c","thread_id":"thr_fixture","goal":"Check the ferry times for Saturday.","mode":"task","model":"claude_code:opus","status":"running","created_at":\(now - 30),"finished_at":null,"result":"","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":900,"output_tokens":120,"approvals":"auto"}
                """
                : ""
            return """
            {"revision":1,"thread":{"id":"thr_fixture","title":"Harbour notes","source":"phone","created_at":\(now - 900),"updated_at":\(now),"agent_id":null},"summary":null,"runs":[\(first)\(second)],"older":false,"newest":null,"newest_events":[],"newest_events_cut":false,"queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},"asks":[],"helpers":[],"background":[],"reactions":[],"drafts":[]}
            """
        }

        /// The events of `n2-steps-fold`: words and commands, two done and one at work, so the opened steps hold a
        /// group and a row; the run's end, then the second run's words and commands the same way.
        private func stepsFoldEventsJSON(now: Double, phase: StepsFoldPhase) -> String {
            let at: Double = now - 180
            var events: [String] = [
                #"{"id":1,"run_id":"run_b","ts":\#(at + 10),"kind":"assistant","data":{"text":"Reading the harbour notes first.","step":1}}"#,
                #"{"id":2,"run_id":"run_b","ts":\#(at + 20),"kind":"tool_call","data":{"call_id":"s1","tool":"shell","args":{"command":"ls ~/harbour"}}}"#,
                #"{"id":3,"run_id":"run_b","ts":\#(at + 25),"kind":"tool_result","data":{"call_id":"s1","ok":true,"text":"notes.md tides.txt"}}"#,
                #"{"id":4,"run_id":"run_b","ts":\#(at + 30),"kind":"tool_call","data":{"call_id":"s2","tool":"shell","args":{"command":"wc -l ~/harbour/notes.md"}}}"#,
                #"{"id":5,"run_id":"run_b","ts":\#(at + 35),"kind":"tool_result","data":{"call_id":"s2","ok":true,"text":"42"}}"#,
                #"{"id":6,"run_id":"run_b","ts":\#(at + 160),"kind":"tool_call","data":{"call_id":"s3","tool":"shell","args":{"command":"sort ~/harbour/tides.txt"}}}"#,
            ]
            if phase != .working {
                events.append(contentsOf: [
                    #"{"id":7,"run_id":"run_b","ts":\#(at + 170),"kind":"tool_result","data":{"call_id":"s3","ok":true,"text":"06:10 high water"}}"#,
                    #"{"id":8,"run_id":"run_b","ts":\#(at + 175),"kind":"run_finished","data":{"status":"done","result":"The harbour notes are tidy: forty-two lines, tides sorted."}}"#,
                ])
            }
            if phase == .secondRun {
                events.append(contentsOf: [
                    #"{"id":9,"run_id":"run_c","ts":\#(now - 25),"kind":"assistant","data":{"text":"Checking the ferry times now.","step":1}}"#,
                    #"{"id":10,"run_id":"run_c","ts":\#(now - 20),"kind":"tool_call","data":{"call_id":"s4","tool":"shell","args":{"command":"ls ~/ferries"}}}"#,
                    #"{"id":11,"run_id":"run_c","ts":\#(now - 18),"kind":"tool_result","data":{"call_id":"s4","ok":true,"text":"saturday.txt"}}"#,
                    #"{"id":12,"run_id":"run_c","ts":\#(now - 15),"kind":"tool_call","data":{"call_id":"s5","tool":"shell","args":{"command":"wc -l ~/ferries/saturday.txt"}}}"#,
                    #"{"id":13,"run_id":"run_c","ts":\#(now - 13),"kind":"tool_result","data":{"call_id":"s5","ok":true,"text":"18"}}"#,
                    #"{"id":14,"run_id":"run_c","ts":\#(now - 5),"kind":"tool_call","data":{"call_id":"s6","tool":"shell","args":{"command":"sort ~/ferries/saturday.txt"}}}"#,
                ])
            }
            return "[" + events.joined(separator: ",") + "]"
        }

        private func viewJSON(now: Double, stepsFold phase: StepsFoldPhase) -> String {
            if self == .stepsFold { return stepsFoldViewJSON(now: now, phase: phase) }
            if self == .taskFiles { return taskFilesViewJSON(now: now) }
            if self == .photos { return photosViewJSON(now: now) }
            if self == .devflow { return devflowViewJSON(now: now) }
            if self == .devflowDone { return devflowDoneViewJSON(now: now) }
            if self == .emptyChat { return emptyChatViewJSON(now: now) }
            if self == .ticks { return ticksViewJSON(now: now) }
            if self == .failedEnds { return failedEndsViewJSON(now: now) }
            if self == .runEnds { return runEndsViewJSON(now: now) }
            if self == .firstMessage { return firstMessageViewJSON(now: now) }
            if drawsTasks { return taskLinesViewJSON(now: now) }
            if self == .mentions { return mentionsViewJSON(now: now) }
            if self == .quote { return quoteViewJSON(now: now) }
            let queue: String =
                panel == .queue || self == .editing || self == .refusedEdit || self == .work
                ? #"[{"id":"q1","thread_id":"thr_fixture","position":1,"text":"Connect everything to real data, as a Grok-like assistant would, and keep the tool calls visible","created_at":1,"source":"phone","separate":true},{"id":"q2","thread_id":"thr_fixture","position":2,"text":"Then send me the screenshots of the new designs","created_at":2,"source":"phone"}]"#
                : "[]"
            let sourceA: String = self == .routine ? "schedule" : "phone"
            let schedules: String =
                self == .routine
                ? #"[{"schedule":{"record":{"id":"sch_1","name":"Site build check","goal":"Find out why the site's build fails on CI and fix it"}},"loop":false}]"#
                : "[]"
            let tasks: String =
                self == .tasks || self == .taskChats
                ? #"{"chat_id":"thr_fixture","chat_title":"Dentist and the website","cap":5,"tasks":[{"thread_id":"thr_fixture","title":"Dentist and the website","run_id":"run_b","status":"running","state":"working","own":true,"agent_id":"dot","agent_name":"Dot"},{"thread_id":"thr_lane1","title":"Improve my x.com account","run_id":"run_l1","status":"running","state":"working","own":false,"agent_id":"agent_social","agent_name":"Social Desk"},{"thread_id":"thr_lane2","title":"Fill in the Gistsmith form","run_id":"run_l2","status":"done","state":"waits","own":false,"agent_id":"dot","agent_name":"Dot"},{"thread_id":"thr_lane3","title":"Book the garage","run_id":"run_l3","status":"cancelled","state":"ended","own":false,"agent_id":"agent_gone","agent_name":null}]}"#
                : #"{"chat_id":"thr_fixture","chat_title":"Dentist and the website","cap":5,"tasks":[]}"#
            let secondRun: String = """
                {"id":"run_b","thread_id":"thr_fixture","goal":"Book me the dentist for next week, afternoons if you can.","mode":"task","model":"claude_code:opus","status":"\(runB)","created_at":\(now - 2475),"finished_at":null,"result":"","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":3212154,"output_tokens":8132,"approvals":"auto"}
                """
            let newest: String = panel == .queue
                ? """
                {"run":\(secondRun),"title":"Dentist and the website","active":\(runB == "running"),"held":false,"choices":null}
                """
                : "null"
            // A helper outlives the run that asked for it only where the scene is about that, and the waiting line's scene
            // is about that line alone.
            let botEnded: Bool = self == .waiting || (runB != "running" && self != .helpersFree)
            let twoAtWork: Bool = self == .helpersWait || self == .helpersFree
            let botStep: String = #"{"tool":"browser_open","target":"https://dentist.example/booking","line":"","at":\#(now - 20)}"#
            let plainStep: String = twoAtWork ? #"{"tool":"shell","target":"icalbuddy eventsFrom:today to:+7","line":"","at":\#(now - 5)}"# : "null"
            let json = """
                {"revision":7,
                 "thread":{"id":"thr_fixture","title":"Dentist and the website","source":"phone","created_at":\(now - 3600),"updated_at":\(now),"agent_id":null},
                 "summary":null,
                 "runs":[
                   {"id":"run_a","thread_id":"thr_fixture","goal":"Find out why the site's build fails on CI and fix it","mode":"task","model":"claude_code:opus","status":"done","created_at":\(now - 3000),"finished_at":\(now - 2866),"result":"","parent_run_id":null,"source":"\(sourceA)","effort":"medium","input_tokens":48210,"output_tokens":3120,"approvals":"auto"},
                   \(secondRun)
                 ],
                 "older":\(self == .earlier),"newest":\(newest),"newest_events":[],"newest_events_cut":false,
                 "queue":{"held":false,"messages":\(queue),"beside_run_id":"run_b","beside_thread_id":null},
                 "asks":\(asks),
                 "helpers":[
                   {"run_id":"run_h1","parent_run_id":"run_b","thread_id":"thr_h1","agent_id":"agent_clinic","agent_name":"Clinic Scheduler","title":"Check the dentist's free slots on their booking page","status":"\(botEnded ? "done" : "running")","started_at":\(now - 2475),"finished_at":\(botEnded ? "\(now - 1200)" : "null"),"provider":"claude_code","model":"opus","effort":"medium","step":\(botEnded ? "null" : botStep),"blocking":false,"stop":"/api/runs/run_h1/cancel"},
                   {"run_id":"run_h2","parent_run_id":"run_b","thread_id":"thr_h2","agent_id":null,"title":"Read the calendar for next week","status":"\(twoAtWork ? "running" : "done")","started_at":\(now - 2400),"finished_at":\(twoAtWork ? "null" : "\(now - 2380)"),"provider":"claude_code","model":"sonnet","effort":"low","step":\(plainStep),"blocking":\(self == .helpersWait),"stop":"/api/runs/run_h2/cancel"}
                 ],
                 "background":\(self == .background ? Self.backgroundJSON(now: now) : "[]"),
                 "reactions":[{"run_id":"run_a","message":"answer","reaction":"good"}],
                 "drafts":[],
                 "schedules":\(schedules),
                 "tasks":\(tasks)\(self == .workOrders ? Self.ordersJSON(now: now) : "")}
                """
            return json
        }

        private static func backgroundJSON(now: Double) -> String {
            #"""
            [{"kind":"command","id":"t4","title":"Build the site and run every page's checks","command":"cd ~/Projects/site && npm run build && npm test -- --reporter dot \u003e /tmp/site.log\ngit add -A && git commit -m \"The booking page loads on a slow phone\"\nfor page in home booking contact prices; do\n  curl -fsS \"https://site.example/$page\" \u003e /dev/null || echo \"$page fails\"\ndone","started_at":\#(now - 134)},
             {"kind":"command","id":"t5","title":"gh pr checks 554 --watch","command":"gh pr checks 554 --watch","started_at":\#(now - 42)}]
            """#
        }

        private func eventsJSON(now: Double, stepsFold phase: StepsFoldPhase) -> String {
            if drawsTasks {
                return #"[{"id":1,"run_id":"run_q","ts":\#(now - 690),"kind":"run_finished","data":{"status":"done","result":"Sunny in the morning, 4°, with rain from three in the afternoon."}}]"#
            }
            if self == .stepsFold { return stepsFoldEventsJSON(now: now, phase: phase) }
            if self == .taskFiles {
                return #"[{"id":1,"run_id":"run_parent_file","ts":\#(now - 20),"kind":"run_finished","data":{"status":"done","result":"Parent: `row-note.md`."}}]"#
            }
            if self == .photos { return photosEventsJSON(now: now) }
            if self == .devflow { return devflowEventsJSON(now: now) }
            if self == .devflowDone { return devflowDoneEventsJSON(now: now) }
            if self == .emptyChat { return "[]" }
            if self == .modelWait {
                return #"[{"id":19,"run_id":"run_b","ts":\#(now - 3),"kind":"first_words","data":{"text":"Looking into it…"}},{"id":20,"run_id":"run_b","ts":\#(now),"kind":"model_waiting","data":{"spent":"rate limited","retry_in_s":600,"offline":null}}]"#
            }
            if self == .compacting {
                return #"[{"id":19,"run_id":"run_b","ts":\#(now - 90),"kind":"compacted","data":{"method":"mechanical","check":null}},{"id":20,"run_id":"run_b","ts":\#(now - 60),"kind":"assistant","data":{"text":"Next week's calendar is read; the dentist's page is next.","step":4,"tool_calls":[]}},{"id":21,"run_id":"run_b","ts":\#(now),"kind":"compacting","data":{"summarised_messages":120}}]"#
            }
            if self == .failedEnds { return failedEndsEventsJSON(now: now) }
            if self == .runEnds { return runEndsEventsJSON(now: now) }
            if self == .firstMessage { return firstMessageEventsJSON(now: now) }
            if self == .ticks { return ticksEventsJSON(now: now) }
            if self == .quote { return quoteEventsJSON(now: now) }
            if self == .mentions {
                return """
                [{"id":1,"run_id":"run_a","ts":\(now - 180),"kind":"run_finished","data":{"status":"done","result":"Scout and the Desk team are on it."}}]
                """
            }
            if self == .liveWork { return Self.liveWorkEventsJSON(now: now) }
            let a: Double = now - 3000
            let b: Double = now - 2475
            var events: [String] = [
                #"{"id":1,"run_id":"run_a","ts":\#(a),"kind":"tool_call","data":{"call_id":"a1","tool":"read_file","args":{"path":"~/Projects/site/.github/workflows/ci.yml"}}}"#,
                #"{"id":2,"run_id":"run_a","ts":\#(a + 4),"kind":"tool_result","data":{"call_id":"a1","ok":true,"text":"name: ci\non: push"}}"#,
                #"{"id":3,"run_id":"run_a","ts":\#(a + 5),"kind":"tool_call","data":{"call_id":"a2","tool":"shell","args":{"command":"npm run build"}}}"#,
                #"{"id":4,"run_id":"run_a","ts":\#(a + 60),"kind":"tool_result","data":{"call_id":"a2","ok":true,"text":"built in 41 s"}}"#,
                #"{"id":5,"run_id":"run_a","ts":\#(a + 61),"kind":"tool_call","data":{"call_id":"a3","tool":"read_file","args":{"path":"~/Projects/site/package.json"}}}"#,
                #"{"id":6,"run_id":"run_a","ts":\#(a + 62),"kind":"tool_result","data":{"call_id":"a3","ok":true,"text":"{}"}}"#,
                #"{"id":7,"run_id":"run_a","ts":\#(a + 63),"kind":"tool_call","data":{"call_id":"a4","tool":"shell","args":{"command":"npm test"}}}"#,
                #"{"id":8,"run_id":"run_a","ts":\#(a + 134),"kind":"tool_result","data":{"call_id":"a4","ok":true,"text":"42 passed"}}"#,
                ###"{"id":9,"run_id":"run_a","ts":\###(a + 134),"kind":"run_finished","data":{"status":"done","result":"## Fixed\nThe build failed because **Node 18** was pinned on CI while the lock file needs Node 22.\n\n| Agent | Job |\n|---|---|\n| Invention Scout | Checks a lost invention against two independent sources and lists the Commons images with their licences → `research/<date>-<slug>.md` |\n| Story Scripter | Writes 9 scenes of 130–145 words in English to `script.json` (the hook in the first 3 s, an ironic close) |\n| Channel Analyst | Measures the weekly views |\n\n```yaml\n- uses: actions/setup-node@v4\n  with:\n    node-version: 22\n```\n\nhttps://github.com/example/site/pull/1012 merged, see [Node's release notes](https://nodejs.org/en/blog) for 22. The notes are in `~/Desktop/ci-notes.md`."}}"###,
                #"{"id":19,"run_id":"run_b","ts":\#(b + 1),"kind":"first_words","data":{"text":"Looking at next week's calendar first.","model":"fast"}}"#,
                #"{"id":20,"run_id":"run_b","ts":\#(b + 2),"kind":"plan","data":{"steps":[{"text":"Read next week's calendar","status":"done"},{"text":"Find free afternoon slots at the dentist","status":"in_progress"},{"text":"Book the slot you choose","status":"pending"}]}}"#,
                #"{"id":21,"run_id":"run_b","ts":\#(b + 3),"kind":"tool_call","data":{"call_id":"b1","tool":"message_agent","args":{"agent":"Clinic Scheduler","message":"Check the dentist's free slots on their booking page"}}}"#,
                #"{"id":22,"run_id":"run_b","ts":\#(b + 4),"kind":"tool_result","data":{"call_id":"b1","ok":true,"text":"Clinic Scheduler (run run_h1) started on its part and works at the same time as the other agents. Its reply will reach this chat as a note from Dot."}}"#,
                #"{"id":23,"run_id":"run_b","ts":\#(b + 30),"kind":"tool_call","data":{"call_id":"b2","tool":"browser_click","args":{"url":"https://dentist.example/booking"}}}"#,
                #"{"id":24,"run_id":"run_b","ts":\#(b + 34),"kind":"tool_result","data":{"call_id":"b2","ok":true,"text":"clicked Next week","images":[]}}"#,
                #"{"id":25,"run_id":"run_b","ts":\#(b + 40),"kind":"tool_call","data":{"call_id":"b3","tool":"shell","args":{"command":"icalbuddy eventsFrom:today to:+7"}}}"#,
                #"{"id":26,"run_id":"run_b","ts":\#(b + 41),"kind":"tool_result","data":{"call_id":"b3","ok":false,"text":"icalbuddy: command not found"}}"#,
                #"{"id":27,"run_id":"run_b","ts":\#(b + 42),"kind":"assistant","data":{"text":"Your Tuesday and Thursday afternoons are free; the dentist shows two slots.","thinking":"Compare the calendar with the dentist's free slots before answering.","step":4}}"#,
                #"{"id":28,"run_id":"run_b","ts":\#(b + 43),"kind":"tool_call","data":{"call_id":"b4","tool":"wait_until","args":{"command":"test -f /tmp/slots"}}}"#,
            ]
            if self == .jank { events.insert(contentsOf: jankEvents(at: b), at: events.count - 1) }
            if self == .waiting {
                // The wait checks a background export: the command and its checks are what the line and its detail name.
                events = events.map { line in
                    line.contains(#""call_id":"b4""#)
                        ? #"{"id":28,"run_id":"run_b","ts":\#(b + 43),"kind":"tool_call","data":{"call_id":"b4","tool":"wait_until","args":{"command":"test -f /tmp/export.done","every_s":15,"within_minutes":20}}}"#
                        : line
                }
            }
            if self == .firstWords {
                // The step thought and wrote nothing yet: the first words are all Dot said so far.
                events = events.map { line in
                    line.contains(#""id":27,"#)
                        ? #"{"id":27,"run_id":"run_b","ts":\#(b + 42),"kind":"assistant","data":{"text":"","thinking":"Compare the calendar with the dentist's free slots before answering.","step":4}}"#
                        : line
                }
            }
            switch self {
            case .work:
                events.append(#"{"id":29,"run_id":"run_b","ts":\#(b + 50),"kind":"steer","data":{"text":"A helper that read the calendar ended: Tuesday 14:00 and Thursday 10:30 are free.","of_dot":true}}"#)
            case .thinking, .preparing:
                // The wait came back: the model is asked again and writes its thinking, or its next call.
                events.append(#"{"id":29,"run_id":"run_b","ts":\#(b + 50),"kind":"tool_result","data":{"call_id":"b4","ok":true,"text":"ok"}}"#)
            case .asks, .homeWaiting, .homeOffline:
                events.append(#"{"id":29,"run_id":"run_b","ts":\#(b + 50),"kind":"approval_requested","data":{"approval_id":"apr_1","severity":"medium","summary":"Run a command that deletes the build folder"}}"#)
            case .stoppedAsk:
                events.append(contentsOf: [
                    #"{"id":29,"run_id":"run_b","ts":\#(b + 50),"kind":"question_left","data":{"approval_id":"apr_s1","severity":"question","summary":"Which plan shall I buy?","args":{"question":"Which plan shall I buy?","mid_run":true,"options":[{"label":"Basic","recommended":true},{"label":"Pro"}]}}}"#,
                    #"{"id":30,"run_id":"run_b","ts":\#(b + 60),"kind":"run_finished","data":{"status":"cancelled","result":"The run was stopped."}}"#,
                ])
            case .left:
                events.append(contentsOf: [
                    #"{"id":29,"run_id":"run_b","ts":\#(b + 50),"kind":"question_left","data":{"approval_id":"apr_l1","severity":"question","summary":"Which plan shall I buy?","args":{"question":"Which plan shall I buy?"}}}"#,
                    #"{"id":30,"run_id":"run_b","ts":\#(b + 51),"kind":"question_left","data":{"approval_id":"apr_l3","severity":"secret","summary":"The code Stripe sent","args":{"label":"The code Stripe sent to your phone"}}}"#,
                    #"{"id":31,"run_id":"run_b","ts":\#(b + 60),"kind":"run_finished","data":{"status":"done","result":"The site is drafted; your answers carry it on."}}"#,
                ])
            case .notices:
                events.append(contentsOf: [
                    #"{"id":29,"run_id":"run_b","ts":\#(b + 50),"kind":"approval_requested","data":{"approval_id":"apr_n0","severity":"secret","summary":"A code"}}"#,
                    #"{"id":30,"run_id":"run_b","ts":\#(b + 52),"kind":"approval_decided","data":{"approval_id":"apr_n0","status":"denied"}}"#,
                    #"{"id":31,"run_id":"run_b","ts":\#(b + 60),"kind":"run_finished","data":{"status":"done","waiting":true,"needs":"A day for the dentist","result":"Your Tuesday and Thursday afternoons are free."}}"#,
                ])
            case .posts:
                events.append(
                    #"{"id":29,"run_id":"run_b","ts":\#(b + 50),"kind":"assistant","data":{"text":"Two posts and five replies are drafted for tonight: replies to [Brandon Coates](https://x.com/brandoncoates), https://x.com/dg_codes_apps and https://x.com/rashem48.","step":5}}"#)
            case .failed:
                events.append(#"{"id":30,"run_id":"run_b","ts":\#(b + 60),"kind":"run_finished","data":{"status":"failed","result":"","error":{"kind":"model","message":"The model answered HTTP 529: overloaded. Try again in a minute."}}}"#)
            case .deleted:
                events.append(#"{"id":30,"run_id":"run_b","ts":\#(b + 60),"kind":"run_finished","data":{"status":"done","result":"Booked Tuesday 14:00."}}"#)
            case .recovered:
                events.append(#"{"id":30,"run_id":"run_b","ts":\#(b + 60),"kind":"run_finished","data":{"status":"done","result":"Tuesday 14:00 and Thursday 10:30 are free; say which and I will book it."}}"#)
            case .lines:
                events.append(contentsOf: [
                    #"{"id":29,"run_id":"run_b","ts":\#(b + 50),"kind":"approval_auto","data":{"approval_id":"apr_auto","severity":"low","summary":"Read the calendar","status":"approved","decided_by":"review"}}"#,
                    #"{"id":30,"run_id":"run_b","ts":\#(b + 52),"kind":"approval_auto","data":{"approval_id":"apr_no","severity":"high","summary":"Delete the backups","status":"denied","decided_by":"review"}}"#,
                    #"{"id":31,"run_id":"run_b","ts":\#(b + 54),"kind":"approval_auto","data":{"approval_id":"apr_yolo","severity":"low","summary":"List the files","status":"approved","decided_by":"yolo"}}"#,
                    #"{"id":32,"run_id":"run_b","ts":\#(b + 60),"kind":"run_finished","data":{"status":"done","result":"Booked Tuesday 14:00."}}"#,
                ])
            case .shownPage:
                events.append(#"{"id":30,"run_id":"run_b","ts":\#(b + 50),"kind":"page_shown","data":{"page_id":"page_0123456789ABCDEFGHIJKLMN","title":"Sales by month"}}"#)
                // The card of the free search, which Dot shows once under a search (item 4349).
                events.append(#"{"id":31,"run_id":"run_b","ts":\#(b + 51),"kind":"cards_shown","data":{"version":1,"cards":[{"kind":"action","action":"turn_on","target":"exa_free"}]}}"#)
            case .charts:
                events.append(contentsOf: [
                    #"{"id":30,"run_id":"run_b","ts":\#(b + 50),"kind":"assistant","data":{"text":"Here is how the clinic's bookings went this year, by month and by kind of visit.","step":5,"tool_calls":["show_cards"]}}"#,
                    #"{"id":31,"run_id":"run_b","ts":\#(b + 51),"kind":"cards_shown","data":{"version":1,"cards":[{"kind":"chart","title":"Bookings by month","chart_type":"line","x":["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"],"series":[{"name":"2025","values":[42,38,51,47,55,60,44,39,58,63,61,57]},{"name":"2026","values":[48,45,57,52,61,66,50,47,64,70,68,0]}],"x_label":null,"y_label":"Bookings","unit":null},{"kind":"chart","title":"Visits by kind","chart_type":"bar","x":["Check-up","Cleaning","Filling","Crown","Other"],"series":[{"name":"Morning","values":[120,95,40,12,18]},{"name":"Afternoon","values":[140,110,52,9,21]},{"name":"Evening","values":[60,45,20,3,8]}],"x_label":null,"y_label":null,"unit":"visits"},{"kind":"chart","title":"Where patients came from","chart_type":"pie","x":["Referral","Search","Walk-in","Insurance","Other"],"series":[{"name":"Patients","values":[34,28,12,18,8]}],"x_label":null,"y_label":null,"unit":"%"}]}}"#,
                    #"{"id":32,"run_id":"run_b","ts":\#(b + 52),"kind":"assistant","data":{"text":"And the clinic's floor in 3D, with the two free chairs on Tuesday afternoon marked.","step":6,"tool_calls":["show_page"]}}"#,
                    #"{"id":33,"run_id":"run_b","ts":\#(b + 53),"kind":"page_shown","data":{"page_id":"page_0123456789ABCDEFGHIJKLMN","title":"Clinic floor"}}"#,
                    #"{"id":34,"run_id":"run_b","ts":\#(b + 60),"kind":"run_finished","data":{"status":"done","result":"Bookings are up about 10 % on last year; Tuesday 14:00 is free."}}"#,
                ])
            case .products:
                events.append(contentsOf: [
                    #"{"id":30,"run_id":"run_b","ts":\#(b + 50),"kind":"assistant","data":{"text":"Options from Finland and the EU, best value first:","step":5,"tool_calls":["show_cards"]}}"#,
                    #"{"id":31,"run_id":"run_b","ts":\#(b + 51),"kind":"cards_shown","data":{"version":1,"cards":[{"kind":"products","title":"Mini PCs","items":[{"title":"Apple Mac mini M5 Pro 48 GB / 1 TB","price":2709,"currency":"EUR","store":"Verkkokauppa.com","url":"https://www.verkkokauppa.com/fi/product/1","image":null,"store_icon":null,"note":"In stock"},{"title":"Apple Mac mini M5 Pro 64 GB / 2 TB","price":3479,"currency":"EUR","store":"Verkkokauppa.com","url":"https://www.verkkokauppa.com/fi/product/2","image":null,"store_icon":null,"note":null},{"title":"GMKtec EVO-X3 Ryzen AI Max+ 395 128 GB / 2 TB","price":3599.99,"currency":"EUR","store":"GMKtec EU","url":"https://de.gmktec.com/products/evo-x3","image":null,"store_icon":null,"note":"Fits much larger models; 31B dense ~10 tok/s."},{"title":"Bosgame M5 Ryzen AI Max+ 395","price":3099,"currency":"USD","store":"Bosgame","url":"https://www.bosgame.com/products/m5","image":null,"store_icon":null,"note":"-20%"},{"title":"A link that is not https","price":10,"currency":"EUR","store":"Nowhere","url":"http://example.com/x","image":null,"store_icon":null,"note":null}]}]}}"#,
                    #"{"id":34,"run_id":"run_b","ts":\#(b + 60),"kind":"run_finished","data":{"status":"done","result":"The 48 GB Mac mini is the best value; the Ryzen boxes fit larger models."}}"#,
                ])
            case .postCards:
                events.append(contentsOf: [
                    #"{"id":30,"run_id":"run_b","ts":\#(b + 50),"kind":"assistant","data":{"text":"Two posts went out today:","step":5,"tool_calls":["show_cards"]}}"#,
                    #"{"id":31,"run_id":"run_b","ts":\#(b + 51),"kind":"cards_shown","data":{"version":1,"cards":[{"kind":"post","platform":"x","state":"posted","text":"The first thing I ask after a meeting is always the same: \"What did I promise?\"\n\nSo Dot shows your tasks first, then the decisions, then the summary.\n\nFirst 3 meetings free: example.com","author":{"name":null,"handle":"owner_x","verified":false,"avatar":null},"url":"https://x.com/owner_x/status/1","in_reply_to":null,"note":null,"media":[]},{"kind":"post","platform":"x","state":"posted","text":"Good pushback today: an agent should read a decision doc, not raw meeting notes.\n\nFair. Keeping them current is the part nobody has solved yet.","author":{"name":null,"handle":"owner_x","verified":false,"avatar":null},"url":"https://x.com/owner_x/status/2","in_reply_to":null,"note":null,"media":[]}]}}"#,
                    #"{"id":32,"run_id":"run_b","ts":\#(b + 52),"kind":"assistant","data":{"text":"Two reply drafts: [@diego](https://x.com/diego)'s decision-doc pushback and [@brandoncoates](https://x.com/brandoncoates)'s congratulations.","step":6,"tool_calls":["show_cards"]}}"#,
                    #"{"id":33,"run_id":"run_b","ts":\#(b + 53),"kind":"cards_shown","data":{"version":1,"cards":[{"kind":"post","platform":"x","state":"draft","text":"@diego Agreed, raw notes are the wrong unit for an agent. Dot already turns decisions into their own doc.","author":{"name":null,"handle":"owner_x","verified":false,"avatar":null},"url":null,"in_reply_to":{"author":{"name":"Diego Ramos","handle":"diego","verified":true,"avatar":null},"text":"@owner_x I'd rather give it a written decision than the raw notes. A short doc with the reason, rewritten when it changes, is what I want the agent to read.","url":"https://x.com/diego/status/3"},"note":"Answers his point first","media":[]},{"kind":"post","platform":"x","state":"draft","text":"Thanks! The MCP server ships with the app.","author":{"name":null,"handle":"owner_x","verified":false,"avatar":null},"url":null,"in_reply_to":{"author":{"name":"Brandon Coates","handle":"brandoncoates","verified":false,"avatar":null},"text":"@owner_x Claude on meeting notes is the path that makes sense. Congrats on the launch.","url":null},"note":null,"media":[]}]}}"#,
                    #"{"id":34,"run_id":"run_b","ts":\#(b + 60),"kind":"run_finished","data":{"status":"done","result":"Pick a draft and I'll post it."}}"#,
                ])
            case .workReport:
                events.append(contentsOf: [
                    #"{"id":29,"run_id":"run_b","ts":\#(b + 44),"kind":"tool_result","data":{"call_id":"b4","ok":true,"text":"ready"}}"#,
                    #"{"id":30,"run_id":"run_b","ts":\#(b + 45),"kind":"assistant","data":{"text":"","step":5,"tool_calls":["delegate"]}}"#,
                    #"{"id":31,"run_id":"run_b","ts":\#(b + 46),"kind":"tool_call","data":{"call_id":"b5","tool":"delegate","args":{"goal":"You are a narrow benchmark helper. Work in the repository cadence-voice.","wait":false}}}"#,
                    #"{"id":32,"run_id":"run_b","ts":\#(b + 47),"kind":"tool_result","data":{"call_id":"b5","tool":"delegate","ok":false,"refused":false,"steered":true,"text":"the team may have an agent for this: send the part to the agent whose role fits it with message_agent (or assign_work), not to delegate.","images":[],"seconds":0.01}}"#,
                    #"{"id":33,"run_id":"run_b","ts":\#(b + 48),"kind":"steer","data":{"text":"[Note from Dot: work order wo_mx6bz5kt_f648ad (\"How a local voice session can be a Dot chat, and how Dot's SVG character is driven\"), attempt 1 by Research Desk, ended as done and waits for your review. Judge its answer against what done means with review_work.]\n<agent_reply nonce=\"791ac87582117c69\">\nThe research file is at `docs/research/local-voice/dot-integration.md`. It is 113 lines.\n</agent_reply nonce=\"791ac87582117c69\">","files":[],"vouches":false,"tainted":true,"reaction":"note","of_dot":true,"source":"work_report","order_id":"wo_mx6bz5kt_f648ad","order_title":"How a local voice session can be a Dot chat, and how Dot's SVG character is driven","agent":"Research Desk","agent_id":"agent_research","ended_as":"done","report":"The research file is at `docs/research/local-voice/dot-integration.md`. It is 113 lines (under the 160 limit).\n\n- **A1 (chat and auth):** `POST /api/runs` starts or continues a chat."}}"#,
                    #"{"id":34,"run_id":"run_b","ts":\#(b + 49),"kind":"steer","data":{"text":"[group chat] X Radar finished its part and said this in the group.\n<peer_message nonce=\"b7\" from=\"X Radar\">\n**8 aday** hazır, en iyi ikisi:\n1. [@not_sacke](https://x.com): iki ajana aynı hata\n2. [@0xfflock](https://x.com): körlemesine prompt\n</peer_message nonce=\"b7\">\nUse it.","files":[],"vouches":false,"reaction":"quiet","of_dot":true,"of_peer":true}}"#,
                    #"{"id":35,"run_id":"run_b","ts":\#(b + 50),"kind":"steer","data":{"text":"[group chat] X Editor, an agent of the team, wrote to you in the group while you work.\n<peer_message nonce=\"b8\" from=\"X Editor\">\nİlk taslak 08:45'ten önce gitmeli.\n</peer_message nonce=\"b8\">\nGo on.","files":[],"vouches":false,"reaction":"quiet","of_dot":true,"of_peer":true}}"#,
                ])
            case .helpersWait, .helpersFree:
                events.append(contentsOf: [
                    #"{"id":29,"run_id":"run_b","ts":\#(b + 44),"kind":"tool_result","data":{"call_id":"b4","ok":true,"text":"ready"}}"#,
                    #"{"id":30,"run_id":"run_b","ts":\#(b + 45),"kind":"assistant","data":{"text":"","step":5,"tool_calls":["delegate"]}}"#,
                    #"{"id":31,"run_id":"run_b","ts":\#(b + 46),"kind":"tool_call","data":{"call_id":"b5","tool":"delegate","args":{"goal":"Read the calendar for next week. Say which afternoons are free."}}}"#,
                ])
                if self == .helpersFree {
                    events.append(contentsOf: [
                        #"{"id":32,"run_id":"run_b","ts":\#(b + 77),"kind":"tool_result","data":{"call_id":"b5","ok":true,"text":"Delegated run run_h2 on claude_code:sonnet keeps working in the background.\nYou asked for no wait. It was not stopped."}}"#,
                        #"{"id":33,"run_id":"run_b","ts":\#(b + 80),"kind":"run_finished","data":{"status":"done","result":"The slots and your calendar are being checked. I will tell you which afternoon suits both."}}"#,
                    ])
                }
            case .background:
                events.append(contentsOf: [
                    #"{"id":29,"run_id":"run_b","ts":\#(b + 44),"kind":"tool_result","data":{"call_id":"b4","ok":true,"text":"ready"}}"#,
                    #"{"id":33,"run_id":"run_b","ts":\#(b + 80),"kind":"run_finished","data":{"status":"done","result":"The build and the checks run in the background. I will tell you when they end."}}"#,
                ])
            case .versions:
                let first: String = "**Tuesday 14:00** suits you best: the afternoon is free until six, and the clinic is ten minutes from the office. Thursday 10:30 is the second choice, but it cuts the design review in two, so you would have to move that first.\\n\\n1. Tuesday 14:00 with Dr. Lind\\n2. Thursday 10:30 with Dr. Aalto"
                let second: String = "Both slots are still open on the booking page. Tuesday 14:00 leaves the rest of your day as it is. Thursday 10:30 falls in the design review with four other people, so it needs a new time for all of you. I would take Tuesday, and keep Thursday only if Dr. Aalto matters to you."
                let last: String = "Take **Tuesday 14:00** with Dr. Lind: your afternoon is free, and nothing has to move. Thursday 10:30 would cut the design review."
                events.append(contentsOf: [
                    #"{"id":29,"run_id":"run_b","ts":\#(b + 44),"kind":"tool_result","data":{"call_id":"b4","ok":true,"text":"ready"}}"#,
                    #"{"id":30,"run_id":"run_b","ts":\#(b + 50),"kind":"assistant","data":{"text":"\#(first)","step":5,"tool_calls":[],"finish":"stop"}}"#,
                    #"{"id":31,"run_id":"run_b","ts":\#(b + 60),"kind":"assistant","data":{"text":"\#(second)","step":6,"tool_calls":["finish"]}}"#,
                    #"{"id":32,"run_id":"run_b","ts":\#(b + 60),"kind":"tool_call","data":{"call_id":"f1","tool":"finish","args":{"answer":"\#(last)"}}}"#,
                    #"{"id":33,"run_id":"run_b","ts":\#(b + 61),"kind":"tool_result","data":{"call_id":"f1","ok":true,"text":"done"}}"#,
                    #"{"id":34,"run_id":"run_b","ts":\#(b + 61),"kind":"run_finished","data":{"status":"done","result":"\#(last)"}}"#,
                ])
            case .restated:
                events.append(contentsOf: [
                    #"{"id":30,"run_id":"run_b","ts":\#(b + 50),"kind":"assistant","data":{"text":"Booked: Tuesday at 14:00 with Dr. Lind. ","step":5,"tool_calls":[]}}"#,
                    #"{"id":31,"run_id":"run_b","ts":\#(b + 52),"kind":"assistant","data":{"text":"","step":6,"tool_calls":["finish"]}}"#,
                    #"{"id":32,"run_id":"run_b","ts":\#(b + 52),"kind":"tool_call","data":{"call_id":"f1","tool":"finish","args":{"answer":"Booked: Tuesday at 14:00 with Dr. Lind."}}}"#,
                    #"{"id":33,"run_id":"run_b","ts":\#(b + 53),"kind":"tool_result","data":{"call_id":"f1","ok":true,"text":"done"}}"#,
                    #"{"id":34,"run_id":"run_b","ts":\#(b + 53),"kind":"run_finished","data":{"status":"done","result":"Booked: Tuesday at 14:00 with Dr. Lind.","restated":[5]}}"#,
                ])
            default:
                break
            }
            return "[" + events.joined(separator: ",") + "]"
        }

        /// Two rows of long output among short ones: 600 lines of test results and 400 of a source file, as a JSON string's
        /// escaped newlines (no quote or backslash in the lines, so the JSON stays valid).
        private func jankEvents(at b: Double) -> [String] {
            let tests: String = (1...600).map { "  PASS  suite \($0) > handles case \($0) in 12 ms, expect(received).toEqual(expected) deep equality holds" }.joined(separator: "\\n")
            let source: String = (1...400).map { "    const value\($0) = await client.fetch(path\($0), { retries: \($0 % 5), timeout: 30_000 }); // line \($0)" }.joined(separator: "\\n")
            // Words of the model between the rows, so that the rows are not read as one group ("Ran 3 commands", item 1909).
            return [
                #"{"id":40,"run_id":"run_b","ts":\#(b + 44),"kind":"tool_call","data":{"call_id":"j1","tool":"shell","args":{"command":"pnpm vitest run --reporter=verbose"}}}"#,
                #"{"id":41,"run_id":"run_b","ts":\#(b + 45),"kind":"tool_result","data":{"call_id":"j1","ok":true,"text":"\#(tests)"}}"#,
                #"{"id":42,"run_id":"run_b","ts":\#(b + 45.5),"kind":"assistant","data":{"text":"The tests pass; reading the client next.","step":5}}"#,
                #"{"id":43,"run_id":"run_b","ts":\#(b + 46),"kind":"tool_call","data":{"call_id":"j2","tool":"read_file","args":{"path":"~/Projects/site/src/client.ts"}}}"#,
                #"{"id":44,"run_id":"run_b","ts":\#(b + 47),"kind":"tool_result","data":{"call_id":"j2","ok":true,"text":"\#(source)"}}"#,
                #"{"id":45,"run_id":"run_b","ts":\#(b + 47.5),"kind":"assistant","data":{"text":"The client looks fine; checking the tree.","step":6}}"#,
                #"{"id":46,"run_id":"run_b","ts":\#(b + 48),"kind":"tool_call","data":{"call_id":"j3","tool":"shell","args":{"command":"git status --short"}}}"#,
                #"{"id":47,"run_id":"run_b","ts":\#(b + 49),"kind":"tool_result","data":{"call_id":"j3","ok":true,"text":" M src/client.ts"}}"#,
            ]
        }

        private func helperViewJSON(now: Double) -> String {
            """
            {"revision":3,
             "thread":{"id":"thr_h1","title":"Check the dentist's free slots on their booking page","source":"agent","created_at":\(now - 2475),"updated_at":\(now - 20),"agent_id":null},
             "summary":null,
             "runs":[
               {"id":"run_h1","thread_id":"thr_h1","goal":"Check the dentist's free slots on their booking page","mode":"task","model":"claude_code:opus","status":"running","created_at":\(now - 2475),"finished_at":null,"result":"","parent_run_id":"run_b","source":"agent","effort":"medium","input_tokens":9000,"output_tokens":400,"approvals":"auto"}
             ],
             "older":false,"newest":null,"newest_events":[],"newest_events_cut":false,
             "queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},
             "asks":\(self == .homeWaiting || self == .homeOffline ? Self.waitingQuestionAskJSON : "[]"),"helpers":[],"background":[],"reactions":[],"drafts":[]}
            """
        }

        /// A run of the chat or of a task of it in `n2-task-lines`; `started` and `ended` are how long ago, `ended` `nil`
        /// at work.
        private func taskRunJSON(_ id: String, _ thread: String, _ goal: String, now: Double, started: Double, ended: Double?, status: String) -> String {
            let finished: String = ended.map { "\(now - $0)" } ?? "null"
            return #"{"id":"\#(id)","thread_id":"\#(thread)","goal":"\#(goal)","mode":"task","model":"claude_code:opus","status":"\#(status)","created_at":\#(now - started),"finished_at":\#(finished),"result":"","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":12000,"output_tokens":600,"approvals":"auto"}"#
        }

        /// The chat's tasks as `n2-task-lines` and the waiting task's own view both tell them.
        private var waitingTaskStatus: String { self == .taskPendingSheet ? "running" : "blocked" }
        private var waitingTaskFlag: String { self == .taskPendingSheet ? #","waiting_for_owner":true"# : "" }

        private var taskLinesTasksJSON: String {
            #"{"chat_id":"thr_fixture","chat_title":"Dentist and the website","cap":5,"tasks":[{"thread_id":"thr_fixture","title":"Dentist and the website","run_id":"run_q","status":"done","state":"ended","own":true},{"thread_id":"thr_table","title":"Book a table","run_id":"run_table","status":"done","state":"ended","own":false},{"thread_id":"thr_work","title":"Improve my x.com account","run_id":"run_work","status":"running","state":"working","own":false},{"thread_id":"thr_ask","title":"Fill in the Gistsmith form","run_id":"run_ask","status":"\#(waitingTaskStatus)","state":"working"\#(waitingTaskFlag),"own":false},{"thread_id":"thr_garage","title":"Book the garage","run_id":"run_garage","status":"failed","state":"ended","own":false}]}"#
        }

        private var drawsTasks: Bool { self == .taskLines || self == .taskSheet || self == .taskPendingSheet || self == .taskQueue }

        private func workingTaskRunJSON(now: Double) -> String {
            taskRunJSON("run_work", "thr_work", "Improve my x.com account", now: now, started: 600, ended: nil, status: "running")
        }

        private func workingTask(now: Double, freshness: Freshness) -> ChatProjection {
            let view: String = """
                {"revision":2,
                 "thread":{"id":"thr_work","title":"Profile","source":"agent","created_at":1,"updated_at":2,"agent_id":null,"lane_of":"thr_fixture"},
                 "summary":null,"runs":[\(workingTaskRunJSON(now: now))],"older":false,"newest":null,"newest_events":[],"newest_events_cut":false,
                 "queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},
                 "asks":[],"helpers":[],"background":[],"reactions":[],"drafts":[],"schedules":[]}
                """
            let progress: String = #"[{"id":30,"run_id":"run_work","ts":\#(now - 50),"kind":"assistant","data":{"text":"Checking your recent posts.","tool_calls":["read_file"],"step":1}}]"#
            return ChatProjection.drawn(view: decode(view), events: decode(progress), freshness: freshness)
        }

        private func taskLinesViewJSON(now: Double) -> String {
            let held: Bool = self == .taskQueue
            let waiting: String =
                held ? #"{"id":"q_own","thread_id":"thr_fixture","position":1,"text":"And how windy will it be?","created_at":\#(now - 100),"source":"phone"}"# : ""
            let own: String = taskRunJSON("run_q", Self.thread, "What's the weather tomorrow?", now: now, started: 700, ended: 690, status: "done")
            let lanes: String = [
                taskRunJSON("run_table", "thr_table", "Can you get us a table for four on Friday evening?", now: now, started: 900, ended: 120, status: "done"),
                workingTaskRunJSON(now: now),
                taskRunJSON("run_ask", "thr_ask", "Fill in the Gistsmith form", now: now, started: 500, ended: nil, status: waitingTaskStatus),
                taskRunJSON("run_garage", "thr_garage", "Book the garage for Monday", now: now, started: 400, ended: 350, status: "failed"),
            ].joined(separator: ",")
            return """
                {"revision":7,
                 "thread":{"id":"thr_fixture","title":"Dentist and the website","source":"phone","created_at":\(now - 3600),"updated_at":\(now),"agent_id":null},
                 "summary":null,"runs":[\(own)],"older":false,"newest":null,"newest_events":[],"newest_events_cut":false,
                 "queue":{"held":\(held),"messages":[\(waiting)],"beside_run_id":null,"beside_thread_id":null},
                 "asks":[],"helpers":[],"background":[],"reactions":[],"drafts":[],"schedules":[],
                 "tasks":\(taskLinesTasksJSON),
                 "lane_runs":[\(lanes)],"lane_queue_held":[\(held ? "\"thr_work\"" : "")],
                 "lane_queue":[{"id":"q_work","thread_id":"thr_work","position":1,"text":"And pin the best post of the month","created_at":\(now - 200),"source":"phone"}],
                 "shown_events":[
                   {"id":10,"run_id":"run_work","ts":\(now - 300),"kind":"steer","data":{"text":"Also follow the three designers I like"}},
                   {"id":11,"run_id":"run_garage","ts":\(now - 350),"kind":"run_finished","data":{"status":"failed","result":"","error":{"kind":"model","message":"The garage's booking page did not load."}}},
                   {"id":12,"run_id":"run_table","ts":\(now - 120),"kind":"run_finished","data":{"status":"done","result":"Booked: Friday at 19:00 at Ravintola Salve, a table for four by the window."}}
                 ]}
                """
        }

        private func waitingTaskViewJSON(now: Double) -> String {
            let run: String = taskRunJSON("run_ask", "thr_ask", "Fill in the Gistsmith form", now: now, started: 500, ended: nil, status: waitingTaskStatus)
            return """
                {"revision":3,
                 "thread":{"id":"thr_ask","title":"Fill in the Gistsmith form","source":"agent","created_at":\(now - 500),"updated_at":\(now - 60),"agent_id":null,"lane_of":"thr_fixture"},
                 "summary":null,"runs":[\(run)],"older":false,"newest":null,"newest_events":[],"newest_events_cut":false,
                 "queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},
                 "asks":[{"id":"apr_form","run_id":"run_ask","created_at":1,"status":"pending","tool":"ask_user","severity":"question","summary":"Which plan shall the form name?",
                   "args":{"question":"Which plan shall the form name?","multiple":false,"mid_run":true,"options":[{"label":"Basic","recommended":true},{"label":"Pro"}]}}],
                 "helpers":[],"background":[],"reactions":[],"drafts":[],"schedules":[],
                 "tasks":\(taskLinesTasksJSON)}
                """
        }

        private func waitingTaskEventsJSON(now: Double) -> String {
            let at: Double = now - 500
            return "["
                + #"{"id":20,"run_id":"run_ask","ts":\#(at + 30),"kind":"assistant","data":{"text":"The form is filled in up to the plan.","step":1}},"#
                + #"{"id":21,"run_id":"run_ask","ts":\#(at + 40),"kind":"approval_requested","data":{"approval_id":"apr_form","severity":"question","summary":"Which plan shall the form name?","args":{"question":"Which plan shall the form name?","multiple":false,"mid_run":true,"options":[{"label":"Basic","recommended":true},{"label":"Pro"}]}}}"#
                + "]"
        }

        /// The first task's chat (`n2-task-chats`): Social Desk at work on it, its run a task of the fixture chat's.
        private func laneViewJSON(now: Double) -> String {
            """
            {"revision":2,
             "thread":{"id":"thr_lane1","title":"Improve my x.com account","source":"agent","created_at":\(now - 1800),"updated_at":\(now - 60),"agent_id":"agent_social"},
             "summary":null,
             "runs":[
               {"id":"run_l1","thread_id":"thr_lane1","goal":"Improve my x.com account","mode":"task","model":"claude_code:opus","status":"running","created_at":\(now - 1800),"finished_at":null,"result":"","parent_run_id":"run_b","source":"agent","effort":"medium","input_tokens":12000,"output_tokens":600,"approvals":"auto"}
             ],
             "older":false,"newest":null,"newest_events":[],"newest_events_cut":false,
             "queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},
             "asks":[],"helpers":[],"background":[],"reactions":[],"drafts":[]}
            """
        }

        private func laneEventsJSON(now: Double) -> String {
            let at: Double = now - 1800
            return "["
                + #"{"id":1,"run_id":"run_l1","ts":\#(at + 30),"kind":"assistant","data":{"text":"Reading the account's last posts before I suggest anything.","step":1}}"#
                + "]"
        }

        /// The question ask waiting in `thr_h1` of `n2-home-waiting` (item 3590), shown in that chat's dock.
        private static var waitingQuestionAskJSON: String {
            let topic: String = String(localized: "Pick a day", comment: "Home waiting band: a sample question's short topic (debug builds)")
            return "[{\"id\":\"apr_w1\",\"run_id\":\"run_h1\",\"created_at\":1,\"status\":\"pending\",\"tool\":\"ask_user\",\"severity\":\"question\",\"summary\":\"Which day suits you?\",\"args\":{\"header\":\"\(topic)\",\"question\":\"Which day suits you for the dentist?\",\"multiple\":false,\"options\":[{\"label\":\"Tuesday afternoon\",\"recommended\":true},{\"label\":\"Thursday morning\"}]}}]"
        }

        private func helperEventsJSON(now: Double) -> String {
            let h: Double = now - 2475
            return "["
                + #"{"id":1,"run_id":"run_h1","ts":\#(h + 10),"kind":"tool_call","data":{"call_id":"h1","tool":"browser_open","args":{"url":"https://dentist.example/booking"}}},"#
                + #"{"id":2,"run_id":"run_h1","ts":\#(h + 14),"kind":"tool_result","data":{"call_id":"h1","ok":true,"text":"opened"}},"#
                + #"{"id":3,"run_id":"run_h1","ts":\#(h + 40),"kind":"assistant","data":{"text":"The booking page lists two free afternoons next week.","step":2}}"#
                + "]"
        }

        private func rowsJSON(now: Double) -> String {
            if self == .rows || self == .rowsBot || self == .homeFilters || self == .homeCompact { return Self.chatRowsJSON(now: now) }
            if self == .homeFilterEmpty || self == .homeHidden { return "[]" }
            if self == .chatsFold { return Self.chatFoldRowsJSON(now: now) }
            if self == .recoveredAll { return Self.recoveredAllRowsJSON(now: now) }
            if self == .chatsEnd { return Self.chatEndRowsJSON(now: now) }
            if self == .homeWrite { return Self.writeRowsJSON(now: now) }
            if self == .homeWaiting || self == .homeOffline { return Self.waitingRowsJSON(now: now) }
            if self == .homeAtWork { return Self.atWorkRowsJSON(now: now) }
            return """
            [{"summary":{"id":"thr_fixture","title":"Dentist and the website","source":"phone","created_at":\(now - 3600),"updated_at":\(now),"pinned_at":null,"run_count":2,"latest_run_id":"run_b","latest_status":"running","latest_created_at":\(now - 2475),"unread":false,"actor_id":\(self == .group ? #""team_writers""# : "null"),"last_message":"Book me the dentist","last_role":"user"},"revision":7,"asks":\(self == .asks ? 2 : self == .question ? 3 : self == .posts ? 8 : self == .left ? 5 : self == .stoppedAsk ? 1 : 0)}\(self == .group ? "," + Self.otherTeamChatJSON(now: now) : self == .taskChats ? "," + Self.otherDotChatJSON(now: now) : "")]
            """
        }

        /// The rows of `n2-chats-fold` (item 3572): eight chats of one section, the recent flow. One runs and one is
        /// unread, so both count first and never fold; six are at rest, and the first fills the third row.
        private static func chatFoldRowsJSON(now: Double) -> String {
            // id, title, status, unread, last line, age
            let rows: [(String, String, String, Bool, String, Double)] = [
                ("thr_fold_work", "Working on the fold", "running", false, "Measure the section's rows", 60),
                ("thr_fold_unread", "Done, not yet seen", "done", true, "The report is ready to read", 120),
                ("thr_fold_rest1", "At rest one", "done", false, "First chat at rest", 180),
                ("thr_fold_rest2", "At rest two", "done", false, "Second chat at rest", 240),
                ("thr_fold_rest3", "At rest three", "done", false, "Third chat at rest", 300),
                ("thr_fold_rest4", "At rest four", "done", false, "Fourth chat at rest", 360),
                ("thr_fold_rest5", "At rest five", "done", false, "Fifth chat at rest", 420),
                ("thr_fold_rest6", "At rest six", "done", false, "Sixth chat at rest", 480),
            ]
            return "[" + rows.map { row -> String in
                let at: Double = now - row.5
                return "{\"summary\":{\"id\":\"\(row.0)\",\"title\":\"\(row.1)\",\"source\":\"phone\",\"created_at\":\(at - 3600),"
                    + "\"updated_at\":\(at),\"pinned_at\":null,\"run_count\":1,\"latest_run_id\":\"run_\(row.0)\","
                    + "\"latest_status\":\"\(row.2)\",\"latest_created_at\":\(at),\"unread\":\(row.3),\"actor_id\":null,"
                    + "\"last_message\":\"\(row.4)\",\"last_role\":\"assistant\"},\"revision\":1,\"asks\":0}"
            }.joined(separator: ",") + "]"
        }

        /// The rows of `n2-home-waiting` (item 3590): two waiting chats, newest first, each with the daemon's `ask`.
        private static func waitingRowsJSON(now: Double) -> String {
            let topic: String = String(localized: "Pick a day", comment: "Home waiting band: a sample question's short topic (debug builds)")
            // id, title, asks, ask preview, last line, age
            let rows: [(String, String, Int, String, String, Double)] = [
                ("thr_fixture", "Dentist and the website", 2, #"{"kind":"approval","topic":""}"#, "Book me the dentist", 30),
                ("thr_h1", "Check the dentist's free slots on their booking page", 1, #"{"kind":"question","topic":"\#(topic)"}"#, "Which day suits you?", 120),
            ]
            return "[" + rows.map { row -> String in
                let at: Double = now - row.5
                return "{\"summary\":{\"id\":\"\(row.0)\",\"title\":\"\(row.1)\",\"source\":\"phone\",\"created_at\":\(at - 3600),"
                    + "\"updated_at\":\(at),\"pinned_at\":null,\"run_count\":1,\"latest_run_id\":\"run_\(row.0)\","
                    + "\"latest_status\":\"running\",\"latest_created_at\":\(at),\"unread\":false,\"actor_id\":null,"
                    + "\"last_message\":\"\(row.4)\",\"last_role\":\"assistant\"},\"revision\":1,\"asks\":\(row.2),\"ask\":\(row.3)}"
            }.joined(separator: ",") + "]"
        }

        /// The rows of `n2-home-at-work`: two waiting, one working, one done with a command still at work (item 3891),
        /// a group chat and more chats at rest.
        private static func atWorkRowsJSON(now: Double) -> String {
            let topic: String = String(localized: "Pick a day", comment: "Home waiting band: a sample question's short topic (debug builds)")
            // id, title, status, asks, ask preview, actor, source, last line, age
            let rows: [(String, String, String, Int, String, String?, String, String, Double)] = [
                ("thr_today_wait", "Dentist and the website", "blocked", 1, "{\"kind\":\"question\",\"topic\":\"\(topic)\"}", nil, "phone", "Which day suits you?", 30),
                ("thr_today_crew", "Leads in Oulu", "done", 0, "null", "team_desk", "team", "Twelve leads, three checked", 90),
                ("thr_today_recent", "The harbour photos", "done", 0, "null", nil, "phone", "The ferry leaves at nine", 150),
                ("thr_today_older", "Train tickets", "done", 0, "null", "ag_scout", "phone", "Two seats by the window", 210),
                ("thr_today_wait2", "Send the announcement", "blocked", 1, "{\"kind\":\"approval\",\"topic\":\"\"}", "ag_writer", "phone", "May it go out?", 600),
                ("thr_today_work", "Checking the leads", "running", 0, "null", "ag_scout", "phone", "Checking the new leads", 700),
                ("thr_today_watch", "Watching the booking page", "done", 0, "null", nil, "phone", "I will keep an eye on it", 800),
            ]
            let watch: String = #"[{"kind":"command","id":"bg_today","title":"sh watch.sh","started_at":1}]"#
            return "[" + rows.map { row -> String in
                let at: Double = now - row.8
                let actor: String = row.5.map { "\"\($0)\"" } ?? "null"
                return "{\"summary\":{\"id\":\"\(row.0)\",\"title\":\"\(row.1)\",\"source\":\"\(row.6)\",\"created_at\":\(at - 3600),"
                    + "\"updated_at\":\(at),\"pinned_at\":null,\"run_count\":1,\"latest_run_id\":\"run_\(row.0)\","
                    + "\"latest_status\":\"\(row.2)\",\"latest_created_at\":\(at),\"unread\":false,\"actor_id\":\(actor),"
                    + "\"last_message\":\"\(row.7)\",\"last_role\":\"assistant\"},\"revision\":1,\"asks\":\(row.3),\"ask\":\(row.4),"
                    + "\"background\":\(row.0 == "thr_today_watch" ? watch : "[]")}"
            }.joined(separator: ",") + "]"
        }

        /// The rows of `n2-recovered-all` (item 3578): two chats at rest, neither open, each holding recovered words.
        private static func recoveredAllRowsJSON(now: Double) -> String {
            let rows: [(String, String, String, Double)] = [
                ("thr_rec_a", "Harbour photos", "The ferry leaves at nine", 300),
                ("thr_rec_b", "Train tickets", "Two seats by the window", 600),
            ]
            return "[" + rows.map { row -> String in
                let at: Double = now - row.3
                return "{\"summary\":{\"id\":\"\(row.0)\",\"title\":\"\(row.1)\",\"source\":\"phone\",\"created_at\":\(at - 3600),"
                    + "\"updated_at\":\(at),\"pinned_at\":null,\"run_count\":1,\"latest_run_id\":\"run_\(row.0)\","
                    + "\"latest_status\":\"done\",\"latest_created_at\":\(at),\"unread\":false,\"actor_id\":null,"
                    + "\"last_message\":\"\(row.2)\",\"last_role\":\"assistant\"},\"revision\":1,\"asks\":0}"
            }.joined(separator: ",") + "]"
        }

        /// The rows of `n2-chats-end` (item 3583): ninety-five chats in sight and five hidden (`hidden_at`), a full
        /// first window, so the Mac may hold older ones. The hidden chats are the harbour ones a search finds; the
        /// last of them is unread, so Hidden's fold keeps it among its three rows.
        private static func chatEndRowsJSON(now: Double) -> String {
            func row(id: String, title: String, age: Double, hidden: Bool, unread: Bool) -> String {
                let at: Double = now - age
                return "{\"summary\":{\"id\":\"\(id)\",\"title\":\"\(title)\",\"source\":\"phone\",\"created_at\":\(at - 3600),"
                    + "\"updated_at\":\(at),\"pinned_at\":null,\"hidden_at\":\(hidden ? "\(at)" : "null"),\"run_count\":1,"
                    + "\"latest_run_id\":\"run_\(id)\",\"latest_status\":\"done\",\"latest_created_at\":\(at),\"unread\":\(unread),"
                    + "\"actor_id\":null,\"last_message\":\"\(hidden ? "By the harbour" : "An older chat")\",\"last_role\":\"assistant\"},"
                    + "\"revision\":1,\"asks\":0}"
            }
            var rows: [String] = (1...95).map { row(id: "thr_end_\($0)", title: "Older chat \($0)", age: Double($0 * 60), hidden: false, unread: false) }
            let harbour: [String] = ["one", "two", "three", "four", "five"]
            rows += harbour.enumerated().map { index, word in
                row(id: "thr_hidden_harbour\(index + 1)", title: "Hidden harbour \(word)", age: Double(600 + index * 60), hidden: true, unread: index == 4)
            }
            return "[" + rows.joined(separator: ",") + "]"
        }

        /// The rows of `n2-home-write` (item 3573): Dot one unread and one working, Scout two unread and one
        /// working (its chat moved last, so it stands second), Writer one unread and none working. The bots are the
        /// fixture agents the home reads (`SettingsFixture`): Dot, Scout (`ag_scout`) and Writer (`ag_writer`).
        private static func writeRowsJSON(now: Double) -> String {
            // id, title, status, unread, actor, last line, age
            let rows: [(String, String, String, Bool, String?, String, Double)] = [
                ("thr_write_scout_work", "Checking the leads", "running", false, "ag_scout", "Checking the new leads", 60),
                ("thr_write_scout_unread1", "Leads for Friday", "done", true, "ag_scout", "Three leads are ready", 120),
                ("thr_write_scout_unread2", "Leads for Thursday", "done", true, "ag_scout", "Two more leads are ready", 180),
                ("thr_write_writer_unread", "The announcement", "done", true, "ag_writer", "The draft is ready", 240),
                ("thr_write_dot_work", "The website's week", "running", false, nil, "Rebuilding the site", 300),
                ("thr_write_dot_unread", "The dentist", "done", true, nil, "Tuesday afternoon is free", 360),
            ]
            return "[" + rows.map { row -> String in
                let at: Double = now - row.6
                let actor: String = row.4.map { "\"\($0)\"" } ?? "null"
                return "{\"summary\":{\"id\":\"\(row.0)\",\"title\":\"\(row.1)\",\"source\":\"phone\",\"created_at\":\(at - 3600),"
                    + "\"updated_at\":\(at),\"pinned_at\":null,\"run_count\":1,\"latest_run_id\":\"run_\(row.0)\","
                    + "\"latest_status\":\"\(row.2)\",\"latest_created_at\":\(at),\"unread\":\(row.3),\"actor_id\":\(actor),"
                    + "\"last_message\":\"\(row.5)\",\"last_role\":\"assistant\"},\"revision\":1,\"asks\":0}"
            }.joined(separator: ",") + "]"
        }

        /// The rows of `n2-chat-rows` (item 3519), newest first as the list orders them: one of every section and
        /// state a row can stand in, a long title and line to truncate, an old chat (its day, not its clock), a bot's
        /// and a team's chat among Dot's. Ages are seconds before `now`; a pinned row's age is its pin's.
        private static func chatRowsJSON(now: Double) -> String {
            // id, title, status, asks, unread, pinned, source, actor, last line, end reason, helpers, background, age
            let rows: [(String, String, String, Int, Bool, Bool, String, String?, String, String?, Int, String?, Double)] = [
                ("thr_pin_work", "Pinned and working", "running", 0, false, true, "phone", nil, "Rebuild the site and check every page", nil, 0, nil, 600),
                ("thr_pin_rest", "Pinned and at rest", "done", 0, false, true, "phone", nil, "The tickets are booked for Friday", nil, 0, nil, 3600),
                ("thr_ask", "Waiting for your answer", "blocked", 1, false, false, "phone", nil, "Which day suits you for the dentist?", nil, 0, nil, 300),
                ("thr_work", "Working now", "running", 0, false, false, "phone", nil, "Fix the parser and run its tests", nil, 0, nil, 420),
                ("thr_start", "Starting", "queued", 0, false, false, "phone", nil, "Summarise the week's mail", nil, 0, nil, 480),
                ("thr_helpers", "Waiting for helpers", "running", 0, false, false, "phone", nil, "Compare the three quotes", nil, 2, nil, 540),
                ("thr_background", "Waiting in the background", "done", 0, false, false, "phone", nil, "The export is running", nil, 0, "sleep 600", 660),
                ("thr_done", "Done, not yet seen", "done", 0, true, false, "phone", nil, "The newsletter is ready to send", nil, 0, nil, 900),
                ("thr_failed", "Failed, not yet seen", "failed", 0, true, false, "phone", nil, "The build broke on the last step", nil, 0, nil, 1200),
                ("thr_partly", "Partly done, not yet seen", "failed", 0, true, false, "phone", nil, "Two of the three pages are written", "partial", 0, nil, 1500),
                ("thr_unverified", "Not verified, not yet seen", "failed", 0, true, false, "phone", nil, "The form was filled and sent", "unverified", 0, nil, 1800),
                ("thr_bot", "A bot's chat", "done", 0, false, false, "phone", "agt_scribe", "Drafted the announcement", nil, 0, nil, 2100),
                ("thr_team", "A team's chat", "done", 0, true, false, "phone", "team_writers", "The week's posts are ready", nil, 0, nil, 2400),
                ("thr_long", "A very long title that the row must cut to one line without pushing its time away", "done", 0, false, false, "phone", nil,
                 "And a very long last line that the second line must cut the same way, however much of it there is", nil, 0, nil, 2700),
                ("thr_quiet", "At rest, nothing said", "done", 0, false, false, "phone", nil, "", nil, 0, nil, 90000),
                ("thr_schedule_ask", "A schedule asking", "blocked", 1, false, false, "schedule", nil, "May the morning report go out?", nil, 0, nil, 330),
                ("thr_review", "A code review at work", "running", 0, false, false, "review", nil, "Review the parser change", nil, 0, nil, 720),
                ("thr_schedule", "The morning report", "done", 0, true, false, "schedule", nil, "Three things need you today", nil, 0, nil, 3600),
            ]
            return "[" + rows.map { row in
                let at: Double = now - row.12
                let actor: String = row.7.map { "\"\($0)\"" } ?? "null"
                let reason: String = row.9.map { ",\"latest_end_reason\":\"\($0)\"" } ?? ""
                let background: String = row.11.map {
                    ",\"background\":[{\"kind\":\"command\",\"id\":\"bg_1\",\"title\":\"\($0)\",\"started_at\":\(at)}]"
                } ?? ""
                return "{\"summary\":{\"id\":\"\(row.0)\",\"title\":\"\(row.1)\",\"source\":\"\(row.6)\",\"created_at\":\(at - 3600),"
                    + "\"updated_at\":\(at),\"pinned_at\":\(row.5 ? "\(at)" : "null"),\"run_count\":1,\"latest_run_id\":\"run_\(row.0)\","
                    + "\"latest_status\":\"\(row.2)\",\"latest_created_at\":\(at),\"unread\":\(row.4),\"actor_id\":\(actor),"
                    + "\"last_message\":\"\(row.8)\",\"last_role\":\"assistant\"\(reason)},\"revision\":1,\"asks\":\(row.3),\"helpers\":\(row.10)\(background)}"
            }.joined(separator: ",") + "]"
        }

        /// Dot's other chat (`n2-task-chats`): one Dot ended and the owner has not read, so the Chats segment counts it
        /// on Dot's screen and on the task pushed over it alike (item 3596).
        private static func otherDotChatJSON(now: Double) -> String {
            #"{"summary":{"id":"thr_harbour","title":"Harbour photos","source":"phone","created_at":\#(now - 86400),"updated_at":\#(now - 7200),"pinned_at":null,"run_count":1,"latest_run_id":"run_harbour","latest_status":"done","latest_created_at":\#(now - 8000),"unread":true,"actor_id":null,"last_message":"The harbour photos are sorted","last_role":"assistant"},"revision":3,"asks":0}"#
        }

        /// The group chat's other chat (`n2-group`): one the team ended and the owner has not read. Both chats of the scene
        /// are led by the team, as the group chat's list counts a team's chats (item 2983).
        private static func otherTeamChatJSON(now: Double) -> String {
            #"{"summary":{"id":"thr_team_week","title":"The week's newsletter","source":"phone","created_at":\#(now - 86400),"updated_at":\#(now - 7200),"pinned_at":null,"run_count":1,"latest_run_id":"run_w","latest_status":"done","latest_created_at":\#(now - 8000),"unread":true,"actor_id":"team_writers","last_message":"The newsletter is ready","last_role":"assistant"},"revision":3,"asks":0}"#
        }

        /// The day `n2-home-day` shows (item 3553): three waiting (the strip caps at two), one working, one due and
        /// one ended, handed to the new chat's view; debug builds only, as the whole file is.
        static func homeDaySample(now: Double) -> ActivityView {
            func row(_ id: String, _ section: String, _ kind: String, _ title: String, _ status: String, _ since: Double) -> ActivityRow {
                ActivityRow(
                    id: id, section: section, kind: kind, title: title, detail: "", since: since, href: "#/runs/\(id)",
                    runId: id, status: status, minutes: nil, tokens: nil, steps: nil, parentRunId: nil, rootThreadId: nil,
                    actorId: nil, threadId: nil)
            }
            return ActivityView(
                waiting: [
                    row("run_w1", "waiting", "approval", "Book the dentist for Tuesday", "waiting", now - 900),
                    row("run_w2", "waiting", "question", "Which day suits you for the car service?", "waiting", now - 1800),
                    row("run_w3", "waiting", "approval", "Send the invoice to the landlord", "waiting", now - 2700),
                ],
                working: [row("run_a1", "working", "run", "Find out why the site's build fails on CI", "running", now - 600)],
                endedDelegated: [], recent: [row("run_r1", "recent", "run", "Summarise yesterday's meeting", "done", now - 7200)],
                due: [row("run_d1", "due", "schedule", "The morning brief", "scheduled", now + 3600)], generatedAt: now)
        }

        /// The away card `n2-home-day` shows over the strip (item 3553, slice 2): three runs of its own (the card
        /// caps at two), one with decisions made for the owner and a draft waiting.
        static func homeDayAwaySample(now: Double) -> AwayView {
            func run(_ id: String, _ title: String, _ status: String, _ finished: Double, _ answer: String) -> AwayRun {
                AwayRun(
                    runId: id, title: title, source: "schedule", agentId: nil, status: status, createdAt: finished - 600,
                    finishedAt: finished, answer: answer, threadId: nil)
            }
            return AwayView(
                since: now - 86400, until: now, done: 2, failed: 1, cancelled: 0, working: 0,
                runs: [
                    run("run_away1", "Check the inbox for invoices", "done", now - 3600, "Two invoices, both paid."),
                    run("run_away2", "Back up the photos", "failed", now - 7200, ""),
                    run("run_away3", "Summarise the week's calendar", "done", now - 10800, "Three meetings, one clash."),
                ],
                decisions: AwayDecisions(reviewerApproved: 2, reviewerDenied: 1, yoloApproved: 1, yoloDenied: 0),
                decisionRuns: [AwayDecisionRun(runId: "run_away1", title: "Check the inbox for invoices", reviewer: 3, yolo: 1, denied: 1)],
                drafts: 1)
        }

        /// The team whose group chat `n2-group` is.
        static let groupTeam: TeamSummary = {
            let json: String = #"{"record":{"id":"team_writers","name":"Writers","role":null,"purpose":"Writes what goes out each week"},"members":[{"id":"agt_scribe","name":"Scribe","look":null},{"id":"agt_editor","name":"Editor","look":null}],"home":null}"#
            do {
                return try JSONDecoder().decode(TeamSummary.self, from: Data(json.utf8))
            } catch {
                preconditionFailure("the group chat's team does not decode: \(error)")
            }
        }()
    }

    extension ChatFixture {
        /// The pictures `n2-photos` holds for owner attachments, by attachment id.
        @MainActor static let attachedPhotoPictures: [String: UIImage] = [
            "att_one_aaa111": picture(CGSize(width: 800, height: 600), hue: 0.08),
            "att_twoa_bbb222": picture(CGSize(width: 800, height: 600), hue: 0.28),
            "att_twob_ccc333": picture(CGSize(width: 640, height: 800), hue: 0.48),
            "att_s1_ddd001": picture(CGSize(width: 700, height: 700), hue: 0.02),
            "att_s2_ddd002": picture(CGSize(width: 700, height: 700), hue: 0.14),
            "att_s3_ddd003": picture(CGSize(width: 700, height: 700), hue: 0.26),
            "att_s4_ddd004": picture(CGSize(width: 700, height: 700), hue: 0.38),
            "att_s5_ddd005": picture(CGSize(width: 700, height: 700), hue: 0.50),
            "att_s6_ddd006": picture(CGSize(width: 700, height: 700), hue: 0.62),
        ]

        /// The pictures `n2-photos`' run made, by stored name.
        @MainActor static let madePhotoPictures: [String: UIImage] = [
            "made-a.png": picture(CGSize(width: 640, height: 480), hue: 0.72),
            "made-b.png": picture(CGSize(width: 640, height: 480), hue: 0.82),
            "made-c.png": picture(CGSize(width: 640, height: 480), hue: 0.92),
        ]

        /// The pictures `n2-live-work`'s steps gave back, by name: two wide, two tall, wider together than the phone.
        @MainActor static let liveWorkPictures: [String: UIImage] = [
            "live-sheet.png": picture(CGSize(width: 1200, height: 520), hue: 0.6),
            "live-page.png": picture(CGSize(width: 1280, height: 800), hue: 0.4),
            "live-light.png": picture(CGSize(width: 390, height: 844), hue: 0.12),
            "live-dark.png": picture(CGSize(width: 390, height: 844), hue: 0.75),
        ]

        @MainActor private static func picture(_ size: CGSize, hue: CGFloat) -> UIImage {
            let format: UIGraphicsImageRendererFormat = UIGraphicsImageRendererFormat()
            format.scale = 1
            return UIGraphicsImageRenderer(size: size, format: format).image { context in
                UIColor(hue: hue, saturation: 0.25, brightness: 0.95, alpha: 1).setFill()
                context.fill(CGRect(origin: .zero, size: size))
                for row in 0..<6 {
                    UIColor(hue: hue, saturation: 0.55, brightness: 0.55, alpha: 1).setFill()
                    let height: CGFloat = size.height / 14
                    UIBezierPath(
                        roundedRect: CGRect(x: size.width * 0.08, y: size.height * (0.1 + 0.14 * CGFloat(row)), width: size.width * (row % 2 == 0 ? 0.84 : 0.55), height: height),
                        cornerRadius: height / 3
                    ).fill()
                }
            }
        }

        /// What the command at work of `n2-live-work` printed so far (item 4021).
        private static let liveWorkPrinted: String = """
            > site@1.0.0 preview
            > vite preview --port 4173

              ➜  Local:   http://localhost:4173/
              ➜  Network: use --host to expose
            """

        /// The orders of `n2-work-orders`, as the end of the chat's view.
        private static func ordersJSON(now: Double) -> String {
            let orders: [(id: String, title: String?, status: String, agent: String, name: String)] = [
                ("wo_1", "Read the reviews of the five dentists nearest to home", "accepted", "agent_clinic", "Clinic Scheduler"),
                ("wo_2", "Compare the prices of a check-up", "in_review", "agent_social", "Social Desk"),
                ("wo_3", "Ask the clinic on Kirkkokatu for an afternoon", "escalated", "agent_clinic", "Clinic Scheduler"),
                ("wo_4", "Put the free afternoons of next week side by side", "working", "agent_clinic", "Clinic Scheduler"),
                ("wo_5", nil, "working", "agent_social", "Social Desk"),
            ]
            let rows: [String] = orders.enumerated().map { place, order in
                #"{"id":"\#(order.id)","title":\#(order.title.map { "\"\($0)\"" } ?? "null"),"status":"\#(order.status)","agent_id":"\#(order.agent)","agent_name":"\#(order.name)","run_id":"run_b","try_thread_id":"thr_\#(order.id)","handed_at":\#(now - 2000 + Double(place)),"changed_at":\#(now - 100)}"#
            }
            return #","orders":["# + rows.joined(separator: ",") + "]"
        }

        private func taskFilesViewJSON(now: Double) -> String {
            let own = taskRunJSON("run_parent_file", Self.thread, "Parent copy", now: now, started: 30, ended: 20, status: "done")
            let task = taskRunJSON("run_lane_file", "thr_lane_file", "Task copy", now: now, started: 15, ended: 5, status: "done")
            return """
                {"revision":1,"thread":{"id":"thr_fixture","title":"Two files","source":"phone","created_at":\(now - 30),"updated_at":\(now),"agent_id":null},
                 "summary":null,"runs":[\(own)],"lane_runs":[\(task)],"older":false,"newest":null,"newest_events":[],"newest_events_cut":false,
                 "queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},"asks":[],"helpers":[],"background":[],"reactions":[],"drafts":[],
                 "shown_events":[{"id":2,"run_id":"run_lane_file","ts":\(now - 10),"kind":"tool_result","data":{"call_id":"c","ok":true,"tool":"generate_image","images":["made-a.png"]}},
                                 {"id":3,"run_id":"run_lane_file","ts":\(now - 5),"kind":"run_finished","data":{"status":"done","result":"Task: `row-note.md`."}}]}
                """
        }

        /// `n2-photos`: four finished runs, the newest last.
        private func photosViewJSON(now: Double) -> String {
            func run(_ id: String, goal: String, start: Double) -> String {
                #"{"id":"\#(id)","thread_id":"thr_fixture","goal":"\#(goal)","mode":"chat","model":"claude_code:opus","status":"done","created_at":\#(start),"finished_at":\#(start + 20),"result":"","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":100,"output_tokens":40,"approvals":"auto"}"#
            }
            return """
                {"revision":1,"thread":{"id":"thr_fixture","title":"Harbour photos","source":"phone","created_at":\(now - 900),"updated_at":\(now),"agent_id":null},"summary":null,"runs":[\(run("run_one", goal: "Here is the harbour.", start: now - 400)),\(run("run_two", goal: "Two shots of the same quay.", start: now - 300)),\(run("run_six", goal: "Six pages, a clip and the notes.", start: now - 200)),\(run("run_made", goal: "Make three cards of the harbour.", start: now - 100))],"older":false,"newest":null,"newest_events":[],"newest_events_cut":false,"queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},"asks":[],"helpers":[],"background":[],"reactions":[],"drafts":[]}
                """
        }

        private func photosEventsJSON(now: Double) -> String {
            func file(_ id: String, _ name: String, _ kind: String) -> String {
                #"{"id":"\#(id)","name":"\#(name)","kind":"\#(kind)","size":1200}"#
            }
            let six: String = (1...6).map { file("att_s\($0)_ddd00\($0)", "page.jpg", "image") }.joined(separator: ",")
            return """
                [{"id":1,"run_id":"run_one","ts":\(now - 399),"kind":"attachments","data":{"files":[\(file("att_one_aaa111", "harbour.jpg", "image"))]}},
                 {"id":2,"run_id":"run_one","ts":\(now - 380),"kind":"run_finished","data":{"status":"done","result":"The harbour looks calm."}},
                 {"id":3,"run_id":"run_two","ts":\(now - 299),"kind":"attachments","data":{"files":[\(file("att_twoa_bbb222", "shot.jpg", "image")),\(file("att_twob_ccc333", "shot.jpg", "image"))]}},
                 {"id":4,"run_id":"run_two","ts":\(now - 280),"kind":"run_finished","data":{"status":"done","result":"Both shots are in."}},
                 {"id":5,"run_id":"run_six","ts":\(now - 199),"kind":"attachments","data":{"files":[\(six),\(file("att_vid_eee777", "clip.mp4", "video")),\(file("att_doc_fff888", "notes.md", "file"))]}},
                 {"id":6,"run_id":"run_six","ts":\(now - 180),"kind":"run_finished","data":{"status":"done","result":"The pages, the clip and the notes are here."}},
                 {"id":7,"run_id":"run_made","ts":\(now - 90),"kind":"tool_result","data":{"call_id":"m1","tool":"generate_image","ok":true,"text":"cards","images":["made-a.png","made-b.png","made-c.png"]}},
                 {"id":8,"run_id":"run_made","ts":\(now - 80),"kind":"run_finished","data":{"status":"done","result":"Three cards are ready."}}]
                """
        }

        fileprivate static func liveWorkEventsJSON(now: Double) -> String {
            // `-DotNextFewPictures YES`: the row of pictures narrower than the phone (item 4317).
            let few: Bool = UserDefaults.standard.bool(forKey: "DotNextFewPictures")
            let b: Double = now - 236
            let command: String = #"cat > apps/site/vite.config.ts <<'EOF'\nimport { createReadStream, existsSync } from \"node:fs\";\nimport { extname, join } from \"node:path\";\nexport default { server: { port: 4173 } };\nEOF\nnpx playwright install chromium && npm run build -- --mode=production"#
            let events: [String] = [
                #"{"id":21,"run_id":"run_b","ts":\#(b + 3),"kind":"assistant","data":{"text":"I'll look at the booking page first, then check it on a phone screen.","thinking":"**Plan the check**\nThe page is built with Vite, so a production build comes first.\nThen a picture in light and in dark.","step":1}}"#,
                #"{"id":22,"run_id":"run_b","ts":\#(b + 4),"kind":"tool_call","data":{"call_id":"c1","tool":"shell","args":{"command":"git status --short","title":"See what changed on the site"}}}"#,
                #"{"id":23,"run_id":"run_b","ts":\#(b + 5),"kind":"tool_result","data":{"call_id":"c1","ok":true,"text":"[exit 0 in 0.1s]\n M booking.html"}}"#,
                #"{"id":24,"run_id":"run_b","ts":\#(b + 6),"kind":"tool_call","data":{"call_id":"c2","tool":"read_file","args":{"path":"~/Projects/site/booking.html"}}}"#,
                #"{"id":25,"run_id":"run_b","ts":\#(b + 7),"kind":"tool_result","data":{"call_id":"c2","ok":true,"text":"<!doctype html>"}}"#,
                #"{"id":26,"run_id":"run_b","ts":\#(b + 8),"kind":"tool_call","data":{"call_id":"c3","tool":"shell","args":{"command":"npm test","title":"Run the site's tests"}}}"#,
                #"{"id":27,"run_id":"run_b","ts":\#(b + 60),"kind":"tool_result","data":{"call_id":"c3","ok":true,"text":"[exit 0 in 52.0s]\n42 passed"}}"#,
                #"{"id":28,"run_id":"run_b","ts":\#(b + 62),"kind":"assistant","data":{"text":"The tests pass. Now the pictures: light, dark and the whole page side by side.","step":2}}"#,
                #"{"id":29,"run_id":"run_b","ts":\#(b + 63),"kind":"tool_call","data":{"call_id":"c4","tool":"read_file","args":{"path":"~/Projects/site/shots/light.png"}}}"#,
                #"{"id":30,"run_id":"run_b","ts":\#(b + 64),"kind":"tool_result","data":{"call_id":"c4","ok":true,"text":"picture","images":[\#(few ? "" : #""live-page.png","#)"live-light.png"]}}"#,
                #"{"id":31,"run_id":"run_b","ts":\#(b + 65),"kind":"tool_call","data":{"call_id":"c5","tool":"read_file","args":{"path":"~/Projects/site/shots/dark.png"}}}"#,
                #"{"id":32,"run_id":"run_b","ts":\#(b + 66),"kind":"tool_result","data":{"call_id":"c5","ok":true,"text":"picture","images":["live-dark.png","live-sheet.png"]}}"#,
                #"{"id":33,"run_id":"run_b","ts":\#(b + 70),"kind":"plan","data":{"steps":[{"text":"Build the page","status":"done"},{"text":"Look at it in light and dark","status":"in_progress"},{"text":"Publish it","status":"pending"}]}}"#,
                #"{"id":34,"run_id":"run_b","ts":\#(b + 72),"kind":"tool_call","data":{"call_id":"c6","tool":"delegate","args":{"goal":"Fresh look at the booking page"}}}"#,
                #"{"id":35,"run_id":"run_b","ts":\#(b + 231),"kind":"tool_result","data":{"call_id":"c6","ok":true,"text":"Delegated run run_h3 on claude_code:opus ended as done after 9 steps.\nThe dark picture reads well; the price row is too pale in light.\nNo Verification section was reported; treat the report as a claim and check the work before you rely on it."}}"#,
                #"{"id":36,"run_id":"run_b","ts":\#(b + 232),"kind":"assistant","data":{"text":"","thinking":"The price row needs more contrast in light. I'll darken it and build again.","step":3}}"#,
                #"{"id":37,"run_id":"run_b","ts":\#(b + 233),"kind":"tool_call","data":{"call_id":"c7","tool":"shell","args":{"command":"\#(command)","title":"Set up the build and install the test browser"}}}"#,
                #"{"id":38,"run_id":"run_b","ts":\#(b + 234),"kind":"tool_result","data":{"call_id":"c7","ok":true,"text":"[exit 0 in 1.0s]\nDownloading Chrome Headless Shell\n100% of 103 MiB\ndownloaded to ~/Library/Caches/ms-playwright\nok"}}"#,
                #"{"id":39,"run_id":"run_b","ts":\#(b + 235),"kind":"tool_call","data":{"call_id":"c8","tool":"shell","args":{"command":"npm run preview -- --port 4173","title":"Open the page once more"}}}"#,
            ]
            return "[" + events.joined(separator: ",") + "]"
        }
    }

    /// The long chat of `ChatFixture.long`: turns of a working week, each an owner's message, tool rows, Dot's words and
    /// a markdown answer with every kind of block the answer draws.
    enum LongChat {
        static let turns: Int = 24

        static func viewJSON(now: Double) -> String {
            let runs: String = (0..<turns).map { turn in
                let start: Double = now - Double(turns - turn) * 600
                return #"{"id":"run_l\#(turn)","thread_id":"thr_fixture","goal":"\#(goal(turn))","mode":"task","model":"claude_code:opus","status":"done","created_at":\#(start),"finished_at":\#(start + 300),"result":"","parent_run_id":null,"source":"phone","effort":"medium","input_tokens":48210,"output_tokens":3120,"approvals":"auto"}"#
            }.joined(separator: ",")
            return """
                {"revision":7,
                 "thread":{"id":"thr_fixture","title":"The website's week","source":"phone","created_at":\(now - 86400),"updated_at":\(now),"agent_id":null},
                 "summary":null,"runs":[\(runs)],
                 "older":false,"newest":null,"newest_events":[],"newest_events_cut":false,
                 "queue":{"held":false,"messages":[],"beside_run_id":null,"beside_thread_id":null},
                 "asks":[],
                 "helpers":[
                   {"run_id":"run_lh1","parent_run_id":"run_l\(turns - 1)","thread_id":"thr_h1","agent_id":null,"title":"Check the links of every page","status":"done","started_at":\(now - 500),"finished_at":\(now - 400),"provider":"claude_code","model":"sonnet","effort":"low","step":null,"blocking":false,"stop":"/api/runs/run_lh1/cancel"},
                   {"run_id":"run_lh2","parent_run_id":"run_l\(turns - 1)","thread_id":"thr_h2","agent_id":null,"title":"Measure the pages' load times","status":"done","started_at":\(now - 500),"finished_at":\(now - 380),"provider":"claude_code","model":"sonnet","effort":"low","step":null,"blocking":false,"stop":"/api/runs/run_lh2/cancel"}
                 ],
                 "background":[],"reactions":[],"drafts":[]}
                """
        }

        static func eventsJSON(now: Double) -> String {
            var events: [String] = []
            var id: Int = 1
            func add(_ run: String, _ ts: Double, _ kind: String, _ data: String) {
                events.append(#"{"id":\#(id),"run_id":"\#(run)","ts":\#(ts),"kind":"\#(kind)","data":\#(data)}"#)
                id += 1
            }
            for turn in 0..<turns {
                let run: String = "run_l\(turn)"
                let start: Double = now - Double(turns - turn) * 600
                add(run, start + 1, "tool_call", #"{"call_id":"c\#(turn)a","tool":"read_file","args":{"path":"~/Projects/site/src/page\#(turn).tsx"}}"#)
                add(run, start + 3, "tool_result", #"{"call_id":"c\#(turn)a","ok":true,"text":"export default function Page() { return null }"}"#)
                add(run, start + 4, "assistant", #"{"text":"Read the page; running its tests next.","thinking":"The page renders nothing; check the tests first.","step":2}"#)
                add(run, start + 5, "tool_call", #"{"call_id":"c\#(turn)b","tool":"shell","args":{"command":"pnpm vitest run src/page\#(turn).test.tsx"}}"#)
                add(run, start + 40, "tool_result", #"{"call_id":"c\#(turn)b","ok":true,"text":"12 passed"}"#)
                add(run, start + 41, "tool_call", #"{"call_id":"c\#(turn)c","tool":"browser_open","args":{"url":"https://example.com/page\#(turn)"}}"#)
                add(run, start + 45, "tool_result", #"{"call_id":"c\#(turn)c","ok":true,"text":"opened"}"#)
                if turn == turns - 1 {
                    add(run, start + 46, "tool_call", #"{"call_id":"c\#(turn)d","tool":"delegate","args":{"goal":"Check the links of every page"}}"#)
                    add(run, start + 47, "tool_result", #"{"call_id":"c\#(turn)d","ok":true,"text":"Delegated run run_lh1 on claude_code:sonnet ended as done after 6 steps.\nEvery link answers."}"#)
                }
                add(run, start + 300, "run_finished", #"{"status":"done","result":"\#(answer(turn))"}"#)
            }
            return "[" + events.joined(separator: ",") + "]"
        }

        private static func goal(_ turn: Int) -> String {
            ["Why does page \(turn) load slowly on the phone?", "Fix the layout of page \(turn) and show me what changed", "Compare the two builds of page \(turn)"][turn % 3]
        }

        /// An answer with a heading, a paragraph with inline code, bold and links, a list, a table, a code block and a
        /// quote, as a JSON string (escaped newlines, no quote or backslash in the words).
        private static func answer(_ turn: Int) -> String {
            let rows: String = (1...6).map { "| /page\(turn)/part\($0) | \($0 * 37) ms | \($0 * 120) KB | `cache-control: max-age=\($0 * 60)` |" }.joined(separator: "\\n")
            let code: String = (1...14).map { "  const part\($0) = await load(`/page\(turn)/part\($0)`, { retries: \($0 % 3), timeout: 30_000 });" }.joined(separator: "\\n")
            return [
                "## Page \(turn): what was slow",
                "The page waited on **\(turn % 5 + 2) requests** in a row before it drew anything; `load()` now runs them together. See [the change](https://github.com/example/site/pull/\(1000 + turn)) and https://example.com/page\(turn) for the result.",
                "- The first paint moved from 2.4 s to 0.9 s on a mid-range phone\\n- The images are served at the size they are shown\\n- The fonts load once, from the same origin\\n1. Merge the change\\n2. Watch the field data for a week",
                "| Part | Time | Size | Header |\\n|---|---|---|---|\\n" + rows,
                "```ts\\nexport async function page\(turn)() {\\n" + code + "\\n}\\n```",
                "> The slow part was never the server: it answered in 40 ms. It was the order of the requests.",
                "The notes are in `~/Desktop/notes/page\(turn).md`.",
            ].joined(separator: "\\n\\n")
        }
    }
#endif
