import Foundation

/// The kind a keyed message is sent as (`sending.py`: `run`, `steer`, `queue`). The daemon keeps each kind's keys
/// apart, so a message keeps the kind of its first attempt for good (plan §11, REVIEW-architecture S5): a steer whose
/// answer was lost and whose run then ended is never sent again as a queued message under the same key.
public enum SendingKind: String, Codable, Sendable, Equatable {
    case run
    case steer
    case queue
}

/// What the owner did that the daemon has not yet heard, kept on disk until it has.
public struct OutboxItem: Codable, Sendable, Equatable, Identifiable {
    public enum Action: Codable, Sendable, Equatable {
        /// A message for a chat (`POST /threads/{id}/queue`): starts a run when none works, queued behind one that does.
        /// `images` are file names in the outbox's folder, `uploaded` the daemon's ids of those already kept there.
        case message(thread: String, text: String, images: [String], uploaded: [String], picks: MessagePicks)
        /// A message into the run at work: routed first (`POST /threads/{id}/queue` with `steer`, item 2441) when the item
        /// was made by a build that routes it (`routesSteer`), else straight to the run (`POST /runs/{id}/steer`).
        case steer(run: String, thread: String, text: String, images: [String], uploaded: [String])
        /// A message that starts a chat of its own (`POST /runs`) with what the owner chose for it; `start` is `nil` in
        /// an item kept by a build before the choices (the daemon's then). `agent` is one of the owner's agents (item 1881: a
        /// new chat from a bot's menu or profile), `nil` for Dot.
        case newChat(text: String, images: [String], uploaded: [String], start: ChatStart?, agent: String?)
        /// An answer to an ask; `remember` is "Always allow in this chat" (item 866), offered only where the daemon keeps it.
        case decision(approval: String, run: String, thread: String, approve: Bool, note: String, remember: Bool)
        /// The answer to a question with files (item 4423): a doing of its own, as they are uploaded before it can go.
        case answer(approval: String, run: String, thread: String, note: String, images: [String], uploaded: [String])
        case stop(run: String, thread: String)
        /// Stops every task of a chat (`POST /threads/{id}/stop`, item 2013): the composer's Stop while it has tasks.
        case stopChat(thread: String)
        /// Stops a helper by the path its view names.
        case stopHelper(path: String, run: String, thread: String)
        case reorder(thread: String, ids: [String])
        case removeQueued(thread: String, message: String)
        case steerQueued(thread: String, message: String)
        /// A queued message started now (item 2106): the run at work stops and the message starts in its place.
        case sendQueuedNow(thread: String, message: String)
        /// A queued message changed (§20: edited in the composer); `attachments` `nil` keeps its files.
        case editQueued(thread: String, message: String, text: String, attachments: [String]?)
        case resumeQueue(thread: String)
        case rename(thread: String, title: String)
        case pin(thread: String, pinned: Bool)
        /// The chat hidden from the lists, or brought back (`PATCH /threads/{id}` `hidden`, item 2465): a flag, nothing
        /// of it goes.
        case hide(thread: String, hidden: Bool)
        case delete(thread: String)
        /// Several chats deleted in one request (`DELETE /threads` with their ids, item 1964): the list hides them at
        /// once and shows them again if the daemon refuses.
        case deleteChats(threads: [String])
        /// A reaction put on (`on`) or taken off a message of Dot's (`message` is `answer` or `step-N`).
        case react(run: String, thread: String, message: String, reaction: String, on: Bool)
        /// The model and effort the chat's next follow-up starts with (`PATCH /threads/{id}` choices).
        case choices(thread: String, choices: ChatChoices)

        /// The ask this answers and the words it answers with; `nil` for any other doing.
        public var answers: (approval: String, note: String)? {
            switch self {
            case .decision(let approval, _, _, _, let note, _), .answer(let approval, _, _, let note, _, _): (approval, note)
            default: nil
            }
        }
    }

    public enum Phase: String, Codable, Sendable {
        /// Not sent yet, or sent and not heard back: it goes when the link is up, in its turn.
        case waiting
        case sending
        /// Not sent and will not be sent by itself: the daemon refused it, or it is too old to send again safely.
        case failed
    }

    /// Why an item failed, for the app to say in the owner's language.
    public enum Failure: Codable, Sendable, Equatable {
        /// The daemon refused it: its status and its own words.
        case refused(code: Int, detail: String)
        /// The run a steer was for is no longer at work; the owner may send the words as a new message.
        case runEnded(detail: String)
        /// It waited longer than the daemon keeps a key: sending it again could start it twice.
        case tooOld
        /// The answer could not be read.
        case unreadable
        /// A photo of the message could not be read from the phone; the message is kept for the owner.
        case photoMissing(name: String)
        case attachmentMissing(name: String)
        case uploadCancelled
        /// The owner pressed Stop in its chat before it left the phone.
        case heldByStop
        /// The Mac's disk is below the floor Dot keeps free (507): nothing is written until there is room (item 2108).
        case macDiskFull
        /// No answer came, try after try, while the link read as up (item 2108).
        case noAnswer
        /// The Mac said a send was under way, but the phone never received a receipt.
        case deliveryUnconfirmed
    }

    /// The item's id; for a keyed message, the key the daemon starts it once by.
    public let id: String
    public let action: Action
    /// Fixed when the item is made, never changed (plan §11).
    public let kind: SendingKind?
    public var createdAt: Double
    public var attempts: Int
    public var phase: Phase
    public var failure: Failure?
    public internal(set) var attachmentUpload: AttachmentUploadProgress? = nil
    /// Failures in a row since the item was made or the owner pressed Try again (item 2108); not kept on disk, so an app
    /// started again gives a doing its tries afresh.
    public internal(set) var failures: Int = 0
    /// Whether a steer is routed first (item 2441): `true` for one made by this build; `nil` for any other doing and for a
    /// steer kept by a build before routing, which still goes straight to its run, so that a steer whose answer was lost
    /// is never sent again under another of the daemon's kinds of key (plan §11). Fixed when the item is made.
    public let routesSteer: Bool?
    /// Whether the owner said the message aloud in a call this iPhone hears (item 3952): the Mac then has its outward steps
    /// wait for a tap. `nil` for a typed one, and for an item kept by a build before calls did so.
    let spoken: Bool?
    /// Whether the message was on its way to the Mac at least once: set before its key is sent, after its files are up. `nil`
    /// for an item kept by a build before this was recorded.
    var keyLeft: Bool?
    /// A separate, durable budget starts on the first 'being sent already' reply.
    var receiptDeadline: Double?

    private enum CodingKeys: String, CodingKey {
        case id, action, kind, createdAt, attempts, phase, failure, routesSteer, spoken, keyLeft, receiptDeadline
    }

    public init(id: String, action: Action, createdAt: Double) {
        self.init(id: id, action: action, createdAt: createdAt, routesSteer: Self.routes(action), spoken: nil)
    }

    init(id: String, action: Action, createdAt: Double, spoken: Bool?) {
        self.init(id: id, action: action, createdAt: createdAt, routesSteer: Self.routes(action), spoken: spoken)
    }

    private init(id: String, action: Action, createdAt: Double, routesSteer: Bool?, spoken: Bool?) {
        self.id = id
        self.action = action
        self.kind = Self.kind(of: action)
        self.routesSteer = routesSteer
        self.spoken = spoken
        self.keyLeft = false
        self.createdAt = createdAt
        self.attempts = 0
        self.phase = .waiting
        self.failure = nil
    }

    /// The kind an action is sent as; `nil` for the doings that say the same twice (no key).
    public static func kind(of action: Action) -> SendingKind? {
        switch action {
        case .message: .queue
        case .steer: .steer
        case .newChat: .run
        default: nil
        }
    }

    private static func routes(_ action: Action) -> Bool? {
        if case .steer = action { return true }
        return nil
    }

    /// The chat the item belongs to; `nil` for a new chat.
    public var thread: String? {
        switch action {
        case .message(let thread, _, _, _, _), .steer(_, let thread, _, _, _), .decision(_, _, let thread, _, _, _), .answer(_, _, let thread, _, _, _), .stop(_, let thread), .stopChat(let thread),
            .stopHelper(_, _, let thread), .reorder(let thread, _), .removeQueued(let thread, _), .steerQueued(let thread, _),
            .sendQueuedNow(let thread, _),
            .editQueued(let thread, _, _, _), .resumeQueue(let thread), .rename(let thread, _), .pin(let thread, _), .hide(let thread, _), .delete(let thread),
            .react(_, let thread, _, _, _), .choices(let thread, _):
            thread
        case .newChat, .deleteChats: nil
        }
    }

    /// The words of a message, steer or new chat.
    public var text: String? {
        switch action {
        case .message(_, let text, _, _, _), .steer(_, _, let text, _, _), .newChat(let text, _, _, _, _): text
        default: nil
        }
    }

    public var images: [String] {
        switch action {
        case .message(_, _, let images, _, _), .steer(_, _, _, let images, _), .newChat(_, let images, _, _, _), .answer(_, _, _, _, let images, _): images
        default: []
        }
    }

    public var isMessage: Bool { kind != nil }

    /// An answer with files (item 4423), which starts or goes on with work as a message does.
    var isAnswer: Bool {
        if case .answer = action { return true }
        return false
    }

    /// Whether the Mac cannot have the message or the answer: nothing but its files has left the phone.
    var isStillHere: Bool { (isMessage || isAnswer) && !(keyLeft ?? (attempts > 0)) }

    /// Whether it makes a message of the Mac's queue start or reach the work.
    var startsQueued: Bool {
        switch action {
        case .sendQueuedNow, .steerQueued, .resumeQueue: true
        default: false
        }
    }

    /// The Mac's ids of the files it has kept so far.
    var uploaded: [String] {
        switch action {
        case .message(_, _, _, let ids, _), .steer(_, _, _, _, let ids), .newChat(_, _, let ids, _, _), .answer(_, _, _, _, _, let ids): ids
        default: []
        }
    }

    /// How many of the message's files the Mac has kept so far (item 2109).
    public var uploadedCount: Int { uploaded.count }

    /// How long the daemon remembers a key (`send_once` keeps it a day): past this a message sent again could start twice
    /// if its first sending went through unseen, so it is the owner's to send again.
    public static let keyKept: Double = 23 * 3600

    func isExpired(at now: Double) -> Bool { isMessage && (now < createdAt || now - createdAt > Self.keyKept) }

    /// A possibly accepted key outside the phone's safety margin is the owner's decision. No clock or I/O here.
    @discardableResult
    mutating func holdIfExpired(at now: Double) -> Bool {
        guard attempts > 0, isExpired(at: now) else { return false }
        phase = .failed
        failure = .tooOld
        return true
    }

    /// The same steer, for the run `run` it went into (item 2441: the chat's run at work when the daemon took it, which may
    /// be newer than the one the phone saw); any other item as it is.
    func steering(_ run: String) -> OutboxItem {
        guard case .steer(_, let thread, let text, let images, let uploaded) = action else { return self }
        var copy: OutboxItem = OutboxItem(
            id: id, action: .steer(run: run, thread: thread, text: text, images: images, uploaded: uploaded), createdAt: createdAt,
            routesSteer: routesSteer, spoken: spoken)
        copy.attempts = attempts
        copy.phase = phase
        copy.failure = failure
        copy.failures = failures
        copy.keyLeft = keyLeft
        copy.receiptDeadline = receiptDeadline
        return copy
    }

    /// The same item with the daemon's ids of its photos uploaded so far.
    func with(uploaded: [String]) -> OutboxItem {
        let next: Action =
            switch action {
            case .message(let thread, let text, let images, _, let picks): .message(thread: thread, text: text, images: images, uploaded: uploaded, picks: picks)
            case .steer(let run, let thread, let text, let images, _):
                .steer(run: run, thread: thread, text: text, images: images, uploaded: uploaded)
            case .newChat(let text, let images, _, let start, let agent): .newChat(text: text, images: images, uploaded: uploaded, start: start, agent: agent)
            case .answer(let approval, let run, let thread, let note, let images, _):
                .answer(approval: approval, run: run, thread: thread, note: note, images: images, uploaded: uploaded)
            default: action
            }
        var copy: OutboxItem = OutboxItem(id: id, action: next, createdAt: createdAt, routesSteer: routesSteer, spoken: spoken)
        copy.attempts = attempts
        copy.phase = phase
        copy.failure = failure
        copy.failures = failures
        copy.keyLeft = keyLeft
        copy.receiptDeadline = receiptDeadline
        return copy
    }
}

/// How an item ended, for the store that draws it.
public enum OutboxOutcome: Sendable, Equatable {
    /// A message the daemon took (`queue` is the chat's queue after it).
    case delivered(OutboxItem, queue: QueueView)
    /// A steer the daemon handed to the run.
    case steered(OutboxItem)
    /// A new chat the daemon started.
    case started(OutboxItem, run: RunRecord)
    /// An answer the daemon took; `status` is how the card stands now.
    case answered(OutboxItem, status: String)
    /// An answer that came too late: the card is no longer open (answered elsewhere, expired). An outcome, not a failure.
    case expired(OutboxItem, status: String)
    /// A change or a stop the daemon took (or found already made).
    case done(OutboxItem)
    /// The daemon refused it for good.
    case refused(OutboxItem, failure: OutboxItem.Failure)
}

/// Something the owner did in a chat that the Mac did not take, but for a message (which stays under its words) and a
/// delete (which the chat list tells): the outbox keeps nothing of it, so the chat says it once (item 3639).
public struct RefusedDoing: Sendable, Equatable, Identifiable {
    public let id: String
    public let thread: String
    public let action: OutboxItem.Action
    public let failure: OutboxItem.Failure

    /// `nil` for a doing that is told elsewhere, or has no place in a chat.
    public init?(_ item: OutboxItem, failure: OutboxItem.Failure) {
        switch item.action {
        case .removeQueued(let thread, _), .reorder(let thread, _), .steerQueued(let thread, _), .sendQueuedNow(let thread, _),
            .editQueued(let thread, _, _, _), .resumeQueue(let thread), .stop(_, let thread), .stopChat(let thread),
            .stopHelper(_, _, let thread), .react(_, let thread, _, _, _):
            self.thread = thread
        case .message, .steer, .newChat, .decision, .answer, .rename, .pin, .hide, .delete, .deleteChats, .choices: return nil
        }
        id = item.id
        action = item.action
        self.failure = failure
    }

    /// The queued message a refused removal was for: it still stands in the Mac's queue, and will run.
    public var keptInQueue: String? {
        if case .removeQueued(_, let message) = action { return message }
        return nil
    }
}

/// The outbox's file: its items in the order they were made.
public struct OutboxFile: Codable, Sendable, Equatable {
    public static let schema: Int = 2
    public var schema: Int
    public var items: [OutboxItem]

    public init(items: [OutboxItem]) {
        self.schema = Self.schema
        self.items = items
    }
}

/// A key for a message (`^[A-Za-z0-9-]{16,64}$`): sent again after a lost answer, the daemon starts the message once.
public func newMessageKey() -> String { UUID().uuidString }
