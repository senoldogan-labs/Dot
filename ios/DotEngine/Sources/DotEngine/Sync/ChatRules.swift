import Foundation

// The chat screen's pure rules (wave N2): the asks of the dock, the composer's buttons, the queue's edit, durations and
// the chat's one derived phase. The words are the app's; these say what is shown and in what order.

// MARK: Durations

/// A length of time as hours, minutes and seconds, the one shape every clock of the app is written in (§19: "41 dk 15
/// sn", the work fold's "2 dk 14 sn"): hours only from an hour, seconds dropped from ten hours.
public struct DurationParts: Sendable, Equatable {
    public let hours: Int
    public let minutes: Int
    public let seconds: Int
    /// Whether the seconds are said (not past ten hours).
    public let showsSeconds: Bool

    public static func of(_ seconds: Int) -> DurationParts {
        let total: Int = max(0, seconds)
        return DurationParts(hours: total / 3600, minutes: (total % 3600) / 60, seconds: total % 60, showsSeconds: total < 36_000)
    }
}

// MARK: Asks

/// What an ask is, by its severity and how it stands (`approvals.js`'s cards).
public enum AskKind: Sendable, Equatable {
    case approval
    case question
    /// A step handed to the owner (a captcha, a login): they do it, then say so.
    case handoff
    /// A key, a token or a password, typed into a secure field and sent to its own route (item 857, §20).
    case secret
}

/// How a card's field of secrets is typed (item 2040): in a box that shows no letter, in one that shows them (an id the
/// owner copies), or as a key file picked on the phone. Every kind is held and masked the same on the Mac.
public enum SecretFieldKind: String, Sendable, Equatable {
    case secret
    case text
    case file
}

/// One field of a card of several secrets (item 2040), with the limits the daemon gives: the name the chat's commands
/// read it as, its words, its kind, and how long its value may be.
public struct SecretField: Sendable, Equatable, Identifiable {
    public let name: String
    public let label: String
    public let kind: SecretFieldKind
    public let least: Int
    public let most: Int
    public var id: String { name }

    public init(name: String, label: String, kind: SecretFieldKind, least: Int, most: Int) {
        self.name = name
        self.label = label
        self.kind = kind
        self.least = least
        self.most = most
    }
}

/// Whether every field of a card holds a value the card may hold: at least its least and at most its most, without the
/// spaces around it (item 2040). Pure.
public func secretFieldsReady(_ fields: [SecretField], values: [String: String]) -> Bool {
    fields.allSatisfy { field in
        let typed: Int = (values[field.name] ?? "").trimmingCharacters(in: .whitespacesAndNewlines).count
        return typed >= field.least && typed <= field.most
    }
}

/// Whether Return in `field`'s box saves a card of several secrets (item 3990), as Save securely does: only in the last
/// box that takes typing (a file field takes none, so a card ending in one saves from its last typed box), and only once
/// every field is ready. Pure.
public func secretReturnSaves(_ field: SecretField, fields: [SecretField], values: [String: String]) -> Bool {
    guard field.kind != .file, fields.last(where: { $0.kind != .file })?.name == field.name else { return false }
    return secretFieldsReady(fields, values: values)
}

/// What a secret card may keep for later (item 4079): a Mac that keeps none says nothing, and the card shows no switch.
public struct KeepOffer: Sendable, Equatable {
    /// The longest value the Mac keeps, in characters (`keep_max_chars`).
    public let most: Int
    /// Whether keeping would replace a key already kept under a field's name (`fields[].saved`).
    public let replaces: Bool

    public init(most: Int, replaces: Bool) {
        self.most = most
        self.replaces = replaces
    }
}

/// The offer to keep a secret card's values, from its record's args; nil from a Mac that keeps none. Pure.
public func keepOffer(of args: [String: JSONValue]) -> KeepOffer? {
    guard let most: Int = args["keep_max_chars"]?.int else { return nil }
    let replaces: Bool = (args["fields"]?.array ?? []).contains { $0["saved"]?.bool == true }
    return KeepOffer(most: most, replaces: replaces)
}

/// Whether the Mac keeps every one of `values`: each at most `most` characters without the spaces around it, counted as
/// the Mac counts them (code points). Pure.
public func keepFits(_ values: [String], most: Int) -> Bool {
    values.allSatisfy { $0.trimmingCharacters(in: .whitespacesAndNewlines).unicodeScalars.count <= most }
}

/// An option of a question (item 192).
public struct AskOption: Sendable, Equatable, Hashable {
    public let label: String
    public let detail: String
    public let recommended: Bool

    public init(label: String, detail: String, recommended: Bool) {
        self.label = label
        self.detail = detail
        self.recommended = recommended
    }
}

/// One ask as the dock shows it.
public struct Ask: Sendable, Equatable, Identifiable {
    public let id: String
    public let runId: String
    public let kind: AskKind
    public let tool: String
    /// The question's words, the secret's label, or the approval's summary: whole, never cut.
    public let text: String
    /// Why it is asked (a secret's `why`), empty when the text says it all.
    public let why: String
    /// What the action acts on, whole (a command, a path, a URL), shown in a code box.
    public let target: String
    public let options: [AskOption]
    /// A question's short topic label (`header`), empty when Dot gave none.
    public let topic: String
    public let multiple: Bool
    /// "Always allow in this chat" is offered (item 866: never for money, credentials, Dot's own files, a question).
    public let rememberable: Bool
    /// A step kept for the owner after nobody answered in time (item 482): "Allow once" / "I did it".
    public let kept: Bool
    /// A helper's ask (its run is not one of the chat's own).
    public let fromHelper: Bool
    public let createdAt: Double
    /// The policy's flags of the step (`public_post`, `message_send`, …), empty for a question, a hand-off or a secret.
    public let flags: [String]
    /// The service whose page an approval's step is on (the owner's look of 2026-11-28), read from what it acts on;
    /// nil for a page of no known service, a kept step and any other ask.
    public let service: KnownService?
    /// The fields of a card of several secrets (item 2040); empty for a card of one value, as cards were before.
    public var secretFields: [SecretField] = []
    /// What a secret card may keep for later (item 4079), nil for any other ask and from a Mac that keeps nothing.
    public var keep: KeepOffer?
    /// A card for a website's login (item 4378, `args.sign_in`): Dot types it into that site, no command reads it, and
    /// it takes no message in place of the password.
    public var signIn: SignInAsk?
    /// Whether the Mac began `why` with its own line that what is typed is tied to no website (item 4378,
    /// `args.dots_line`): the line is out of `why`, for the app to say in the owner's language.
    public var tiedToNoSite: Bool = false
    /// A question asked while its run works, with options of which one is picked (item 2457): the conversation's choice
    /// card answers it, in the transcript where it was asked, and the dock leaves it out.
    public var choiceCard: Bool = false
    /// The payment click of a hand-off that Dot may make itself if the owner allows it (item 2965), nil for any other ask.
    public var allowablePayment: AllowablePayment?
    /// The site whose human check Dot could not pass (item 4080), nil for any other ask. Nothing waits for its card, and a
    /// yes says that the owner is ready: the page then opens for them on the Mac.
    public var checkHost: String?
    /// The site an approval's step is on, where the owner may give Dot a free hand (item 4371); nil for any other ask.
    public var site: String?
}

/// The site of a human check left to the owner (item 4080), from its record's or event's `args`; nil for any other ask.
/// Pure.
public func humanCheckHost(_ args: [String: JSONValue]) -> String? {
    guard let url: String = args["human_check"]?["url"]?.string else { return nil }
    return URL(string: url)?.host() ?? url
}

/// A question's options from its record's or event's `args` (item 192); a question stored before options had
/// descriptions holds its options as words alone. Pure.
public func askOptions(_ args: [String: JSONValue]) -> [AskOption] {
    (args["options"]?.array ?? []).compactMap { option in
        if let label: String = option.string { return AskOption(label: label, detail: "", recommended: false) }
        guard let label: String = option["label"]?.string else { return nil }
        return AskOption(label: label, detail: option["description"]?.string ?? "", recommended: option["recommended"]?.bool == true)
    }
}

/// The options of the conversation's choice card (item 2457): those of a question ask_user put while its run worked
/// (`mid_run`), of which one is picked; empty for any other ask, a finish's questions among them, which stay the dock's.
/// Pure.
public func choiceOptions(severity: String, args: [String: JSONValue], kept: Bool) -> [AskOption] {
    guard severity == "question", !kept, args["mid_run"]?.bool == true, args["multiple"]?.bool != true else { return [] }
    return askOptions(args)
}

/// Where an ask stands for the owner (plan §13 B1).
public enum AskPhase: Sendable, Equatable {
    case pending
    /// The answer is on its way.
    case submitting
    /// The answer is kept and goes once the phone is online.
    case queuedOffline
    /// Someone answered it on the Mac or elsewhere (it left the chat's asks without an answer from here).
    case answeredElsewhere
    /// Nobody answered in time.
    case expired
    /// The daemon refused the answer, with its words.
    case refused(String)
    /// A payment's yes was refused because the Mac does not trust this phone's Face ID yet (item 3947): once the owner
    /// trusts it in Dot Pair, the same card takes the yes.
    case faceNotTrusted
    /// The answer could not be sent; it can be tried again.
    case retry(String)

    /// Whether the controls take an answer now.
    public var answerable: Bool {
        switch self {
        case .pending, .retry, .faceNotTrusted: true
        default: false
        }
    }
}

/// Where a payment's ask stands after the Mac refused its yes with a conflict, by the card's status on the Mac now: a card
/// still open was answered by nobody (item 3724: a kept payment's yes that could not be delivered opens its card again),
/// so it takes the answer again; any other was answered elsewhere. `detail` is the Mac's words.
public func phaseAfterConflict(status: String, detail: String) -> AskPhase {
    status == "pending" || status == "left" ? .retry(detail) : .answeredElsewhere
}

public struct DockEntry: Sendable, Equatable, Identifiable {
    public let ask: Ask
    public let phase: AskPhase
    public var id: String { ask.id }
}

// What a "don't ask again in this chat" never covers (item 866, `NEVER_REMEMBERED` in policy/chat_permits.py).
private let neverRemembered: Set<String> = ["financial", "credential", "vault_fill", "self_change"]
// The words of a question a chat Dot opened on its own initiative asks (item 850): asked in every mode, never remembered.
private let initiativeWords: String = "On its own initiative, Dot asks before"

/// An ask read from the daemon's record. `chatRuns` are the chat's own runs: an ask of another run is a helper's.
public func ask(of record: ApprovalRecord, chatRuns: Set<String>) -> Ask {
    let args: [String: JSONValue] = record.args ?? [:]
    let kind: AskKind =
        switch record.severity {
        case "question": .question
        case "handoff": .handoff
        case "secret": .secret
        default: .approval
        }
    let kept: Bool = record.keptUntil != nil
    let checkHost: String? = kind == .handoff ? humanCheckHost(args) : nil
    let options: [AskOption] = askOptions(args)
    let flags: [String] = (args["flags"]?.array ?? []).compactMap(\.string)
    let typedShell: Bool = args["kind"]?.string == "shell" && record.tool != "shell"
    let rememberable: Bool =
        kind == .approval && !kept && !typedShell && !record.summary.contains(initiativeWords)
        && flags.allSatisfy { !neverRemembered.contains($0) }
        // A deletion in a task started by voice is asked every time (item 4368, `spoken_card` there).
        && !(flags.contains("destructive") && args["spoken"]?.bool == true)
    let text: String =
        switch kind {
        case .question: args["question"]?.string ?? record.summary
        case .secret: args["label"]?.string ?? record.summary
        case .approval, .handoff: checkHost ?? record.summary
        }
    var made: Ask = Ask(
        id: record.id, runId: record.runId, kind: kind, tool: record.tool, text: text,
        why: kind == .secret ? ownReason(args) : "",
        target: checkHost != nil
            ? "" : [args["target"]?.string, args["body"]?.string].compactMap { $0 }.filter { !$0.isEmpty && !text.contains($0) }.joined(separator: "\n\n"),
        options: options, topic: args["header"]?.string ?? "", multiple: args["multiple"]?.bool == true, rememberable: rememberable, kept: kept,
        fromHelper: !chatRuns.contains(record.runId), createdAt: record.createdAt, flags: kind == .approval ? flags : [],
        service: kind == .approval && !kept ? args["target"]?.string.flatMap { knownService(address: $0) } : nil)
    made.checkHost = checkHost
    // The Mac names the site only where a yes may open it (`CARD_SITE` in policy/chat_permits.py).
    made.site = kind == .approval && !kept ? args["site"]?.string : nil
    if kind == .secret {
        made.secretFields = secretFields(of: args)
        made.keep = keepOffer(of: args)
        made.signIn = signInAsk(of: args)
        made.tiedToNoSite = made.signIn == nil && args["dots_line"]?.string != nil
    }
    made.choiceCard = !choiceOptions(severity: record.severity, args: args, kept: kept).isEmpty
    if kind == .handoff, !kept, args["allowable"]?.bool == true, let pays = args["pays"] {
        made.allowablePayment = AllowablePayment(
            host: pays["host"]?.string ?? "", button: pays["button"]?.string ?? "", amount: pays["amount"]?.string ?? "")
    }
    return made
}

/// Why the run asks, without the line of Dot's own the Mac began it with (`args.dots_line`), which the app says itself.
private func ownReason(_ args: [String: JSONValue]) -> String {
    let why: String = args["why"]?.string ?? ""
    guard let line: String = args["dots_line"]?.string, why.hasPrefix(line) else { return why }
    return String(why.dropFirst(line.count)).trimmingCharacters(in: .whitespacesAndNewlines)
}

/// The website and the account a sign-in card asks for.
public struct SignInAsk: Sendable, Equatable {
    /// The website's host as it is, with its port when it has one of its own.
    public let site: String
    /// The account's name, empty when the card asks for it too.
    public let username: String
}

/// The sign-in a card's args ask for, `nil` for a card of secrets. Pure.
private func signInAsk(of args: [String: JSONValue]) -> SignInAsk? {
    guard let asked: JSONValue = args["sign_in"], let website: String = asked["website"]?.string else { return nil }
    let site: String = website.split(separator: "/", omittingEmptySubsequences: true).dropFirst().first.map(String.init) ?? website
    return SignInAsk(site: site, username: asked["username"]?.string ?? "")
}

/// The fields of a card of several secrets from its record's args (item 2040), with the daemon's limits; none for a
/// card of one value (it keeps its one box and its short-code path). A website's sign-in card (item 4378) gives its
/// fields even when it has one, as it has no short-code path. Pure.
public func secretFields(of args: [String: JSONValue]) -> [SecretField] {
    let fields: [SecretField] = (args["fields"]?.array ?? []).compactMap { field in
        guard let name: String = field["name"]?.string, let label: String = field["label"]?.string else { return nil }
        return SecretField(
            name: name, label: label, kind: SecretFieldKind(rawValue: field["kind"]?.string ?? "") ?? .secret,
            least: field["min_chars"]?.int ?? secretLeastCharacters, most: field["max_chars"]?.int ?? 8192)
    }
    // A card of one field keeps its one box, unless that field is no plain secret (an id, a key file): then it is drawn
    // as a card of fields, a key file in its picker (the security review of item 2040).
    return args["sign_in"] != nil || fields.count > 1 || fields.first.map { $0.kind != .secret } == true ? fields : []
}

/// The dock's entries (plan §13 B1): the asks waiting, oldest first (a stable order: a new ask never moves the one the
/// owner reads), each with its phase from the outbox and the phone's own sending (`local`, the secrets, which never go
/// through the outbox), and the asks the owner was looking at that left without an answer from here (`shown`), as
/// "answered elsewhere" or "expired" (`decided`: how the transcript says each ended) until the app lets them go. An ask
/// this phone answered (`answeredHere`) leaves at once, whatever came first: the outbox's end or the chat's new view. A
/// question leaves too as its card ends, whatever ended it (item 2689): its end is read on the card, not in the dock.
public func dockEntries(
    asks: [ApprovalRecord], chatRuns: Set<String>, outbox: [OutboxItem], online: Bool, local: [String: AskPhase], shown: [DockEntry],
    decided: [String: String], answeredHere: Set<String>
) -> [DockEntry] {
    var answering: [String: OutboxItem] = [:]
    for item in outbox {
        if let approval: String = item.action.answers?.approval { answering[approval] = item }
    }
    let waiting: [DockEntry] = asks.map { record in
        let phase: AskPhase
        if let item: OutboxItem = answering[record.id] {
            switch item.phase {
            case .failed:
                switch item.failure {
                case .refused(_, let detail): phase = .refused(detail)
                default: phase = .retry("")
                }
            case .sending: phase = .submitting
            case .waiting: phase = online ? .submitting : .queuedOffline
            }
        } else {
            phase = local[record.id] ?? .pending
        }
        return DockEntry(ask: ask(of: record, chatRuns: chatRuns), phase: phase)
    }
    let open: Set<String> = Set(asks.map(\.id))
    let left: [DockEntry] = shown.compactMap { entry in
        guard !open.contains(entry.id), answering[entry.id] == nil, !answeredHere.contains(entry.id) else { return nil }
        // A question whose card ended says so on the card (item 2689): answered in the chat, asked again, closed by the
        // run. The dock keeps only what still waits; the ask leaves whatever its status, not only when it was answered
        // here. A question that only left the view, with no `approval_decided`, is kept as an approval is.
        guard !(entry.ask.kind == .question && decided[entry.id] != nil) else { return nil }
        switch entry.phase {
        case .answeredElsewhere, .expired: return entry
        case .submitting, .queuedOffline: return nil
        default:
            if local[entry.id] == .submitting { return nil }
            return DockEntry(ask: entry.ask, phase: decided[entry.id] == "expired" ? .expired : .answeredElsewhere)
        }
    }
    return (waiting + left).sorted { ($0.ask.createdAt, $0.id) < ($1.ask.createdAt, $1.id) }
}

/// The dock's entries without the choice cards (item 2457), which the transcript draws where they were asked.
public func dockedEntries(_ entries: [DockEntry]) -> [DockEntry] {
    entries.filter { !$0.ask.choiceCard }
}

/// The step that `typed` allows once, when it is a bare yes and one card alone waits for it (item 3620); nil for a message
/// to send. `entries` are every card of the chat, the choice cards too: a yes beside a question may be its answer. `seen`
/// are the cards that stood open before the owner: one that came folded under a half-written message was not what they
/// said yes to. A payment, a secret, a login and Dot's own files, and a step kept from before, take a tap. Pure.
public func approvedByWords(_ typed: String, entries: [DockEntry], seen: Set<String>) -> Ask? {
    let word: String = typed.trimmingCharacters(in: .whitespacesAndNewlines.union(.punctuationCharacters)).lowercased()
    let waiting: [DockEntry] = entries.filter(\.phase.answerable)
    guard word == "evet" || word == "yes", waiting.count == 1, let ask = waiting.first?.ask else { return nil }
    let allows: Bool = ask.kind == .approval && !ask.kept && ask.flags.allSatisfy { !neverRemembered.contains($0) }
    return allows && seen.contains(ask.id) ? ask : nil
}

/// What the banner over the live screen says (item 2936): the newest ask that waits on the owner, its one line, and how
/// many more wait behind it.
public struct LiveBanner: Sendable, Equatable {
    public let id: String
    public let line: String
    public let more: Int
}

private let bannerChars: Int = 90

/// The one line an ask says on the live screen's banner: its words' first line, spaces folded, cut to a banner's width.
/// Pure (the web's `askLine`).
public func bannerLine(of ask: Ask) -> String {
    let first: String =
        ask.text.split(whereSeparator: \.isNewline).map { $0.split(whereSeparator: \.isWhitespace).joined(separator: " ") }
        .first { !$0.isEmpty } ?? ""
    return first.count > bannerChars ? String(first.prefix(bannerChars - 1)) + "\u{2026}" : first
}

/// The banner over the live screen for the dock's `entries` (item 2936): the newest ask the owner can answer now, the
/// choice cards among them; none while nothing waits on them, so a step that needs nothing from the owner shows no
/// banner. An ask already answered from here, or one that ended, waits on nobody. Pure.
public func liveBanner(entries: [DockEntry]) -> LiveBanner? {
    let waiting: [DockEntry] = entries.filter { $0.phase.answerable }.sorted { ($0.ask.createdAt, $0.id) > ($1.ask.createdAt, $1.id) }
    guard let newest: DockEntry = waiting.first else { return nil }
    return LiveBanner(id: newest.id, line: bannerLine(of: newest.ask), more: waiting.count - 1)
}

/// The choice cards' entries by approval id (item 2457), for the transcript's cards to answer through.
public func choiceEntries(_ entries: [DockEntry]) -> [String: DockEntry] {
    Dictionary(entries.filter(\.ask.choiceCard).map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
}

/// The one text that answers a question: the labels chosen joined by "; ", then what was written on a line of its own
/// (`chosen_answer` of dotagent.agent.questions). Empty when nothing was chosen or written.
public func chosenAnswer(chosen: [String], written: String) -> String {
    [chosen.joined(separator: "; "), written.trimmingCharacters(in: .whitespacesAndNewlines)].filter { !$0.isEmpty }.joined(separator: "\n")
}

/// What the owner chose and wrote for one question while the dock shows it (PLAN §21: choices are picked, one Submit
/// sends every answered question).
public struct QuestionDraft: Sendable, Equatable {
    public var chosen: [String]
    public var written: String

    public init(chosen: [String], written: String) {
        self.chosen = chosen
        self.written = written
    }

    public static let empty: QuestionDraft = QuestionDraft(chosen: [], written: "")

    /// The draft with `option` picked: alone for a question of one answer, added or taken away for one of several.
    public func picking(_ option: String, multiple: Bool) -> QuestionDraft {
        guard multiple else { return QuestionDraft(chosen: chosen == [option] ? [] : [option], written: written) }
        let next: [String] = chosen.contains(option) ? chosen.filter { $0 != option } : chosen + [option]
        return QuestionDraft(chosen: next, written: written)
    }
}

/// A question's options as the card shows them: the recommended first, the others in the order Dot gave.
public func shownOptions(_ options: [AskOption]) -> [AskOption] {
    options.filter(\.recommended) + options.filter { !$0.recommended }
}

/// The answers one Submit sends (PLAN §21): each question of the dock that can take an answer and has one, in the
/// dock's order, with its text (the labels chosen in the order Dot gave them, then what was written).
public func submittedAnswers(_ entries: [DockEntry], drafts: [String: QuestionDraft]) -> [(ask: Ask, answer: String)] {
    entries.compactMap { entry in
        guard entry.ask.kind == .question, entry.phase.answerable, let draft: QuestionDraft = drafts[entry.id] else { return nil }
        let picked: [String] = entry.ask.options.map(\.label).filter { draft.chosen.contains($0) }
        let answer: String = chosenAnswer(chosen: picked, written: draft.written)
        return answer.isEmpty ? nil : (entry.ask, answer)
    }
}

/// The drafts of the questions, where files alone answer one too (item 4423): a question of `filed` with nothing picked and
/// nothing written gets `words`, as an answer is never empty. Pure.
public func answersWithFiles(_ drafts: [String: QuestionDraft], filed: Set<String>, words: String) -> [String: QuestionDraft] {
    filed.reduce(into: drafts) { answers, id in
        let draft: QuestionDraft = answers[id] ?? .empty
        guard draft.chosen.isEmpty, draft.written.allSatisfy(\.isWhitespace) else { return }
        answers[id] = QuestionDraft(chosen: [], written: words)
    }
}

/// The question that comes after the ask `id` was answered (item 4269): the next one of the dock with no answer yet, from
/// the first again after the last; `nil` once each has one. Pure.
public func nextQuestion(after id: String, entries: [DockEntry], drafts: [String: QuestionDraft]) -> String? {
    let answered: Set<String> = Set(submittedAnswers(entries, drafts: drafts).map(\.ask.id))
    let at: Int = entries.firstIndex { $0.id == id } ?? -1
    let inTurn: ArraySlice<DockEntry> = entries[(at + 1)...] + entries[..<max(at, 0)]
    return inTurn.first { $0.ask.kind == .question && $0.phase.answerable && !answered.contains($0.id) }?.id
}

/// The ask the dock shows once the one it showed, `id`, left it (item 4269): the one that stood after it, or the last
/// when none did; `nil` for an empty dock. `before` are the dock's asks with `id` among them, `now` those left. Pure.
public func askShown(afterLeaving id: String, before: [String], now: [String]) -> String? {
    guard let at = before.firstIndex(of: id) else { return now.first }
    return before[at...].first(where: now.contains) ?? now.last
}

/// The shortest secret a card takes (`SECRET_LEAST_CHARS` of the web's `approvals.js`, item 3782): a shorter one is
/// refused with its reason on the card and may go as a message instead.
public let secretLeastCharacters: Int = 4

// MARK: The composer

/// What a press of the composer's button does.
public enum ComposerAction: Sendable, Equatable {
    case send
    case queue
    case steer
    case stop
    /// Keeps the edit of a queued message (§20: the ✓ in place of Send).
    case confirmEdit
}

/// The composer's button and the other way to send, which a visible menu and a VoiceOver action offer.
public struct ComposerButtons: Sendable, Equatable {
    public let primary: ComposerAction
    public let alternate: ComposerAction?
    /// Whether the primary button takes a press now.
    public let enabled: Bool
}

/// The composer's button (plan §4.1, D10; items 2946 and 2982, the owner's decision of 2026-12-09): an empty composer over a
/// run at work is the Stop, and the live line has none; as soon as there are words (or files) the button is the Send again.
/// Its words go into the run at work (`composerSteers`), as the owner decided on 2026-12-07 that a message sent while a
/// run works is always a steer, so it has no other way beside it. An edit of a queued message is confirmed, and stops
/// nothing.
public func composerButtons(hasContent: Bool, runActive: Bool, editing: Bool) -> ComposerButtons {
    if editing { return ComposerButtons(primary: .confirmEdit, alternate: nil, enabled: hasContent) }
    if runActive && !hasContent { return ComposerButtons(primary: .stop, alternate: nil, enabled: true) }
    return ComposerButtons(primary: .send, alternate: nil, enabled: hasContent)
}

/// Whether the round button beside the composer's box is the microphone (item 3802): while it would be a Send with
/// nothing to send. A task at work makes it Stop, and an edit its ✓, empty or not. Pure.
public func composerDictates(_ buttons: ComposerButtons) -> Bool {
    buttons.primary == .send && !buttons.enabled
}

/// Whether the chat screen overlays "Syncing…" on an empty transcript (item 3645): only while the chat's
/// view has not loaded yet. A loaded, truly empty chat shows its hero and composer alone — no spinner over
/// them — and a deleted chat keeps its own notice. Pure.
public func chatShowsSyncing(loaded: Bool, hasItems: Bool, deleted: Bool) -> Bool {
    !loaded && !hasItems && !deleted
}

/// Whether a press of the composer's button sends its words into the run at work (item 2946): the Send does while a run
/// works (the steer, as the web's does), and the steer action, where it is still offered, always. Pure.
public func composerSteers(_ action: ComposerAction, runActive: Bool) -> Bool {
    action == .steer || (action == .send && runActive)
}

/// Whether the composer's doing puts the keyboard away (item 2133, the owner's word of 2026-11-28): a message that goes
/// (sent, queued, steered or an edit kept), so the answer has the screen; a tap on the field brings the keyboard back.
/// Not a Stop, which sends nothing, and not while the recorder is up, whose words are not in the field yet. Pure.
public func putsKeyboardAway(_ action: ComposerAction, recording: Bool) -> Bool {
    guard !recording else { return false }
    switch action {
    case .send, .queue, .steer, .confirmEdit: return true
    case .stop: return false
    }
}

// MARK: The hardware keyboard's send key

/// The key that sends with a hardware keyboard (item 3542): the web's `dot.sendKey` choices, stored with its raw
/// values. The phone keeps the choice in `PrefKey.sendKey`; it never goes to the Mac.
public enum SendKey: String, Sendable, CaseIterable {
    /// Return sends; Shift+Return breaks the line.
    case enter
    /// ⌘Return sends; Return breaks the line (the default: the phone's behavior before the choice).
    case modEnter = "mod-enter"

    /// The choice kept under `raw`, `modEnter` when none is.
    public static func chosen(_ raw: String) -> SendKey { SendKey(rawValue: raw) ?? .modEnter }
}

/// The hardware keyboard's modifiers that change what Return does in the composer (item 3542).
public struct ComposerKeyModifiers: OptionSet, Sendable {
    public let rawValue: Int
    public init(rawValue: Int) { self.rawValue = rawValue }
    public static let shift = ComposerKeyModifiers(rawValue: 1 << 0)
    public static let control = ComposerKeyModifiers(rawValue: 1 << 1)
    public static let option = ComposerKeyModifiers(rawValue: 1 << 2)
    public static let command = ComposerKeyModifiers(rawValue: 1 << 3)
}

/// A key a hardware keyboard can press in the composer (item 3542); only Return is changed by the send-key choice.
public enum ComposerKey: Sendable, Equatable {
    case returnKey
    case other
}

/// What a hardware key press does in the composer (item 3542).
public enum ComposerKeyAction: Sendable, Equatable {
    case send
    case newLine
    case ignored
}

/// What a hardware key does in the composer for the chosen send key (item 3542): Shift+Return always adds a line,
/// Command+Return always sends, and plain Return sends only with the `enter` choice. Option, Control and any other key
/// keep the text field's own behavior. Pure.
public func composerKeyAction(key: ComposerKey, modifiers: ComposerKeyModifiers, choice: SendKey) -> ComposerKeyAction {
    guard key == .returnKey else { return .ignored }
    if modifiers.contains(.shift) { return .newLine }
    if modifiers.contains(.command) { return .send }
    guard modifiers.isEmpty else { return .ignored }
    switch choice {
    case .enter: return .send
    case .modEnter: return .newLine
    }
}

/// The text with the word being typed after its mark replaced by `chosen` and a space.
public func completing(_ text: String, with chosen: String) -> String {
    String(text[..<pickerWord(in: text).startIndex]) + chosen + " "
}

// MARK: The queue's edit

/// A queued message being edited in the composer (§20): what the composer held before (the live draft, restored on
/// Cancel) and the words being written.
public struct QueueEdit: Sendable, Equatable {
    public let messageId: String
    public let original: String
    /// Includes words recovered under the edit (items 4176 and 4189).
    public var liveDraft: String
    var holdsRefusedWords = false
    fileprivate var boxWhenGone: String {
        if holdsRefusedWords { return text.isEmpty ? liveDraft : liveDraft + "\n\n" + text }
        return boxOfGoneEdit(text, liveDraft: liveDraft)
    }
    public var text: String

    public init(message: QueuedMessageView, liveDraft: String) {
        messageId = message.id
        original = message.text
        self.liveDraft = liveDraft
        text = message.text
    }
}

/// What the ✓ of an edit does.
public enum QueueEditOutcome: Sendable, Equatable {
    /// The new words go to the queued message (its files kept).
    case save(message: String, text: String)
    /// Nothing changed: the edit just closes.
    case unchanged
    /// The message left the queue meanwhile (it started, or was removed elsewhere): the words stay in the composer as
    /// a new message for the owner to send or drop.
    case gone(text: String)
    /// Emptied: nothing to keep (the owner removes a message from the sheet).
    case empty
}

public func confirm(_ edit: QueueEdit, queue: QueueView) -> QueueEditOutcome {
    let words: String = edit.text.trimmingCharacters(in: .whitespacesAndNewlines)
    guard queue.messages.contains(where: { $0.id == edit.messageId }) else { return .gone(text: edit.boxWhenGone) }
    if words.isEmpty { return .empty }
    if words == edit.original.trimmingCharacters(in: .whitespacesAndNewlines) { return .unchanged }
    return .save(message: edit.messageId, text: words)
}

/// The queue in a new order: the message `id` moved to `offset` (0 = next), the others in their order.
public func reordered(_ ids: [String], moving id: String, to offset: Int) -> [String] {
    guard let from: Int = ids.firstIndex(of: id) else { return ids }
    var next: [String] = ids
    next.remove(at: from)
    next.insert(id, at: min(max(0, offset), next.count))
    return next
}

// MARK: The chat's phase

/// The one state a chat's header and capsule say (plan §4.1 States): an ask or a hand-off is "Waiting on you", never
/// "Working".
public enum ChatPhase: Sendable, Equatable {
    case idle
    case starting
    case working(since: Double)
    case waitingOnYou
    case failed
    case stopped
    case done
}

/// The runs that belong to the chat itself (item 1880): those no run of the chat started. A helper's run in its parent's
/// chat has the parent's run as its parent and stands under the chat while it works (item 4407); the same run in the
/// helper's own chat has a parent that lives in another chat, so it is this chat's own run and the chat shows its steps
/// and answer. Pure.
public func ownRuns(of view: ThreadView) -> [RunRecord] {
    ownRuns(in: view.runs, helperRunIds: view.helpers.map(\.runId))
}

/// `ownRuns(of:)` on the view's runs and the runs its helpers list (a window that lost a parent run still hides
/// the helper the view names).
public func ownRuns(in runs: [RunRecord], helperRunIds: [String]) -> [RunRecord] {
    let inChat: Set<String> = Set(runs.map(\.id))
    let helpers: Set<String> = Set(helperRunIds)
    return runs.filter { run in
        guard let parent: String = run.parentRunId else { return true }
        return !inChat.contains(parent) && !helpers.contains(run.id)
    }
}

/// Whether a run has stopped (`cancelled`): a stopped run waits for nobody, so no ask of its keeps a chat waiting. One
/// that ended with Dot itself is cancelled too, and its cards stay to be answered (item 4382).
public func stoppedRun(_ run: RunRecord) -> Bool {
    run.status == "cancelled" && run.endReason != "daemon_shutdown"
}

public func chatPhase(of view: ThreadView?) -> ChatPhase {
    guard let view else { return .idle }
    let stopped: Set<String> = Set(view.runs.filter(stoppedRun).map(\.id))
    if view.asks.contains(where: { !stopped.contains($0.runId) }) { return .waitingOnYou }
    if workingTaskWaitsForOwner(in: view) { return .waitingOnYou }
    let own: [RunRecord] = ownRuns(of: view)
    guard let newest: RunRecord = own.max(by: { $0.createdAt < $1.createdAt }) else { return .idle }
    switch newest.status {
    case "blocked": return .waitingOnYou
    case "queued": return .starting
    case "running", "ending": return .working(since: newest.createdAt)
    // A run that ended partly done (item 2581) delivered its answer: the chat's head does not say it failed. Nor does it
    // for one the goal check's own trouble ended (item 2981).
    case "failed":
        return endedPartial(status: newest.status, endReason: newest.endReason)
            || endedCheckTrouble(status: newest.status, endReason: newest.endReason) ? .done : .failed
    case "cancelled": return .stopped
    case "done": return .done
    default: return .idle
    }
}

// MARK: Scrolling

/// Whether the owner is at the transcript's end, where it follows new words (plan §13 S5, item 1848): the end itself, with
/// only the slack a fractional scroll leaves (item 2110: 24 points re-locked a short scroll up to read, and the next word
/// pulled the owner back down). Pure.
public func isAtEnd(distanceFromEnd: Double) -> Bool {
    distanceFromEnd <= 8
}

/// Whether the chat follows new words after the scroll changed (pure, item 2110). The owner's own move up stops it at once,
/// even a few points from the end; at the end it follows; away from it, the owner's scroll stops it, and without one it
/// keeps what it was (a lazy stack's moving height is no scroll of theirs). `ownerScrolls` is their finger on the
/// transcript (touching, dragging) or the glide after it; `moved` the points the transcript moved toward its end since the
/// last look, below 0 toward its start. Under the owner's scroll the end counts only once they moved to it: a height that
/// shrinks for one frame brings the end up to where they read, and is no return to it (item 4038). While the owner reads a
/// step they opened (`reading`), only their own scroll to the end starts it again: the end is often still in sight as the
/// step opens, and following it pushed the step up from under their eyes (item 4375).
public func followsAfterScroll(following: Bool, atEnd: Bool, ownerScrolls: Bool, moved: Int, reading: Bool) -> Bool {
    guard ownerScrolls else { return following || (atEnd && !reading) }
    if moved < 0 { return false }
    return atEnd && (following || moved > 0)
}

// MARK: Titles

/// A short title of a long text: its first sentence, a one-word label it opens with ("Task:", "Görev:") left out,
/// run, thread and hex ids taken out, at most `40` characters cut at a word with an ellipsis, the first letter
/// capital. Pure.
public func shortTitle(_ text: String) -> String {
    let unlabelled: String = text.replacingOccurrences(of: #"^\s*\w+:\s+(?=\S)"#, with: "", options: .regularExpression)
    let flat: String = unlabelled.split(whereSeparator: \.isWhitespace).joined(separator: " ")
    let ids: String = flat.replacingOccurrences(of: #"\b(run|thr|apr|q|msg)_[A-Za-z0-9]+\b|\b[0-9a-f]{12,}\b"#, with: "", options: .regularExpression)
        .split(separator: " ").joined(separator: " ")
    var sentence: String = ids
    if let end: Range<String.Index> = ids.range(of: #"[.!?:;](\s|$)"#, options: .regularExpression) { sentence = String(ids[..<end.lowerBound]) }
    sentence = sentence.trimmingCharacters(in: CharacterSet(charactersIn: " ,-–—"))
    guard let first: Character = sentence.first else { return "" }
    sentence = first.uppercased() + sentence.dropFirst()
    let limit: Int = 40
    guard sentence.count > limit else { return sentence }
    let cut: Substring = sentence.prefix(limit - 1)
    let word: Substring = cut.lastIndex(of: " ").map { cut[..<$0] } ?? cut
    return word.trimmingCharacters(in: CharacterSet(charactersIn: " ,")) + "…"
}

// MARK: Steps shown

/// Whether a chat shows its steps (item 1915): its own choice where its This chat sheet set one, else that of the chat
/// that started it, up the chain of helpers (a helper's chat opens as its parent's does), else Settings › Chat's
/// `everywhere`. A loop in `parents` ends the walk. Pure.
public func showsSteps(of thread: String, overrides: [String: Bool], parents: [String: String], everywhere: Bool) -> Bool {
    var current: String = thread
    var seen: Set<String> = []
    while seen.insert(current).inserted {
        if let own = overrides[current] { return own }
        guard let parent = parents[current] else { break }
        current = parent
    }
    return everywhere
}
