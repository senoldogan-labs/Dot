import AVFoundation
import DotEngine
import Foundation
import LocalAuthentication
import Observation
import SwiftUI
import Synchronization
import UIKit
import os

/// One open chat's picture, observed on its own (item 2239; `AppModel.chatSlots`).
@MainActor
@Observable
final class ChatSlot {
    private(set) var projection: ChatProjection
    /// The picture's version, so that what is built from it is kept while it is the same (item 2633) without comparing
    /// pictures of thousands of events: a number no picture of any slot had before, so that a slot made again when the
    /// chat opens again never repeats one.
    private(set) var version: Int
    /// The words and the thinking being written, which the rows that show them read here (`WrittenOn`, item 4457). They
    /// come some twelve times a second: in `projection` each drew the whole screen, so it holds them as they stood when
    /// anything else last changed.
    private(set) var written: ChatWritten
    /// Whether the Mac says the chat is gone: a screen around the chat asks this alone and is not drawn with it.
    private(set) var isDeleted: Bool

    init(projection: ChatProjection) {
        self.projection = projection
        version = Self.nextVersion()
        written = projection.written
        isDeleted = projection.freshness == .deleted
    }

    /// Takes the chat's newest picture; whether more of it changed than the words being written.
    fileprivate func show(_ next: ChatProjection) -> Bool {
        if next.written != written { written = next.written }
        guard next != projection, !projection.isOnlyWrittenOn(in: next) else { return false }
        projection = next
        version = Self.nextVersion()
        if (next.freshness == .deleted) != isDeleted { isDeleted.toggle() }
        return true
    }

    private static var versions: Int = 0

    private static func nextVersion() -> Int {
        versions += 1
        return versions
    }
}

/// What the bots were last built from, and the bots (`AppModel.bots`).
struct BotsMemo {
    let agents: [AgentSummary]
    let rows: [ThreadRow]
    let pinned: [String]
    let gone: Set<String>
    /// The owner's teams as read: a chat one of them leads is its group chat's, not a bot's (item 2277).
    let teams: [TeamSummary]
    let bots: [Bot]
    let groups: [GroupChat]
    let chatList: [ChatListItem]
    /// Every bot and group chat in the same order, the ones Home leaves out included (item 2892).
    let agentList: [ChatListItem]
}

/// How many screens hold each open chat (item 4038): a screen made again for the same chat opens it before or after the
/// one it takes the place of closes it, so a chat leaves the screen only when its last screen closed it.
struct ChatScreens: Equatable {
    private var counts: [String: Int] = [:]

    /// With one screen more on `thread`. Pure.
    func opening(_ thread: String) -> ChatScreens {
        var next: ChatScreens = self
        next.counts[thread, default: 0] += 1
        return next
    }

    /// With one screen fewer on `thread`; a chat no screen holds stays so. Pure.
    func closing(_ thread: String) -> ChatScreens {
        var next: ChatScreens = self
        let left: Int = (counts[thread] ?? 0) - 1
        next.counts[thread] = left > 0 ? left : nil
        return next
    }

    /// Whether a screen holds `thread`. Pure.
    func holds(_ thread: String) -> Bool { counts[thread] != nil }
}

/// The app's one adapter to the engine (plan §5): it holds the engine of the paired daemon, mirrors the store's snapshot
/// on the main actor for the screens, and turns the scene's phases and the owner's doings into the engine's calls.
@MainActor
@Observable
final class AppModel {
    enum Phase: Equatable {
        /// The key and the address are being read.
        case loading
        /// No key: the pairing screen.
        case unpaired
        case ready
        /// DotNext's own app group is not there (a build signed without it): nothing can be kept, so nothing starts.
        case noStorage
    }

    private(set) var phase: Phase = .loading
    /// The chat last open, known before the shell is made, which begins with it on the screen (item 4483); `nil` where the
    /// launch opens elsewhere, where the phone holds no list to say that the chat is still there (the shell then waits for
    /// the Mac's), and once the shell stands.
    @ObservationIgnored private(set) var opensAt: BotRoute?
    // The store's snapshot by part (item 1848): a screen is drawn again only when a part it reads changed, so a streamed word
    // redraws the open chat and not the chat list beneath it, the tab bar or Settings.
    private(set) var list: ListProjection = ListProjection()
    /// How many of the newest chats the list asks the Mac for (item 2983): `ChatListWindow.first` until the owner taps
    /// Show more at the end of a chats list.
    private(set) var chatLimit: Int = ChatListWindow.first
    /// The open chats, each in a slot of its own (item 2239): a screen reads its chat through `chat(_:)` and is drawn again
    /// when that chat changed, never when another open chat did (a helper's chat streaming beside the one on screen, a
    /// team's bots at work). The dictionary itself changes only when a chat is opened or closed.
    private(set) var chatSlots: [String: ChatSlot] = [:]
    private(set) var galleryCache = GalleryCache()
    /// The gallery item a profile's Show in chat asked for (item 3781), until its chat's screen takes it.
    var galleryShow: GalleryShow?
    @ObservationIgnored private var galleryReads: [String: (id: UUID, cursor: String?, task: Task<SettingsFailure?, Never>)] = [:]
    @ObservationIgnored private(set) var galleryEpoch = UUID()
    @ObservationIgnored private var sweptDrafts = false
    @ObservationIgnored private var movedDrafts = false
    /// Where the drafts' files stand (`PhoneDraftShelf.adopt`).
    @ObservationIgnored private var draftFolder: URL = URL.applicationSupportDirectory.appending(path: "ComposerDraftFiles", directoryHint: .isDirectory)
    /// Changes whenever what is held of a Mac is let go (`resetPairedState`): an answer to a read asked before then is
    /// the other Mac's and is dropped (item 3738).
    @ObservationIgnored private(set) var pairedEpoch = UUID()
    @ObservationIgnored var readOrder: ReadOrder = ReadOrder()
    /// The one read of the models and the defaults under way (`refreshModels`).
    @ObservationIgnored private var modelsRead: Task<Void, Never>?
    /// Rewinds this phone is asking for now (item 3531): the note of one is this ask's, not recovery's, and a second
    /// surface cannot ask for the same rewind while the first is in flight.
    @ObservationIgnored var rewindsInFlight: Set<String> = []
    /// Chats whose rewind notes are being settled now (item 3531), so two triggers cannot settle the same note twice.
    @ObservationIgnored var recoveringRewinds: Set<String> = []
    /// The whole-phone rewind recovery (item 3578) is running, and whether a trigger that landed while it ran is
    /// owed another pass once it ends.
    @ObservationIgnored var recoveringAllRewinds: Bool = false
    @ObservationIgnored var rewindRecoveryOwed: Bool = false
    /// Files a whole-phone recovery could not put back, named once for Home's one toast (item 3578); the note of
    /// each stays held, so a later pass tries again. `nil` when nothing is left to say.
    var rewindLeftNotice: String?
    /// Each chat's draft words as its row marks them ("Draft · …", item 3578), read from the drafts once and kept
    /// as they change, so a row never reads preferences to draw. A draft of files alone marks by its first file.
    private(set) var draftWords: [String: String] = [:]
    /// A debug scene's drafts, handed in where a fixture keeps none (item 3578); empty in the shipped app.
    var fixtureDrafts: [String: String] = [:]
    private(set) var outbox: [OutboxItem] = []
    private(set) var outboxReadNotice: OutboxReadNotice?
    /// Online-only queue sends still in flight, shared by every instance of the queue sheet.
    private(set) var steeringQueued: Set<String> = []
    private(set) var accepted: [String: AcceptedMessage] = [:]
    /// The files of the messages this phone sent, by outbox key, drawn in the message's bubble at once while it goes (item
    /// 2109); let go once the key is neither in the outbox nor waiting for the stream to show it.
    private(set) var sentFiles: [String: SentFiles] = [:]
    /// The side questions that got no answer, under their chat, until a screen of it takes them into its box (item 4176).
    private(set) var unansweredAsides: [String: [UnansweredAside]] = [:]

    /// The `/loop` command of a chat whose loop was made while its first message could not be kept (item 3075). The
    /// composer still holds the command, and the retry must send the message and not make a second loop. It lives here,
    /// not in the screen, so that it survives the owner leaving the chat and coming back; it does not survive the app
    /// being closed: a retry after that makes the loop again, and the message is then sent once.
    struct MadeLoop: Equatable {
        let run: String
        let typed: String
    }

    @ObservationIgnored private var madeLoops: [String: MadeLoop] = [:]
    private(set) var transport: Transport = .connecting
    private(set) var visibleLink: LinkLine?
    /// When the Mac last answered (the engine's last contact), kept while the link is up too: `visibleLink` is `nil`
    /// then, and Devices says the time as the web does, connected or not.
    private(set) var lastContact: Double?
    @ObservationIgnored private var linkDelay: Task<Void, Never>?
    /// The app went to the background since it was last on the screen: an `.inactive` blip (Control Center, a banner)
    /// does not set it, so only a real return proves the address again before the key goes out (item 2957).
    @ObservationIgnored private var cameFromBackground: Bool = false
    /// Whether the paired Mac has this phone's Face ID key, for the engine that runs now.
    @ObservationIgnored private var paymentFace: PaymentFaceRegistration = PaymentFaceRegistration()
    @ObservationIgnored private var currentLink: LinkLine?
    private(set) var online: Bool = true
    private(set) var savedAt: [String: Double] = [:]
    private(set) var workingAt: [String: Double] = [:]
    private(set) var startedChats: [String: String] = [:]
    /// The chats whose delete the daemon refused, with its words (item 1800).
    private(set) var refusedDeletes: [String: String] = [:]
    private(set) var refusedDoings: [RefusedDoing] = []
    /// Set anew each time the Mac did not keep a secret card's value (item 4079), for the chat on screen to say.
    private(set) var keyNotKept: KeyNotKept?
    /// The chats deleted here, on the Mac or on another phone, or on their way to be (`EngineSnapshot.goneChats`).
    private(set) var goneChats: Set<String> = []
    /// The deletions the list was told of at the last snapshot, so that only a new one reads the agents again.
    /// `nil` until the first snapshot, whose deletions (the cache's) read nothing.
    @ObservationIgnored private var deletedTold: Set<String>?
    /// Whether a read of the agents asked for by deletions is under way, and whether another was asked for meanwhile.
    @ObservationIgnored var agentsReread: (running: Bool, owed: Bool) = (false, false)
    /// The Mac's Dot was reset and the owner has not closed the notice yet.
    private(set) var reset: DaemonReset?
    /// How many lifecycle events the list's stream told (`EngineSnapshot.heard`): what Activity reads again on.
    private(set) var heard: Int = 0
    private(set) var host: DaemonHost?
    @ObservationIgnored private(set) var engine: Engine?
    /// Dot's asks to this phone (item 2051): its calendars, place and contacts, taken while the app is in front.
    @ObservationIgnored private var asks: PhoneAskLoop?
    @ObservationIgnored private var push: PhonePush?
    private(set) var runNavigation: RunNavigation? { didSet { if runNavigation != nil { opensElsewhere() } } }
    /// A tap on a notification or a link starts the app and has not said yet what it names: the chat last open waits for it.
    private(set) var tapIsComing: Bool = false
    var requestedRun: RunRequest? {
        guard case .requested(let request) = runNavigation else { return nil }
        return request
    }
    var requestedPlace: PlaceRequest? {
        guard case .place(let request) = runNavigation else { return nil }
        return request
    }
    var anotherMacLink: UUID? {
        guard case .anotherMac(let id) = runNavigation else { return nil }
        return id
    }
    /// Which chats the home lists (items 2731 and 3127): all, or one narrower list; no filter sticks across a return to the front.
    var homeFilter: HomeFilter = .all
    @ObservationIgnored private(set) var visiblePushThread: String?
    @ObservationIgnored private var chatScreens: ChatScreens = ChatScreens()

    func refreshPrivateTaskPreviews() { push?.previewSettingChanged() }
    /// Takes the preview key out of the keychain; the tests put their own in.
    @ObservationIgnored var revokePreviewKey: () -> Bool = PreviewKeyStore.revoke
    /// A notification or link was tapped while this phone was not paired and was not kept (item 3739): the pairing screen
    /// says so.
    private(set) var tapNotOpened: Bool = false
    /// When the tap kept for the key's read was made, and how long it is kept.
    @ObservationIgnored private var heldSince: Date?
    @ObservationIgnored var tapClock: () -> Date = Date.init
    static let tapKept: TimeInterval = 600

    func bind(push: PhonePush) {
        self.push = push
        push.bind(to: self)
    }

    @ObservationIgnored private var noticeWatching: Task<Void, Never>?
    @ObservationIgnored private var watching: Task<Void, Never>?
    @ObservationIgnored private let keys: PhoneKeyStore = PhoneKeyStore()
    @ObservationIgnored private let hosts: HostStore = HostStore()
    /// The Mac's name a model drawn without an engine shows in place of a paired host's (a debug fixture, the chat screen's
    /// warm-up); such a model keeps no personal draft.
    private(set) var fixtureMac: String?
    /// The paired Mac's name, for a chat's subtitle ("Dot · <Mac>").
    var macName: String? { host?.name ?? fixtureMac }

    var pageHost: DaemonHost? {
        #if DEBUG
            // A scene with no server of its own still shows a page's card; only the opened page needs one.
            if fixtureMac != nil {
                return parseLoopbackDaemonHost(
                    UserDefaults.standard.string(forKey: "DotNextPageFixtureHost") ?? "http://127.0.0.1:9")
            }
        #endif
        return host
    }

    /// The daemon a Settings fixture serves from memory (debug builds; `nil` in the shipped app).
    private(set) var fixtureAPI: DaemonAPI?
    /// The first steps a fixture scene hands Home's card (item 3595, debug scenes); `nil` in the shipped app.
    var fixtureFirstSteps: FirstStepsView?

    #if DEBUG
        var refusedFixture: RefusedEditFixture?
        /// Draws Settings on a fixture daemon (`SettingsFixture`): the pages read it through the real `DaemonAPI`.
        func showSettingsFixture(_ fixture: SettingsFixture) {
            var drawn: EngineSnapshot = .empty
            drawn.transport = fixture.transport
            drawn.online = fixture.transport != .offline
            show(drawn)
            fixtureMac = "MacBook Air"
            fixtureAPI = fixture.api()
            phase = fixture == .pairing || fixture == .pairingLink ? .unpaired : .ready
            if fixture == .pairingLink { pairingStartWaiting = .link(host: SettingsFixture.host, code: "7KQ2M9XD") }
            if fixture == .keyRefusedLate {
                var refused: EngineSnapshot = drawn
                refused.transport = .keyRefused
                Task { [weak self, refused] in
                    do { try await Task.sleep(for: .seconds(4)) } catch { return }
                    self?.show(refused)
                }
            }
        }

        /// Pictures a scene's steps name, held as if the Mac had sent them, whole and small (item 3999).
        func holdPictures(_ pictures: [String: UIImage]) {
            for (name, picture) in pictures {
                for key in [name, "small:\(name)"] { images.setObject(picture, forKey: key as NSString, cost: imageCost(picture)) }
            }
        }

        /// Attachment pictures a fixture scene holds, keyed as ``attachmentPicture`` keeps them.
        func holdAttachmentPictures(_ pictures: [String: UIImage]) {
            for (id, picture) in pictures {
                images.setObject(picture, forKey: "att:\(id)" as NSString, cost: imageCost(picture))
            }
        }

        /// Draws a fixture's snapshot with no engine (the screenshot harness and the UI tests). `teams` is the fixture's
        /// own team list when its scene carries one; `nil` reads the fixture daemon's teams.
        func showFixture(_ fixture: EngineSnapshot, mac: String, teams kept: [TeamSummary]?) {
            show(fixture)
            fixtureMac = mac
            // The models and defaults the chip and the chat's settings read, from the Settings fixture's daemon.
            fixtureAPI = SettingsFixture.root.api()
            // A scene with its own team keeps it (n2-group's Writers, item 3623): the fixture daemon's team read
            // would replace it with its Desk team and the group chat would lose its Chats count.
            if let kept { teams = kept }
            phase = .ready
            // Home's first reads can run before this (its `.task` fires as the scene is drawn, this from the
            // parent's `onAppear`), and with no fixture daemon yet they fail as unreachable and leave a false
            // banner on a linked scene (item 3597). Read once more now the fixture daemon stands; a scene that
            // means to be out of reach keeps its failure, and with it its quiet line and Try again.
            if fixture.transport == .up {
                Task {
                    await loadAgents()
                    if kept == nil { await loadTeams() }
                }
            }
        }

        /// The fixture's Mac stops answering, so that a scene out of reach keeps its Try again (item 4319).
        func loseFixtureMac() { fixtureAPI = SettingsFixture.offline.api() }

        /// Draws `n2-steps-fold` (item 4019): the run at work, ended after a while, then a second run at work, so
        /// the UI test can open the steps from the live line and see them fold back as each run changes. The waits
        /// leave the test room to tap before the run ends, however slow the simulator.
        func showStepsFoldFixture() {
            showFixture(ChatFixture.stepsFold.snapshot(now: Date().timeIntervalSince1970), mac: "MacBook Air", teams: nil)
            Task { [weak self] in
                do { try await Task.sleep(for: .seconds(14)) } catch { return }
                self?.show(ChatFixture.stepsFold.snapshot(now: Date().timeIntervalSince1970, stepsFold: .finished))
                do { try await Task.sleep(for: .seconds(9)) } catch { return }
                self?.show(ChatFixture.stepsFold.snapshot(now: Date().timeIntervalSince1970, stepsFold: .secondRun))
            }
        }
    #endif

    /// A model that draws `chat` alone, with no engine, and keeps nothing on the phone: the chat screen's warm-up after
    /// launch (`ChatWarmUp`, item 2637). Its Mac's name is empty; the warm-up is never seen.
    static func drawing(_ chat: ChatProjection) -> AppModel {
        let model: AppModel = AppModel()
        model.chatSlots = [chat.threadId: ChatSlot(projection: chat)]
        model.fixtureMac = ""
        model.phase = .ready
        return model
    }

    /// Takes the store's newest snapshot: each part is set only when it changed, so its readers alone are drawn again.
    private func show(_ next: EngineSnapshot) {
        let chatsChanged: Bool = showChats(next.chats)
        if next.list != list || chatsChanged { PerfCounters.shared.published() }
        // Every screen reads the list with the deletes on their way hidden (item 1964), and drops a chat that went (item 1965).
        let shown: ListProjection = next.shownList
        let wentLive: Bool = list.freshness != .live && shown.freshness == .live
        if shown != list {
            list = shown
            push?.show(shown)
        }
        // The list is the Mac's own word now, deletions and all: every held rewind note can be settled against it
        // (item 3578), which a launch's foreground pass may have been asked for too early to do.
        if wentLive, engine != nil { Task { await recoverAllRewinds() } }
        // A task that began and ended while the app was away is known only now: its notice goes with the chat open.
        if wentLive, let thread: String = visiblePushThread {
            let runs: Set<String> = runs(of: thread)
            Task { await DeliveredNotices.removeRead(runs: runs) }
        }
        let gone: Set<String> = next.goneChats
        if gone != goneChats {
            for thread in gone.subtracting(goneChats) {
                galleryCache.remove(thread)
                galleryReads.removeValue(forKey: thread)?.task.cancel()
                // A deleted chat is not the one a cold launch comes back to (item 3444).
                LastChatStore.clear(thread: thread)
            }
            goneChats = gone
        }
        // A chat the Mac says went may have been a bot's home chat: the agents are read again for the one that follows it.
        let told: Set<String> = Set(next.list.deleted.keys)
        if let before = deletedTold, !told.subtracting(before).isEmpty, engine != nil { rereadAgents() }
        for thread in told.subtracting(deletedTold ?? []) {
            draftShelf?.write(PhoneDraft(), to: thread)
            draftWords[thread] = nil
            if stepsOverrides[thread] != nil { stepsOverrides[thread] = nil }
        }
        deletedTold = told
        if next.outbox != outbox { outbox = next.outbox }
        if next.accepted != accepted { accepted = next.accepted }
        forgetSentFiles(now: Date())
        if next.transport != transport {
            transport = next.transport
            // A pair link parked while the first request was on its way (a camera scan starts the app) is opened once the
            // Mac refuses the key (item 2187). An address that does not prove it holds the key asks first: it may prove
            // itself again in a moment (item 2957), and pairing again clears what waits to be sent.
            forgetForParkedLink()
        }
        showLink(linkLine(transport: next.transport, lastContact: next.lastContact))
        if next.lastContact != lastContact { lastContact = next.lastContact }
        if next.online != online {
            online = next.online
            if !next.online { perf.timings = perf.timings.leftAll() }
        }
        if next.savedAt != savedAt { savedAt = next.savedAt }
        if next.workingAt != workingAt { workingAt = next.workingAt }
        if next.startedChats != startedChats {
            startedChats = next.startedChats
            for (key, thread) in next.startedChats { perf.timings = perf.timings.renamed(key, to: thread) }
        }
        if next.refusedDeletes != refusedDeletes { refusedDeletes = next.refusedDeletes }
        if next.refusedDoings != refusedDoings { refusedDoings = next.refusedDoings }
        if next.reset != reset {
            if next.reset != nil { clearGallery() }
            reset = next.reset
        }
        if next.heard != heard { heard = next.heard }
        if let fresh: DaemonReset = next.reset, !fresh.taken, UserDefaults.standard.double(forKey: Self.rescuedKey) != fresh.at { rescue(fresh) }
    }

    /// An open chat's picture, as the store's newest snapshot holds it but for the words being written (`written(in:)`);
    /// `nil` for a chat no screen holds open.
    func chat(_ thread: String) -> ChatProjection? { chatSlots[thread]?.projection }

    /// The words and the thinking being written in an open chat, as they stand now.
    func written(in thread: String) -> ChatWritten? { chatSlots[thread]?.written }

    /// Whether the chat is gone, or on its way to be.
    func isGone(_ thread: String) -> Bool { goneChats.contains(thread) || chatSlots[thread]?.isDeleted == true }

    /// How many times the open chat's picture changed (`ChatSlot.version`); -1 for a chat no screen holds open.
    func chatVersion(_ thread: String) -> Int { chatSlots[thread]?.version ?? -1 }

    /// What the chat screens built of each chat (item 2633), the chats opened last kept, so that a chat opened again
    /// draws from what it built before.
    @ObservationIgnored private var shownChats: [(thread: String, shown: ChatShown)] = []

    /// The transcript kept for `thread`, made at its first open.
    func shown(_ thread: String) -> ChatShown {
        if let at: Int = shownChats.firstIndex(where: { $0.thread == thread }) {
            let kept: (thread: String, shown: ChatShown) = shownChats.remove(at: at)
            shownChats.append(kept)
            return kept.shown
        }
        let made: ChatShown = ChatShown()
        shownChats.append((thread, made))
        if shownChats.count > ChatShown.kept { shownChats.removeFirst() }
        return made
    }

    /// Puts each open chat's picture in its slot, writing only a slot whose chat changed, and adds or drops slots as chats
    /// open and close; whether anything changed.
    private func showChats(_ next: [String: ChatProjection]) -> Bool {
        var changed: Bool = false
        for (thread, projection) in next {
            if let slot = chatSlots[thread], slot.show(projection) { changed = true }
        }
        guard Set(next.keys) != Set(chatSlots.keys) else { return changed }
        var slots: [String: ChatSlot] = [:]
        for (thread, projection) in next { slots[thread] = chatSlots[thread] ?? ChatSlot(projection: projection) }
        chatSlots = slots
        return true
    }

    private func showLink(_ line: LinkLine?) {
        guard currentLink != line else { return }
        currentLink = line
        if line == nil {
            linkDelay?.cancel()
            linkDelay = nil
            visibleLink = nil
        } else if visibleLink != nil {
            visibleLink = line
        } else if linkDelay == nil {
            linkDelay = Task { [weak self] in
                do { try await Task.sleep(for: linkLineDelay) } catch { return }
                self?.visibleLink = self?.currentLink
                self?.linkDelay = nil
            }
        }
    }

    /// The draft of the new chat's composer, kept like a chat's (a chat's id is the daemon's `thr_…`, never this).
    static let newChatDraft: String = "new-chat"

    /// The draft of a new chat with `agent` (`nil`: Dot), each bot its own (item 1914: one draft for every bot put the
    /// words half-written to one bot in a new chat with another, sent to it).
    static func newChatDraft(agent: String?) -> String { agent.map { "\(newChatDraft).\($0)" } ?? newChatDraft }

    /// The reset whose words were put in the new chat's draft (its `at`), kept with the draft so that a kill before the
    /// engine heard of it does not put them there twice.
    private static let rescuedKey: String = "resetRescuedAt"

    /// A reset left words unsent: they go into the new chat's draft, with the drafts of the old chats (whose chats are
    /// gone), so that nothing the owner wrote is lost in silence; then the engine is told they were taken.
    private func rescue(_ fresh: DaemonReset) {
        guard let engine, let shelf = draftShelf, let records = shelf.drafts() else { return }
        let defaults: UserDefaults = UserDefaults.standard
        let old = records.filter { !$0.key.hasPrefix(Self.newChatDraft) && $0.value != PhoneDraft() }
        guard shelf.rescueWords(fresh.words, into: Self.newChatDraft, from: old) else { return }
        refreshDraftWords()
        defaults.set(fresh.at, forKey: Self.rescuedKey)
        logger.notice("a reset's words went to the new chat's draft words=\(fresh.words.count) drafts=\(old.count)")
        Task { await engine.store.resetTaken() }
    }

    /// The owner closed the reset's notice.
    func resetSeen() {
        guard let engine else { return }
        Task { await engine.store.resetSeen() }
    }

    func dismissOutboxNotice(_ notice: OutboxReadNotice) {
        guard let engine else { return }
        Task {
            do { try await engine.outbox.dismissReadNotice(notice) }
            catch { logger.error("the outbox notice could not be dismissed: \(error.localizedDescription, privacy: .public)") }
        }
    }

    /// A chat's messages on their way, from the parts they come from (outbox, accepted, the chat, the link).
    func pending(in thread: String) -> [PendingMessage] {
        var parts: EngineSnapshot = .empty
        parts.chats = chat(thread).map { [thread: $0] } ?? [:]
        parts.outbox = outbox
        parts.accepted = accepted
        parts.online = online
        // A chat this phone started and the daemon has not named yet is shown by its outbox key (item 2025): its first
        // message is the new chat's own item of the outbox.
        let starting: [PendingMessage] = startingChats[thread] == nil ? [] : parts.pendingChats.filter { $0.key == thread }
        return starting + parts.pending(in: thread)
    }

    /// New chats not yet in the list, from the outbox and the link.
    var pendingChats: [PendingMessage] {
        var parts: EngineSnapshot = .empty
        parts.outbox = outbox
        parts.online = online
        return parts.pendingChats
    }

    /// The models the daemon offers (`GET /api/models`), for the composer's chip.
    var models: [ProviderModels] = []
    /// The daemon's main model and approval mode (`GET /api/status`), what "Default" means in the chat's settings.
    var chatDefaults: ChatDefaults?
    /// Why the models could not be read, for the model picker to say with a retry; `nil` once they are.
    var modelsProblem: String?
    /// Developer mode (item 3020): one setting of the Mac (`[assistant] developer_mode`) that the web and the phone both
    /// follow. Off, Settings, This chat and the chat's settings leave out the technical controls. The phone keeps a copy
    /// (`PrefKey.developerMode`) for the screens drawn before the Mac answers; each read of `/api/assistant` renews it.
    var developerMode: Bool = UserDefaults.standard.bool(forKey: PrefKey.developerMode) {
        didSet { UserDefaults.standard.set(developerMode, forKey: PrefKey.developerMode) }
    }
    /// What the composer's pickers offer from the daemon: skills, agents, teams, accounts (PLAN §22).
    var palette: PaletteView?
    /// The chats the composer's `@` panel offers by their titles, the newest first (item 2755): each of a bot's chats and
    /// tasks, the group chats and Dot's own.
    var mentionChats: [MentionChat] = []
    /// Dot and the owner's agents (`GET /api/agents`), the home's bots (PLAN §27); read when the home appears, on its pull
    /// to refresh and after a bot is made, renamed or deleted.
    var agents: [AgentSummary] = []
    /// An empty answer is different from not having read the bots yet.
    var agentsReadForStart: LastChatCatalogRead = .waiting
    var teamsReadForStart: LastChatCatalogRead = .waiting
    /// The bots as last built and what they were built from (`bots`, item 2239): the home, a bot's screen and its header
    /// read them several times a drawing, and each build walked every chat of the list.
    @ObservationIgnored var botsMemo: BotsMemo?
    /// Why the last read of the agents failed, for the home's banner; `nil` once one works.
    var agentsProblem: SettingsFailure?
    /// Why a new bot's first meeting did not start, by agent id, for its chat's banner (the bot was made).
    var welcomeProblems: [String: SettingsFailure] = [:]
    /// The Start fresh on its way for a bot or a team, by `bot:<id>` or `team:<id>` (item 4009): every screen
    /// that offers it for the same bot or team waits on the one press, so no second press runs beside it. The
    /// turn names the press, so one let go with its Mac cannot take a later press's place away.
    @ObservationIgnored var freshStarts: [String: (turn: UUID, task: Task<SettingsFailure?, Never>)] = [:]
    /// The bots the owner pinned to the top of the home, in their order (kept on this phone).
    var pinnedBots: [String] = UserDefaults.standard.stringArray(forKey: "pinnedBots") ?? [] {
        didSet { UserDefaults.standard.set(pinnedBots, forKey: "pinnedBots") }
    }
    /// The bots the owner muted: their unread chats are not counted (kept on this phone).
    var mutedBots: Set<String> = Set(UserDefaults.standard.stringArray(forKey: "mutedBots") ?? []) {
        didSet { UserDefaults.standard.set(Array(mutedBots), forKey: "mutedBots") }
    }
    var teams: [TeamSummary] = []
    /// Whether they are the phone's own copies, which stand until the Mac has answered (item 4485); a bot's record says so itself.
    var teamsAreKept: Bool = false
    /// How the asks this phone answered without the outbox stand (the secrets), by approval id.
    var askPhases: [String: AskPhase] = [:]
    /// The new chats this phone started in this session, by their outbox key: their first words (item 1849). Only these show
    /// as a starting chat (item 2025); a key left in the outbox from an earlier launch is not one of them.
    var startingChats: [String: String] = [:]
    /// Where the messages this phone sent to a chat with several tasks went (item 2013), for that chat's screen to say;
    /// each is taken once said (`routedSaid`).
    var routedSends: [RoutedSend] = []

    /// The first words of a chat this phone started, once the daemon named its thread: its title until the chat's own
    /// is read (item 1849).
    func firstWords(of thread: String) -> String? {
        startedChats.first { $0.value == thread }.flatMap { startingChats[$0.key] }
    }
    /// "Show steps" of a chat where its This chat sheet set it, over Settings › Chat's (item 1915), kept on the phone.
    var stepsOverrides: [String: Bool] = (UserDefaults.standard.dictionary(forKey: "stepsOverrides") as? [String: Bool]) ?? [:] {
        didSet { UserDefaults.standard.set(stepsOverrides, forKey: "stepsOverrides") }
    }
    /// The chat that started each helper's chat this phone has seen listed, by the helper's chat: a helper's chat shows
    /// its steps as its parent does unless it chose itself (`showsSteps(of:everywhere:)`). Kept in memory: a helper's chat
    /// is opened from its parent's, which lists it first.
    private(set) var helperParents: [String: String] = [:]

    /// Notes that `helpers` work for `parent`; a helper already known is not written again (no redraw for nothing).
    func noteHelpers(_ helpers: [String], of parent: String) {
        // One write for all of them (item 2633): each write of the observed map drew the chat again, 72 ms for the 50
        // helpers of the Engineering team's chat.
        var noted: [String: String] = helperParents
        for helper in helpers where helper != parent { noted[helper] = parent }
        if noted != helperParents { helperParents = noted }
    }

    /// Whether `thread` shows its steps: its own choice, else its parent chat's, else Settings › Chat's (item 1915).
    func showsSteps(of thread: String, everywhere: Bool) -> Bool {
        // A parent is relevant only when there is a choice to inherit. Do not subscribe the screen to the
        // helper map in the usual case: its first open registers its own helpers after the first drawing.
        guard !stepsOverrides.isEmpty else { return everywhere }
        if let own = stepsOverrides[thread] { return own }
        return DotEngine.showsSteps(of: thread, overrides: stepsOverrides, parents: helperParents, everywhere: everywhere)
    }
    /// The asks this phone answered, the newest last, no more than `answeredKept` of them.
    private var answeredAsks: [String] = UserDefaults.standard.stringArray(forKey: "answeredHere") ?? [] {
        didSet { UserDefaults.standard.set(answeredAsks, forKey: "answeredHere") }
    }
    static let answeredKept: Int = 300
    /// Recent ordinary choice attempts survive a closed chat or app. Only the id and receipt state are kept, not the answer.
    private var choiceReplies: [[String]] = UserDefaults.standard.array(forKey: "choiceReplies") as? [[String]] ?? [] {
        didSet { UserDefaults.standard.set(choiceReplies, forKey: "choiceReplies") }
    }

    func choiceReply(_ id: String) -> ChoiceReply? {
        guard let raw = choiceReplies.last(where: { $0.first == id })?.last else { return nil }
        return ChoiceReply(rawValue: raw)
    }

    private func keepChoice(_ id: String, _ reply: ChoiceReply) {
        choiceReplies = Array((choiceReplies.filter { $0.first != id } + [[id, reply.rawValue]]).suffix(Self.answeredKept))
    }

    /// The asks this phone answered, so the transcript can say "by you on this phone".
    var answeredHere: Set<String> { Set(answeredAsks) }

    /// Admit before the asynchronous enqueue, not after the next SwiftUI drawing.
    func beginChoice(_ id: String) -> Bool {
        guard canBeginChoice(id, phase: askPhases[id] ?? .pending, reply: choiceReply(id), outbox: outbox) else { return false }
        keepChoice(id, .attempted)
        askPhases[id] = .submitting
        return true
    }

    func recordChoiceOutcome(_ outcome: OutboxOutcome) {
        guard let (id, reply) = choiceReceipt(outcome), let current = choiceReply(id) else { return }
        let next = choiceReplyAfterReceipt(current, reply)
        guard next != current else { return }
        keepChoice(id, next)
        askPhases[id] = nil
        if reply == .received { noteAnswered(id) }
    }

    /// A choice the phone could not keep never reached the outbox to get an outcome.
    private func choiceNotKept(_ action: OutboxItem.Action) {
        guard let id: String = action.answers?.approval, choiceReply(id) == .attempted else { return }
        keepChoice(id, .retry)
        askPhases[id] = nil
    }

    func noteAnswered(_ ask: String) {
        answeredAsks = Array((answeredAsks.filter { $0 != ask } + [ask]).suffix(Self.answeredKept))
    }

    /// A card whose value was to be kept and was not (item 4079): the chat says so once.
    private func noteNotKept(_ given: SecretGiven) {
        if let first: NotKept = given.notKept?.first { keyNotKept = KeyNotKept(id: UUID(), reason: first.reason) }
    }
    /// Screenshots and pictures of messages, decoded, kept up to about 48 MB by their bytes (`imageCost`): a decoded
    /// screenshot of 1,600 px is up to 7.7 MB, and a browser run shows dozens; without a limit they were all kept until
    /// the system's memory pressure, which counts against the app's footprint first.
    @ObservationIgnored let images: NSCache<NSString, UIImage> = {
        let cache: NSCache<NSString, UIImage> = NSCache()
        cache.totalCostLimit = 48 * 1024 * 1024
        return cache
    }()
    /// The first frames of messages' videos, kept up to about 16 MB by their bytes.
    @ObservationIgnored let videoPreviews: NSCache<NSString, VideoPreviewBox> = {
        let cache: NSCache<NSString, VideoPreviewBox> = NSCache()
        cache.totalCostLimit = 16 * 1024 * 1024
        return cache
    }()
    /// The cards of the videos and pictures chats' answers name (item 4057).
    @ObservationIgnored let mediaCards: MediaCardShelf = MediaCardShelf()
    /// The app's own performance record, sent to the paired Mac (item 1926).
    @ObservationIgnored let perf: PerfReporter = PerfReporter()
    /// Debug builds only: the time each probe message was sent, by its client key (`LatencyProbe`).
    @ObservationIgnored var probeSent: [String: Date] = [:]
    /// One reaction settings transaction across page loads and navigation.
    let reactionPreferences = ReactionPreferences()
    let pushSwitches = PushSwitches()
    @ObservationIgnored let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "app")

    init() {}

    enum LaunchResult: Sendable {
        case unpaired
        /// The key could not be read just now (item 3658): not "not paired", so the app keeps loading and reads again.
        case keyUnreadable
        case noStorage
        case ready(DaemonHost, Engine, PhoneAskLoop)
    }

    /// What the launch's read came to, once it is over: the main actor takes it at once, where a task would wait for a turn.
    private final class LaunchRead: Sendable {
        private let held: Mutex<LaunchResult?> = Mutex(nil)
        func keep(_ result: LaunchResult) { held.withLock { $0 = result } }
        var result: LaunchResult? { held.withLock { $0 } }
    }

    @ObservationIgnored private var loading: (read: Task<LaunchResult, Never>, over: LaunchRead, install: Task<Void, Never>)?
    @ObservationIgnored private var launchRead: (@Sendable () -> LaunchResult)?
    @ObservationIgnored private var inBackground: Bool = false
    @ObservationIgnored private var foregroundStarted: Bool = false
    /// Which time away this is, so that the end of one before it does nothing to the app that came back since.
    @ObservationIgnored private var timesAway: Int = 0

    /// The delegate returns before reading the Keychain or decoding saved state. Background push delivery can wait
    /// on the same load rather than missing the asks that woke the app.
    @discardableResult
    func load() -> Task<Void, Never>? { load(read: Self.readLaunch) }

    @discardableResult
    func load(read: @escaping @Sendable () -> LaunchResult) -> Task<Void, Never>? {
        guard phase == .loading, !forgetting else { return nil }
        launchRead = read
        if let loading { return loading.install }
        let over: LaunchRead = LaunchRead()
        let reading: Task<LaunchResult, Never> = Task.detached(priority: .userInitiated) {
            let result: LaunchResult = read()
            over.keep(result)
            return result
        }
        let installing: Task<Void, Never> = Task { [weak self] in
            let prepared: LaunchResult = await reading.value
            guard !Task.isCancelled, let self, self.phase == .loading else { return }
            self.loading = nil
            self.install(prepared)
        }
        loading = (reading, over, installing)
        return installing
    }

    /// The app's screen is about to be made (item 4483): where the launch was read by now, its first picture is what the
    /// phone holds and not that it is being read.
    func screenConnects() {
        guard phase == .loading, let prepared: LaunchResult = loading?.over.result else { return }
        loading?.install.cancel()
        loading = nil
        install(prepared)
    }

    /// The app came to the front, or the phone was unlocked: a launch that could not read the key reads it again. A
    /// read under way is waited for first, as it may have begun before the unlock.
    func readAgain() {
        guard phase == .loading, let read = launchRead else { return }
        let underWay: Task<Void, Never>? = loading?.install
        Task {
            await underWay?.value
            await load(read: read)?.value
        }
    }

    nonisolated private static func readLaunch() -> LaunchResult {
        #if DEBUG
            if let address: String = UserDefaults.standard.string(forKey: "DotNextHost"),
                let key: String = UserDefaults.standard.string(forKey: "DotNextKey"),
                let host: DaemonHost = parseLoopbackDaemonHost(address) ?? (try? parseDaemonHost(address, buildHost: nil).get())
            {
                return prepare(host: host, key: key)
            }
        #endif
        return readLaunch(keys: PhoneKeyStore())
    }

    nonisolated static func readLaunch(keys: some PhoneKeyKeeping) -> LaunchResult {
        let kept: String?
        do {
            kept = try keys.read()
        } catch {
            Logger(subsystem: "dev.dotagent.phone.next", category: "app")
                .error("the phone's key could not be read, trying later error=\(error.description, privacy: .public)")
            return .keyUnreadable
        }
        guard let key: String = kept, let host: DaemonHost = HostStore().load(loopbackAllowed: loopbackAllowed) else {
            return .unpaired
        }
        return prepare(host: host, key: key)
    }

    nonisolated static var loopbackAllowed: Bool {
        #if DEBUG
            true
        #else
            false
        #endif
    }

    nonisolated private static func prepare(host: DaemonHost, key: String) -> LaunchResult {
        guard let folder: URL = Engine.groupFolder() else { return .noStorage }
        let api: DaemonAPI = DaemonAPI(host: host, key: key, session: DaemonAPI.makeSession(), streamSession: DaemonAPI.makeStreamSession())
        // An actor's synchronous initializer runs where it is called. Construct both cache-owning actors here,
        // before publishing anything that could start a stream or send from the outbox. The engine's supervisor
        // drives the phone-asks loop from the threads stream (item 2990): nothing here starts it or polls.
        let asks: PhoneAskLoop = PhoneAskLoop(api: api, handler: PhoneAsks(isOnScreen: PhoneAsks.appIsOnScreen), clock: SystemClock())
        let engine: Engine = Engine(
            api: api, folder: folder, link: LinkWatcher.system(), clock: SystemClock(),
            jitter: { Double.random(in: 0...1) }, phoneAsks: asks,
            opening: LastChatStore.load().flatMap { $0.mac == host.name ? $0.thread : nil }
        )
        return .ready(host, engine, asks)
    }

    private func install(_ prepared: LaunchResult) {
        let host: DaemonHost
        let engine: Engine
        let asks: PhoneAskLoop
        switch prepared {
        case .unpaired:
            phase = .unpaired
            if runNavigation != nil {
                runNavigation = nil
                tapNotOpened = true
            }
            return
        case .keyUnreadable:
            return
        case .noStorage:
            phase = .noStorage
            return
        case .ready(let address, let opened, let loop):
            host = address
            engine = opened
            asks = loop
        }
        self.engine = engine
        self.host = host
        self.asks = asks
        phase = .ready
        // A phone paired again without leaving the app has had no return to it: the key it owes goes before this Mac hears
        // the choice (item 3725).
        PreviewKeyStore.removeOwedKey(defaults: .standard, revoke: revokePreviewKey)
        // A tap that waited too long for the key is no longer what the owner wants (item 3739).
        if let since: Date = heldSince, tapClock().timeIntervalSince(since) > Self.tapKept {
            logger.notice("a tap kept too long was let go")
            runNavigation = nil
        }
        heldSince = nil
        push?.connect(to: engine.api)
        if let held: Beginning = engine.store.takeBeginning() {
            // Drawn with the shell's first picture: the first of the store's updates needs turns of a main thread that is
            // busy making the shell. The bots and the groups come first: a chat's head and the home's rows are theirs.
            agents = held.bots.agents
            teams = held.bots.teams
            teamsAreKept = true
            show(held.picture)
            opensAt = tapIsComing || list.revision == nil || runNavigation != nil || pairingStartWaiting != nil ? nil : lastChatRoute()
            if let thread: String = opensAt?.thread {
                perf.launchOpens(.chat(thread))
            } else if let unopened: String = held.picture.chats.keys.first {
                Task { await engine.store.chatClosed(unopened) }
            }
        }
        noticeWatching?.cancel()
        noticeWatching = Task { [weak self, box = engine.outbox] in
            for await notice in await box.readNotices() {
                guard !Task.isCancelled, let self, self.engine?.outbox === box else { return }
                self.outboxReadNotice = notice
            }
        }
        resumeParkedLink()
        watching = Task { [weak self] in
            for await next in await engine.store.updates() {
                guard let self else { return }
                self.show(next)
                // At most 15 pictures a second: the store's stream keeps only the newest, so the words that came
                // meanwhile are drawn together, never dropped (item 1848); the answer's reveal paces them on screen.
                try? await Task.sleep(for: .milliseconds(66))
            }
        }
        Task { [weak self] in
            for await outcome in await engine.outbox.outcomes() {
                guard let self else { return }
                if self.engine?.outbox === engine.outbox { self.recordChoiceOutcome(outcome) }
                self.stopTiming(outcome)
                if case .delivered(let item, let queue) = outcome, let thread = item.thread, let routed = queue.routed {
                    await self.heard(routed, from: thread)
                }
            }
        }
        if !inBackground { beginForeground(engine) }
    }

    /// The shell stands, with the chat of `opensAt` on the screen: one made later in the app's life begins as it would.
    func shellStands() { opensAt = nil }

    /// A tap or a link named another place before the shell was made: the last chat is not drawn first.
    private func opensElsewhere() {
        guard let thread: String = opensAt?.thread, let engine else { return }
        opensAt = nil
        perf.launchOpens(nil)
        Task { await engine.store.chatClosed(thread) }
    }

    private func beginForeground(_ engine: Engine) {
        foregroundStarted = true
        refreshDraftWords()
        Task { await recoverAllRewinds() }
        Task { await engine.supervisor.start() }
        paymentFace = PaymentFaceRegistration()
        tellPaymentFace(engine.api)
        adoptShares(engine)
        Task { await tellAccess() }
        Task { await readDeveloperMode() }
        perf.start()
        perf.appeared()
        Task { await perf.send(with: engine.api) }
    }

    /// A pairing the owner opened from a `dotnext://pair` link or a scanned code, waiting for their one tap.
    var pairingStartWaiting: PairingStart? { didSet { if pairingStartWaiting != nil { opensElsewhere() } } }
    /// Whether `forget()` is under way: the "pair with another Mac?" alert stays down meanwhile.
    private(set) var forgetting: Bool = false

    /// The alert's Pair again: the alert is held down from the tap itself, not from when the task starts (item 2187).
    func pairAgain() {
        forgetting = true
        Task { await forget() }
    }

    /// A tap brings the app to the screen; what it names is told next (`tapIsTold`). The last chat, which an app started in the
    /// background holds ready already, is not drawn first.
    func tapComes() {
        tapIsComing = true
        opensElsewhere()
    }

    /// The tap has said what it names, if anything.
    func tapIsTold() { tapIsComing = false }

    func openNotification(route: String?) {
        guard let route else { return }
        if let run = PhoneRunLink.run(inRoute: route) {
            requestRun(run, source: .notification)
        } else if let place = PlaceRequest.place(inRoute: route) {
            open(place: place)
        } else {
            PhonePush.log.warning("a notification named a page this app does not have route=\(route, privacy: .public)")
        }
    }

    /// Brings the owner to a page from outside it: a notification's tap, or a row of another root.
    func open(place: PlaceRequest.Place) { hold(.place(PlaceRequest(place))) }

    /// A notification of a Mac this phone left was tapped (item 3657): its run is not on the paired Mac, so nothing opens
    /// and Home says so. An unpaired phone shows its pairing screen alone.
    func openAnotherMacsNotification() {
        guard phase != .unpaired else { return }
        runNavigation = .anotherMac(UUID())
    }

    func requestRun(_ run: String, source: RunRequest.Source) {
        hold(.requested(RunRequest(run: run, source: source)))
    }

    /// Takes a tap's navigation: opened now when paired, or kept while the key is still being read. While unpaired it is
    /// not kept (item 3739): the Mac paired next is not the one it was made for.
    private func hold(_ intent: RunNavigation) {
        guard phase != .unpaired, !forgetting else {
            tapNotOpened = true
            return
        }
        runNavigation = intent
        heldSince = phase == .ready ? nil : tapClock()
    }

    func dismissTapNotOpened() { tapNotOpened = false }

    func finishRunRequest(_ request: RunRequest) {
        if requestedRun == request { runNavigation = nil }
    }

    func finishPlaceRequest(_ request: PlaceRequest) {
        if requestedPlace == request { runNavigation = nil }
    }

    func finishAnotherMacLink(_ id: UUID) {
        if anotherMacLink == id { runNavigation = nil }
    }

    func resumeParkedLink() {
        guard case .awaitingHost(let url) = runNavigation else { return }
        open(url: url)
    }

    /// A chat link opens its chat on the paired Mac (item 3450): this app's own run link and the web's
    /// `https://<Mac>/#/runs/<id>` alike. Another Mac's link lands on Home saying so; one read before a paired Mac is known waits for it. A pair link
    /// waits for the owner's tap.
    func open(url: URL) {
        defer { tapIsTold() }
        switch PhoneRunLink.route(url: url, pairedHost: host?.name) {
        case .open(let run):
            requestRun(run, source: .link)
            return
        case .anotherMac where phase != .ready:
            // No paired Mac read yet (loading, or not paired): the link waits for one instead of counting as another Mac's.
            hold(.awaitingHost(url))
            return
        case .anotherMac:
            runNavigation = .anotherMac(UUID())
            return
        case .notALink:
            break
        }
        guard let start: PairingStart = pairingStart(url.absoluteString) else {
            logger.warning("an unknown link was ignored scheme=\(url.scheme ?? "", privacy: .public) host=\(url.host() ?? "", privacy: .public)")
            return
        }
        pairingStartWaiting = start
        forgetForParkedLink()
    }

    /// A key the Mac refused is worth nothing: a pair link waiting for a tap asks no "pair with another Mac?" but forgets
    /// the key, and the pairing screen opens with the link's address and code (item 2187). Called when a link comes and
    /// when the transport changes, so a link opened before the refusal was known is opened too. A key that works still
    /// asks, so a link cannot unpair the phone unseen.
    private func forgetForParkedLink() {
        guard phase == .ready, transport == .keyRefused, pairingStartWaiting != nil, !forgetting else { return }
        pairAgain()
    }

    /// Pairs with the address and the typed code; `nil` when it worked.
    func pair(address: String, code: String) async -> PairingProblem? {
        let parsed: DaemonHost?
        if Self.loopbackAllowed, let local: DaemonHost = parseLoopbackDaemonHost(address) {
            parsed = local
        } else {
            switch parseDaemonHost(address, buildHost: nil) {
            case .success(let host): parsed = host
            case .failure(let failure): return .address(failure)
            }
        }
        guard let host: DaemonHost = parsed else { return .address(.malformed) }
        UserDefaults.standard.set(address.trimmingCharacters(in: .whitespacesAndNewlines), forKey: "lastPairAddress")
        do {
            let key: String = try await DotEngine.pair(host: host, typedCode: code, session: DaemonAPI.makeSession(), keys: keys, hosts: hosts)
            pairingStartWaiting = nil
            await installNewPairing { Self.prepare(host: host, key: key) }
            return nil
        } catch {
            guard case .unreachable = error else { return .pairing(error) }
            // Which hop failed, so the screen says what to do (Tailscale off, the Mac asleep, Dot not running).
            let probe: DiagnosisProbe = DiagnosisProbe(
                link: LinkWatcher.system().state, health: await DaemonAPI(host: host, key: "", session: DaemonAPI.makeSession(), streamSession: DaemonAPI.makeSession()).probeHealth(),
                status: .notRun, proof: .notRun)
            if let (_, problem) = diagnose(probe).firstFailure, problem != .other(0) { return .reach(problem) }
            return .pairing(error)
        }
    }

    /// The engine of a new pairing is installed over nothing of an earlier one (item 3738).
    func installNewPairing(read: @escaping @Sendable () -> LaunchResult) async {
        resetPairedState()
        tapNotOpened = false
        phase = .loading
        await load(read: read)?.value
    }

    /// Lets go of everything this phone holds of the Mac it was paired with (item 3738), so that nothing of one Mac is
    /// shown for or sent to the next. The key and the address are `forget()`'s, as is stopping the engine.
    func resetPairedState() {
        pairedEpoch = UUID()
        clearGallery()
        galleryShow = nil
        show(.empty)
        // After `show`, which keeps the files of a message just sent and remembers the deletions it was told of.
        sentFiles = [:]
        deletedTold = nil
        chatLimit = ChatListWindow.first
        shownChats = []
        agents = []
        agentsReadForStart = .waiting
        teamsReadForStart = .waiting
        teams = []
        teamsAreKept = false
        botsMemo = nil
        agentsProblem = nil
        welcomeProblems = [:]
        freshStarts = [:]
        palette = nil
        mentionChats = []
        models = []
        chatDefaults = nil
        modelsProblem = nil
        modelsRead = nil
        askPhases = [:]
        startingChats = [:]
        routedSends = []
        steeringQueued = []
        madeLoops = [:]
        unansweredAsides = [:]
        helperParents = [:]
        homeFilter = .all
        pinnedBots = []
        mutedBots = []
        stepsOverrides = [:]
        answeredAsks = []
        choiceReplies = []
        developerMode = false
        UserDefaults.standard.removeObject(forKey: PrefKey.firstStepsHidden)
        UserDefaults.standard.removeObject(forKey: PrefKey.welcomeStreamed)
        draftWords = [:]
        fixtureDrafts = [:]
        rewindLeftNotice = nil
        // The last chat open was that Mac's (item 3444).
        LastChatStore.clear()
        if fixtureMac == nil {
            // Also without an engine, and at a new pairing of a phone that lost its key (item 3739).
            if let folder: URL = Engine.groupFolder() { Engine.eraseKept(in: folder) }
            phoneDrafts.erase()
            RewindNoteShelf(defaults: .standard).erase()
            // The standing new-chat choices hold a permission choice: they go with the drafts (item 3582).
            StandingChoices.erase(.standard)
            DotLookStore.write(nil, .standard)
        }
    }

    /// Forgets the key, the address, the outbox and the cache, and always ends on the pairing screen (Settings › This
    /// phone's key, and Pair again wherever the Mac refused the key). Nothing it waits on reaches the network: the push
    /// link is let go without waiting (`PhonePush.disconnect`), and the engine's own teardown only cancels and clears.
    /// It also runs with no engine (a key the Mac refused before the engine started, a debug fixture).
    func forget() async {
        forgetting = true
        defer { forgetting = false }
        push?.disconnect()
        clearGallery()
        runNavigation = nil
        visiblePushThread = nil
        chatScreens = ChatScreens()
        watching?.cancel()
        watching = nil
        noticeWatching?.cancel()
        noticeWatching = nil
        outboxReadNotice = nil
        let pending = loading
        pending?.install.cancel()
        loading = nil
        var leaving: Engine? = engine
        engine = nil
        chatLimit = ChatListWindow.first
        host = nil
        let asking: PhoneAskLoop? = asks
        asks = nil
        foregroundStarted = false
        cameFromBackground = false
        // A cancelled install can still have a read under way. Clear the cache it opened without letting it start.
        let abandoned: LaunchResult? = await pending?.read.value
        if case .ready(_, let opened, _)? = abandoned { leaving = opened }
        await asking?.stop()
        if let leaving {
            await leaving.supervisor.stop()
            await leaving.outbox.clear()
            await leaving.store.clear()
            // What the Mac let this session keep in memory (item 4256).
            leaving.api.session.configuration.urlCache?.removeAllCachedResponses()
        }
        do {
            try keys.delete()
        } catch {
            // The next pairing writes over it (`PhoneKeyStore.save` updates in place), so the pairing screen still opens.
            logger.error("the phone's key could not be deleted error=\(error.description, privacy: .public)")
        }
        hosts.forget()
        resetPairedState()
        fixtureMac = nil
        fixtureAPI = nil
        phase = .unpaired
    }

    // MARK: The scene

    func scene(_ phase: ScenePhase) {
        if phase == .background { inBackground = true }
        if phase == .active {
            inBackground = false
            UnsentNotice.clear()
            // Before the engine is asked for: a forgotten Mac's key goes while the phone is paired with none (item 3725).
            PreviewKeyStore.removeOwedKey(defaults: .standard, revoke: revokePreviewKey)
            readAgain()
        }
        guard let engine else { return }
        switch phase {
        case .active:
            PhaseMeter.resume()
            if !foregroundStarted {
                beginForeground(engine)
                push?.foreground()
                return
            }
            adoptShares(engine)
            guard cameFromBackground else {
                // Control Center, a banner or a question of iOS stood over the app, which never left the screen (item
                // 3741): only what such a question may have changed is told, and a stream that waits is woken.
                push?.foregroundIfOwed()
                Task {
                    await tellAccess()
                    await engine.supervisor.enterForeground()
                }
                return
            }
            cameFromBackground = false
            perf.appeared()
            // No filter sticks (item 3127): the home the owner returns to is every chat.
            if fixtureMac == nil { homeFilter = .all }
            Task {
                // Whatever answers at the address proves again that it holds the key before anything of the return
                // sends it (item 2957): the name may lead elsewhere after a suspend.
                await engine.api.connectionBroke()
                // The Mac may offer other models and defaults by now (item 3738).
                Task { await refreshModels() }
                tellPaymentFace(engine.api)
                push?.foreground()
                push?.show(list)
                Task { await tellAccess() }
                await engine.supervisor.enterForeground()
                // What was told while the app was away of the chat that stands open is read now (item 3927).
                if let thread: String = visiblePushThread { await DeliveredNotices.removeRead(runs: runs(of: thread)) }
                await recoverAllRewinds()
                // The record of the times away goes now, with the app open: nothing is sent from the background.
                await perf.send(with: engine.api)
            }
        case .background:
            guard foregroundStarted else { return }
            cameFromBackground = true
            PhaseMeter.enter("background")
            perf.disappeared()
            leave(engine)
        default: break
        }
    }

    /// The app left the front: what the owner just sent goes out first, in the time iOS gives, with the streams open that
    /// say the Mac is there (item 3901). A notice says when something did not go, as nothing is sent until the next
    /// opening.
    private func leave(_ engine: Engine) {
        timesAway += 1
        let away: Int = timesAway
        let sending: Task<Bool, Never> = Task {
            if inBackground, away == timesAway { await engine.supervisor.leaveScreen() }
            return await engine.outbox.finish(within: BackgroundHold.secondsForSending)
        }
        let hold: BackgroundHold = BackgroundHold(name: "messages on their way", short: { sending.cancel() })
        Task {
            let arrived: Bool = await sending.value
            // The notice first: when iOS cuts the time short, closing the streams may take what is left of it.
            if !arrived, inBackground, away == timesAway {
                await UnsentNotice.show()
                if !inBackground { UnsentNotice.clear() }
            }
            if inBackground, away == timesAway { await engine.supervisor.enterBackground() }
            hold.end()
        }
    }

    /// Tells the Mac what iOS lets Dot Next reach now (item 2622), for the web's Access page. A refusal (an older Mac) is
    /// logged and the next coming to the front tells it again: the page only shows it.
    func tellAccess() async {
        guard let api: DaemonAPI = engine?.api else { return }
        let report: AccessReport = AccessPermissions.now()
        do throws(DaemonRequestError) {
            try await api.tellAccess(report)
        } catch {
            logger.warning("the access report was not taken error=\(String(describing: error), privacy: .public)")
        }
    }

    /// Woken in the background by the daemon's push (item 2335): answers the calendar asks that wait, within
    /// the time iOS gives a woken app. Nothing when the phone is not paired or the asks' loop already runs (in front).
    func answerWokenAsks() async -> Int {
        await loading?.install.value
        guard let asks else { return 0 }
        return await asks.answerWaiting(within: 25)
    }

    /// The daemon this phone is paired with, read from its stores as `load()` reads them, for an App Intent that runs
    /// without the app's screen (item 2335); `nil` when it is not paired.
    nonisolated static func pairedAPI() throws(KeychainError) -> DaemonAPI? {
        guard let key: String = try PhoneKeyStore().read(), let host: DaemonHost = HostStore().load(loopbackAllowed: loopbackAllowed) else {
            return nil
        }
        return DaemonAPI(host: host, key: key, session: DaemonAPI.makeSession(), streamSession: DaemonAPI.makeStreamSession())
    }

    /// Takes what the share sheet kept and could not send into the outbox (item 2143): it goes when the link is up, as
    /// any message typed here.
    private func adoptShares(_ engine: Engine) {
        guard let inbox: ShareInbox = ShareInbox.inGroup() else { return }
        Task {
            _ = await engine.outbox.adopt(from: inbox)
            inbox.sweep(now: Date())
        }
    }

    // MARK: Chats

    /// Whether the Mac may hold chats the list does not show yet: it was full at its window, and the window can still grow.
    var mayHaveMoreChats: Bool { ChatListWindow.mayHaveMore(shown: list.rows.count, limit: chatLimit) }

    /// Show more at the end of a chats list: the list reads the next window of the Mac's chats.
    func showMoreChats() {
        guard let engine else { return }
        chatLimit = ChatListWindow.next(after: chatLimit)
        let limit: Int = chatLimit
        Task { await engine.supervisor.showMoreChats(limit: limit) }
    }

    func open(_ thread: String) {
        guard let engine else { return }
        chatScreens = chatScreens.opening(thread)
        visiblePushThread = thread
        let runs: Set<String> = runs(of: thread)
        Task { await DeliveredNotices.removeRead(runs: runs) }
        Task { await engine.supervisor.openChat(thread) }
    }

    /// The runs of a chat this phone knows: those its picture holds, and its newest.
    func runs(of thread: String) -> Set<String> {
        let latest: String? = list.rows.first { $0.summary.id == thread }?.summary.latestRunId
        return Set(chat(thread)?.runs.keys.map(\.self) ?? []).union(latest.map { [$0] } ?? [])
    }

    /// Reads the page of runs before those the open chat `thread` holds ("Load earlier activity"); whether it came.
    func loadEarlier(_ thread: String) async -> Bool {
        guard let engine else { return false }
        do {
            try await engine.loadEarlier(thread)
            return true
        } catch {
            logger.warning("earlier activity could not be read thread=\(thread, privacy: .public) error=\(error.description, privacy: .public)")
            return false
        }
    }

    func close(_ thread: String) {
        guard let engine else { return }
        chatScreens = chatScreens.closing(thread)
        if visiblePushThread == thread, !chatScreens.holds(thread) { visiblePushThread = nil }
        // What was told while the chat was open, and what its picture did not hold when it opened.
        let runs: Set<String> = runs(of: thread)
        Task { await DeliveredNotices.removeRead(runs: runs) }
        Task { await engine.supervisor.closeChat(thread) }
    }

    /// The owner's words for a chat: queued behind the run at work (D10 default) or, with `steer`, into it.
    @discardableResult
    func send(_ text: String, thread: String, steerInto run: String?, files: [OutgoingAttachment], picks: MessagePicks) async -> String? {
        await keep(thread: thread, steerInto: run) { engine in
            if let run { return try await engine.steer(text, run: run, thread: thread, attachments: files) }
            return try await engine.send(text, thread: thread, attachments: files, picks: picks)
        }
    }

    /// What the owner said aloud in a call (item 3952), which the Mac takes as a spoken request.
    func say(_ text: String, thread: String, steerInto run: String?, files: [OutgoingAttachment]) async -> String? {
        await keep(thread: thread, steerInto: run) { engine in
            try await engine.say(text, into: run, thread: thread, attachments: files)
        }
    }

    /// Keeps a message with `enqueue` until the Mac has it: its key, or `nil` when it could not be kept.
    private func keep(thread: String, steerInto run: String?, _ enqueue: (Engine) async throws -> String) async -> String? {
        #if DEBUG
            // A fixture draws without an engine or an outbox: what the owner sends there is taken as kept (its drafts too
            // stay off the phone's storage, `draft(of:)`), so the composer's tests see a send clear the draft (item 1765). Since
            // item 1930 a send that is not kept leaves the draft and says so, which no fixture send could pass.
            if engine == nil, fixtureMac != nil { return "fixture-" + UUID().uuidString }
        #endif
        guard let engine else { return nil }
        // Read before the message goes out: after it, the chat holds this message too (item 3890).
        let tapped: Double = ProcessInfo.processInfo.systemUptime
        let held: ChatProjection? = chat(thread)
        let timed: Bool = timesAnswer(in: held, steerInto: run, unsent: pending(in: thread), online: online)
        let runsBefore: Set<String> = Set((held?.view?.runs.map(\.id) ?? []) + (held.map { Array($0.runs.keys) } ?? []))
        do {
            let key: String = try await enqueue(engine)
            perf.timings = timed ? perf.timings.sent(key, thread: thread, at: tapped, runsBefore: runsBefore) : perf.timings.skipped()
            return key
        } catch {
            // The message or its attachments could not be written to the outbox.
            logger.error("a message could not be kept thread=\(thread, privacy: .public) error=\(String(describing: error), privacy: .public)")
            return nil
        }
    }

    /// Starts a new chat through the outbox, with what was picked in its settings (PLAN §24) and with Dot (`agent` `nil`) or
    /// one of the owner's agents: its key, which the chat opens at once (item 1849) and swaps for the chat's own id once
    /// the daemon names it; `nil` when the message could not be kept.
    func startChat(_ text: String, files: [OutgoingAttachment], start: ChatStart, agent: String?) async -> String? {
        guard let engine else { return nil }
        let tapped: Double = ProcessInfo.processInfo.systemUptime
        do {
            let key: String = try await engine.startChat(text, attachments: files, start: start, agent: agent)
            perf.timings = online ? perf.timings.sent(key, thread: key, at: tapped, runsBefore: []) : perf.timings.skipped()
            startingChats[key] = text
            return key
        } catch {
            logger.error("a new chat could not be kept error=\(String(describing: error), privacy: .public)")
            return nil
        }
    }

    /// A row of the chat `thread` was drawn: the first words of a message's answer are timed by it (item 3890).
    func drew(_ item: TranscriptItem, in thread: String) {
        guard perf.timings.isWaiting, let chat: ChatProjection = chat(thread), let seen = seenRow(of: item, in: chat) else { return }
        perf.timings = perf.timings.drew(seen.row, run: seen.run, thread: thread, at: ProcessInfo.processInfo.systemUptime)
    }

    /// A row of the chat `thread` came while the owner was not looking at its end.
    func missed(_ item: TranscriptItem, in thread: String) {
        guard perf.timings.isWaiting, let chat: ChatProjection = chat(thread), let seen = seenRow(of: item, in: chat) else { return }
        perf.timings = perf.timings.missed(run: seen.run, thread: thread)
    }

    /// The end of the chat went out of the owner's sight, or came back.
    func leftSight(_ thread: String) { perf.timings = perf.timings.left(thread) }
    func cameInSight(_ thread: String) { perf.timings = perf.timings.cameBack(thread) }

    /// A message that was refused, or went elsewhere than the chat it was typed in, gets no time there.
    private func stopTiming(_ outcome: OutboxOutcome) {
        switch outcome {
        case .refused(let item, _): perf.timings = perf.timings.dropped(item.id)
        case .delivered(let item, let queue) where goesElsewhere(item, queue): perf.timings = perf.timings.dropped(item.id)
        default: break
        }
    }

    /// The chat `thread`, whose sheet lists the message, and the link must both still be live when the owner presses the
    /// button.
    func offersQueuedSteer(_ message: QueuedMessageView, listedIn thread: String) -> Bool {
        canSteerFromQueue(message, listedIn: chat(thread), online: online, transport: transport)
    }

    /// Send once to the task at work when the Mac handles the request. Never keep this press in the outbox for a later task.
    func steerQueued(_ message: QueuedMessageView, listedIn thread: String, finished: @escaping (String?) -> Void) {
        guard !steeringQueued.contains(message.id) else { return }
        let paired: DaemonAPI? = engine?.api ?? fixtureAPI
        steeringQueued.insert(message.id)
        Task {
            defer { steeringQueued.remove(message.id) }
            guard let paired, let api: DaemonAPI = engine?.api ?? fixtureAPI, api.host == paired.host, api.key == paired.key,
                offersQueuedSteer(message, listedIn: thread), chatQueue(chat(thread)?.view).contains(where: { $0.id == message.id })
            else {
                finished(String(localized: "Not sent: the message or its task is no longer available", comment: "Queue sheet: the message or its live chat changed before a queued steer went out"))
                return
            }
            do throws(DaemonRequestError) {
                _ = try await api.steerQueued(message.id)
                finished(nil)
            } catch {
                logger.error("a queued steer was not confirmed thread=\(thread, privacy: .public) error=\(error.description, privacy: .public)")
                finished(queuedSteerFailureWords(error))
            }
        }
    }

    func perform(_ action: OutboxItem.Action, attachments: [OutgoingAttachment] = []) {
        guard let engine else {
            choiceNotKept(action)
            return
        }
        let choice: String? =
            if let id: String = action.answers?.approval, choiceReply(id) == .attempted { id } else { nil }
        Task { [logger] in
            if let choice {
                // In particular, a launch can have drawn the cached question before the outbox observer read its file.
                let current = await engine.outbox.current
                guard self.engine?.outbox === engine.outbox, choiceReply(choice) == .attempted,
                    !hasPendingChoice(choice, in: current) else { return }
            }
            do {
                try await engine.perform(action, attachments: attachments)
            } catch {
                if self.engine?.outbox === engine.outbox { self.choiceNotKept(action) }
                logger.error("a doing could not be kept error=\(String(describing: error), privacy: .public)")
            }
        }
    }

    /// Keeps the previews of a message just sent under its outbox key, for its bubble (item 2109).
    func keepSentFiles(_ key: String, _ attachments: [ComposerAttachment]) {
        guard !attachments.isEmpty else { return }
        sentFiles[key] = SentFiles(files: attachments.map(SentFile.init), at: Date())
    }

    /// Lets go of the previews whose message the stream shows now (it draws the Mac's own files). One just kept is left a
    /// moment: the outbox's first snapshot of it may come after it.
    private func forgetSentFiles(now: Date) {
        guard !sentFiles.isEmpty else { return }
        let live: Set<String> = Set(outbox.map(\.id)).union(accepted.keys)
        let kept: [String: SentFiles] = sentFiles.filter { live.contains($0.key) || now.timeIntervalSince($0.value.at) < 10 }
        if kept.count != sentFiles.count { sentFiles = kept }
    }

    func cancelUpload(_ key: String) {
        guard let engine else { return }
        Task { await engine.outbox.cancelUpload(key) }
    }

    func retry(_ key: String) {
        guard let engine else { return }
        Task { await engine.outbox.retry(key) }
    }

    func sendAsMessage(_ key: String) {
        guard let engine else { return }
        Task { await engine.outbox.sendAsMessage(key) }
    }

    private var editOutbox: Outbox? {
        #if DEBUG
            if fixtureMac != nil, let refusedFixture { return refusedFixture.outbox }
        #endif
        return engine?.outbox
    }

    /// Keep the claim on this outbox until the destination draft has accepted the whole message (items 3075, 4189).
    func takeBack(_ key: String, into keep: (String, [ComposerAttachment]) -> DraftKeep) async -> TakenBack {
        guard let box = editOutbox, let back = await box.claim(key) else { return .nothing }
        guard back.isComplete else {
            logger.warning("Edit left a message in the outbox: files could not be read id=\(key, privacy: .public) skipped=\(back.skipped.count)")
            return .unreadable
        }
        let files: [ComposerAttachment] = back.attachments.compactMap(ComposerAttachment.restored)
        guard files.count == back.attachments.count else {
            await box.unclaim(key)
            logger.warning("Edit left a message in the outbox: files could not be copied id=\(key, privacy: .public) failed=\(back.attachments.count - files.count)")
            return .unreadable
        }
        let kept: DraftKeep = box === editOutbox ? keep(back.item.text ?? "", files) : .notKept
        guard kept == .kept else {
            await box.unclaim(key)
            return kept == .tooManyFiles ? .tooManyFiles : .notKept
        }
        await box.release(key)
        #if DEBUG
            if refusedFixture?.outbox === box { outbox = await box.current }
        #endif
        return .restored
    }

    /// Lets a new chat that was not sent go from the outbox: its row's ✕ on the home and in the list.
    func release(_ key: String) async {
        guard let engine else { return }
        await engine.outbox.release(key)
    }
}

// MARK: The chat (wave N2)

extension AppModel {
    /// Answers an ask through the outbox (an answer says the same twice, plan §11) and remembers that this phone
    /// answered it, for the transcript's "by you on this phone".
    func decide(_ ask: Ask, approve: Bool, note: String, remember: Bool, thread: String) {
        if approve && ask.isPayment {
            approvePayment(ask)
            return
        }
        if ask.choiceCard {
            guard beginChoice(ask.id) else { return }
        } else {
            noteAnswered(ask.id)
        }
        if fixtureMac == nil { Task { await DeliveredNotices.remove(approval: ask.id) } }
        perform(.decision(approval: ask.id, run: ask.runId, thread: thread, approve: approve, note: note, remember: remember))
    }

    /// The answer to a question with the files that go with it (item 4423).
    func answer(_ ask: Ask, note: String, files: [OutgoingAttachment], thread: String) {
        noteAnswered(ask.id)
        if fixtureMac == nil { Task { await DeliveredNotices.remove(approval: ask.id) } }
        perform(.answer(approval: ask.id, run: ask.runId, thread: thread, note: note, images: [], uploaded: []), attachments: files)
    }

    /// A payment's yes (item 2339): Face ID signs the card's own message with this phone's Secure Enclave key, and the
    /// yes goes at once with it, never through the outbox. Cancelled Face ID sends nothing and leaves the card as it is.
    /// With `allowing`, the choice "Allow Dot to do this payment" of a hand-off's card (item 2965): the same Face ID, a
    /// prompt that names what is paid, and Dot clicks that one button.
    func approvePayment(_ ask: Ask, allowing: Bool = false) {
        guard let engine else { return }
        let signature: String
        let reason: String =
            if allowing, let pays = ask.allowablePayment {
                String(localized: "Allow Dot to pay \(pays.amount) on \(pays.host).", comment: "Face ID prompt: why the owner lets Dot make one payment; the arguments are the amount and the site")
            } else {
                String(localized: "Approve this payment.", comment: "Face ID prompt: why a payment asks")
            }
        do throws(PaymentFaceError) {
            signature = try PaymentFace.sign(paymentMessage(approval: ask.id), reason: reason)
        } catch {
            if case .unavailable(let why) = error { askPhases[ask.id] = .refused(why) }
            return
        }
        askPhases[ask.id] = .submitting
        noteAnswered(ask.id)
        Task {
            do throws(DaemonRequestError) {
                _ = try await engine.api.approvePayment(
                    approval: ask.id, proof: PaymentProofBody(phone: phoneId(ofKey: engine.api.key) ?? "", signature: signature), allowing: allowing)
                await DeliveredNotices.remove(approval: ask.id)
            } catch {
                if error.faceIdNotTrusted {
                    askPhases[ask.id] = .faceNotTrusted
                    // The Mac took no answer: once it trusts this phone, the same card takes the yes.
                    answeredAsks.removeAll { $0 == ask.id }
                } else if error.statusCode == 409 {
                    let phase: AskPhase = await phaseOfRefusedPayment(ask.id, engine: engine, refusal: error)
                    askPhases[ask.id] = phase
                    // A card that still takes an answer was not answered here.
                    if phase.answerable { answeredAsks.removeAll { $0 == ask.id } }
                } else if error.statusCode == 404 {
                    askPhases[ask.id] = .answeredElsewhere
                } else {
                    askPhases[ask.id] = error.statusCode.map { .refused("HTTP \($0)") } ?? .retry(String(describing: error))
                    // The yes may never have reached the Mac (item 4332): only one it took is an answer given here.
                    answeredAsks.removeAll { $0 == ask.id }
                }
            }
        }
    }

    /// Gives Dot a free hand on the site of `ask`'s step (item 4371): Face ID or the passcode, whose prompt names the site,
    /// then a yes that goes at once, never through the outbox. A cancel leaves the card as it is.
    func openSite(_ ask: Ask) {
        guard let engine, let site = ask.site else { return }
        Task {
            do {
                _ = try await LAContext().evaluatePolicy(
                    .deviceOwnerAuthentication,
                    localizedReason: String(localized: "Let Dot do everything on \(site) without asking.", comment: "Face ID prompt: a free hand on one site; the argument is the site"))
            } catch {
                if !faceIDCancelled(error) { askPhases[ask.id] = .retry(error.localizedDescription) }
                return
            }
            askPhases[ask.id] = .submitting
            noteAnswered(ask.id)
            do throws(DaemonRequestError) {
                _ = try await engine.api.openSite(approval: ask.id)
                await DeliveredNotices.remove(approval: ask.id)
            } catch {
                switch error.statusCode {
                case 404: askPhases[ask.id] = .answeredElsewhere
                case 409: askPhases[ask.id] = await phaseOfRefusedPayment(ask.id, engine: engine, refusal: error)
                default: askPhases[ask.id] = .retry(error.detail)
                }
                answeredAsks.removeAll { $0 == ask.id }
            }
        }
    }

    /// Reads the card a payment's yes was refused for with a conflict: still open, or answered elsewhere (item 3724). A
    /// card that cannot be read now takes the answer again; the Mac refuses a second yes to one that was answered.
    private func phaseOfRefusedPayment(_ approval: String, engine: Engine, refusal: DaemonRequestError) async -> AskPhase {
        do throws(DaemonRequestError) {
            return phaseAfterConflict(status: try await engine.api.approval(approval).status, detail: refusal.detail)
        } catch {
            return .retry(String(describing: error))
        }
    }

    /// Tells the Mac this phone's Face ID key at a start, and at each return until the Mac has it (item 3741).
    private func tellPaymentFace(_ api: DaemonAPI) {
        Task { [paymentFace] in
            await paymentFace.tell(
                key: { () async throws(PaymentFaceError) in try PaymentFace.publicKey() },
                send: { key async throws(DaemonRequestError) in try await api.setPaymentKey(publicKey: key) })
        }
    }

    /// Gives a secret at once (never through the outbox's file: a secret is kept nowhere on the phone).
    func giveSecret(_ ask: Ask, value: String, keep: Bool) {
        guard let engine else { return }
        askPhases[ask.id] = .submitting
        Task {
            do throws(DaemonRequestError) {
                let given: SecretGiven = try await engine.giveSecret(approval: ask.id, value: value, keep: keep)
                noteNotKept(given)
                noteAnswered(ask.id)
                await DeliveredNotices.remove(approval: ask.id)
            } catch {
                if error.statusCode == 409 || error.statusCode == 404 {
                    askPhases[ask.id] = .answeredElsewhere
                } else if let code = error.statusCode {
                    let reason: String = secretRefusalWords(error)
                    askPhases[ask.id] = .refused(reason.isEmpty ? "HTTP \(code)" : reason)
                } else {
                    askPhases[ask.id] = .retry(String(describing: error))
                }
            }
        }
    }

    /// Gives every field of a card of several secrets at once (item 2040), as `giveSecret`: never through the outbox.
    func giveSecrets(_ ask: Ask, answers: [(name: String, value: String)], keep: Bool) {
        guard let engine else { return }
        askPhases[ask.id] = .submitting
        Task {
            do throws(DaemonRequestError) {
                let given: SecretGiven = try await engine.giveSecrets(approval: ask.id, answers: answers, keep: keep)
                noteNotKept(given)
                noteAnswered(ask.id)
                await DeliveredNotices.remove(approval: ask.id)
            } catch {
                if error.statusCode == 409 || error.statusCode == 404 {
                    askPhases[ask.id] = .answeredElsewhere
                } else if let code = error.statusCode {
                    let reason: String = secretRefusalWords(error)
                    askPhases[ask.id] = .refused(reason.isEmpty ? "HTTP \(code)" : reason)
                } else {
                    askPhases[ask.id] = .retry(String(describing: error))
                }
            }
        }
    }

    /// The models the daemon offers and its defaults, for the composer's chip and the chat's settings: read when one of
    /// them is not held yet.
    func loadModels() async {
        if models.isEmpty || chatDefaults == nil { await refreshModels() }
    }

    /// Reads both again, as the Mac's may have changed (item 3738); a read already under way is waited for instead.
    func refreshModels() async {
        if let modelsRead { return await modelsRead.value }
        let reading: Task<Void, Never> = Task { await readModels() }
        modelsRead = reading
        await reading.value
        if modelsRead == reading { modelsRead = nil }
    }

    /// A read that fails keeps what the same Mac gave before; where nothing is held it says why (`modelsProblem`), for
    /// the picker to show with its retry: the defaults' too, without which no row is marked chosen or Default.
    private func readModels() async {
        guard settingsAPI != nil else { return }
        let asked: UUID = pairedEpoch
        let offered: Loadable<[ProviderModels]> = await read { api throws(DaemonRequestError) in try await api.models() }
        let status: Loadable<StatusView> = await read { api throws(DaemonRequestError) in try await api.fullStatus() }
        guard asked == pairedEpoch else { return }
        var problem: SettingsFailure?
        switch offered {
        case .loaded(let read): models = read
        case .failed(let failure): problem = failure
        case .loading: break
        }
        switch status {
        case .loaded(let read): chatDefaults = ChatDefaults(model: read.models.main, approvals: read.approvals, goalMode: read.goalMode)
        case .failed(let failure): problem = problem ?? failure
        case .loading: break
        }
        modelsProblem = models.isEmpty || chatDefaults == nil ? problem.map { failureWords($0) } : nil
    }

    /// A model's name as the daemon gives it, else the reference's last part ("claude_code:opus" → "opus").
    func modelLabel(_ ref: String) -> String {
        models.flatMap(\.models).first { $0.ref == ref }?.label ?? String(ref.split(separator: ":").last ?? Substring(ref))
    }

    /// The pickers' lists, read again each time a composer opens, so that a skill of a plugin installed since shows (item
    /// 2431); a list that cannot be read keeps what was read before and says so in the log.
    func loadPalette() async {
        guard engine != nil else { return }
        if case .loaded(let read) = await readPaired(.palette, { api throws(DaemonRequestError) in try await api.palette() }) { palette = read }
        // Kept as the start's own reads are (item 3921): one of those that answers after this one is dropped, and the start
        // would wait for it for good.
        if agentsReadForStart != .loaded, case .loaded(let read) = await readPaired(.agents, { api throws(DaemonRequestError) in try await api.agents() }) {
            keepAgentsRead(.loaded(read))
        }
        if case .loaded(let read) = await readPaired(.teams, { api throws(DaemonRequestError) in try await api.teams() }) {
            keepTeamsRead(.loaded(read))
        }
        if case .loaded(let read) = await readPaired(.mentionChats, { api throws(DaemonRequestError) in
            try await api.mentionChats(limit: AppModel.mentionChatsRead)
        }) {
            mentionChats = read
        }
    }

    /// How many chats the `@` panel reads (item 2755), as the web reads them: it shows eight, and typing narrows them by
    /// title, so an older chat is reached by its words.
    static let mentionChatsRead: Int = 200

    /// A side question (`/btw`), typed as `typed`: the run's answer. `nil` when none came: the question and why then
    /// wait under its chat for a screen that shows it (`unansweredAsides`, item 4176).
    func aside(run: String, question: String, typed: String, of thread: String) async -> String? {
        guard let engine else {
            keepUnanswered(typed, why: String(localized: "Not paired with a Mac", comment: "A call that needs the Mac when this phone is not paired"), of: thread)
            return nil
        }
        let paired: UUID = pairedEpoch
        do {
            return try await engine.api.aside(run: run, question: question).answer
        } catch {
            // A question of a Mac the phone has let go of since is not the next one's.
            if paired == pairedEpoch { keepUnanswered(typed, why: failureWords(settingsFailure(error)), of: thread) }
            return nil
        }
    }

    private func keepUnanswered(_ typed: String, why: String, of thread: String) {
        unansweredAsides[thread, default: []].append(UnansweredAside(asked: typed, why: why))
    }

    /// The chat's unanswered side questions, oldest first, for the screen that puts them in its box; none wait then.
    func takeUnansweredAsides(of thread: String) -> [UnansweredAside] {
        unansweredAsides.removeValue(forKey: thread) ?? []
    }

    /// A loop of the chat (`/loop`); `nil` when it was made, else why not.
    func madeLoop(in thread: String) -> MadeLoop? { madeLoops[thread] }

    func rememberLoop(_ loop: MadeLoop, in thread: String) { madeLoops[thread] = loop }

    func forgetLoop(in thread: String) { madeLoops[thread] = nil }

    /// The composer changed: a made loop is forgotten once the composer no longer holds its command, so that the same
    /// command typed later makes its loop.
    func forgetLoop(in thread: String, unlessComposerHolds typed: String) {
        if madeLoops[thread]?.typed != typed { madeLoops[thread] = nil }
    }

    func loop(run: String, every: String, text: String) async -> String? {
        guard let engine else { return String(localized: "Not paired with a Mac", comment: "A call that needs the Mac when this phone is not paired") }
        do {
            try await engine.api.loop(run: run, every: every, text: text)
            return nil
        } catch {
            return String(describing: error)
        }
    }

    /// A picture of the Mac's, decoded away from the main actor and kept in memory for the session under `key`.
    private func picture(
        _ key: String, longest: CGFloat, read: (DaemonAPI) async throws(DaemonRequestError) -> Data
    ) async -> UIImage? {
        if let held: UIImage = images.object(forKey: key as NSString) { return held }
        guard let engine else { return nil }
        do {
            let data: Data = try await read(engine.api)
            guard let image: UIImage = await ImageSizing.preparedMediaPreview(data, longest: longest) else { return nil }
            images.setObject(image, forKey: key as NSString, cost: imageCost(image))
            return image
        } catch {
            logger.warning("a picture could not be read key=\(key, privacy: .public) error=\(String(describing: error), privacy: .public)")
            return nil
        }
    }

    /// A screenshot a tool returned, whole.
    func image(named name: String) async -> UIImage? {
        await picture(name, longest: ImageSizing.display) { api throws(DaemonRequestError) in try await api.image(named: name) }
    }

    /// The same picture as a stack's tile and the filmstrip show it: the Mac's thumbnail (item 4450).
    func imageThumbnail(named name: String) async -> UIImage? {
        await picture("small:\(name)", longest: ImageSizing.display) { api throws(DaemonRequestError) in try await api.imageThumbnail(named: name) }
    }

    /// An account's avatar on a post card (item 2188), decoded small, so a row of cards with the same face reads it once.
    func avatar(named name: String) async -> UIImage? {
        await picture("avatar:\(name)", longest: ImageSizing.preview) { api throws(DaemonRequestError) in try await api.image(named: name) }
    }

    /// The picture of an image a message carried as its tile shows it: the Mac's thumbnail (item 3690).
    func attachmentPicture(_ id: String) async -> UIImage? {
        await picture("att:\(id)", longest: ImageSizing.display) { api throws(DaemonRequestError) in try await api.attachmentThumbnail(id) }
    }

    /// The picture of an image a message carried decoded for the full-screen photo (item
    /// 2752): ``attachmentPicture`` is the tile's, the thumbnail. Not kept: it is read again each time it is opened.
    func wholeAttachmentPicture(_ id: String) async throws(ImageSizing.PreviewFailure) -> UIImage? {
        if engine == nil { return images.object(forKey: "att:\(id)" as NSString) }
        guard let engine else { return nil }
        let data: Data
        do {
            data = try await engine.api.attachmentPicture(id)
        } catch {
            logger.warning("an attached picture could not be read whole id=\(id, privacy: .public) error=\(String(describing: error), privacy: .public)")
            return nil
        }
        let result = await ImageSizing.preparedMediaPreviewResult(data, longest: ImageSizing.zoom)
        if case .failure(let reason) = result, !Task.isCancelled {
            logger.warning("attachment preview unavailable id=\(id, privacy: .public) reason=\(String(describing: reason), privacy: .public) bytes=\(data.count, privacy: .public)")
        }
        return try result.get()
    }

    func reuseGallery(_ thread: String) { galleryCache.touch(thread) }

    func readGallery(_ thread: String, before cursor: String?) async -> SettingsFailure? {
        guard !goneChats.contains(thread) else { return nil }
        // A read of the same page is joined; a read of the first page replaces a "Load more" still on its way, whose page
        // the cache would drop anyway once the first page resets the list.
        if let waiting = galleryReads[thread] {
            if waiting.cursor == cursor { return await waiting.task.value }
            guard cursor == nil else { return nil }
            waiting.task.cancel()
        }
        let reading = UUID()
        let task = Task { [weak self] () -> SettingsFailure? in
            guard let self else { return nil }
            let result = await read { api throws(DaemonRequestError) in try await api.gallery(thread: thread, before: cursor) }
            guard !Task.isCancelled, galleryReads[thread]?.id == reading else { return nil }
            galleryReads.removeValue(forKey: thread)
            switch result {
            case .loaded(let page):
                galleryCache.record(page, for: thread, after: cursor)
                return nil
            case .failed(let reason): return reason
            case .loading: return nil
            }
        }
        galleryReads[thread] = (reading, cursor, task)
        return await task.value
    }

    private func clearGallery() {
        for read in galleryReads.values { read.task.cancel() }
        galleryReads.removeAll()
        galleryCache = GalleryCache()
        galleryEpoch = UUID()
        images.removeAllObjects()
        videoPreviews.removeAllObjects()
        mediaCards.forget()
    }

    /// The bytes a decoded picture holds in memory.
    private func imageCost(_ image: UIImage) -> Int {
        guard let picture: CGImage = image.cgImage else { return Int(image.size.width * image.size.height * image.scale * image.scale * 4) }
        return picture.bytesPerRow * picture.height
    }

    /// The asset a message's video or sound is played from, streamed from the Mac in ranges with the phone's key, or why
    /// it is not, in the owner's words (the address did not prove it holds the key, item 2957; no link).
    func attachmentAsset(_ id: String) async -> Result<AVURLAsset, FileFailure> {
        guard let engine else {
            return .failure(FileFailure(words: fileFailureWords(.transport(path: "/api/attachments/\(id)/media", underlying: URLError(.notConnectedToInternet)))))
        }
        let media: (url: URL, headers: [String: String])
        do {
            media = try await engine.api.attachmentMedia(id)
        } catch {
            logger.warning("an attached video could not be opened id=\(id, privacy: .public) error=\(String(describing: error), privacy: .public)")
            return .failure(FileFailure(words: proofWords(error) ?? fileFailureWords(error)))
        }
        // The key AVFoundation reads for the headers of its requests: a player has no other way to carry a bearer token.
        return .success(AVURLAsset(url: media.url, options: ["AVURLAssetHTTPHeaderFieldsKey": media.headers]))
    }

    /// The first frame and the length of a message's video, kept for the session.
    func attachmentVideo(_ id: String) async -> VideoPreview? {
        if let held: VideoPreviewBox = videoPreviews.object(forKey: id as NSString) { return held.preview }
        guard case .success(let asset) = await attachmentAsset(id) else { return nil }
        do {
            let preview: VideoPreview = try await firstFrame(of: asset, longest: 480)
            videoPreviews.setObject(VideoPreviewBox(preview), forKey: id as NSString, cost: imageCost(preview.frame))
            return preview
        } catch {
            logger.warning("an attached video could not be read id=\(id, privacy: .public) error=\(String(describing: error), privacy: .public)")
            return nil
        }
    }

    func actions(of run: String) async -> RunActions? {
        await read { api throws(DaemonRequestError) in try await api.runActions(run: run) }.value
    }

    /// What the chat's runs changed; read through the fixture daemon too, so the screen tests open real changes.
    func changes(of run: String) async -> RunChanges? {
        await read { api throws(DaemonRequestError) in try await api.changes(run: run) }.value
    }

    private var phoneDrafts: PhoneDraftShelf { PhoneDraftShelf(defaults: .standard, folder: draftFolder) }

    /// Fixtures neither read nor write personal drafts. A screen being dismissed after unpair cannot restore one.
    var draftShelf: PhoneDraftShelf? {
        #if DEBUG
            if fixtureMac != nil, !forgetting, phase != .unpaired, let refusedFixture { return refusedFixture.shelf }
        #endif
        guard fixtureMac == nil, !forgetting, phase != .unpaired else { return nil }
        if !movedDrafts {
            movedDrafts = true
            draftFolder = phoneDrafts.adopt(URL.cachesDirectory.appending(path: "ComposerDraftFiles", directoryHint: .isDirectory))
        }
        if !sweptDrafts, UIApplication.shared.isProtectedDataAvailable {
            sweptDrafts = true
            phoneDrafts.removeOrphans()
        }
        return phoneDrafts
    }

    /// The rewind notes (item 3531), gated as the drafts are: fixtures neither read nor write them, and unpairing
    /// forgets them with the drafts, so another Mac's same-id chat cannot surface this one's words.
    var rewindNotes: RewindNoteShelf? {
        guard fixtureMac == nil, !forgetting, phase != .unpaired else { return nil }
        return RewindNoteShelf(defaults: .standard)
    }

    func draft(of thread: String) -> String { draftShelf?.read(thread).words ?? "" }

    /// What a chat's row marks as its draft (item 3578), on one line; empty when it holds none.
    func draftMark(of thread: String) -> String {
        let words: String = draftWords[thread] ?? fixtureDrafts[thread] ?? ""
        return words.split(whereSeparator: \.isWhitespace).joined(separator: " ")
    }

    /// Reads every kept draft's mark once (item 3578): at the front, and after a whole-phone recovery writes.
    func refreshDraftWords() {
        guard let records = draftShelf?.drafts() else { return }
        var marks: [String: String] = [:]
        for (thread, draft) in records {
            let mark: String = draft.words.isEmpty ? (draft.files.first?.name ?? "") : draft.words
            if !mark.isEmpty { marks[thread] = mark }
        }
        if marks != draftWords { draftWords = marks }
    }

    /// Whether the words were kept in the chat's draft: a deleted chat's are not, and a fixture keeps none.
    @discardableResult
    func keep(draft: String, of thread: String) -> Bool {
        guard let shelf = draftShelf, list.deleted[thread] == nil else { return false }
        var saved = shelf.read(thread)
        saved.words = draft
        guard shelf.write(saved, to: thread) else { return false }
        let mark: String = draft.isEmpty ? (saved.files.first?.name ?? "") : draft
        if draftWords[thread] != (mark.isEmpty ? nil : mark) { draftWords[thread] = mark.isEmpty ? nil : mark }
        return true
    }

    func keepTakenBack(words: String, quote: String?, files: [ComposerAttachment], of thread: String) -> DraftKeep {
        guard files.count <= OutgoingAttachment.maximumCount else { return .tooManyFiles }
        guard list.deleted[thread] == nil, let shelf = draftShelf,
              // The old Caches directory may still be in use after a failed migration, but iOS can purge it.
              shelf.folder != URL.cachesDirectory.appending(path: "ComposerDraftFiles", directoryHint: .isDirectory),
              shelf.keepTakenBack(words: words, quote: quote, files: files, to: thread) else { return .notKept }
        let mark = words.isEmpty ? shelf.read(thread).files.first?.name : words
        if draftWords[thread] != mark { draftWords[thread] = mark }
        return .kept
    }

    func keepExtras(quote: String?, files: [ComposerAttachment], of thread: String) -> Bool {
        guard let shelf = draftShelf, list.deleted[thread] == nil else { return true }
        var saved = shelf.read(thread)
        saved.quote = quote
        saved.files = shelf.stage(files)
        guard shelf.write(saved, to: thread) else { return false }
        return saved.files.count == files.lazy.compactMap(\.outgoing).count
    }

    /// The standing choices a new chat opens with, kept on this phone alone (item 3582); a fixture and an unpaired
    /// phone keep none, as with the drafts.
    var standingChoices: StandingChoices {
        fixtureMac == nil && !forgetting && phase != .unpaired ? StandingChoices.read(.standard) : StandingChoices()
    }

    /// A new chat's settings were confirmed: its own choices ride with its draft, the standing ones are kept on the
    /// phone. Neither is sent to the Mac as a setting.
    func keepNewChatChoices(_ picked: ChatSettingsDraft, of thread: String) {
        if let shelf = draftShelf {
            var saved: PhoneDraft = shelf.read(thread)
            saved.mode = picked.choices.mode == ChatModeChoice.auto.rawValue ? nil : picked.choices.mode
            saved.model = picked.choices.model
            saved.once = picked.once
            saved.planFirst = picked.planFirst ? true : nil
            shelf.write(saved, to: thread)
        }
        guard fixtureMac == nil, !forgetting, phase != .unpaired else { return }
        StandingChoices.read(.standard).keeping(picked, providers: models, defaultModel: chatDefaults?.model).write(.standard)
    }

    func sentDraft(_ words: String, quote: String?, files: [ComposerAttachment], in thread: String) {
        guard let shelf = draftShelf else { return }
        let rest = shelf.read(thread).afterSending(words: words, quote: quote, files: Set(files.map(\.id)))
        guard shelf.write(rest, to: thread) else { return }
        let mark: String = rest.words.isEmpty ? (rest.files.first?.name ?? "") : rest.words
        draftWords[thread] = mark.isEmpty ? nil : mark
    }
}

/// What Edit made of a refused message. Only a restored message leaves the outbox.
enum TakenBack {
    case nothing, restored, unreadable, tooManyFiles, notKept
}

/// Whether the composer's draft took a refused message whole.
enum DraftKeep {
    case kept, tooManyFiles, notKept
}

/// Why pairing did not work.
enum PairingProblem: Equatable {
    case address(DaemonHostError)
    case pairing(PairingFailure)
    /// The Mac could not be reached, and the probe found where.
    case reach(HopProblem)
}
